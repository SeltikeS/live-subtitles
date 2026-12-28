"""Window composition, navigation and application lifetime."""
from pathlib import Path

from PySide6.QtCore import Qt, QSettings
from PySide6.QtGui import QShortcut, QKeySequence
from PySide6.QtWidgets import QApplication, QLabel, QMenu, QSystemTrayIcon, QTabWidget, QVBoxLayout, QWidget

from speech.options import SpeechModel
from streaming.models import LIVE_MODELS
from video.settings import preferences
from .live import LivePage
from .models import ModelsPage
from .obs import ObsPanel
from .overlay import OverlayPage
from .video import VideoPage
from .widgets import STYLE, combo, label, logo, row


class Window(QWidget):
    def __init__(self, scan=True, store=None):
        super().__init__()
        self.setWindowTitle("Live Subtitles")
        self.setWindowIcon(logo())
        self.setStyleSheet(STYLE)
        self.resize(850, 700)
        self.store = store if store is not None else QSettings(
            str(Path(".runtime/desktop.ini").resolve()), QSettings.IniFormat)
        self.exiting = False
        self.status = label("Готово", "status")
        self.message = label("")
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.PlainText)
        brand = QLabel()
        brand.setPixmap(self.windowIcon().pixmap(36))
        main = QVBoxLayout(self)
        main.setContentsMargins(25, 20, 25, 20)
        main.setSpacing(12)
        main.addLayout(row(brand, label("Live Subtitles", "title"), None, self.status))
        self.tabs = QTabWidget()
        main.addWidget(self.tabs)
        self.live_model = combo(LIVE_MODELS, self.store.value("live_model", SpeechModel.VOSK.value))
        self.live = LivePage(self.store, self.live_model)
        self.display = OverlayPage(self.store)
        values = preferences()
        self.video = VideoPage(self.store, values)
        self.settings = ModelsPage(values, self.video.export, self.live_model)
        self.video.bind_settings(self.settings)
        self.obs = ObsPanel(self.store, self.display.style_values)
        self.tabs.addTab(self.live, "Прямой эфир")
        self.tabs.addTab(self.display, "Оверлей")
        self.tabs.addTab(self.video, "Видео и файлы")
        self.tabs.addTab(self.settings, "Модели")
        obs_index = self.tabs.addTab(self.obs, "OBS")
        self.obs.active_changed.connect(
            lambda active: self.tabs.setTabText(obs_index, "OBS · вкл." if active else "OBS"))
        for page in (self.live, self.video):
            page.message_changed.connect(self.message.setText)
            page.models_requested.connect(lambda: self.tabs.setCurrentWidget(self.settings))
        self.live_model.currentIndexChanged.connect(self.live.update_model)
        self.live.update_model()

        self.live.tray_requested.connect(self.minimize)
        self.live.status_changed.connect(self.set_status)
        self.live.running_changed.connect(self.on_running_changed)
        self.live.caption.connect(self.obs.receive)
        self.live.caption.connect(self.display.receive)
        self.live.show_overlay.toggled.connect(self.display.set_enabled)
        self.display.text_changed.connect(self.live.current.setText)
        self.display.style_changed.connect(self.obs.publish)
        self.display.set_enabled(self.live.show_overlay.isChecked())
        self.setAcceptDrops(True)
        main.addWidget(self.message)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Live Subtitles")
        menu = QMenu(self)
        menu.addAction("Открыть", self.restore)
        menu.addAction("Остановить эфир", self.live.stop)
        menu.addAction("Выход", self.close)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.restore() if reason == QSystemTrayIcon.Trigger else None)
        if scan:
            self.obs.restore()
            self.live.refresh()
        self.live.tray_button.setEnabled(QSystemTrayIcon.isSystemTrayAvailable())
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.live.toggle)
        QShortcut(QKeySequence("Ctrl+Shift+O"), self, activated=self.live.show_overlay.toggle)

    def set_status(self, text):
        self.status.setText(text)
        self.tray.setToolTip("Live Subtitles · В эфире" if text == "В эфире" else "Live Subtitles")

    def on_running_changed(self, running):
        self.video.set_live_active(running and self.live.worker.target != "monitor")
        if running:
            self.display.demo.setChecked(False)
            return
        self.obs.clear()
        self.display.rows.clear()
        if self.exiting:
            self.close()

    def process_files(self, paths):
        self.tabs.setCurrentWidget(self.video)
        self.video.process_files(paths)

    def dragEnterEvent(self, event):
        if self.video.files.isEnabled() and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.process_files(paths)
            event.acceptProposedAction()

    def minimize(self):
        self.tray.show()
        self.hide()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.tray.hide()

    def closeEvent(self, event):
        if self.live.worker:
            self.exiting = True
            self.live.stop()
            event.ignore()
            return
        if self.settings.library.busy:
            self.message.setText("Дождитесь завершения загрузки модели.")
            self.exiting = False
            event.ignore()
            return
        self.video.shutdown()
        self.live.save()
        self.store.setValue("live_model", self.live_model.currentData())
        self.display.shutdown()
        self.obs.shutdown()
        self.store.sync()
        self.tray.hide()
        event.accept()
        if self.isHidden():
            QApplication.quit()
