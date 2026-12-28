"""Persistent file-processing preferences and available file decoders."""
import json
from pathlib import Path
import sys

from captions.subtitles import FORMATS
from speech.options import ComputeDevice, SpeechModel
from speech.profiles import ProfileType
from speech.vosk import VoskFile
from speech.whisper import Whisper

FILE_MODELS = {
    SpeechModel.WHISPER_SMALL: Whisper,
    SpeechModel.WHISPER_LARGE_V3: Whisper,
    SpeechModel.VOSK: VoskFile,
}
CONFIG = Path(".runtime/settings.json")
DEFAULTS = dict(profile=ProfileType.MANUAL.value, model=SpeechModel.WHISPER_SMALL.value,
                device=ComputeDevice.CPU.value, language="auto", track=1,
                formats=list(FORMATS), width=42, target="off", bilingual="yes")


def save(settings):
    CONFIG.parent.mkdir(exist_ok=True)
    temp = CONFIG.with_suffix(".tmp")
    temp.write_text(json.dumps({key: settings[key] for key in DEFAULTS}, indent=2), encoding="utf-8")
    temp.replace(CONFIG)


def preferences():
    settings = DEFAULTS.copy()
    if CONFIG.exists():
        settings.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    elif (Path(sys.prefix) / "Lib/site-packages/nvidia/cublas").exists():
        settings["device"] = ComputeDevice.CUDA.value
    return settings
