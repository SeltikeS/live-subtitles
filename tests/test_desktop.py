import sys
import time
import unittest
from unittest.mock import patch, Mock

try:
    from desktop import QApplication, Qt, Window
except ImportError as error:
    raise unittest.SkipTest(f"Run install.cmd: {error}")


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Window(scan=False)
        self.w.overlay.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show_overlay.setChecked(True)
        self.w.store = Mock()
        self.w.obs.store = self.w.store
        self.addCleanup(self.w.close)

    def test_tail_fits_overlay(self):
        overlay = self.w.overlay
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
        self.w.demo.setChecked(True)
        self.assertTrue(self.w.overlay.isVisible())
        self.w.lock.setChecked(True)
        self.assertTrue(self.w.overlay.windowFlags() & Qt.WindowTransparentForInput)
        self.w.demo.setChecked(False)
        self.assertFalse(self.w.overlay.isVisible())

    def test_source_labels_toggle(self):
        self.w.source_labels.setChecked(False)
        self.w.receive("system", 1, "final", "Привет")
        self.assertEqual(self.w.overlay.text.text(), "Привет")
        self.assertIn("Система · Привет", self.w.history.toPlainText())
        self.w.source_labels.setChecked(True)
        self.assertEqual(self.w.overlay.text.text(), "Система · Привет")

    def test_caption_routing(self):
        self.w.receive("mic", 0, "partial", "при")
        self.w.receive("system", 0, "final", "hello")
        self.w.receive("mic", 0, "final", "привет")
        self.w.receive("system", 0, "translation", "здравствуйте")
        self.assertIn("здравствуйте", self.w.overlay.text.text())
        self.w.receive("mic", 1, "partial", "после")
        self.w.receive("mic", 0, "translation", "hi")
        self.assertNotIn("hi", self.w.overlay.text.text())
        self.assertIn("hi", self.w.history.toPlainText())
        self.w.expire("mic")
        self.assertTrue(self.w.overlay.isVisible())
        self.w.expire("system")
        self.assertFalse(self.w.overlay.isVisible())

    def test_live_model_selection(self):
        box = self.w.live_model
        self.assertEqual({box.itemData(i) for i in range(box.count())},
                         {"vosk", "small", "large-v3", "gigaam", "gigaam-cuda"})
        box.setCurrentIndex(box.findData("large-v3"))
        self.w.close()
        self.w.store.setValue.assert_any_call("live_model", "large-v3")

    def test_model_navigation_and_export(self):
        w = self.w
        w.live_link.click()
        self.assertIs(w.tabs.currentWidget(), w.settings)
        w.live_model.setCurrentIndex(w.live_model.findData("gigaam"))
        self.assertIn("GigaAM", w.live_link.text())
        self.assertTrue(w.obs.fields["partial"].isHidden())
        w.tabs.setCurrentIndex(2)
        self.assertTrue(w.settings.export.isHidden())
        w.export_toggle.click()
        self.assertFalse(w.settings.export.isHidden())
        w.video_link.click()
        self.assertIs(w.tabs.currentWidget(), w.settings)

    @patch("file_settings.save")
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
        self.assertIn("small", self.w.video_link.text())
        s.profile.setCurrentIndex(0)
        self.assertEqual(s.model.currentData(), "vosk")
        s.dual.click()
        self.assertEqual(save.call_count, 2)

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

        self.w.inputs["mic"][0].setChecked(True)
        self.w.inputs["mic"][1].addItem("Test", 1)
        self.w.inputs["system"][0].setChecked(False)
        self.w.target.setCurrentIndex(0)
        self.w.live_model.setCurrentIndex(self.w.live_model.findData("vosk"))
        with patch("desktop.pa.PyAudio"), patch("desktop.devices", return_value=([entry], {})), \
                patch("live.capture", simulate), patch("recognition.vosk_decoder"):
            self.w.toggle()
            try:
                until(lambda: self.w.status.text() == "В эфире")
            finally:
                self.w.stop()
                until(lambda: self.w.worker is None)
        self.assertTrue(self.w.panel.isEnabled())
        self.assertEqual(self.w.status.text(), "Остановлено")


if __name__ == "__main__":
    unittest.main()
