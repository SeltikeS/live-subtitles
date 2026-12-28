"""Batch processing with one lazily loaded file recognizer and a shared export path."""
from pathlib import Path
import sys
import time

from captions.reader import read_cues
from captions.subtitles import export
from captions.translation import NLLB, translate
from .audio import track_duration, transcribe


def wait_for_live(marker):
    if not marker or not marker.exists():
        return 0
    start = time.monotonic()
    print("Пауза на время эфира…", flush=True)
    while marker.exists():
        time.sleep(0.2)
    print("Продолжаю обработку.", flush=True)
    return time.monotonic() - start


class VideoBatch:
    def __init__(self, settings, model_class, translator=NLLB, *,
                 output_dir=Path("results"), pause_file=None):
        self.settings = settings
        self.model_class = model_class
        self.translator = translator
        self.output_dir = output_dir
        self.pause_file = pause_file
        self.model = None

    def checkpoint(self):
        return wait_for_live(self.pause_file)

    def process(self, files, *, list_tracks=False, ask_language=None, on_success=None):
        failed = False
        for i, path in enumerate(files, 1):
            try:
                self.checkpoint()
                print(f"[{i}/{len(files)}] {path.name}", flush=True)
                if path.suffix.lower() in (".srt", ".vtt", ".json"):
                    cues, metadata = self.read_subtitles(path, ask_language)
                else:
                    track = None if list_tracks else self.settings["track"]
                    duration = track_duration(path, track)
                    if list_tracks:
                        continue
                    if self.model is None:
                        self.model = self.model_class(self.settings)
                    cues, metadata = transcribe(path, self.model, self.settings, duration, self.checkpoint)
                self.write_results(path, cues, metadata)
                if on_success:
                    on_success(self.settings)
            except (ValueError, OSError, RuntimeError) as error:
                failed = True
                print(f"Ошибка: {error}", file=sys.stderr)
        return int(failed)

    def read_subtitles(self, path, ask_language):
        cues, detected = read_cues(path)
        if self.settings["target"] == "off":
            raise ValueError("Для перевода укажите --target ru или --target en.")
        source = self.settings["language"]
        if source == "auto":
            source = detected
        if not source and cues and ask_language:
            source = ask_language()
        if cues and not source:
            raise ValueError("Укажите исходный язык, например --language en.")
        return cues, dict(source=path.name, language=source)

    def write_results(self, video, cues, metadata):
        settings = self.settings
        language, target = metadata["language"], settings["target"]
        variants = []
        if target != "off" and language != target and cues:
            try:
                translated = translate(cues, language, target, settings["width"], model_class=self.translator,
                                       checkpoint=self.checkpoint)
            except (RuntimeError, ValueError, OSError):
                original = export(self.output_dir, video, cues, settings["formats"], metadata)
                print(f"Оригинал сохранён: {original.resolve()}")
                raise
            info = dict(metadata, language=target, source_language=language,
                        translator=self.translator.name)
            variants.append((f".{target}", translated, info))
            if settings["bilingual"] == "yes":
                dual = [{**a, "text": a["text"] + "\n" + b["text"]}
                        for a, b in zip(cues, translated, strict=True)]
                variants.append((f".{language}-{target}", dual, dict(info, bilingual=True)))
        elif target == language:
            print("Языки совпадают. Сохраняю только оригинал.")
        folder = export(self.output_dir, video, cues, settings["formats"], metadata, variants)
        print(f"{len(cues)} реплик · {language or 'речь не обнаружена'} · {folder.resolve()}")
