"""Shared Qt controls, theme, and layout for application pages."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

NAMES = {"mic": "Микрофон", "system": "Система"}
TARGETS = {"off": "Без перевода", "ru": "На русский", "en": "На английский"}
STYLE = """
QWidget {background:#12171f; color:#e8eff6; font: 14px 'Segoe UI';}
QLabel#title {font-size:23px; font-weight:700;}
QLabel#muted {color:#a1b1c2; font-size:13px;}
QLabel#status {background:#1b3035; color:#79edda; padding:6px 12px; border-radius:12px;}
QTabWidget::pane {border:0; border-top:1px solid #334052; padding-top:12px;}
QTabBar::tab {padding:10px 22px; color:#a1b1c2; border-bottom:3px solid transparent;}
QTabBar::tab:selected {color:#70edda; border-bottom-color:#55decb;}
QComboBox, QPushButton, QSpinBox, QPlainTextEdit {background:#202936; border:1px solid #364357;
border-radius:8px; padding:8px 12px;}
QComboBox {padding-right:22px;}
QComboBox QAbstractItemView {background:#202936; selection-background-color:#37605f;}
QPlainTextEdit {background:#0d1219; font-size:16px; padding:14px;}
QPushButton:checked {color:#70edda;border-color:#55decb;}
QPushButton:hover, QComboBox:hover {background:#2b3849; border-color:#54718c;}
QPushButton#primary {background:#63e4cf; color:#102626; font-weight:700; padding:11px 22px;}
QPushButton#primary:hover {background:#96f4e3;}
QPushButton#stop {background:#fd998f; color:#341918; font-weight:700; padding:11px 22px;}
QWidget:disabled {color:#768495;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:17px; height:17px;}
QSlider::groove:horizontal {height:5px; background:#344153; border-radius:2px;}
QSlider::sub-page:horizontal {background:#63e4cf;}
QSlider::handle:horizontal {width:16px; margin:-6px 0; border-radius:8px; background:#94f3e4;}
QMenu::item {padding:8px 18px;}
QMenu::item:selected {background:#324653;}
"""


def logo():
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#63e4cf"))
    p.drawRoundedRect(0, 0, 48, 48, 13, 13)
    p.setBrush(QColor("#102626"))
    for i, h in enumerate((10, 22, 32, 18, 8)):
        p.drawRoundedRect(8 + i * 7, (48-h)//2, 4, h, 2, 2)
    p.end()
    return QIcon(pix)


def label(text, name="muted"):
    item = QLabel(text)
    item.setObjectName(name)
    return item


def button(text, fn, primary=False):
    item = QPushButton(text)
    if primary:
        item.setObjectName("primary")
    item.setCursor(Qt.PointingHandCursor)
    item.clicked.connect(fn)
    return item


def combo(mapping, default):
    box = QComboBox()
    for key, value in mapping.items():
        box.addItem(value, key)
    box.setCurrentIndex(max(0, box.findData(default)))
    return box


def row(*items):
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


class Page(QWidget):
    message_changed = Signal(str)
    models_requested = Signal()

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.content = QVBoxLayout(self)
        self.content.setContentsMargins(1, 6, 1, 1)
        self.content.setSpacing(13)
