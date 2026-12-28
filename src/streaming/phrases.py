"""Incremental VAD and draft/final scheduling for any phrase recognizer."""
from collections import deque
import time

import numpy as np

from speech.contracts import PhraseRecognizer


class PhraseStream:
    """Detect pauses locally. Run inference outside the capture loop."""
    def __init__(self, model: PhraseRecognizer, pool, language, emit):
        from faster_whisper.vad import get_speech_timestamps, VadOptions
        self.detect = get_speech_timestamps
        self.options = VadOptions(min_speech_duration_ms=140, min_silence_duration_ms=500,
                                  speech_pad_ms=100)
        self.model, self.pool, self.language, self.emit = model, pool, language, emit
        self.buffer = bytearray()
        self.pending = deque()
        self.draft_job = None
        self.draft_samples = 0
        self.preview = ""
        self.last = None
        self.unchecked = 0

    def feed(self, pcm):
        self.last = time.monotonic()
        self.buffer.extend(pcm)
        self.unchecked += len(pcm)
        if self.unchecked >= 9600:  # 300 ms of mono PCM16 at 16 kHz
            self.segment(False)

    def preview_audio(self, audio):
        # Never queue drafts behind another inference on this channel.
        if self.pending or self.draft_job is not None:
            return
        if len(audio) - self.draft_samples < 19200:
            return
        self.draft_samples = len(audio)
        self.draft_job = self.pool.submit(self.model.recognize, audio.copy(), self.language)

    def discard_draft(self):
        if self.draft_job is not None:
            self.draft_job.cancel()
            self.draft_job = None
        self.draft_samples = 0

    @staticmethod
    def quiet_boundary(audio):
        # Search the final 1.2 s for the quietest 80 ms, keeping the tail
        # for the next utterance instead of cutting through a loud syllable.
        frames = audio[76800:96000].reshape(-1, 320)
        energy = np.mean(frames ** 2, axis=1)
        window = np.convolve(energy, np.ones(4), mode="valid")
        return 76800 + (int(np.argmin(window)) + 2) * 320

    def segment(self, finish):
        self.unchecked = 0
        if not self.buffer:
            return
        audio = np.frombuffer(bytes(self.buffer), dtype="<i2").astype(np.float32) / 32768
        spans = self.detect(audio, self.options)
        consumed = 0
        for span in spans:
            start, end = span["start"], span["end"]
            if not finish and end >= len(audio):
                if end - start < 96000:
                    self.preview_audio(audio[start:end])
                    consumed = start
                    break
                end = start + self.quiet_boundary(audio[start:end])
            self.discard_draft()
            self.poll()
            if len(self.pending) >= 6:
                raise RuntimeError("Распознавание отстаёт от эфира. Выберите более быструю модель.")
            self.pending.append(self.pool.submit(self.model.recognize, audio[start:end].copy(), self.language))
            consumed = end
        if not spans:
            self.discard_draft()
            if self.preview and not self.pending:
                self.emit("", True)
                self.preview = ""
        if finish:
            self.buffer.clear()
        elif not spans:
            # Retain onset audio until the detector has enough speech.
            del self.buffer[:-16000]
        else:
            del self.buffer[:2 * consumed]

    def poll(self, wait=False):
        while self.pending and (wait or self.pending[0].done()):
            text = self.pending.popleft().result()
            if text or self.preview:
                self.emit(text, True)
            self.preview = ""
        if self.draft_job is not None and (wait or self.draft_job.done()):
            job, self.draft_job = self.draft_job, None
            text = job.result()
            if text and text != self.preview:
                self.emit(text, False)
                self.preview = text

    def idle(self, now):
        if self.last is not None and now - self.last >= .45:
            self.segment(True)
            self.last = None
        self.poll()

    def flush(self):
        self.segment(True)
        self.poll(wait=True)
