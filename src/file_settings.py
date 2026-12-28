"""File settings and explicit downloads. No network activity on startup."""
from pathlib import Path
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QLabel,
                               QPushButton, QSpinBox, QVBoxLayout, QWidget)

from profiles import PROFILES, resolve
from recognition import FILE_MODELS
from subtitles import FORMATS
from transcribe import preferences, save


class Settings(QWidget):
    def __init__(self, language, target, live_model):
        super().__init__()
        self.language, self.target = language, target
        values = preferences()
        language.setCurrentIndex(max(0, language.findData(values["language"])))
        target.setCurrentIndex(max(0, target.findData(values["target"])))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 6, 2, 0)
        layout.setSpacing(10)
        self.profile = QComboBox()
        self.profile.addItem("Ручной режим", "manual")
        for key, preset in PROFILES.items():
            self.profile.addItem(preset.title, key)
        self.profile.setCurrentIndex(max(0, self.profile.findData(values["profile"])))
        self.manual = (values["model"], values["device"])
        profiles = QGridLayout()
        profiles.setHorizontalSpacing(18)
        profiles.setVerticalSpacing(10)
        profiles.addWidget(QLabel("Прямой эфир"), 0, 0)
        profiles.addWidget(live_model, 0, 1)
        profiles.addWidget(QLabel("Видео и файлы"), 1, 0)
        profiles.addWidget(self.profile, 1, 1)
        profiles.setColumnStretch(1, 1)
        layout.addLayout(profiles)
        self.model = QComboBox()
        for key in FILE_MODELS:
            self.model.addItem("Vosk · RU / EN" if key == "vosk" else "Whisper " + key, key)
        self.model.setCurrentIndex(max(0, self.model.findData(values["model"])))
        self.device = QComboBox()
        self.device.addItem("Процессор", "cpu")
        self.device.addItem("NVIDIA CUDA", "cuda")
        self.device.setCurrentIndex(max(0, self.device.findData(values["device"])))
        self.manual_panel = QWidget()
        manual = QGridLayout(self.manual_panel)
        manual.setContentsMargins(0, 0, 0, 0)
        manual.addWidget(self.model, 0, 0)
        self.model.setAccessibleName("Модель для видео")
        manual.addWidget(self.device, 0, 1)
        self.device.setAccessibleName("Устройство Whisper")
        profiles.addWidget(self.manual_panel, 2, 1)
        self.export = QWidget()
        grid = QGridLayout(self.export)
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
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.model.currentIndexChanged.connect(self.update_hint)
        self.profile.currentIndexChanged.connect(self.switch_profile)
        self.switch_profile()
        layout.addWidget(self.hint)
        self.hint.setObjectName("muted")
        for box in (self.profile, self.model, self.device, language, target):
            box.activated.connect(self.apply)
        for spin in (self.track, self.limit):
            spin.editingFinished.connect(self.apply)
        for check in (*self.formats.values(), self.dual):
            check.clicked.connect(self.apply)
        for check in self.formats.values():
            check.toggled.connect(self.keep_format)
        self.keep_format()
        layout.addSpacing(6)
        layout.addWidget(QLabel("Загрузка моделей"))
        self.library_toggle = QCheckBox()
        self.library_toggle.toggled.connect(self.filter_library)
        layout.addWidget(self.library_toggle)
        self.library_rows = {}
        library = QGridLayout()
        library.setColumnStretch(0, 1)
        library.setHorizontalSpacing(18)
        layout.addLayout(library)
        self.jobs = QProcess(self)
        self.jobs.setProcessChannelMode(QProcess.MergedChannels)
        self.jobs.finished.connect(self.done)
        self.jobs.errorOccurred.connect(self.error)
        self.jobs.readyReadStandardOutput.connect(self.output)
        self.buttons = {}
        for index, (key, title, size) in enumerate([
                ("small", "Whisper small", "0,5 ГБ"),
                ("large-v3", "Whisper large-v3", "3 ГБ"),
                ("gigaam", "GigaAM v3 · CPU", "225 МБ"),
                ("gigaam-cuda", "GigaAM v3 · NVIDIA CUDA", "886 МБ + CUDA"),
                ("nllb", "Перевод NLLB · некоммерческий", "643 МБ")]):
            btn = QPushButton()
            btn.clicked.connect(lambda checked=False, k=key: self.download(k))
            state = QLabel()
            state.setObjectName("muted")
            self.buttons[key] = (btn, state)
            self.library_rows[key] = (QLabel(title), QLabel(size), state, btn)
            for column, widget in enumerate(self.library_rows[key]):
                library.addWidget(widget, index, column)
        self.refresh()
        if len(self.installed) == len(self.buttons):
            self.library_toggle.setChecked(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()

    def keep_format(self):
        count = sum(box.isChecked() for box in self.formats.values())
        for box in self.formats.values():
            box.setEnabled(count != 1 or not box.isChecked())

    def switch_profile(self):
        key = self.profile.currentData()
        if self.model.isEnabled():
            self.manual = self.model.currentData(), self.device.currentData()
        model, device = self.manual
        if key != "manual":
            preset = resolve({"profile": key})
            model, device = preset["model"], preset["device"]
        self.manual_panel.setVisible(key == "manual")
        self.model.setEnabled(key == "manual")
        self.model.setCurrentIndex(self.model.findData(model))
        self.device.setCurrentIndex(self.device.findData(device))
        self.update_hint()

    def update_hint(self):
        key = self.profile.currentData()
        self.device.setVisible(self.model.currentData() != "vosk")
        if key != "manual":
            self.device.setEnabled(False)
            tip = {
                "eco": "До 4 потоков Whisper на CPU. Видеокарта остаётся свободной для игры.",
                "balanced": "Whisper small с ускорением CUDA, если оно доступно.",
                "quality": "Whisper large-v3. На CPU обработка может занять больше времени.",
            }[key]
            if not (Path("models") / PROFILES[key].model / "model.bin").is_file():
                tip += " Сначала загрузите модель ниже."
            self.hint.setText(tip)
            return
        vosk = self.model.currentData() == "vosk"
        self.device.setEnabled(not vosk)
        self.hint.setText("Vosk использует CPU. Укажите русский или английский на вкладке «Видео и файлы»."
                          if vosk else "Язык, перевод и экспорт доступны на вкладке «Видео и файлы».")

    def values(self):
        formats = [name for name, box in self.formats.items() if box.isChecked()]
        if not formats:
            raise ValueError("Выберите хотя бы один формат.")
        return dict(profile=self.profile.currentData(), model=self.model.currentData(), device=self.device.currentData(),
                    language=self.language.currentData(), target=self.target.currentData(),
                    track=self.track.value(), width=self.limit.value(), formats=formats,
                    bilingual="yes" if self.dual.isChecked() else "no")

    def apply(self):
        try:
            values = self.values()
            if values["profile"] != "manual":
                values["model"], values["device"] = self.manual
            save(values)
            if self.jobs.state() == QProcess.NotRunning:
                self.status.clear()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def arguments(self):
        args = []
        for key, value in self.values().items():
            if self.profile.currentData() != "manual" and key in ("device", "model"):
                continue
            args.extend(["--" + key, ",".join(value) if isinstance(value, list) else str(value)])
        return args

    def filter_library(self):
        for key, widgets in self.library_rows.items():
            visible = self.library_toggle.isChecked() or key not in self.installed
            for widget in widgets:
                widget.setVisible(visible)

    def refresh(self):
        self.installed = set()
        for key, (btn, state) in self.buttons.items():
            filename = "v3_e2e_ctc.int8.onnx" if key == "gigaam" else "model.bin"
            present = (Path("models") / key / filename).is_file()
            if key == "gigaam-cuda":
                present = (Path("models/gigaam/v3_e2e_ctc.onnx").is_file() and
                           Path(".runtime/giga-cuda/onnxruntime/capi/onnxruntime_providers_cuda.dll").is_file())
            if present:
                self.installed.add(key)
            state.setText("Установлено" if present else "Нет на диске")
            btn.setText("Проверить" if present else "Загрузить")
            btn.setEnabled(True)
        self.library_toggle.setText(f"Показать установленные модели ({len(self.installed)})")
        self.filter_library()

    def download(self, key):
        for btn, _ in self.buttons.values():
            btn.setEnabled(False)
        self.downloading = key
        self.status.setText("Проверка файлов…")
        self.jobs.start("powershell.exe", ["-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", "scripts/install.ps1", "-Download", key])

    def output(self):
        lines = bytes(self.jobs.readAllStandardOutput()).decode("utf8", "replace").splitlines()
        if lines:
            self.status.setText(lines[-1][:90])

    def done(self, code, *_):
        self.refresh()
        self.update_hint()
        self.status.setText("Файлы проверены." if not code else "Ошибка загрузки. Проверьте сеть и повторите.")

        if not code and self.downloading == "gigaam-cuda":
            self.status.setText("GigaAM CUDA установлена. Перезапустите программу.")

    def error(self, code):
        if code == QProcess.FailedToStart:
            self.done(1)
