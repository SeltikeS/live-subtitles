"""Windows desktop controller for local live captions."""
import sys
from pathlib import Path
from uuid import uuid4
from types import SimpleNamespace

from PySide6.QtCore import Qt, QSettings, QThread, QTimer, Signal, QPoint, QProcess
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QShortcut, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QCheckBox, QComboBox,
    QVBoxLayout, QHBoxLayout, QGridLayout, QTabWidget, QSlider, QPlainTextEdit,
    QColorDialog, QFileDialog, QSystemTrayIcon, QMenu, QSizePolicy,
)
from obs_panel import ObsPanel
from file_settings import Settings
from capture import capture, devices, kind, select, Input, pa
from live import run
from live_models import LIVE_MODELS

NAMES = {"mic": "Микрофон", "system": "Система"}
TARGETS = {"off": "Без перевода", "ru": "На русский", "en": "На английский"}
STYLE = """
QWidget {background:#12171f; color:#e8eff6; font: 14px 'Segoe UI';}
QLabel#title {font-size:23px; font-weight:700;}
QLabel#muted {color:#a1b1c2; font-size:13px;}
QLabel#status {background:#1b3035; color:#79edda; padding:6px 12px; border-radius:12px;}
QTabWidget::pane {border:0; border-top:1px solid #334052; padding-top:12px;}
QTabBar::tab {padding:10px 22px; color:#a1b1c2; border-bottom:3px solid transparent;}
QTabBar::tab:selected {color:#70edda; border-bottom-color:#55decb;}
QComboBox, QPushButton, QSpinBox, QPlainTextEdit {background:#202936; border:1px solid #364357;
border-radius:8px; padding:8px 12px;}
QComboBox {padding-right:22px;}
QComboBox QAbstractItemView {background:#202936; selection-background-color:#37605f;}
QPlainTextEdit {background:#0d1219; font-size:16px; padding:14px;}
QPushButton:checked {color:#70edda;border-color:#55decb;}
QPushButton:hover, QComboBox:hover {background:#2b3849; border-color:#54718c;}
QPushButton#primary {background:#63e4cf; color:#102626; font-weight:700; padding:11px 22px;}
QPushButton#primary:hover {background:#96f4e3;}
QPushButton#stop {background:#fd998f; color:#341918; font-weight:700; padding:11px 22px;}
QWidget:disabled {color:#768495;}
QCheckBox {spacing:8px;}
QCheckBox::indicator {width:17px; height:17px;}
QSlider::groove:horizontal {height:5px; background:#344153; border-radius:2px;}
QSlider::sub-page:horizontal {background:#63e4cf;}
QSlider::handle:horizontal {width:16px; margin:-6px 0; border-radius:8px; background:#94f3e4;}
QMenu::item {padding:8px 18px;}
QMenu::item:selected {background:#324653;}
"""


