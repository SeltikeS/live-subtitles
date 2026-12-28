"""Command-line video transcription on Windows."""
import argparse
from pathlib import Path
import subprocess as sp
import sys

from captions.subtitles import FORMATS
from speech.options import ComputeDevice
from speech.profiles import ProfileType, resolve
from video.audio import RATE
from video.pipeline import VideoBatch
from video.settings import CONFIG, DEFAULTS, FILE_MODELS, preferences, save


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


def parse_options(settings):
    parser = argparse.ArgumentParser(description="Live Subtitles")
    parser.add_argument("videos", nargs="*", type=Path)
    parser.add_argument("--check", nargs=2, metavar=("MODEL", "DEVICE"))
    parser.add_argument("--init-settings", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--profile", choices=[profile.value for profile in ProfileType])
    parser.add_argument("--pause-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--output-dir", type=Path, default=Path("results"))
    parser.add_argument("--model", choices=[model.value for model in FILE_MODELS])
    parser.add_argument("--device", choices=[device.value for device in ComputeDevice])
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
    if args.profile not in (None, ProfileType.MANUAL) and (args.model or args.device):
        parser.error("Use --profile or --model/--device")
    if args.check or args.settings or args.model or args.device:
        settings["profile"] = ProfileType.MANUAL.value
    if args.check:
        settings.update(model=args.check[0], device=args.check[1])
    for key in DEFAULTS:
        value = getattr(args, key)
        if value is not None:
            settings[key] = [x.strip() for x in value.split(",")] if key == "formats" else value
    if settings["profile"] not in tuple(ProfileType):
        parser.error("Unknown performance profile")
    settings = resolve(settings)
    if settings["target"] not in ("ru", "en", "off") or settings["bilingual"] not in ("yes", "no"):
        parser.error("Use --target ru/en/off and --bilingual yes/no")
    if settings["track"] < 1 or not 20 <= settings["width"] <= 80:
        parser.error("track >= 1, width 20..80")
    if not settings["formats"] or not set(settings["formats"]) <= set(FORMATS):
        parser.error("Use --formats srt,vtt,txt,json")
    if settings["model"] not in FILE_MODELS or settings["device"] not in tuple(ComputeDevice):
        parser.error("Use small / large-v3 / vosk and cpu / cuda")
    if settings["language"] != "auto":
        from faster_whisper.tokenizer import _LANGUAGE_CODES
        if settings["language"] not in _LANGUAGE_CODES:
            parser.error("Unknown language code")
    args.output_dir = args.output_dir.resolve()
    return args, settings


def ask_language():
    return input("Исходный язык (ru, en, ja и т. д.): ").strip().lower()


def main():
    args, settings = parse_options(preferences())
    model_class = FILE_MODELS[settings["model"]]
    if args.check or args.settings:
        import imageio_ffmpeg
        import numpy as np

        model = model_class(settings)
        if args.check:
            model.raw_text(np.zeros(RATE, dtype=np.float32), "en")
        imageio_ffmpeg.get_ffmpeg_exe()
        if args.settings or (args.init_settings and not CONFIG.exists()):
            save(settings)
            print("Настройки сохранены.")
        return 0
    files = args.videos or list(map(Path, choose_files()))
    batch = VideoBatch(settings, model_class, output_dir=args.output_dir, pause_file=args.pause_file)
    return batch.process(files, list_tracks=args.list_tracks,
                         ask_language=ask_language if args.translate else None,
                         on_success=save if args.save else None)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Обработка отменена.")
    except (ValueError, OSError, RuntimeError) as error:
        sys.exit(str(error))
