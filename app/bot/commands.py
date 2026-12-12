"""Owner message -> command. Deterministic parsing (English and Hinglish in English letters).
Week 4 adds voice notes and an AI fallback that must still produce one of these commands."""

import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime

from app.dates import split_leading_when, split_trailing_when
from app.i18n import match_language, normalize_digits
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
class Overdue(Cmd):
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
    hsn: str = ""  # from documents / item master (GST invoices)
    unit: str = ""
    gst_bp: int = 0
    disc: str = ""  # "10%" or "50"

@dataclass
class Bill(Cmd):
    name: str
    items: list[BillItem] = field(default_factory=list)
    paid: bool = False
    order: bool = False  # wholesale order: held if it takes the customer over their credit limit
    approved: bool = False  # owner approved a held order
    buyer: dict | None = None  # company/gstin/address/email read from a document: saved on the customer


@dataclass
class CardContact(Cmd):
    """Customer details from a visiting card or document (photo/PDF sent on WhatsApp)."""
    name: str
    phone: str = ""
    company: str = ""
    email: str = ""
    gstin: str = ""
    address: str = ""

@dataclass
class PlanInfo(Cmd):
    pass


@dataclass
class PriceList(Cmd):
    text: str = ""  # empty = show the saved list


@dataclass
class SendPriceList(Cmd):
    confirmed: bool = False


@dataclass
class AddLead(Cmd):
    name: str
    phone: str
    note: str = ""


@dataclass
class Leads(Cmd):
    pass


@dataclass
class FollowLead(Cmd):
    name: str
    when: datetime | None = None


@dataclass
class CloseLead(Cmd):
    name: str
    won: bool = False


@dataclass
class Upgrade(Cmd):
    pass


@dataclass
class PayPlan(Cmd):
    pass


@dataclass
class BuyTopup(Cmd):
    counter: str = "reminder"  # reminder | broadcast


@dataclass
class SetLanguage(Cmd):
    lang: str


@dataclass
class Unknown(Cmd):
    text: str
    reason: str = ""


ALL = {c.__name__: c for c in (Help, Undo, Dues, Overdue, Summary, SetUpi, OwnerTask, AddContact, Ledger, Statement,
                               Remind, Promise, Limit, Bill, SetLanguage, PlanInfo, Upgrade, PayPlan, BuyTopup,
                               PriceList, SendPriceList, AddLead, Leads, FollowLead, CloseLead, CardContact,
                               Unknown)}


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


PAY_WORDS = {"paid", "pay", "jama", "received", "recd", "rcvd", "returned", "wapas", "diye", "chukaya", "payment",
             "aaye", "aaya", "aye", "aya", "mile", "mila", "got", "आए", "आये", "आया", "मिले", "मिला",
             "जमा", "दिए", "दिये", "भुगतान", "चुकाए", "चुकाया", "वापस", "लौटाए",
             "வரவு", "செலுத்தினார்", "கட்டினார்", "கொடுத்தார்", "చెల్లించారు", "కట్టారు", "జమ", "ఇచ్చారు"}
CREDIT_WORDS = {"udhaar", "udhar", "credit", "baki", "baaki", "liya", "liye", "took", "gave", "diya", "le", "gaya",
                "उधार", "बाकी", "बाक़ी", "लिया", "लिए", "दिया", "கடன்", "பாக்கி", "வாங்கினார்", "అప్పు", "బాకీ",
                "తీసుకున్నారు"}
FILLER = {"ne", "ko", "se", "from", "to", "rs", "rs.", "inr", "₹", "ka", "ki", "ke", "has", "have", "by", "for",
          "ने", "को", "से", "का", "की", "के", "रुपये", "रुपए", "रु", "ரூபாய்", "ரூ", "రూపాయలు", "రూ", "किए", "किये",
          # time words and "write it down" verbs: never part of a name (the entry is dated now anyway)
          "aaj", "abhi", "today", "now", "आज", "अभी", "இன்று", "ఈరోజు", "on", "in", "me", "mein", "में", "waale",
          "wale", "wala", "waala", "वाले", "वाला", "likh", "likho", "likhna", "karo", "kar", "do", "dena", "लिखो",
          "करो", "rupees", "rupaye", "rupay", "rupiya"}
