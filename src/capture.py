"""Command-line WASAPI device monitor."""
import argparse
import sys

from streaming.capture import Input, capture, devices, kind, pa, select


def choose_sources(audio, args):
    entries, defaults = devices(audio)
    for d in entries:
        index, name = d["index"], kind(d)
        star = "*" if defaults[name] == index else " "
        print(f"{star} {index} {name:6} {d['name']} ({d['maxInputChannels']} ch)")
    if args.list:
        return []
    mode = args.source or input("Источник: mic / system / both (Enter — выход): ").strip()
    if not mode:
        return []
    if mode not in ("mic", "system", "both"):
        raise ValueError("Укажите mic, system или both.")
    sources = []
    for name in (("mic", "system") if mode == "both" else (mode,)):
        index = getattr(args, name)
        if index is None and not args.source:
            value = input(f"Номер {name} [{defaults[name]}]: ").strip()
            index = int(value) if value else None
        sources.append(Input(select(entries, name, defaults[name] if index is None else index)))
    return sources


def main():
    parser = argparse.ArgumentParser(description="WASAPI input monitor")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--source", choices=["mic", "system", "both"])
    parser.add_argument("--mic", type=int)
    parser.add_argument("--system", type=int)
    parser.add_argument("--seconds", type=int, default=0)
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("--seconds >= 0")
    audio = pa.PyAudio()
    try:
        sources = choose_sources(audio, args)
        if not sources:
            return
        print("Проверка уровней без сохранения звука. Ctrl+C — остановить.")
        try:
            capture(audio, sources, args.seconds, lambda source, samples: None)
        except KeyboardInterrupt:
            pass
        finally:
            print()
            for s in sources:
                print(f"{kind(s.device)}: блоков {s.blocks}, переполнений {s.dropped}")
    finally:
        audio.terminate()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, LookupError) as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        sys.exit(0)
