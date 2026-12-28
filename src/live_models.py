"""Local live models. Share one inference engine between independent channels."""
from collections import deque
from pathlib import Path
import time
import os
import sys

import numpy as np

from profiles import cuda_available
from recognition import VoskStream, Whisper

# Choose the optional runtime before faster-whisper imports ONNX for VAD.
GPU_LIB = Path(".runtime/giga-cuda").resolve()
if (GPU_LIB / "onnxruntime/capi/onnxruntime_providers_cuda.dll").is_file():
    sys.path.insert(0, str(GPU_LIB))

LIVE_MODELS = {
    "vosk": "Vosk · RU / EN · по словам",
    "small": "Whisper small · RU / EN · по фразам",
    "large-v3": "Whisper large-v3 · RU / EN · по фразам",
    "gigaam": "Сбер GigaAM v3 E2E · RU · CPU",
    "gigaam-cuda": "Сбер GigaAM v3 E2E · RU · NVIDIA CUDA",
}


class GigaAM:
    def __init__(self, cuda=False):
        folder = Path("models/gigaam")
        filename = "v3_e2e_ctc.onnx" if cuda else "v3_e2e_ctc.int8.onnx"
        if not (folder / filename).is_file():
            raise ValueError(f"Загрузите GigaAM {'CUDA' if cuda else 'CPU'} на вкладке «Модели».")
        if cuda:
            roots = (GPU_LIB, Path(sys.prefix) / "Lib/site-packages")
            bins = [str(p) for root in roots for p in (root / "nvidia").glob("*/bin")]
            paths = os.environ["PATH"].split(os.pathsep)
            os.environ["PATH"] = os.pathsep.join(dict.fromkeys(bins + paths))
        try:
            import onnx_asr
        except ImportError as error:
            raise ValueError("Для GigaAM обновите зависимости через install.cmd.") from error
        import onnxruntime as rt
        provider = "CUDAExecutionProvider" if cuda else "CPUExecutionProvider"
        if provider not in rt.get_available_providers():
            raise RuntimeError("Установите GigaAM CUDA в «Модели» и перезапустите программу.")
        options = rt.SessionOptions()
        options.log_severity_level = 3
        self.backend = onnx_asr.load_model("gigaam-v3-e2e-ctc", path=folder,
            quantization=None if cuda else "int8", providers=[provider], sess_options=options)
        if cuda:
            session = self.backend.asr._model
            if provider not in session.get_providers():
                raise RuntimeError("CUDA не запустилась. Проверьте драйвер NVIDIA или выберите GigaAM CPU.")
            session.disable_fallback()

    def recognize(self, audio, language):
        return self.backend.recognize(audio).strip()


class LiveWhisper(Whisper):
    def __init__(self, size):
        if not (Path("models") / size / "model.bin").is_file():
            raise ValueError(f"Загрузите Whisper {size} на вкладке «Модели».")
        super().__init__(dict(model=size, device="cuda" if cuda_available() else "cpu",
                              profile="eco"))

    def recognize(self, audio, language):
        segments, _ = self.backend.transcribe(audio, language=language, beam_size=self.beam,
            condition_on_previous_text=False, without_timestamps=True)
        return " ".join(s.text.strip() for s in segments).strip()


class PhraseStream:
    """Detect pauses locally. Run inference outside the capture loop."""
    def __init__(self, model, pool, language, emit):
        from faster_whisper.vad import get_speech_timestamps, VadOptions
        self.detect = get_speech_timestamps
        self.options = VadOptions(min_speech_duration_ms=140, min_silence_duration_ms=500,
                                  speech_pad_ms=100)
        self.model, self.pool, self.language, self.emit = model, pool, language, emit
        self.buffer = bytearray()
        self.pending = deque()
        self.last = None
        self.unchecked = 0

    def feed(self, pcm):
        self.last = time.monotonic()
        self.buffer.extend(pcm)
        self.unchecked += len(pcm)
        if self.unchecked >= 9600:  # 300 ms of mono PCM16 at 16 kHz
            self.segment(False)

    def segment(self, finish):
        self.unchecked = 0
        if not self.buffer:
            return
        audio = np.frombuffer(bytes(self.buffer), dtype="<i2").astype(np.float32) / 32768
        spans = self.detect(audio, self.options)
        consumed = 0
        for span in spans:
            start, end = span["start"], span["end"]
            if not finish and end >= len(audio) and end - start < 96000:
                consumed = start
                break
            self.poll()
            if len(self.pending) >= 6:
                raise RuntimeError("Распознавание отстаёт от эфира. Выберите более быструю модель.")
            self.pending.append(self.pool.submit(self.model.recognize, audio[start:end].copy(), self.language))
            consumed = end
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
            if text:
                self.emit(text, True)

    def idle(self, now):
        if self.last is not None and now - self.last >= .45:
            self.segment(True)
            self.last = None
        self.poll()

    def flush(self):
        self.segment(True)
        self.poll(wait=True)


def stream_factory_for(key, languages, pool):
    if key == "vosk":
        return VoskStream.create
    if key in ("gigaam", "gigaam-cuda"):
        if any(lang != "ru" for lang in languages):
            raise ValueError("GigaAM v3 поддерживает только русский. Выберите русский для всех активных каналов.")
        model = GigaAM(cuda=key == "gigaam-cuda")
    elif key in ("small", "large-v3"):
        model = LiveWhisper(key)
    else:
        raise ValueError("Неизвестная модель эфира.")
    return lambda language, emit: PhraseStream(model, pool, language, emit)
