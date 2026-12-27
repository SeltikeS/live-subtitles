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
    def __init__(self, language, target):
        super().__init__()
        self.language, self.target = language, target
        values = preferences()
        language.setCurrentIndex(max(0, language.findData(values["language"])))
        target.setCurrentIndex(max(0, target.findData(values["target"])))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 16, 2, 0)
        self.profile = QComboBox()
        self.profile.addItem("Ручной режим", "manual")
        for key, preset in PROFILES.items():
            self.profile.addItem(preset.title, key)
        self.profile.setCurrentIndex(max(0, self.profile.findData(values["profile"])))
        self.manual = (values["model"], values["device"])
        profiles = QGridLayout()
        profiles.addWidget(QLabel("Профиль обработки видео"), 0, 0)
        profiles.addWidget(self.profile, 0, 1)
        profiles.setColumnStretch(1, 1)
        layout.addLayout(profiles)
        grid = QGridLayout()
        grid.setSpacing(12)
        layout.addLayout(grid)
        self.model = QComboBox()
        for key in FILE_MODELS:
            self.model.addItem("Vosk · RU / EN" if key == "vosk" else "Whisper " + key, key)
        self.model.setCurrentIndex(max(0, self.model.findData(values["model"])))
        self.device = QComboBox()
        self.device.addItem("Процессор", "cpu")
        self.device.addItem("NVIDIA CUDA", "cuda")
        self.device.setCurrentIndex(max(0, self.device.findData(values["device"])))
        self.track = QSpinBox()
        self.track.setRange(1, 999)
        self.track.setValue(values["track"])
        self.limit = QSpinBox()
        self.limit.setRange(20, 80)
        self.limit.setValue(values["width"])
        for i, (title, control) in enumerate([
                ("Модель для видео", self.model), ("Устройство Whisper", self.device),
                ("Аудиодорожка", self.track), ("Символов в строке", self.limit)]):
            r, c = divmod(i, 2)
            grid.addWidget(QLabel(title), r, 2*c)
            grid.addWidget(control, r, 2*c+1)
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
        apply = QPushButton("Сохранить настройки файлов")
        apply.clicked.connect(self.apply)
        layout.addWidget(apply)
        layout.addSpacing(10)
        layout.addWidget(QLabel("Загрузка моделей  ·  требуется интернет"))
        self.jobs = QProcess(self)
        self.jobs.setProcessChannelMode(QProcess.MergedChannels)
        self.jobs.finished.connect(self.done)
        self.jobs.errorOccurred.connect(self.error)
        self.jobs.readyReadStandardOutput.connect(self.output)
        self.buttons = {}
        for key, title in [("small", "Whisper small · 0,5 ГБ"),
                           ("large-v3", "Whisper large-v3 · 3 ГБ"),
                           ("nllb", "Перевод NLLB · 643 МБ · только некоммерческое использование")]:
            btn = QPushButton()
            btn.clicked.connect(lambda checked=False, k=key: self.download(k))
            self.buttons[key] = (btn, title)
            layout.addWidget(btn)
        self.refresh()
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        layout.addStretch()

    def switch_profile(self):
        key = self.profile.currentData()
        if self.model.isEnabled():
            self.manual = self.model.currentData(), self.device.currentData()
        model, device = self.manual
        if key != "manual":
            preset = resolve({"profile": key})
            model, device = preset["model"], preset["device"]
        self.model.setEnabled(key == "manual")
        self.model.setCurrentIndex(self.model.findData(model))
        self.device.setCurrentIndex(self.device.findData(device))
        self.update_hint()

    def update_hint(self):
        key = self.profile.currentData()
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
                          if vosk else "Язык и перевод задаются на вкладке «Видео и файлы». Эфир использует Vosk.")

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
            save(self.values())
            self.status.setText("Настройки сохранены.")
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def arguments(self):
        args = []
        for key, value in self.values().items():
            if self.profile.currentData() != "manual" and key in ("device", "model"):
                continue
            args.extend(["--" + key, ",".join(value) if isinstance(value, list) else str(value)])
        return args

    def refresh(self):
        for key, (btn, title) in self.buttons.items():
            present = (Path("models") / key / "model.bin").is_file()
            btn.setText(("Проверить" if present else "Загрузить") + "   ·   " + title)
            btn.setEnabled(True)

    def download(self, key):
        for btn, _ in self.buttons.values():
            btn.setEnabled(False)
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

    def error(self, code):
        if code == QProcess.FailedToStart:
            self.done(1)
