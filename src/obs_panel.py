"""OBS controls and caption state independent of the desktop overlay."""
from secrets import token_urlsafe

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from obs_server import BrowserSource


class ObsPanel(QWidget):
    active_changed = Signal(bool)

    def __init__(self, store, style):
        super().__init__()
        self.store = store
        self.style_values = style
        self.server = None
        self.key = store.value("obs/key") or token_urlsafe(18)
        self.rows = {}
        self.timers = {}
        self.demo = QTimer(self)
        self.demo.setSingleShot(True)
        self.demo.timeout.connect(self.publish)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(14)
        top = QHBoxLayout()
        self.toggle = QPushButton("Включить источник OBS")
        self.toggle.setObjectName("primary")
        self.toggle.clicked.connect(self.switch)
        top.addWidget(self.toggle)
        top.addStretch()
        advanced = QPushButton("Порт")
        advanced.setCheckable(True)
        top.addWidget(advanced)
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        self.port.setValue(store.value("obs/port", 17843, type=int))
        self.port.hide()
        advanced.toggled.connect(self.port.setVisible)
        top.addWidget(self.port)
        layout.addLayout(top)
        link = QHBoxLayout()
        self.url = QLineEdit()
        self.url.setReadOnly(True)
        self.url.setPlaceholderText("После включения здесь появится адрес для OBS")
        self.url.setStyleSheet("padding:9px; border:1px solid #364357; border-radius:8px;")
        self.copy = QPushButton("Копировать URL")
        self.copy.clicked.connect(self.copy_url)
        link.addWidget(self.url)
        link.addWidget(self.copy)
        layout.addLayout(link)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        layout.addWidget(self.status)
        grid = QGridLayout()
        grid.setVerticalSpacing(12)
        self.fields = {}
        for i, (name, title, default) in enumerate([
                ("mic", "Микрофон", True), ("system", "Системный звук", False),
                ("labels", "Подписи источников", False), ("partial", "Промежуточный текст", False)]):
            box = QCheckBox(title)
            box.setChecked(store.value("obs/" + name, default, type=bool))
            box.toggled.connect(self.publish)
            self.fields[name] = box
            grid.addWidget(box, i // 2, i % 2)
        self.mode = QComboBox()
        self.mode.addItems(["Оригинал и перевод", "Только оригинал", "Только перевод"])
        self.mode.setCurrentIndex(store.value("obs/mode", 0, type=int))
        self.mode.currentIndexChanged.connect(self.publish)
        grid.addWidget(self.mode, 2, 0)
        self.theme = QComboBox()
        self.theme.addItem("Classic · отдельные реплики", "classic")
        self.theme.addItem("Console · одна строка", "console")
        self.theme.setCurrentIndex(max(0, self.theme.findData(store.value("obs/theme", "classic"))))
        self.theme.currentIndexChanged.connect(self.publish)
        grid.addWidget(QLabel("Стиль субтитров"), 3, 0)
        grid.addWidget(self.theme, 3, 1)
        self.test = QPushButton("Показать пример в OBS на 5 с")
        self.test.clicked.connect(self.show_example)
        grid.addWidget(self.test, 2, 1)
        layout.addLayout(grid)
        help_text = QLabel(
            "В OBS добавьте «Браузер», вставьте URL и задайте размер холста. "
            "Оставьте источник включённым для автозапуска.\n"
            "Шрифт, фон и время показа меняются на вкладке «Оверлей».")
        help_text.setWordWrap(True)
        help_text.setStyleSheet("background:#1b2430;color:#c4d2e1;padding:16px;border-radius:10px;")
        layout.addWidget(help_text)
        layout.addStretch()
        self.reset_controls()

    def reset_controls(self):
        active = self.server is not None
        self.active_changed.emit(active)
        self.port.setEnabled(not active)
        self.copy.setEnabled(active)
        self.test.setEnabled(active)
        self.toggle.setText("Выключить источник OBS" if active else "Включить источник OBS")
        self.url.setText(self.server.url if active else "")
        self.status.setText("Источник включён на этом ПК. Не публикуйте ссылку." if active else
                            "Источник выключен. Проверка примера не включает микрофон.")

    def copy_url(self):
        QApplication.clipboard().setText(self.url.text())
        self.status.setText("Адрес скопирован. Вставьте его в поле URL источника «Браузер».")

    def restore(self):
        if self.store.value("obs/enabled", False, type=bool):
            self.start()

    def switch(self):
        if self.server:
            self.store.setValue("obs/enabled", False)
            self.store.sync()
            self.stop()
        else:
            self.start()

    def start(self):
        if self.server:
            return
        try:
            self.server = BrowserSource(self.port.value(), self.key)
        except OSError as error:
            self.status.setText(f"Нажмите «Порт» и выберите другой номер. {error}")
            return
        self.store.setValue("obs/enabled", True)
        self.store.setValue("obs/key", self.key)
        self.store.setValue("obs/port", self.port.value())
        self.store.sync()
        self.reset_controls()
        self.publish()

    def stop(self):
        self.clear()
        if self.server:
            self.server.stop()
            self.server = None
        self.reset_controls()

    def clear(self):
        self.rows.clear()
        self.demo.stop()
        for timer in self.timers.values():
            timer.stop()
        self.publish()

    def show_example(self):
        self.demo.start(5000)
        self.publish()

    def receive(self, source, seq, stage, text, target, language):
        if not self.server or not self.fields[source].isChecked():
            return
        if stage == "partial" and not self.fields["partial"].isChecked():
            return
        if stage == "translation":
            if source not in self.rows or self.rows[source][0] != seq:
                return
            original = self.rows[source][1]
            self.rows[source] = (seq, original, text, stage)
        elif text:
            self.rows[source] = (seq, text, text if target == language else "", stage)
        elif source in self.rows and self.rows[source][0] == seq:
            self.expire(source)
            return
        else:
            return
        if self.theme.currentData() == "console":
            self.rows[source] = self.rows.pop(source)
        if source not in self.timers:
            timer = self.timers[source] = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self.expire(source))
        self.timers[source].start(self.style_values()[3] * 1000)
        self.publish()

    def expire(self, source):
        self.rows.pop(source, None)
        self.publish()

    def publish(self):
        if not self.server:
            return
        console = self.theme.currentData() == "console"
        names = {"mic": "Микрофон", "system": "Система"}
        for source in names:
            if not self.fields[source].isChecked():
                self.rows.pop(source, None)
            elif source in self.rows and self.rows[source][3] == "partial" and not self.fields["partial"].isChecked():
                self.rows.pop(source)
        entries = self.rows.items() if console else ((s, self.rows[s]) for s in names if s in self.rows)
        lines = []
        mode = self.mode.currentIndex()
        for source, (seq, original, translation, _) in entries:
            text = translation if mode == 2 else original
            if mode == 0 and translation and translation != original:
                text += "\n" + translation
            if text:
                label = names[source] if self.fields["labels"].isChecked() else ""
                line = dict(label=label, text=text)
                if console:
                    line["utterance"] = f"{source}-{seq}"
                lines.append(line)
        if self.demo.isActive():
            sample = "Субтитры в реальном времени"
            if console:
                sample = ("Проверка соединения. Сигнал получен. "
                          "Текст печатается слева направо. Когда строка заполняется, "
                          "первые слова исчезают и освобождают место для новых.")
            lines = [dict(label="Тест OBS", text=sample)]
        size, alpha, color, _ = self.style_values()
        self.server.publish(lines, size, alpha, color, self.theme.currentData())

    def shutdown(self):
        self.stop()
        for key, box in self.fields.items():
            self.store.setValue("obs/" + key, box.isChecked())
        self.store.setValue("obs/theme", self.theme.currentData())
        self.store.setValue("obs/mode", self.mode.currentIndex())
