"""Identifiers shared by speech recognition settings and model registries."""
from enum import StrEnum


class SpeechModel(StrEnum):
    VOSK = "vosk"
    WHISPER_SMALL = "small"
    WHISPER_LARGE_V3 = "large-v3"
    GIGAAM = "gigaam"
    GIGAAM_CUDA = "gigaam-cuda"


class ComputeDevice(StrEnum):
    CPU = "cpu"
    CUDA = "cuda"
