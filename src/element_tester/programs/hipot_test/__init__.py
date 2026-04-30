# ============================================================================
# element_tester.programs.hipot_test
# ============================================================================
#
# Hipot test execution module.
#
# PURPOSE:
# - Execute high-voltage hipot tests for heating elements
# - Handle both real hardware and simulation modes
# - Return comprehensive test results
# ============================================================================

import logging
import time
from typing import Any, Dict, Tuple

from PyQt6 import QtWidgets


def run_all_hypot_tests(
    ui: Any,  # MainTestWindow
    work_order: str,
    part_number: str,
    drivers: Dict[str, Any],
    testing_configuration: Dict[str, Any] | None,
    simulate: bool = False,
    keep_relay_closed: bool = False,
    is_retry: bool = False,
    selected_tests: Dict[str, bool] | None = None,
    logger: logging.Logger | None = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Execute all hipot tests for the heating element test.

    Args:
        ui: Main test window for UI updates
        work_order: Work order identifier
        part_number: Part number identifier
        drivers: Dictionary containing relay_driver, hipot_driver
        testing_configuration: Test configuration
        simulate: Whether to run in simulation mode
        keep_relay_closed: Keep relays closed after test
        is_retry: Whether this is a retry attempt
        logger: Logger instance

    Returns:
        Tuple of (passed: bool, message: str, details: dict)
    """
    log = logger or logging.getLogger("element_tester.hipot")

    # Extract drivers
    relay_driver = drivers.get("relay_driver")
    hipot_driver = drivers.get("hipot_driver")

    # Defensive checks
    if ui is None:
        log.error("HIPOT start failed: ui is None")
        return False, "UI not available", {"passed": False}

    try:
        ui.hypot_ready()
    except Exception as e:
        log.error(f"HIPOT: ui.hypot_ready() failed: {e}", exc_info=True)
        return False, f"UI error: {e}", {"passed": False}
    time.sleep(0.2)

    ui.hypot_running()
    QtWidgets.QApplication.processEvents()

    ui.append_hypot_log("Checking Hipot connections...")
    QtWidgets.QApplication.processEvents()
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
    elif hipot_driver is None or relay_driver is None:
        # Hardware not available
        error_msg = "Hipot hardware not available!\n\n"
        if hipot_driver is None:
            error_msg += "• Hipot driver not available\n"
        if relay_driver is None:
            error_msg += "• Relay driver not available\n"
        error_msg += "\nCheck hardware connections and driver availability."

        ui.append_hypot_log("ERROR: Hardware not available")
        QtWidgets.QApplication.processEvents()

        from PyQt6.QtWidgets import QMessageBox
        QMessageBox.critical(ui, "Hardware Not Available", error_msg)

        passed = False
        msg = "Hipot hardware not available"
    else:
        # Real hardware test
        warning_dialog = None
        try:
            # Import HypotInProgressDialog if available
            try:
                from element_tester.system.widgets.hypot_in_progress import HypotInProgressDialog
                warning_dialog = HypotInProgressDialog.show_during_test(parent=ui)
            except Exception as e:
                log.warning(f"Failed to show hypot warning dialog: {e}")
        except Exception:
            pass

        try:
            # Import test discovery function
            from element_tester.system.core.test_runner import TestRunner
            test_runner = TestRunner(simulate=True)
            module_names = test_runner._discover_numbered_test_modules("element_tester.programs.hipot_test")
            if selected_tests is not None:
                module_names = [m for m in module_names if selected_tests.get(m, True)]

            if not module_names:
                ui.append_hypot_log("No hipot tests selected, skipping hipot stage")
                QtWidgets.QApplication.processEvents()
                return True, "No hipot tests selected", {"passed": True, "message": "No hipot tests selected", "raw_result": "SKIPPED"}

            passed = True
            msg = "PASS"

            # Select file index based on configuration
            file_index = 1  # Default
            try:
                if testing_configuration and isinstance(testing_configuration, dict):
                    voltage = testing_configuration.get("voltage")
                    if voltage is not None:
                        v = int(voltage)
                        if v in (440, 480):
                            file_index = 2
            except Exception:
                pass

            run_multiple_iterations = (
                part_number and
                any(tag in str(part_number).upper() for tag in ("208", "220", "230")) and
                not bool(is_retry)
            )
            iterations = 5 if run_multiple_iterations else 1

            log.info(
                f"HIPOT: Running {iterations} iteration(s) with file_index={file_index} "
                f"(is_retry={is_retry})"
            )

            # Set timeout based on file index
            if file_index == 2:
                HIPOT_TEST_DURATION = 85.0
            else:
                HIPOT_TEST_DURATION = 4.0

            RESET_DELAY_AFTER_RESULT = 3.0

            # Set up UI callback
            def on_test_ui_update(message: str):
                """Callback for test module to update UI."""
                ui.append_hypot_log(message)
                QtWidgets.QApplication.processEvents()

            # Build config
            config = {
                "file_index": file_index,
                "keep_relay_closed": keep_relay_closed,
                "reset_after_test": True,
                "total_test_duration_s": HIPOT_TEST_DURATION,
                "reset_delay_after_result_s": RESET_DELAY_AFTER_RESULT,
                "iterations": iterations,
                "ui_callback": on_test_ui_update,
            }

            # Execute test
            for module_name in module_names:
                run_test = test_runner._load_test_callable(module_name)
                if run_test is None:
                    raise RuntimeError(f"Invalid test module: {module_name}")

                test_result = run_test(drivers, config, log)
                test_passed, raw_result = test_result
                passed = bool(test_passed)

                # Interpret raw result
                if not passed:
                    raw_upper = str(raw_result).strip().upper()
                    # Import error constants if available
                    try:
                        from element_tester.system.core.error_messages import (
                            HIPOT_LO_LIMIT, HIPOT_HI_LIMIT, HIPOT_ARC, HIPOT_CONTINUITY_HI_LIMIT
                        )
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
                    except Exception:
                        msg = f"Hipot test failed: {raw_result}"
                else:
                    msg = "PASS"

        except Exception as e:
            passed = False
            msg = f"Exception: {e}"
            ui.append_hypot_log(f"ERROR: {e}")
            log.error(f"Hipot test failed with exception: {e}", exc_info=True)

        finally:
            # Close warning dialog
            if warning_dialog is not None:
                try:
                    log.info("HIPOT: Closing warning dialog")
                    warning_dialog.hide()
                    warning_dialog.close()
                    warning_dialog.deleteLater()
                    QtWidgets.QApplication.processEvents()
                    log.info("HIPOT: Warning dialog closed successfully")
                except Exception as e:
                    log.warning(f"Failed to close warning dialog: {e}")

    ui.hypot_result(passed)
    QtWidgets.QApplication.processEvents()
    log.info(f"HIPOT result | pass={passed} | msg={msg}")
    ui.append_hypot_log(f"Result: {'PASS' if passed else 'FAIL'} ({msg})")
    QtWidgets.QApplication.processEvents()

    detail = {
        "passed": passed,
        "message": msg,
        "raw_result": msg,
    }
    return passed, msg, detail
