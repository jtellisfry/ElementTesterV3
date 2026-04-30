# ============================================================================
# element_tester.programs.measurement_test
# ============================================================================
#
# Measurement test execution module.
#
# PURPOSE:
# - Execute all resistance measurements for heating elements
# - Handle both real hardware and simulation modes
# - Return comprehensive test results
# ============================================================================

import logging
import time
from typing import Any, Dict, Tuple

from PyQt6 import QtWidgets


def run_all_measurements(
    ui: Any,  # MainTestWindow
    work_order: str,
    part_number: str,
    drivers: Dict[str, Any],
    testing_configuration: Dict[str, Any] | None,
    simulate: bool = False,
    selected_tests: Dict[str, bool] | None = None,
    logger: logging.Logger | None = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Execute all resistance measurements for the heating element test.

    Args:
        ui: Main test window for UI updates
        work_order: Work order identifier
        part_number: Part number identifier
        drivers: Dictionary containing relay_driver, relay_driver_right, meter_driver
        testing_configuration: Test configuration with resistance_range, etc.
        simulate: Whether to run in simulation mode
        logger: Logger instance

    Returns:
        Tuple of (passed: bool, message: str, details: dict)
    """
    log = logger or logging.getLogger("element_tester.measurement")

    # Extract drivers
    relay_driver = drivers.get("relay_driver")
    relay_driver_right = drivers.get("relay_driver_right")
    meter_driver = drivers.get("meter_driver")

    # Check hardware availability
    if not simulate and (
        meter_driver is None
        or relay_driver is None
        or relay_driver_right is None
    ):
        error_msg = "Measurement hardware not available!\n\n"
        if meter_driver is None:
            error_msg += "• Meter driver not available\n"
        if relay_driver is None:
            error_msg += "• Left relay driver not available\n"
        if relay_driver_right is None:
            error_msg += "• Right relay driver not available\n"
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

    # Get resistance range from configuration
    resistance_range = None
    if testing_configuration and isinstance(testing_configuration, dict):
        selected_resistance_range = testing_configuration.get("resistance_range")
        if isinstance(selected_resistance_range, (list, tuple)) and len(selected_resistance_range) == 2:
            try:
                resistance_range = (float(selected_resistance_range[0]), float(selected_resistance_range[1]))
            except Exception:
                pass

    # Fallback to configuration window defaults if needed
    if resistance_range is None or resistance_range == (0.0, 0.0):
        try:
            from element_tester.system.ui.configuration_ui import ConfigurationWindow
            key = None
            if testing_configuration and isinstance(testing_configuration, dict) and testing_configuration.get("voltage") and testing_configuration.get("wattage"):
                key = (int(testing_configuration.get("voltage")), int(testing_configuration.get("wattage")))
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
            log.warning(f"Could not get resistance range from configuration: {e}")

    # Load measurement timing settings
    meas_settings = {}
    try:
        from element_tester.system.core.test_runner import get_measurement_settings_from_config
        if get_measurement_settings_from_config is not None:
            meas_settings = get_measurement_settings_from_config()
            log.info(f"Measurement settings loaded: {meas_settings}")
    except Exception as e:
        log.warning(f"Failed to load measurement settings from config, using defaults: {e}")

    # Use config values or defaults
    timeout_per_position_s = meas_settings.get("timeout_per_position_s", 30.0)
    meter_read_attempt_delay_s = meas_settings.get("meter_read_attempt_delay_s", 0.5)

    config = {
        "ui": ui,
        "resistance_range": resistance_range,
        "timeout_per_position_s": timeout_per_position_s,
        "meter_read_attempt_delay_s": meter_read_attempt_delay_s,
        "simulate": simulate,
    }

    # Import the test discovery and loading functions
    try:
        from element_tester.system.core.test_runner import TestRunner
        test_runner = TestRunner(simulate=simulate)
        module_names = test_runner._discover_numbered_test_modules("element_tester.programs.measurement_test")
        if selected_tests is not None:
            module_names = [m for m in module_names if selected_tests.get(m, True)]
    except Exception as e:
        log.error(f"Failed to discover measurement test modules: {e}")
        return False, f"Failed to discover test modules: {e}", {"passed": False, "values": {}}

    if not module_names:
        detail = {
            "passed": True,
            "message": "No measurement tests selected",
            "values": {},
        }
        log.info("MEAS: No measurement tests selected, skipping measurement stage")
        return True, detail["message"], detail

    left_vals: list[float] = []
    right_vals: list[float] = []
    timeout_occurred = False
    values: dict[str, float] = {}

    # Initialize relays
    try:
        if relay_driver is not None:
            relay_driver.all_off()
        if relay_driver_right is not None and relay_driver_right is not relay_driver:
            relay_driver_right.all_off()
        time.sleep(0.2)
    except Exception as e:
        log.error(f"MEAS: Failed to open all relays: {e}", exc_info=True)

    try:
        if meter_driver is not None and not simulate:
            meter_driver.flush_buffer()
    except Exception as e:
        log.error(f"MEAS: Failed to flush initial meter buffer: {e}", exc_info=True)

    # Execute all measurement modules
    for module_name in module_names:
        try:
            run_test = test_runner._load_test_callable(module_name)
            if run_test is None:
                detail = {
                    "passed": False,
                    "message": f"Invalid measurement test module: {module_name}",
                    "values": values,
                }
                return False, detail["message"], detail

            result = run_test(drivers, config, log)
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
            log.error(f"MEAS: Numbered test failed in {module_name}: {e}", exc_info=True)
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

    # Determine overall pass/fail
    if timeout_occurred:
        passed = False
        msg = "MEASUREMENT_TIMEOUT"
    elif len(left_vals) == 0 or len(right_vals) == 0:
        passed = False
        msg = "No measurements were completed - check hardware and connections"
        log.error("MEAS: No measurements completed!")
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
                failed_msg = "Measurement out of tolerance"  # Would need to import format_error
                failed_measurements.append(failed_msg)

            if right_val == 0.0:
                all_ok = False
                failed_measurements.append(f"{right_pin_label} (failed/timeout)")
            elif not (rmin <= right_val <= rmax):
                all_ok = False
                failed_msg = "Measurement out of tolerance"  # Would need to import format_error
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

    log.info(f"MEAS result | pass={passed} | msg={msg}")
    return passed, msg, detail
#
# TO IMPLEMENT:
# - Add __main__.py for entry point
# - Import from element_tester.system.drivers (measurement driver when created)
# - Add config file for measurement parameters
# ============================================================================
