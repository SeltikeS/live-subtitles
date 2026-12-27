"""Build and export nonoverlapping captions. All times are integer milliseconds."""
import json
from pathlib import Path
import tempfile
import textwrap

FORMATS = ("srt", "vtt", "txt", "json")


def wrap(line, width):
    lines = textwrap.wrap(line, width, break_on_hyphens=False)
    if len(lines) == 2:
        splits = [i for i, char in enumerate(line) if char == " " and
                  max(i, len(line) - i - 1) <= width]
        if splits:
            i = min(splits, key=lambda p: abs(2 * p - len(line)))
            return line[:i] + "\n" + line[i + 1:]
    return "\n".join(lines)


def captions(words, width=42):
    result = []
    line = ""
    end = 0

    def flush():
        if line:
            result.append(dict(start_ms=start, end_ms=end, text=wrap(line, width)))

    for a, b, raw in words:
        if not raw.strip():
            continue
        a = max(a, end)
        b = max(a + 1, b)
        for pos in range(0, len(raw), width * 2):
            token = raw[pos:pos + width * 2]
            left = a + (b - a) * pos // len(raw)
            right = min(b, a + (b - a) * (pos + width * 2) // len(raw))
            candidate = (line + token).strip()
            if line and (left - end >= 700 or right - start > 6000
                         or len(textwrap.wrap(candidate, width, break_on_hyphens=False)) > 2
                         or (line.endswith((".", "!", "?", "。", "！", "？")) and end - start >= 900)):
                flush()
                line = ""
            if not line:
                start = left
            line = (line + token).strip()
            end = max(right, start + 1)
    flush()
    return result


def stamp(ms, sep):
    secs, frac = divmod(ms, 1000)
    minutes, s = divmod(secs, 60)
    h, m = divmod(minutes, 60)
    return f"{h:02}:{m:02}:{s:02}{sep}{frac:03}"


def render(kind, cues, metadata):
    if kind == "json":
        return json.dumps({**metadata, "cues": cues}, ensure_ascii=False, indent=2)
    if kind == "txt":
        return "".join(c["text"].replace("\n", " ") + "\n" for c in cues)
    vtt = kind == "vtt"
    sep = "." if vtt else ","
    blocks = ["WEBVTT\n\n"] if vtt else []
    for i, cue in enumerate(cues, 1):
        a, b = stamp(cue["start_ms"], sep), stamp(cue["end_ms"], sep)
        text = cue["text"]
        if vtt:
            text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        else:
            blocks.append(f"{i}\n")
        blocks.append(f"{a} --> {b}\n{text}\n\n")
    return "".join(blocks)


def export(root, video, cues, formats, metadata, variants=()):
    root.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp) / "output"
        stage.mkdir()
        for suffix, items, info in [("", cues, metadata), *variants]:
            for kind in formats:
                (stage / f"{video.stem}{suffix}.{kind}").write_text(
                    render(kind, items, info), encoding="utf-8")
        index = 1
        while True:
            dest = root / (video.stem if index == 1 else f"{video.stem} ({index})")
            if not dest.exists():
                stage.rename(dest)
                return dest
            index += 1
