"""Shared profile policy for the CLI and desktop."""
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
import sys

from .options import ComputeDevice, SpeechModel


class ProfileType(StrEnum):
    MANUAL = "manual"
    ECO = "eco"
    BALANCED = "balanced"
    QUALITY = "quality"


@dataclass(frozen=True)
class Profile:
    title: str
    model: SpeechModel
    beam: int
    threads: int
    allow_gpu: bool


PROFILES: dict[ProfileType, Profile] = {
    ProfileType.ECO: Profile("Экономичный", SpeechModel.WHISPER_SMALL, 1, 4, False),
    ProfileType.BALANCED: Profile("Сбалансированный", SpeechModel.WHISPER_SMALL, 3, 0, True),
    ProfileType.QUALITY: Profile("Качество", SpeechModel.WHISPER_LARGE_V3, 5, 0, True),
}


@lru_cache(maxsize=1)
def cuda_available():
    if not (Path(sys.prefix) / "Lib/site-packages/nvidia/cublas").is_dir():
        return False
    try:
        import ctranslate2
        return (ctranslate2.get_cuda_device_count() > 0 and
                "float16" in ctranslate2.get_supported_compute_types(ComputeDevice.CUDA.value))
    except (ImportError, OSError, RuntimeError):
        return False


def resolve(settings):
    profile = settings.get("profile", ProfileType.MANUAL)
    if profile == ProfileType.MANUAL:
        return dict(settings)
    preset = PROFILES[profile]
    device = ComputeDevice.CUDA if preset.allow_gpu and cuda_available() else ComputeDevice.CPU
    return dict(settings, model=preset.model.value, device=device.value)


def decoder_options(settings):
    profile = PROFILES.get(settings.get("profile"))
    if profile is None:
        return 5, 0
    return profile.beam, profile.threads
