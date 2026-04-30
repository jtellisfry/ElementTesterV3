# Element Tester Recreation Guide

## Overview
This guide provides detailed instructions for recreating the Element Tester program from scratch. The Element Tester is a PyQt6-based high-voltage test automation system that measures resistance across heating elements using two separate relay boards for independent left and right side testing.

## Prerequisites
- Python 3.8+
- PyQt6
- Hardware dependencies (optional for simulate mode):
  - MCC USB-ERB08 Relay Boards (2 units)
  - AR 3865 Hipot Tester
  - UT61E or UT161E Multimeter
- Windows environment (primary development platform)

## Project Structure Setup
1. Create the root directory: `ElementTesterV3`
2. Set up virtual environment: `python -m venv .venv`
3. Activate venv and install dependencies:
   ```
   pip install -r requirements.txt
   ```
## Hardware Configuration
- **Two MCC USB-ERB08 Relay Boards**:
  - Board 0: Controls L connector (6-pin)
  - Board 1: Controls R connector (9-pin)
- **Independent Testing**: Each side measured separately
- **Pin Pairs**: 1-6, 2-5, 3-4 for each connector
- **Measurement Sequence**: Left (board 0) first, then right (board 1)

## Architecture Implementation

### 1. Core Framework (test_runner.py)
Create `system/core/test_runner.py` with:
- `TestRunner` class managing hardware initialization
- Two relay drivers: `relay_driver_left` (board 0), `relay_driver_right` (board 1)
- Test discovery via `_discover_numbered_test_modules()`
- Test selection dialog with persistence
- Main sequence: `run_full_sequence()` → `run_measuring()` → `run_hypot()`


### 2. UI Components

#### Main Test Window (testing.py)
- PyQt6 QWidget with HYPOT and MEASURING sections
- L/R panels for measurement display
- SETTINGS button opening test selection
- DEBUG button for debug dialog
- Methods: `update_measurement(side, row_index, text, passed)`

#### Scanning Window (scanning.py)
- Work Order and Part Number input
- Emits `scanCompleted` signal

### 3. Driver Implementation (3-Layer Pattern)

#### Transport Layer
For each driver, create `transport.py`:
- Handle raw I/O (VISA, serial, USB HID, MCC API)
- Graceful degradation to simulate mode
- Example: `AR3865Transport` for serial communication

#### Commands Layer
Create `commands.py` with SCPI/protocol commands:
- Small, focused functions like `cmd_set_voltage(v)`
- No logic, just instruction building

#### Procedures Layer
Create `procedures.py` with practical sequences:
- Session management, configuration bundles
- Example: `AR3865Procedures.run_once_blocking()`

### 4. Test Programs

#### Measurement Tests (measurement_test/__init__.py)
- `run_all_measurements()` function
- Discovers and executes numbered test modules
- Filters by `selected_tests`
- Handles L/R independent measurements
- Returns pass/fail with values dict

#### Hipot Tests (hipot_test/__init__.py)
- `run_all_hypot_tests()` function
- Similar structure to measurements
- Executes hipot sequences with voltage/current checks
- there will be functionality so that you can choose which hypot test is being executed because there will only ever be one of them being executed

#### Individual Test Modules
Create numbered modules like `test_1_leftpin1to6.py`:
- Implement `run_test()`
- Use drivers dict: `relay_driver_left`, `relay_driver_right`, `meter_driver`
- Return measurement results

### 5. Hardware Drivers

#### AR3865 Hipot Tester
- Serial connection (COM6, 38400 baud)
- SCPI commands for voltage, current, timing
- Status/result queries

#### MCC USB-ERB08 Relay Boards
- Two boards: board_num=0 (L), board_num=1 (R)
- Ports 12-13 for relays 0-7
- Active-high/low configurable

#### Multimeters (UT61E/UT161E)
- USB HID interface
- Continuous packet reading
- ES51922 protocol parsing

## Key Implementation Details

### Test Selection and Persistence
- `test_selection()` returns dict of {module_name: bool}
- Store in `TestRunner._selected_tests`
- Filter module lists before execution
- UI callback: `open_test_selection()` → update selection → log to measurement log

### Independent L/R Testing
- Initialize two relay drivers separately
- For each pin pair: measure L first, update UI, then R
- Values stored as LP1to6, RP1to6, etc.
- UI columns populated individually

### Simulate Mode
- All drivers support simulate=True
- Mock hardware responses
- Full UI flow testing without hardware

### Result Logging
- JSONL and TXT formats in `data/results/`
- Fields: timestamp, WO, PN, measurement values
- Human-readable with pass/fail status

## Entry Points and CLI
- Main entry: `python src/element_tester/system/core/test_runner.py`
- CLI options: `--simulate`, `--select-tests`
- PyQt6 app with dark palette
- Scan window → config dialog → main test window

## Testing and Validation
1. Run in simulate mode: `python src/element_tester/system/core/test_runner.py --simulate`
2. Test selection: `--simulate --select-tests`
3. Verify L/R independent measurements
4. Check UI updates and logging
5. Validate hardware integration (when available)

## Common Pitfalls and Solutions
- Import path issues: Use `Path(__file__).resolve().parents[3]` for SRC_ROOT
- Hardware dependencies: Wrap in try/except, default to simulate
- Relay polarity: Handle active-high/low in commands
- UI threading: Use `QtWidgets.QApplication.processEvents()` for updates

## Final Validation
- Full test sequence with demo mode (WO=00000, PN=0000000)
- Hardware mode with real devices
- Result files contain expected fields
- Test selection persists and filters correctly