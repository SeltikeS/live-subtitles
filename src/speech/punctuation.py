"""Optional, offline punctuation and casing for completed Vosk utterances."""
import json
from pathlib import Path
import re

import numpy as np


class Punctuation:
    folder = Path("models/punctuation")
    weights = folder / "onnx/model_quantized.onnx"

    @classmethod
    def installed(cls):
        return all(path.is_file() for path in (cls.weights, cls.folder / "tokenizer.json",
                                              cls.folder / "config.json"))

    def __init__(self):
        import onnxruntime as rt
        from tokenizers import Tokenizer
        self.labels = json.loads((self.folder / "config.json").read_text(encoding="utf-8"))["id2label"]
        self.tokenizer = Tokenizer.from_file(str(self.folder / "tokenizer.json"))
        opts = rt.SessionOptions()
        opts.intra_op_num_threads = 2
        self.model = rt.InferenceSession(str(self.weights), opts, providers=["CPUExecutionProvider"])

    def restore(self, text):
        text = text.lower().strip()
        if not text:
            return ""
        encoded = self.tokenizer.encode(text)
        inputs = {"input_ids": np.asarray([encoded.ids], dtype=np.int64),
                  "attention_mask": np.asarray([encoded.attention_mask], dtype=np.int64)}
        scores = self.model.run(None, inputs)[0][0]
        # Only the last subtoken of each space-delimited word carries its label.
        labels = {end: self.labels[str(index)] for (_, end), index in
                  zip(encoded.offsets, scores.argmax(axis=-1)) if end}
        return format_words(text, labels)


def format_words(text, labels):
    words = []
    for match in re.finditer(r"\S+", text):
        word = match.group()
        mark, case = labels.get(match.end(), "0|lower").split("|")
        if case == "UPPER":
            word = word.upper()
        elif case == "Cap" or not words or words[-1].endswith((".", "?")):
            word = word.capitalize()
        words.append(word + ("" if mark == "0" else " —" if mark == "-" else mark))
    return " ".join(words)
