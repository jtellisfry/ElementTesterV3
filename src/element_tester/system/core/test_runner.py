# =============================================================================
# ELEMENT TESTER - HIGH-LEVEL TEST ORCHESTRATOR
# =============================================================================
# This module coordinates the entire test sequence:
#   1. User scans work order / part number
#   2. Operator selects voltage/wattage configuration
#   3. System runs measurement test (if applicable)
#   4. System runs hipot test
#   5. Results logged and operator informed
#
# Key design patterns:
#   - "Transport → Commands → Procedures" for each driver
#   - Graceful degradation to simulate mode when hardware unavailable
#   - Centralized error messages from error_messages.py
# =============================================================================

from __future__ import annotations
from typing import Optional, Tuple, Callable, cast
from pathlib import Path
import logging
import time
import sys
import importlib
import pkgutil
import re


# =============================================================================
# MODULE SETUP
# =============================================================================

# Make sure .../src is on sys.path so `element_tester` is importable
SRC_ROOT = Path(__file__).resolve().parents[3]  # .../Element_Tester/src
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))


# =============================================================================
# CORE IMPORTS (UI, LOGGING, ERROR HANDLING)
# =============================================================================

from element_tester.system.ui.testing import MainTestWindow
from element_tester.system.procedures.result_logging import (
    log_test_result,
    start_test_session,
    log_hipot_result,
    log_measurement_result,
    finalize_session,
)
from element_tester.system.core.error_messages import (
    ERB08Error, Hypot3865Error, MeterError,
    ERROR_RELAY_INIT_FAILED, ERROR_HIPOT_INIT_FAILED, ERROR_METER_INIT_FAILED,
    HIPOT_LO_LIMIT, HIPOT_HI_LIMIT, HIPOT_ARC, HIPOT_CONTINUITY_HI_LIMIT,
    MEASUREMENT_OUT_OF_TOLERANCE, MEASUREMENT_TIMEOUT,
    format_error, format_test_failure_message,
)

# PyQt6 imports at module level (needed for UI operations throughout codebase)
from PyQt6 import QtWidgets


# =============================================================================
# OPTIONAL DRIVER IMPORTS (gracefully handle missing dependencies)
# =============================================================================

# Hipot driver (optional - still supports simulate mode if missing)
try:
    from element_tester.system.drivers.HYPOT3865.procedures import AR3865Procedures, HipotConfig
    from element_tester.system.drivers.HYPOT3865.driver import AR3865Driver
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import AR3865 drivers: {e}", exc_info=True)
    AR3865Procedures = None
    HipotConfig = None
    AR3865Driver = None

# Relay drivers (MCC_ERB for measurements, MCC_PDIS for hipot)
try:
    from element_tester.system.drivers.MCC_ERB.driver import ERB08Driver
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import ERB08Driver: {e}", exc_info=True)
    ERB08Driver = None

try:
    from element_tester.system.drivers.MCC_PDIS.driver import PDIS08Driver
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import PDIS08Driver: {e}", exc_info=True)
    PDIS08Driver = None

# Dialog widgets (for operator interaction)
try:
    from element_tester.system.widgets.continue_exit import ContinueExitDialog
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import ContinueExitDialog: {e}", exc_info=True)
    ContinueExitDialog = None

try:
    from element_tester.system.widgets.continue_retry_exit import ContinueRetryExitDialog
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import ContinueRetryExitDialog: {e}", exc_info=True)
    ContinueRetryExitDialog = None

try:
    from element_tester.system.widgets.test_passed import TestPassedDialog
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import TestPassedDialog: {e}", exc_info=True)
    TestPassedDialog = None

try:
    from element_tester.system.widgets.hypot_in_progress import HypotInProgressDialog
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import HypotInProgressDialog: {e}", exc_info=True)
    HypotInProgressDialog = None

# Meter drivers (for resistance measurement)
try:
    from element_tester.system.drivers.FLUKE287.driver import Fluke287Driver
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import Fluke287Driver: {e}", exc_info=True)
    Fluke287Driver = None

try:
    from element_tester.system.drivers.UT61E.driver import UT61EDriver
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import UT61EDriver: {e}", exc_info=True)
    UT61EDriver = None

# QC sticker printing helper
try:
    import element_tester.system.procedures.print_qc as print_qc
except Exception:
    print_qc = None

# Configuration and settings manager
try:
    from element_tester.system.procedures.settings_manager import (
        get_app_settings_from_config,
        get_relay_driver_from_config,
        get_meter_driver_from_config,
        get_meter_params_from_config,
        get_measurement_settings_from_config,
    )
except Exception as e:
    logging.getLogger("element_tester.runner").error(f"Failed to import settings_manager: {e}", exc_info=True)
    get_app_settings_from_config = None
    get_relay_driver_from_config = None
    get_meter_driver_from_config = None
    get_meter_params_from_config = None
    get_measurement_settings_from_config = None


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def should_use_simulate_mode(work_order: str, part_number: str) -> bool:
    """
    Central rule: return True to force simulate/demo mode for a given WO/PN.

    Default rule: WO == "TEST" and PN == "TEST" (case-insensitive).
    Add other tuples to TEST_COMBOS below when you want other shortcuts.
    """
    if not work_order or not part_number:
        return False
    wo = work_order.strip().lower()
    pn = part_number.strip().lower()

    TEST_COMBOS = {
        ("test", "test"),
        ("demo", "demo"),
    }
    return (wo, pn) in TEST_COMBOS


# =============================================================================
# TEST RUNNER CLASS
# =============================================================================
# Main orchestrator for the complete test sequence:
#   - Initializes hardware drivers
#   - Coordinates hipot and measurement tests
#   - Handles retry logic and error reporting
#   - Logs results to file
# =============================================================================

