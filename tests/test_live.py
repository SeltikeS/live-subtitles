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
from live_models import stream_factory_for
from recognition import VoskStream as Decoder, vosk_decoder


class ModelTests(unittest.TestCase):
    def test_russian_only(self):
        with self.assertRaisesRegex(ValueError, "русский"):
            stream_factory_for("gigaam", ["ru", "en"], None)

    @patch("live_models.LiveWhisper")
    def test_shared_whisper_independent_channels(self, model):
        model.return_value.recognize.side_effect = lambda samples, lang: lang + "!"
        with ThreadPoolExecutor(1) as pool:
            make = stream_factory_for("large-v3", ["ru", "en"], pool)
            mic, system = Mock(), Mock()
            streams = [make("ru", mic), make("en", system)]
            for stream in streams:
                stream.detect = lambda data, options: [dict(start=0, end=len(data))]
                stream.feed(bytes(16000))
            for stream in streams:
                stream.flush()
                stream.flush()
        model.assert_called_once_with("large-v3")
        mic.assert_called_once_with("ru!", True)
        system.assert_called_once_with("en!", True)

    @patch("live_models.GigaAM")
    def test_loopback_idle_and_silence(self, model):
        model.return_value.recognize.return_value = "Привет, мир!"
        with ThreadPoolExecutor(1) as pool:
            emit = Mock()
            stream = stream_factory_for("gigaam", ["ru"], pool)("ru", emit)
            for _ in range(150):
                stream.feed(bytes(1600))
            stream.flush()
            model.return_value.recognize.assert_not_called()
            stream.detect = lambda data, options: [dict(start=0, end=len(data))]
            stream.feed(bytes(16000))
            stream.idle(stream.last + 1)
            stream.flush()
            emit.assert_called_once_with("Привет, мир!", True)


class DecoderTests(unittest.TestCase):
    def test_partial_and_final(self):
        recognizer = Mock()
        recognizer.AcceptWaveform.side_effect = [False, False, True]
        recognizer.PartialResult.return_value = json.dumps({"partial": "one"})
        recognizer.Result.return_value = json.dumps({"text": "one two"})
        events = []
        decoder = Decoder(recognizer, lambda *event: events.append(event))
        for _ in range(3):
            decoder.feed(bytes(1600))
        decoder.flush()
        self.assertEqual(events, [("one", False), ("one two", True)])
        recognizer.FinalResult.assert_not_called()

    def test_continuous_pcm_pause_separates_phrases(self):
        recognizer = Mock()
        recognizer.AcceptWaveform.return_value = False
        recognizer.PartialResult.side_effect = lambda: json.dumps({"partial": phrase})
        recognizer.FinalResult.side_effect = lambda: json.dumps({"text": phrase})
        events = []
        decoder = Decoder(recognizer, lambda *event: events.append(event))
        for phrase in ("one", "two"):
            for level in [1800] * 8 + [20] * 4 + [1400] * 6 + [20] * 8:
                decoder.feed(np.full(800, level, dtype="<i2").tobytes())
        self.assertEqual(events, [("one", False), ("one", True),
                                  ("two", False), ("two", True)])

    def test_short_pause_after_five_words(self):
        recognizer = Mock()
        recognizer.AcceptWaveform.return_value = False
        recognizer.PartialResult.return_value = '{"partial":"one two three four five"}'
        recognizer.FinalResult.return_value = '{"text":"one two three four five"}'
        emit = Mock()
        decoder = Decoder(recognizer, emit)
        for level in [1800] * 8 + [20] * 3:
            decoder.feed(np.full(800, level, dtype="<i2").tobytes())
        emit.assert_called_with("one two three four five", True)

    def test_uninterrupted_speech_keeps_words_across_segments(self):
        recognizer = Mock()
        recognizer.AcceptWaveform.return_value = False
        events = []
        decoder = Decoder(recognizer, lambda text, final: events.append((text, final)))
        words = [str(n) for n in range(41)]
        for n in range(1, len(words) + 1):
            recognizer.PartialResult.return_value = json.dumps({"partial": " ".join(words[:n])})
            decoder.feed(np.full(800, 1800, dtype="<i2").tobytes())
        recognizer.FinalResult.assert_not_called()
        self.assertGreaterEqual(sum(final for _, final in events), 2)
        recognizer.FinalResult.return_value = json.dumps({"text": " ".join(words)})
        decoder.flush()
        self.assertEqual(" ".join(s for s, final in events if final).split(), words)

    def test_loopback_pause(self):
        recognizer = Mock()
        recognizer.AcceptWaveform.return_value = False
        recognizer.PartialResult.return_value = '{"partial":"Hello"}'
        recognizer.FinalResult.return_value = '{"text":"Hello!"}'
        emit = Mock()
        decoder = Decoder(recognizer, emit)
        decoder.feed(bytes(1600))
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
