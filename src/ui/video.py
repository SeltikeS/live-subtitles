"""Video queue, process output, and priority of a running broadcast."""
from pathlib import Path
import sys
from uuid import uuid4

from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QCheckBox, QFileDialog, QPlainTextEdit, QPushButton

from .export import ExportOptions
from .widgets import TARGETS, Page, button, combo, label, row


class VideoPage(Page):
    def __init__(self, store, values):
        super().__init__(store)
        layout = self.content
        self.live_active = False
        self.pause_marker = Path(".runtime") / f"pause-{uuid4().hex}"
        self.priority = QCheckBox("Приостанавливать обработку файлов на время эфира")
        self.priority.setChecked(self.store.value("priority", True, type=bool))
        self.priority.toggled.connect(self.sync_priority)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.output)
        self.process.finished.connect(self.video_done)
        self.process.errorOccurred.connect(self.video_error)
        self.file_target = combo(TARGETS, "off")
        from faster_whisper.tokenizer import _LANGUAGE_CODES
        languages = {"auto":"Авто", "ru":"Русский", "en":"Английский", "de":"Немецкий",
                     "ja":"Японский", "zh":"Китайский", "ko":"Корейский"}
        for code in sorted(_LANGUAGE_CODES):
            languages.setdefault(code, code.upper())
        self.file_lang = combo(languages, "auto")
        layout.addLayout(row(label("Оригинал"), self.file_lang, None, label("Перевод"), self.file_target))
        hint = label("Перетащите файлы в окно. Для SRT и VTT выберите язык оригинала и перевод.")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.video_link = button("", lambda: self.models_requested.emit())
        self.export_toggle = QPushButton("Параметры экспорта")
        self.export_toggle.setCheckable(True)
        layout.addLayout(row(self.video_link, None, self.export_toggle))
        self.export = ExportOptions(values, self.file_lang, self.file_target)
        layout.addWidget(self.export)
        self.export.hide()
        self.export_toggle.toggled.connect(self.export.setVisible)
        layout.addWidget(self.priority)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Выберите видео или субтитры SRT, VTT, JSON.")
        layout.addWidget(self.log)
        self.files = button("Выбрать файлы", self.select_files, True)
        self.cancel = button("Отменить", self.process.kill)
        self.cancel.setEnabled(False)
        self.tracks = button("Дорожки", self.list_tracks)
        self.sample = button("Тестовое видео", self.sample_video)
        layout.addLayout(row(self.tracks, self.sample, button("Папка результатов", self.open_results), None, self.cancel, self.files))

    def bind_settings(self, settings):
        self.arguments = settings.arguments
        for box in (settings.profile, settings.model, settings.device):
            box.currentIndexChanged.connect(lambda: self.video_link.setText(settings.video_label()))
        self.video_link.setText(settings.video_label())

    def set_live_active(self, active):
        self.live_active = active
        self.sync_priority()

    def shutdown(self):
        if self.process.state() != QProcess.NotRunning:
            self.process.kill()
            self.process.waitForFinished(3000)
        self.store.setValue("priority", self.priority.isChecked())

    def list_tracks(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выберите видео")
        if path:
            self.process_files([path], tracks=True)

    def sample_video(self):
        sample = next((p for p in (Path("samples/speech.mov"), Path("samples/ru.mp4"))
                       if p.is_file()), None)
        if sample:
            self.process_files([str(sample.resolve())])
        else:
            self.select_files()

    def open_results(self):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        Path("results").mkdir(exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path("results").resolve())))

    def select_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Выберите видео или субтитры")
        if paths:
            self.process_files(paths)

    def sync_priority(self):
        pause = self.live_active and self.priority.isChecked()
        try:
            if pause:
                self.pause_marker.parent.mkdir(exist_ok=True)
                self.pause_marker.touch()
            else:
                self.pause_marker.unlink(missing_ok=True)
        except OSError as error:
            self.message_changed.emit(str(error))

    def process_files(self, paths, tracks=False):
        if self.process.state() != QProcess.NotRunning:
            return
        self.log.clear()
        try:
            options = ["--list-tracks"] if tracks else self.arguments()
        except ValueError as error:
            self.log.setPlainText(str(error))
            return
        if not tracks:
            self.sync_priority()
            options.extend(["--pause-file", str(self.pause_marker)])
        self.tracks.setEnabled(False)
        self.sample.setEnabled(False)
        self.files.setEnabled(False)
        self.cancel.setEnabled(True)
        self.process.start(str(Path(sys.executable).with_name("python.exe")),
                         ["-X", "utf8", "-u", "src/transcribe.py", *options, *paths])

    def output(self):
        while self.process.canReadLine():
            self.log.appendPlainText(bytes(self.process.readLine()).decode("utf8", "replace").rstrip())

    def video_error(self, error):
        if error == QProcess.FailedToStart:
            self.log.appendPlainText(self.process.errorString())
            self.video_done(1)

    def video_done(self, code, *_):
        self.output()
        self.tracks.setEnabled(True)
        self.sample.setEnabled(True)
        self.files.setEnabled(True)
        self.cancel.setEnabled(False)
        self.log.appendPlainText("Готово" if not code else "Обработка прервана или завершена с ошибкой.")
