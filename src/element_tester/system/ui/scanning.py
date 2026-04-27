# scanning.py
from __future__ import annotations
from typing import Optional

from PyQt6 import QtWidgets, QtCore, QtGui
from PyQt6.QtWidgets import QMessageBox

try:
    from element_tester.system.ui.debug import DebugDialog
except Exception:
    DebugDialog = None

try:
    from element_tester.system.ui.settings_dialog import SettingsDialog
except Exception:
    SettingsDialog = None

try:
    from element_tester.system.core.test_runner import should_use_simulate_mode
except Exception:
    # Fallback: treat nothing as a special combo if import fails
    def should_use_simulate_mode(work_order: str, part_number: str) -> bool:  # type: ignore[misc]
        return False


class ScanWindow(QtWidgets.QWidget):
    """
    First screen shown on startup.

    - Scan Work Order Number
    - Scan Part Number
    - START → emits scanCompleted(work_order, part_number)
    - EXIT  → closes program
    """

    scanCompleted = QtCore.pyqtSignal(str, str)

    def __init__(self, parent: Optional[QtWidgets.QWidget] = None):
        super().__init__(parent)
        self.setWindowTitle("Scan Work Order / Part Number")
        self.resize(900, 600)
        self._build_ui()
        self._wire_signals()

    # ---------------- UI ----------------
    def _build_ui(self):
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#E8D7C6"))
        self.setPalette(pal)

        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(40, 30, 40, 30)
        root.setSpacing(32)

        # ---- Scan Work Order ----
        self.work_header = self._make_header_label("Scan Work Order Number")
        root.addWidget(self.work_header)

        self.work_edit = self._make_input_line()
        wo_row = QtWidgets.QHBoxLayout()
        wo_row.addStretch(1)
        wo_row.addWidget(self.work_edit, 3)
        wo_row.addStretch(1)
        root.addLayout(wo_row)

        root.addSpacing(24)

        # ---- Scan Part Number ----
        self.part_header = self._make_header_label("Scan Part Number:")
        root.addWidget(self.part_header)

        self.part_edit = self._make_input_line()
        pn_row = QtWidgets.QHBoxLayout()
        pn_row.addStretch(1)
        pn_row.addWidget(self.part_edit, 3)
        pn_row.addStretch(1)
        root.addLayout(pn_row)

        root.addStretch(1)

        # ---- Bottom Buttons: START / EXIT ----
        btn_row = QtWidgets.QHBoxLayout()
        btn_row.addStretch(1)

        self.btn_start = QtWidgets.QPushButton("START")
        self.btn_exit = QtWidgets.QPushButton("EXIT")

        self._style_main_button(self.btn_start, bg="#4CAF50")
        self._style_main_button(self.btn_exit, bg="#C62828")

        self.btn_start.setEnabled(False)   # enabled once both fields filled

        btn_row.addWidget(self.btn_start)
        btn_row.addSpacing(20)
        btn_row.addWidget(self.btn_exit)

        btn_row.addStretch(1)
        root.addLayout(btn_row)

        # ---- Notification Area ----
        self.notification_label = QtWidgets.QLabel("")
        self.notification_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.notification_label.setMinimumHeight(44)
        f_notif = self.notification_label.font()
        f_notif.setPointSize(13)
        f_notif.setBold(True)
        self.notification_label.setFont(f_notif)
        self.notification_label.setStyleSheet(
            """
            QLabel {
                background-color: #C62828;
                color: #FFFFFF;
                font-weight: bold;
                border-radius: 4px;
                padding: 6px 10px;
            }
            """
        )
        self.notification_label.hide()
        root.addWidget(self.notification_label)

        # ---- Revision Date (bottom left) ----
        revision_row = QtWidgets.QHBoxLayout()
        self.revision_label = QtWidgets.QLabel("Last Revision: April 27, 2026 | 11.48PM")
        self.revision_label.setStyleSheet(
            """
            QLabel {
                background-color: #FFFFFF;
                color: #000000;
                padding: 4px 8px;
                border: 1px solid #CCCCCC;
                border-radius: 4px;
            }
            """
        )
        f = self.revision_label.font()
        f.setPointSize(10)
        self.revision_label.setFont(f)
        revision_row.addWidget(self.revision_label)
        revision_row.addStretch(1)
        
        # Settings button (cog icon)
        self.btn_settings = QtWidgets.QPushButton()
        self.btn_settings.setFixedSize(40, 40)
        self.btn_settings.setToolTip("Settings")
        
        # Load settings icon from widgets folder
        try:
            from pathlib import Path
            icon_path = Path(__file__).parent.parent / "widgets" / "settings_cog.svg"
            if icon_path.exists():
                self.btn_settings.setIcon(QtGui.QIcon(str(icon_path)))
                self.btn_settings.setIconSize(QtCore.QSize(24, 24))
        except Exception:
            self.btn_settings.setText("⚙")
        
        self.btn_settings.setStyleSheet("""
            QPushButton {
                background-color: #4A4A4A;
                border: 1px solid #333333;
                border-radius: 5px;
                color: #FFFFFF;
            }
            QPushButton:hover {
                background-color: #5C5C5C;
            }
        """)
        revision_row.addWidget(self.btn_settings)
        root.addLayout(revision_row)

        QtCore.QTimer.singleShot(0, self.work_edit.setFocus)

    # ---------------- Helpers ----------------
    def _make_header_label(self, text: str) -> QtWidgets.QLabel:
        lab = QtWidgets.QLabel(text)
        f = lab.font()
        f.setPointSize(24)
        f.setBold(True)
        lab.setFont(f)
        lab.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        lab.setMinimumHeight(60)
        lab.setStyleSheet(
            """
            QLabel {
                background-color: #8B6F47;
                color: #FFFFFF;
                padding: 10px;
            }
            """
        )
        return lab

    def _make_input_line(self) -> QtWidgets.QLineEdit:
        edit = QtWidgets.QLineEdit()
        edit.setPlaceholderText("Value")
        f = edit.font()
        f.setPointSize(16)
        edit.setFont(f)
        edit.setMinimumHeight(40)
        edit.setStyleSheet(
            """
            QLineEdit {
                background-color: #FFFFFF;
                color: #000000;
                border-radius: 8px;
                border: 2px solid #CCCCCC;
                padding: 6px 10px;
            }
            QLineEdit:focus {
                border: 2px solid #8B6F47;
            }
            """
        )
        return edit

    def _style_main_button(self, btn: QtWidgets.QPushButton, bg: str):
        btn.setMinimumWidth(160)
        btn.setMinimumHeight(45)
        f = btn.font()
        f.setPointSize(16)
        f.setBold(True)
        btn.setFont(f)
        btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {bg};
                color: white;
                border-radius: 10px;
                padding: 8px 18px;
            }}
            QPushButton:hover {{
                background-color: {bg}CC;
            }}
            QPushButton:disabled {{
                background-color: #999999;
            }}
            """
        )

    # ---------------- Logic ----------------
    def _wire_signals(self):
        self.work_edit.returnPressed.connect(self._focus_part)
        self.part_edit.returnPressed.connect(self._emit_scan_completed)

        # Enable START when both fields have values
        self.work_edit.textChanged.connect(self._check_ready)
        self.part_edit.textChanged.connect(self._check_ready)

        # Clear notification banner whenever operator edits either field
        self.work_edit.textChanged.connect(self._clear_notification)
        self.part_edit.textChanged.connect(self._clear_notification)

        # Button actions
        self.btn_start.clicked.connect(self._emit_scan_completed)
        self.btn_exit.clicked.connect(self._exit_app)
        self.btn_settings.clicked.connect(self._on_settings_clicked)
        # Optional debug button (only if present in UI)
        btn_dbg = getattr(self, "btn_debug", None)
        if btn_dbg is not None:
            btn_dbg.clicked.connect(self._on_debug_clicked)

    def _focus_part(self):
        self.part_edit.setFocus()
        self.part_edit.selectAll()

    def _check_ready(self):
        wo = self.work_edit.text().strip()
        pn = self.part_edit.text().strip()
        self.btn_start.setEnabled(bool(wo and pn))

    def clear_fields(self):
        """Clear both input fields and reset START button state."""
        self.work_edit.clear()
        self.part_edit.clear()
        self.btn_start.setEnabled(False)
        self._clear_notification()
        self.work_edit.setFocus()

    def showEvent(self, event):
        """Override showEvent to clear fields whenever window is shown."""
        super().showEvent(event)
        self.clear_fields()

    def _emit_scan_completed(self):
        wo = self.work_edit.text().strip()
        pn = self.part_edit.text().strip()
        if not wo or not pn:
            QtWidgets.QMessageBox.warning(self, "Missing Data",
                "Please scan both the Work Order and Part Number.")
            return

        # Special combos (e.g. TEST/TEST, DEMO/DEMO) bypass all format checks.
        # The full list lives in test_runner.should_use_simulate_mode — add new
        # combos there and they will automatically be allowed through here too.
        if should_use_simulate_mode(wo, pn):
            self._clear_notification()
            self.scanCompleted.emit(wo, pn)
            return

        # Normal path: Work Order must be exactly 5 digits
        if len(wo) != 5 or not wo.isdigit():
            self._show_notification("Work Order Number entered incorrectly. Try again.")
            return

        # Normal path: Part Number must be exactly 7 digits
        if len(pn) != 7 or not pn.isdigit():
            self._show_notification("Part Number entered incorrectly. Try again.")
            return

        self._clear_notification()
        self.scanCompleted.emit(wo, pn)

    def _show_notification(self, message: str) -> None:
        """Display an error message in the notification area at the bottom."""
        self.notification_label.setText(message)
        self.notification_label.show()

    def _clear_notification(self) -> None:
        """Hide the notification area and clear its text."""
        self.notification_label.hide()
        self.notification_label.setText("")

    def _exit_app(self):
        QtWidgets.QApplication.quit()

    def _on_debug_clicked(self):
        if DebugDialog is None:
            QMessageBox.warning(self, "Debug Not Available", "DebugDialog import failed or is unavailable.")
            return

        actions = { "Placeholder": lambda: None }
        dlg = DebugDialog(actions)
        dlg.exec()  # <-- This shows the dialog modally

    def _on_settings_clicked(self):
        """Open settings dialog."""
        if SettingsDialog is None:
            QMessageBox.warning(self, "Settings Not Available", "SettingsDialog import failed or is unavailable.")
            return
        
        dlg = SettingsDialog(self)
        dlg.exec()


def main() -> int:
    import sys

    app = QtWidgets.QApplication(sys.argv)
    w = ScanWindow()

    def dbg(wo, pn):
        print("Scan Completed:", wo, pn)

    w.scanCompleted.connect(dbg)
    w.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
