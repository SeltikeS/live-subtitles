"""Model selection, file profiles and persistence of file preferences."""
from pathlib import Path
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QVBoxLayout, QWidget

from speech.options import ComputeDevice, SpeechModel
from speech.profiles import PROFILES, ProfileType, resolve
from video.settings import FILE_MODELS, save
from .library import ModelLibrary


class ModelsPage(QWidget):
    def __init__(self, values, export, live_model):
        super().__init__()
        self.export = export
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 6, 2, 0)
        layout.setSpacing(10)
        self.profile = QComboBox()
        self.profile.addItem("Ручной режим", ProfileType.MANUAL.value)
        for key, preset in PROFILES.items():
            self.profile.addItem(preset.title, key.value)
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
            self.model.addItem("Vosk · RU / EN" if key == SpeechModel.VOSK else f"Whisper {key}", key.value)
        self.model.setCurrentIndex(max(0, self.model.findData(values["model"])))
        self.device = QComboBox()
        self.device.addItem("Процессор", ComputeDevice.CPU.value)
        self.device.addItem("NVIDIA CUDA", ComputeDevice.CUDA.value)
        self.device.setCurrentIndex(max(0, self.device.findData(values["device"])))
        self.manual_panel = QWidget()
        manual = QGridLayout(self.manual_panel)
        manual.setContentsMargins(0, 0, 0, 0)
        manual.addWidget(self.model, 0, 0)
        self.model.setAccessibleName("Модель для видео")
        manual.addWidget(self.device, 0, 1)
        self.device.setAccessibleName("Устройство Whisper")
        profiles.addWidget(self.manual_panel, 2, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.model.currentIndexChanged.connect(self.update_hint)
        self.profile.currentIndexChanged.connect(self.switch_profile)
        self.switch_profile()
        layout.addWidget(self.hint)
        self.hint.setObjectName("muted")
        for box in (self.profile, self.model, self.device):
            box.activated.connect(self.apply)
        self.export.changed.connect(self.apply)
        layout.addSpacing(6)
        self.library = ModelLibrary()
        self.library.refreshed.connect(self.update_hint)
        layout.addLayout(self.library)
        layout.addStretch()

    def switch_profile(self):
        key = self.profile.currentData()
        if self.model.isEnabled():
            self.manual = self.model.currentData(), self.device.currentData()
        model, device = self.manual
        if key != ProfileType.MANUAL:
            preset = resolve({"profile": key})
            model, device = preset["model"], preset["device"]
        self.manual_panel.setVisible(key == ProfileType.MANUAL)
        self.model.setEnabled(key == ProfileType.MANUAL)
        self.model.setCurrentIndex(self.model.findData(model))
        self.device.setCurrentIndex(self.device.findData(device))
        self.update_hint()

    def update_hint(self):
        key = self.profile.currentData()
        self.device.setVisible(self.model.currentData() != SpeechModel.VOSK)
        if key != ProfileType.MANUAL:
            self.device.setEnabled(False)
            tip = {
                ProfileType.ECO: "До 4 потоков Whisper на CPU. Видеокарта остаётся свободной для игры.",
                ProfileType.BALANCED: "Whisper small с ускорением CUDA, если оно доступно.",
                ProfileType.QUALITY: "Whisper large-v3. На CPU обработка может занять больше времени.",
            }[key]
            if not (Path("models") / PROFILES[key].model / "model.bin").is_file():
                tip += " Сначала загрузите модель ниже."
            self.hint.setText(tip)
            return
        vosk = self.model.currentData() == SpeechModel.VOSK
        self.device.setEnabled(not vosk)
        self.hint.setText("Vosk использует CPU. Укажите русский или английский на вкладке «Видео и файлы»."
                          if vosk else "Язык, перевод и экспорт доступны на вкладке «Видео и файлы».")

    def values(self):
        return dict(self.export.values(), profile=self.profile.currentData(),
                    model=self.model.currentData(), device=self.device.currentData())

    def video_label(self):
        device = "CPU" if self.model.currentData() == SpeechModel.VOSK else self.device.currentText()
        return f"{self.model.currentText()} · {device}  ›"

    def apply(self):
        try:
            values = self.values()
            if values["profile"] != ProfileType.MANUAL:
                values["model"], values["device"] = self.manual
            save(values)
            if not self.library.busy:
                self.library.status.clear()
        except (OSError, ValueError) as error:
            self.library.status.setText(str(error))

    def arguments(self):
        args = []
        for key, value in self.values().items():
            if self.profile.currentData() != ProfileType.MANUAL and key in ("device", "model"):
                continue
            args.extend(["--" + key, ",".join(value) if isinstance(value, list) else str(value)])
        return args
