"""Command-line live captions."""
import argparse
import sys

from speech.options import SpeechModel
from speech.vosk import VOSK_LANGUAGES, vosk_decoder
from capture import choose_sources
from streaming.capture import kind, pa
from streaming.models import LIVE_MODELS
from streaming.session import LiveOptions, run


def session_options(inputs, args):
    languages = {}
    for item in inputs:
        name = kind(item.device)
        lang = getattr(args, name + "_language")
        if not lang and not args.source:
            lang = input(f"Язык {name} (ru/en/auto) [ru]: ").strip().lower()
        lang = lang or "ru"
        if lang != "auto" and lang not in VOSK_LANGUAGES:
            raise ValueError("Выберите ru или en.")
        languages[name] = lang
    target = args.target
    if not target and not args.source:
        target = input("Перевод (off/ru/en) [off]: ").strip().lower()
    target = target or "off"
    return LiveOptions(languages, model=args.model, target=target, seconds=args.seconds)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--source", choices=["mic", "system", "both"])
    parser.add_argument("--model", choices=LIVE_MODELS, default=SpeechModel.VOSK.value)
    parser.add_argument("--target", choices=["ru", "en", "off"])
    parser.add_argument("--seconds", type=int, default=0)
    for name in ("mic", "system"):
        parser.add_argument("--" + name, type=int)
        parser.add_argument("--" + name + "-language", choices=[*VOSK_LANGUAGES, 'auto'])
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("--seconds >= 0")
    if args.check:
        for lang in VOSK_LANGUAGES:
            vosk_decoder(lang)
            print(f"Vosk {lang} OK")
        return
    audio = pa.PyAudio()
    try:
        inputs = choose_sources(audio, args)
        if inputs:
            run(audio, inputs, session_options(inputs, args))
    finally:
        audio.terminate()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, ValueError, RuntimeError, LookupError) as error:
        sys.exit(str(error))
