"""
Error Messages and Exception Classes

Centralized error handling for instrument initialization and test failures.
"""

# =================================================================================
# EXCEPTION CLASSES
# =================================================================================

class ERB08Error(Exception):
    """Relay driver initialization or operation failed."""
    pass


class Hypot3865Error(Exception):
    """Hipot tester initialization or operation failed."""
    pass


class MeterError(Exception):
    """Meter initialization or operation failed."""
    pass


# Legacy exception classes (for backward compatibility with drivers)
class PDIS08Error(Exception):
    """Driver-level exception for MCC PDIS08."""
    pass


class UT61EError(Exception):
    """Base exception for all UT61E driver errors"""
    pass


class UT61ETimeoutError(UT61EError):
    """Raised when reading times out"""
    pass


class UT61EPacketError(UT61EError):
    """Raised when packet parsing fails"""
    pass


# =================================================================================
# INITIALIZATION ERROR MESSAGES
# =================================================================================

ERROR_RELAY_INIT_FAILED = "Failed to initialize relay driver: {error}"
ERROR_HIPOT_INIT_FAILED = "Failed to initialize hipot tester: {error}"
ERROR_METER_INIT_FAILED = "Failed to initialize meter: {error}"


# =================================================================================
# TEST FAILURE MESSAGES
# =================================================================================

# ---- Hipot Test Failures (based on AR3865 result codes) ----
# These messages are shown to the operator based on the hip tester result string

HIPOT_LO_LIMIT = "Lo Limit Failure: Is the element plugged in?"
HIPOT_HI_LIMIT = "Hi Limit Failure"
HIPOT_ARC = "Arc Detected: Unplug one element connector and hit Retry to test each side. Replace the faulted element."
HIPOT_CONTINUITY_HI_LIMIT = "Continuity Hi Limit: Check that the two black cables are plugged in and the element is fully built."

# ---- Measurement Test Failures ----
MEASUREMENT_OUT_OF_TOLERANCE = "{pin_config} = {value}Ω (expected {min_spec}–{max_spec}Ω)"
MEASUREMENT_TIMEOUT = "Measurement timed out after {timeout} seconds\n Check that DMM is powered on."


# =================================================================================
# HELPER FUNCTIONS
# =================================================================================

# =================================================================================
# LEGACY ERROR CONSTANTS (for backward compatibility with drivers)
# =================================================================================

# ---- ERB08 Relay Driver Errors ----
ERROR_ERB08_INIT = "Failed to initialize ERB08: {error}"
ERROR_ERB08_SHUTDOWN = "Failed to shutdown ERB08: {error}"
ERROR_ERB08_SET_RELAY = "Failed to set relay {bit} -> {state}: {error}"
ERROR_ERB08_ALL_OFF = "Failed to set all relays OFF: {error}"
ERROR_ERB08_ALL_ON = "Failed to set all relays ON: {error}"
ERROR_ERB08_APPLY_MAPPING = "Failed to apply mapping: {error}"
ERROR_ERB08_PIN1TO6_CLOSE = "Failed to close Pin1to6: {error}"
ERROR_ERB08_PIN1TO6_OPEN = "Failed to open Pin1to6: {error}"
ERROR_ERB08_PIN2TO5_CLOSE = "Failed to close Pin2to5: {error}"
ERROR_ERB08_PIN2TO5_OPEN = "Failed to open Pin2to5: {error}"
ERROR_ERB08_PIN3TO4_CLOSE = "Failed to close Pin3to4: {error}"
ERROR_ERB08_PIN3TO4_OPEN = "Failed to open Pin3to4: {error}"

# ---- Hipot Errors ----
ERROR_HIPOT_AR3865_INIT = "Failed to initialize AR3865: {error}"
ERROR_HIPOT_AR3865_SHUTDOWN = "Failed to shutdown AR3865: {error}"
ERROR_HIPOT_AR3865_CONFIG = "Failed to apply config: {error}"
ERROR_HIPOT_AR3865_RUN = "Run failed: {error}"
ERROR_HIPOT_AR3865_QUICK_RUN = "Quick run failed: {error}"
ERROR_HIPOT_AR3865_FILE_RUN = "Run from file failed: {error}"

# ---- UT61E Errors ----
ERROR_UT61E_INIT = "Failed to initialize UT61E: {error}"
ERROR_UT61E_TIMEOUT = "Timeout reading from UT61E: {error}"
ERROR_UT61E_READ = "Failed to read from UT61E: {error}"
ERROR_UT61E_RESISTANCE = "Failed to read resistance: {error}"
ERROR_UT61E_MULTIPLE = "Failed to read multiple samples: {error}"
ERROR_UT61E_FLUSH = "Failed to flush buffer: {error}"
ERROR_UT61E_PARSE_INVALID = "Invalid format: '{text}' (parts: {parts})"

# ---- Relay Info Messages (for logging) ----
INFO_RELAY_PIN1TO6_CLOSED = "RELAY: Pin1to6 closed with {delay}ms settling delay"
INFO_RELAY_PIN1TO6_OPENED = "RELAY: Pin1to6 opened with {delay}ms delay"
INFO_RELAY_PIN2TO5_CLOSED = "RELAY: Pin2to5 closed with {delay}ms settling delay"
INFO_RELAY_PIN2TO5_OPENED = "RELAY: Pin2to5 opened with {delay}ms delay"
INFO_RELAY_PIN3TO4_CLOSED = "RELAY: Pin3to4 closed with {delay}ms settling delay"
INFO_RELAY_PIN3TO4_OPENED = "RELAY: Pin3to4 opened with {delay}ms delay"


# =================================================================================
# HELPER FUNCTIONS
# =================================================================================

def format_error(template: str, **kwargs) -> str:
    """Format an error message template with provided keyword arguments."""
    try:
        return template.format(**kwargs)
    except KeyError as e:
        return f"{template} (Missing placeholder: {e})"


def format_info(template: str, **kwargs) -> str:
    """Format an informational message template with provided keyword arguments."""
    try:
        return template.format(**kwargs)
    except KeyError as e:
        return f"{template} (Missing placeholder: {e})"


def format_test_failure_message(error_msg: str) -> str:
    """Format a test failure message with bold "TEST FAILED" header.
    
    Uses HTML for rich text formatting in Qt dialogs.
    
    Args:
        error_msg: The raw error message from error_messages.py
    
    Returns:
        Formatted message with bold header and error details
    """
    return f"<b>TEST FAILED</b><br><br>{error_msg}"
