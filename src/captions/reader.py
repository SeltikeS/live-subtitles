"""Read existing SRT, WebVTT and Live Subtitles JSON captions."""
import html
import json
import re


def milliseconds(value):
    match = re.fullmatch(r"(?:(\d+):)?([0-5]\d):([0-5]\d)[.,](\d{3})", value)
    if not match:
        raise ValueError(f"Неверный таймкод: {value}")
    h, m, s, ms = map(int, match.groups("0"))
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def read_cues(path):
    body = path.read_text(encoding="utf-8-sig").strip()
    if path.suffix.lower() == ".json":
        data = json.loads(body)
        if not isinstance(data, dict) or not isinstance(data.get("cues"), list):
            raise ValueError("Нужен JSON Live Subtitles с полем cues.")
        cues = data["cues"]
        language = data.get("language")
        if language is not None and not isinstance(language, str):
            raise ValueError("Неверное поле language.")
    else:
        language, cues = None, []
        for block in re.split(r"\n[ \t]*\n+", body):
            lines = block.splitlines()
            if not lines or lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
                continue
            if "-->" not in lines[0]:
                lines.pop(0)
            if not lines or "-->" not in lines[0]:
                raise ValueError("Неверная разметка SRT/VTT.")
            times = lines.pop(0).split()
            if len(times) < 3 or times[1] != "-->":
                raise ValueError("Ожидались два таймкода.")
            text = html.unescape(re.sub(r"<[^>]+>", "", "\n".join(lines))).strip()
            cues.append(dict(start_ms=milliseconds(times[0]), end_ms=milliseconds(times[2]), text=text))
    for cue in cues:
        if not (isinstance(cue, dict) and isinstance(cue.get("text"), str)
                and cue["text"].strip() and isinstance(cue.get("start_ms"), int)
                and isinstance(cue.get("end_ms"), int) and 0 <= cue["start_ms"] < cue["end_ms"]):
            raise ValueError("Проверьте текст и таймкоды субтитров.")
    return cues, language
