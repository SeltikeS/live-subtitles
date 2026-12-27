"""Local GPU benchmark. Run from the project root."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import threading
import time
import wave

import imageio_ffmpeg


def wer(reference, actual):
    def words(text):
        return re.findall(r"\w+", text.casefold().replace("ё", "е"))

    expected, received = words(reference), words(actual)
    if not expected:
        return None
    row = list(range(len(received) + 1))
    for i, a in enumerate(expected, 1):
        previous, row = row, [i]
        for j, b in enumerate(received, 1):
            row.append(min(row[-1] + 1, previous[j] + 1,
                           previous[j - 1] + (a != b)))
    return round(row[-1] / len(expected), 4)


def gpu_memory():
    return int(sp.check_output(["nvidia-smi", "-i", "0", "--query-gpu=memory.used",
                                "--format=csv,noheader,nounits"]))


def recognize(engine, size, wav, language, device="cuda"):
    if engine == "cpp":
        cli = next(Path(".tools").rglob("whisper-cli.exe"))
        result = sp.run([cli, "-m", f"models/ggml-{size}.bin", "-f", wav,
                         "-l", language, "-bs", "5", "-otxt", "-of", wav.with_suffix("")],
                        capture_output=True, check=True)
        log = result.stderr.decode(errors="replace")
        print(log, file=sys.stderr)
        if not re.search(r"using CUDA|CUDA0 total size", log, re.I):
            raise RuntimeError("CUDA backend not confirmed")
        return wav.with_suffix(".txt").read_text(encoding="utf-8").strip()

    bins = list((Path(sys.prefix) / "Lib/site-packages/nvidia").glob("*/bin"))
    os.environ["PATH"] = os.pathsep.join([*map(str, bins), os.environ["PATH"]])
    os.environ["HF_HUB_OFFLINE"] = "1"
    from faster_whisper import WhisperModel

    model = WhisperModel(str(Path("models") / size), device=device,
                         compute_type="float16" if device == "cuda" else "int8", local_files_only=True)
    import numpy as np
    with wave.open(str(wav)) as stream:
        pcm = stream.readframes(stream.getnframes())
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
    segments, _ = model.transcribe(audio, language=None if language == "auto" else language, beam_size=5)
    return " ".join(s.text.strip() for s in segments)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("lang")
    parser.add_argument("engine", choices=["cpp", "faster"])
    parser.add_argument("size", choices=["small", "large-v3"])
    parser.add_argument("--reference", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "audio.wav"
        sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
                "-i", args.video, "-map", "0:a:0", "-ar", "16000", "-ac", "1", wav],
               check=True)
        with wave.open(str(wav)) as stream:
            duration = stream.getnframes() / stream.getframerate()
        readings = [gpu_memory()]
        stop = threading.Event()

        def sample():
            while not stop.wait(0.1):
                readings.append(gpu_memory())

        monitor = threading.Thread(target=sample)
        monitor.start()
        start = time.perf_counter()
        try:
            text = recognize(args.engine, args.size, wav, args.lang)
            seconds = time.perf_counter() - start
        finally:
            stop.set()
            monitor.join()
        score = None
        if args.reference:
            score = wer(args.reference.read_text(encoding="utf-8-sig"), text)
        print(json.dumps(dict(video=args.video.name, engine=args.engine, size=args.size,
                              duration=round(duration, 2), seconds=round(seconds, 3),
                              baseline_mib=readings[0], peak_mib=max(readings),
                              wer=score, text=text)))


if __name__ == "__main__":
    main()
