"""Local video transcription on Windows."""
import argparse
import json
from pathlib import Path
import subprocess as sp
import sys
import time

import av
import imageio_ffmpeg
import numpy as np
from profiles import PROFILES, resolve
from recognition import FILE_MODELS, FileRecognizer
from subtitles import FORMATS, captions, export

from translation import NLLB, read_cues, translate

CONFIG = Path(".runtime/settings.json")
RATE = 16000
DEFAULTS = dict(profile="manual", model="small", device="cpu", language="auto", track=1,
                formats=list(FORMATS), width=42, target="off", bilingual="yes")


def choose_files():
    script = """
    [Console]::OutputEncoding = [Text.Encoding]::UTF8
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.OpenFileDialog
    $dialog.Multiselect = $true
    if ($dialog.ShowDialog() -eq 'OK') { $dialog.FileNames }
    """
    return sp.check_output(["powershell.exe", "-NoProfile", "-STA", "-Command", script],
                           encoding="utf-8-sig").splitlines()


def save(settings):
    CONFIG.parent.mkdir(exist_ok=True)
    temp = CONFIG.with_suffix(".tmp")
    temp.write_text(json.dumps({key: settings[key] for key in DEFAULTS}, indent=2), encoding="utf-8")
    temp.replace(CONFIG)


def options():
    settings = preferences()
    return parse_options(settings)


def preferences():
    settings = DEFAULTS.copy()
    if CONFIG.exists():
        settings.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    elif (Path(sys.prefix) / "Lib/site-packages/nvidia/cublas").exists():
        settings["device"] = "cuda"
    return settings


def parse_options(settings):
    parser = argparse.ArgumentParser(description="Live Subtitles")
    parser.add_argument("videos", nargs="*", type=Path)
    parser.add_argument("--check", nargs=2, metavar=("MODEL", "DEVICE"))
    parser.add_argument("--profile", choices=["manual", *PROFILES])
    parser.add_argument("--pause-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--output-dir", type=Path, default=Path("results"))
    parser.add_argument("--model", choices=FILE_MODELS)
    parser.add_argument("--device", choices=["cpu", "cuda"])
    parser.add_argument("--language", help="auto, ru, en, ...")
    parser.add_argument("--target", choices=["off", "ru", "en"])
    parser.add_argument("--bilingual", choices=["yes", "no"])
    parser.add_argument("--translate", action="store_true")
    parser.add_argument("--track", type=int, help="Audio track number, starting at 1")
    parser.add_argument("--formats", help="srt,vtt,txt,json")
    parser.add_argument("--width", type=int, help="Characters per line (20-80)")
    parser.add_argument("--save", action="store_true", help="Save preferences")
    parser.add_argument("--settings", action="store_true")
    parser.add_argument("--list-tracks", action="store_true")
    args = parser.parse_args()
    if args.translate and args.target is None:
        default = settings["target"] if settings["target"] != "off" else "ru"
        args.target = input(f"Перевести на ru или en [{default}]: ").strip().lower() or default
    if args.settings:
        for key, label in [
            ("model", "Модель (small / large-v3 / vosk)"),
            ("device", "Устройство (cpu / cuda)"),
            ("language", "Язык (auto, ru, en или код языка)"),
            ("target", "Перевод (off / ru / en)"),
            ("bilingual", "Дополнительно создать двуязычные субтитры (yes / no)"),
            ("track", "Номер звуковой дорожки, начиная с 1"),
            ("formats", "Форматы через запятую (srt,vtt,txt,json)"),
            ("width", "Символов в строке (20–80)"),
        ]:
            current = settings[key]
            if key == "formats":
                current = ",".join(current)
            value = input(f"{label} [{current}]: ").strip().lower()
            if value:
                setattr(args, key, int(value) if key in ("track", "width") else value)
    if args.profile not in (None, "manual") and (args.model or args.device):
        parser.error("Use --profile or --model/--device")
    if args.check or args.settings or args.model or args.device:
        settings["profile"] = "manual"
    if args.check:
        settings.update(model=args.check[0], device=args.check[1])
    for key in DEFAULTS:
        value = getattr(args, key)
        if value is not None:
            settings[key] = [x.strip() for x in value.split(",")] if key == "formats" else value
    if settings["profile"] not in ("manual", *PROFILES):
        parser.error("Unknown performance profile")
    settings = resolve(settings)
    if settings["target"] not in ("ru", "en", "off") or settings["bilingual"] not in ("yes", "no"):
        parser.error("Use --target ru/en/off and --bilingual yes/no")
    if settings["track"] < 1 or not 20 <= settings["width"] <= 80:
        parser.error("track >= 1, width 20..80")
    if not settings["formats"] or not set(settings["formats"]) <= set(FORMATS):
        parser.error("Use --formats srt,vtt,txt,json")
    if settings["model"] not in FILE_MODELS or settings["device"] not in ("cpu", "cuda"):
        parser.error("Use small / large-v3 / vosk and cpu / cuda")
    if settings["language"] != "auto":
        from faster_whisper.tokenizer import _LANGUAGE_CODES
        if settings["language"] not in _LANGUAGE_CODES:
            parser.error("Unknown language code")
    args.output_dir = args.output_dir.resolve()
    return args, settings


