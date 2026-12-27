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
        self.addCleanup(self.w.close)

    def test_preview(self):
        self.w.demo.setChecked(True)
        self.assertTrue(self.w.overlay.isVisible())
        self.w.lock.setChecked(True)
        self.assertTrue(self.w.overlay.windowFlags() & Qt.WindowTransparentForInput)
        self.w.demo.setChecked(False)
        self.assertFalse(self.w.overlay.isVisible())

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
