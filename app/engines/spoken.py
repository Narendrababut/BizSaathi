"""A spoken list of goods -> bill lines. Pure: no DB, no AI.

"sugar 2 kg rice 5 kg", "2 cement bag 1 paint bucket", "cement 10 bags at 380, sand 2 tons", "चीनी 2 किलो चावल 5
किलो", "சர்க்கரை 2 கிலோ அரிசி 5 கிலோ", "sugar 2 into 45" (voice._clean already made that "2 x 45").
Item names are looked up in the shop's own item list (same item key, plural "bags" = "bag", every said word inside one
item's name, or the sound of a Hindi/Tamil/Telugu word against a Latin-script name). Rates are only copied when they
were said ("x 45", "at 45", "45 rupees", "45 each"); a line without one takes the item list's price later
(lines.fill_from_items). Numbers are copied, never worked out: no line total is divided.
Used by web/voice.py before any customer lookup, so a list of goods is never taken for a customer's name."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from app.engines import item_search, matching
from app.i18n import normalize_digits
from app.translit import is_latin, skeleton

MAX_LINES = 30

# number words (1-10, halves): only taken as a number when a unit or a name follows ("do bag cement", not "de do")
NUM_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9", "ten": "10", "half": "0.5", "a": "", "an": "",
    "ek": "1", "do": "2", "teen": "3", "char": "4", "chaar": "4", "panch": "5", "paanch": "5", "chhe": "6",
    "che": "6", "saat": "7", "aath": "8", "nau": "9", "das": "10", "aadha": "0.5", "adha": "0.5", "dedh": "1.5",
    "dhai": "2.5", "derh": "1.5",
    "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5", "पाँच": "5", "छह": "6", "छः": "6", "सात": "7",
    "आठ": "8", "नौ": "9", "दस": "10", "आधा": "0.5", "डेढ़": "1.5", "ढाई": "2.5",
    "ஒன்று": "1", "ஒரு": "1", "இரண்டு": "2", "ரெண்டு": "2", "மூன்று": "3", "நான்கு": "4", "ஐந்து": "5",
    "ஆறு": "6", "ஏழு": "7", "எட்டு": "8", "ஒன்பது": "9", "பத்து": "10", "அரை": "0.5",
    "ఒకటి": "1", "ఒక": "1", "రెండు": "2", "మూడు": "3", "నాలుగు": "4", "ఐదు": "5", "ఆరు": "6", "ఏడు": "7",
    "ఎనిమిది": "8", "తొమ్మిది": "9", "పది": "10", "అర": "0.5",
}
NUM_WORDS = {k: v for k, v in NUM_WORDS.items() if v}

# unit words said after a quantity -> how the bill writes them
UNITS = {
    "kg": "kg", "kgs": "kg", "kilo": "kg", "kilos": "kg", "kilogram": "kg", "kilograms": "kg", "किलो": "kg",
    "किग्रा": "kg", "கிலோ": "kg", "కిలో": "kg", "కిలోలు": "kg",
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g", "ग्राम": "g", "கிராம்": "g", "గ్రాము": "g",
    "గ్రాములు": "g",
    "l": "l", "ltr": "l", "ltrs": "l", "litre": "l", "litres": "l", "liter": "l", "liters": "l", "लीटर": "l",
    "லிட்டர்": "l", "లీటర్": "l", "లీటర్లు": "l", "ml": "ml",
    "pc": "pcs", "pcs": "pcs", "piece": "pcs", "pieces": "pcs", "nos": "pcs", "nag": "pcs", "पीस": "pcs",
    "नग": "pcs", "பீஸ்": "pcs", "பீசு": "pcs", "పీస్": "pcs", "పీసులు": "pcs",
    "bag": "bag", "bags": "bag", "bori": "bag", "boriya": "bag", "katta": "bag", "sack": "bag", "sacks": "bag",
    "बोरी": "bag", "कट्टा": "bag", "बैग": "bag", "மூட்டை": "bag", "பை": "bag", "బస్తా": "bag", "బస్తాలు": "bag",
    "packet": "packet", "packets": "packet", "pkt": "packet", "pack": "packet", "packs": "packet",
    "पैकेट": "packet", "பாக்கெட்": "packet", "ప్యాకెట్": "packet", "ప్యాకెట్లు": "packet",
    "box": "box", "boxes": "box", "carton": "box", "cartons": "box", "dabba": "box", "डिब्बा": "box",
    "डिब्बे": "box", "டப்பா": "box", "பெட்டி": "box", "డబ్బా": "box",
    "dozen": "dozen", "darjan": "dozen", "दर्जन": "dozen", "டஜன்": "dozen", "డజను": "dozen",
    "ton": "ton", "tons": "ton", "tonne": "ton", "tonnes": "ton", "टन": "ton", "டன்": "ton", "టన్ను": "ton",
    "quintal": "quintal", "क्विंटल": "quintal",
    "meter": "m", "meters": "m", "metre": "m", "metres": "m", "mtr": "m", "mtrs": "m", "मीटर": "m",
    "மீட்டர்": "m", "మీటర్": "m", "feet": "ft", "ft": "ft", "foot": "ft", "फुट": "ft",
    "roll": "roll", "rolls": "roll", "bundle": "bundle", "bundles": "bundle", "bottle": "bottle",
    "bottles": "bottle", "can": "can", "cans": "can", "tin": "tin", "tins": "tin", "bucket": "bucket",
    "buckets": "bucket", "set": "set", "sets": "set", "pair": "pair", "pairs": "pair", "sheet": "sheet",
    "sheets": "sheet", "length": "length", "lengths": "length", "coil": "coil", "coils": "coil",
}
# said next to a number, that number is a rate: "x 45", "at 45", "rs 45", "45 rupees", "45 each", "45 ka"
RATE_BEFORE = {"x", "*", "@", "at", "rate", "price", "rs", "rs.", "₹", "inr", "for", "दाम", "रेट", "விலை", "ధర"}
RATE_AFTER = {"rupees", "rupee", "rupaye", "rupay", "rupiya", "rs", "each", "ka", "ki", "ke", "wala", "waala",
              "wale", "रुपये", "रुपए", "रुपया", "रु", "का", "की", "के", "वाला", "ரூபாய்", "ரூ", "రూపాయలు", "రూ",
              "per", "/-"}
# separators between lines
SEPS = {",", ";", "and", "aur", "or", "plus", "phir", "then", "also", "और", "तथा", "फिर", "மற்றும்", "அப்புறம்",
        "మరియు", "తర్వాత", "&"}
# sizes in item names, never a quantity: "stabilizer 4 kva 2" = 2 of the 4 kVA one
SIZES = {"kva", "kw", "w", "watt", "watts", "a", "amp", "amps", "ampere", "v", "volt", "volts", "hp", "ah", "mah",
         "sqmm", "mm", "inch", "core"}
# words that carry no goods: dropped
FILLER = {"the", "of", "please", "plz", "add", "put", "write", "likho", "likh", "jodo", "dalo", "daalo", "karo",
          "kar", "do", "dena", "de", "diya", "diye", "give", "gave", "sold", "sell", "becha", "bechi", "bech", "le",
          "lo", "liya", "chahiye", "chaiye", "want", "need", "mein", "me", "in", "bill", "order", "items", "item",
          "list", "with", "each", "per", "piece", "only", "total", "is", "are", "also", "naya", "new",
          "लिखो", "जोड़ो", "डालो", "करो", "दो", "दे", "दिया", "दिए", "बेचा", "लो", "लिया", "चाहिए", "में", "बिल",
          "ऑर्डर", "सामान", "சேர்", "போடு", "கொடு", "குடு", "பில்", "వేయి", "ఇవ్వు", "బిల్లు", "కావాలి"}


@dataclass
class Line:
    name: str  # the item list's own name when matched, else as said
    qty: str = ""
    unit: str = ""  # as said ("kg", "bag"), short form
    rate: str = ""  # rupees as said, "" when not said
    item: str = ""  # the matched item's name ("" = not in the item list)
    said_unit: str = ""  # the unit said, kept for an item too ("gas 5 kg" = 5 kg of a cylinder, not 5 cylinders)
    counted: bool = False  # a quantity was said (not the "1" put in for a name alone)
    maybe: bool = False  # not one sure item, but items in the list fit the words ("stabilizer": 12 of them)


@dataclass
class Spoken:
    lines: list[Line] = field(default_factory=list)

    @property
    def known(self) -> bool:
        """Every line is an item from the list or has its price said: nothing for the AI to add."""
        return bool(self.lines) and all(ln.item or ln.rate for ln in self.lines)

    @property
    def listed(self) -> bool:
        """Every line is an item from the list, has its price said, or fits items in the list (the owner picks
        which one on the form): the AI has nothing to add."""
        return bool(self.lines) and all(ln.item or ln.rate or ln.maybe for ln in self.lines)

    @property
    def goods(self) -> bool:
        """Looks like goods, not a name and an amount: an item from the list, or a quantity with a unit."""
        return any(ln.item or ln.unit or ln.maybe for ln in self.lines)

    @property
    def counted(self) -> bool:
        """Every line has its quantity said: "sugar 2 rice 5", not words with "and" between them."""
        return bool(self.lines) and all(ln.counted for ln in self.lines)


def _sing(w: str) -> str:
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


def _words_of(name: str) -> list[str]:
    return [_sing(w) for w in matching.key(name).split()]


def match_item(words: list[str], names: list[str], fuzzy: bool = True) -> str:
    """The item (as stored) these said words mean, or "". Only a sure answer: two items that fit = none.
    fuzzy: also short forms, other spellings and sounds ("stabiliser" / "स्टेबलाइजर" -> "Stblzr 4KVA") when only
    one item clearly fits (engines/item_search.best)."""
    said = " ".join(words).strip()
    if not said:
        return ""
    low = said.lower()
    for n in names:
        if n.lower() == low:
            return n
    sw = _words_of(said)
    if not sw:
        return ""
    k = " ".join(sorted(sw))
    same = [n for n in names if " ".join(sorted(_words_of(n))) == k]
    if len(same) == 1:
        return same[0]
    if is_latin(said):
        letters = [w for w in sw if not w[0].isdigit()]
        code = any(re.search(r"[A-Za-z]", w) and re.search(r"\d", w) for w in said.split())  # R32, M10
        if not code and (not letters or all(len(w) < 3 for w in letters)):
            return ""
        inside = [n for n in names if set(sw) <= set(_words_of(n))]
        if inside:  # one name has every word said, and no short form / other spelling fits too ("Stab 1KVA")
            sure = len(inside) == 1 and (not fuzzy or len(item_search.candidates(names, said, 2)) < 2)
            return inside[0] if sure else ""
        return item_search.best(names, said) if fuzzy else ""
    return _sound(said, names) or (item_search.best(names, said) if fuzzy else "")


def _sound(said: str, names: list[str]) -> str:
    """A Hindi/Tamil/Telugu word against Latin-script names by sound, only when one name is clearly closest."""
    target = skeleton("".join(said.split()))
    if len(target) < 3:
        return ""
    scored = []
    for n in names:
        words = n.split()
        opts = {skeleton("".join(words)), skeleton(words[0]) if words else ""}
        best = max((SequenceMatcher(None, target, o).ratio() for o in opts if len(o) >= 3), default=0)
        if best >= 0.8:
            scored.append((best, n))
    scored.sort(key=lambda p: -p[0])
    if len(scored) == 1 or (len(scored) > 1 and scored[0][0] - scored[1][0] >= 0.1):
        return scored[0][1]
    return ""


_NUM = re.compile(r"^\d+(?:\.\d+)?$")


def _tokens(text: str) -> list[str]:
    t = normalize_digits(text or "")
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)  # 1,250 -> 1250
    t = re.sub(r"(\d)(?=[^\d\s.,])", r"\1 ", t)  # 2kg -> 2 kg, 45rs -> 45 rs
    t = re.sub(r"(?<![^\s])([A-Za-z]{1,3})(?=\d+\b)", lambda m: m.group(1) if m.group(1).lower() not in RATE_BEFORE
               else m.group(1) + " ", t)  # model codes stay whole (R32, M10); x45 / rs45 -> x 45 / rs 45
    t = re.sub(r"(?<=[^\d\s.,₹A-Za-z])(?=\d)", " ", t)  # other scripts glued to a number, ₹45 stays
    t = re.sub(r"₹\s*", "₹ ", t)
    t = re.sub(r"([,;&])", r" \1 ", t)
    t = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", t)  # sentence dots, keep 2.5
    return [w for w in t.split() if w]


@dataclass
class _Tok:
    kind: str  # num | sep | word
    text: str
    unit: str = ""
    rate: bool = False  # a rate word was next to this number


def _lex(text: str) -> list[_Tok]:
    raw = _tokens(text)
    toks: list[_Tok] = []
    i = 0
    while i < len(raw):
        w, low = raw[i], raw[i].lower()
        nxt = raw[i + 1].lower() if i + 1 < len(raw) else ""
        if _NUM.match(w) and nxt in SIZES:  # "4 kva", "9 w", "32 amp": the item's size, part of its name
            toks.append(_Tok("word", w + raw[i + 1]))
            i += 2
            continue
        if low in SEPS:
            toks.append(_Tok("sep", w))
        elif _NUM.match(w) or (low in NUM_WORDS and nxt and (nxt in UNITS or (nxt not in SEPS and nxt not in FILLER
                                                                            and not _NUM.match(nxt)))):
            num = w if _NUM.match(w) else NUM_WORDS[low]
            tok = _Tok("num", num, rate=bool(toks) and toks[-1].kind == "rate")
            if tok.rate:
                toks.pop()
            if nxt in UNITS:
                tok.unit = UNITS[nxt]
                i += 1
            elif nxt in RATE_AFTER:
                tok.rate = True
                i += 1
            toks.append(tok)
        elif low in RATE_BEFORE:
            toks.append(_Tok("rate", w))
        elif low in FILLER or low in RATE_AFTER:
            pass
        else:
            toks.append(_Tok("word", w))
        i += 1
    return [t for t in toks if t.kind != "rate"]


def _chunks(words: list[str], names: list[str]) -> list[tuple[str, str]]:
    """A run of words -> [(said text, item name or "")]: known items found longest first, the rest kept together."""
    out: list[tuple[str, str]] = []
    loose: list[str] = []
    i = 0
    while i < len(words):
        for j in range(min(len(words), i + 5), i, -1):
            if item := match_item(words[i:j], names):
                if loose:
                    out.append((" ".join(loose), match_item(loose, names)))
                    loose = []
                out.append((" ".join(words[i:j]), item))
                i = j
                break
        else:
            loose.append(words[i])
            i += 1
    if loose:
        out.append((" ".join(loose), match_item(loose, names)))
    return out


def parse(text: str, names: list[str] | None = None) -> Spoken:
    """What was said -> lines. Lines without a name are dropped; a line without a quantity gets "1"."""
    names = list(names or [])
    toks = _lex(text)
    # words between numbers/separators become name chunks
    elems: list[tuple[str, object]] = []
    run: list[str] = []
    for t in toks + [_Tok("sep", "")]:
        if t.kind == "word":
            run.append(t.text)
            continue
        if run:
            elems += [("name", c) for c in _chunks(run, names)]
            run = []
        elems.append((t.kind, t))
    first = next((k for k, _ in elems if k != "sep"), "")
    qty_first = first == "num"
    lines: list[Line] = []
    cur: Line | None = None
    pending: _Tok | None = None  # a quantity said before its name

    def push():
        nonlocal cur
        if cur is not None and cur.name:
            lines.append(cur)
        cur = None

    for idx, (kind, e) in enumerate(elems):
        nxt = elems[idx + 1][0] if idx + 1 < len(elems) else "sep"
        if kind == "sep":
            push()
            continue
        if kind == "name":
            said, item = e
            if not item and said.lower() in UNITS and cur is not None and cur.qty and not cur.unit:
                cur.unit = UNITS[said.lower()]  # "2 cement bag": the unit said after the name, not an item "bag"
                continue
            if cur is not None and (cur.qty or cur.item or item):
                push()
            if cur is None:
                cur = Line(name=item or said, item=item)
                if pending is not None:
                    cur.qty, cur.unit, pending = pending.text, pending.unit, None
            else:  # two loose chunks can't meet (they'd be one), so this only joins words to a loose name
                cur.name = f"{cur.name} {said}"
            continue
        n: _Tok = e  # a number
        if cur is None:
            if pending is not None and pending.unit == "" and n.rate:  # "2 x 45 sugar": odd, keep the qty
                continue
            pending = n
            continue
        if n.rate and cur.qty and not cur.rate:
            cur.rate = n.text
        elif not cur.qty and not (n.rate and not qty_first and not n.unit):
            cur.qty, cur.unit = n.text, n.unit
        elif not cur.qty:
            cur.qty, cur.rate = "1", n.text
        elif not cur.rate and not n.unit and (not qty_first or nxt != "name"):
            cur.rate = n.text  # "sugar 2 kg 45" / "10 cement bags 380"
        else:
            push()
            pending = n
    push()
    out = []
    for ln in lines[:MAX_LINES]:
        ln.counted = bool(ln.qty)
        ln.qty = ln.qty or "1"
        ln.said_unit = ln.unit
        if ln.item:
            ln.unit = ""  # the item list knows its unit
        else:
            ln.maybe = bool(item_search.candidates(names, ln.name, 1))
        out.append(ln)
    return Spoken(out)