def wait_for_live(marker):
    if not marker or not marker.exists():
        return 0
    start = time.monotonic()
    print("Пауза на время эфира…", flush=True)
    while marker.exists():
        time.sleep(0.2)
    print("Продолжаю обработку.", flush=True)
    return time.monotonic() - start


def windows(stream, seconds=60, context=2):
    # Each window owns a disjoint interval, with context for words at the edges.
    step, pad = seconds * RATE * 2, context * RATE * 2
    tail = b""
    start = 0
    data = stream.read(step + pad)
    while data:
        final = len(data) < step + pad
        end = start + (len(data) / (2 * RATE) if final else seconds)
        yield np.frombuffer(tail + data, dtype="<i2").astype(np.float32) / 32768, (
            start - len(tail) / (2 * RATE)), start, end, final
        if final:
            break
        tail = data[step - pad:step]
        data = data[step:] + stream.read(step)
        start += seconds


def words_for_window(model: FileRecognizer, audio, offset, left, right, language):
    for word in model.words(audio, language):
        a = round((offset + word.start) * 1000)
        b = round((offset + word.end) * 1000)
        if left * 1000 <= (a + b) / 2 < right * 1000 and word.text.strip():
            yield a, max(a + 1, b), word.text, word.language


def transcribe(video, model, settings, duration, translator=NLLB):
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", str(video),
               "-map", f"0:a:{settings['track'] - 1}", "-af", "aresample=async=1:first_pts=0",
               "-ar", str(RATE), "-ac", "1", "-f", "s16le", "pipe:1"]
    words = []
    language = None if settings["language"] == "auto" else settings["language"]
    started = time.monotonic()
    with sp.Popen(command, stdout=sp.PIPE) as proc:
        try:
            end = 0
            for audio, offset, left, end, final in windows(proc.stdout):
                started += wait_for_live(settings.get("_pause"))
                for a, b, text, detected in words_for_window(model, audio, offset, left, end, language):
                    language = detected
                    if words and a < words[-1][1] and text.strip() == words[-1][2].strip():
                        continue
                    words.append((a, b, text))
                elapsed = time.monotonic() - started
                if final:
                    duration = end
                eta = max(0, duration - end) * elapsed / end
                progress = f"{min(100, end / duration * 100):.0f}% · осталось ~{eta:.0f} с" if duration else ""
                print(f"Обработано {end:.1f} с {progress}", flush=True)
            if proc.wait() or not end:
                raise ValueError("Не удалось прочитать звуковую дорожку")
        finally:
            if proc.poll() is None:
                proc.kill()
    cues = captions(words, settings["width"])
    metadata = dict(source=video.name, track=settings["track"], language=language,
                    model=settings["model"], profile=settings.get("profile", "manual"), duration_ms=round(end * 1000))
    write_results(video, cues, metadata, settings, translator)


