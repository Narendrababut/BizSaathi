"""Owner message -> command. Deterministic parsing (English and Hinglish in English letters).
Week 4 adds voice notes and an AI fallback that must still produce one of these commands."""

import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime

from app.dates import split_leading_when, split_trailing_when
from app.money import AMOUNT_PATTERN, parse_amount


@dataclass
class Cmd:
    def to_dict(self) -> dict:
        d = {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in asdict(self).items()}
        return {"type": type(self).__name__, **d}


@dataclass
class Help(Cmd):
    pass


@dataclass
class Undo(Cmd):
    pass


@dataclass
class Dues(Cmd):
    pass


@dataclass
class Summary(Cmd):
    pass


@dataclass
class SetUpi(Cmd):
    vpa: str

@dataclass
class OwnerTask(Cmd):
    when: datetime
    text: str

@dataclass
class AddContact(Cmd):
    name: str
    phone: str

@dataclass
class Ledger(Cmd):
    name: str
    kind: str  # credit | payment
    amount: int  # paise
    note: str = ""

@dataclass
class Statement(Cmd):
    name: str
    explicit: bool = True  # False when the whole message was just a word that might be a name

@dataclass
class Remind(Cmd):
    name: str
    when: datetime | None = None

@dataclass
class Promise(Cmd):
    name: str
    when: datetime

@dataclass
class Limit(Cmd):
    name: str
    amount: int

@dataclass
class BillItem:
    name: str
    qty: str
    price: int

@dataclass
class Bill(Cmd):
    name: str
    items: list[BillItem] = field(default_factory=list)
    paid: bool = False

@dataclass
class Unknown(Cmd):
    text: str
    reason: str = ""


ALL = {c.__name__: c for c in (Help, Undo, Dues, Summary, SetUpi, OwnerTask, AddContact, Ledger, Statement,
                               Remind, Promise, Limit, Bill, Unknown)}


def from_dict(d: dict) -> Cmd:
    cls = ALL[d["type"]]
    kw = {}
    for f in fields(cls):
        v = d.get(f.name)
        if f.name == "when" and isinstance(v, str):
            v = datetime.fromisoformat(v)
        if f.name == "items" and v:
            v = [BillItem(**i) for i in v]
        kw[f.name] = v
    return cls(**kw)


PAY_WORDS = {"paid", "pay", "jama", "received", "recd", "rcvd", "returned", "wapas", "diye", "chukaya", "payment"}
CREDIT_WORDS = {"udhaar", "udhar", "credit", "baki", "baaki", "liya", "liye", "took", "gave", "diya", "le", "gaya"}
FILLER = {"ne", "ko", "se", "from", "to", "rs", "rs.", "inr", "₹", "ka", "ki", "ke", "has", "have", "by", "for"}
_AMT = re.compile(r"(?<![\w.])" + AMOUNT_PATTERN + r"(?![\w])", re.IGNORECASE)
_PHONE = re.compile(r"(\+?\d[\d\s\-]{8,}\d)\s*$")


