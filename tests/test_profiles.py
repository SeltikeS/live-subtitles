import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from speech.profiles import resolve, decoder_options
from video.settings import DEFAULTS
from video.pipeline import wait_for_live
from transcribe import parse_options


class ProfileTests(unittest.TestCase):
    def test_existing_settings_stay_manual(self):
        old = {"model": "vosk", "device": "cpu"}
        self.assertEqual(resolve(old), old)
        self.assertEqual(decoder_options(old), (5, 0))

    @patch("speech.profiles.cuda_available", return_value=True)
    def test_eco_never_queries_gpu(self, probe):
        settings = resolve(dict(DEFAULTS, profile="eco", device="cuda"))
        self.assertEqual(settings["device"], "cpu")
        self.assertEqual(decoder_options(settings), (1, 4))
        probe.assert_not_called()

    def test_presets(self):
        for gpu in (True, False):
            with patch("speech.profiles.cuda_available", return_value=gpu):
                for key, model in [("balanced", "small"), ("quality", "large-v3")]:
                    settings = resolve(dict(DEFAULTS, profile=key))
                    self.assertEqual(settings["model"], model)
                    self.assertEqual(settings["device"], "cuda" if gpu else "cpu")

    def test_explicit_model_overrides_saved_profile(self):
        with patch.object(sys, "argv", ["test", "--model", "vosk", "--language", "en"]):
            _, settings = parse_options(dict(DEFAULTS, profile="quality"))
        self.assertEqual((settings["profile"], settings["model"]), ("manual", "vosk"))

    def test_pause_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "paused"
            self.assertEqual(wait_for_live(marker), 0)
            marker.touch()
            with patch("video.pipeline.time.sleep", side_effect=lambda _: marker.unlink()) as sleep:
                wait_for_live(marker)
            sleep.assert_called_once()

    def test_desktop_arguments(self):
        from PySide6.QtWidgets import QApplication
        from ui.window import Window
        app = QApplication.instance() or QApplication([])
        window = Window(scan=False)
        settings = window.settings
        settings.profile.setCurrentIndex(0)
        settings.model.setCurrentIndex(settings.model.findData("vosk"))
        settings.profile.setCurrentIndex(settings.profile.findData("eco"))
        self.assertFalse(settings.model.isEnabled())
        self.assertNotIn("--device", settings.arguments())
        with patch.object(sys, "argv", ["test", *settings.arguments()]):
            _, values = parse_options(DEFAULTS.copy())
        self.assertEqual((values["model"], values["device"]), ("small", "cpu"))
        settings.profile.setCurrentIndex(0)
        self.assertEqual(settings.model.currentData(), "vosk")
        window.deleteLater()
        app.processEvents()