def logo():
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#63e4cf"))
    p.drawRoundedRect(0, 0, 48, 48, 13, 13)
    p.setBrush(QColor("#102626"))
    for i, h in enumerate((10, 22, 32, 18, 8)):
        p.drawRoundedRect(8 + i * 7, (48-h)//2, 4, h, 2, 2)
    p.end()
    return QIcon(pix)


def label(text, name="muted"):
    item = QLabel(text)
    item.setObjectName(name)
    return item


def button(text, fn, primary=False):
    item = QPushButton(text)
    if primary:
        item.setObjectName("primary")
    item.setCursor(Qt.PointingHandCursor)
    item.clicked.connect(fn)
    return item


def combo(mapping, default):
    box = QComboBox()
    for key, value in mapping.items():
        box.addItem(value, key)
    box.setCurrentIndex(max(0, box.findData(default)))
    return box


def row(*items):
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def fit_line(line, metrics, width):
    """Keep the label and the longest suffix that fits at the current font size."""
    label, separator, body = line.partition(" · ")
    prefix = label + separator if separator and label in NAMES.values() else ""
    words = (body if prefix else line).split()
    if not words:
        return ""
    if metrics.horizontalAdvance(prefix) > width * .6:
        prefix = ""
    if metrics.horizontalAdvance(prefix + words[-1]) > width:
        return prefix + metrics.elidedText(words[-1], Qt.ElideLeft,
                                            max(0, width - metrics.horizontalAdvance(prefix)))
    lo, hi = 0, len(words) - 1
    while lo < hi:
        mid = (lo + hi) // 2
        if metrics.horizontalAdvance(prefix + " ".join(words[mid:])) <= width:
            hi = mid
        else:
            lo = mid + 1
    return prefix + " ".join(words[lo:])


class Overlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setCursor(Qt.SizeAllCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.text = QLabel()
        self.text.setTextFormat(Qt.PlainText)
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setWordWrap(False)
        layout.addWidget(self.text)
        self.anchor = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.windowHandle().startSystemMove()

    def moveEvent(self, event):
        if self.isVisible():
            self.anchor = self.pos()

    def display(self, text, size, alpha, color):
        if not text:
            self.hide()
            return
        point = self.anchor
        screen = QApplication.screenAt(point) if point is not None else None
        rect = (screen or QApplication.primaryScreen()).availableGeometry()
        width = min(1050, int(rect.width() * .78))
        self.text.setStyleSheet(
            f"background:rgba(9,14,22,{alpha}%);color:{color};"
            f"font:600 {size}px 'Segoe UI';padding:12px 20px;border-radius:14px;")
        self.text.ensurePolished()
        metrics = self.text.fontMetrics()
        lines = [fit_line(line, metrics, width - 46) for line in text.splitlines()]
        self.text.setText("\n".join(lines))
        height = max(size + 34, self.text.sizeHint().height())
        self.setFixedSize(width, min(height, rect.height()))
        if screen is None:
            point = QPoint(rect.center().x() - width // 2, rect.bottom() - self.height() - 85)
        self.move(max(rect.left(), min(point.x(), rect.right()-width+1)),
                  max(rect.top(), min(point.y(), rect.bottom()-self.height()+1)))
        self.show()


class Worker(QThread):
    levels = Signal(str)
    caption = Signal(str, int, str, str)
    failed = Signal(str)

    def __init__(self, selection, target, model):
        super().__init__()
        self.selection = selection
        self.model = model
        self.target = target

    def run(self):
        audio = None
        try:
            audio = pa.PyAudio()
            entries, _ = devices(audio)
            sources = []
            args = SimpleNamespace(source="desktop", model=self.model, target=self.target, seconds=0)
            for name, (index, title, lang) in self.selection.items():
                entry = select(entries, name, index)
                if title != entry["name"]:
                    raise ValueError("Список устройств изменился. Обновите устройства.")
                sources.append(Input(entry))
                setattr(args, name + "_language", lang)
            if self.target == "monitor":
                last = 0

                def tick(now):
                    nonlocal last
                    if self.isInterruptionRequested():
                        raise KeyboardInterrupt
                    if now - last >= .15:
                        last = now
                        levels = []
                        for s in sources:
                            db = s.level()
                            bars = "▮" * max(0, int((db + 60) / 5))
                            levels.append(f"{NAMES[kind(s.device)]}   {db:.0f} dBFS  {bars}")
                        self.levels.emit("     ".join(levels))
                try:
                    capture(audio, sources, 0, lambda *_: None, tick=tick)
                except KeyboardInterrupt:
                    pass
            else:
                run(audio, sources, args, self.caption.emit, self.isInterruptionRequested)
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if audio is not None:
                audio.terminate()


class Window(QWidget):
    def __init__(self, scan=True):
        super().__init__()
        self.setWindowTitle("Live Subtitles")
        self.setWindowIcon(logo())
        self.setStyleSheet(STYLE)
        self.resize(850, 700)
        self.store = QSettings(str(Path(".runtime/desktop.ini").resolve()), QSettings.IniFormat)
        self.worker = None
        self.exiting = False
        self.overlay = Overlay()
        self.overlay.anchor = self.store.value("position")
        self.lines = {}
        self.timers = {}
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
        self.build_live()
        self.build_overlay()
        self.build_video()
        self.settings = Settings(self.file_lang, self.file_target, self.live_model)
        self.tabs.addTab(self.settings, "Модели")
        self.export_layout.addWidget(self.settings.export)
        self.settings.export.hide()
        self.export_toggle.toggled.connect(self.settings.export.setVisible)
        for box in (self.live_model, self.settings.profile, self.settings.model, self.settings.device):
            box.currentIndexChanged.connect(self.update_models)
        self.obs = ObsPanel(self.store, lambda: (self.font_size.value(), self.alpha.value(),
                                                self.color, self.delay.value()))
        obs_index = self.tabs.addTab(self.obs, "OBS")
        self.update_models()
        self.obs.active_changed.connect(
            lambda active: self.tabs.setTabText(obs_index, "OBS · вкл." if active else "OBS"))
        self.setAcceptDrops(True)
        main.addWidget(self.message)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip("Live Subtitles")
        menu = QMenu(self)
        menu.addAction("Открыть", self.restore)
        menu.addAction("Остановить эфир", self.stop)
        menu.addAction("Выход", self.close)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.restore() if reason == QSystemTrayIcon.Trigger else None)
        if scan:
            self.obs.restore()
            self.refresh()
        self.tray_button.setEnabled(QSystemTrayIcon.isSystemTrayAvailable())
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.toggle)
        QShortcut(QKeySequence("Ctrl+Shift+O"), self, activated=self.show_overlay.toggle)

    def page(self, name):
        page = QWidget()
        self.tabs.addTab(page, name)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(1, 6, 1, 1)
        layout.setSpacing(13)
        return layout

    def build_live(self):
        layout = self.page("Прямой эфир")
        self.panel = QWidget()
        grid = QGridLayout(self.panel)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        grid.setColumnStretch(1, 1)
        for i, title in enumerate(("Источник", "Устройство", "Язык речи")):
            grid.addWidget(label(title), 0, i)
        self.inputs = {}
        for i, (name, title) in enumerate(NAMES.items(), 1):
            active = QCheckBox(title)
            active.setChecked(self.store.value(name + "/active", name == "mic", type=bool))
            device = QComboBox()
            device.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            lang = combo({"ru":"Русский", "en":"Английский"},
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
        self.live_model = combo(LIVE_MODELS, self.store.value("live_model", "vosk"))
        self.live_link = button("", lambda: self.tabs.setCurrentWidget(self.settings))
        layout.addLayout(row(self.live_link, None))
        layout.addWidget(self.panel)
        self.show_overlay = QCheckBox("Поверх окон")
        self.show_overlay.setChecked(self.store.value("show", True, type=bool))
        self.show_overlay.toggled.connect(self.redraw)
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
        self.tray_button = button("В трей", self.minimize)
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
            self.message.clear()
        except Exception as error:
            self.message.setText(str(error))

    def build_overlay(self):
        layout = self.page("Оверлей")
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setWordWrap(True)
        self.preview.setMinimumHeight(140)
        layout.addWidget(self.preview, 1)
        self.color = self.store.value("color", "#ffffff")
        for key, title, lo, hi, default in [
                ("font_size", "Размер шрифта", 16, 54, 30),
                ("alpha", "Плотность фона", 0, 100, 78),
                ("delay", "Время показа", 2, 15, 5)]:
            slider = QSlider(Qt.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(self.store.value(key, default, type=int))
            setattr(self, key, slider)
            text = label(title)
            text.setMinimumWidth(140)
            value = QLabel()
            value.setMinimumWidth(58)
            unit = {"font_size":" px", "alpha":"%", "delay":" с"}[key]
            value.setText(str(slider.value()) + unit)
            slider.valueChanged.connect(lambda n, v=value, u=unit: v.setText(str(n) + u))
            slider.valueChanged.connect(self.redraw)
            layout.addLayout(row(text, slider, value))
        self.lock = QCheckBox("Пропускать щелчки мыши")
        self.lock.setChecked(self.store.value("lock", False, type=bool))
        self.lock.toggled.connect(self.redraw)
        self.source_labels = QCheckBox("Подписи источников")
        self.source_labels.setChecked(self.store.value("overlay/labels", False, type=bool))
        self.source_labels.toggled.connect(self.redraw)
        layout.addWidget(self.source_labels)
        self.demo = QCheckBox("Показать пример на экране")
        self.demo.toggled.connect(self.redraw)
        layout.addLayout(row(self.demo, None, self.lock))
        layout.addWidget(label("Чтобы переместить оверлей, отключите пропуск щелчков и потяните за текст."))
        layout.addLayout(row(button("Цвет текста", self.pick_color), None, button("Сбросить позицию", self.center)))
        self.redraw()

    def center(self):
        self.overlay.anchor = None
        self.redraw()

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.color), self, "Цвет субтитров")
        if color.isValid():
            self.color = color.name()
            self.redraw()

    def redraw(self):
        sample = "Субтитры в реальном времени"
        size, alpha = self.font_size.value(), self.alpha.value()
        self.preview.setStyleSheet(f"background:rgba(9,14,22,{alpha}%);color:{self.color};"
                                   f"font:600 {size}px 'Segoe UI';border-radius:12px;")
        self.preview.setText(sample)
        labels = self.source_labels.isChecked()
        text = "\n".join((f"{NAMES[k]} · " if labels else "") + self.lines[k][1]
                         for k in NAMES if k in self.lines)
        self.current.setText(text[-240:] or "Звук и текст не записываются на диск.")
        if self.demo.isChecked():
            text = sample
        elif not self.show_overlay.isChecked():
            text = ""
        self.overlay.setWindowFlag(Qt.WindowTransparentForInput, self.lock.isChecked())
        self.overlay.display(text, size, alpha, self.color)
        if hasattr(self, "obs"):
            self.obs.publish()

    def build_video(self):
        layout = self.page("Видео и файлы")
        self.pause_marker = Path(".runtime") / f"pause-{uuid4().hex}"
        self.priority = QCheckBox("Приостанавливать обработку файлов на время эфира")
        self.priority.setChecked(self.store.value("priority", True, type=bool))
        self.priority.toggled.connect(self.sync_priority)
        self.video = QProcess(self)
        self.video.setProcessChannelMode(QProcess.MergedChannels)
        self.video.readyReadStandardOutput.connect(self.output)
        self.video.finished.connect(self.video_done)
        self.video.errorOccurred.connect(self.video_error)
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
        self.video_link = button("", lambda: self.tabs.setCurrentWidget(self.settings))
        self.export_toggle = QPushButton("Параметры экспорта")
        self.export_toggle.setCheckable(True)
        layout.addLayout(row(self.video_link, None, self.export_toggle))
        self.export_layout = QVBoxLayout()
        layout.addLayout(self.export_layout)
        layout.addWidget(self.priority)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("Выберите видео или субтитры SRT, VTT, JSON.")
        layout.addWidget(self.log)
        self.files = button("Выбрать файлы", self.select_files, True)
        self.cancel = button("Отменить", self.video.kill)
        self.cancel.setEnabled(False)
        self.tracks = button("Дорожки", self.list_tracks)
        self.sample = button("Тестовое видео", self.sample_video)
        layout.addLayout(row(self.tracks, self.sample, button("Папка результатов", self.open_results), None, self.cancel, self.files))

    def update_models(self):
        self.live_link.setText(self.live_model.currentText() + "  ›")
        settings = self.settings
        device = "CPU" if settings.model.currentData() == "vosk" else settings.device.currentText()
        self.video_link.setText(f"{settings.model.currentText()} · {device}  ›")
        self.obs.fields["partial"].setVisible(self.live_model.currentData() == "vosk")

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

    def dragEnterEvent(self, event):
        if self.files.isEnabled() and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.process_files(paths)
            event.acceptProposedAction()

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
        active = self.worker is not None and self.worker.target != "monitor"
        pause = active and self.priority.isChecked()
        try:
            if pause:
                self.pause_marker.parent.mkdir(exist_ok=True)
                self.pause_marker.touch()
            else:
                self.pause_marker.unlink(missing_ok=True)
        except OSError as error:
            self.message.setText(str(error))

    def process_files(self, paths, tracks=False):
        self.tabs.setCurrentIndex(2)
        if self.video.state() != QProcess.NotRunning:
            return
        self.log.clear()
        try:
            options = ["--list-tracks"] if tracks else self.settings.arguments()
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
        self.video.start(str(Path(sys.executable).with_name("python.exe")),
                         ["-X", "utf8", "-u", "src/transcribe.py", *options, *paths])

    def output(self):
        while self.video.canReadLine():
            self.log.appendPlainText(bytes(self.video.readLine()).decode("utf8", "replace").rstrip())

    def video_error(self, error):
        if error == QProcess.FailedToStart:
            self.log.appendPlainText(self.video.errorString())
            self.video_done(1)

    def video_done(self, code, *_):
        self.output()
        self.tracks.setEnabled(True)
        self.sample.setEnabled(True)
        self.files.setEnabled(True)
        self.cancel.setEnabled(False)
        self.log.appendPlainText("Готово" if not code else "Обработка прервана или завершена с ошибкой.")

    def toggle(self, checked=False, *, monitor=False):
        if self.worker:
            self.stop()
            return
        selected = {}
        for name, (enabled, device, lang) in self.inputs.items():
            if enabled.isChecked():
                if device.currentData() is None:
                    self.message.setText("Нет устройства. Нажмите «Обновить».")
                    return
                selected[name] = (device.currentData(), device.currentText(), lang.currentData())
        if not selected:
            self.message.setText("Выберите микрофон или системный звук.")
            return
        self.demo.setChecked(False)
        self.message.clear()
        self.status.setText("Подготовка…")
        self.start.setText("Остановить")
        self.start.setObjectName("stop")
        self.start.setStyleSheet(self.styleSheet())
        self.live_model.setEnabled(False)
        self.panel.setEnabled(False)
        self.monitor.setEnabled(False)
        self.worker = Worker(selected, "monitor" if monitor else self.target.currentData(),
                             self.live_model.currentData())
        if monitor:
            self.status.setText("Проверка звука")
            self.worker.levels.connect(self.current.setText)
        self.sync_priority()
        self.worker.caption.connect(self.receive)
        self.worker.failed.connect(self.message.setText)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def receive(self, source, seq, stage, text):
        if stage == "ready":
            self.status.setText("В эфире")
            self.tray.setToolTip("Live Subtitles · В эфире")
            return
        self.obs.receive(source, seq, stage, text, self.target.currentData(),
                         self.inputs[source][2].currentData())
        if stage in ("translation", "final") and text:
            marker = " → " if stage == "translation" else " · "
            self.history.appendPlainText(NAMES[source] + marker + text)
        if stage == "translation":
            if source not in self.lines or self.lines[source][0] != seq:
                return
            text = self.lines[source][1] + "\n" + text
        if not text:
            if source in self.lines and self.lines[source][0] == seq:
                self.expire(source)
            return
        if source not in self.timers:
            timer = self.timers[source] = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda: self.expire(source))
        self.lines[source] = (seq, text)
        self.timers[source].start(self.delay.value() * 1000)
        self.redraw()

    def expire(self, source):
        self.lines.pop(source, None)
        self.redraw()

    def stop(self):
        if self.worker:
            self.status.setText("Остановка…")
            self.worker.requestInterruption()
            self.start.setEnabled(False)

    def finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.sync_priority()
        self.start.setEnabled(True)
        self.live_model.setEnabled(True)
        self.panel.setEnabled(True)
        self.monitor.setEnabled(True)
        self.status.setText("Остановлено")
        self.tray.setToolTip("Live Subtitles")
        self.start.setText("Начать эфир")
        self.start.setObjectName("primary")
        self.start.setStyleSheet(self.styleSheet())
        self.obs.clear()
        self.lines.clear()
        self.redraw()
        if self.exiting:
            self.close()

    def minimize(self):
        self.tray.show()
        self.hide()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.tray.hide()

    def closeEvent(self, event):
        if self.worker:
            self.exiting = True
            self.stop()
            event.ignore()
            return
        if self.settings.jobs.state() != QProcess.NotRunning:
            self.message.setText("Дождитесь завершения загрузки модели.")
            self.exiting = False
            event.ignore()
            return
        if self.video.state() != QProcess.NotRunning:
            self.video.kill()
            self.video.waitForFinished(3000)
        for key, (enabled, device, lang) in self.inputs.items():
            self.store.setValue(key + "/active", enabled.isChecked())
            self.store.setValue(key + "/device", device.currentText())
            self.store.setValue(key + "/lang", lang.currentData())
        for key in ("font_size", "alpha", "delay"):
            self.store.setValue(key, getattr(self, key).value())
        self.store.setValue("priority", self.priority.isChecked())
        self.store.setValue("color", self.color)
        self.store.setValue("overlay/labels", self.source_labels.isChecked())
        self.store.setValue("lock", self.lock.isChecked())
        self.store.setValue("live_model", self.live_model.currentData())
        self.store.setValue("target", self.target.currentData())
        self.store.setValue("show", self.show_overlay.isChecked())
        self.store.setValue("position", self.overlay.anchor)
        self.obs.shutdown()
        self.store.sync()
        self.overlay.close()
        self.tray.hide()
        event.accept()
        if self.isHidden():
            QApplication.quit()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    if "--check" in sys.argv:
        window = Window(scan=False)
        sys.exit(0)
    window = Window()
    window.show()
    if sys.argv[1:]:
        window.process_files(sys.argv[1:])
    sys.exit(app.exec())