_PHONE_ANY = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_NUMBER_SAVE = re.compile(r"(.+?)\s+(?:ka|ki|ke|का|की|के)?\s*(?:number|no\.?|phone|mobile|नंबर|नम्बर)\s*"
                          r"(?:is|hai|है)?\s*[:\-]?\s*(" + _PHONE_ANY.pattern + r")(?:\s+\S+){0,3}", re.IGNORECASE)
AMBIGUOUS_GAVE = {"diye", "दिए", "दिये"}
HELP_WORDS = {"help", "menu", "hi", "hello", "namaste", "madad", "?", "start", "मदद", "नमस्ते", "உதவி", "வணக்கம்",
              "సహాయం", "నమస్తే"}
OVERDUE_WORDS = {"overdue", "oldest dues", "top overdue", "who is late", "purane baaki", "purana baaki", "पुराना बकाया",
                 "பழைய நிலுவை", "పాత బాకీ"}
DUES_WORDS = {"dues", "due", "list", "baki", "baaki", "udhaar", "udhar", "all dues", "who owes", "khata", "bakaya",
              "bakaaya", "udhari", "nilluvai", "baaki list", "बकाया",
              "बाकी", "उधार", "நிலுவை", "பாக்கி", "బాకీ", "బాకీలు"}
UNDO_WORDS = {"undo", "cancel last", "galat", "wrong", "गलत", "ग़लत", "रद्द"}
SUMMARY_WORDS = {"summary", "today", "aaj", "hisab", "report", "आज", "हिसाब", "இன்று", "ఈరోజు"}
_AMT = re.compile(r"(?<![\w.])" + AMOUNT_PATTERN + r"(?![\w])", re.IGNORECASE)
_PHONE = re.compile(r"(\+?\d[\d\s\-]{8,}\d)\s*$")


def parse(text: str, now: datetime) -> Cmd:
    raw = " ".join(normalize_digits(text).strip().split())
    t = raw.lower().rstrip(".!।")
    if not t:
        return Unknown(raw)
    if m := re.fullmatch(r"\s*(?:price\s*list|rate\s*list)\s*[:\-]\s*(.+)", text, re.IGNORECASE | re.DOTALL):
        return PriceList(m.group(1).strip()[:1500])  # original text: keep the owner's line breaks
    if t in ("pricelist", "price list", "rate list", "ratelist"):
        return PriceList()
    if t in ("send pricelist", "send price list", "send rate list", "broadcast pricelist"):
        return SendPriceList()
    if m := re.fullmatch(r"(?:lead|enquiry|inquiry)\s+(.+?)\s+(\+?\d[\d\s\-]{8,}\d)(?:\s+(.+))?", raw, re.IGNORECASE):
        return AddLead(m.group(1).strip(), m.group(2), (m.group(3) or "").strip())
    if t in ("leads", "enquiries", "inquiries", "लीड", "லீட்", "లీడ్స్"):
        return Leads()
    if m := re.fullmatch(r"follow(?:\s*-?\s*up)?\s+(?:with\s+)?(.+)", raw, re.IGNORECASE):
        name, when = split_trailing_when(m.group(1), now)
        return FollowLead(name.strip(), when) if when else Unknown(raw, "when")
    if m := re.fullmatch(r"(won|lost)\s+(.+)", raw, re.IGNORECASE):
        return CloseLead(m.group(2).strip(), m.group(1).lower() == "won")
    if t in HELP_WORDS:
        return Help()
    if t in UNDO_WORDS:
        return Undo()
    if t in DUES_WORDS:
        return Dues()
    if t in OVERDUE_WORDS:
        return Overdue()
    if t in SUMMARY_WORDS:
        return Summary()
    if t in ("plan", "my plan", "usage", "mera plan", "प्लान", "मेरा प्लान", "திட்டம்", "என் திட்டம்", "ప్లాన్", "నా ప్లాన్"):
        return PlanInfo()
    if t in ("upgrade", "subscribe", "plans", "अपग्रेड", "மேம்படுத்து", "అప్‌గ్రేడ్"):
        return Upgrade()
    if t in ("pay", "pay plan", "plan link"):
        return PayPlan()
    if t in ("buy", "buy 100", "top up", "topup", "recharge"):
        return BuyTopup()
    if t in ("buy offers", "buy 100 offers", "buy offer", "buy broadcast", "offer pack", "buy offer pack"):
        return BuyTopup("broadcast")
    if m := re.fullmatch(r"(?:language|lang|bhasha|भाषा|மொழி|భాష)\s+(\S+)", t):
        lang = match_language(m.group(1))
        return SetLanguage(lang) if lang else Unknown(raw, "language")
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
    if (m := _NUMBER_SAVE.fullmatch(raw)) and (name := " ".join(_words(m.group(1)))):
        return AddContact(name, m.group(2))  # "Meena ka number 98765 43210 save karo"
    if m := re.fullmatch(r"(bill|order)\s+(.+?)\s*:\s*(.+)", raw, re.IGNORECASE):
        return _parse_bill(m.group(2), m.group(3), raw, order=m.group(1).lower() == "order")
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


