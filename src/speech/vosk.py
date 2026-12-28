"""Vosk adapters for files and for incremental PCM input."""
from functools import lru_cache
import json
from pathlib import Path
import time

import numpy as np

from .contracts import FileRecognizer, Word


VOSK_LANGUAGES = json.loads(Path("config/live-models.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=2)
def vosk_model(lang):
    import vosk
    vosk.SetLogLevel(-1)
    if lang not in VOSK_LANGUAGES:
        raise ValueError("Для Vosk выберите язык ru или en.")
    path = Path("models/vosk") / VOSK_LANGUAGES[lang]["name"]
    if not (path / "am/final.mdl").is_file():
        raise ValueError(f"Нет модели {lang}. Запустите install.cmd.")
    return vosk.Model(str(path))


def vosk_decoder(lang):
    import vosk
    return vosk.KaldiRecognizer(vosk_model(lang), 16000)


class VoskFile(FileRecognizer):
    def __init__(self, settings):
        self.lang = settings["language"]
        vosk_model(self.lang)

    def words(self, audio, language):
        decoder = vosk_decoder(self.lang)
        decoder.SetWords(True)
        pcm = np.clip(audio * 32768, -32768, 32767).astype("<i2")
        for start in range(0, len(pcm), 4000):
            if decoder.AcceptWaveform(pcm[start:start + 4000].tobytes()):
                yield from self.unpack(decoder.Result())
        yield from self.unpack(decoder.FinalResult())

    def unpack(self, result):
        for item in json.loads(result).get("result", []):
            yield Word(item["start"], item["end"], " " + item["word"], self.lang)


class VoskStream:
    @classmethod
    def create(cls, lang, emit):
        return cls(vosk_decoder(lang), emit)

    def __init__(self, recognizer, emit):
        self.rec = recognizer
        self.emit = emit
        self.partial = ""
        self.last = None
        self.committed = []
        self.peak = 0.0
        self.quiet_samples = 0

    def track_silence(self, pcm):
        # Capture supplies ~50 ms mono blocks. Measure audio time even when
        # WASAPI delivers queued blocks faster than real time.
        samples = np.frombuffer(pcm, dtype="<i2")
        if not samples.size:
            return
        rms = float(np.sqrt(np.mean(np.square(samples, dtype=np.float32))))
        self.peak = max(rms, self.peak * 0.98)
        threshold = min(220, self.peak * 0.06)
        if rms <= threshold:
            self.quiet_samples += samples.size
        else:
            self.quiet_samples = 0

    def remaining_words(self, text):
        # Vosk revises the whole hypothesis, even after a caption was sent.
        # Locate its last three committed words if an earlier edit shifted them.
        words = text.split()
        end = len(self.committed)
        if end and words[end-3:end] != self.committed[-3:]:
            for shift in (1, -1, 2, -2, 3, -3):
                pos = end + shift
                if words[pos-3:pos] == self.committed[-3:]:
                    end = pos
                    self.committed = words[:end]
                    break
        return words[end:]

    def feed(self, pcm):
        self.last = time.monotonic()
        if self.rec.AcceptWaveform(pcm):
            self.finish(self.rec.Result())
            return
        self.track_silence(pcm)
        text = json.loads(self.rec.PartialResult())["partial"]
        words = self.remaining_words(text)
        pause_ms = 150 if len(words) >= 5 else 400
        if text and self.quiet_samples >= 16 * pause_ms:
            self.flush()
            return

        # Keep the newest four words editable without resetting the audio decoder.
        while len(words) >= 18:
            self.emit(" ".join(words[:14]), True)
            self.committed.extend(words[:14])
            words = words[14:]
            self.partial = ""
        preview = " ".join(words)
        if preview != self.partial:
            self.partial = preview
            self.emit(preview, False)

    def finish(self, result):
        text = " ".join(self.remaining_words(json.loads(result)["text"]))
        if text or self.partial:
            self.emit(text, True)
        self.committed.clear()
        self.partial = ""
        self.last = None
        self.peak = 0.0
        self.quiet_samples = 0

    def flush(self):
        if self.last is not None:
            self.finish(self.rec.FinalResult())

    def idle(self, now):
        # WASAPI loopback may stop delivering samples when playback pauses.
        if self.last is not None and now - self.last > 0.85:
            self.flush()
