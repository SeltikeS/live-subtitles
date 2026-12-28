"""Local CUDA libraries shared by Whisper and GigaAM."""
import os
from pathlib import Path
import sys

GPU_LIB = Path(".runtime/giga-cuda").resolve()


def configure_live_runtime():
    """Choose the optional runtime before faster-whisper imports ONNX for VAD."""
    provider = GPU_LIB / "onnxruntime/capi/onnxruntime_providers_cuda.dll"
    if provider.is_file() and str(GPU_LIB) not in sys.path:
        sys.path.insert(0, str(GPU_LIB))


def configure_cuda():
    roots = (GPU_LIB, Path(sys.prefix) / "Lib/site-packages")
    bins = [str(p) for root in roots for p in (root / "nvidia").glob("*/bin")]
    paths = os.environ["PATH"].split(os.pathsep)
    os.environ["PATH"] = os.pathsep.join(dict.fromkeys(bins + paths))
