"""Shared profile policy for the CLI and desktop."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import sys


@dataclass(frozen=True)
class Profile:
    title: str
    model: str
    beam: int
    threads: int
    allow_gpu: bool


PROFILES = {
    "eco": Profile("Экономичный", "small", 1, 4, False),
    "balanced": Profile("Сбалансированный", "small", 3, 0, True),
    "quality": Profile("Качество", "large-v3", 5, 0, True),
}


@lru_cache(maxsize=1)
def cuda_available():
    if not (Path(sys.prefix) / "Lib/site-packages/nvidia/cublas").is_dir():
        return False
    try:
        import ctranslate2
        return (ctranslate2.get_cuda_device_count() > 0 and
                "float16" in ctranslate2.get_supported_compute_types("cuda"))
    except (ImportError, OSError, RuntimeError):
        return False


def resolve(settings):
    profile = settings.get("profile", "manual")
    if profile == "manual":
        return dict(settings)
    preset = PROFILES[profile]
    device = "cuda" if preset.allow_gpu and cuda_available() else "cpu"
    return dict(settings, model=preset.model, device=device)


def decoder_options(settings):
    profile = PROFILES.get(settings.get("profile"))
    if profile is None:
        return 5, 0
    return profile.beam, profile.threads
