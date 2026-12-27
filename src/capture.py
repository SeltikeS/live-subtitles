"""WASAPI capture. Audio stays in bounded memory queues."""
import argparse
from contextlib import ExitStack
from queue import Empty, Full, Queue
import sys
import time

import av
import numpy as np
import pyaudiowpatch as pa


def devices(audio):
    host = audio.get_host_api_info_by_type(pa.paWASAPI)
    entries = [d for d in audio.get_device_info_generator()
               if d["hostApi"] == host["index"] and d["maxInputChannels"]]
    try:
        loop = audio.get_default_wasapi_loopback()["index"]
    except (OSError, LookupError, ValueError):
        loop = None
    return entries, {"mic": host["defaultInputDevice"], "system": loop}


def kind(device):
    return "system" if device["isLoopbackDevice"] else "mic"


def select(entries, source, index):
    for entry in entries:
        if entry["index"] == index and kind(entry) == source:
            return entry
    raise ValueError(f"{source}: устройство {index} недоступно. Проверьте --list.")


class Input:
    def __init__(self, device):
        self.device = device
        self.channels = device["maxInputChannels"]
        self.rate = int(device["defaultSampleRate"])
        self.queue = Queue(maxsize=20)
        self.dropped = 0
        self.blocks = 0
        self.peak = 0
        self.resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)

    def callback(self, data, frames, timing, status):
        if status & pa.paInputOverflow:
            self.dropped += 1
        try:
            self.queue.put_nowait(data)
        except Full:
            self.dropped += 1
        return None, pa.paContinue

    def open(self, audio):
        return audio.open(format=pa.paInt16, channels=self.channels, rate=self.rate,
                          input=True, input_device_index=self.device["index"],
                          frames_per_buffer=self.rate // 20, stream_callback=self.callback)

    def drain(self):
        for _ in range(self.queue.maxsize):
            try:
                raw = self.queue.get_nowait()
            except Empty:
                break
            pcm = np.frombuffer(raw, dtype="<i2").reshape(-1, self.channels)
            mono = pcm.mean(axis=1, dtype=np.float32).astype(np.int16)
            frame = av.AudioFrame.from_ndarray(mono[None, :], format="s16", layout="mono")
            frame.sample_rate = self.rate
            for converted in self.resampler.resample(frame):
                samples = converted.to_ndarray().reshape(-1)
                self.blocks += 1
                self.peak = max(self.peak, int(np.abs(samples.astype(np.int32)).max()))
                yield samples

    def level(self):
        db = 20 * np.log10(max(1, self.peak) / 32768)
        self.peak = 0
        return float(db)

    def meter(self):
        db = self.level()
        return f"{kind(self.device)} {db:5.1f} dBFS {'#' * max(0, int((db + 60) / 4)):<15}"


def capture(audio, sources, seconds, consume, tick=None, ready=None):
    with ExitStack() as stack:
        streams = []
        for source in sources:
            stream = source.open(audio)
            stack.callback(stream.close)
            streams.append(stream)
        if ready:
            ready()
        started = last = time.monotonic()
        while not seconds or time.monotonic() - started < seconds:
            for source, stream in zip(sources, streams):
                if not stream.is_active():
                    raise OSError("Устройство отключено. Проверьте подключение и повторите запуск.")
                for samples in source.drain():
                    consume(kind(source.device), samples)
            now = time.monotonic()
            if tick:
                tick(now)
            elif now - last >= 0.2:
                print(" | ".join(s.meter() for s in sources), end="\r", flush=True)
                last = now
            time.sleep(0.01)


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
