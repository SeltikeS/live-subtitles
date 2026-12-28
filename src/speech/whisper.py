"""A shared local backend with separate file and real-time decoding policies."""
import os
from pathlib import Path
import sys

from .contracts import DetectedSpeech, FileRecognizer, Word
from .options import ComputeDevice
from .profiles import cuda_available, decoder_options
from .runtime import configure_cuda


class WhisperBackend:
    def __init__(self, size, device, beam, threads):
        path = Path("models") / size
        if not (path / "model.bin").is_file():
            raise ValueError(f"Загрузите Whisper {size} на вкладке «Модели».")
        configure_cuda()
        os.environ["HF_HUB_OFFLINE"] = "1"
        from faster_whisper import WhisperModel

        print(f"Whisper {size} / {device}", file=sys.stderr)
        self.beam = beam
        self.backend = WhisperModel(str(path), device=device, local_files_only=True,
                                    cpu_threads=threads,
                                    compute_type="float16" if device == ComputeDevice.CUDA else "int8")


class Whisper(WhisperBackend, FileRecognizer):
    def __init__(self, settings):
        super().__init__(settings["model"], settings["device"], *decoder_options(settings))

    def words(self, audio, language):
        if not audio.any():
            return
        segments, info = self.backend.transcribe(
            audio, language=language, beam_size=self.beam, word_timestamps=True, condition_on_previous_text=False,
            vad_filter=True, vad_parameters=dict(min_speech_duration_ms=120, min_silence_duration_ms=550, speech_pad_ms=180))
        for segment in segments:
            for word in segment.words or []:
                yield Word(word.start, word.end, word.word, info.language)

    def raw_text(self, audio, language):
        segments, _ = self.backend.transcribe(audio, language=language, beam_size=5)
        return " ".join(s.text.strip() for s in segments)


class LiveWhisper(WhisperBackend):
    def __init__(self, size):
        device = ComputeDevice.CUDA if cuda_available() else ComputeDevice.CPU
        super().__init__(size, device.value, beam=1, threads=4)

    def recognize(self, audio, language):
        auto = language == "auto"
        segments, info = self.backend.transcribe(audio, language=None if auto else language,
            beam_size=self.beam, condition_on_previous_text=False, without_timestamps=True)
        text = " ".join(s.text.strip() for s in segments).strip()
        return DetectedSpeech(text, info.language) if auto and text else text
