"""Find items by what the owner typed or said, fast on a list of 10,000+ items. Pure, no DB (callers pass rows).

Matches each word asked for against the words of an item's name, brand and category, best match wins per word:
  exact word                     "stabilizer"  = "stabilizer"
  start of a word (typing)       "stabi"       -> "stabilizer"
  short form saved               "stabilizer"  -> "Stab 1KVA", "Stblzr 4KVA"  (saved word starts the asked one, or
                                                  its letters are all in it in order with the same first letter)
  short form asked               "stblzr", "ckt brkr", "ext brd" -> "Stabilizer", "Circuit breaker", "Extension board"
  same sound / other spelling    "stabiliser" = "stabilizer"; Hindi/Tamil/Telugu speech "स्टेबलाइजर" (translit
                                  skeletons: sounds Indian scripts and English spellings mix up are folded together)
  one or two letters wrong       "stablizer", "stabilzer"
Numbers (sizes, models) only match the same number, or one being typed ("5" -> "5", "50"). Every word asked for has
to match something; items matching more words, more exactly, come first.

The words of all items are indexed once per item list (cached in this process while the list is unchanged), and each
query scores only the distinct words of the list (a few thousand even for 10,000 items), so a search takes a few ms.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache

from app.engines import matching
from app.translit import skeleton

EXACT, PREFIX, SAVED_SHORT, ASKED_SHORT, SOUND, TYPO, SOUND_PART = 10.0, 8.0, 7.0, 6.5, 7.5, 5.0, 4.0
_WORD = re.compile(r"\d+(?:[.,]\d+)?|[a-zऀ-෿]+")
FILLER = {"and", "of", "the", "for", "with", "aur", "ka", "ki", "ke", "wala", "wali", "item", "items"}


@lru_cache(maxsize=200_000)
def words(text: str) -> tuple[str, ...]:
    """'Stblzr 4KVA V-Guard' -> ('stblzr', '4', 'kva', 'v', 'guard'): matching's own words (units unified, "06" ->
    "6"), keeping 'pcs'/'no' words out, plus plain singulars ("bulbs" -> "bulb")."""
    out = []
    for w in matching._words(text):
        if len(w) > 3 and w.endswith("s") and not w.endswith("ss") and w.isascii() and w.isalpha():
            w = w[:-1]
        out.append(w)
    return tuple(out)


@lru_cache(maxsize=100_000)
def _skel(w: str) -> str:
    return skeleton(w) if not w[0].isdigit() else w


def _subseq(short: str, long: str) -> bool:
    """Every letter of `short` in `long`, in order, the first letters equal: 'stblzr' in 'stabilizer'."""
    if not short or not long or short[0] != long[0] or len(short) > len(long):
        return False
    it = iter(long)
    return all(ch in it for ch in short)


def _close(a: str, b: str) -> bool:
    """One letter wrong, missing, extra or two swapped (two for long words): 'stablizer' ~ 'stabilizer'."""
    la, lb = len(a), len(b)
    limit = 2 if min(la, lb) >= 8 else 1
    if min(la, lb) < 4 or abs(la - lb) > limit or a[0] != b[0]:
        return False
    prev2, prev = None, list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = a[i - 1] != b[j - 1]
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        if min(cur) > limit:
            return False
        prev2, prev = prev, cur
    return prev[lb] <= limit


def word_score(q: str, t: str, last: bool = False) -> float:
    """How well the asked word q fits the item's word t (0 = not at all). last: q is the word being typed."""
    if q == t:
        return EXACT
    if q[0].isdigit() or t[0].isdigit():
        return PREFIX if last and t.startswith(q) and q[0].isdigit() else 0.0
    if t.startswith(q) and (len(q) >= 2 or last):
        return PREFIX - (0.5 if len(q) < 3 else 0)
    latin = q.isascii() and t.isascii()
    if latin:
        if len(t) >= 3 and q.startswith(t):
            return SAVED_SHORT  # saved as "stab", asked "stabilizer"
        if len(t) >= 3 and _shortform(t) and _subseq(t, q) and len(t) * 2 >= len(_vowelless(q)):
            return SAVED_SHORT - 0.5  # saved as "stblzr" / "brkr"
        if len(q) >= 3 and _shortform(q) and _subseq(q, t) and len(q) * 2 >= len(_vowelless(t)):
            return ASKED_SHORT  # asked "stblzr" / "brd"
    sq, st = _skel(q), _skel(t)
    if len(sq) >= 3 and sq == st:
        return SOUND
    if latin and _close(q, t):
        return TYPO
    if len(sq) >= 3 and len(st) >= 2:
        if min(len(sq), len(st)) >= 5 and _close(sq, st):
            return SOUND_PART
        if last and len(st) >= 3 and st.startswith(sq):
            return SOUND_PART
        short = len(t) >= 3 and (not t.isascii() or _shortform(t))  # "ckt", "brd": written short
        if short and _subseq(st, sq) and len(st) * 2 >= len(sq):  # spoken "circuit" (krkt) ~ saved "ckt" (kt)
            return SOUND_PART
    return 0.0


