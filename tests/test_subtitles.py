import io
import json
from pathlib import Path
import tempfile
import unittest

from captions.subtitles import FORMATS, captions, export, render, stamp
from video.audio import RATE, windows


class SubtitleTests(unittest.TestCase):
    def test_timing(self):
        self.assertEqual(stamp(3600123, ","), "01:00:00,123")
        words = [(0, 400, " Привет"), (300, 800, " мир"), (2000, 2500, " Ещё")]
        cues = captions(words)
        self.assertEqual([c["text"] for c in cues], ["Привет мир", "Ещё"])
        self.assertIn("00:00:00,000 --> 00:00:00,800", render("srt", cues, {}))
        self.assertIn("00:00:02.000 --> 00:00:02.500", render("vtt", cues, {}))

    def test_limits(self):
        for token in (" слово", "世界", "x" * 99):
            words = [(i * 200, i * 200 + 190, token) for i in range(50)]
            cues = captions(words, 20)
            previous = 0
            for cue in cues:
                self.assertLessEqual(previous, cue["start_ms"])
                self.assertGreater(cue["end_ms"], cue["start_ms"])
                previous = cue["end_ms"]
                lines = cue["text"].splitlines()
                self.assertLessEqual(len(lines), 2)
                self.assertTrue(all(len(line) <= 20 for line in lines))
            self.assertEqual("".join("".join(c["text"].split()) for c in cues), token.strip() * 50)

    def test_silence(self):
        self.assertEqual(render("srt", [], {}), "")
        self.assertEqual(render("vtt", [], {}), "WEBVTT\n\n")
        self.assertEqual(json.loads(render("json", [], {}))["cues"], [])

    def test_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, video = Path(tmp), Path("пример.mp4")
            first = export(root, video, [], FORMATS, {})
            second = export(root, video, [], ["txt"], {})
            self.assertNotEqual(first, second)
            self.assertEqual(len(list(first.iterdir())), 4)
            self.assertEqual(len(list(second.iterdir())), 1)

    def test_windows(self):
        for length in (1, 60, 61, 62, 120, 122, 181):
            stream = io.BytesIO(bytes(length * RATE * 2))
            previous = 0
            for audio, offset, left, end, final in windows(stream):
                self.assertEqual(left, previous)
                self.assertLessEqual(offset, left)
                self.assertGreaterEqual(offset + len(audio) / RATE, end)
                previous = end
            self.assertTrue(final)
            self.assertEqual(previous, length)


if __name__ == "__main__":
    unittest.main()
