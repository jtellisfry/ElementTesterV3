from __future__ import annotations
from typing import Tuple
from PyQt6 import QtWidgets, QtCore, QtGui


class ClickableZone(QtWidgets.QFrame):
    """A clickable zone that triggers an action when clicked anywhere."""
    clicked = QtCore.pyqtSignal()
    
    def __init__(self, text: str, parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self.setMinimumSize(140, 100)
        self.setMaximumWidth(190)
        self.setStyleSheet("""
            QFrame {
                background-color: #476F8B;
                border: 3px solid #364A5C;
                border-radius: 12px;
            }
            QFrame:hover {
                background-color: #5C7E9D;
                border: 3px solid #364A5C;
            }
        """)
        
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        
        label = QtWidgets.QLabel(text)
        label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        label.setFont(self._big_font(32))
        label.setStyleSheet("color: white; border: none; background: transparent;")
        layout.addWidget(label)
    
    def _big_font(self, pts: int) -> QtGui.QFont:
        f = QtGui.QFont()
        f.setPointSize(pts)
        f.setBold(True)
        return f
    
    def mousePressEvent(self, a0):
        self.clicked.emit()
        super().mousePressEvent(a0)


class TouchSelector(QtWidgets.QWidget):
    """A touch-friendly selector: large left/right clickable zones and a central value display.

    Keeps a hidden QComboBox as the data store so callers can use `currentData()`.
    """

    def __init__(self, items: Tuple[int, ...], parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self._items = list(items)
        self._combo = QtWidgets.QComboBox()
        for it in self._items:
            self._combo.addItem(str(it), it)
        self._combo.setCurrentIndex(0)
        
        # Add border and background
        self.setStyleSheet("""
            TouchSelector {
                background-color: #C6D7E8;
                border: 4px solid #476F8B;
                border-radius: 16px;
            }
        """)

        h = QtWidgets.QHBoxLayout(self)
        h.setContentsMargins(12, 12, 12, 12)
        h.setSpacing(12)

        # Left clickable zone
        self.zone_prev = ClickableZone("❮")
        self.zone_prev.setMinimumSize(140, 100)
        
        # Center value display
        self.value_label = QtWidgets.QLabel(str(self._items[0]))
        self.value_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.value_label.setMinimumWidth(260)
        self.value_label.setMinimumHeight(100)
        self.value_label.setFont(self._big_font(28))
        self.value_label.setStyleSheet("""
            QLabel {
                color: #00153D;
                background-color: white;
                border: 3px solid #476F8B;
                border-radius: 12px;
                padding: 10px;
            }
        """)
        
        # Right clickable zone
        self.zone_next = ClickableZone("❯")
        self.zone_next.setMinimumSize(140, 100)

        h.addWidget(self.zone_prev)
        h.addWidget(self.value_label, stretch=1)
        h.addWidget(self.zone_next)

        self.zone_prev.clicked.connect(self._decrement)
        self.zone_next.clicked.connect(self._increment)
        
        # Store references for backward compatibility
        self.btn_prev = self.zone_prev
        self.btn_next = self.zone_next

        # keep hidden combo for API compatibility
        self._combo.hide()

    def _big_font(self, pts: int) -> QtGui.QFont:
        f = QtGui.QFont()
        f.setPointSize(pts)
        f.setBold(True)
        return f

    def _increment(self):
        idx = self._combo.currentIndex()
        idx = (idx + 1) % len(self._items)
        self._combo.setCurrentIndex(idx)
        self.value_label.setText(str(self._items[idx]))

    def _decrement(self):
        idx = self._combo.currentIndex()
        idx = (idx - 1) % len(self._items)
        self._combo.setCurrentIndex(idx)
        self.value_label.setText(str(self._items[idx]))

    # API compatibility methods
    def currentData(self):
        return self._combo.currentData()

    def currentIndex(self):
        return self._combo.currentIndex()

    def setCurrentIndex(self, idx: int):
        self._combo.setCurrentIndex(idx)
        self.value_label.setText(str(self._items[idx]))

class ConfigurationWindow(QtWidgets.QDialog):
    """Configuration form shown after scanning WO/PN.

    - Choose element voltage and wattage from predefined tuples
    - Emits `configConfirmed(voltage, wattage)` when Continue pressed
    - Part numbers are associated with default voltage/wattage combinations
    """

    configConfirmed = QtCore.pyqtSignal(int, int)

    VOLTAGE_OPTIONS: Tuple[int, ...] = (208,220,230,240,440,480)
    WATTAGE_OPTIONS: Tuple[int, ...] = (7000,8500,9000,11000,12800,14000)

    # Part number to voltage/wattage association: (voltage, wattage, part_number)
    # Add entries for each part number that should have a default configuration
    PART_NUMBER_CONFIG: Tuple[tuple[int, int, str], ...] = (
        (208, 7000, "8074598"),
        (230, 7000, "8074599"),
        (240, 7000, "8074600"),
        (480, 7000, "8074602"),
        (208, 8500, "8074656"),
        (220, 8500, "8074604"),
        (230, 8500, "8074605"),
        (480, 8500, "8074609"),
    )

    # Manual mapping: keys are (voltage, wattage) tuples, values are (r_min_ohm, r_max_ohm).
    # Populate this mapping with the exact ranges you want for each combo.
    RESISTANCE_RANGE: dict[tuple[int, int], tuple[float, float]] = {
        (208, 7000): (16.8, 19.5),
        (230, 7000): (20.0, 23.2),
        (240, 7000): (23.4, 25.9),
        (480, 7000): (89.6, 103.7),
        (208, 8500): (13.9, 16.6),
        (220, 8500): (16.8, 17.6),
        (230, 8500): (17.7, 18.9),
        (240, 8500): (19.0, 21.3),
        (480, 8500): (73.0, 85.2),
    }

    def __init__(self, work_order: str, part_number: str, parent: QtWidgets.QWidget | None = None):
        super().__init__(parent)
        self.work_order = work_order
        self.part_number = part_number
        self.setWindowTitle("Configuration")
        self.resize(1100, 700)
        
        # Find the default voltage and wattage for this part number
        self._default_voltage, self._default_wattage = self._get_default_config_for_part(part_number)
        
        self._build_ui()

    def _build_ui(self):
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#C6D7E8"))
        self.setPalette(pal)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(50, 35, 50, 35)
        root.setSpacing(20)

        # Header
        header = QtWidgets.QLabel("Configuration")
        f = header.font()
        f.setPointSize(40)
        f.setBold(True)
        header.setFont(f)
        header.setText(header.text().upper())
        header.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        header.setMinimumHeight(80)
        header.setStyleSheet(
            "background-color: #476F8B; color: white; padding: 10px; border-radius: 8px;"
        )
        root.addWidget(header)
        # Create visually prominent, rounded bars for the two fields.
        # Each bar contains a centered label and the combo box (combo is visually embedded).
        def _make_field(title: str, items: Tuple[int, ...]) -> tuple[QtWidgets.QWidget, TouchSelector]:
            container = QtWidgets.QWidget()
            container.setMinimumHeight(185)
            container.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
            container.setStyleSheet(
                "background-color: #FFE0C8; border-radius: 12px;"
            )
            lay = QtWidgets.QVBoxLayout(container)
            lay.setContentsMargins(20, 15, 20, 15)

            label = QtWidgets.QLabel(title)
            lf = label.font()
            lf.setPointSize(20)
            lf.setBold(True)
            label.setFont(lf)
            label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet("color: #00153D;")

            selector = TouchSelector(items)

            lay.addWidget(label)
            lay.addWidget(selector, alignment=QtCore.Qt.AlignmentFlag.AlignCenter)
            return container, selector

        v_widget, self.voltage_combo = _make_field("Element Voltage(V)", self.VOLTAGE_OPTIONS)
        w_widget, self.wattage_combo = _make_field("Element Wattage(W)", self.WATTAGE_OPTIONS)
        
        # Set selectors to part number defaults
        self._set_selector_to_value(self.voltage_combo, self._default_voltage)
        self._set_selector_to_value(self.wattage_combo, self._default_wattage)

        # Add a bit of spacing between the bars
        root.addWidget(v_widget)
        root.addSpacing(15)
        root.addWidget(w_widget)
        
        # Resistance range label (touch-friendly large text)
        self.range_label = QtWidgets.QLabel("")
        rf = self.range_label.font()
        rf.setPointSize(18)
        rf.setBold(True)
        self.range_label.setFont(rf)
        self.range_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.range_label.setStyleSheet(
            "background-color: #476F8B; color: #FFFFFF; padding: 6px 10px; border-radius: 4px;"
        )
        root.addSpacing(12)
        root.addWidget(self.range_label)

        # Wire selector zones to update the computed resistance label
        try:
            self.voltage_combo.zone_prev.clicked.connect(self._update_resistance_label)
            self.voltage_combo.zone_next.clicked.connect(self._update_resistance_label)
            self.wattage_combo.zone_prev.clicked.connect(self._update_resistance_label)
            self.wattage_combo.zone_next.clicked.connect(self._update_resistance_label)
        except Exception:
            # If selectors are not TouchSelector (fallback), ignore
            pass

        # Initialize the label text
        self._update_resistance_label()

        # Spacer
        root.addStretch(1)

        # Buttons
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_continue = QtWidgets.QPushButton("CONTINUE")
        self.btn_exit = QtWidgets.QPushButton("EXIT")
        self._style_main_button(self.btn_continue, bg="#4CAF50")
        self._style_main_button(self.btn_exit, bg="#C62828")

        btn_row.addWidget(self.btn_continue)
        btn_row.addSpacing(30)
        btn_row.addWidget(self.btn_exit)
        btn_row.addStretch(1)

        root.addLayout(btn_row)

        # Signals
        self.btn_continue.clicked.connect(self._on_continue)
        self.btn_exit.clicked.connect(self.reject)

    def _style_main_button(self, btn: QtWidgets.QPushButton, bg: str = "#4CAF50"):
        btn.setMinimumWidth(180)
        btn.setMinimumHeight(70)
        f = btn.font()
        f.setPointSize(18)
        f.setBold(True)
        btn.setFont(f)
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; color: white; border-radius: 10px; padding: 10px 20px; }}"
        )

    def _get_default_config_for_part(self, part_number: str) -> tuple[int, int]:
        """
        Look up the part number in PART_NUMBER_CONFIG and return (voltage, wattage).
        If part number not found, returns first voltage and wattage as defaults.
        
        Args:
            part_number: Part number string (e.g., "ELOV0001")
            
        Returns:
            Tuple of (voltage, wattage) integers
        """
        part_num = part_number.strip().upper()
        for voltage, wattage, pn in self.PART_NUMBER_CONFIG:
            if pn.upper() == part_num:
                return voltage, wattage
        
        # Fallback to first options if not found
        return self.VOLTAGE_OPTIONS[0], self.WATTAGE_OPTIONS[0]

    def _set_selector_to_value(self, selector: TouchSelector, target_value: int) -> None:
        """
        Set a TouchSelector to display a specific value by finding it in the items list.
        
        Args:
            selector: TouchSelector widget to update
            target_value: The value to find and select
        """
        try:
            # Find the index of the target value in the selector's items
            idx = selector._items.index(target_value)
            selector.setCurrentIndex(idx)
            selector.value_label.setText(str(target_value))
        except (ValueError, AttributeError):
            # Value not found or selector doesn't have _items, keep default
            pass

    def _on_continue(self):
        v = int(self.voltage_combo.currentData())
        w = int(self.wattage_combo.currentData())
        # Emit configuration and close dialog with Accepted
        self.configConfirmed.emit(v, w)
        self.accept()

    def _compute_resistance_range(self, voltage: int, wattage: int) -> tuple[float, float]:
        """Return (r_min, r_max) in ohms for the given voltage and wattage.
        Uses `RESISTANCE_OVERRIDES` if present. If no mapping exists, returns (0.0, 0.0).
        """
        key = (int(voltage), int(wattage))
        return self.RESISTANCE_RANGE.get(key, (0.0, 0.0))

    def _update_resistance_label(self):
        try:
            v = int(self.voltage_combo.currentData())
            w = int(self.wattage_combo.currentData())
        except Exception:
            # fallback to first options
            v = int(self.VOLTAGE_OPTIONS[0])
            w = int(self.WATTAGE_OPTIONS[0])
        rmin, rmax = self._compute_resistance_range(v, w)
        if rmin == 0.0 and rmax == 0.0:
            self.range_label.setText(f"Resistance range: not configured for {v} V / {w} W")
        else:
            self.range_label.setText(f"Expected resistance: {rmin:.1f} - {rmax:.1f} Ω")

    @classmethod
    def get_configuration(cls, parent: QtWidgets.QWidget | None, wo: str, pn: str) -> tuple[int, int, tuple[float, float]] | None:
        dlg = cls(wo, pn, parent)
        res = dlg.exec()
        if res == QtWidgets.QDialog.DialogCode.Accepted:
            v = int(dlg.voltage_combo.currentData())
            w = int(dlg.wattage_combo.currentData())
            rmin, rmax = dlg._compute_resistance_range(v, w)
            return int(v), int(w), (float(rmin), float(rmax))
        return None


def main() -> int:
    import sys

    app = QtWidgets.QApplication(sys.argv)

    def _on_configured(v: int, w: int):
        print(f"Selected configuration: {v} V, {w} W")

    # Show dialog for manual inspection
    dlg = ConfigurationWindow("DEMO_WO", "DEMO_PN")
    dlg.configConfirmed.connect(_on_configured)
    dlg.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
