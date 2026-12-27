import json
from pathlib import Path
import subprocess
import sys
from datetime import datetime

root = Path(__file__).resolve().parent
video = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else root / "samples/speech.mov"
if not video.is_file():
    sys.exit(f"Файл не найден: {video}")
print(f"Распознаю {video.name} локально, Whisper small...", flush=True)
process = subprocess.run(
    [sys.executable, "benchmark.py", video.resolve(), "auto", "faster", "small"],
    cwd=root, stdout=subprocess.PIPE,
)
if process.returncode:
    sys.exit("Не удалось обработать файл. Проверьте звуковую дорожку и сообщение выше.")
data = json.loads(process.stdout)
folder = root / "results"
folder.mkdir(exist_ok=True)
output = folder / f"{video.stem}-{datetime.now():%Y%m%d-%H%M%S-%f}.txt"
output.write_text(data["text"] + "\n", encoding="utf-8")
print(data["text"] or "Речь не обнаружена.")
print(f"Время распознавания: {data['seconds']} с. Файл: {output}")
