"""Languages: script detection, Indic digit normalisation, and the message catalog lookup."""

import re

SUPPORTED = ("en", "hi", "ta", "te")
NAMES = {"en": "English", "hi": "हिंदी", "ta": "தமிழ்", "te": "తెలుగు"}
LANG_WORDS = {
    "en": ("english", "angrezi", "eng"),
    "hi": ("hindi", "हिंदी", "हिन्दी"),
    "ta": ("tamil", "தமிழ்"),
    "te": ("telugu", "తెలుగు"),
}

_SCRIPTS = (("hi", "ऀ", "ॿ"), ("ta", "஀", "௿"), ("te", "ఀ", "౿"))
_DIGITS = {}
for _base in (0x0966, 0x0BE6, 0x0C66):  # Devanagari, Tamil, Telugu digits
    for _i in range(10):
        _DIGITS[chr(_base + _i)] = str(_i)
_DIGIT_RE = re.compile("[" + "".join(_DIGITS) + "]")


def detect_script(text: str) -> str | None:
    """Language from the script of the letters, or None for Latin/digits only (English or Hinglish)."""
    counts = {lang: 0 for lang, _, _ in _SCRIPTS}
    for ch in text:
        for lang, lo, hi in _SCRIPTS:
            if lo <= ch <= hi:
                counts[lang] += 1
    lang, n = max(counts.items(), key=lambda kv: kv[1])
    return lang if n >= 2 else None


def normalize_digits(text: str) -> str:
    return _DIGIT_RE.sub(lambda m: _DIGITS[m.group(0)], text)


def match_language(word: str) -> str | None:
    w = word.strip().lower()
    for lang, words in LANG_WORDS.items():
        if w in words or w == lang:
            return lang
    return None


def tr(key: str, lang: str, **kw) -> str:
    from app.bot.strings import S

    entry = S[key]
    text = entry.get(lang) or entry["en"]
    return text.format(**kw) if kw else text
