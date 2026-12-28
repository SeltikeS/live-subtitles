"""Live input selection, worker lifecycle, and caption history."""
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QCheckBox, QGridLayout, QPlainTextEdit, QSizePolicy, QWidget

from streaming.capture import devices, kind, pa
from streaming.models import supports_auto
from .widgets import NAMES, TARGETS, Page, button, combo, label, row
from .worker import Worker


class LivePage(Page):
    status_changed = Signal(str)
    tray_requested = Signal()
    running_changed = Signal(bool)
    caption = Signal(str, int, str, str, str, str)

    def __init__(self, store, model):
        super().__init__(store)
        self.worker = None
        self.live_model = model
        layout = self.content
        self.panel = QWidget()
        grid = QGridLayout(self.panel)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        grid.setColumnStretch(1, 1)
        for i, title in enumerate(("Источник", "Устройство", "Язык речи")):
            grid.addWidget(label(title), 0, i)
        self.detected = {}
        self.inputs = {}
        for i, (name, title) in enumerate(NAMES.items(), 1):
            active = QCheckBox(title)
            active.setChecked(self.store.value(name + "/active", name == "mic", type=bool))
            device = QComboBox()
            device.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            lang = combo({"ru":"Русский", "en":"Английский", "auto":"Авто"},
                         self.store.value(name + "/lang", "ru" if name == "mic" else "en"))
            self.inputs[name] = (active, device, lang)
            for j, field in enumerate(self.inputs[name]):
                grid.addWidget(field, i, j)
                if j:
                    field.setEnabled(active.isChecked())
                    active.toggled.connect(field.setEnabled)
        self.target = combo(TARGETS, self.store.value("target", "off"))
        grid.addWidget(label("Перевод"), 3, 0)
        grid.addWidget(self.target, 3, 1)
        grid.addWidget(button("Обновить", self.refresh), 3, 2)
        self.live_link = button("", lambda: self.models_requested.emit())
        layout.addLayout(row(self.live_link, None))
        layout.addWidget(self.panel)
        self.show_overlay = QCheckBox("Поверх окон")
        self.show_overlay.setChecked(self.store.value("show", True, type=bool))
        self.history = QPlainTextEdit()
        self.history.setReadOnly(True)
        self.history.setMaximumBlockCount(200)
        self.history.setPlaceholderText("Здесь появятся завершённые фразы и перевод.")
        layout.addLayout(row(label("Текст эфира"), None, self.show_overlay,
                             button("Очистить", self.history.clear)))
        layout.addWidget(self.history)
        self.current = label("Звук и текст не записываются на диск.")
        self.current.setTextFormat(Qt.PlainText)
        self.current.setWordWrap(True)
        layout.addWidget(self.current)
        self.start = button("Начать эфир", self.toggle, True)
        self.monitor = button("Проверить звук", lambda: self.toggle(monitor=True))
        self.tray_button = button("В трей", lambda: self.tray_requested.emit())
        layout.addLayout(row(self.tray_button, self.monitor, None, label("Ctrl + Enter"), self.start))

    def refresh(self):
        try:
            audio = pa.PyAudio()
            try:
                entries, defaults = devices(audio)
            finally:
                audio.terminate()
            for name, (_, box, _) in self.inputs.items():
                previous = box.currentText() or self.store.value(name + "/device", "")
                box.clear()
                for d in entries:
                    if kind(d) == name:
                        box.addItem(d["name"], d["index"])
                match = box.findText(previous)
                if match < 0:
                    match = box.findData(defaults[name])
                box.setCurrentIndex(max(0, match))
            self.message_changed.emit("")
        except Exception as error:
            self.message_changed.emit(str(error))

    def update_model(self):
        key = self.live_model.currentData()
        for source, (_, _, language) in self.inputs.items():
            if supports_auto(key):
                if language.findData("auto") < 0:
                    language.addItem("Авто", "auto")
            elif language.findData("auto") >= 0:
                if language.currentData() == "auto":
                    language.setCurrentIndex(0 if source == "mic" else 1)
                language.removeItem(language.findData("auto"))
        self.live_link.setText(self.live_model.currentText() + "  ›")

    def save(self):
        for key, (enabled, device, lang) in self.inputs.items():
            self.store.setValue(key + "/active", enabled.isChecked())
            self.store.setValue(key + "/device", device.currentText())
            self.store.setValue(key + "/lang", lang.currentData())
        self.store.setValue("target", self.target.currentData())
        self.store.setValue("show", self.show_overlay.isChecked())

    def toggle(self, checked=False, *, monitor=False):
        if self.worker:
            self.stop()
            return
        selected = {}
        for name, (enabled, device, lang) in self.inputs.items():
            if enabled.isChecked():
                if device.currentData() is None:
                    self.message_changed.emit("Нет устройства. Нажмите «Обновить».")
                    return
                selected[name] = (device.currentData(), device.currentText(), lang.currentData())
        if not selected:
            self.message_changed.emit("Выберите микрофон или системный звук.")
            return
        self.message_changed.emit("")
        self.status_changed.emit("Подготовка…")
        self.start.setText("Остановить")
        self.start.setObjectName("stop")
        self.start.style().unpolish(self.start)
        self.start.style().polish(self.start)
        self.live_model.setEnabled(False)
        self.panel.setEnabled(False)
        self.monitor.setEnabled(False)
        self.worker = Worker(selected, "monitor" if monitor else self.target.currentData(),
                             self.live_model.currentData())
        if monitor:
            self.status_changed.emit("Проверка звука")
            self.worker.levels.connect(self.current.setText)
        self.running_changed.emit(True)
        self.worker.caption.connect(self.receive)
        self.worker.failed.connect(self.message_changed)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def receive(self, source, seq, stage, text):
        if stage == "ready":
            self.status_changed.emit("В эфире")
            return
        if stage == "language":
            self.detected[source] = text
            return
        language = self.inputs[source][2].currentData()
        if language == "auto":
            language = self.detected.get(source, language)
        self.caption.emit(source, seq, stage, text, self.target.currentData(), language)
        if stage in ("translation", "final") and text:
            marker = " → " if stage == "translation" else " · "
            self.history.appendPlainText(NAMES[source] + marker + text)

    def stop(self):
        if self.worker:
            self.status_changed.emit("Остановка…")
            self.worker.requestInterruption()
            self.start.setEnabled(False)

    def finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.start.setEnabled(True)
        self.live_model.setEnabled(True)
        self.panel.setEnabled(True)
        self.monitor.setEnabled(True)
        self.status_changed.emit("Остановлено")
        self.start.setText("Начать эфир")
        self.start.setObjectName("primary")
        self.start.style().unpolish(self.start)
        self.start.style().polish(self.start)
        self.detected.clear()
        self.running_changed.emit(False)