class TestRunner:
    """
    Orchestrates the high-level test sequence and logs results.

    - Normal flow: Measuring -> Hipot
    - Special flow: if WO == 'test' and PN == 'test' -> demo-only visual run
    """

    # =========================================================================
    # INITIALIZATION & SETUP
    # =========================================================================

    def __init__( 
        self,
        simulate: bool = False,
        hipot_resource: str = "serial://COM6",
        hipot_baud: int = 38400,
        relay_board_num: int = 0,
        relay_port_low: int = 12,
        relay_port_high: int = 13,
        logger: Optional[logging.Logger] = None,
        results_dir: Path | None = None,
    ):
        self.log = logger or logging.getLogger("element_tester.runner")
        self.simulate = simulate
        # store default connection params so run_full_sequence can create drivers
        self.hipot_resource = hipot_resource
        self.hipot_baud = hipot_baud
        self.relay_board_num = relay_board_num
        self.relay_port_low = relay_port_low
        self.relay_port_high = relay_port_high

        if results_dir is None:
            # For bundled applications, use a local data/results folder relative to the executable
            # This allows the backup versions to be self-contained
            exe_dir = Path(__file__).resolve().parent
            # Go up to find the executable location (handles both source and bundled cases)
            if exe_dir.name == "core":
                # Running from source: src/element_tester/system/core/
                data_dir = exe_dir.parents[3] / "data" / "results"
            else:
                # Running from bundled exe: create data/results next to the exe
                data_dir = exe_dir / "data" / "results"
            
            # Ensure the directory exists
            data_dir.mkdir(parents=True, exist_ok=True)
            self.results_dir = data_dir
            self.log.info(f"Using results directory: {self.results_dir}")
        else:
            self.results_dir = results_dir

        # Initialize drivers
        self.hipot_driver = None
        self.relay_driver = None
        self.relay_driver_right = None
        self.meter_driver = None
        
        self.log.info(
            "TestRunner.__init__ | simulate=%s | ERB08Driver=%s | PDIS08Driver=%s | AR3865Driver=%s | Fluke287Driver=%s | UT61EDriver=%s",
            simulate,
            ERB08Driver is not None,
            PDIS08Driver is not None,
            AR3865Driver is not None,
            Fluke287Driver is not None,
            UT61EDriver is not None,
        )
        
        if not simulate:
            # Load persisted hardware settings once so relay and meter setup use the same source.
            app_settings = None
            relay_choice = "MCC_ERB"
            meter_choice = "FLUKE287"
            if get_app_settings_from_config is not None:
                try:
                    app_settings = get_app_settings_from_config()
                    relay_choice = app_settings.relay_driver
                    meter_choice = app_settings.meter_driver
                    self.log.info(f"Config file relay driver choice: {relay_choice}")
                    self.log.info(f"Config file meter driver choice: {meter_choice}")
                except Exception as e:
                    self.log.warning(f"Failed to read hardware settings from config, using defaults: {e}")
            else:
                self.log.warning("SettingsManager not available, using default hardware settings")

            erb_board_num = app_settings.erb08_board_num if app_settings else relay_board_num
            erb_port_low = app_settings.erb08_port_low if app_settings else relay_port_low
            erb_port_high = app_settings.erb08_port_high if app_settings else relay_port_high
            pdis_board_num = app_settings.pdis08_board_num if app_settings else 1
            pdis_port_low = app_settings.pdis08_port_low if app_settings else 1
            pdis_port_high = app_settings.pdis08_port_high if app_settings else None
            
            # Initialize the selected relay driver
            if relay_choice == "MCC_PDIS" and PDIS08Driver is not None:
                try:
                    self.relay_driver = PDIS08Driver(
                        board_num=pdis_board_num,
                        port_low=pdis_port_low,
                        port_high=pdis_port_high,
                        simulate=simulate,
                        logger=self.log
                    )
                    self.relay_driver.initialize()
                    self.relay_driver_right = self.relay_driver
                    self.log.info("✓ Relay (MCC_PDIS) driver initialized")
                except Exception as e:
                    self.log.error(f"✗ Failed to initialize MCC_PDIS relay driver: {e}", exc_info=True)
                    self.relay_driver = None  # Clear the partially-initialized driver
                    self.relay_driver_right = None
            elif relay_choice == "MCC_ERB" and ERB08Driver is not None:
                try:
                    # Left-side relay board (L connector path)
                    self.relay_driver = ERB08Driver(
                        board_num=erb_board_num,
                        port_low=erb_port_low,
                        port_high=erb_port_high,
                        simulate=simulate
                    )
                    self.relay_driver.initialize()

                    # Right-side relay board (R connector path)
                    # Board 1 is reserved for right-side measurements.
                    self.relay_driver_right = ERB08Driver(
                        board_num=1,
                        port_low=erb_port_low,
                        port_high=erb_port_high,
                        simulate=simulate
                    )
                    self.relay_driver_right.initialize()
                    self.log.info("✓ Relay (MCC_ERB) driver initialized")
                except Exception as e:
                    self.log.error(f"✗ Failed to initialize MCC_ERB relay driver: {e}", exc_info=True)
                    self.relay_driver = None  # Clear the partially-initialized driver
                    self.relay_driver_right = None
            else:
                if relay_choice == "MCC_PDIS":
                    self.log.error("✗ PDIS08Driver not available (import failed)")
                else:
                    self.log.error("✗ ERB08Driver not available (import failed)")
            
            # Initialize hipot driver
            if AR3865Driver is not None:
                try:
                    self.hipot_driver = AR3865Driver(
                        resource=hipot_resource,
                        simulate=simulate
                    )
                    self.hipot_driver.initialize()
                    idn = self.hipot_driver.idn()
                    self.log.info(f"✓ Hipot driver initialized: {idn}")
                except Exception as e:
                    self.log.error(f"✗ Failed to initialize hipot driver: {e}", exc_info=True)
                    self.hipot_driver = None  # Clear the partially-initialized driver
            else:
                self.log.error("✗ AR3865Driver not available (import failed)")
            
            # Initialize meter driver based on the same loaded config.
            meter_params = app_settings
            
            # Initialize the selected meter driver
            if meter_choice == "FLUKE287" and Fluke287Driver is not None:
                try:
                    port = meter_params.fluke_port if meter_params else "COM11"
                    timeout = meter_params.fluke_timeout if meter_params else 2.0
                    self.meter_driver = Fluke287Driver(
                        port=port,
                        timeout=timeout,
                        simulate=simulate,
                        logger=self.log
                    )
                    self.meter_driver.initialize()
                    self.log.info(f"✓ Meter driver initialized (Fluke 287 on {port})")
                except Exception as e:
                    self.log.error(f"✗ Failed to initialize Fluke287 meter driver: {e}", exc_info=True)
            elif meter_choice == "UT61E" and UT61EDriver is not None:
                try:
                    vendor_id = meter_params.ut61e_vendor_id if meter_params else 0x1a86
                    product_id = meter_params.ut61e_product_id if meter_params else 0xe429
                    serial_number = meter_params.ut61e_serial_number if meter_params else None
                    self.meter_driver = UT61EDriver(
                        vendor_id=vendor_id,
                        product_id=product_id,
                        serial_number=serial_number,
                        simulate=simulate,
                        logger=self.log
                    )
                    self.meter_driver.initialize()
                    self.log.info(f"✓ Meter driver initialized (UT61E VID={hex(vendor_id)} PID={hex(product_id)})")
                except Exception as e:
                    self.log.error(f"✗ Failed to initialize UT61E meter driver: {e}", exc_info=True)
            else:
                if meter_choice == "FLUKE287":
                    self.log.error("✗ Fluke287Driver not available (import failed)")
                else:
                    self.log.error("✗ UT61EDriver not available (import failed)")
            
            self.log.info("Test modules will be discovered at runtime from programs/*/test_<order>_*.py")
        else:
            self.log.info("TestRunner using SIMULATE mode (simulate=True in __init__)")

    # =========================================================================
    # HARDWARE MANAGEMENT
    # =========================================================================

    def _reset_hardware(self) -> None:
        """
        Reset all hardware to safe state after test completion.
        Opens all relays and resets hipot instrument.
        """
        # Open all relays
        if self.relay_driver:
            try:
                self.log.info("Resetting hardware: Opening all relays")
                self.relay_driver.all_off()
            except Exception as e:
                self.log.error(f"Failed to open relays during reset: {e}", exc_info=True)

        # Open all right-side relays when a separate right board is configured
        if self.relay_driver_right and self.relay_driver_right is not self.relay_driver:
            try:
                self.log.info("Resetting hardware: Opening all right-side relays")
                self.relay_driver_right.all_off()
            except Exception as e:
                self.log.error(f"Failed to open right-side relays during reset: {e}", exc_info=True)
        
        # Reset hipot instrument when available
        if self.hipot_driver:
            try:
                self.log.info("Resetting hardware: Resetting hipot instrument")
                if hasattr(self.hipot_driver, "reset"):
                    self.hipot_driver.reset()
            except Exception as e:
                self.log.error(f"Failed to reset hipot during cleanup: {e}", exc_info=True)
        
        self.log.info("Hardware reset complete")

    # =========================================================================
    # MODULE & TEST DISCOVERY
    # =========================================================================

    def _select_hypot_file_index(self, work_order: str, part_number: str) -> int:
        """
        Decide which instrument test file to use.

        Current rule: Always return 1 when WO/PN have any input.
        We'll add if/else mapping later per your logic.
        """
        # Inspect the operator-selected configuration when available.
        # If the operator selected 440V or 480V use FL 2 on the hipot instrument.
        try:
            cfg = getattr(self, "_selected_config", None)
            if cfg and isinstance(cfg, dict):
                voltage = cfg.get("voltage")
                if voltage is not None:
                    try:
                        v = int(voltage)
                        if v in (440, 480):
                            return 2
                    except Exception:
                        pass
        except Exception:
            pass
        return 1

    def _get_element_type(self, part_number: str) -> str:
        """
        Detect element type from part number.
        Returns one of: "208", "220", "230", "480", or "unknown"
        """
        if not part_number:
            return "unknown"
        
        pn_upper = str(part_number).strip().upper()
        
        # Check for element type in part number
        if "480" in pn_upper:
            return "480"
        elif "230" in pn_upper:
            return "230"
        elif "220" in pn_upper:
            return "220"
        elif "208" in pn_upper:
            return "208"
        
        return "unknown"

    def _should_run_multiple_hipot_iterations(self, part_number: str) -> bool:
        """
        Determine if this part number should run 5 iterations of hipot test.
        Returns True for 208, 220, 230 elements.
        Returns False for 480 and unknown elements (single test).
        """
        element_type = self._get_element_type(part_number)
        return element_type in ("208", "220", "230")

    # Fallback module lists for PyInstaller frozen environments
    # pkgutil.iter_modules() doesn't work reliably in frozen apps, so we
    # maintain explicit lists of test modules that get bundled.
    _FROZEN_HIPOT_MODULES = [
        "element_tester.programs.hipot_test.test_1_hypot",
    ]
    _FROZEN_MEASUREMENT_MODULES = [
        "element_tester.programs.measurement_test.test_1_leftpin1to6",
        "element_tester.programs.measurement_test.test_2_leftpin2to5",
        "element_tester.programs.measurement_test.test_3_leftpin3to4",
        "element_tester.programs.measurement_test.test_4_rightpin1to6",
        "element_tester.programs.measurement_test.test_5_rightpin2to5",
        "element_tester.programs.measurement_test.test_6_rightpin3to4",
    ]

    def _discover_numbered_test_modules(self, package_name: str) -> list[str]:
        """
        Discover package modules named test_<order>_<name>.py and return fully
        qualified module names sorted by <order> then module name.
        
        When running in a PyInstaller frozen environment, falls back to a
        predefined list since pkgutil.iter_modules() doesn't work reliably.
        """
        # Check if running in PyInstaller frozen environment
        is_frozen = getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS')
        
        try:
            package = importlib.import_module(package_name)
        except Exception as e:
            self.log.error(f"Failed to import package {package_name}: {e}", exc_info=True)
            return []

        package_paths = getattr(package, "__path__", None)
        
        # Try normal discovery first
        numbered: list[tuple[int, str]] = []
        if package_paths:
            for mod in pkgutil.iter_modules(package_paths):
                name = mod.name
                if "measurement_test" in package_name:
                    match = re.match(r"^test_(\d+)_(leftpin|rightpin)", name)
                else:
                    match = re.match(r"^test_(\d+)_", name)
                if not match:
                    continue
                order = int(match.group(1))
                numbered.append((order, name))
        
        # If no modules found and we're frozen, use fallback lists
        if not numbered and is_frozen:
            self.log.info(f"Using frozen fallback module list for {package_name}")
            if "hipot_test" in package_name:
                return self._FROZEN_HIPOT_MODULES
            elif "measurement_test" in package_name:
                return self._FROZEN_MEASUREMENT_MODULES
        
        # If still no modules found, log warning
        if not numbered:
            self.log.warning(f"Package {package_name} has no __path__ or no test modules discovered")
            return []

        if "measurement_test" in package_name:
            measurement_order = {
                "test_1_leftpin1to6": 0,
                "test_2_leftpin2to5": 1,
                "test_3_leftpin3to4": 2,
                "test_4_rightpin1to6": 3,
                "test_5_rightpin2to5": 4,
                "test_6_rightpin3to4": 5,
            }
            numbered.sort(key=lambda item: (measurement_order.get(item[1], 999), item[1]))
        else:
            numbered.sort(key=lambda item: (item[0], item[1]))
        return [f"{package_name}.{name}" for _, name in numbered]

    def _load_test_callable(
        self,
        module_name: str,
    ) -> Optional[Callable[[dict[str, object], dict[str, object], logging.Logger], object]]:
        """Load module and return its run_test callable if available."""
        try:
            module = importlib.import_module(module_name)
            run_test = getattr(module, "run_test", None)
            if callable(run_test):
                return run_test
            self.log.error(f"Module {module_name} does not expose callable run_test")
            return None
        except Exception as e:
            self.log.error(f"Failed to load test module {module_name}: {e}", exc_info=True)
            return None

    # =========================================================================
    # PUBLIC ENTRY POINT
    # =========================================================================

    def run_full_sequence(
        self,
        ui: MainTestWindow,
        work_order: str,
        part_number: str,
    ) -> Tuple[bool, str]:
        """
        Top-level: decides which branch to run, logs results.
        """

        wo = work_order.strip()
        pn = part_number.strip()

        # Ensure a configuration has been selected. Some callers may not show
        # the configuration dialog before calling `run_full_sequence()`; in
        # that case open the dialog here so the full flow (scanning ->
        # configuration -> testing) is preserved.
        if not getattr(self, "_selected_config", None):
            try:
                from element_tester.system.ui.configuration_ui import ConfigurationWindow
                cfg = ConfigurationWindow.get_configuration(None, wo, pn)
                if cfg is None:
                    # Operator cancelled configuration
                    return False, "Operator cancelled configuration"
                # cfg is (voltage, wattage, (rmin, rmax)) or (v, w)
                v = int(cfg[0])
                w = int(cfg[1])
                selected = {"voltage": v, "wattage": w}
                if len(cfg) > 2 and isinstance(cfg[2], (list, tuple)) and len(cfg[2]) == 2:
                    selected["resistance_range"] = (float(cfg[2][0]), float(cfg[2][1]))
                else:
                    selected["resistance_range"] = (0.0, 0.0)
                self._selected_config = selected  # type: ignore[attr-defined]
            except Exception:
                # If configuration dialog can't be shown, proceed without it
                pass

        # Decide simulate/demo mode for THIS RUN ONLY
        # Only use simulate if explicitly requested via WO/PN (TEST TEST) or __init__ flag
        simulate_for_run = should_use_simulate_mode(wo, pn) or self.simulate
        
        self.log.info("Test mode for run: %s (WO=%s PN=%s)", 
                     "SIMULATE" if simulate_for_run else "HARDWARE", wo, pn)

        # Log the mode we're using for this run
        if simulate_for_run:
            self.log.debug("Running in SIMULATE mode for this test")
        else:
            self.log.debug("Running in HARDWARE mode for this test")

        # Start a new test session for logging (creates new ET_ELOV####.txt file)
        cfg = getattr(self, "_selected_config", None)
        start_test_session(
            results_dir=self.results_dir,
            work_order=wo,
            part_number=pn,
            configuration=cfg,
        )

        # CASE 1: Special demo mode: WO == "test" and PN == "test"
        if wo.lower() == "test" and pn.lower() == "test":
            self.log.info("Entering DEMO test sequence (WO=TEST, PN=TEST)")
            ok, msg, hypot_info, meas_info = self._run_demo_sequence(ui, wo, pn)
        else:
            # CASE 2: Normal real/simulated test
            ok, msg, hypot_info, meas_info = self._run_normal_sequence(ui, wo, pn, simulate_for_run)

        # Finalize the test session log file with overall result
        mode = "demo" if wo.lower() == "test" and pn.lower() == "test" else "normal"
        finalize_session(
            overall_pass=ok,
            final_message=f"Mode: {mode} | {msg}",
        )

        return ok, msg

    # =========================================================================
    # INTERNAL TEST SEQUENCES
    # =========================================================================

    def _run_normal_sequence(
        self,
        ui: MainTestWindow,
        wo: str,
        pn: str,
        simulate_for_run: bool = False,
    ) -> Tuple[bool, str, dict, dict]:
        # Prompt operator readiness before starting with Continue/Exit dialog
        ui.hypot_ready()
        QtWidgets.QApplication.processEvents()  # Force UI update
        
        if ContinueExitDialog:
            if not ContinueExitDialog.show_prompt(
                parent=ui,
                title="Ready to Test",
                message="Ready to begin testing?\n\nPress CONTINUE to start or EXIT to cancel."
            ):
                # Operator chose to exit - reset hardware and return to scanning
                self._reset_hardware()
                if hasattr(self, '_return_to_scan_callback') and self._return_to_scan_callback:
                    self._return_to_scan_callback()
                if hasattr(ui, 'close'):
                    ui.close()
                msg = "Operator cancelled before starting tests"
                return False, msg, {"passed": False, "message": msg}, {}
        else:
            # Fallback if widget not available
            if not ui.confirm_ready_to_test():
                msg = "Operator cancelled before starting tests"
                return False, msg, {"passed": False, "message": msg}, {}

        # Full-sequence retry logic: ANY failure restarts from beginning
        hip_detail = {"passed": False, "message": "Hipot test not run", "raw_result": None}
        meas_detail = {}
        cycle_attempt = 0

        while True:
            if cycle_attempt > 0:
                self.log.info(f"FULL TEST retry attempt {cycle_attempt + 1}")
                try:
                    if hasattr(ui, "reset_for_full_retry"):
                        ui.reset_for_full_retry(clear_logs=True)
                    else:
                        ui.update_measurement("L", 0, "Pin 1 to 6: ---", None)
                        ui.update_measurement("L", 1, "Pin 2 to 5: ---", None)
                        ui.update_measurement("L", 2, "Pin 3 to 4: ---", None)
                        ui.update_measurement("R", 0, "Pin 1 to 6: ---", None)
                        ui.update_measurement("R", 1, "Pin 2 to 5: ---", None)
                        ui.update_measurement("R", 2, "Pin 3 to 4: ---", None)
                        QtWidgets.QApplication.processEvents()
                except Exception:
                    QtWidgets.QApplication.processEvents()
                try:
                    ui.append_measurement_log(f"--- Full Sequence Retry Attempt {cycle_attempt + 1} ---")
                except Exception:
                    ui.append_hypot_log(f"--- Full Sequence Retry Attempt {cycle_attempt + 1} ---")
                QtWidgets.QApplication.processEvents()
                self._reset_hardware()
                QtWidgets.QApplication.processEvents()

            meas_ok, meas_msg, meas_detail = self.run_measuring(ui, wo, pn)
            log_measurement_result(
                passed=meas_ok,
                message=meas_msg,
                values=meas_detail.get("values") if meas_detail else None,
            )

            if not meas_ok:
                restart_all = False
                if ContinueExitDialog:
                    restart_all = ContinueExitDialog.show_prompt(
                        parent=ui,
                        title="Measurement Test Failed",
                        message=format_test_failure_message(meas_msg),
                    )
                else:
                    restart_all = ui.confirm_retry_test("Measurement", meas_msg)

                if not restart_all:
                    self._reset_hardware()
                    if hasattr(self, '_return_to_scan_callback') and self._return_to_scan_callback:
                        self._return_to_scan_callback()
                    if hasattr(ui, 'close'):
                        ui.close()
                    return False, f"Measuring failed: {meas_msg} (operator cancelled)", hip_detail, meas_detail

                cycle_attempt += 1
                continue

            # Pre-load hipot file index after measurements complete
            # This ensures the correct test file is selected before hipot starts
            file_index = self._select_hypot_file_index(wo, pn)
            if self.hipot_driver and not simulate_for_run:
                try:
                    self.log.info(f"Pre-loading hipot test file index {file_index}")
                    # Access the procedures layer to select the file
                    if hasattr(self.hipot_driver, 'proc') and hasattr(self.hipot_driver.proc, 'cmd'):
                        self.hipot_driver.proc.cmd.cmd_select_file(file_index)
                        self.log.info(f"Hipot file FL {file_index} loaded and ready")
                except Exception as e:
                    self.log.warning(f"Could not pre-load hipot file index {file_index}: {e}")

            hip_ok, hip_msg, hip_detail = self.run_hipot(
                ui,
                wo,
                pn,
                simulate_for_run,
                keep_relay_closed=False,
            )
            log_hipot_result(
                passed=hip_ok,
                message=hip_msg,
                raw_result=hip_detail.get("raw_result") if hip_detail else None,
            )

            if not hip_ok:
                if ContinueRetryExitDialog:
                    while True:
                        result = ContinueRetryExitDialog.show_prompt(
                            parent=ui,
                            title="Hipot Test Failed",
                            message=format_test_failure_message(hip_msg),
                        )

                        if result == ContinueRetryExitDialog.RETRY:
                            ui.append_hypot_log("--- Hipot Troubleshoot Retry ---")
                            QtWidgets.QApplication.processEvents()
                            hip_ok, hip_msg, hip_detail = self.run_hipot(
                                ui,
                                wo,
                                pn,
                                simulate_for_run,
                                keep_relay_closed=False,
                                is_retry=True,
                            )
                            log_hipot_result(
                                passed=hip_ok,
                                message=hip_msg,
                                raw_result=hip_detail.get("raw_result") if hip_detail else None,
                            )
                            # Stay in dialog mode regardless of pass/fail until CONTINUE or EXIT.
                            continue

                        if result == ContinueRetryExitDialog.CONTINUE:
                            cycle_attempt += 1
                            break

                        # EXIT
                        self._reset_hardware()
                        if hasattr(self, '_return_to_scan_callback') and self._return_to_scan_callback:
                            self._return_to_scan_callback()
                        if hasattr(ui, 'close'):
                            ui.close()
                        return False, f"Hipot failed: {hip_msg} (operator cancelled)", hip_detail, meas_detail

                    continue

                restart_all = ui.confirm_retry_test("Hipot", hip_msg)
                if not restart_all:
                    self._reset_hardware()
                    if hasattr(self, '_return_to_scan_callback') and self._return_to_scan_callback:
                        self._return_to_scan_callback()
                    if hasattr(ui, 'close'):
                        ui.close()
                    return False, f"Hipot failed: {hip_msg} (operator cancelled)", hip_detail, meas_detail

                cycle_attempt += 1
                continue

            break

        
        # Both tests passed - show success dialog. Schedule QC printing from the
        # dialog so the sticker is printed ~1s after the dialog is shown.
        if TestPassedDialog:
            try:
                TestPassedDialog.show_passed(parent=ui, work_order=wo, part_number=pn)
            except TypeError:
                # Fallback if older signature present
                TestPassedDialog.show_passed(parent=ui)

        # QC printing is scheduled from the TestPassedDialog to occur
        # ~1 second after the dialog is shown. No additional action needed here.

        # Reset all hardware after successful test
        self._reset_hardware()

        # IMPORTANT: Show scan window BEFORE closing test window
        # This ensures there's always a visible window, preventing Qt event loop exit
        if hasattr(self, '_return_to_scan_callback') and self._return_to_scan_callback:
            self._return_to_scan_callback()
        
        # Now close test window (scan window is already visible)
        if hasattr(ui, 'close'):
            ui.close()
        
        return True, "Hipot + Measuring completed successfully", hip_detail, meas_detail

    # =========================================================================
    # DEMO TEST SEQUENCE (visual only, no hardware)
    # =========================================================================

    def _run_demo_sequence(
        self,
        ui: MainTestWindow,
        wo: str,
        pn: str,
    ) -> Tuple[bool, str, dict, dict]:
        """
        Demo-only visual run with preset values.
        No real hardware activity; just drives the UI.
        """
        # Hypot demo
        ui.hypot_ready()
        ui.append_hypot_log("DEMO: Hypot Ready...")
        time.sleep(1.0)

        ui.hypot_running()
        ui.append_hypot_log("DEMO: Configuring test parameters...")
        time.sleep(1.2)
        ui.append_hypot_log("DEMO: Starting high voltage test...")
        time.sleep(1.5)
        ui.append_hypot_log("DEMO: Monitoring for breakdown...")
        time.sleep(1.0)
        ui.append_hypot_log("DEMO: Ramping down voltage...")
        time.sleep(0.8)

        demo_hipot_pass = True
        ui.hypot_result(demo_hipot_pass)
        ui.append_hypot_log("DEMO: Hipot PASS (simulated).")
        time.sleep(0.5)

        hipot_info = {
            "passed": demo_hipot_pass,
            "message": "Demo Hypot PASS",
            "raw_result": "PASS (demo)",
        }

        # Measuring demo – using your LP/RP style
        demo_meas = {
            "LP1to6": 6,
            "LP2to5": 7,
            "LP3to4": 6,
            "RP1to6": 6,
            "RP2to5": 7,
            "RP3to4": 6,
        }

        # Left - update UI immediately for each measurement
        ui.update_measurement("L", 0, f"Pin 1 to 6: {demo_meas['LP1to6']}", True)
        QtWidgets.QApplication.processEvents()  # Force UI update
        time.sleep(0.6)
        ui.update_measurement("L", 1, f"Pin 1 to 6: {demo_meas['LP2to5']}", True)
        QtWidgets.QApplication.processEvents()  # Force UI update
        time.sleep(0.6)
        ui.update_measurement("L", 2, f"Pin 1 to 6: {demo_meas['LP3to4']}", True)
        QtWidgets.QApplication.processEvents()  # Force UI update
        time.sleep(0.6)

        # Right - update UI immediately for each measurement
        ui.update_measurement("R", 0, f"Pin 1 to 6: {demo_meas['RP1to6']}", True)
        QtWidgets.QApplication.processEvents()  # Force UI update
        time.sleep(0.6)
        ui.update_measurement("R", 1, f"Pin 1 to 6: {demo_meas['RP2to5']}", True)
        QtWidgets.QApplication.processEvents()  # Force UI update
        time.sleep(0.6)
        ui.update_measurement("R", 2, f"Pin 1 to 6: {demo_meas['RP3to4']}", True)
        QtWidgets.QApplication.processEvents()  # Force UI update
        time.sleep(0.4)

        meas_info = {
            "passed": True,
            "message": "Demo measuring PASS",
            "values": demo_meas,
        }

        msg = (
            "DEMO sequence complete. This did not exercise real hardware.\n"
            "WORK ORDER = TEST, PART = TEST."
        )
        return True, msg, hipot_info, meas_info

    # =========================================================================
    # HIPOT TEST EXECUTION
    # =========================================================================

    def run_hipot(
        self,
        ui: MainTestWindow,
        work_order: str,
        part_number: str,
        simulate: bool = False,
        keep_relay_closed: bool = False,
        is_retry: bool = False,
    ) -> Tuple[bool, str, dict]:
        """
        Run the Hipot portion of the test and update the UI.
        Executes numbered test modules in programs/hipot_test.
        
        Args:
            ui: MainTestWindow instance for UI updates
            work_order: Work order identifier
            part_number: Part number identifier
            simulate: Whether to run in simulate mode
            keep_relay_closed: Keep relays closed after test
            is_retry: If True, force single iteration (don't use multi-iteration for 208/220/230)
        
        Returns (passed, message, detail_dict).
        """
        self.log.info(f"HIPOT start | WO={work_order} | PN={part_number}")
        # Defensive checks: ensure UI is present and implements required methods
        if ui is None:
            self.log.error("HIPOT start failed: ui is None")
            return False, "UI not available", {"passed": False}

        try:
            ui.hypot_ready()
        except Exception as e:
            self.log.error(f"HIPOT: ui.hypot_ready() failed: {e}", exc_info=True)
            return False, f"UI error: {e}", {"passed": False}
        time.sleep(0.2)

        ui.hypot_running()
        QtWidgets.QApplication.processEvents()  # Force UI update
        ui.append_hypot_log("Checking Hipot connections...")
        QtWidgets.QApplication.processEvents()  # Force UI update
        time.sleep(0.5)

        if simulate:
            # Simulated behavior
            ui.append_hypot_log("Step 1/5: Reset instrument (SIM)")
            QtWidgets.QApplication.processEvents()
            time.sleep(0.8)
            ui.append_hypot_log("Step 2/5: Configure relay (SIM)")
            QtWidgets.QApplication.processEvents()
            time.sleep(0.8)
            ui.append_hypot_log("Step 3/5: Configure hipot test (SIM)")
            QtWidgets.QApplication.processEvents()
            time.sleep(0.8)
            ui.append_hypot_log("Step 4/5: Execute hipot test (SIM)")
            QtWidgets.QApplication.processEvents()
            time.sleep(1.5)
            ui.append_hypot_log("Step 5/5: Disable relay (SIM)")
            QtWidgets.QApplication.processEvents()
            time.sleep(0.8)
            passed = True
            msg = "Simulated Hipot PASS"
        elif self.hipot_driver is None or self.relay_driver is None:
            # Hardware not available - show error
            error_msg = "Hipot hardware not available!\n\n"
            if self.hipot_driver is None:
                error_msg += f"• {ERROR_HIPOT_INIT_FAILED}\n"
            if self.relay_driver is None:
                error_msg += f"• {ERROR_RELAY_INIT_FAILED}\n"
            error_msg += "\nCheck hardware connections and driver availability."
            
            ui.append_hypot_log("ERROR: Hardware not available")
            QtWidgets.QApplication.processEvents()
            
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.critical(ui, "Hardware Not Available", error_msg)
            
            passed = False
            msg = "Hipot hardware not available"
        else:
            # Real hardware test using ordered numbered modules
            
            # Show warning dialog if running real hardware test
            warning_dialog = None
            if HypotInProgressDialog is not None:
                try:
                    warning_dialog = HypotInProgressDialog.show_during_test(parent=ui)
                except Exception as e:
                    self.log.warning(f"Failed to show hypot warning dialog: {e}")
            
            try:
                module_names = self._discover_numbered_test_modules("element_tester.programs.hipot_test")
                if not module_names:
                    raise RuntimeError("No numbered hipot tests found in programs/hipot_test")

                passed = True
                msg = "PASS"
                drivers = {
                    "relay_driver": self.relay_driver,
                    "hipot_driver": self.hipot_driver,
                }
                
                # Select file index based on work order/part number
                file_index = self._select_hypot_file_index(work_order, part_number)
                self.log.info(f"HIPOT: Running single iteration with file_index={file_index}")
                
                # Set timeout based on file index
                # File index 1 (standard voltage): 4 seconds
                # File index 2 (high voltage 440V/480V): 85 seconds
                if file_index == 2:
                    HIPOT_TEST_DURATION = 85.0
                else:
                    HIPOT_TEST_DURATION = 4.0
                
                RESET_DELAY_AFTER_RESULT = 3.0  # Delay after result for operator awareness

                # Set up UI callback for test module to update the display
                def on_test_ui_update(message: str):
                    """Callback for test module to update UI."""
                    ui.append_hypot_log(message)
                    QtWidgets.QApplication.processEvents()

                # Build config dict with single iteration and UI callback
                config = {
                    "file_index": file_index,
                    "keep_relay_closed": keep_relay_closed,
                    "reset_after_test": True,
                    "total_test_duration_s": HIPOT_TEST_DURATION,
                    "reset_delay_after_result_s": RESET_DELAY_AFTER_RESULT,
                    "iterations": 1,  # Always single iteration
                    "ui_callback": on_test_ui_update,
                }

                # Execute test (iteration logic is now in the test module)
                for module_name in module_names:
                    run_test = self._load_test_callable(module_name)
                    if run_test is None:
                        raise RuntimeError(f"Invalid test module: {module_name}")
                    
                    test_result = cast(tuple[bool, str], run_test(drivers, config, self.log))
                    test_passed, raw_result = test_result
                    passed = bool(test_passed)
                    
                    # Interpret raw result and map to user-friendly error message
                    if not passed:
                        raw_upper = str(raw_result).strip().upper()
                        if "LO LIMIT" in raw_upper or "LOW LIMIT" in raw_upper:
                            msg = HIPOT_LO_LIMIT
                        elif "HI LIMIT" in raw_upper or "HIGH LIMIT" in raw_upper:
                            msg = HIPOT_HI_LIMIT
                        elif "ARC" in raw_upper:
                            msg = HIPOT_ARC
                        elif "CONTINUITY" in raw_upper and "HI LIMIT" in raw_upper:
                            msg = HIPOT_CONTINUITY_HI_LIMIT
                        else:
                            msg = f"Hipot test failed: {raw_result}"
                    else:
                        msg = "PASS"
                
            except Exception as e:
                passed = False
                msg = f"Exception: {e}"
                ui.append_hypot_log(f"ERROR: {e}")
                self.log.error(f"Hipot test failed with exception: {e}", exc_info=True)
            
            finally:
                # Close warning dialog regardless of success/failure
                if warning_dialog is not None:
                    try:
                        self.log.info("HIPOT: Closing warning dialog")
                        warning_dialog.hide()
                        warning_dialog.close()
                        warning_dialog.deleteLater()
                        QtWidgets.QApplication.processEvents()
                        self.log.info("HIPOT: Warning dialog closed successfully")
                    except Exception as e:
                        self.log.warning(f"Failed to close warning dialog: {e}")

        ui.hypot_result(passed)
        QtWidgets.QApplication.processEvents()
        self.log.info(f"HIPOT result | pass={passed} | msg={msg}")
        ui.append_hypot_log(f"Result: {'PASS' if passed else 'FAIL'} ({msg})")
        QtWidgets.QApplication.processEvents()

        detail = {
            "passed": passed,
            "message": msg,
            "raw_result": msg,  # Include raw result for logging
        }
        return passed, msg, detail

    # =========================================================================
    # MEASUREMENT TEST EXECUTION
    # =========================================================================

    def run_measuring(
        self,
        ui: MainTestWindow,
        work_order: str,
        part_number: str,
    ) -> Tuple[bool, str, dict]:
        """
        Run the measuring portion using real meter readings.
        Executes numbered measurement tests from programs/measurement_test.
        """
        self.log.info(f"MEAS start | WO={work_order} | PN={part_number}")

        if not self.simulate and (
            self.meter_driver is None
            or self.relay_driver is None
            or self.relay_driver_right is None
        ):
            # Hardware not available - show error
            error_msg = "Measurement hardware not available!\n\n"
            if self.meter_driver is None:
                error_msg += f"• {ERROR_METER_INIT_FAILED}\n"
            if self.relay_driver is None:
                error_msg += f"• {ERROR_RELAY_INIT_FAILED}\n"
            if self.relay_driver_right is None:
                error_msg += "• Right-side relay board failed to initialize\n"
            error_msg += "\nCheck hardware connections and driver availability."
            
            try:
                ui.append_measurement_log("ERROR: Hardware not available")
            except Exception:
                ui.append_hypot_log("ERROR: Measurement hardware not available")
            QtWidgets.QApplication.processEvents()
            
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.critical(ui, "Hardware Not Available", error_msg)
            
            detail = {
                "passed": False,
                "message": "Measurement hardware not available",
                "values": {},
            }
            return False, "Measurement hardware not available", detail

        relay_driver = self.relay_driver
        relay_driver_right = self.relay_driver_right
        meter_driver = self.meter_driver

        if self.simulate:
            # Simulated readings (only when simulate mode explicitly enabled)
            self.log.info("MEAS: Using simulated values (simulate mode)")
            left_vals = [6.0, 7.0, 6.0]
            right_vals = [6.0, 7.0, 6.0]
            
            # Determine expected resistance range from selected configuration
            cfg = getattr(self, "_selected_config", None)
            rmin = rmax = None
            if cfg and isinstance(cfg, dict):
                rr = cfg.get("resistance_range")
                if isinstance(rr, (list, tuple)) and len(rr) == 2:
                    try:
                        rmin = float(rr[0])
                        rmax = float(rr[1])
                    except Exception:
                        rmin = rmax = None

            # If no range from config, try ConfigurationWindow.RESISTANCE_RANGE
            if rmin is None or rmax is None:
                try:
                    from element_tester.system.ui.configuration_ui import ConfigurationWindow
                    key = None
                    if cfg and isinstance(cfg, dict) and cfg.get("voltage") and cfg.get("wattage"):
                        key = (int(cfg.get("voltage")), int(cfg.get("wattage")))
                    # Fallback to (208, 7000)
                    if key is None or key not in ConfigurationWindow.RESISTANCE_RANGE:
                        key = (208, 7000)
                    if key in ConfigurationWindow.RESISTANCE_RANGE:
                        rmin, rmax = ConfigurationWindow.RESISTANCE_RANGE[key]
                        # Log expected resistance
                        try:
                            ui.append_measurement_log(f"Expected resistance for {key[0]}V/{key[1]}W: {rmin:.1f} - {rmax:.1f} Ω")
                        except Exception:
                            ui.append_hypot_log(f"Expected resistance for {key[0]}V/{key[1]}W: {rmin:.1f} - {rmax:.1f} Ω")
                except Exception:
                    pass

            # Update UI with simulated measurements
            row_names = ["Pin 1 to 6", "Pin 2 to 5", "Pin 3 to 4"]
            for idx in range(3):
                # Left measurement
                l_val = float(left_vals[idx])
                l_pass = None
                if rmin is not None and rmax is not None:
                    l_pass = (rmin <= l_val <= rmax)
                ui.update_measurement("L", idx, f"{row_names[idx]}: {l_val:.2f} Ω", l_pass)
                QtWidgets.QApplication.processEvents()
                try:
                    ui.append_measurement_log(f"Measured {row_names[idx]} LEFT: {l_val:.2f} Ω - {'OK' if l_pass else 'FAIL' if l_pass is False else 'N/A'}")
                except Exception:
                    ui.append_hypot_log(f"Measured row {idx+1} LEFT: {l_val:.2f} Ω")
                time.sleep(0.6)

                # Right measurement
                r_val = float(right_vals[idx])
                r_pass = None
                if rmin is not None and rmax is not None:
                    r_pass = (rmin <= r_val <= rmax)
                ui.update_measurement("R", idx, f"{row_names[idx]}: {r_val:.2f} Ω", r_pass)
                QtWidgets.QApplication.processEvents()
                try:
                    ui.append_measurement_log(f"Measured {row_names[idx]} RIGHT: {r_val:.2f} Ω - {'OK' if r_pass else 'FAIL' if r_pass is False else 'N/A'}")
                except Exception:
                    ui.append_hypot_log(f"Measured row {idx+1} RIGHT: {r_val:.2f} Ω")
                time.sleep(0.6)

            # Store values
            values = {}
            for idx in range(3):
                values[f"LP{idx+1}to6"] = left_vals[idx]
                values[f"RP{idx+1}to6"] = right_vals[idx]

            # Decide overall pass
            if rmin is not None and rmax is not None:
                all_ok = True
                for val in left_vals + right_vals:
                    if val == 0.0 or not (rmin <= val <= rmax):
                        all_ok = False
                        break
                passed = all_ok
                msg = "All measurements within limits" if passed else "Some measurements out of range"
            else:
                passed = True
                msg = "Measurements recorded (no range configured)"

            detail = {
                "passed": passed,
                "message": msg,
                "values": values,
            }

            self.log.info(f"MEAS result | pass={passed} | msg={msg}")
            return passed, msg, detail

        self.log.info("MEAS: Using REAL HARDWARE via numbered module tests")

        resistance_range = None
        cfg = getattr(self, "_selected_config", None)
        if cfg and isinstance(cfg, dict):
            rr = cfg.get("resistance_range")
            if isinstance(rr, (list, tuple)) and len(rr) == 2:
                try:
                    resistance_range = (float(rr[0]), float(rr[1]))
                except Exception:
                    pass

        if resistance_range is None or resistance_range == (0.0, 0.0):
            try:
                from element_tester.system.ui.configuration_ui import ConfigurationWindow
                key = None
                if cfg and isinstance(cfg, dict) and cfg.get("voltage") and cfg.get("wattage"):
                    key = (int(cfg.get("voltage")), int(cfg.get("wattage")))
                if key is None or key not in ConfigurationWindow.RESISTANCE_RANGE:
                    key = (208, 7000)
                if key in ConfigurationWindow.RESISTANCE_RANGE:
                    resistance_range = ConfigurationWindow.RESISTANCE_RANGE[key]
                    try:
                        ui.append_measurement_log(
                            f"Expected resistance for {key[0]}V/{key[1]}W: {resistance_range[0]:.1f} - {resistance_range[1]:.1f} Ω"
                        )
                    except Exception:
                        ui.append_hypot_log(
                            f"Expected resistance for {key[0]}V/{key[1]}W: {resistance_range[0]:.1f} - {resistance_range[1]:.1f} Ω"
                        )
            except Exception as e:
                self.log.warning(f"Could not get resistance range from configuration: {e}")

        module_names = self._discover_numbered_test_modules("element_tester.programs.measurement_test")
        if not module_names:
            detail = {
                "passed": False,
                "message": "No numbered measurement tests found in programs/measurement_test",
                "values": {},
            }
            return False, detail["message"], detail

        left_vals: list[float] = []
        right_vals: list[float] = []
        timeout_occurred = False
        values: dict[str, float] = {}

        try:
            if relay_driver is not None:
                relay_driver.all_off()
            if relay_driver_right is not None and relay_driver_right is not relay_driver:
                relay_driver_right.all_off()
            time.sleep(0.2)
        except Exception as e:
            self.log.error(f"MEAS: Failed to open all relays: {e}", exc_info=True)

        try:
            if meter_driver is not None:
                meter_driver.flush_buffer()
        except Exception as e:
            self.log.error(f"MEAS: Failed to flush initial meter buffer: {e}", exc_info=True)

        drivers = {
            "relay_driver": relay_driver,
            "relay_driver_left": relay_driver,
            "relay_driver_right": relay_driver_right,
            "meter_driver": meter_driver,
        }
        
        # Load measurement timing settings from config
        meas_settings = {}
        if get_measurement_settings_from_config is not None:
            try:
                meas_settings = get_measurement_settings_from_config()
                self.log.info(f"Measurement settings loaded: {meas_settings}")
            except Exception as e:
                self.log.warning(f"Failed to load measurement settings from config, using defaults: {e}")
        
        # Use config values or defaults
        timeout_per_position_s = meas_settings.get("timeout_per_position_s", 30.0)
        meter_read_attempt_delay_s = meas_settings.get("meter_read_attempt_delay_s", 0.5)
        
        config = {
            "ui": ui,
            "resistance_range": resistance_range,
            "timeout_per_position_s": timeout_per_position_s,
            "meter_read_attempt_delay_s": meter_read_attempt_delay_s,
            "simulate": False,
        }

        for module_name in module_names:
            run_test = self._load_test_callable(module_name)
            if run_test is None:
                detail = {
                    "passed": False,
                    "message": f"Invalid measurement test module: {module_name}",
                    "values": values,
                }
                return False, detail["message"], detail

            try:
                result = cast(dict[str, object], run_test(drivers, config, self.log))
                side = str(result.get("side", "")).upper()
                left_reading_valid = bool(result.get("left_reading_valid", result.get("reading_valid", False)))
                right_reading_valid = bool(result.get("right_reading_valid", result.get("reading_valid", False)))

                raw_left = result.get("left_value", result.get("value", 0.0))
                raw_right = result.get("right_value", result.get("value", 0.0))

                if isinstance(raw_left, (int, float, str)):
                    measured_left = float(raw_left)
                else:
                    measured_left = 0.0

                if isinstance(raw_right, (int, float, str)):
                    measured_right = float(raw_right)
                else:
                    measured_right = 0.0

                pin_suffix = str(result.get("pin_suffix", ""))

                left_timed_out = bool(result.get("left_timed_out", result.get("timed_out", False)))
                right_timed_out = bool(result.get("right_timed_out", result.get("timed_out", False)))

                if not left_reading_valid:
                    measured_left = 0.0
                    timeout_occurred = left_timed_out or timeout_occurred

                if not right_reading_valid:
                    measured_right = 0.0
                    timeout_occurred = right_timed_out or timeout_occurred

                if pin_suffix:
                    if side == "L":
                        left_vals.append(measured_left)
                        values[f"LP{pin_suffix}"] = measured_left
                    elif side == "R":
                        right_vals.append(measured_right)
                        values[f"RP{pin_suffix}"] = measured_right
                    else:
                        # Backward compatibility for dual-side test modules.
                        left_vals.append(measured_left)
                        right_vals.append(measured_right)
                        values[f"LP{pin_suffix}"] = measured_left
                        values[f"RP{pin_suffix}"] = measured_right
            except Exception as e:
                self.log.error(f"MEAS: Numbered test failed in {module_name}: {e}", exc_info=True)
                detail = {
                    "passed": False,
                    "message": f"Measurement test exception: {e}",
                    "values": values,
                }
                try:
                    if relay_driver is not None:
                        relay_driver.all_off()
                    if relay_driver_right is not None and relay_driver_right is not relay_driver:
                        relay_driver_right.all_off()
                except Exception:
                    pass
                return False, str(e), detail

        if timeout_occurred:
            passed = False
            msg = MEASUREMENT_TIMEOUT
        elif len(left_vals) == 0 or len(right_vals) == 0:
            passed = False
            msg = "No measurements were completed - check hardware and connections"
            self.log.error("MEAS: No measurements completed!")
        elif resistance_range is not None:
            rmin, rmax = resistance_range
            all_ok = True
            failed_measurements = []
            pin_names = ["1to6", "2to5", "3to4"]
            for idx, pin_suffix in enumerate(pin_names):
                left_pin_label = f"LP{pin_suffix}"
                right_pin_label = f"RP{pin_suffix}"
                left_val = left_vals[idx]
                right_val = right_vals[idx]

                if left_val == 0.0:
                    all_ok = False
                    failed_measurements.append(f"{left_pin_label} (failed/timeout)")
                elif not (rmin <= left_val <= rmax):
                    all_ok = False
                    failed_msg = format_error(
                        MEASUREMENT_OUT_OF_TOLERANCE,
                        pin_config=left_pin_label,
                        value=left_val,
                        min_spec=rmin,
                        max_spec=rmax,
                    )
                    failed_measurements.append(failed_msg)

                if right_val == 0.0:
                    all_ok = False
                    failed_measurements.append(f"{right_pin_label} (failed/timeout)")
                elif not (rmin <= right_val <= rmax):
                    all_ok = False
                    failed_msg = format_error(
                        MEASUREMENT_OUT_OF_TOLERANCE,
                        pin_config=right_pin_label,
                        value=right_val,
                        min_spec=rmin,
                        max_spec=rmax,
                    )
                    failed_measurements.append(failed_msg)
            passed = all_ok
            if not passed:
                msg = "<br>".join(failed_measurements)
            else:
                msg = "All measurements within limits"
        else:
            passed = True
            msg = "Measurements recorded (no range configured)"

        detail = {
            "passed": passed,
            "message": msg,
            "values": values,
        }

        self.log.info(f"MEAS result | pass={passed} | msg={msg}")
        return passed, msg, detail