def _shortform(w: str) -> bool:
    """Written the short way, vowels left out: "stblzr", "brkr", "ckt" (not a word like "cri" or "tap")."""
    return len(re.findall(r"[aeiou]", w[1:])) <= len(w) // 4


def _weight(w: str) -> float:
    return 0.5 if w[0].isdigit() else min(len(w), 8) / 8


def _vowelless(w: str) -> str:
    return w[0] + re.sub(r"[aeiou]", "", w[1:])


@dataclass
class Hit:
    id: int
    name: str
    score: float


class Index:
    """Words of one shop's item list -> items. rows = (id, name, brand, category)."""

    def __init__(self, rows):
        self.names: dict[int, str] = {}
        self.item_words: dict[int, tuple[str, ...]] = {}
        self.by_word: dict[str, set[int]] = {}
        self.by_extra: dict[str, set[int]] = {}  # brand / category words: only whole or typed-start matches count
        for item_id, name, brand, category in rows:
            ws = words(name)
            extra = tuple(w for w in words(" ".join(filter(None, (brand, category)))) if w not in ws)
            self.names[item_id] = name
            self.item_words[item_id] = ws + extra
            for w in ws:
                self.by_word.setdefault(w, set()).add(item_id)
            for w in extra:
                self.by_extra.setdefault(w, set()).add(item_id)
        self.lower = {i: n.lower() for i, n in self.names.items()}

    def search(self, query: str, limit: int = 12, miss: bool = True) -> list[Hit]:
        """Best items first. miss: with 3+ words asked, items matching all but one may come when none match all."""
        q = " ".join((query or "").split())[:80]
        asked = [w for w in words(q) if w not in FILLER]
        if not asked:
            return []
        typing = not query.endswith(" ")
        per_word: list[dict[int, float]] = []
        for n, w in enumerate(asked):
            last = typing and n == len(asked) - 1
            fits: dict[int, float] = {}
            for vocab, least in ((self.by_word, 0.1), (self.by_extra, PREFIX - 0.5)):
                for t, ids in vocab.items():
                    s = word_score(w, t, last)
                    if s >= least:  # brand "CRI" is no short form of "circuit"
                        for i in ids:
                            if s > fits.get(i, 0):
                                fits[i] = s
            per_word.append(fits)
        ids = set(per_word[0])
        for fits in per_word[1:]:
            ids &= fits.keys()
        if not ids and miss and len(asked) >= 3:  # "stabilizer 5 kva for shop": let one word miss
            counts: dict[int, int] = {}
            for fits in per_word:
                for i in fits:
                    counts[i] = counts.get(i, 0) + 1
            # sizes and long words never go missing: only a short word ("kva", "pro", "for") may
            must = [f for w, f in zip(asked, per_word, strict=True) if w[0].isdigit() or len(w) >= 5]
            ids = {i for i, c in counts.items() if c >= len(asked) - 1 and all(i in f for f in must)}
            weight = [_weight(w) for w in asked]  # missing "4" matters less than missing "stabilizer"
            per_word = [{i: s * wt for i, s in f.items()} for f, wt in zip(per_word, weight, strict=True)]
        low = q.lower()
        hits = []
        for i in ids:
            s = sum(f.get(i, 0) for f in per_word)
            name = self.lower[i]
            if name == low:
                s += 50
            elif name.startswith(low):
                s += 5
            elif low in name:
                s += 2
            s -= len(self.item_words[i]) * 0.05  # fewer other words = closer to what was asked
            hits.append(Hit(i, self.names[i], s))
        hits.sort(key=lambda h: (-h.score, len(h.name), h.name.lower()))
        return hits[:limit]


