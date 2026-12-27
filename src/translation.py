"""Offline NLLB translation. No model downloads at runtime."""
from functools import lru_cache
import html
import json
from pathlib import Path
import re

from subtitles import wrap

MODEL = Path("models/nllb")
LANGS = dict(pair.split(":") for pair in """
en:eng_Latn ru:rus_Cyrl uk:ukr_Cyrl de:deu_Latn fr:fra_Latn it:ita_Latn
es:spa_Latn pt:por_Latn ja:jpn_Jpan zh:zho_Hans ko:kor_Hang yue:yue_Hant
ar:arb_Arab hi:hin_Deva tr:tur_Latn pl:pol_Latn nl:nld_Latn sv:swe_Latn
fi:fin_Latn da:dan_Latn no:nob_Latn nn:nno_Latn cs:ces_Latn sk:slk_Latn
sl:slv_Latn hr:hrv_Latn sr:srp_Cyrl bs:bos_Latn ro:ron_Latn hu:hun_Latn
bg:bul_Cyrl be:bel_Cyrl el:ell_Grek he:heb_Hebr fa:pes_Arab hy:hye_Armn
ka:kat_Geor et:est_Latn lv:lvs_Latn lt:lit_Latn kk:kaz_Cyrl az:azj_Latn
vi:vie_Latn th:tha_Thai id:ind_Latn ms:zsm_Latn tl:tgl_Latn ta:tam_Taml
ur:urd_Arab bn:ben_Beng te:tel_Telu sw:swh_Latn ca:cat_Latn gl:glg_Latn
af:afr_Latn mk:mkd_Cyrl cy:cym_Latn eu:eus_Latn is:isl_Latn sq:als_Latn
ne:npi_Deva mr:mar_Deva gu:guj_Gujr ml:mal_Mlym pa:pan_Guru kn:kan_Knda
si:sin_Sinh km:khm_Khmr my:mya_Mymr lo:lao_Laoo mn:khk_Cyrl am:amh_Ethi
uz:uzn_Latn tg:tgk_Cyrl tk:tuk_Latn tt:tat_Cyrl ba:bak_Cyrl sd:snd_Arab
ps:pbt_Arab mt:mlt_Latn ht:hat_Latn ln:lin_Latn so:som_Latn yo:yor_Latn
ha:hau_Latn mi:mri_Latn mg:plt_Latn bo:bod_Tibt as:asm_Beng fo:fao_Latn
oc:oci_Latn jw:jav_Latn
""".split())


class NLLB:
    name = "NLLB-200-distilled-600M-int8"

    @staticmethod
    def validate(source, target):
        if source not in LANGS or target not in LANGS:
            raise ValueError(f"Недоступный перевод {source} → {target}")

    def __init__(self):
        import ctranslate2
        from tokenizers import Tokenizer

        if not all((MODEL / name).is_file() for name in
                   ("model.bin", "config.json", "tokenizer.json", "shared_vocabulary.txt")):
            raise ValueError("Для перевода установите NLLB на вкладке «Настройки»")
        self.model = ctranslate2.Translator(str(MODEL), device="cpu", compute_type="int8")
        self.tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))

    def batch(self, texts, source, target):
        inputs = []
        for text in texts:
            tokens = self.tokenizer.encode(text, add_special_tokens=False).tokens
            if len(tokens) > 500:
                raise ValueError("Разделите реплику длиннее 500 токенов.")
            inputs.append([LANGS[source], *tokens, "</s>"])
        results = self.model.translate_batch(inputs, target_prefix=[[LANGS[target]]] * len(inputs),
                                             beam_size=3, max_decoding_length=512)
        for result in results:
            pieces = result.hypotheses[0][1:]
            yield self.tokenizer.decode([self.tokenizer.token_to_id(t) for t in pieces]).strip()


@lru_cache(maxsize=2)
def engine(model_class=NLLB):
    return model_class()


def translate(cues, source, target, width, *, quiet=False, model_class=NLLB, checkpoint=None):
    if not cues or source == target:
        return cues
    model_class.validate(source, target)
    model = engine(model_class)
    output = []
    for pos in range(0, len(cues), 8):
        if checkpoint:
            checkpoint()
        batch = cues[pos:pos + 8]
        texts = [" ".join(cue["text"].split()) for cue in batch]
        translated = model.batch(texts, source, target)
        for cue, text in zip(batch, translated, strict=True):
            if not text:
                raise ValueError("Модель вернула пустой перевод.")
            output.append({**cue, "text": wrap(text, width)})
        if not quiet:
            print(f"Перевод {source} → {target}: {len(output)}/{len(cues)}", flush=True)
    return output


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
