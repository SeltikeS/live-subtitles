import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from subtitles import render
from transcribe import DEFAULTS, write_results
from translation import read_cues, translate


class TranslationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cues = [dict(start_ms=3600001, end_ms=3601789, text="Hello!")]
        self.meta = {"language": "en"}

    def test_roundtrip(self):
        for kind in ("srt", "vtt", "json"):
            path = self.root / ("test." + kind)
            path.write_text(render(kind, self.cues, self.meta), encoding="utf-8-sig")
            cues, lang = read_cues(path)
            self.assertEqual(self.cues, cues)
            self.assertEqual(lang, "en" if kind == "json" else None)

    def test_webvtt_style(self):
        path = self.root / "example.vtt"
        path.write_text("WEBVTT\n\nA\n00:01.123 --> 00:04.500 align:start\n<i>A &amp; B</i>")
        self.assertEqual(read_cues(path)[0], [dict(start_ms=1123, end_ms=4500, text="A & B")])

    def test_malformed(self):
        for body in ("broken", "1\n00:01,100 --> 00:01,000\nBad"):
            path = self.root / "test.srt"
            path.write_text(body)
            with self.assertRaises(ValueError):
                read_cues(path)

    def test_no_model_needed(self):
        self.assertEqual(translate([], None, "ru", 42), [])
        self.assertEqual(translate(self.cues, "en", "en", 42), self.cues)
        with self.assertRaises(ValueError):
            translate(self.cues, "unknown", "en", 42)

    @patch("transcribe.translate")
    def test_bilingual(self, mock):
        mock.return_value = [dict(self.cues[0], text="Привет!")]
        with patch("transcribe.Path", return_value=self.root):
            write_results(Path("a.srt"), self.cues, self.meta, dict(DEFAULTS, target="ru"))
        for suffix, expected in (("", "Hello!"), (".ru", "Привет!"), (".en-ru", "Hello!\nПривет!")):
            path = self.root / "a" / f"a{suffix}.json"
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["cues"],
                             [dict(self.cues[0], text=expected)])

    @patch("transcribe.translate", side_effect=ValueError("missing"))
    def test_preserve_original_on_failure(self, mock):
        with patch("transcribe.Path", return_value=self.root), self.assertRaises(ValueError):
            write_results(Path("a.srt"), self.cues, self.meta, dict(DEFAULTS, target="ru"))
        self.assertEqual(read_cues(self.root / "a/a.srt")[0], self.cues)
