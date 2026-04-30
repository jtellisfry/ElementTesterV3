from __future__ import annotations

import logging
import time
from typing import Any

from PyQt6 import QtWidgets


def _read_meter(meter_driver, timeout_s: float, log, label: str, delay_s: float = 0.5):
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
    relay_driver_right = drivers.get("relay_driver_right")
    meter_driver = drivers.get("meter_driver")
    ui = config.get("ui")
    resistance_range = config.get("resistance_range")
    timeout_per_position_s = float(config.get("timeout_per_position_s", 30.0))
    meter_read_attempt_delay_s = float(config.get("meter_read_attempt_delay_s", 0.5))
    simulate = bool(config.get("simulate", False))
    sim_values = config.get("sim_values") or {}
    log = logger

    if relay_driver_right is None and not simulate:
        raise RuntimeError("relay_driver_right is required")
    if meter_driver is None and not simulate:
        raise RuntimeError("meter_driver is required when simulate=False")

    config_name = "Pin 3 to 4"
    row_idx = 2
    pin_suffix = "3to4"

    measured_value = 0.0
    reading_valid = False
    timed_out = False

    try:
        log.info(f"MEAS RIGHT: Closing relays for {config_name}")
        if relay_driver_right is not None:
            relay_driver_right.close_right_pin3to4(delay_ms=200.0)
        time.sleep(1.0)

        if not simulate:
            meter_driver.flush_buffer()

        try:
            ui.append_measurement_log(f"Measuring {config_name} (R)...")
        except Exception:
            pass

        if simulate:
            measured_value = float(sim_values.get("pin3to4_R", sim_values.get("pin3to4", 6.5)))
            reading_valid = True
            time.sleep(0.3)
        else:
            measured_value, reading_valid, timed_out = _read_meter(
                meter_driver, timeout_per_position_s, log, f"{config_name} RIGHT", meter_read_attempt_delay_s
            )
    finally:
        try:
            if relay_driver_right is not None:
                relay_driver_right.open_right_pin3to4(delay_ms=100.0)
        except Exception:
            try:
                if relay_driver_right is not None:
                    relay_driver_right.all_off()
            except Exception:
                pass
        time.sleep(1.0)

    passed = None
    if reading_valid and resistance_range is not None:
        rmin, rmax = resistance_range
        passed = bool(rmin <= measured_value <= rmax)

    if reading_valid:
        ui.update_measurement("R", row_idx, f"{config_name}: {measured_value:.1f} Ω", passed)
    else:
        ui.update_measurement("R", row_idx, f"{config_name}: TIMEOUT", False)
    QtWidgets.QApplication.processEvents()

    return {
        "name": config_name,
        "side": "R",
        "row_index": row_idx,
        "pin_suffix": pin_suffix,
        "right_value": measured_value,
        "right_reading_valid": reading_valid,
        "right_timed_out": timed_out,
        "right_passed": passed,
    }
