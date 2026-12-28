"""Qt thread owning the WASAPI session. No widget access."""
from PySide6.QtCore import QThread, Signal

from streaming.capture import capture, devices, kind, select, Input, pa
from streaming.session import LiveOptions, run
from .widgets import NAMES


class Worker(QThread):
    levels = Signal(str)
    caption = Signal(str, int, str, str)
    failed = Signal(str)

    def __init__(self, selection, target, model):
        super().__init__()
        self.selection = selection
        self.model = model
        self.target = target

    def run(self):
        audio = None
        try:
            audio = pa.PyAudio()
            entries, _ = devices(audio)
            sources = []
            languages = {}
            for name, (index, title, lang) in self.selection.items():
                entry = select(entries, name, index)
                if title != entry["name"]:
                    raise ValueError("Список устройств изменился. Обновите устройства.")
                sources.append(Input(entry))
                languages[name] = lang
            if self.target == "monitor":
                last = 0

                def tick(now):
                    nonlocal last
                    if self.isInterruptionRequested():
                        raise KeyboardInterrupt
                    if now - last >= .15:
                        last = now
                        levels = []
                        for s in sources:
                            db = s.level()
                            bars = "▮" * max(0, int((db + 60) / 5))
                            levels.append(f"{NAMES[kind(s.device)]}   {db:.0f} dBFS  {bars}")
                        self.levels.emit("     ".join(levels))
                try:
                    capture(audio, sources, 0, lambda *_: None, tick=tick)
                except KeyboardInterrupt:
                    pass
            else:
                options = LiveOptions(languages, model=self.model, target=self.target)
                run(audio, sources, options, self.caption.emit, self.isInterruptionRequested)
        except Exception as error:
            self.failed.emit(str(error))
        finally:
            if audio is not None:
                audio.terminate()
