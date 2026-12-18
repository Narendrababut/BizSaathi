"""GST invoice maths in plain code (integer paise, half-up rounding). AI never computes any of this.

Per line: gross = qty x rate; line discount (% or ₹); share of the bill discount (by taxable value, largest
remainder so the paise add up exactly); taxable = gross - discounts; tax on taxable at the item's GST rate:
same state -> CGST + SGST (half the rate each, rounded separately), other state -> IGST. Grand total is rounded to
the rupee with a round-off line. Rates are basis points on the line (1800 = 18%): never hardcoded slabs."""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from app.money import line_total

STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
    "97": "Other Territory",
}
GSTIN_STATES = STATES  # first two characters of a GSTIN = the state code
GSTIN_RX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
HSN_RX = re.compile(r"^[0-9]{4,8}$")
MAX_RATE_BP = 4000  # 40%


SCHEMES = ("unregistered", "regular", "composition")
B2C_ADDRESS_LIMIT = 5_000_000  # paise: an unregistered buyer's invoice above Rs 50,000 needs their address


def scheme_of(business) -> str:
    """unregistered | regular | composition. Older shops have no scheme saved: a GSTIN means regular."""
    s = getattr(business, "gst_scheme", None)
    if s in SCHEMES and (s == "unregistered" or business.gstin):
        return s
    return "regular" if business.gstin else "unregistered"


def charges_gst(business) -> bool:
    """Only a regular GST dealer charges GST on its bills (tax invoice)."""
    return scheme_of(business) == "regular"


def numbered_doc(business) -> bool:
    """Regular dealers issue tax invoices, composition dealers bills of supply: both numbered per FY."""
    return scheme_of(business) in ("regular", "composition")


def claims_itc(business, supplier_gstin: str | None) -> bool:
    """Input GST is credit only for a regular dealer buying from a registered supplier; otherwise it is cost."""
    return charges_gst(business) and bool(clean_gstin(supplier_gstin))


def invoice_problem(business, lines: list["LineIn"], buyer: dict, total_paise: int) -> str | None:
    """Rule 46 checks before a tax invoice is made. Returns a web string key, or None if fine."""
    if not charges_gst(business):
        return None
    if buyer.get("gstin") and any(not x.hsn for x in lines):
        return "hsn_needed"  # B2B invoices need HSN/SAC on every line
    if not buyer.get("gstin") and total_paise > B2C_ADDRESS_LIMIT and not buyer.get("address"):
        return "address_needed"
    return None


def to_rupee(paise: int) -> int:
    """Nearest whole rupee, half up (paise 50 and over go up)."""
    return _rhu(Decimal(paise) / 100) * 100