def parse(text: str, now: datetime) -> Cmd:
    raw = " ".join(text.strip().split())
    t = raw.lower().rstrip(".!")
    if not t:
        return Unknown(raw)
    if t in ("help", "menu", "hi", "hello", "namaste", "madad", "?", "start"):
        return Help()
    if t in ("undo", "cancel last", "galat", "wrong"):
        return Undo()
    if t in ("dues", "due", "list", "baki", "baaki", "udhaar", "udhar", "all dues", "who owes", "khata"):
        return Dues()
    if t in ("summary", "today", "aaj", "hisab", "report"):
        return Summary()
    if m := re.fullmatch(r"upi\s*(?:id)?\s*:?\s*([\w.\-]{2,}@[a-z][a-z0-9]{1,})", t):
        return SetUpi(m.group(1))
    if m := re.fullmatch(r"remind\s+me\s+(.+)", raw, re.IGNORECASE):
        when, rest = split_leading_when(m.group(1), now)
        if when is None:
            rest_text, when = split_trailing_when(m.group(1), now)
            rest = re.sub(r"\s+(on|at|by)$", "", rest_text, flags=re.IGNORECASE)
            rest = re.sub(r"^(to|ki|ke)\s+", "", rest, flags=re.IGNORECASE)
        if when is None or not rest:
            return Unknown(raw, "when")
        return OwnerTask(when, rest)
    if m := re.fullmatch(r"remind\s+(.+)", raw, re.IGNORECASE):
        name, when = split_trailing_when(m.group(1), now)
        name = re.sub(r"\s+(on|at|by)$", "", name, flags=re.IGNORECASE)
        return Remind(name.strip(), when)
    if m := re.fullmatch(r"limit\s+(.+?)\s+(" + AMOUNT_PATTERN + r")", raw, re.IGNORECASE):
        amt = parse_amount(m.group(2))
        return Limit(m.group(1).strip(), amt) if amt else Unknown(raw, "amount")
    if m := re.fullmatch(r"(?:add|new|save|phone|number)\s+(?:customer\s+)?(.+?)\s*[:\-]?\s*" + _PHONE.pattern,
                         raw, re.IGNORECASE):
        return AddContact(m.group(1).strip(), m.group(2))
    if m := re.fullmatch(r"bill\s+(.+?)\s*:\s*(.+)", raw, re.IGNORECASE):
        return _parse_bill(m.group(1), m.group(2), raw)
    if m := re.fullmatch(r"(.+?)\s+(?:will\s+pay|promised?\s+to\s+pay|promised?|dega|degi|de\s+dega|de\s+degi)"
                         r"(?:\s+" + AMOUNT_PATTERN + r")?\s+(.+)", raw, re.IGNORECASE):
        _, when = split_trailing_when("x " + m.group(2), now)
        if when is None:
            return Unknown(raw, "when")
        return Promise(m.group(1).strip(), when)
    if m := re.fullmatch(r"(?:balance|account|hisab|khata|statement)\s+(?:of\s+)?(.+)", raw, re.IGNORECASE):
        return Statement(m.group(1).strip())
    if _AMT.search(raw):
        return _parse_ledger(raw)
    if len(raw) <= 60 and not any(ch.isdigit() for ch in raw):
        return Statement(raw, explicit=False)
    return Unknown(raw)


def _words(s: str) -> list[str]:
    return [w for w in s.split() if w.lower().strip(",.") not in FILLER]


def _parse_ledger(raw: str) -> Cmd:
    m = _AMT.search(raw)
    amount = parse_amount(m.group(0))
    if amount is None:
        return Unknown(raw, "amount")
    before, after = raw[: m.start()].strip(), raw[m.end():].strip()
    tokens = [w.lower().strip(",.") for w in raw.split()]
    kind = "payment" if any(w in PAY_WORDS for w in tokens) else "credit"
    kw = PAY_WORDS | CREDIT_WORDS
    name_words = [w for w in _words(before) if w.lower().strip(",.") not in kw]
    after_words = [w for w in _words(after) if w.lower().strip(",.") not in kw]
    if not name_words:
        # "received 500 from Ramesh"
        fm = re.search(r"\bfrom\s+(.+)$", after, re.IGNORECASE)
        if not fm:
            return Unknown(raw, "name")
        name_words, after_words = fm.group(1).split(), []
    return Ledger(" ".join(name_words), kind, amount, " ".join(after_words))


_ITEM = re.compile(
    r"^(?P<name>.+?)\s+(?:(?P<qty>\d+(?:\.\d+)?)\s*(?:kg|g|l|ltr|pc|pcs|nos)?\s*(?:x|\*|@)\s*)?"
    r"(?P<price>" + AMOUNT_PATTERN + r")$", re.IGNORECASE)


def _parse_bill(name: str, items_text: str, raw: str) -> Cmd:
    paid = False
    items_text = items_text.strip()
    if re.search(r"\s*\b(paid|cash)$", items_text, re.IGNORECASE):
        paid = True
        items_text = re.sub(r"[\s,]*\b(paid|cash)$", "", items_text, flags=re.IGNORECASE)
    items = []
    for part in re.split(r"[,;\n]+", items_text):
        part = part.strip()
        if not part:
            continue
        m = _ITEM.match(part)
        price = parse_amount(m.group("price")) if m else None
        if not m or price is None:
            return Unknown(raw, f"item:{part}")
        items.append(BillItem(m.group("name").strip(), m.group("qty") or "1", price))
    if not items:
        return Unknown(raw, "items")
    return Bill(name.strip(), items, paid)