_CACHE: OrderedDict[tuple[int, int], Index] = OrderedDict()
_LOCK = threading.Lock()
_KEEP = 32  # shops whose index stays in memory


def index_for(business_id: int, rows: list[tuple]) -> Index:
    """The index of these rows, reused while the shop's item list is the same."""
    stamp = (business_id, hash(tuple(rows)))
    with _LOCK:
        idx = _CACHE.get(stamp)
        if idx is not None:
            _CACHE.move_to_end(stamp)
            return idx
    idx = Index(rows)
    with _LOCK:
        for k in [k for k in _CACHE if k[0] == business_id]:
            del _CACHE[k]
        _CACHE[stamp] = idx
        while len(_CACHE) > _KEEP:
            _CACHE.popitem(last=False)
    return idx


def rows_of(db, business_id: int) -> list[tuple]:
    from sqlalchemy import select

    from app.models import Item

    return [tuple(r) for r in db.execute(
        select(Item.id, Item.name, Item.brand, Item.category)
        .where(Item.business_id == business_id, Item.active.is_(True)).order_by(Item.id))]


def find(db, business_id: int, query: str, limit: int = 12) -> list[Hit]:
    return index_for(business_id, rows_of(db, business_id)).search(query, limit)


@lru_cache(maxsize=8)
def _names_index(names: tuple[str, ...]) -> Index:
    return Index([(n, name, None, None) for n, name in enumerate(names)])


def candidates(names: list[str], query: str, limit: int = 5) -> list[str]:
    """Names that may be meant by these finished words (every word matches), best first."""
    letters = [w for w in words(query) if not w[0].isdigit() and w not in FILLER]
    if not letters or all(len(w) < 3 for w in letters):
        return []  # "ko", "do": too short to say anything
    return [h.name for h in _names_index(tuple(names)).search(query + " ", limit=limit, miss=False)]


def best(names: list[str], query: str) -> str:
    """The one name these words clearly mean, or "" (two close ones = ask, don't guess). For voice / spoken lists."""
    letters = [w for w in words(query) if not w[0].isdigit() and w not in FILLER]
    if not letters or all(len(w) < 3 for w in letters):
        return ""
    hits = _names_index(tuple(names)).search(query + " ", limit=2, miss=False)
    if not hits:
        return ""
    if len(hits) == 1 or hits[0].score - hits[1].score >= 40:  # one fits, or it is that item's full name
        return hits[0].name
    return ""


def relevant(names: list[str], text: str, limit: int = 300) -> list[str]:
    """Up to `limit` names, the ones that fit the words of `text` first (what the AI is told the shop sells: with
    10,000 items the first 300 alphabetically would rarely be the ones said)."""
    out: list[str] = []
    seen: set[str] = set()
    for w in dict.fromkeys(w for w in words(text) if not w[0].isdigit() and len(w) >= 3 and w not in FILLER):
        for n in candidates(names, w, 20):
            if n not in seen:
                seen.add(n)
                out.append(n)
    for n in names:
        if len(out) >= limit:
            break
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out[:limit]
