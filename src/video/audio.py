"""FFmpeg audio windows with context for words near segment boundaries."""
import subprocess as sp
import time

import av
import imageio_ffmpeg
import numpy as np

from captions.subtitles import captions
from speech.contracts import FileRecognizer
from speech.profiles import ProfileType

RATE = 16000


def track_duration(video, number):
    """Report tracks and return the duration of a selected track, if requested."""
    with av.open(str(video)) as container:
        tracks = container.streams.audio
        if not tracks:
            raise ValueError("В файле нет аудиодорожек")
        for n, s in enumerate(tracks, 1):
            print(n, s.codec_context.name, s.metadata.get("language", ""), s.metadata.get("title", ""))
        duration = (container.duration or 0) / av.time_base
        if number is None:
            return None
        if number > len(tracks):
            raise ValueError("Нет такой дорожки. Укажите --track N")
        selected = tracks[number - 1]
        if selected.duration:
            duration = float((selected.duration + (selected.start_time or 0)) * selected.time_base)
            duration -= (container.start_time or 0) / av.time_base
        return duration


def windows(stream, seconds=60, context=2):
    # Each window owns a disjoint interval, with context for words at the edges.
    step, pad = seconds * RATE * 2, context * RATE * 2
    tail = b""
    start = 0
    data = stream.read(step + pad)
    while data:
        final = len(data) < step + pad
        end = start + (len(data) / (2 * RATE) if final else seconds)
        yield np.frombuffer(tail + data, dtype="<i2").astype(np.float32) / 32768, (
            start - len(tail) / (2 * RATE)), start, end, final
        if final:
            break
        tail = data[step - pad:step]
        data = data[step:] + stream.read(step)
        start += seconds


def words_for_window(model: FileRecognizer, audio, offset, left, right, language):
    for word in model.words(audio, language):
        a = round((offset + word.start) * 1000)
        b = round((offset + word.end) * 1000)
        if left * 1000 <= (a + b) / 2 < right * 1000 and word.text.strip():
            yield a, max(a + 1, b), word.text, word.language


def transcribe(video, model, settings, duration, checkpoint):
    command = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-i", str(video),
               "-map", f"0:a:{settings['track'] - 1}", "-af", "aresample=async=1:first_pts=0",
               "-ar", str(RATE), "-ac", "1", "-f", "s16le", "pipe:1"]
    words = []
    language = None if settings["language"] == "auto" else settings["language"]
    started = time.monotonic()
    with sp.Popen(command, stdout=sp.PIPE) as proc:
        try:
            end = 0
            for audio, offset, left, end, final in windows(proc.stdout):
                started += checkpoint()
                for a, b, text, detected in words_for_window(model, audio, offset, left, end, language):
                    language = detected
                    if words and a < words[-1][1] and text.strip() == words[-1][2].strip():
                        continue
                    words.append((a, b, text))
                elapsed = time.monotonic() - started
                if final:
                    duration = end
                eta = max(0, duration - end) * elapsed / end
                progress = f"{min(100, end / duration * 100):.0f}% · осталось ~{eta:.0f} с" if duration else ""
                print(f"Обработано {end:.1f} с {progress}", flush=True)
            if proc.wait() or not end:
                raise ValueError("Не удалось прочитать звуковую дорожку")
        finally:
            if proc.poll() is None:
                proc.kill()
    cues = captions(words, settings["width"])
    metadata = dict(source=video.name, track=settings["track"], language=language,
                    model=settings["model"], profile=settings.get("profile", ProfileType.MANUAL.value), duration_ms=round(end * 1000))
    return cues, metadata
