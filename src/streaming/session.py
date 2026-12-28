"""Run capture, recognition, and ordered background translation."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import shutil
import sys

from captions.translation import NLLB, engine
from speech.contracts import DetectedSpeech, StreamRecognizer
from .capture import capture, kind
from speech.options import SpeechModel
from .models import stream_factory_for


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
        lang = self.languages[source]
        if isinstance(text, DetectedSpeech):
            lang, text = text.language, text.text
            if self.notify:
                self.notify(source, sequence, "language", lang)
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
            if not self.notify:
                print(f"[{source} · {lang}] {text}", flush=True)
            if self.target not in ("off", lang):
                from captions.translation import translate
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


@dataclass(frozen=True)
class LiveOptions:
    languages: dict[str, str]
    model: str = SpeechModel.VOSK.value
    target: str = "off"
    seconds: int = 0


def run(audio, inputs, options: LiveOptions, notify=None, stopping=None, stream_factory=None, translator=NLLB):
    languages, target = options.languages, options.target
    if set(languages) != {kind(item.device) for item in inputs}:
        raise ValueError("Укажите язык для каждого выбранного источника.")
    if target not in ("off", "ru", "en"):
        raise ValueError("Выберите off, ru или en.")
    if target != "off" and any(lang != target for lang in languages.values()):
        engine(translator)
    with ThreadPoolExecutor(max_workers=1) as pool, ThreadPoolExecutor(max_workers=1) as inference:
        if stream_factory is None:
            stream_factory = stream_factory_for(options.model, languages.values(), inference, warmup=True)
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
            capture(audio, inputs, options.seconds,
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
