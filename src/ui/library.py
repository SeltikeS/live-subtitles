"""Download and verify optional local models only on explicit request."""
from pathlib import Path
from PySide6.QtCore import QProcess, Signal
from PySide6.QtWidgets import QCheckBox, QGridLayout, QLabel, QPushButton, QVBoxLayout

from speech.options import SpeechModel
from speech.punctuation import Punctuation


class ModelLibrary(QVBoxLayout):
    refreshed = Signal()

    def __init__(self):
        super().__init__()
        self.setSpacing(10)
        self.addWidget(QLabel("Загрузка моделей"))
        self.library_toggle = QCheckBox()
        self.library_toggle.toggled.connect(self.filter_library)
        self.addWidget(self.library_toggle)
        self.library_rows = {}
        library = QGridLayout()
        library.setColumnStretch(0, 1)
        library.setVerticalSpacing(4)
        library.setHorizontalSpacing(18)
        self.addLayout(library)
        self.jobs = QProcess(self)
        self.jobs.setProcessChannelMode(QProcess.MergedChannels)
        self.jobs.finished.connect(self.done)
        self.jobs.errorOccurred.connect(self.error)
        self.jobs.readyReadStandardOutput.connect(self.output)
        self.buttons = {}
        for index, (key, title, size) in enumerate([
                (SpeechModel.WHISPER_SMALL, "Whisper small", "0,5 ГБ"),
                (SpeechModel.WHISPER_LARGE_V3, "Whisper large-v3", "3 ГБ"),
                (SpeechModel.GIGAAM, "GigaAM v3 · CPU", "225 МБ"),
                (SpeechModel.GIGAAM_CUDA, "GigaAM v3 · NVIDIA CUDA", "886 МБ + CUDA"),
                ("punctuation", "Пунктуация Vosk · RU / EN", "303 МБ"),
                ("nllb", "Перевод NLLB · некоммерческий", "643 МБ")]):
            btn = QPushButton()
            btn.setStyleSheet("padding:5px 12px;")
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
        self.addWidget(self.status)

    @property
    def busy(self):
        return self.jobs.state() != QProcess.NotRunning

    def filter_library(self):
        for key, widgets in self.library_rows.items():
            visible = self.library_toggle.isChecked() or key not in self.installed
            for widget in widgets:
                widget.setVisible(visible)

    def refresh(self):
        self.installed = set()
        for key, (btn, state) in self.buttons.items():
            filename = "v3_e2e_ctc.int8.onnx" if key == SpeechModel.GIGAAM else "model.bin"
            present = (Path("models") / key / filename).is_file()
            if key == "punctuation":
                present = Punctuation.installed()
            if key == SpeechModel.GIGAAM_CUDA:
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
                        "-File", "scripts/install.ps1", "-Download", str(key)])

    def output(self):
        lines = bytes(self.jobs.readAllStandardOutput()).decode("utf8", "replace").splitlines()
        if lines:
            self.status.setText(lines[-1][:90])

    def done(self, code, *_):
        self.refresh()
        self.refreshed.emit()
        self.status.setText("Файлы проверены." if not code else "Ошибка загрузки. Проверьте сеть и повторите.")

        if not code and self.downloading == SpeechModel.GIGAAM_CUDA:
            self.status.setText("GigaAM CUDA установлена. Перезапустите программу.")

    def error(self, code):
        if code == QProcess.FailedToStart:
            self.done(1)
