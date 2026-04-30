from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional


# =============================================================================
# CONFIGURATION CONSTANT - EASILY ADJUSTABLE
# =============================================================================
# (No iteration constants needed - single test execution only)


def run_test(drivers: dict[str, Any], config: dict[str, Any], logger: logging.Logger) -> tuple[bool, str]:

    """
    Execute hipot test #1 for 208, 220, 230, and 480 elements.

    Args:
        drivers: Dict with relay_driver and hipot_driver instances
        config: Dict with:
                - file_index: Test file to use (1 for 208/220/230, 2 for 480)
                - keep_relay_closed: Keep relays closed after test
                - reset_after_test: Reset instrument after test
                - total_test_duration_s: Test timeout duration
                - reset_delay_after_result_s: Delay after result
                - ui_callback: Optional callback function(message: str) for UI updates
        logger: Active logger

    Returns:
        (passed, raw_result) where raw_result is the test result
    """
    log = logger
    erb_driver = drivers.get("relay_driver")
    hipot_driver = drivers.get("hipot_driver")

    if erb_driver is None:
        raise RuntimeError("relay_driver is required for hypot test")
    if hipot_driver is None:
        raise RuntimeError("hipot_driver is required for hypot test")

    # Extract configuration with sensible defaults
    file_index = int(config.get("file_index", 1))
    keep_relay_closed = bool(config.get("keep_relay_closed", False))
    reset_after_test = bool(config.get("reset_after_test", True))
    total_test_duration_s = float(config.get("total_test_duration_s", 5.0))
    ui_callback: Optional[Callable[[str], None]] = config.get("ui_callback")

    relay_closed = False
    passed = False
    raw_result = ""

    def update_ui(message: str) -> None:
        """Helper to update UI via callback if provided."""
        if ui_callback:
            try:
                ui_callback(message)
            except Exception as e:
                log.warning(f"UI callback failed: {e}")

    # Run single hipot test for specified voltage range
    voltage_range = "208/220/230" if file_index == 1 else "480"
    log.info(f"HIPOT: Running hipot test for {voltage_range}V elements with file_index={file_index}")

    try:
        log.info("RELAY(ERB): Ensuring all relays OFF before hipot test")
        try:
            erb_driver.all_off()
            time.sleep(0.1)
        except Exception as e:
            log.warning(f"Failed to turn off all relays at start: {e}")

        log.info("HIPOT: Ensuring instrument is in REMOTE mode and resetting")
        try:
            hipot_driver.reset()
            time.sleep(0.2)
            try:
                idn = hipot_driver.idn()
                log.info(f"HIPOT IDN: {idn}")
            except Exception:
                log.warning("HIPOT: Unable to read IDN; continue if instrument is in remote mode")
        except Exception as e:
            raise Exception(f"Failed to reset hipot instrument: {e}") from e

        try:
            log.info("RELAY(ERB): Closing relay 8 (index 7) to enable hipot path on ERB board")
            erb_driver.set_relay(7, True)
            relay_closed = True
            time.sleep(0.5)
        except Exception as e:
            raise Exception(f"Failed to close ERB relay 8: {e}") from e

        try:
            log.info("RELAY(ERB): Closing relay 7 (index 6) to complete hipot path")
            erb_driver.set_relay(6, True)
            time.sleep(3.0)
        except Exception as e:
            raise Exception(f"Failed to configure ERB relay for hipot: {e}") from e

        # =====================================================================
        # EXECUTE SINGLE HIPOT TEST
        # =====================================================================
        passed = True
        raw_result = ""

        log.info(f"HIPOT: Executing test from configured file index")
        try:
            passed, raw_result, actual_test_start_time = hipot_driver.run_from_file(
                file_index=file_index,
                timeout_s=total_test_duration_s,
            )
        except Exception as e:
            raise Exception(f"Hipot test execution failed: {e}") from e

        result_str = "PASS ✓" if passed else "FAIL ✗"
        log.info(f"HIPOT: Test complete - {result_str} (raw: {raw_result})")

        # =====================================================================
        # CLEANUP
        # =====================================================================
        if reset_after_test and passed:  # Reset instrument after test if it passed
            try:
                hipot_driver.reset()
                log.info(f"HIPOT: Instrument reset after test")
            except Exception as e:
                log.warning(f"Failed to reset instrument after test: {e}")

        if not keep_relay_closed:
            log.info("RELAY: Disabling hipot circuit (opening previously closed relays)")
            try:
                try:
                    erb_driver.set_relay(6, False)
                except Exception:
                    log.debug("Failed to open ERB relay 6 directly; attempting all_off()")
                    try:
                        erb_driver.all_off()
                    except Exception:
                        pass
                try:
                    erb_driver.set_relay(7, False)
                except Exception:
                    pass
                relay_closed = False
                time.sleep(0.1)
            except Exception as e:
                log.error(f"Failed to turn off relays: {e}")
        else:
            log.info("RELAY: Keeping ERB relays 6 and 7 closed (keep_relay_closed=True)")

        # =====================================================================
        # FINAL RESULT
        # =====================================================================
        log.info(f"HIPOT: Test {'PASSED' if passed else 'FAILED'} for {voltage_range}V elements")

        return passed, str(raw_result)

    except Exception as e:
        log.error(f"HIPOT: Test sequence failed: {e}", exc_info=True)
        if relay_closed and not keep_relay_closed:
            try:
                log.warning("Emergency relay shutdown due to test failure")
                erb_driver.all_off()
                log.info("RELAY(ERB): All relays turned OFF after error")
            except Exception as relay_err:
                log.critical(f"CRITICAL: Failed to turn off relays after error: {relay_err}")
        raise


