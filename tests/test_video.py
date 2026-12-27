"""Run the real audio, caption and export pipeline with injected model classes."""
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import wave

from recognition import Word
from transcribe import DEFAULTS, process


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
    def test_injected_models(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample.wav"
            with wave.open(str(sample), "wb") as stream:
                stream.setparams((1, 2, 16000, 0, "NONE", ""))
                stream.writeframes(bytes(32000))
            args = SimpleNamespace(videos=[sample], save=False, check=False,
                                   settings=False, list_tracks=False)
            settings = dict(DEFAULTS, language="en", target="ru", model="custom")
            with patch("transcribe.Path", return_value=Path(tmp)):
                self.assertEqual(process(args, settings, FakeSpeech, FakeTranslation), 0)
            for suffix, expected in [("", "Hello"), (".ru", "Привет"), (".en-ru", "Hello\nПривет")]:
                file = Path(tmp) / "sample" / f"sample{suffix}.json"
                cue, = json.loads(file.read_text(encoding="utf-8"))["cues"]
                self.assertEqual(cue, dict(start_ms=125, end_ms=750, text=expected))
