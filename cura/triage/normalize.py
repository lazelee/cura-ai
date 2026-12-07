"""Text normalization, language detection and parsing of numbered answers.

Numbered answers (danger-sign codes, screen options) are parsed here by code,
never by the AI. Mothers may type digits in their own script, so Arabic-Indic,
Eastern Arabic and Gurmukhi digits are converted first.

normalize() is applied the same way to replies and to phrase lists. Besides
case, it folds Latin accents (fièvre = fievre, visión = vision) and maps
Traditional Chinese to Simplified (發燒 = 发烧), so one phrase list covers both.
"""

from __future__ import annotations

import re
import unicodedata

_DIGIT_MAP = {}
for base in (0x0660, 0x06F0, 0x0A66, 0xFF10):  # Arabic-Indic, Eastern Arabic, Gurmukhi, full-width
    for i in range(10):
        _DIGIT_MAP[base + i] = str(i)

# Arabic: drop diacritics and tatweel, unify letter variants.
_AR_DIACRITICS = re.compile("[ً-ْٰـ]")
_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})

# Gurmukhi: drop the nukta so ਖ਼/ਖ, ਜ਼/ਜ, ਸ਼/ਸ match either spelling.
_PA_MAP = str.maketrans({"ਖ਼": "ਖ", "ਗ਼": "ਗ", "ਜ਼": "ਜ",
                         "ਫ਼": "ਫ", "ਲ਼": "ਲ", "ਸ਼": "ਸ"})
_PA_NUKTA = "਼"

_CONNECTORS = {"and", "&", "و", "ਅਤੇ", "ਤੇ", "和", "跟", "或", "与", "及", "et", "y", "or", "ou", "o"}

# Traditional -> Simplified, for every Traditional form of a character in the zh phrase
# lists, plus common characters in replies. Built in so there is no extra dependency.
_T2S = str.maketrans({
    "發": "发", "髮": "发", "燒": "烧", "殺": "杀", "傷": "伤", "頭": "头", "視": "视", "難": "难",
    "腫": "肿", "紅": "红", "膿": "脓", "寶": "宝", "絕": "绝", "慮": "虑", "潰": "溃", "濕": "湿",
    "衛": "卫", "塊": "块", "沒": "没", "會": "会", "個": "个", "這": "这", "們": "们", "麼": "么",
    "嗎": "吗", "時": "时", "覺": "觉", "醫": "医", "幫": "帮", "結": "结", "來": "来", "點": "点",
    "說": "说", "對": "对", "為": "为", "無": "无", "喫": "吃", "東": "东", "還": "还",
    "劇": "剧", "厲": "厉", "暈": "晕", "氣": "气", "滲": "渗", "熱": "热", "過": "过", "睏": "困",
    "著": "着", "體": "体", "嬰": "婴", "兒": "儿", "給": "给", "話": "话", "電": "电", "簡": "简",
    "訊": "讯", "別": "别", "傳": "传", "親": "亲", "媽": "妈", "愛": "爱", "憂": "忧", "鬱": "郁",
    "緒": "绪", "護": "护", "陣": "阵", "腳": "脚", "癢": "痒", "嚴": "严", "壓": "压", "瘋": "疯",
    "邊": "边", "現": "现", "開": "开", "關": "关", "長": "长", "張": "张", "樣": "样", "讓": "让",
    "應": "应", "該": "该", "勁": "劲", "臉": "脸", "見": "见", "聽": "听", "從": "从", "後": "后",
    # round 6: characters in the new self-harm and danger-sign phrases
    "悶": "闷", "識": "识", "癇": "痫", "驚": "惊", "遠": "远", "義": "义", "輕": "轻", "攢": "攒",
    "藥": "药", "癲": "癫", "脹": "胀", "條": "条", "腦": "脑", "擔": "担",
})
_COMBINING = range(0x0300, 0x0370)


def _fold_latin_accents(text: str) -> str:
    """Drop accents on a-z only (é -> e, ñ -> n). Gurmukhi, Arabic and Chinese are untouched."""
    out: list[str] = []
    base = ""
    for ch in unicodedata.normalize("NFD", text):
        if ord(ch) in _COMBINING:
            if "a" <= base <= "z":
                continue
        else:
            base = ch
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def normalize_digits(text: str) -> str:
    return text.translate(_DIGIT_MAP)


def normalize(text: str) -> str:
    """Normalize for phrase matching. Applied the same way to replies and to phrase lists.

    NFKC first, so full-width letters (ｆｅｖｅｒ), ligatures and circled digits (①) read as plain text.
    """
    text = unicodedata.normalize("NFKC", text)
    text = normalize_digits(text)
    text = text.replace("’", "'").replace("‘", "'")
    text = text.casefold()
    text = _fold_latin_accents(text)
    text = text.translate(_T2S)
    text = _AR_DIACRITICS.sub("", text).translate(_AR_MAP)
    text = text.replace(_PA_NUKTA, "")
    text = unicodedata.normalize("NFD", text).replace(_PA_NUKTA, "")
    text = unicodedata.normalize("NFC", text).translate(_PA_MAP)
    return re.sub(r"\s+", " ", text).strip()


