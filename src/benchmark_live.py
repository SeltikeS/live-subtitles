"""Replay a local clip in real time through the live decoder without opening devices."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import subprocess
from time import monotonic, sleep

import imageio_ffmpeg

from speech.options import SpeechModel
from streaming.models import LIVE_MODELS, stream_factory_for


def measure(key, language, pcm):
    events = []

    def record(text, final):
        if text:
            events.append((monotonic() - start, final))

    with ThreadPoolExecutor(1) as pool:
        init = monotonic()
        factory = stream_factory_for(key, [language], pool, warmup=True)
        decoder = factory(language, record)
        start = monotonic()
        for offset in range(0, len(pcm), 1600):
            block = pcm[offset:offset + 1600]
            deadline = start + (offset + len(block)) / 32000
            sleep(max(0, deadline - monotonic()))
            decoder.feed(block)
            decoder.idle(monotonic())
        decoder.flush()
    first = events[0][0] if events else None
    final = next((t for t, done in events if done), None)
    print(key, "setup_s", round(start - init, 2),
          "first_text_s", round(first, 2) if first is not None else "-",
          "first_final_s", round(final, 2) if final is not None else "-", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file")
    parser.add_argument("--models", nargs="+", choices=LIVE_MODELS, default=[SpeechModel.VOSK.value])
    parser.add_argument("--language", choices=["ru", "en", "auto"], default="ru")
    parser.add_argument("--seconds", type=int, default=15)
    args = parser.parse_args()
    if not 1 <= args.seconds <= 300:
        parser.error("--seconds must be between 1 and 300")
    pcm = subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
        "-i", args.file, "-t", str(args.seconds), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"])
    for model in args.models:
        measure(model, args.language, pcm)


if __name__ == "__main__":
    main()
