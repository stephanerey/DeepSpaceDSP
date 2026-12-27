"""Qt Fusion dialog surfaces and high-contrast control indicators."""
from pathlib import Path


DIALOG_STYLE = """
QDialog {
    background-color: #071522;
    selection-background-color: #19617d;
    selection-color: #ffffff;
}
QDialog QTabWidget::pane { background-color: #102236; border: 1px solid #29465d; }
/* Fusion fills the inner stack and its pages separately from the outer pane. */
QDialog QStackedWidget, QDialog QStackedWidget > QWidget,
QDialog QScrollArea > QWidget > QWidget { background-color: #102236; }
QDialog QTabBar::tab {
    background-color: #0c1c2d; color: #b4cde1;
    border-bottom: 2px solid #29465d; padding: 7px 10px;
}
QDialog QTabBar::tab:hover { background-color: #17334c; color: #ffffff; }
QDialog QTabBar::tab:selected {
    background-color: #15344e; color: #55e3ee; border-bottom-color: #39d5e4;
}
QDialog QGroupBox {
    background-color: #102236; border: 1px solid #41627b;
    border-radius: 5px; margin-top: 10px; padding-top: 9px;
}
QDialog QGroupBox::title {
    subcontrol-origin: margin; left: 8px; padding: 0 5px; color: #bfe9fa;
}
QDialog QAbstractItemView, QDialog QTextEdit, QDialog QPlainTextEdit {
    background-color: #0b1c2c; alternate-background-color: #102a40;
    color: #f0f7ff; border: 1px solid #426481; gridline-color: #29465d;
    selection-background-color: #19617d; selection-color: #ffffff;
}
QDialog QHeaderView, QDialog QHeaderView::section, QDialog QTableCornerButton::section {
    background-color: #17334c; color: #dceaf4; border: none; padding: 4px 6px;
}
QDialog QComboBox, QDialog QLineEdit, QDialog QAbstractSpinBox {
    background-color: #0a1e2f; color: #f5faff;
    border: 1px solid #4d718c; border-radius: 4px; padding: 4px 7px;
    selection-background-color: #19617d; selection-color: #ffffff;
}
QDialog QComboBox, QDialog QAbstractSpinBox { padding-right: 22px; }
QDialog QAbstractSpinBox QLineEdit, QDialog QComboBox QLineEdit {
    border: none; padding: 0; background-color: transparent;
}
QDialog QComboBox:focus, QDialog QLineEdit:focus, QDialog QAbstractSpinBox:focus,
QDialog QTextEdit:focus, QDialog QPlainTextEdit:focus { border-color: #39d5e4; }
QDialog QComboBox::drop-down, QDialog QAbstractSpinBox::up-button,
QDialog QAbstractSpinBox::down-button {
    background-color: #23465f; width: 19px; border: none;
    subcontrol-origin: border; margin: 1px;
}
QDialog QAbstractSpinBox::up-button { subcontrol-position: top right; margin-bottom: 0; }
QDialog QAbstractSpinBox::down-button { subcontrol-position: bottom right; margin-top: 0; }
QDialog QComboBox::drop-down:hover, QDialog QAbstractSpinBox::up-button:hover,
QDialog QAbstractSpinBox::down-button:hover { background-color: #316582; }
QDialog QAbstractSpinBox::up-arrow { image: url("@THEME@/up.svg"); }
QDialog QComboBox::down-arrow, QDialog QAbstractSpinBox::down-arrow {
    image: url("@THEME@/down.svg");
}
QDialog QCheckBox { spacing: 7px; }
QDialog QCheckBox::indicator, QDialog QGroupBox::indicator {
    width: 14px; height: 14px; border-radius: 3px;
    background-color: #0a1e2f; border: 1px solid #7899ae;
}
QDialog QCheckBox::indicator:hover, QDialog QCheckBox::indicator:focus { border-color: #39d5e4; }
QDialog QCheckBox::indicator:checked, QDialog QGroupBox::indicator:checked {
    background-color: #39d5e4; border-color: #39d5e4; image: url("@THEME@/check.svg");
}
QDialog QDialogButtonBox QPushButton { min-width: 74px; padding: 5px 8px; }
QDialog QPushButton:default { background-color: #185064; border-color: #39d5e4; }
QDialog QPushButton:hover, QDialog QPushButton:focus { background-color: #245674; border-color: #55e3ee; }
QDialog QPushButton:pressed { background-color: #12374a; }
QDialog QWidget:disabled, QDialog QTabBar::tab:disabled, QDialog QGroupBox::title:disabled {
    color: #a4bbcd;
}
QDialog QPushButton:disabled, QDialog QComboBox:disabled, QDialog QAbstractSpinBox:disabled,
QDialog QLineEdit:disabled, QDialog QTextEdit:disabled, QDialog QPlainTextEdit:disabled {
    background-color: #152b3e; border-color: #324c61; color: #a4bbcd;
}
QDialog QComboBox::drop-down:disabled, QDialog QAbstractSpinBox::up-button:disabled,
QDialog QAbstractSpinBox::down-button:disabled { background-color: #1c3449; }
QDialog QCheckBox::indicator:disabled, QDialog QGroupBox::indicator:disabled { border-color: #6a889e; }
QDialog QCheckBox::indicator:checked:disabled, QDialog QGroupBox::indicator:checked:disabled {
    background-color: #8eacbf;
}
""".replace("@THEME@", Path(__file__).resolve().parent.as_posix())
