"""Types shared by model adapters, independent of Qt and capture."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterable, Protocol

import numpy as np


@dataclass(frozen=True)
class Word:
    start: float
    end: float
    text: str
    language: str


class FileRecognizer(ABC):
    @abstractmethod
    def words(self, audio: np.ndarray, language: str | None) -> Iterable[Word]:
        """Times are relative to the beginning of the audio window."""

    def raw_text(self, audio, language):
        return "".join(word.text for word in self.words(audio, language)).strip()


class StreamRecognizer(Protocol):
    def feed(self, pcm: bytes) -> None: ...
    def idle(self, now: float) -> None: ...
    def flush(self) -> None: ...


@dataclass(frozen=True)
class DetectedSpeech:
    text: str
    language: str


class PhraseRecognizer(Protocol):
    def recognize(self, audio: np.ndarray, language: str) -> str | DetectedSpeech: ...
