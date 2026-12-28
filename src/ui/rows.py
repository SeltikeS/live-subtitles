"""Per-output captions. The desktop and OBS can filter events independently."""
from dataclasses import dataclass, replace
from PySide6.QtCore import QObject, QTimer, Signal


@dataclass(frozen=True)
class Caption:
    sequence: int
    original: str
    translation: str = ""
    partial: bool = False

    def combined(self):
        if self.translation and self.translation != self.original:
            return self.original + "\n" + self.translation
        return self.original


class CaptionRows(QObject):
    changed = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self._rows = {}
        self._timers = {}

    def items(self, order=None):
        keys = self._rows if order is None else order
        return ((key, self._rows[key]) for key in keys if key in self._rows)

    def receive(self, source, seq, stage, text, delay, same_language=False):
        previous = self._rows.get(source)
        if stage == "translation":
            if previous is None or previous.sequence != seq:
                return
            row = replace(previous, translation=text, partial=False)
        elif text:
            row = Caption(seq, text, text if same_language else "", stage == "partial")
        else:
            if previous and previous.sequence == seq:
                self.expire(source)
            return
        # The console follows speaking order. Classic views request a fixed order.
        self._rows.pop(source, None)
        self._rows[source] = row
        if source not in self._timers:
            timer = self._timers[source] = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self.expire(source))
        self._timers[source].start(delay * 1000)
        self.changed.emit()

    def discard(self, source):
        if source in self._rows:
            self._timers[source].stop()
            del self._rows[source]

    def expire(self, source):
        self.discard(source)
        self.changed.emit()

    def clear(self):
        for timer in self._timers.values():
            timer.stop()
        self._rows.clear()
        self.changed.emit()