def _rhu(value: Decimal) -> int:
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def gstin_checksum(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        v = _CHARS.index(ch) * (2 if i % 2 else 1)
        total += v // 36 + v % 36
    return _CHARS[(36 - total % 36) % 36]


# Positions in a GSTIN that hold digits (state code, PAN digits) and letters (PAN letters); 12th = entity number,
# 13th = "Z", 14th = check character. Phone keyboards and photos mix up these look-alikes.
_DIGIT_AT = (0, 1, 7, 8, 9, 10)
_LETTER_AT = (2, 3, 4, 5, 6, 11)
_TO_DIGIT = str.maketrans("OQDILZSBG", "000112589")
_TO_LETTER = str.maketrans("0125869", "OIZSBGG")


def _squeeze(raw: str | None) -> str:
    """Letters and digits only, upper case: drops spaces, dashes, dots, zero-width marks; full-width -> plain."""
    import unicodedata

    return re.sub(r"[^0-9A-Z]", "", unicodedata.normalize("NFKC", raw or "").upper())


def _fix_lookalikes(g: str) -> str:
    """O typed for 0 in the digit places, 0 for O in the letter places, and so on; Z place 13 (2 -> Z)."""
    chars = list(g)
    for i in _DIGIT_AT:
        chars[i] = chars[i].translate(_TO_DIGIT)
    for i in _LETTER_AT:
        chars[i] = chars[i].translate(_TO_LETTER)
    if chars[13] == "2":
        chars[13] = "Z"
    return "".join(chars)


def _valid(g: str) -> bool:
    return bool(GSTIN_RX.match(g)) and g[:2] in GSTIN_STATES and gstin_checksum(g[:14]) == g[14]


def clean_gstin(raw: str | None) -> str | None:
    """Upper-cased valid GSTIN, or None if empty or invalid (format + check digit + known state code). Spaces,
    dashes and look-alike characters in the wrong place (O/0, I/1, S/5...) are fixed only when the result passes
    the check digit, so a real typo is never turned into somebody else's GSTIN."""
    g = _squeeze(raw)
    if len(g) != 15:
        return None
    if _valid(g):
        return g
    fixed = _fix_lookalikes(g)
    return fixed if _valid(fixed) else None


def gstin_problem(raw: str | None) -> tuple[str, dict]:
    """Why a GSTIN was refused, for the owner: (string key, values). Keys: gstin_len, gstin_state, gstin_format,
    gstin_check."""
    g = _squeeze(raw)
    if len(g) != 15:
        return "gstin_len", {"n": len(g)}
    f = _fix_lookalikes(g)
    if f[:2] not in GSTIN_STATES:
        return "gstin_state", {"code": g[:2]}
    if not GSTIN_RX.match(f):
        return "gstin_format", {}
    return "gstin_check", {}


def qty_text(q: Decimal) -> str:
    """10 -> "10", 2.50 -> "2.5". Plain digits: Decimal.normalize() alone prints 10 as "1E+1"."""
    text = format(q.normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def parse_rate(raw: str | None) -> int | None:
    """'18', '18%', '2.5' -> basis points. None if not a rate between 0 and 40%."""
    s = (raw or "").strip().rstrip("%").strip()
    if not s:
        return 0
    try:
        bp = Decimal(s) * 100
    except InvalidOperation:
        return None
    return int(bp) if bp == bp.to_integral_value() and 0 <= bp <= MAX_RATE_BP else None


def parse_discount(raw: str | None) -> tuple[str, int] | None:
    """'10%' -> ('pct', 1000 bp); '50' or '₹50' -> ('amt', 5000 paise); '' -> ('amt', 0). None if invalid."""
    s = (raw or "").replace("₹", "").replace(",", "").strip().lower().removeprefix("rs").strip()
    if not s:
        return ("amt", 0)
    try:
        if s.endswith("%"):
            bp = Decimal(s[:-1].strip()) * 100
            return ("pct", int(bp)) if 0 <= bp <= 10000 and bp == bp.to_integral_value() else None
        paise = Decimal(s) * 100
        return ("amt", _rhu(paise)) if paise >= 0 else None
    except InvalidOperation:
        return None


@dataclass
class LineIn:
    name: str
    qty: str
    price: int  # paise per unit, before tax
    hsn: str = ""
    unit: str = ""
    gst_bp: int = 0
    discount: tuple[str, int] = ("amt", 0)
    code: str = ""  # the supplier's own product / item code (purchase bills)
    incl: bool = False  # price includes GST (MRP): tax is backed out so the customer pays exactly the price
    batch: str = ""  # sales bills: the price batch the stock comes from (stock.py; "" = oldest first)
    per: str = ""  # sold in the item's second unit: that many of them in one stock unit (engines/units.py)


@dataclass
class Totals:
    lines: list[dict] = field(default_factory=list)
    gross: int = 0
    discount: int = 0
    taxable: int = 0
    cgst: int = 0
    sgst: int = 0
    igst: int = 0
    round_off: int = 0
    total: int = 0
    hsn_summary: list[dict] = field(default_factory=list)


def _allocate(amount: int, weights: list[int]) -> list[int]:
    """Split amount by weights; largest remainders get the leftover paise. Sum is exact."""
    total = sum(weights)
    if amount <= 0 or total <= 0:
        return [0] * len(weights)
    raw = [Decimal(amount) * w / total for w in weights]
    out = [int(r) for r in raw]
    order = sorted(range(len(raw)), key=lambda i: raw[i] - out[i], reverse=True)
    for i in order[:amount - sum(out)]:
        out[i] += 1
    return out


def compute(lines: list[LineIn], bill_discount: int = 0, intra: bool = True, taxed: bool = True,
            round_rupee: bool | None = None) -> Totals:
    """round_rupee defaults to True: every bill's final total is rounded to the nearest rupee, with the difference
    on a round-off line (tax invoices, bills of supply and simple bills alike). False = exact paise (line workings,
    purchase bills that must match the supplier's printed total)."""
    t = Totals()
    gross = [line_total(x.qty, x.price) for x in lines]
    line_disc = []
    for x, g in zip(lines, gross, strict=True):
        kind, val = x.discount
        line_disc.append(min(g, _rhu(Decimal(g) * val / 10000) if kind == "pct" else val))
    after = [g - d for g, d in zip(gross, line_disc, strict=True)]
    share = _allocate(min(bill_discount, sum(after)), after)
    hsn: dict[tuple[str, int], dict] = {}
    for x, g, d, a, s in zip(lines, gross, line_disc, after, share, strict=True):
        taxable = a - s
        rate = x.gst_bp if taxed else 0
        cgst = sgst = igst = 0
        price = x.price
        share = s  # this line's part of the bill discount (kept so an edit can split it back out)
        if x.incl and rate:  # amounts so far include GST: the line total stays exactly what the customer pays
            paid = taxable
            taxable = _rhu(Decimal(paid) * 10000 / (10000 + rate))
            tax = paid - taxable
            if intra:
                cgst = tax // 2
                sgst = tax - cgst
            else:
                igst = tax
            price = _rhu(Decimal(x.price) * 10000 / (10000 + rate))
            g = _rhu(Decimal(g) * 10000 / (10000 + rate))
            d, s = g - taxable, 0
        elif rate and intra:
            cgst = sgst = _rhu(Decimal(taxable) * rate / 20000)
        elif rate:
            igst = _rhu(Decimal(taxable) * rate / 10000)
        line = {"name": x.name, "hsn": x.hsn, "qty": x.qty, "unit": x.unit, "price_paise": price,
                "gross_paise": g, "discount_paise": d + s, "taxable_paise": taxable, "gst_bp": rate,
                "cgst_paise": cgst, "sgst_paise": sgst, "igst_paise": igst,
                "total_paise": taxable + cgst + sgst + igst}
        if x.code:
            line["code"] = x.code
        if x.batch:
            line["batch_id"] = x.batch
        if x.per:
            line["per"] = x.per
        if x.discount[0] == "pct" and x.discount[1]:
            line["disc_bp"] = x.discount[1]  # typed as a %, so an edit shows it as a % again
        if x.incl and rate:
            line["mrp_paise"] = x.price
        if share:
            line["bill_disc_paise"] = share
        t.lines.append(line)
        t.gross += g
        t.discount += d + s
        t.taxable += taxable
        t.cgst, t.sgst, t.igst = t.cgst + cgst, t.sgst + sgst, t.igst + igst
        if taxed:
            h = hsn.setdefault((x.hsn or "-", rate), {"hsn": x.hsn or "-", "gst_bp": rate, "taxable_paise": 0,
                                                     "cgst_paise": 0, "sgst_paise": 0, "igst_paise": 0})
            h["taxable_paise"] += taxable
            h["cgst_paise"] += cgst
            h["sgst_paise"] += sgst
            h["igst_paise"] += igst
    exact = t.taxable + t.cgst + t.sgst + t.igst
    t.total = _rhu(Decimal(exact) / 100) * 100 if round_rupee is not False else exact
    t.round_off = t.total - exact
    t.hsn_summary = list(hsn.values())
    return t


# ---------------- invoice numbers + words ----------------

def fy_of(d: date) -> str:
    start = d.year if d.month >= 4 else d.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def invoice_no(prefix: str, fy: str, seq: int) -> str:
    """'INV/26-27/0007' (GST rule: at most 16 characters, unique in the financial year)."""
    p = re.sub(r"[^A-Z0-9]", "", (prefix or "INV").upper())[:5] or "INV"
    return f"{p}/{fy[2:4]}-{fy[5:7]}/{seq:04d}"


_ONES = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen")
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def _two(n: int) -> str:
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _three(n: int) -> str:
    h, r = divmod(n, 100)
    return " ".join(p for p in ((_ONES[h] + " Hundred") if h else "", _two(r) if r else "") if p)


def words(n: int) -> str:
    """Indian numbering: 1,23,45,678 -> One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight."""
    if n == 0:
        return "Zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    if crore:
        parts.append(words(crore) + " Crore")
    lakh, n = divmod(n, 100_000)
    if lakh:
        parts.append(_two(lakh) + " Lakh")
    thousand, n = divmod(n, 1000)
    if thousand:
        parts.append(_two(thousand) + " Thousand")
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def amount_in_words(paise: int) -> str:
    rupees, p = divmod(abs(paise), 100)
    out = f"Rupees {words(rupees)}"
    if p:
        out += f" and {words(p)} Paise"
    return out + " Only"
