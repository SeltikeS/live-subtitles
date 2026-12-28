"""Video language, track, formatting, and subtitle export preferences."""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QGridLayout, QLabel, QSpinBox, QWidget

from captions.subtitles import FORMATS


class ExportOptions(QWidget):
    changed = Signal()

    def __init__(self, values, language, target):
        super().__init__()
        self.language, self.target = language, target
        language.setCurrentIndex(max(0, language.findData(values["language"])))
        target.setCurrentIndex(max(0, target.findData(values["target"])))
        for box in (language, target):
            box.activated.connect(lambda: self.changed.emit())
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.track = QSpinBox()
        self.track.setRange(1, 999)
        self.track.setValue(values["track"])
        self.limit = QSpinBox()
        self.limit.setRange(20, 80)
        self.limit.setValue(values["width"])
        grid.addWidget(QLabel("Аудиодорожка"), 0, 0)
        grid.addWidget(self.track, 0, 1)
        grid.addWidget(QLabel("Символов в строке"), 0, 2)
        grid.addWidget(self.limit, 0, 3)
        self.formats = {}
        for i, name in enumerate(FORMATS):
            box = QCheckBox(name.upper())
            box.setChecked(name in values["formats"])
            self.formats[name] = box
            grid.addWidget(box, 2, i)
        self.dual = QCheckBox("Дополнительно создавать двуязычные субтитры")
        self.dual.setChecked(values["bilingual"] == "yes")
        grid.addWidget(self.dual, 3, 0, 1, 4)
        for spin in (self.track, self.limit):
            spin.editingFinished.connect(lambda: self.changed.emit())
        for check in (*self.formats.values(), self.dual):
            check.clicked.connect(lambda: self.changed.emit())
        for check in self.formats.values():
            check.toggled.connect(self.keep_format)
        self.keep_format()

    def keep_format(self):
        count = sum(box.isChecked() for box in self.formats.values())
        for box in self.formats.values():
            box.setEnabled(count != 1 or not box.isChecked())

    def values(self):
        formats = [name for name, box in self.formats.items() if box.isChecked()]
        if not formats:
            raise ValueError("Выберите хотя бы один формат.")
        return dict(language=self.language.currentData(), target=self.target.currentData(),
                    track=self.track.value(), width=self.limit.value(), formats=formats,
                    bilingual="yes" if self.dual.isChecked() else "no")