# =============================================================================
# ENTRY POINT (when run as main script)
# =============================================================================

if __name__ == "__main__":
    import sys
    import argparse
    from PyQt6 import QtWidgets
    from element_tester.system.ui.scanning import ScanWindow

    parser = argparse.ArgumentParser(description="Run Element Tester UI")
    parser.add_argument("--simulate", action="store_true", help="Run in simulate mode (no hardware)")
    args, unknown = parser.parse_known_args()

    app = QtWidgets.QApplication(sys.argv)

    # Force dark mode for the application - this affects child processes like Notepad
    # Set Windows app to prefer dark mode via registry
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE)
            # AppsUseLightTheme: 0 = Dark, 1 = Light
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, 0)
            winreg.CloseKey(key)
        except Exception:
            pass
    except Exception:
        pass

    # Apply dark palette to PyQt6 application
    from PyQt6.QtGui import QPalette, QColor
    from PyQt6.QtCore import Qt
    dark_palette = QPalette()
    dark_palette.setColor(QPalette.ColorRole.Window, QColor(53, 53, 53))
    dark_palette.setColor(QPalette.ColorRole.WindowText, QColor(255, 255, 255))
    dark_palette.setColor(QPalette.ColorRole.Base, QColor(35, 35, 35))
    dark_palette.setColor(QPalette.ColorRole.AlternateBase, QColor(53, 53, 53))
    dark_palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(25, 25, 25))
    dark_palette.setColor(QPalette.ColorRole.ToolTipText, QColor(255, 255, 255))
    dark_palette.setColor(QPalette.ColorRole.Text, QColor(255, 255, 255))
    dark_palette.setColor(QPalette.ColorRole.Button, QColor(53, 53, 53))
    dark_palette.setColor(QPalette.ColorRole.ButtonText, QColor(255, 255, 255))
    dark_palette.setColor(QPalette.ColorRole.BrightText, QColor(255, 0, 0))
    dark_palette.setColor(QPalette.ColorRole.Link, QColor(42, 130, 218))
    dark_palette.setColor(QPalette.ColorRole.Highlight, QColor(42, 130, 218))
    dark_palette.setColor(QPalette.ColorRole.HighlightedText, QColor(35, 35, 35))
    app.setPalette(dark_palette)
    app.setStyleSheet("QToolTip { color: #ffffff; background-color: #2a82da; border: 1px solid white; }")

    # Default to hardware mode; enable simulate only when --simulate provided.
    runner = TestRunner(simulate=bool(args.simulate))

    # Keep persistent references to prevent GC closing windows
    class _WindowHolder:
        main: Optional[MainTestWindow] = None
        scan: Optional[ScanWindow] = None
    window_refs = _WindowHolder()

    def show_scan_window():
        """Show or create the scanning window."""
        if window_refs.scan is None:
            scan = ScanWindow()
            scan.scanCompleted.connect(on_scan_completed)
            window_refs.scan = scan
        window_refs.scan.show()
        window_refs.scan.raise_()
        window_refs.scan.activateWindow()

    def on_scan_completed(wo: str, pn: str):
        # Hide scanning window and show configuration dialog first
        if window_refs.scan:
            window_refs.scan.hide()

        # Show configuration UI to choose voltage/wattage
        try:
            from element_tester.system.ui.configuration_ui import ConfigurationWindow
        except Exception:
            ConfigurationWindow = None

        selected: dict | None = None
        if ConfigurationWindow is not None:
            cfg = ConfigurationWindow.get_configuration(None, wo, pn)
            if cfg is None:
                # User cancelled configuration - return to scanning with cleared fields
                show_scan_window()
                return
            if cfg is not None:
                # cfg may be (voltage, wattage) or (voltage, wattage, (rmin, rmax))
                v = int(cfg[0])
                w = int(cfg[1])
                selected: dict = {"voltage": v, "wattage": w}
                if len(cfg) > 2 and isinstance(cfg[2], (list, tuple)) and len(cfg[2]) == 2:
                    try:
                        rmin = float(cfg[2][0])
                        rmax = float(cfg[2][1])
                        selected["resistance_range"] = (rmin, rmax)
                    except Exception:
                        selected["resistance_range"] = (0.0, 0.0)

        # Store selected config on runner for later use
        runner._selected_config = selected  # type: ignore[attr-defined]

        # Now create and show main testing window
        main = MainTestWindow()
        main.show()
        # Persist reference so the window isn't garbage collected
        window_refs.main = main
        # Also store on runner for easy access elsewhere if needed
        runner._main_window = main  # type: ignore[attr-defined]

        # Optionally show the chosen settings in the hypot log
        if selected:
            # Write selected config and resistance range into the measurement log
            try:
                main.append_measurement_log(f"Selected config: {selected['voltage']}V, {selected['wattage']}W")
            except Exception:
                main.append_hypot_log(f"Selected config: {selected['voltage']}V, {selected['wattage']}W")

            # Also show resistance range if provided by the configuration dialog
            rr = selected.get("resistance_range")
            if rr is not None and isinstance(rr, (list, tuple)) and len(rr) == 2:
                rmin, rmax = rr
                if rmin == 0.0 and rmax == 0.0:
                    try:
                        main.append_measurement_log(f"Resistance range: not configured for {selected['voltage']} V / {selected['wattage']} W")
                    except Exception:
                        main.append_hypot_log(f"Resistance range: not configured for {selected['voltage']} V / {selected['wattage']} W")
                else:
                    try:
                        main.append_measurement_log(f"Expected resistance: {rmin:.1f} - {rmax:.1f} Ω")
                    except Exception:
                        main.append_hypot_log(f"Expected resistance: {rmin:.1f} - {rmax:.1f} Ω")

        # Set return-to-scan callback on runner
        runner._return_to_scan_callback = show_scan_window  # type: ignore[attr-defined]

        # Start the run (simulate decision already made in run_full_sequence)
        runner.run_full_sequence(main, wo, pn)

    # Show initial scan window
    show_scan_window()
    sys.exit(app.exec())
