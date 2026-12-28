import sys
import time
import unittest
from unittest.mock import patch, Mock

try:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from ui.window import Window
except ImportError as error:
    raise unittest.SkipTest(f"Run install.cmd: {error}")


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        store = Mock()
        store.value.side_effect = lambda key, default=None, **kwargs: default
        self.w = Window(scan=False, store=store)
        self.w.display.overlay.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.live.show_overlay.setChecked(True)
        self.addCleanup(self.w.close)

    def test_tail_fits_overlay(self):
        overlay = self.w.display.overlay
        for size in (16, 30, 54):
            overlay.display("Микрофон · " + "сначала " * 60 + "новые слова\n" +
                            "first " * 80 + "last words", size, 75, "#ffffff")
            lines = overlay.text.text().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith("Микрофон · сначала "))
            self.assertTrue(lines[0].endswith("новые слова"))
            self.assertTrue(lines[1].endswith("last words"))
            for line in lines:
                self.assertLessEqual(overlay.text.fontMetrics().horizontalAdvance(line), overlay.width()-40)
            self.assertGreaterEqual(overlay.height(), overlay.text.fontMetrics().height() * 2)
        overlay.display("x" * 800 + "END", 30, 75, "#ffffff")
        self.assertTrue(overlay.text.text().endswith("END"))
        self.assertLess(len(overlay.text.text()), 800)

    def test_preview(self):
        self.w.display.demo.setChecked(True)
        self.assertTrue(self.w.display.overlay.isVisible())
        self.w.display.lock.setChecked(True)
        self.assertTrue(self.w.display.overlay.windowFlags() & Qt.WindowTransparentForInput)
        self.w.display.demo.setChecked(False)
        self.assertFalse(self.w.display.overlay.isVisible())

    def test_source_labels_toggle(self):
        self.w.display.source_labels.setChecked(False)
        self.w.live.receive("system", 1, "final", "Привет")
        self.assertEqual(self.w.display.overlay.text.text(), "Привет")
        self.assertIn("Система · Привет", self.w.live.history.toPlainText())
        self.w.display.source_labels.setChecked(True)
        self.assertEqual(self.w.display.overlay.text.text(), "Система · Привет")

    def test_caption_routing(self):
        self.w.live.receive("mic", 0, "partial", "при")
        self.w.live.receive("system", 0, "final", "hello")
        self.w.live.receive("mic", 0, "final", "привет")
        self.w.live.receive("system", 0, "translation", "здравствуйте")
        self.assertIn("здравствуйте", self.w.display.overlay.text.text())
        self.w.live.receive("mic", 1, "partial", "после")
        self.w.live.receive("mic", 0, "translation", "hi")
        self.assertNotIn("hi", self.w.display.overlay.text.text())
        self.assertIn("hi", self.w.live.history.toPlainText())
        self.w.display.rows.expire("mic")
        self.assertTrue(self.w.display.overlay.isVisible())
        self.w.display.rows.expire("system")
        self.assertFalse(self.w.display.overlay.isVisible())

    def test_live_model_selection(self):
        box = self.w.live_model
        self.assertEqual({box.itemData(i) for i in range(box.count())},
                         {"vosk", "small", "large-v3", "gigaam", "gigaam-cuda"})
        box.setCurrentIndex(box.findData("large-v3"))
        self.w.close()
        self.w.store.setValue.assert_any_call("live_model", "large-v3")

    def test_auto_language_per_input(self):
        w = self.w
        w.live_model.setCurrentIndex(w.live_model.findData("small"))
        lang = w.live.inputs["mic"][2]
        self.assertGreaterEqual(lang.findData("auto"), 0)
        lang.setCurrentIndex(lang.findData("auto"))
        w.live.receive("mic", 0, "language", "ru")
        self.assertEqual(w.live.detected, {"mic": "ru"})
        self.assertFalse(w.live.history.toPlainText())
        w.live_model.setCurrentIndex(w.live_model.findData("vosk"))
        self.assertEqual(lang.findData("auto"), -1)

    def test_model_navigation_and_export(self):
        w = self.w
        w.live.live_link.click()
        self.assertIs(w.tabs.currentWidget(), w.settings)
        w.live_model.setCurrentIndex(w.live_model.findData("gigaam"))
        self.assertIn("GigaAM", w.live.live_link.text())
        self.assertFalse(w.obs.fields["partial"].isHidden())
        w.tabs.setCurrentIndex(2)
        self.assertTrue(w.video.export.isHidden())
        w.video.export_toggle.click()
        self.assertFalse(w.video.export.isHidden())
        w.video.video_link.click()
        self.assertIs(w.tabs.currentWidget(), w.settings)

    @patch("ui.models.save")
    def test_manual_profile_and_export(self, save):
        s = self.w.settings
        s.profile.setCurrentIndex(0)
        s.model.setCurrentIndex(s.model.findData("vosk"))
        self.assertTrue(s.device.isHidden())
        s.profile.setCurrentIndex(s.profile.findData("eco"))
        self.assertTrue(s.manual_panel.isHidden())
        s.profile.activated.emit(s.profile.currentIndex())
        self.assertEqual(save.call_args.args[0]["model"], "vosk")
        self.assertEqual(save.call_args.args[0]["profile"], "eco")
        self.assertIn("small", self.w.video.video_link.text())
        s.profile.setCurrentIndex(0)
        self.assertEqual(s.model.currentData(), "vosk")
        s.export.dual.click()
        self.assertEqual(save.call_count, 2)

    def test_independent_desktop_and_obs_filters(self):
        w = self.w
        w.obs.server = Mock()
        w.live.receive("mic", 1, "final", "Первое")
        w.live.receive("mic", 2, "partial", "Следующее")
        self.assertEqual(w.display.overlay.text.text(), "Следующее")
        self.assertEqual(w.obs.server.publish.call_args.args[0][0]["text"], "Первое")
        w.live.receive("mic", 2, "final", "Следующее.")
        w.live.receive("mic", 1, "translation", "Late")
        self.assertEqual(w.obs.server.publish.call_args.args[0][0]["text"], "Следующее.")
        self.assertEqual(w.display.overlay.text.text(), "Следующее.")
        w.display.rows.expire("mic")
        self.assertFalse(w.display.overlay.isVisible())
        self.assertEqual(w.obs.server.publish.call_args.args[0][0]["text"], "Следующее.")
        w.obs.clear()
        self.assertEqual(w.obs.server.publish.call_args.args[0], [])

    def test_video_priority_ignores_monitor(self):
        w = self.w
        w.live.worker = Mock(target="monitor")
        try:
            w.on_running_changed(True)
            self.assertFalse(w.video.pause_marker.exists())
            w.live.worker.target = "off"
            w.on_running_changed(True)
            self.assertTrue(w.video.pause_marker.exists())
        finally:
            w.live.worker = None
            w.on_running_changed(False)
        self.assertFalse(w.video.pause_marker.exists())

    def test_video_command_and_drop_navigation(self):
        w = self.w
        with patch.object(w.video.process, "start") as launch:
            w.process_files(["clip with spaces.mp4"])
        self.assertIs(w.tabs.currentWidget(), w.video)
        args = launch.call_args.args[1]
        self.assertIn("src/transcribe.py", args)
        self.assertEqual(args[-1], "clip with spaces.mp4")
        self.assertIn("--pause-file", args)

    def test_worker(self):
        entry = dict(index=1, name="Test", isLoopbackDevice=False,
                     defaultSampleRate=48000, maxInputChannels=2)
        def simulate(audio, sources, seconds, consume, tick, ready):
            ready()
            for _ in range(500):
                tick(time.monotonic())
                time.sleep(.005)

        def until(predicate):
            limit = time.monotonic() + 10
            while not predicate() and time.monotonic() < limit:
                self.app.processEvents()
                time.sleep(.005)
            self.assertTrue(predicate(), self.w.message.text())

        self.w.live.inputs["mic"][0].setChecked(True)
        self.w.live.inputs["mic"][1].addItem("Test", 1)
        self.w.live.inputs["system"][0].setChecked(False)
        self.w.live.target.setCurrentIndex(0)
        self.w.live_model.setCurrentIndex(self.w.live_model.findData("vosk"))
        with patch("ui.worker.pa.PyAudio"), patch("ui.worker.devices", return_value=([entry], {})), \
                patch("streaming.session.capture", simulate), patch("speech.vosk.vosk_decoder"):
            self.w.live.toggle()
            try:
                until(lambda: self.w.status.text() == "В эфире")
            finally:
                self.w.live.stop()
                until(lambda: self.w.live.worker is None)
        self.assertTrue(self.w.live.panel.isEnabled())
        self.assertEqual(self.w.status.text(), "Остановлено")


if __name__ == "__main__":
    unittest.main()
