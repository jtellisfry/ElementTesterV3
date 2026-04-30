"""
Hypot In Progress Warning Dialog

Shows a persistent warning dialog while the hypot test is running.
Displays "DO NOT TOUCH ELEMENT\nHYPOT IN PROGRESS" with red styling.
The dialog stays on top and cannot be closed until the test completes.
"""
from PyQt6 import QtWidgets, QtCore, QtGui


class HypotInProgressDialog(QtWidgets.QDialog):
    """
    Modal warning dialog shown while hypot test is executing.
    Prevents operator from closing the dialog manually.
    """
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("HYPOT TEST IN PROGRESS")
        self.setModal(True)
        self.setMinimumSize(600, 400)
        
        # Make dialog stay on top and prevent closing, but allow main window interaction
        self.setWindowFlags(
            QtCore.Qt.WindowType.Window |
            QtCore.Qt.WindowType.WindowStaysOnTopHint |
            QtCore.Qt.WindowType.FramelessWindowHint
        )
        self.setModal(False)  # Allow interaction with main window
        
        # Main layout
        layout = QtWidgets.QVBoxLayout()
        layout.setSpacing(40)
        layout.setContentsMargins(50, 50, 50, 50)
        
        # Warning icon
        icon_label = QtWidgets.QLabel("⚠")
        icon_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        icon_label.setStyleSheet("""
            QLabel {
                color: #e74c3c;
                font-size: 120px;
                font-weight: bold;
                background-color: transparent;
            }
        """)
        layout.addWidget(icon_label)
        
        # Main warning text
        warning_label = QtWidgets.QLabel("DO NOT TOUCH ELEMENT\nHYPOT IN PROGRESS")
        warning_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        warning_label.setStyleSheet("""
            QLabel {
                color: #e74c3c;
                font-size: 48px;
                font-weight: bold;
                background-color: transparent;
                line-height: 1.5;
            }
        """)
        layout.addWidget(warning_label)
        
        # Info text
        info_label = QtWidgets.QLabel("Wait for test to complete before interacting with the element.")
        info_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        info_label.setStyleSheet("""
            QLabel {
                color: #c0392b;
                font-size: 16px;
                font-weight: 500;
                background-color: transparent;
            }
        """)
        layout.addWidget(info_label)
        
        # Add stretch to push everything up
        layout.addStretch()
        
        self.setLayout(layout)
        
        # Center the dialog on the primary screen
        self.adjustSize()  # Ensure size is calculated
        screen = QtGui.QGuiApplication.primaryScreen().availableGeometry()
        self.move((screen.width() - self.width()) // 2, (screen.height() - self.height()) // 2)
        
        # Set background color to a light red/warning color
        self.setStyleSheet("""
            HypotInProgressDialog {
                background-color: #fadbd8;
                border: 3px solid #e74c3c;
            }
        """)
    
    def closeEvent(self, event):
        """
        Override close event to prevent manual closing.
        The dialog can only be closed programmatically via close_and_accept().
        """
        # Ignore user close attempts
        event.ignore()
    
    def keyPressEvent(self, event):
        """
        Override key press event to prevent closing with Escape or other keys.
        """
        # Ignore Escape and other close-related keys
        if event.key() not in (QtCore.Qt.Key.Key_Escape, QtCore.Qt.Key.Key_Enter, QtCore.Qt.Key.Key_Return):
            super().keyPressEvent(event)
    
    @staticmethod
    def show_during_test(parent=None):
        """
        Factory method to create and show the dialog.
        Returns the dialog instance so it can be closed later.
        """
        dialog = HypotInProgressDialog(parent)
        dialog.show()
        # Force UI update
        from PyQt6.QtWidgets import QApplication
        QApplication.processEvents()
        return dialog


def main():
    """Test/demo function to view the dialog."""
    from PyQt6.QtWidgets import QApplication, QVBoxLayout, QLabel, QPushButton, QWidget
    from PyQt6 import QtCore
    import sys
    
    app = QApplication(sys.argv)
    
    # Create main window
    main_window = QWidget()
    main_window.setWindowTitle("Hypot In Progress Dialog Demo")
    main_window.setGeometry(100, 100, 400, 300)
    
    layout = QVBoxLayout()
    label = QLabel("Click button to show Hypot In Progress dialog\n(Try to close it - it will prevent you!)")
    label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(label)
    
    # Create and show dialog
    dialog = None
    
    def show_dialog():
        nonlocal dialog
        dialog = HypotInProgressDialog.show_during_test(parent=main_window)
    
    def close_dialog():
        nonlocal dialog
        if dialog:
            dialog.close()
            dialog.deleteLater()
            dialog = None
    
    show_btn = QPushButton("Show Dialog")
    show_btn.clicked.connect(show_dialog)
    layout.addWidget(show_btn)
    
    close_btn = QPushButton("Close Dialog (programmatically)")
    close_btn.clicked.connect(close_dialog)
    layout.addWidget(close_btn)
    
    main_window.setLayout(layout)
    main_window.show()
    
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
