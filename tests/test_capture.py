import unittest
from unittest.mock import Mock, patch

import numpy as np

from streaming.capture import Input, capture, select


def device(loop=False, rate=48000, channels=2):
    return dict(index=2 if loop else 1, maxInputChannels=channels,
                defaultSampleRate=rate, isLoopbackDevice=loop)


class CaptureTests(unittest.TestCase):
    def test_device_roles(self):
        items = [device(), device(True)]
        self.assertEqual(select(items, "system", 2), items[1])
        with self.assertRaises(ValueError):
            select(items, "mic", 2)

    def test_conversion_and_isolation(self):
        for rate, channels in [(44100, 1), (48000, 2), (48000, 6)]:
            source = Input(device(rate=rate, channels=channels))
            data = np.full((rate // 20, channels), 5000, dtype=np.int16)
            for _ in range(20):
                source.callback(data.tobytes(), len(data), None, 0)
            samples = np.concatenate(list(source.drain()))
            self.assertTrue(15960 <= len(samples) <= 16000)
            self.assertEqual(samples.dtype, np.int16)
            self.assertLess(abs(samples.mean() - 5000), 5)
            self.assertFalse(list(Input(device(True)).drain()))

    def test_queue_bound(self):
        source = Input(device())
        for _ in range(25):
            source.callback(bytes(9600), 2400, None, 0)
        self.assertEqual(source.dropped, 5)
        self.assertEqual(source.queue.qsize(), 20)

    def test_cleanup_if_second_open_fails(self):
        audio, first = Mock(), Mock()
        audio.open.side_effect = [first, OSError("disconnected")]
        with self.assertRaises(OSError):
            capture(audio, [Input(device()), Input(device(True))], 1, Mock())
        first.close.assert_called_once()

    def test_dual_streams(self):
        audio = Mock()
        mic, system = Input(device()), Input(device(True, channels=6))
        for source, value in [(mic, 3000), (system, 500)]:
            source.callback(np.full((2400, source.channels), value, np.int16).tobytes(),
                            2400, None, 0)
        levels = {}
        with patch("streaming.capture.time.monotonic", side_effect=[0, 0, 0, 2]):
            capture(audio, [mic, system], 1,
                    lambda channel, samples: levels.update({channel: round(samples.mean())}))
        self.assertEqual(levels, {"mic": 3000, "system": 500})