def write_results(video, cues, metadata, settings, translator=NLLB):
    language, target = metadata["language"], settings["target"]
    variants = []
    if target != "off" and language != target and cues:
        try:
            translated = translate(cues, language, target, settings["width"], model_class=translator,
                                   checkpoint=lambda: wait_for_live(settings.get("_pause")))
        except (RuntimeError, ValueError, OSError):
            original = export(settings.get("_output", Path("results")), video, cues, settings["formats"], metadata)
            print(f"Оригинал сохранён: {original.resolve()}")
            raise
        info = dict(metadata, language=target, source_language=language,
                    translator=translator.name)
        variants.append((f".{target}", translated, info))
        if settings["bilingual"] == "yes":
            dual = [{**a, "text": a["text"] + "\n" + b["text"]}
                    for a, b in zip(cues, translated, strict=True)]
            variants.append((f".{language}-{target}", dual, dict(info, bilingual=True)))
    elif target == language:
        print("Языки совпадают. Сохраняю только оригинал.")
    folder = export(settings.get("_output", Path("results")), video, cues, settings["formats"], metadata, variants)
    print(f"{len(cues)} реплик · {language or 'речь не обнаружена'} · {folder.resolve()}")


def main():
    args, settings = options()
    return process(args, settings, FILE_MODELS[settings["model"]])


def process(args, settings, model_class, translator=NLLB):
    if hasattr(args, "output_dir"):
        settings = dict(settings, _output=args.output_dir, _pause=args.pause_file)
    if args.check or args.settings:
        model = model_class(settings)
        if args.check:
            model.raw_text(np.zeros(RATE, dtype=np.float32), "en")
        imageio_ffmpeg.get_ffmpeg_exe()
        if args.settings or not CONFIG.exists():
            save(settings)
            print("Настройки сохранены.")
        return 0
    videos = args.videos or list(map(Path, choose_files()))
    model = None
    failed = False
    for i, video in enumerate(videos, 1):
        try:
            wait_for_live(settings.get("_pause"))
            print(f"[{i}/{len(videos)}] {video.name}", flush=True)
            if video.suffix.lower() in (".srt", ".vtt", ".json"):
                cues, detected = read_cues(video)
                if settings["target"] == "off":
                    raise ValueError("Для перевода укажите --target ru или --target en.")
                source = settings["language"]
                if source == "auto":
                    source = detected
                if not source and cues and args.translate:
                    source = input("Исходный язык (ru, en, ja и т. д.): ").strip().lower()
                if cues and not source:
                    raise ValueError("Укажите исходный язык, например --language en.")
                write_results(video, cues, dict(source=video.name, language=source), settings, translator)
                if args.save:
                    save(settings)
                continue
            with av.open(str(video)) as container:
                tracks = container.streams.audio
                if not tracks:
                    raise ValueError("В файле нет аудиодорожек")
                for n, s in enumerate(tracks, 1):
                    print(n, s.codec_context.name, s.metadata.get("language", ""), s.metadata.get("title", ""))
                duration = (container.duration or 0) / av.time_base
                if args.list_tracks:
                    continue
                if settings["track"] > len(tracks):
                    raise ValueError("Нет такой дорожки. Укажите --track N")
                selected = tracks[settings["track"] - 1]
                if selected.duration:
                    duration = float((selected.duration + (selected.start_time or 0)) * selected.time_base)
                    duration -= (container.start_time or 0) / av.time_base
            if model is None:
                model = model_class(settings)
            transcribe(video, model, settings, duration, translator)
            if args.save:
                save(settings)
        except (ValueError, OSError, RuntimeError) as error:
            failed = True
            print(f"Ошибка: {error}", file=sys.stderr)
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Обработка отменена.")
    except (ValueError, OSError, RuntimeError) as error:
        sys.exit(str(error))
