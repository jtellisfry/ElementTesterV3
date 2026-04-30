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

    Default rule: WO == "00000" and PN == "0000000" (case-insensitive).
    Add other tuples to TEST_COMBOS below when you want other shortcuts.
    """
    if not work_order or not part_number:
        return False
    wo = work_order.strip().lower()
    pn = part_number.strip().lower()

    TEST_COMBOS = {
        ("00000", "0000000"),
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
    - Special flow: if WO == '00000' and PN == '0000000' -> demo-only visual run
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
            # Use executable-local data directory for frozen builds, source-local for dev runs.
            if getattr(sys, "frozen", False):
                data_dir = Path(sys.executable).resolve().parent / "data" / "results"
            else:
                data_dir = Path(__file__).resolve().parents[4] / "data" / "results"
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
        self._selected_tests: dict[str, bool] | None = None
        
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
            testing_configuration = getattr(self, "_selected_config", None)
            if testing_configuration and isinstance(testing_configuration, dict):
                voltage = testing_configuration.get("voltage")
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
        """Load module and return its run_iteration_test or run_test callable if available."""
        try:
            module = importlib.import_module(module_name)

            run_iteration_test = getattr(module, "run_iteration_test", None)
            if callable(run_iteration_test):
                return run_iteration_test

            run_test = getattr(module, "run_test", None)
            if callable(run_test):
                return run_test

            self.log.error(f"Module {module_name} does not expose run_iteration_test or run_test")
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
        # Only use simulate if explicitly requested via WO/PN (00000/0000000) or __init__ flag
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

        # CASE 1: Special demo mode: WO == "00000" and PN == "0000000"
        if wo.lower() == "00000" and pn.lower() == "0000000":
            self.log.info("Entering DEMO test sequence (WO=00000, PN=0000000)")
            ok, msg, hypot_info, meas_info = self._run_demo_sequence(ui, wo, pn)
        else:
            # CASE 2: Normal real/simulated test
            ok, msg, hypot_info, meas_info = self._run_normal_sequence(ui, wo, pn, simulate_for_run)

        # Finalize the test session log file with overall result
        mode = "demo" if wo.lower() == "00000" and pn.lower() == "0000000" else "normal"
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

            # THIS IS WHERE IT STARTS TO RUN THE MEASURING TEST =====================================
            meas_allpassed, meas_msg, meas_detail = self.run_measuring(ui, wo, pn)

            # LOGS THE RESULT FROM THE self.run_measuring() function
            log_measurement_result(
                passed=meas_allpassed,
                message=meas_msg,
                values=meas_detail.get("values") if meas_detail else None,
            )

            if not meas_allpassed:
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

            # THIS IS WHERE IT RUNS THE HIPOT TEST AND THEN LOGS THE RESULTS =====================================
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
            "WORK ORDER = 00000, PART = 0000000."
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

        # Prepare drivers dictionary
        drivers = {
            "relay_driver": self.relay_driver,
            "hipot_driver": self.hipot_driver,
        }

        # Get testing configuration
        testing_configuration = getattr(self, "_selected_config", None)

        # Call the centralized hipot function
        from element_tester.programs.hipot_test import run_all_hypot_tests
        return run_all_hypot_tests(
            ui=ui,
            work_order=work_order,
            part_number=part_number,
            drivers=drivers,
            testing_configuration=testing_configuration,
            simulate=simulate,
            keep_relay_closed=keep_relay_closed,
            is_retry=is_retry,
            selected_tests=self._selected_tests,
            logger=self.log,
        )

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

        # Prepare drivers dictionary
        drivers = {
            "relay_driver": self.relay_driver,
            "relay_driver_left": self.relay_driver,
            "relay_driver_right": self.relay_driver_right,
            "meter_driver": self.meter_driver,
        }

        # Get testing configuration
        testing_configuration = getattr(self, "_selected_config", None)

        # Call the centralized measurement function
        from element_tester.programs.measurement_test import run_all_measurements
        return run_all_measurements(
            ui=ui,
            work_order=work_order,
            part_number=part_number,
            drivers=drivers,
            testing_configuration=testing_configuration,
            simulate=self.simulate,
            selected_tests=self._selected_tests,
            logger=self.log,
        )

    # =========================================================================
    # TEST SELECTION
    # =========================================================================

    def set_test_selection(self, selection: dict[str, bool] | None) -> None:
        """Store the selected test modules for the current run."""
        if selection is None:
            return
        self._selected_tests = selection
        selected_names = [name for name, enabled in selection.items() if enabled]
        self.log.info("Saved selected tests: %s", selected_names)

    def test_selection(self) -> dict[str, bool] | None:
        """
        Allow user to select/deselect available tests from both measurement_test 
        and hipot_test packages.
        
        Returns:
            Dictionary mapping test module names to boolean selection status,
            or None if the user cancelled selection.
        """
        self.log.info("Starting test selection dialog")
        
        # Discover all available tests
        measurement_tests = self._discover_numbered_test_modules("element_tester.programs.measurement_test")
        hipot_tests = self._discover_numbered_test_modules("element_tester.programs.hipot_test")
        
        current_selection = self._selected_tests or {}
        all_tests = {}
        
        # Add measurement tests
        for test_module in measurement_tests:
            # Extract readable name from module path
            module_name = test_module.split('.')[-1]  # e.g., "test_1_leftpin1to6"
            readable_name = module_name.replace('test_', '').replace('_', ' ').title()
            all_tests[test_module] = {
                'name': readable_name,
                'type': 'measurement',
                'selected': current_selection.get(test_module, True)
            }
        
        # Add hipot tests
        for test_module in hipot_tests:
            # Extract readable name from module path
            module_name = test_module.split('.')[-1]  # e.g., "test_1_hypot"
            readable_name = module_name.replace('test_', '').replace('_', ' ').title()
            all_tests[test_module] = {
                'name': readable_name,
                'type': 'hipot',
                'selected': current_selection.get(test_module, True)
            }
        
        # Create selection dialog
        from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QPushButton, QGroupBox, QScrollArea, QWidget, QFrame, QButtonGroup
        from PyQt6.QtCore import Qt
        
        dialog = QDialog()
        dialog.setWindowTitle("Test Selection")
        dialog.setModal(True)
        dialog.resize(600, 700)
        
        layout = QVBoxLayout(dialog)
        
        # Title
        title_label = QLabel("Select Tests to Run")
        title_label.setStyleSheet("font-size: 14pt; font-weight: bold; margin-bottom: 10px;")
        layout.addWidget(title_label)
        
        # Instructions
        instructions = QLabel("Check the tests you want to run. Use the group buttons to quickly select/deselect entire categories.")
        instructions.setWordWrap(True)
        instructions.setStyleSheet("margin-bottom: 10px; color: #666;")
        layout.addWidget(instructions)
        
        # Scroll area for test checkboxes
        scroll_area = QScrollArea()
        scroll_widget = QWidget()
        scroll_layout = QVBoxLayout(scroll_widget)
        
        # Store checkboxes for easy access
        all_checkboxes = []
        
        # Group measurement tests
        if measurement_tests:
            measurement_group = QGroupBox("Measurement Tests")
            measurement_group.setStyleSheet("QGroupBox { font-weight: bold; }")
            measurement_layout = QVBoxLayout(measurement_group)
            
            # Group control buttons
            group_controls = QHBoxLayout()
            select_meas_btn = QPushButton("Select All")
            select_meas_btn.setMaximumWidth(80)
            deselect_meas_btn = QPushButton("Deselect All") 
            deselect_meas_btn.setMaximumWidth(80)
            
            group_controls.addWidget(QLabel("Measurement:"))
            group_controls.addWidget(select_meas_btn)
            group_controls.addWidget(deselect_meas_btn)
            group_controls.addStretch()
            measurement_layout.addLayout(group_controls)
            
            # Add separator
            separator = QFrame()
            separator.setFrameShape(QFrame.Shape.HLine)
            separator.setFrameShadow(QFrame.Shadow.Sunken)
            measurement_layout.addWidget(separator)
            
            # Add individual test checkboxes
            measurement_checkboxes = []
            for test_module, test_info in all_tests.items():
                if test_info['type'] == 'measurement':
                    checkbox = QCheckBox(f"• {test_info['name']}")
                    checkbox.setChecked(test_info['selected'])
                    checkbox.setToolTip(f"Module: {test_module.split('.')[-1]}")
                    checkbox.test_module = test_module
                    measurement_layout.addWidget(checkbox)
                    measurement_checkboxes.append(checkbox)
                    all_checkboxes.append(checkbox)
            
            # Connect group buttons
            select_meas_btn.clicked.connect(lambda: self._set_group_selection(measurement_checkboxes, True))
            deselect_meas_btn.clicked.connect(lambda: self._set_group_selection(measurement_checkboxes, False))
            
            scroll_layout.addWidget(measurement_group)
        
        # Group hipot tests
        if hipot_tests:
            hipot_group = QGroupBox("Hipot Tests")
            hipot_group.setStyleSheet("QGroupBox { font-weight: bold; }")
            hipot_layout = QVBoxLayout(hipot_group)
            
            # Group control buttons
            group_controls = QHBoxLayout()
            select_hipot_btn = QPushButton("Select All")
            select_hipot_btn.setMaximumWidth(80)
            deselect_hipot_btn = QPushButton("Deselect All")
            deselect_hipot_btn.setMaximumWidth(80)
            
            group_controls.addWidget(QLabel("Hipot:"))
            group_controls.addWidget(select_hipot_btn)
            group_controls.addWidget(deselect_hipot_btn)
            group_controls.addStretch()
            hipot_layout.addLayout(group_controls)
            
            # Add separator
            separator = QFrame()
            separator.setFrameShape(QFrame.Shape.HLine)
            separator.setFrameShadow(QFrame.Shadow.Sunken)
            hipot_layout.addWidget(separator)
            
            # Add individual test checkboxes
            hipot_checkboxes = []
            for test_module, test_info in all_tests.items():
                if test_info['type'] == 'hipot':
                    checkbox = QCheckBox(f"• {test_info['name']}")
                    checkbox.setChecked(test_info['selected'])
                    checkbox.setToolTip(f"Module: {test_module.split('.')[-1]}")
                    checkbox.test_module = test_module
                    hipot_layout.addWidget(checkbox)
                    hipot_checkboxes.append(checkbox)
                    all_checkboxes.append(checkbox)
            
            # Connect group buttons
            select_hipot_btn.clicked.connect(lambda: self._set_group_selection(hipot_checkboxes, True))
            deselect_hipot_btn.clicked.connect(lambda: self._set_group_selection(hipot_checkboxes, False))
            
            scroll_layout.addWidget(hipot_group)
        
        scroll_area.setWidget(scroll_widget)
        scroll_area.setWidgetResizable(True)
        layout.addWidget(scroll_area)
        
        # Global control buttons
        global_controls = QHBoxLayout()
        global_select_all = QPushButton("Select All Tests")
        global_select_all.setStyleSheet("font-weight: bold;")
        global_deselect_all = QPushButton("Deselect All Tests")
        global_deselect_all.setStyleSheet("font-weight: bold;")
        
        global_controls.addWidget(global_select_all)
        global_controls.addWidget(global_deselect_all)
        global_controls.addStretch()
        layout.addLayout(global_controls)
        
        # Connect global buttons
        global_select_all.clicked.connect(lambda: self._set_group_selection(all_checkboxes, True))
        global_deselect_all.clicked.connect(lambda: self._set_group_selection(all_checkboxes, False))
        
        # Bottom buttons
        button_layout = QHBoxLayout()
        
        # Status label
        status_label = QLabel(f"Tests selected: {sum(1 for cb in all_checkboxes if cb.isChecked())} / {len(all_checkboxes)}")
        status_label.setStyleSheet("font-weight: bold;")
        button_layout.addWidget(status_label)
        
        button_layout.addStretch()
        
        ok_btn = QPushButton("Run Selected Tests")
        ok_btn.setDefault(True)
        ok_btn.setStyleSheet("font-weight: bold; padding: 8px 16px;")
        ok_btn.clicked.connect(dialog.accept)
        
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(dialog.reject)
        
        button_layout.addWidget(ok_btn)
        button_layout.addWidget(cancel_btn)
        
        layout.addLayout(button_layout)
        
        # Update status when checkboxes change
        def update_status():
            selected_count = sum(1 for cb in all_checkboxes if cb.isChecked())
            status_label.setText(f"Tests selected: {selected_count} / {len(all_checkboxes)}")
        
        for checkbox in all_checkboxes:
            checkbox.stateChanged.connect(update_status)
        
        # Execute dialog
        if dialog.exec() == QDialog.DialogCode.Accepted:
            # Collect selections
            result = {}
            for checkbox in all_checkboxes:
                result[checkbox.test_module] = checkbox.isChecked()
            
            selected_count = sum(result.values())
            self.log.info(f"Test selection completed: {selected_count}/{len(result)} tests selected")
            return result
        else:
            # User cancelled - preserve previous selection state
            self.log.info("Test selection cancelled by user")
            return None
    
    def _set_group_selection(self, checkboxes, select: bool):
        """Helper method to select/deselect a group of checkboxes."""
        for checkbox in checkboxes:
            checkbox.setChecked(select)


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
    parser.add_argument("--select-tests", action="store_true", help="Show the test selection dialog and exit")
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

    if args.select_tests:
        selection = runner.test_selection()
        if selection is None:
            print("Test selection cancelled.")
            sys.exit(0)
        print("Selected tests:")
        for module_name, selected in selection.items():
            print(f"  {module_name}: {'selected' if selected else 'deselected'}")
        sys.exit(0)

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

    def open_test_selection():
        selection = runner.test_selection()
        if selection is None:
            return
        runner.set_test_selection(selection)
        if window_refs.main is not None:
            window_refs.main.append_measurement_log(
                f"Selected tests: {sum(selection.values())}/{len(selection)}"
            )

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
        main.set_settings_callback(open_test_selection)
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
            selected_resistance_range = selected.get("resistance_range")
            if selected_resistance_range is not None and isinstance(selected_resistance_range, (list, tuple)) and len(selected_resistance_range) == 2:
                rmin, rmax = selected_resistance_range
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