OTHER_COMMAND_WORDS = {"order", "bill", "invoice", "lead", "enquiry", "limit", "pricelist", "ऑर्डर", "बिल"}
COMMAND_STARTS = {"bill", "order", "set", "limit", "remind", "lead", "follow", "won", "lost", "add", "save", "upi",
                  "pricelist", "send", "language", "bhasha", "plan", "buy", "make", "create", "banao", "delete"}


def _parse_ledger(raw: str) -> Cmd:
    if _PHONE_ANY.search(raw):  # a phone number is never an amount
        return Unknown(raw, "")
    if raw.split()[0].lower() in COMMAND_STARTS:  # a command we couldn't read: don't guess a ledger entry
        return Unknown(raw, "")
    if {w.lower().strip(",.:") for w in raw.split()} & OTHER_COMMAND_WORDS:  # "ramesh ka order ... 450 wala"
        return Unknown(raw, "")
    amounts = list(_AMT.finditer(raw))
    if len(amounts) > 1:  # "3 hazaar baaki the, aaj 1000 aaye": which one? Never guess money.
        return Unknown(raw, "")
    m = amounts[0]
    amount = parse_amount(m.group(0))
    if amount is None:
        return Unknown(raw, "amount")
    before, after = raw[: m.start()].strip(), raw[m.end():].strip()
    tokens = [w.lower().strip(",.") for w in raw.split()]
    pay_found = {w for w in tokens if w in PAY_WORDS}
    kind = "payment" if pay_found else "credit"
    # Hindi: "X को 500 दिए" = gave X credit; "X ने 500 दिए" = X paid.
    if pay_found and pay_found <= AMBIGUOUS_GAVE and ({"ko", "को"} & set(tokens)):
        kind = "credit"
    kw = PAY_WORDS | CREDIT_WORDS
    # The name ends at the first keyword: "Suresh took rice and dal for 1250" -> Suresh, note "rice and dal".
    name_words, middle = [], []
    for w in _words(before):
        if w.lower().strip(",.") in kw or middle:
            if w.lower().strip(",.") not in kw:
                middle.append(w)
            else:
                middle.append("")  # marks that the name has ended
        else:
            name_words.append(w)
    middle = [w for w in middle if w]
    after_words = middle + [w for w in _words(after) if w.lower().strip(",.") not in kw]
    if not name_words:
        # "received 500 from Ramesh"
        fm = re.search(r"\bfrom\s+(.+)$", after, re.IGNORECASE)
        if not fm:
            return Unknown(raw, "name")
        name_words, after_words = fm.group(1).split(), []
    if any(ch.isdigit() for w in name_words for ch in w):  # "Sugar 50kg 2100" is a price line, not a customer
        return Unknown(raw, "")
    return Ledger(" ".join(name_words), kind, amount, " ".join(after_words))


_ITEM = re.compile(
    r"^(?P<name>.+?)\s+(?:(?P<qty>\d+(?:\.\d+)?)\s*(?:kg|g|l|ltr|pc|pcs|nos)?\s*(?:x|\*|@)\s*)?"
    r"(?P<price>" + AMOUNT_PATTERN + r")$", re.IGNORECASE)


def _parse_bill(name: str, items_text: str, raw: str, order: bool = False) -> Cmd:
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
    return Bill(name.strip(), items, paid, order)
