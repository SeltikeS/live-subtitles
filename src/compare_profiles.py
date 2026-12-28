"""Run one isolated benchmark per configuration, using local fixtures."""
from pathlib import Path
import json
import subprocess as sp
import sys
import tempfile
import threading
import time

from benchmark import gpu_memory, wer
from speech.options import ComputeDevice, SpeechModel
from speech.profiles import PROFILES, ProfileType


def measure(flags):
    root = Path(__file__).resolve().parents[1]
    samples = root / "samples"
    paths = [samples / f"{name}.mp4" for name in ("ru", "en", "silence")]
    cmd = [sys.executable, "-X", "utf8", str(root / "src/transcribe.py"),
           "--formats", "json", "--language", "auto", "--target", "off",
           "--track", "1", *flags, *paths]
    readings = []
    stop = threading.Event()

    def record():
        try:
            while not stop.is_set():
                readings.append(gpu_memory())
                stop.wait(.15)
        except (OSError, sp.CalledProcessError, ValueError):
            return

    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        # Keep models local and direct only the exports into the temporary folder.
        cmd[4:4] = ["--output-dir", str(work)]
        monitor = threading.Thread(target=record)
        monitor.start()
        started = time.monotonic()
        try:
            sp.run(cmd, cwd=root, check=True, stdout=sp.DEVNULL)
            seconds = time.monotonic() - started
        finally:
            stop.set()
            monitor.join()
        score = {}
        for path in paths:
            output = work / path.stem / (path.stem + ".json")
            data = json.loads(output.read_text(encoding="utf-8"))
            text = " ".join(c["text"] for c in data["cues"])
            if path.stem == "silence":
                score["silence_cues"] = len(data["cues"])
            else:
                score[path.stem] = wer(path.with_suffix(".txt").read_text(encoding="utf-8-sig"), text)
    return dict(flags=flags, seconds=round(seconds, 2),
                gpu_delta_mib=max(readings)-readings[0] if readings else None, **score)


if __name__ == "__main__":
    for name in sys.argv[1:] or [profile.value for profile in PROFILES]:
        if name == ProfileType.MANUAL:
            flags = ["--model", SpeechModel.WHISPER_SMALL.value, "--device", ComputeDevice.CUDA.value]
        else:
            flags = ["--profile", name]
        print(json.dumps(measure(flags)), flush=True)
