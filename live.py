"""Live, offline, independent Vosk decoders for WASAPI sources."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import json
from pathlib import Path
import shutil
import sys
import time

try:
    import vosk
    from capture import capture, choose_sources, kind, pa
except ImportError:
    sys.exit("Запустите install-live.cmd для установки компонентов эфира.")

MODELS = json.loads(Path("live-models.json").read_text(encoding="utf-8"))
vosk.SetLogLevel(-1)


@lru_cache(maxsize=2)
def model(lang):
    path = Path("models/vosk") / MODELS[lang]["name"]
    if not (path / "am/final.mdl").is_file():
        raise ValueError(f"Нет модели {lang}. Запустите install-live.cmd.")
    return vosk.Model(str(path))


class Decoder:
    def __init__(self, recognizer, emit):
        self.rec = recognizer
        self.emit = emit
        self.partial = ""
        self.last = None

    def feed(self, pcm):
        self.last = time.monotonic()
        if self.rec.AcceptWaveform(pcm):
            self.finish(self.rec.Result())
        else:
            text = json.loads(self.rec.PartialResult())["partial"].strip()
            if text != self.partial:
                self.partial = text
                self.emit(text, False)

    def finish(self, result):
        text = json.loads(result)["text"].strip()
        if text or self.partial:
            self.emit(text, True)
        self.partial = ""
        self.last = None

    def flush(self):
        if self.last is not None:
            self.finish(self.rec.FinalResult())

    def idle(self, now):
        # WASAPI loopback may stop delivering samples when playback pauses.
        if self.last is not None and now - self.last > 0.85:
            self.flush()


class Console:
    def __init__(self, languages, target, pool):
        self.languages = languages
        self.target = target
        self.pool = pool
        self.pending = []
        self.previews = {}
        self.visible = 0

    def clear(self):
        if self.visible:
            print("\r" + " " * self.visible + "\r", end="", flush=True)
            self.visible = 0

    def draw(self):
        self.clear()
        if sys.stdout.isatty() and self.previews:
            width = shutil.get_terminal_size().columns - 2
            limit = max(1, width // len(self.previews) - 13)
            line = " | ".join(f"{key}: …{value[-limit:]}" for key, value in self.previews.items())
            self.visible = len(line[:width])
            print(line[:width], end="", flush=True)

    def emit(self, source, text, final):
        if final or not text:
            self.previews.pop(source, None)
        else:
            self.previews[source] = text
        if final and text:
            self.clear()
            lang = self.languages[source]
            print(f"[{source} · {lang}] {text}", flush=True)
            if self.target not in ("off", lang):
                from translation import translate
                if len(self.pending) < 4:
                    job = self.pool.submit(translate, [{"text": text}], lang, self.target, 80, quiet=True)
                    self.pending.append((source, job))
                else:
                    print("Перевод пропущен: очередь заполнена.")
        self.draw()

    def poll(self, wait=False):
        while self.pending and (wait or self.pending[0][1].done()):
            source, job = self.pending.pop(0)
            self.clear()
            try:
                line = job.result()[0]["text"].replace("\n", " ")
                print(f"[{source} → {self.target}] {line}", flush=True)
            except Exception as error:
                print(f"Ошибка перевода: {error}", file=sys.stderr)
            self.draw()


def run(audio, inputs, args):
    languages = {}
    for item in inputs:
        name = kind(item.device)
        lang = getattr(args, name + "_language")
        if not lang and not args.source:
            lang = input(f"Язык {name} (ru/en) [ru]: ").strip().lower()
        lang = lang or "ru"
        if lang not in MODELS:
            raise ValueError("Выберите ru или en.")
        languages[name] = lang
    target = args.target
    if not target and not args.source:
        target = input("Перевод (off/ru/en) [off]: ").strip().lower()
    target = target or "off"
    if target not in ("off", "ru", "en"):
        raise ValueError("Выберите off, ru или en.")
    if target != "off" and any(lang != target for lang in languages.values()):
        from translation import engine
        engine()
    with ThreadPoolExecutor(max_workers=1) as pool:
        console = Console(languages, target, pool)
        decoders = {
            name: Decoder(vosk.KaldiRecognizer(model(lang), 16000),
                          lambda text, final, key=name: console.emit(key, text, final))
            for name, lang in languages.items()
        }

        def tick(now):
            for decoder in decoders.values():
                decoder.idle(now)
            console.poll()

        print("Эфир запущен. Ctrl+C — остановить. Запись отключена.", flush=True)
        try:
            capture(audio, inputs, args.seconds,
                    lambda key, samples: decoders[key].feed(samples.tobytes()), tick=tick)
        except KeyboardInterrupt:
            pass
        finally:
            for decoder in decoders.values():
                decoder.flush()
            console.poll(wait=True)
            console.clear()
            for item in inputs:
                print(f"{kind(item.device)}: блоков {item.blocks}, переполнений {item.dropped}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--source", choices=["mic", "system", "both"])
    parser.add_argument("--target", choices=["ru", "en", "off"])
    parser.add_argument("--seconds", type=int, default=0)
    for name in ("mic", "system"):
        parser.add_argument("--" + name, type=int)
        parser.add_argument("--" + name + "-language", choices=MODELS)
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("--seconds >= 0")
    if args.check:
        for lang in MODELS:
            vosk.KaldiRecognizer(model(lang), 16000)
            print(f"Vosk {lang} OK")
        return
    audio = pa.PyAudio()
    try:
        inputs = choose_sources(audio, args)
        if inputs:
            run(audio, inputs, args)
    finally:
        audio.terminate()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
    except (OSError, ValueError, RuntimeError, LookupError) as error:
        sys.exit(str(error))
