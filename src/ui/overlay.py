"""Desktop overlay window and its appearance controls."""
from PySide6.QtCore import Qt, QPoint, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QLabel, QSlider, QVBoxLayout, QWidget,
)

from .rows import CaptionRows
from .widgets import NAMES, Page, button, label, row


def fit_line(line, metrics, width):
    """Keep the label and the longest suffix that fits at the current font size."""
    label, separator, body = line.partition(" · ")
    prefix = label + separator if separator and label in NAMES.values() else ""
    words = (body if prefix else line).split()
    if not words:
        return ""
    if metrics.horizontalAdvance(prefix) > width * .6:
        prefix = ""
    if metrics.horizontalAdvance(prefix + words[-1]) > width:
        return prefix + metrics.elidedText(words[-1], Qt.ElideLeft,
                                            max(0, width - metrics.horizontalAdvance(prefix)))
    lo, hi = 0, len(words) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if metrics.horizontalAdvance(prefix + " ".join(words[mid:])) <= width:
            hi = mid
        else:
            lo = mid + 1
    return prefix + " ".join(words[lo:])


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setCursor(Qt.SizeAllCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.text = QLabel()
        self.text.setTextFormat(Qt.PlainText)
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setWordWrap(False)
        layout.addWidget(self.text)
        self.anchor = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.windowHandle().startSystemMove()

    def moveEvent(self, event):
        if self.isVisible():
            self.anchor = self.pos()

    def display(self, text, size, alpha, color):
        if not text:
            self.hide()
            return
        point = self.anchor
        screen = QApplication.screenAt(point) if point is not None else None
        rect = (screen or QApplication.primaryScreen()).availableGeometry()
        width = min(1050, int(rect.width() * .78))
        self.text.setStyleSheet(
            f"background:rgba(9,14,22,{alpha}%);color:{color};"
            f"font:600 {size}px 'Segoe UI';padding:12px 20px;border-radius:14px;")
        self.text.ensurePolished()
        metrics = self.text.fontMetrics()
        lines = [fit_line(line, metrics, width - 46) for line in text.splitlines()]
        self.text.setText("\n".join(lines))
        height = max(size + 34, self.text.sizeHint().height())
        self.setFixedSize(width, min(height, rect.height()))
        if screen is None:
            point = QPoint(rect.center().x() - width // 2, rect.bottom() - self.height() - 85)
        self.move(max(rect.left(), min(point.x(), rect.right()-width+1)),
                  max(rect.top(), min(point.y(), rect.bottom()-self.height()+1)))
        self.show()


class OverlayPage(Page):
    text_changed = Signal(str)
    style_changed = Signal()

    def __init__(self, store):
        super().__init__(store)
        self.overlay = Overlay()
        self.overlay.anchor = store.value("position")
        self.show_captions = False
        self.rows = CaptionRows(self)
        self.rows.changed.connect(self.redraw)
        layout = self.content
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setWordWrap(True)
        self.preview.setMinimumHeight(140)
        layout.addWidget(self.preview, 1)
        self.color = self.store.value("color", "#ffffff")
        for key, title, lo, hi, default in [
                ("font_size", "Размер шрифта", 16, 54, 30),
                ("alpha", "Плотность фона", 0, 100, 78),
                ("delay", "Время показа", 2, 15, 5)]:
            slider = QSlider(Qt.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(self.store.value(key, default, type=int))
            setattr(self, key, slider)
            text = label(title)
            text.setMinimumWidth(140)
            value = QLabel()
            value.setMinimumWidth(58)
            unit = {"font_size":" px", "alpha":"%", "delay":" с"}[key]
            value.setText(str(slider.value()) + unit)
            slider.valueChanged.connect(lambda n, v=value, u=unit: v.setText(str(n) + u))
            slider.valueChanged.connect(self.apply_style)
            layout.addLayout(row(text, slider, value))
        self.lock = QCheckBox("Пропускать щелчки мыши")
        self.lock.setChecked(self.store.value("lock", False, type=bool))
        self.lock.toggled.connect(self.apply_style)
        self.source_labels = QCheckBox("Подписи источников")
        self.source_labels.setChecked(self.store.value("overlay/labels", False, type=bool))
        self.source_labels.toggled.connect(self.apply_style)
        layout.addWidget(self.source_labels)
        self.demo = QCheckBox("Показать пример на экране")
        self.demo.toggled.connect(self.apply_style)
        layout.addLayout(row(self.demo, None, self.lock))
        layout.addWidget(label("Чтобы переместить оверлей, отключите пропуск щелчков и потяните за текст."))
        layout.addLayout(row(button("Цвет текста", self.pick_color), None, button("Сбросить позицию", self.center)))
        self.redraw()

    def center(self):
        self.overlay.anchor = None
        self.redraw()

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.color), self, "Цвет субтитров")
        if color.isValid():
            self.color = color.name()
            self.apply_style()

    def redraw(self):
        sample = "Субтитры в реальном времени"
        size, alpha = self.font_size.value(), self.alpha.value()
        self.preview.setStyleSheet(f"background:rgba(9,14,22,{alpha}%);color:{self.color};"
                                   f"font:600 {size}px 'Segoe UI';border-radius:12px;")
        self.preview.setText(sample)
        labels = self.source_labels.isChecked()
        text = "\n".join((f"{NAMES[k]} · " if labels else "") + caption.combined()
                         for k, caption in self.rows.items(NAMES))
        self.text_changed.emit(text[-240:] or "Звук и текст не записываются на диск.")
        if self.demo.isChecked():
            text = sample
        elif not self.show_captions:
            text = ""
        self.overlay.setWindowFlag(Qt.WindowTransparentForInput, self.lock.isChecked())
        self.overlay.display(text, size, alpha, self.color)

    def apply_style(self):
        self.redraw()
        self.style_changed.emit()

    def set_enabled(self, enabled):
        self.show_captions = enabled
        self.redraw()

    def style_values(self):
        return self.font_size.value(), self.alpha.value(), self.color, self.delay.value()

    def receive(self, source, seq, stage, text):
        self.rows.receive(source, seq, stage, text, self.delay.value())

    def shutdown(self):
        for key in ("font_size", "alpha", "delay"):
            self.store.setValue(key, getattr(self, key).value())
        self.store.setValue("color", self.color)
        self.store.setValue("overlay/labels", self.source_labels.isChecked())
        self.store.setValue("lock", self.lock.isChecked())
        self.store.setValue("position", self.overlay.anchor)
        self.overlay.close()
