"""Name matching across scripts: "रमेश" / "ரமேஷ்" / "రమేష్" (what Hindi/Tamil/Telugu speech gives) vs "Ramesh"
(what the owner typed). Not a transliterator: each name becomes a rough consonant skeleton ("rmS") with sounds that
Indian scripts and English spellings mix up folded together (k/g, t/d, p/b/f, s/sh/ch/j/z, v/w). Used only to
SUGGEST customers; the owner always picks or confirms (never guess for money)."""

import difflib
import unicodedata

# consonant -> class letter. Vowels and signs are dropped (a leading vowel becomes "a").
_K, _T, _P, _S = "k", "t", "p", "s"
_DEVANAGARI = {
    "क": _K, "ख": _K, "ग": _K, "घ": _K, "ङ": "n", "च": _S, "छ": _S, "ज": _S, "झ": _S, "ञ": "n",
    "ट": _T, "ठ": _T, "ड": _T, "ढ": _T, "ण": "n", "त": _T, "थ": _T, "द": _T, "ध": _T, "न": "n",
    "प": _P, "फ": _P, "ब": _P, "भ": _P, "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
    "श": _S, "ष": _S, "स": _S, "ह": "", "क़": _K, "ख़": _K, "ग़": _K, "ज़": _S, "ड़": "r", "ढ़": "r", "फ़": _P,
    "ं": "n", "ँ": "n",
}
_TAMIL = {
    "க": _K, "ங": "n", "ச": _S, "ஞ": "n", "ட": _T, "ண": "n", "த": _T, "ந": "n", "ப": _P, "ம": "m",
    "ய": "y", "ர": "r", "ல": "l", "வ": "v", "ழ": "l", "ள": "l", "ற": "r", "ன": "n", "ஜ": _S, "ஷ": _S,
    "ஸ": _S, "ஹ": "", "ஶ": _S,
}
_TELUGU = {
    "క": _K, "ఖ": _K, "గ": _K, "ఘ": _K, "ఙ": "n", "చ": _S, "ఛ": _S, "జ": _S, "ఝ": _S, "ఞ": "n",
    "ట": _T, "ఠ": _T, "డ": _T, "ఢ": _T, "ణ": "n", "త": _T, "థ": _T, "ద": _T, "ధ": _T, "న": "n",
    "ప": _P, "ఫ": _P, "బ": _P, "భ": _P, "మ": "m", "య": "y", "ర": "r", "ఱ": "r", "ల": "l", "ళ": "l",
    "వ": "v", "శ": _S, "ష": _S, "స": _S, "హ": "", "ం": "n",
}
_INDIC = {**_DEVANAGARI, **_TAMIL, **_TELUGU}
_INDIC_VOWELS = set("अआइईउऊएऐओऔऋ" "அஆஇஈஉஊஎஏஐஒஓஔ" "అఆఇఈఉఊఎఏఐఒఓఔఋ")
# Latin: longest spelling first. "x" = ks.
_LATIN = [("chh", _S), ("ch", _S), ("sh", _S), ("kh", _K), ("gh", _K), ("th", _T), ("dh", _T), ("ph", _P),
          ("bh", _P), ("zh", "l"), ("ck", _K), ("x", _K + _S), ("q", _K), ("k", _K), ("g", _K), ("c", _K),
          ("t", _T), ("d", _T), ("p", _P), ("b", _P), ("f", _P), ("s", _S), ("j", _S), ("z", _S), ("w", "v"),
          ("v", "v"), ("m", "m"), ("n", "n"), ("y", "y"), ("r", "r"), ("l", "l"), ("h", "")]
_LATIN_VOWELS = set("aeiou")


def skeleton(word: str) -> str:
    """'Ramesh' -> 'rms', 'रमेश' -> 'rms', 'ரமேஷ்' -> 'rms'. Double letters collapse."""
    w = unicodedata.normalize("NFC", word.strip().lower())
    out: list[str] = []
    i = 0
    while i < len(w):
        ch = w[i]
        if i + 1 < len(w) and w[i:i + 2] in _INDIC:  # nukta forms (क़ = क + ़)
            out.append(_INDIC[w[i:i + 2]])
            i += 2
            continue
        if ch in _INDIC:
            out.append(_INDIC[ch])
        elif ch in _INDIC_VOWELS or ch in _LATIN_VOWELS:
            if not out:
                out.append("a")
        elif "a" <= ch <= "z":
            for spelling, cls in _LATIN:
                if w.startswith(spelling, i):
                    out.append(cls)
                    i += len(spelling)
                    break
            else:
                i += 1
            continue
        i += 1
    s = "".join(out)
    return "".join(c for j, c in enumerate(s) if j == 0 or c != s[j - 1])


def is_latin(text: str) -> bool:
    return all(ord(ch) < 0x250 for ch in text if ch.isalpha())


def sounds_like(spoken: str, names: list[str], limit: int = 3) -> list[str]:
    """Names (as stored) that sound like `spoken`, best first. Compares the whole name and its first word."""
    target = skeleton("".join(spoken.split()))
    if len(target) < 2:
        return []
    scored: list[tuple[float, str]] = []
    for name in names:
        words = name.split()
        options = {skeleton("".join(words))} | ({skeleton(words[0])} if words else set())
        best = max(difflib.SequenceMatcher(None, target, o).ratio() for o in options if o) if any(options) else 0
        if best >= 0.75:
            scored.append((best, name))
    scored.sort(key=lambda p: -p[0])
    return [n for _, n in scored[:limit]]
