"""Bind one shared model to independent per-source decoders."""
from dataclasses import dataclass
from typing import Callable

import numpy as np

from speech.contracts import PhraseRecognizer
from speech.gigaam import GigaAM
from speech.options import SpeechModel
from speech.punctuation import Punctuation
from speech.runtime import configure_live_runtime
from speech.vosk import VoskStream
from speech.whisper import LiveWhisper
from .phrases import PhraseStream

configure_live_runtime()


@dataclass(frozen=True)
class PhraseModel:
    title: str
    load: Callable[[], PhraseRecognizer]
    languages: tuple[str, ...]


WHISPER_LANGUAGES = ("ru", "en", "auto")
PHRASE_MODELS: dict[SpeechModel, PhraseModel] = {
    SpeechModel.WHISPER_SMALL: PhraseModel("Whisper small · RU / EN / Авто", lambda: LiveWhisper(SpeechModel.WHISPER_SMALL.value), WHISPER_LANGUAGES),
    SpeechModel.WHISPER_LARGE_V3: PhraseModel("Whisper large-v3 · RU / EN / Авто", lambda: LiveWhisper(SpeechModel.WHISPER_LARGE_V3.value), WHISPER_LANGUAGES),
    SpeechModel.GIGAAM: PhraseModel("Сбер GigaAM v3 E2E · RU · CPU", lambda: GigaAM(cuda=False), ("ru",)),
    SpeechModel.GIGAAM_CUDA: PhraseModel("Сбер GigaAM v3 E2E · RU · NVIDIA CUDA", lambda: GigaAM(cuda=True), ("ru",)),
}
LIVE_MODELS = {SpeechModel.VOSK.value: "Vosk · RU / EN · по словам", **{model.value: spec.title for model, spec in PHRASE_MODELS.items()}}


def supports_auto(key):
    return key in PHRASE_MODELS and "auto" in PHRASE_MODELS[key].languages


def vosk_factory():
    if not Punctuation.installed():
        return VoskStream.create
    punctuation = Punctuation()

    def create(language, emit):
        def caption(text, final):
            emit(punctuation.restore(text) if final and text else text, final)
        return VoskStream.create(language, caption)
    return create


def stream_factory_for(key, languages, pool, *, warmup=False):
    languages = tuple(languages)
    if key not in LIVE_MODELS:
        raise ValueError("Неизвестная модель эфира.")
    if "auto" in languages and not supports_auto(key):
        raise ValueError("Автоопределение языка доступно только для Whisper.")
    if key == SpeechModel.VOSK:
        return vosk_factory()
    spec = PHRASE_MODELS[key]
    if any(lang not in spec.languages for lang in languages):
        raise ValueError(f"{spec.title}. Выберите русский для всех активных каналов.")
    model = spec.load()
    if warmup:
        # Initialize inference libraries on the same thread that will decode speech.
        # Discard the result before opening any audio devices.
        pool.submit(model.recognize, np.zeros(19200, dtype=np.float32), "ru").result()
    return lambda language, emit: PhraseStream(model, pool, language, emit)
