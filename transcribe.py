"""Offline desktop entry point for Faster Whisper."""
import json
from datetime import datetime
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import imageio_ffmpeg
from benchmark import recognize


def choose_file():
    script = """
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    if ($dialog.ShowDialog() -eq 'OK') { Write-Output $dialog.FileName }
    """
    return subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-STA", "-Command", script],
        encoding="utf-8-sig",
    ).strip()


def main():
    config = Path(".runtime/settings.json")
    check = sys.argv[1:2] == ["--check"]
    if check:
        size, device = sys.argv[2:]
        source = ["-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "1"]
    else:
        if config.exists():
            settings = json.loads(config.read_text(encoding="utf-8"))
            size, device = settings["model"], settings["device"]
        else:
            size, device = "small", "cpu"
        name = (sys.argv[1] if len(sys.argv) > 1 else "") or choose_file()
        if not name:
            return
        video = Path(name)
        source = ["-i", str(video), "-map", "0:a:0"]

    print(f"Whisper {size} / {device}", flush=True)
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as folder:
        wav = Path(folder) / "audio.wav"
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
                        *source, "-ar", "16000", "-ac", "1", wav], check=True)
        text = recognize("faster", size, wav, "auto", device=device)
    if check:
        config.write_text(json.dumps(dict(model=size, device=device)), encoding="utf-8")
        return
    folder = Path("results")
    folder.mkdir(exist_ok=True)
    output = folder / f"{video.stem}-{datetime.now():%Y%m%d-%H%M%S-%f}.txt"
    output.write_text(text + "\n", encoding="utf-8")
    print(text or "Речь не обнаружена.")
    print(f"Время: {time.perf_counter() - start:.2f} с. Файл: {output.resolve()}")


if __name__ == "__main__":
    main()
