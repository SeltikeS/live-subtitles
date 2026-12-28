"""Run the real audio, caption and export pipeline with injected model classes."""
import json
import sys
from unittest.mock import Mock, patch
from pathlib import Path
import tempfile
import unittest
import wave

from speech.contracts import Word
from video.settings import DEFAULTS
from transcribe import main
from video.pipeline import VideoBatch


class FakeSpeech:
    def __init__(self, settings):
        self.lang = settings["language"]

    def words(self, audio, language):
        yield Word(0.125, 0.750, " Hello", self.lang)


class FakeTranslation:
    name = "test"

    @staticmethod
    def validate(source, target):
        assert (source, target) == ("en", "ru")

    def batch(self, texts, source, target):
        return ["Привет" for text in texts]


class PipelineTests(unittest.TestCase):
    @patch("transcribe.save")
    def test_model_check_only_initializes_preferences_for_install(self, save):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "settings.json"
            args = ["transcribe.py", "--check", "small", "cpu"]
            with patch("transcribe.CONFIG", config), patch("transcribe.preferences", side_effect=DEFAULTS.copy), \
                    patch.dict("transcribe.FILE_MODELS", {"small": Mock()}), patch.object(sys, "argv", args):
                self.assertEqual(main(), 0)
                save.assert_not_called()
                args.append("--init-settings")
                self.assertEqual(main(), 0)
                save.assert_called_once()
                config.touch()
                self.assertEqual(main(), 0)
                save.assert_called_once()

    def test_existing_subtitles_skip_speech_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample = root / "example.srt"
            sample.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello", encoding="utf-8")
            factory = Mock()
            settings = dict(DEFAULTS, language="en", target="ru", formats=["srt"])
            batch = VideoBatch(settings, factory, FakeTranslation, output_dir=root)
            self.assertEqual(batch.process([sample]), 0)
            factory.assert_not_called()
            self.assertIn("Привет", (root / "example/example.ru.srt").read_text(encoding="utf-8-sig"))

    def test_injected_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample.wav"
            with wave.open(str(sample), "wb") as stream:
                stream.setparams((1, 2, 16000, 0, "NONE", ""))
                stream.writeframes(bytes(32000))
            settings = dict(DEFAULTS, language="en", target="ru", model="custom")
            batch = VideoBatch(settings, FakeSpeech, FakeTranslation, output_dir=Path(tmp))
            self.assertEqual(batch.process([sample]), 0)
            for suffix, expected in [("", "Hello"), (".ru", "Привет"), (".en-ru", "Hello\nПривет")]:
                file = Path(tmp) / "sample" / f"sample{suffix}.json"
                cue, = json.loads(file.read_text(encoding="utf-8"))["cues"]
                self.assertEqual(cue, dict(start_ms=125, end_ms=750, text=expected))
