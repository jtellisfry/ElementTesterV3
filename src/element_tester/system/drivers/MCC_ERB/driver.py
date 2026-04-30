# driver.py
from __future__ import annotations
from typing import Optional, Iterable
import logging

from .procedures import ERB08Procedures, RelayMapping
from .errors import ERB08Error
from element_tester.system.core.error_messages import (
    ERROR_ERB08_INIT,
    ERROR_ERB08_SHUTDOWN,
    ERROR_ERB08_SET_RELAY,
    ERROR_ERB08_ALL_OFF,
    ERROR_ERB08_ALL_ON,
    ERROR_ERB08_APPLY_MAPPING,
    ERROR_ERB08_PIN1TO6_CLOSE,
    ERROR_ERB08_PIN1TO6_OPEN,
    ERROR_ERB08_PIN2TO5_CLOSE,
    ERROR_ERB08_PIN2TO5_OPEN,
    ERROR_ERB08_PIN3TO4_CLOSE,
    ERROR_ERB08_PIN3TO4_OPEN,
    INFO_RELAY_PIN1TO6_CLOSED,
    INFO_RELAY_PIN1TO6_OPENED,
    INFO_RELAY_PIN2TO5_CLOSED,
    INFO_RELAY_PIN2TO5_OPENED,
    INFO_RELAY_PIN3TO4_CLOSED,
    INFO_RELAY_PIN3TO4_OPENED,
    format_error,
    format_info,
)