def run_iteration_test(drivers: dict[str, Any], config: dict[str, Any], logger: logging.Logger) -> tuple[bool, str]:
    """
    Execute hipot test #1 with iteration logic for 208, 220, 230, and 480 elements.

    This function runs multiple hipot tests in sequence. If any iteration fails,
    the function returns failure. Only when all iterations pass does it return success.

    Args:
        drivers: Dict with relay_driver and hipot_driver instances
        config: Dict with:
                - file_index: Test file to use (1 for 208/220/230, 2 for 480)
                - keep_relay_closed: Keep relays closed after test
                - reset_after_test: Reset instrument after each iteration
                - total_test_duration_s: Test timeout duration per iteration
                - reset_delay_after_result_s: Delay after each result
                - iterations: Number of hipot test iterations to run
                - ui_callback: Optional callback function(message: str) for UI updates
        logger: Active logger

    Returns:
        (passed, raw_result) where raw_result is from the last iteration
    """
    log = logger
    erb_driver = drivers.get("relay_driver")
    hipot_driver = drivers.get("hipot_driver")

    if erb_driver is None:
        raise RuntimeError("relay_driver is required for hypot test")
    if hipot_driver is None:
        raise RuntimeError("hipot_driver is required for hypot test")

    # Extract configuration with sensible defaults
    file_index = int(config.get("file_index", 1))
    keep_relay_closed = bool(config.get("keep_relay_closed", False))
    reset_after_test = bool(config.get("reset_after_test", True))
    total_test_duration_s = float(config.get("total_test_duration_s", 5.0))
    iterations = int(config.get("iterations", 1))
    ui_callback: Optional[Callable[[str], None]] = config.get("ui_callback")

    relay_closed = False
    passed = False
    raw_result = ""

    def update_ui(message: str) -> None:
        """Helper to update UI via callback if provided."""
        if ui_callback:
            try:
                ui_callback(message)
            except Exception as e:
                log.warning(f"UI callback failed: {e}")

    # Run iteration test for specified voltage range
    voltage_range = "208/220/230" if file_index == 1 else "480"
    log.info(f"HIPOT: Running {iterations} iteration(s) of hipot test for {voltage_range}V elements with file_index={file_index}")

    try:
        # =====================================================================
        # SETUP - Only done once at the beginning
        # =====================================================================
        log.info("RELAY(ERB): Ensuring all relays OFF before hipot test")
        try:
            erb_driver.all_off()
            time.sleep(0.1)
        except Exception as e:
            log.warning(f"Failed to turn off all relays at start: {e}")

        log.info("HIPOT: Ensuring instrument is in REMOTE mode and resetting")
        try:
            hipot_driver.reset()
            time.sleep(0.2)
            try:
                idn = hipot_driver.idn()
                log.info(f"HIPOT IDN: {idn}")
            except Exception:
                log.warning("HIPOT: Unable to read IDN; continue if instrument is in remote mode")
        except Exception as e:
            raise Exception(f"Failed to reset hipot instrument: {e}") from e

        try:
            log.info("RELAY(ERB): Closing relay 8 (index 7) to enable hipot path on ERB board")
            erb_driver.set_relay(7, True)
            relay_closed = True
            time.sleep(0.5)
        except Exception as e:
            raise Exception(f"Failed to close ERB relay 8: {e}") from e

        try:
            log.info("RELAY(ERB): Closing relay 7 (index 6) to complete hipot path")
            erb_driver.set_relay(6, True)
            time.sleep(3.0)
        except Exception as e:
            raise Exception(f"Failed to configure ERB relay for hipot: {e}") from e

        # =====================================================================
        # EXECUTE MULTIPLE HIPOT TEST ITERATIONS
        # =====================================================================
        passed = True  # Start assuming all will pass
        raw_result = ""

        for iteration in range(1, iterations + 1):
            update_ui(f"Running hipot iteration {iteration}/{iterations}...")
            log.info(f"HIPOT: Executing iteration {iteration}/{iterations}")

            try:
                iteration_passed, iteration_result, actual_test_start_time = hipot_driver.run_from_file(
                    file_index=file_index,
                    timeout_s=total_test_duration_s,
                )
            except Exception as e:
                raise Exception(f"Hipot test execution failed on iteration {iteration}: {e}") from e

            result_str = "PASS ✓" if iteration_passed else "FAIL ✗"
            log.info(f"HIPOT: Iteration {iteration}/{iterations} complete - {result_str} (raw: {iteration_result})")
            update_ui(f"Iteration {iteration}/{iterations}: {result_str}")

            # Store the result from this iteration
            raw_result = str(iteration_result)

            # If any iteration fails, the whole test fails
            if not iteration_passed:
                passed = False
                log.warning(f"HIPOT: Iteration {iteration} failed - stopping iterations")
                break

            # Reset instrument between iterations if requested
            if reset_after_test and iteration < iterations:  # Don't reset after the last iteration
                try:
                    hipot_driver.reset()
                    log.info(f"HIPOT: Instrument reset after iteration {iteration}")
                    time.sleep(0.5)  # Brief pause between iterations
                except Exception as e:
                    log.warning(f"Failed to reset instrument after iteration {iteration}: {e}")

        # =====================================================================
        # CLEANUP
        # =====================================================================
        if reset_after_test and passed:  # Reset instrument after all tests if they all passed
            try:
                hipot_driver.reset()
                log.info(f"HIPOT: Instrument reset after all iterations completed successfully")
            except Exception as e:
                log.warning(f"Failed to reset instrument after test completion: {e}")

        if not keep_relay_closed:
            log.info("RELAY: Disabling hipot circuit (opening previously closed relays)")
            try:
                try:
                    erb_driver.set_relay(6, False)
                except Exception:
                    log.debug("Failed to open ERB relay 6 directly; attempting all_off()")
                    try:
                        erb_driver.all_off()
                    except Exception:
                        pass
                try:
                    erb_driver.set_relay(7, False)
                except Exception:
                    pass
                relay_closed = False
                time.sleep(0.1)
            except Exception as e:
                log.error(f"Failed to turn off relays: {e}")
        else:
            log.info("RELAY: Keeping ERB relays 6 and 7 closed (keep_relay_closed=True)")

        # =====================================================================
        # FINAL RESULT
        # =====================================================================
        test_status = "ALL ITERATIONS PASSED" if passed else f"FAILED AT ITERATION (out of {iterations})"
        log.info(f"HIPOT: {test_status} for {voltage_range}V elements")

        return passed, str(raw_result)

    except Exception as e:
        log.error(f"HIPOT: Iteration test sequence failed: {e}", exc_info=True)
        if relay_closed and not keep_relay_closed:
            try:
                log.warning("Emergency relay shutdown due to test failure")
                erb_driver.all_off()
                log.info("RELAY(ERB): All relays turned OFF after error")
            except Exception as relay_err:
                log.critical(f"CRITICAL: Failed to turn off relays after error: {relay_err}")
        raise