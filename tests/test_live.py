from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import Mock, patch

import imageio_ffmpeg
import numpy as np

from capture import Input
from live import Console, run
from recognition import VoskStream as Decoder, vosk_decoder


class DecoderTests(unittest.TestCase):
    def test_partial_and_final(self):
        recognizer = Mock()
        recognizer.AcceptWaveform.side_effect = [False, False, True]
        recognizer.PartialResult.return_value = json.dumps({"partial": "one"})
        recognizer.Result.return_value = json.dumps({"text": "one two"})
        events = []
        decoder = Decoder(recognizer, lambda *event: events.append(event))
        for _ in range(3):
            decoder.feed(b"pcm")
        decoder.flush()
        self.assertEqual(events, [("one", False), ("one two", True)])
        recognizer.FinalResult.assert_not_called()

    def test_loopback_pause(self):
        recognizer = Mock()
        recognizer.AcceptWaveform.return_value = False
        recognizer.PartialResult.return_value = '{"partial":"Hello"}'
        recognizer.FinalResult.return_value = '{"text":"Hello!"}'
        emit = Mock()
        decoder = Decoder(recognizer, emit)
        decoder.feed(b"pcm")
        decoder.idle(decoder.last + 1)
        decoder.flush()
        emit.assert_called_with("Hello!", True)
        recognizer.FinalResult.assert_called_once()

    @patch("translation.translate", return_value=[{"text": "Hello"}])
    def test_translate_final_only(self, translate):
        with ThreadPoolExecutor(1) as pool, redirect_stdout(io.StringIO()) as out:
            console = Console({"mic": "ru", "system": "en"}, "en", pool)
            console.emit("mic", "при", False)
            console.emit("system", "test", True)
            console.emit("mic", "привет", True)
            pool.submit(lambda: None).result()
            console.poll()
            self.assertFalse(console.pending)
        translate.assert_called_once()
        self.assertIn("[mic → en] Hello", out.getvalue())

    @unittest.skipUnless(Path("samples/ru.mp4").exists() and Path("models/vosk").exists(),
                         "Requires installed models and local fixtures")
    def test_two_languages(self):
        recordings = {}
        for source, lang in [("mic", "ru"), ("system", "en")]:
            raw = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error",
                "-i", f"samples/{lang}.mp4", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
            recordings[source] = np.frombuffer(raw, dtype="<i2")

        def simulate(audio, inputs, seconds, consume, tick):
            for i in range(0, max(map(len, recordings.values())), 800):
                for key, data in recordings.items():
                    if i < len(data):
                        consume(key, data[i:i+800])
                tick(0)

        args = Namespace(mic_language="ru", system_language="en", target="off",
                         source="both", seconds=0)
        inputs = [Input(dict(isLoopbackDevice=loop, maxInputChannels=1, defaultSampleRate=16000))
                  for loop in (False, True)]
        with patch("live.capture", simulate), redirect_stdout(io.StringIO()) as out:
            run(None, inputs, args)
        lines = out.getvalue()
        self.assertGreaterEqual(lines.count("[mic · ru]"), 2, lines)
        self.assertGreaterEqual(lines.count("[system · en]"), 2, lines)
        self.assertIn("сегодня", lines)
        self.assertIn("river", lines)

    @unittest.skipUnless(Path("models/vosk").exists(), "Requires installed models")
    def test_silence(self):
        emit = Mock()
        decoder = Decoder(vosk_decoder("en"), emit)
        for _ in range(60):
            decoder.feed(bytes(1600))
        decoder.flush()
        emit.assert_not_called()
