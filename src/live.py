"""Live, offline, independent decoders for WASAPI sources."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import shutil
import sys

from capture import capture, choose_sources, kind, pa
from translation import NLLB, engine
from live_models import LIVE_MODELS, stream_factory_for
from recognition import VOSK_LANGUAGES, StreamRecognizer, vosk_decoder


class Console:
    def __init__(self, languages, target, pool, notify=None, translator=NLLB):
        self.translator = translator
        self.notify = notify
        self.serial = dict.fromkeys(languages, 0)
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
        if not self.notify and sys.stdout.isatty() and self.previews:
            width = shutil.get_terminal_size().columns - 2
            limit = max(1, width // len(self.previews) - 13)
            line = " | ".join(f"{key}: …{value[-limit:]}" for key, value in self.previews.items())
            self.visible = len(line[:width])
            print(line[:width], end="", flush=True)

    def emit(self, source, text, final):
        sequence = self.serial[source]
        if self.notify:
            self.notify(source, sequence, "final" if final else "partial", text)
        if final:
            self.serial[source] += 1
        if final or not text:
            self.previews.pop(source, None)
        else:
            self.previews[source] = text
        if final and text:
            self.clear()
            lang = self.languages[source]
            if not self.notify:
                print(f"[{source} · {lang}] {text}", flush=True)
            if self.target not in ("off", lang):
                from translation import translate
                if len(self.pending) < 4:
                    job = self.pool.submit(translate, [{"text": text}], lang, self.target, 80, quiet=True, model_class=self.translator)
                    self.pending.append((source, sequence, job))
                else:
                    print("Перевод пропущен: очередь заполнена.")
        self.draw()

    def poll(self, wait=False):
        while self.pending and (wait or self.pending[0][-1].done()):
            source, sequence, job = self.pending.pop(0)
            self.clear()
            try:
                line = job.result()[0]["text"].replace("\n", " ")
                if self.notify:
                    self.notify(source, sequence, "translation", line)
                else:
                    print(f"[{source} → {self.target}] {line}", flush=True)
            except Exception as error:
                print(f"Ошибка перевода: {error}", file=sys.stderr)
            self.draw()


def run(audio, inputs, args, notify=None, stopping=None, stream_factory=None, translator=NLLB):
    languages = {}
    for item in inputs:
        name = kind(item.device)
        lang = getattr(args, name + "_language")
        if not lang and not args.source:
            lang = input(f"Язык {name} (ru/en) [ru]: ").strip().lower()
        lang = lang or "ru"
        if lang not in VOSK_LANGUAGES:
            raise ValueError("Выберите ru или en.")
        languages[name] = lang
    target = args.target
    if not target and not args.source:
        target = input("Перевод (off/ru/en) [off]: ").strip().lower()
    target = target or "off"
    if target not in ("off", "ru", "en"):
        raise ValueError("Выберите off, ru или en.")
    if target != "off" and any(lang != target for lang in languages.values()):
        engine(translator)
    with ThreadPoolExecutor(max_workers=1) as pool, ThreadPoolExecutor(max_workers=1) as inference:
        if stream_factory is None:
            stream_factory = stream_factory_for(getattr(args, "model", "vosk"), languages.values(), inference)
        console = Console(languages, target, pool, notify, translator)
        decoders: dict[str, StreamRecognizer] = {
            name: stream_factory(lang,
                          lambda text, final, key=name: console.emit(key, text, final))
            for name, lang in languages.items()
        }

        def tick(now):
            if stopping and stopping():
                raise KeyboardInterrupt
            for decoder in decoders.values():
                decoder.idle(now)
            console.poll()

        if stopping and stopping():
            return
        if not notify:
            print("Эфир запущен. Ctrl+C — остановить. Запись отключена.", flush=True)
        try:
            capture(audio, inputs, args.seconds,
                    lambda key, samples: decoders[key].feed(samples.tobytes()), tick=tick,
                    **({"ready": lambda: notify("", 0, "ready", "")} if notify else {}))
        except KeyboardInterrupt:
            pass
        finally:
            for decoder in decoders.values():
                decoder.flush()
            console.poll(wait=True)
            console.clear()
            for item in ([] if notify else inputs):
                print(f"{kind(item.device)}: блоков {item.blocks}, переполнений {item.dropped}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--source", choices=["mic", "system", "both"])
    parser.add_argument("--model", choices=LIVE_MODELS, default="vosk")
    parser.add_argument("--target", choices=["ru", "en", "off"])
    parser.add_argument("--seconds", type=int, default=0)
    for name in ("mic", "system"):
        parser.add_argument("--" + name, type=int)
        parser.add_argument("--" + name + "-language", choices=VOSK_LANGUAGES)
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