_LATIN_LANGUAGES = ("en", "fr", "es")


def detect_language(text: str, fallback: str) -> str:
    """Script-based detection; fall back to her registered language.

    Latin script can't tell English from French or Spanish, so a Latin-script
    reply is reported in her registered language (or English if that isn't Latin).
    """
    counts = {"pa": 0, "zh": 0, "ar": 0, "en": 0}
    for ch in text:
        cp = ord(ch)
        if 0x0A00 <= cp <= 0x0A7F:
            counts["pa"] += 1
        elif 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF:
            counts["zh"] += 1
        elif 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F:
            counts["ar"] += 1
        elif ch.isascii() and ch.isalpha():
            counts["en"] += 1
    best = max(counts, key=counts.get)
    if counts[best] == 0:
        return fallback
    if best == "en":
        return fallback if fallback in _LATIN_LANGUAGES else "en"
    return best


# Answer formats accepted only here, never in normalize(): "1)", "#2", "option 3",
# "opción 3", keycap emoji ("3️⃣") and, as the whole reply, Chinese numerals 零 to 六.
_KEYCAP = re.compile("([0-9])\ufe0f?\u20e3")
_OPTION_WORD = re.compile(r"(?:^|(?<=[\s,]))(?:option|opcion|opción)\s*")
_HASH = re.compile(r"#\s*(?=\d)")
_PAREN = re.compile(r"(?<=\d)\s*\)")
_ZH_NUMERALS = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6}


def _plain_digits(text: str) -> str:
    """Circled, superscript and other digit forms (①, ², ❶) become 0-9, so int() never fails on them."""
    return "".join(str(unicodedata.digit(ch)) if not ch.isdecimal() and unicodedata.digit(ch, None) is not None
                   else ch for ch in text)


def _clean_answer(text: str) -> str:
    cleaned = normalize_digits(_plain_digits(unicodedata.normalize("NFKC", text))).strip().casefold()
    whole = cleaned.strip(" .。!！?？")
    if whole in _ZH_NUMERALS:
        return str(_ZH_NUMERALS[whole])
    cleaned = _KEYCAP.sub(r"\1", cleaned)
    cleaned = _OPTION_WORD.sub("", cleaned)
    cleaned = _HASH.sub("", cleaned)
    cleaned = _PAREN.sub("", cleaned)
    # Punctuation, brackets, emoji and emoticons around the numbers are ignored: "1!", "(1)", "1 :(".
    cleaned = "".join(" " if unicodedata.category(ch)[0] in "PS" else ch for ch in cleaned)
    # Chinese connectors are written without spaces: "1和2".
    return re.sub(r"([\u3400-\u9fff])", r" \1 ", cleaned)


def parse_numbers(text: str, allowed: range, lenient: bool = False) -> list[int] | None:
    """Return the numbers if the reply is only numbers (plus separators and 'and').

    '1, 4', '1 and 4', '١ و ٤', '1和4', '1 o 4' and '14' (for single-digit codes) all give [1, 4].
    So do '1) 4)', '(1) (4)', '#1 #4', 'option 1', '1️⃣ 4️⃣', '①④' and '1! 4 :('; a lone '三' gives [3].
    Returns None for anything else, so free text goes to triage instead.
    lenient=True drops numbers outside `allowed` when at least one non-zero allowed number
    remains ('1, 7' gives [1]), so a valid danger sign is never thrown away over a typo.
    Never raises.
    """
    cleaned = _clean_answer(text)
    if not cleaned:
        return None
    tokens = [t for t in re.split(r"[\s,.;/+&\-،、，。]+", cleaned) if t]
    tokens = [t for t in tokens if t not in _CONNECTORS]
    if not tokens or not all(t.isdecimal() and t.isascii() for t in tokens):
        return None
    numbers: list[int] = []
    rejected = False
    for token in tokens:
        # '14' with single-digit codes means 1 and 4.
        digits = [int(d) for d in token] if max(allowed) < 10 and len(token) > 1 else [int(token)]
        for n in digits:
            if n not in allowed:
                rejected = True
            elif n not in numbers:
                numbers.append(n)
    if rejected and not (lenient and any(n != 0 for n in numbers)):
        return None
    return numbers


def parse_single_option(text: str, options: range = range(1, 5)) -> int | None:
    numbers = parse_numbers(text, options)
    if numbers and len(numbers) == 1:
        return numbers[0]
    return None