class ERB08Driver:
    """
    Hypot-style façade for the MCC ERB08 driver.

    Wraps Procedures so the rest of the system can talk to a single
    object, similar to your Hypot instrument driver.
    """

    def __init__(
        self,
        board_num: int = 0,
        port_low: object = 12,
        port_high: object = 13,
        simulate: bool = False,
        active_high: bool = True,
        logger: Optional[logging.Logger] = None,
    ):
        self.log = logger or logging.getLogger("element_tester.driver.mcc_erb08")
        self._board_num = board_num
        self._port_low = port_low
        self._port_high = port_high
        self._simulate = simulate
        self._active_high = active_high
        self.proc = ERB08Procedures(
            board_num=board_num,
            port_low=port_low,
            port_high=port_high,
            simulate=simulate,
            active_high=active_high,
            logger=self.log,
        )
        # Lazy-created side-specific procedures. Primary board uses self.proc.
        self._left_proc: Optional[ERB08Procedures] = self.proc if board_num == 0 else None
        self._right_proc: Optional[ERB08Procedures] = self.proc if board_num == 1 else None
        self._left_initialized = False
        self._right_initialized = False

    def _ensure_left_proc(self) -> ERB08Procedures:
        if self._left_proc is None:
            self._left_proc = ERB08Procedures(
                board_num=0,
                port_low=self._port_low,
                port_high=self._port_high,
                simulate=self._simulate,
                active_high=self._active_high,
                logger=self.log,
            )
        if not self._left_initialized:
            self._left_proc.ProcInitializeRelays()
            self._left_initialized = True
        return self._left_proc

    def _ensure_right_proc(self) -> ERB08Procedures:
        if self._right_proc is None:
            self._right_proc = ERB08Procedures(
                board_num=1,
                port_low=self._port_low,
                port_high=self._port_high,
                simulate=self._simulate,
                active_high=self._active_high,
                logger=self.log,
            )
        if not self._right_initialized:
            self._right_proc.ProcInitializeRelays()
            self._right_initialized = True
        return self._right_proc

    # ---- Lifecycle ----
    def initialize(self) -> None:
        try:
            self.proc.ProcInitializeRelays()
            if self._board_num == 0:
                self._left_initialized = True
            elif self._board_num == 1:
                self._right_initialized = True
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_INIT, error=e)) from e

    def shutdown(self) -> None:
        try:
            self.proc.ProcShutdownRelays()
            if self._board_num == 0:
                self._left_initialized = False
            elif self._board_num == 1:
                self._right_initialized = False

            if self._left_proc is not None and self._left_proc is not self.proc and self._left_initialized:
                self._left_proc.ProcShutdownRelays()
                self._left_initialized = False

            if self._right_proc is not None and self._right_proc is not self.proc and self._right_initialized:
                self._right_proc.ProcShutdownRelays()
                self._right_initialized = False
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_SHUTDOWN, error=e)) from e

    # ---- Simple control wrappers ----
    def set_left_relay(self, bit: int, on: bool) -> None:
        try:
            self._ensure_left_proc().ProcSetBit(bit, on)
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_SET_RELAY, bit=bit, state=on, error=e)) from e

    def set_right_relay(self, bit: int, on: bool) -> None:
        try:
            self._ensure_right_proc().ProcSetBit(bit, on)
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_SET_RELAY, bit=bit, state=on, error=e)) from e

    def set_relay(self, bit: int, on: bool) -> None:
        """Backward-compatible alias for set_left_relay()."""
        self.set_left_relay(bit, on)

    def all_left_off(self) -> None:
        try:
            self._ensure_left_proc().ProcAllOff()
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_ALL_OFF, error=e)) from e

    def all_right_off(self) -> None:
        try:
            self._ensure_right_proc().ProcAllOff()
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_ALL_OFF, error=e)) from e

    def all_off(self) -> None:
        try:
            self.all_left_off()
            self.all_right_off()
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_ALL_OFF, error=e)) from e

    def all_on(self) -> None:
        try:
            self._ensure_left_proc().ProcAllOn()
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_ALL_ON, error=e)) from e

    def apply_mapping(
        self,
        bits_on: Iterable[int],
        bits_off: Iterable[int],
    ) -> None:
        try:
            mapping = RelayMapping(
                bits_on=list(bits_on),
                bits_off=list(bits_off),
            )
            self._ensure_left_proc().ProcApplyMapping(mapping)
        except Exception as e:
            raise ERB08Error(format_error(ERROR_ERB08_APPLY_MAPPING, error=e)) from e

    def self_test_walk(self, delay_ms: float = 100.0) -> None:
        try:
            self.proc.ProcSelfTestWalk(delay_ms=delay_ms)
        except Exception as e:
            raise ERB08Error("Self-test walk failed: {0}".format(e)) from e

    # ---- Pin-specific measurement functions (LEFT side — board 0) ----

    def close_left_pin1to6(self, delay_ms: float = 200.0) -> None:
        """Close relays to measure Pin 1 → Pin 6 on the LEFT connector (board 0).

        Relay mapping (L side):
        - Relay 4: Meter position
        """
        try:
            import time
            self.all_left_off()
            time.sleep(0.1)
            self.set_left_relay(4, True)  # Closes meter relay that already has Pins 1L and 6L going to the meter
            time.sleep(0.5)
            time.sleep(delay_ms / 1000.0)
            self.log.info(format_info(INFO_RELAY_PIN1TO6_CLOSED, delay=delay_ms))
        except Exception as e:
            self.log.error(format_error(ERROR_ERB08_PIN1TO6_CLOSE, error=e))
            raise ERB08Error(format_error(ERROR_ERB08_PIN1TO6_CLOSE, error=e)) from e

    def open_left_pin1to6(self, delay_ms: float = 100.0) -> None:
        """Open relays after LEFT Pin 1 → Pin 6 measurement."""
        try:
            import time
            self.all_left_off()
            time.sleep(delay_ms / 1000.0)
            self.log.info(format_info(INFO_RELAY_PIN1TO6_OPENED, delay=delay_ms))
        except Exception as e:
            self.log.error(format_error(ERROR_ERB08_PIN1TO6_OPEN, error=e))
            raise ERB08Error(format_error(ERROR_ERB08_PIN1TO6_OPEN, error=e)) from e

    def close_left_pin2to5(self, delay_ms: float = 200.0) -> None:
        """Close relays to measure Pin 2 → Pin 5 on the LEFT connector (board 0).

        Relay mapping (L side):
        - Relay 0: Pin 2
        - Relay 4: Meter position
        - Relay 1: Pin 5
        """
        try:
            import time
            self.all_left_off()
            time.sleep(0.05)
            self.set_left_relay(0, True)  # Pin 2 to meter relay
            self.set_left_relay(4, True)  # Meter position
            self.set_left_relay(1, True)  # Pin 5 to meter relay
            time.sleep(delay_ms / 1000.0)
            self.log.info(format_info(INFO_RELAY_PIN2TO5_CLOSED, delay=delay_ms))
        except Exception as e:
            self.log.error(format_error(ERROR_ERB08_PIN2TO5_CLOSE, error=e))
            raise ERB08Error(format_error(ERROR_ERB08_PIN2TO5_CLOSE, error=e)) from e

    def open_left_pin2to5(self, delay_ms: float = 100.0) -> None:
        """Open relays after LEFT Pin 2 → Pin 5 measurement."""
        try:
            import time
            self.all_left_off()
            time.sleep(delay_ms / 1000.0)
            self.log.info(format_info(INFO_RELAY_PIN2TO5_OPENED, delay=delay_ms))
        except Exception as e:
            self.log.error(format_error(ERROR_ERB08_PIN2TO5_OPEN, error=e))
            raise ERB08Error(format_error(ERROR_ERB08_PIN2TO5_OPEN, error=e)) from e

    def close_left_pin3to4(self, delay_ms: float = 200.0) -> None:
        """Close relays to measure Pin 3 → Pin 4 on the LEFT connector (board 0).

        Relay mapping (L side):
        - Relay 2: Pin 3
        - Relay 3: Pin 4
        """
        try:
            import time
            self.all_left_off()
            time.sleep(0.05)
            self.set_left_relay(2, True)  # Pin 3L to meter
            # self.set_relay(4, True)  # Meter position
            self.set_left_relay(3, True)  # Pin 4L to meter
            time.sleep(delay_ms / 1000.0)
            self.log.info(format_info(INFO_RELAY_PIN3TO4_CLOSED, delay=delay_ms))
        except Exception as e:
            self.log.error(format_error(ERROR_ERB08_PIN3TO4_CLOSE, error=e))
            raise ERB08Error(format_error(ERROR_ERB08_PIN3TO4_CLOSE, error=e)) from e

    def open_left_pin3to4(self, delay_ms: float = 100.0) -> None:
        """Open relays after LEFT Pin 3 → Pin 4 measurement."""
        try:
            import time
            self.all_left_off()
            time.sleep(delay_ms / 1000.0)
            self.log.info(format_info(INFO_RELAY_PIN3TO4_OPENED, delay=delay_ms))
        except Exception as e:
            self.log.error(format_error(ERROR_ERB08_PIN3TO4_OPEN, error=e))
            raise ERB08Error(format_error(ERROR_ERB08_PIN3TO4_OPEN, error=e)) from e

    # ---- Pin-specific measurement functions (RIGHT side — board 1) ----
    # Relay bit assignments below match the R-connector wiring.
    # Adjust the set_relay() calls here if the right board's wiring differs from the left.

    def close_right_pin1to6(self, delay_ms: float = 200.0) -> None:
        """Close relays to measure Pin 1 → Pin 6 on the RIGHT connector (board 1).

        Relay mapping (R side):
        - Relay 4: Meter position
        """
        try:
            import time
            self.all_right_off()
            time.sleep(0.1)
            self.set_right_relay(0, True) # Pin 1R to meter
            self.set_right_relay(5, True) # Pin 6R to meter 
            time.sleep(0.5)
            time.sleep(delay_ms / 1000.0)
            self.log.info("RELAY RIGHT: Pin1to6 closed with {0}ms settling delay".format(delay_ms))
        except Exception as e:
            self.log.error("RELAY RIGHT: Failed to close Pin1to6: {0}".format(e))
            raise ERB08Error("Failed to close right Pin1to6: {0}".format(e)) from e

    def open_right_pin1to6(self, delay_ms: float = 100.0) -> None:
        """Open relays after RIGHT Pin 1 → Pin 6 measurement."""
        try:
            import time
            self.all_right_off()
            time.sleep(delay_ms / 1000.0)
            self.log.info("RELAY RIGHT: Pin1to6 opened with {0}ms delay".format(delay_ms))
        except Exception as e:
            self.log.error("RELAY RIGHT: Failed to open Pin1to6: {0}".format(e))
            raise ERB08Error("Failed to open right Pin1to6: {0}".format(e)) from e

    def close_right_pin2to5(self, delay_ms: float = 200.0) -> None:
        """Close relays to measure Pin 2 → Pin 5 on the RIGHT connector (board 1).

        Relay mapping (R side):
        - Relay 0: Pin 2
        - Relay 4: Meter position
        - Relay 1: Pin 5
        """
        try:
            import time
            self.all_right_off()
            time.sleep(0.05)
            self.set_right_relay(1, True)  # Pin 2R to meter
            self.set_right_relay(4, True)  # Pin 5R to meter
            time.sleep(delay_ms / 1000.0)
            self.log.info("RELAY RIGHT: Pin2to5 closed with {0}ms settling delay".format(delay_ms))
        except Exception as e:
            self.log.error("RELAY RIGHT: Failed to close Pin2to5: {0}".format(e))
            raise ERB08Error("Failed to close right Pin2to5: {0}".format(e)) from e

    def open_right_pin2to5(self, delay_ms: float = 100.0) -> None:
        """Open relays after RIGHT Pin 2 → Pin 5 measurement."""
        try:
            import time
            self.all_right_off()
            time.sleep(delay_ms / 1000.0)
            self.log.info("RELAY RIGHT: Pin2to5 opened with {0}ms delay".format(delay_ms))
        except Exception as e:
            self.log.error("RELAY RIGHT: Failed to open Pin2to5: {0}".format(e))
            raise ERB08Error("Failed to open right Pin2to5: {0}".format(e)) from e

    def close_right_pin3to4(self, delay_ms: float = 200.0) -> None:
        """Close relays to measure Pin 3 → Pin 4 on the RIGHT connector (board 1).

        Relay mapping (R side):
        - Relay 2: Pin 3
        - Relay 3: Pin 4
        """
        try:
            import time
            self.all_right_off()
            time.sleep(0.05)
            self.set_right_relay(2, True)  # Pin 3R to meter
            self.set_right_relay(3, True)  # Pin 4R to meter
            time.sleep(delay_ms / 1000.0)
            self.log.info("RELAY RIGHT: Pin3to4 closed with {0}ms settling delay".format(delay_ms))
        except Exception as e:
            self.log.error("RELAY RIGHT: Failed to close Pin3to4: {0}".format(e))
            raise ERB08Error("Failed to close right Pin3to4: {0}".format(e)) from e

    def open_right_pin3to4(self, delay_ms: float = 100.0) -> None:
        """Open relays after RIGHT Pin 3 → Pin 4 measurement."""
        try:
            import time
            self.all_right_off()
            time.sleep(delay_ms / 1000.0)
            self.log.info("RELAY RIGHT: Pin3to4 opened with {0}ms delay".format(delay_ms))
        except Exception as e:
            self.log.error("RELAY RIGHT: Failed to open Pin3to4: {0}".format(e))
            raise ERB08Error("Failed to open right Pin3to4: {0}".format(e)) from e

    # ---- Unqualified aliases (backward compatibility — delegate to left) ----

    def close_pin1to6(self, delay_ms: float = 200.0) -> None:
        """Alias for close_left_pin1to6()."""
        self.close_left_pin1to6(delay_ms)

    def open_pin1to6(self, delay_ms: float = 100.0) -> None:
        """Alias for open_left_pin1to6()."""
        self.open_left_pin1to6(delay_ms)

    def close_pin2to5(self, delay_ms: float = 200.0) -> None:
        """Alias for close_left_pin2to5()."""
        self.close_left_pin2to5(delay_ms)

    def open_pin2to5(self, delay_ms: float = 100.0) -> None:
        """Alias for open_left_pin2to5()."""
        self.open_left_pin2to5(delay_ms)

    def close_pin3to4(self, delay_ms: float = 200.0) -> None:
        """Alias for close_left_pin3to4()."""
        self.close_left_pin3to4(delay_ms)

    def open_pin3to4(self, delay_ms: float = 200.0) -> None:
        """Alias for open_left_pin3to4()."""
        self.open_left_pin3to4(delay_ms)


