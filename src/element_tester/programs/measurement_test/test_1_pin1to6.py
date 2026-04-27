from __future__ import annotations

import logging
import time
from typing import Any

from PyQt6 import QtWidgets


def _read_meter(meter_driver, timeout_s: float, log, label: str, delay_s: float = 0.5):
    """Attempt to read a valid value from the meter within timeout_s. Returns (value, valid, timed_out)."""
    start = time.time()
    for attempt in range(20):
        if time.time() - start >= timeout_s:
            break
        try:
            reading = meter_driver.read_value(max_retries=3)
            if reading is not None and reading.value is not None:
                return round(float(reading.value), 1), True, False
        except Exception as e:
            log.error(f"MEAS: {label} read attempt {attempt + 1} failed: {e}", exc_info=True)
            time.sleep(delay_s)
    return 0.0, False, True


def run_test(drivers: dict[str, Any], config: dict[str, Any], logger: logging.Logger) -> dict[str, Any]:
    relay_driver = drivers.get("relay_driver_left") or drivers.get("relay_driver")
    relay_driver_right = drivers.get("relay_driver_right") or relay_driver
    meter_driver = drivers.get("meter_driver")
    ui = config.get("ui")
    resistance_range = config.get("resistance_range")
    timeout_per_position_s = float(config.get("timeout_per_position_s", 30.0))
    meter_read_attempt_delay_s = float(config.get("meter_read_attempt_delay_s", 0.5))
    simulate = bool(config.get("simulate", False))
    sim_values = config.get("sim_values") or {}
    log = logger

    if relay_driver is None:
        raise RuntimeError("relay_driver (left) is required")
    if meter_driver is None and not simulate:
        raise RuntimeError("meter_driver is required when simulate=False")
    if meter_driver is None and not simulate:
        raise RuntimeError("meter_driver is required when simulate=False")

    config_name = "Pin 1 to 6"
    row_idx = 0
    pin_suffix = "1to6"

    left_value = 0.0
    right_value = 0.0
    left_valid = False
    right_valid = False
    left_timed_out = False
    right_timed_out = False

    # ---- LEFT SIDE (board 0) ----
    try:
        log.info(f"MEAS LEFT: Closing relays for {config_name}")
        relay_driver.close_left_pin1to6(delay_ms=200.0)
        time.sleep(2.0)

        if not simulate:
            meter_driver.flush_buffer()

        try:
            ui.append_measurement_log(f"Measuring {config_name} (L)...")
        except Exception:
            pass

        if simulate:
            left_value = float(sim_values.get("pin1to6_L", sim_values.get("pin1to6", 6.8)))
            left_valid = True
            time.sleep(0.3)
        else:
            left_value, left_valid, left_timed_out = _read_meter(
                meter_driver, timeout_per_position_s, log, f"{config_name} LEFT", meter_read_attempt_delay_s
            )
    finally:
        try:
            relay_driver.open_left_pin1to6(delay_ms=100.0)
        except Exception:
            try:
                relay_driver.all_off()
            except Exception:
                pass
        time.sleep(1.0)

    # Update LEFT column immediately
    left_passed = None
    if left_valid and resistance_range is not None:
        rmin, rmax = resistance_range
        left_passed = bool(rmin <= left_value <= rmax)
    if left_valid:
        ui.update_measurement("L", row_idx, f"{config_name}: {left_value:.1f} Ω", left_passed)
        status = "OK" if left_passed else "FAIL" if left_passed is False else "N/A"
        try:
            ui.append_measurement_log(f"Measured {config_name} LEFT: {left_value:.1f} Ω - {status}")
        except Exception:
            pass
    else:
        ui.update_measurement("L", row_idx, f"{config_name}: TIMEOUT", False)
    QtWidgets.QApplication.processEvents()

    # ---- RIGHT SIDE (board 1) ----
    try:
        log.info(f"MEAS RIGHT: Closing relays for {config_name}")
        relay_driver_right.close_right_pin1to6(delay_ms=200.0)
        time.sleep(2.0)

        if not simulate:
            meter_driver.flush_buffer()

        try:
            ui.append_measurement_log(f"Measuring {config_name} (R)...")
        except Exception:
            pass

        if simulate:
            right_value = float(sim_values.get("pin1to6_R", sim_values.get("pin1to6", 6.8)))
            right_valid = True
            time.sleep(0.3)
        else:
            right_value, right_valid, right_timed_out = _read_meter(
                meter_driver, timeout_per_position_s, log, f"{config_name} RIGHT", meter_read_attempt_delay_s
            )
    finally:
        try:
            relay_driver_right.open_right_pin1to6(delay_ms=100.0)
        except Exception:
            try:
                relay_driver_right.all_off()
            except Exception:
                pass
        time.sleep(1.0)

    # Update RIGHT column immediately
    right_passed = None
    if right_valid and resistance_range is not None:
        rmin, rmax = resistance_range
        right_passed = bool(rmin <= right_value <= rmax)
    if right_valid:
        ui.update_measurement("R", row_idx, f"{config_name}: {right_value:.1f} Ω", right_passed)
        status = "OK" if right_passed else "FAIL" if right_passed is False else "N/A"
        try:
            ui.append_measurement_log(f"Measured {config_name} RIGHT: {right_value:.1f} Ω - {status}")
        except Exception:
            pass
    else:
        ui.update_measurement("R", row_idx, f"{config_name}: TIMEOUT", False)
    QtWidgets.QApplication.processEvents()

    return {
        "name": config_name,
        "row_index": row_idx,
        "pin_suffix": pin_suffix,
        # Left
        "left_value": left_value,
        "left_reading_valid": left_valid,
        "left_timed_out": left_timed_out,
        "left_passed": left_passed,
        # Right
        "right_value": right_value,
        "right_reading_valid": right_valid,
        "right_timed_out": right_timed_out,
        "right_passed": right_passed,
        # Legacy keys (mirrors left so test_runner fallback still works)
        "value": left_value,
        "reading_valid": left_valid,
        "timed_out": left_timed_out,
        "passed": left_passed and right_passed if (left_passed is not None and right_passed is not None) else None,
        "message": f"{config_name}: L={left_value:.1f} Ω R={right_value:.1f} Ω",
    }
