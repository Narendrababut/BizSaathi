"""Move in from other billing software: customers (with GSTIN, address, opening dues), suppliers (GSTIN, address,
what the shop owes them) and items (HSN, GST, rates, opening stock). Sources: Tally XML export (masters), and
Excel/CSV exports from Vyapar, Zoho, Busy, Marg, Khatabook or any sheet with recognisable column names. Parse first
(nothing saved), the owner sees a preview, then apply. Applying twice never doubles dues: a customer or supplier gets
one imported opening balance, and imported opening stock is entered in the books once (a re-import adds only the
difference)."""

import csv
import io
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation

from defusedxml import ElementTree as SafeET
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines import books, credit, gst
from app.engines.books import OPENING_NOTE
from app.models import Account, Business, Contact, Item, LedgerEntry, Voucher, VoucherLine
from app.money import parse_amount, rupees_to_paise

MAX_ROWS = 5000


@dataclass
class Party:
    name: str
    phone: str = ""
    company: str = ""
    gstin: str = ""
    address: str = ""
    state_code: str = ""
    email: str = ""
    balance: int = 0  # paise; customers: > 0 = owes the shop; suppliers: > 0 = the shop owes them
    credit_limit: int | None = None  # paise
    credit_days: int | None = None
    bal_raw: str = ""  # the balance cell as written (sheets), so a file moved customers <-> suppliers is re-read


@dataclass
class Product:
    name: str
    hsn: str = ""
    unit: str = ""
    gst_bp: int = 0
    price: int | None = None
    purchase: int | None = None
    stock: str = ""
    mrp: int | None = None  # printed MRP (GST included), when the sheet has its own MRP column


@dataclass
class ImportData:
    source: str = ""
    customers: list[Party] = field(default_factory=list)
    items: list[Product] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    suppliers: list[Party] = field(default_factory=list)
    used_cols: list[str] = field(default_factory=list)  # the file's own headings that were read (customer sheets)
    unused_cols: list[str] = field(default_factory=list)  # headings that were not
    files: list[dict] = field(default_factory=list)  # several files at once: {name, error, data} per file


    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "ImportData":
        return cls(d.get("source", ""), [Party(**p) for p in d.get("customers", [])],
                   [Product(**p) for p in d.get("items", [])], d.get("warnings", []),
                   [Party(**p) for p in d.get("suppliers", [])], d.get("used_cols", []), d.get("unused_cols", []),
                   d.get("files", []))


def _clean(s) -> str:
    return " ".join(str(s or "").split())


def _money(raw) -> int | None:
    """'1,250.50', '₹ 500', '-300', '5000 Dr', '200 Cr' -> paise (Cr = negative). None if empty/invalid."""
    s = _clean(raw).replace("₹", "").replace(",", "").lower()
    if not s:
        return None
    sign = -1 if s.endswith("cr") or s.startswith("-") else 1
    s = re.sub(r"(dr|cr)$", "", s).strip().lstrip("-").strip()
    try:
        return sign * rupees_to_paise(Decimal(s))
    except (InvalidOperation, ValueError):
        return None


def _num_text(v) -> str:
    """Excel gives a mobile typed as a number back as 9876543210.0: drop the '.0' before reading digits."""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return _clean(v)


def phone_of(raw) -> str:
    """The first valid Indian mobile in a cell ('98765 43210 / 91234 56789', '+91-98765-43210', 9876543210.0)."""
    text = _num_text(raw)
    for part in re.split(r"[/,;|&:]|\s{2,}|\bor\b", text):
        p = credit.normalize_phone(part)
        if p:
            return p
    return credit.normalize_phone(text) or ""


def _party(name, phone="", company="", gstin="", address="", state="", email="", balance=None,
           warnings=None, limit=None, days=None) -> Party | None:
    name = _clean(name)[:120]
    if not name or name.lower() in ("total", "total due", "grand total", "sub total"):
        return None
    mobile = phone_of(phone)
    if _clean(phone) and not mobile and warnings is not None:
        warnings.append(f"Mobile skipped for {name}: {_num_text(phone)[:20]} is not a 10-digit Indian mobile")
    g = gst.clean_gstin(gstin) if _clean(gstin) else None
    if _clean(gstin) and g is None and warnings is not None:
        warnings.append(f"GSTIN skipped for {name}: not valid")
    st = _clean(state)
    code = g[:2] if g else (st if st in gst.STATES else next(
        (k for k, v in gst.STATES.items() if v.lower() == st.lower()), ""))
    mail = _clean(email).lower()
    lim = _money(limit) if _clean(limit) else None
    d = re.search(r"\d+", _num_text(days)) if _clean(days) else None
    return Party(name, mobile, _clean(company)[:120], g or "", _clean(address)[:300], code,
                 mail if "@" in mail else "", balance or 0, abs(lim) if lim else None,
                 min(int(d.group(0)), 365) if d else None)


def _product(name, hsn="", unit="", rate="", price="", purchase="", stock="", warnings=None, mrp="") -> Product | None:
    name = _clean(name)[:80]
    if not name:
        return None
    h = re.sub(r"\D", "", str(hsn or ""))
    bp = gst.parse_rate(_clean(rate).replace("GST", "").replace("gst", "")) if _clean(rate) else 0
    if bp is None:
        if warnings is not None:
            warnings.append(f"GST rate skipped for {name}: {rate}")
        bp = 0
    p = parse_amount(_clean(price)) if _clean(price) else None
    pp = parse_amount(_clean(purchase)) if _clean(purchase) else None
    m = parse_amount(_clean(mrp)) if _clean(mrp) else None
    return Product(name, h if gst.HSN_RX.match(h) else "", _clean(unit)[:10], bp, p, pp, _qty(stock), m)


def _qty(raw) -> str:
    """Opening stock as a plain number: '100 Mtr', '1,250 pcs', ' 40 ' -> '100', '1250', '40' ('' if none)."""
    m = re.search(r"-?\d+(?:\.\d+)?", _clean(raw).replace(",", ""))
    return m.group(0)[:20] if m else ""


# ---------------- Tally XML ----------------

def _t(el, *paths) -> str:
    for p in paths:
        found = el.find(p)
        if found is not None and (found.text or "").strip():
            return found.text.strip()
    return ""


def parse_tally(data: bytes) -> ImportData:
    """Tally (ERP 9 / Prime) masters export: Display > List of Accounts > Export (XML), or Export Masters."""
    out = ImportData(source="Tally")
    root = SafeET.fromstring(data)
    for led in root.iter("LEDGER"):
        parent = _t(led, "PARENT").lower()
        is_supplier = "sundry creditors" in parent
        if "sundry debtors" not in parent and not is_supplier:
            continue
        name = led.get("NAME") or _t(led, "NAME", "LANGUAGENAME.LIST/NAME.LIST/NAME")
        address = ", ".join(a.text.strip() for a in led.iter("ADDRESS") if (a.text or "").strip())
        opening = _money(_t(led, "OPENINGBALANCE"))
        # Tally writes debit balances as negative numbers: a customer who owes us shows "-5000.00", a supplier we
        # owe shows "5000.00" (credit).
        balance = (opening if is_supplier else -opening) if opening is not None else 0
        p = _party(name, _t(led, "LEDGERMOBILE", "LEDGERPHONE"), _t(led, "MAILINGNAME"),
                   _t(led, "PARTYGSTIN", "GSTREGISTRATIONDETAILS.LIST/GSTIN", "LEDGSTREGDETAILS.LIST/GSTIN"),
                   address, _t(led, "LEDSTATENAME", "STATENAME", "LEDMAILINGDETAILS.LIST/STATE"),
                   _t(led, "EMAIL"), balance, out.warnings)
        if p:
            (out.suppliers if is_supplier else out.customers).append(p)
    for it in root.iter("STOCKITEM"):
        name = it.get("NAME") or _t(it, "NAME")
        rate = ""
        for r in it.iter("RATEDETAILS.LIST"):
            if _t(r, "GSTRATEDUTYHEAD").upper() == "IGST":
                rate = _t(r, "GSTRATE")
        opening = _t(it, "OPENINGBALANCE")
        orate = _t(it, "OPENINGRATE").split("/")[0]
        p = _product(name, _t(it, "GSTDETAILS.LIST/HSNCODE", "HSNDETAILS.LIST/HSNCODE", "HSNCODE"),
                     _t(it, "BASEUNITS"), rate, "", orate, re.sub(r"[^\d.]", "", opening), out.warnings)
        if p:
            out.items.append(p)
    return out


# ---------------- Excel / CSV ----------------

# a party sheet whose name column says supplier / vendor, or a row whose type column does, lists suppliers
SUPPLIER_NAMES = ("supplier name", "vendor name", "supplier", "vendor", "creditor", "creditor name")
SUPPLIER_WORDS = ("supplier", "vendor", "creditor", "purchase")
CUSTOMER_COLS = {
    "name": ("party name", "customer name", "name", "party", "customer", "ledger name", "contact name",
             "client name", "account name", "display name", "full name", "first name", "given name",
             # Hindi, Tamil, Telugu headings
             "नाम", "ग्राहक का नाम", "ग्राहक", "पार्टी का नाम", "पार्टी", "பெயர்", "வாடிக்கையாளர் பெயர்",
             "வாடிக்கையாளர்", "கட்சி பெயர்", "పేరు", "కస్టమర్ పేరు", "కస్టమర్", "పార్టీ పేరు") + SUPPLIER_NAMES,
    "last": ("last name", "family name", "surname"),  # phone contact exports split the name
    "phone": ("phone", "mobile", "mobile no", "mobile number", "phone no", "phone number", "contact no",
              "contact number", "whatsapp", "whatsapp number", "whatsapp no", "phone 1 - value", "mobile phone",
              "primary phone", "cell", "contact", "mob", "mob no", "मोबाइल", "मोबाइल नंबर", "फ़ोन", "फोन",
              "फोन नंबर", "மொபைல்", "மொபைல் எண்", "கைபேசி", "கைபேசி எண்", "தொலைபேசி", "ఫోన్", "మొబైల్",
              "మొబైల్ నంబర్"),
    "company": ("company", "company name", "firm", "firm name", "business name", "mailing name",
                "organization name", "organization 1 - name", "organisation", "shop name", "दुकान का नाम",
                "கடை பெயர்", "షాప్ పేరు"),
    "gstin": ("gstin", "gst no", "gst number", "gstin/uin", "gst in", "gstin no", "gst", "जीएसटी नंबर"),
    "address": ("address", "billing address", "address line 1", "full address", "address 1 - formatted",
                "पता", "முகவரி", "చిరునామా"),
    "city": ("city", "town", "area", "village", "शहर", "ஊர்", "நகரம்", "ఊరు"),
    "state": ("state", "billing state", "place of supply", "state name", "राज्य", "மாநிலம்", "రాష్ట్రం"),
    "email": ("email", "email id", "e-mail", "email address", "e-mail 1 - value", "email 1 - value", "ईमेल"),
    "balance": ("opening balance", "balance", "receivable", "receivable balance", "outstanding", "due",
                "amount due", "closing balance", "current balance", "total due", "payable", "payable balance",
                "net balance", "due to you", "due to you (rs)", "udhaar", "udhar", "baki", "baaki", "बकाया",
                "बाकी", "उधार", "நிலுவை", "பாக்கி",
                "கடன்", "బాకీ", "అప్పు"),
    # Khatabook-style two columns: what the customer owes you / what you owe them
    "get": ("you will get", "you'll get", "you will receive", "to receive", "to collect", "lena", "लेना",
            "लेने हैं", "வர வேண்டியது", "రావాల్సింది"),
    "give": ("you will give", "you'll give", "to pay", "to give", "dena", "देना", "देने हैं", "தர வேண்டியது",
             "ఇవ్వాల్సింది"),
    "limit": ("credit limit", "limit", "udhaar limit", "उधार सीमा"),
    "days": ("credit days", "credit period", "payment terms", "due days", "credit period (days)"),
    "type": ("party type", "type", "group", "under", "party group", "account group", "category"),
}
ITEM_COLS = {
    "name": ("item name", "item", "product name", "product", "stock item", "name", "item description"),
    "hsn": ("hsn", "hsn code", "hsn/sac", "sac", "hsn/sac code"),
    "unit": ("unit", "uom", "units", "base unit", "primary unit"),
    "rate": ("gst rate", "tax rate", "gst %", "gst", "tax %", "gst rate (%)", "tax", "igst rate"),
    "price": ("sale price", "selling price", "sales price", "rate", "price", "mrp", "sale rate", "selling rate"),
    "purchase": ("purchase price", "purchase rate", "cost price", "cost"),
    "stock": ("opening stock", "stock", "quantity", "qty", "current stock", "stock quantity", "closing stock"),
    "mrp": ("mrp", "m.r.p", "m.r.p.", "mrp price", "mrp (rs)", "mrp rs"),  # its own column only (else it is the price)
}


def _norm(h) -> str:
    """'Phone No.' / 'MOBILE_NO' / 'Name *' / 'M.R.P.' -> 'phone no' / 'mobile no' / 'name' / 'mrp'."""
    s = re.sub(r"[_*:#]", " ", str(h or "")).replace(".", "").replace("\u2019", "'")
    return re.sub(r"\s+", " ", s).strip().lower()


def _map(headers: list[str], spec: dict) -> dict[str, int]:
    found = {}
    norm = [_norm(h) for h in headers]
    for key, names in spec.items():
        for n in names:  # earlier synonyms win
            if n in norm and norm.index(n) not in found.values():
                found[key] = norm.index(n)
                break
    return found


HELP_SHEET = "How to fill"  # the template's guide sheet: never read as data


def _rows(data: bytes, filename: str) -> list[tuple[str, list[list]]]:
    """Every sheet as (sheet name, rows). xlsx via openpyxl; anything else as CSV text."""
    if data[:2] == b"PK":
        from openpyxl import load_workbook

        from app.ai.bill_photo import check_zip

        check_zip(data)
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        return [(ws.title, [list(r) for r in ws.iter_rows(values_only=True)][:MAX_ROWS + 20]) for ws in wb.worksheets
                if not _norm(ws.title).startswith(HELP_SHEET.lower())]
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    first = text.split("\n", 1)[0]
    delim = "\t" if first.count("\t") > first.count(",") else (";" if first.count(";") > first.count(",") else ",")
    return [("", list(csv.reader(io.StringIO(text), delimiter=delim))[:MAX_ROWS + 20])]


def _cell(row: list, m: dict, k: str):
    return row[m[k]] if k in m and m[k] < len(row) and row[m[k]] is not None else ""


# what a file or sheet name says it holds ("Item Master.xlsx", "Vendor list", sheet "Customers")
KIND_WORDS = {
    "items": ("item", "product", "stock", "inventory", "material", "sku", "goods", "price list", "pricelist",
              "catalog", "catalogue", "सामान", "माल", "பொருள்", "பொருட்கள்", "சரக்கு", "వస్తువ", "సరుకు"),
    "suppliers": ("supplier", "vendor", "creditor", "सप्लायर", "विक्रेता", "சப்ளையர்", "விநியோக", "సరఫరా",
                  "సప్లయర్"),
    "customers": ("customer", "debtor", "client", "buyer", "contacts", "ग्राहक", "வாடிக்கையாளர்", "கஸ்டமர்",
                  "కస్టమర్", "ఖాతాదారు"),
}


def kind_hint(name: str) -> str | None:
    """items | suppliers | customers when a file or sheet name says so (one kind only), else None."""
    n = _norm(re.sub(r"\.[A-Za-z0-9]{2,4}$", "", str(name or ""))).replace("-", " ")
    if not n:
        return None
    found = [k for k, words in KIND_WORDS.items()
             if any(re.search(r"(?<![a-z])" + re.escape(w), n) for w in words)]
    return found[0] if len(found) == 1 else None


def parse_sheet(data: bytes, filename: str = "", kind: str | None = None) -> ImportData:
    """kind (or a hint in the file name / sheet name) settles what a sheet with only a Name column holds."""
    out = ImportData(source="Excel/CSV")
    file_hint = kind or kind_hint(filename)
    for title, rows in _rows(data, filename):
        hint = kind or kind_hint(title) or file_hint
        # the header is the first row (in the top 10) that names a name column
        for h, header in enumerate(rows[:10]):  # noqa: B007 - h is used after the loop
            heads = ["" if c is None else str(c) for c in header]
            cmap, imap = _map(heads, CUSTOMER_COLS), _map(heads, ITEM_COLS)
            is_items = "name" in imap and len(set(imap) & {"hsn", "rate", "price", "stock", "unit"}) >= 2 and (
                _norm(heads[imap["name"]]) in ITEM_COLS["name"][:5] or "hsn" in imap)
            if hint == "items" and "name" in imap:
                is_items = True
            elif hint in ("customers", "suppliers") and "name" in cmap:
                is_items = False
            if is_items or "name" in cmap:
                break
        else:
            if hint == "items":
                continue
            guessed = _guess_columns(rows)
            if guessed is None:
                continue
            h, heads, cmap, is_items = -1, [], guessed, False
        if not is_items and heads:
            used = set(cmap.values())
            out.used_cols += [heads[i] for i in sorted(used) if heads[i] not in out.used_cols]
            out.unused_cols += [_clean(x) for i, x in enumerate(heads) if i not in used and _clean(x)
                                and _clean(x) not in out.unused_cols]
        split_name = "last" in cmap and heads and _norm(heads[cmap["name"]]) in ("first name", "given name")
        for r in rows[h + 1:]:
            def cell(m, k, r=r):
                return _cell(r, m, k)

            if is_items:
                p = _product(cell(imap, "name"), cell(imap, "hsn"), cell(imap, "unit"), cell(imap, "rate"),
                             cell(imap, "price"), cell(imap, "purchase"), cell(imap, "stock"), out.warnings,
                             cell(imap, "mrp"))
                if p:
                    out.items.append(p)
            else:
                ptype = _norm(cell(cmap, "type"))
                supplier = hint == "suppliers" or (hint != "customers" and bool(heads) and (
                    _norm(heads[cmap["name"]]) in SUPPLIER_NAMES or any(w in ptype for w in SUPPLIER_WORDS)))
                raw = cell(cmap, "balance")
                bal = _supplier_money(raw) if supplier else _money(raw)
                if bal is None and ("get" in cmap or "give" in cmap):
                    get, give = _money(cell(cmap, "get")) or 0, _money(cell(cmap, "give")) or 0
                    bal = (abs(give) - abs(get)) if supplier else (abs(get) - abs(give))
                name = _clean(cell(cmap, "name"))
                if split_name:
                    name = _clean(f"{name} {_clean(cell(cmap, 'last'))}")
                if not name and phone_of(cell(cmap, "phone")):
                    out.warnings.append(f"Row {_num_text(cell(cmap, 'phone'))[:20]} skipped: no name")
                address = ", ".join(x for x in (_clean(cell(cmap, "address")), _clean(cell(cmap, "city"))) if x)
                p = _party(name, cell(cmap, "phone"), cell(cmap, "company"), cell(cmap, "gstin"), address,
                           cell(cmap, "state"), cell(cmap, "email"), bal, out.warnings, cell(cmap, "limit"),
                           cell(cmap, "days"))
                if p:
                    p.bal_raw = _clean(raw)[:40]
                    (out.suppliers if supplier else out.customers).append(p)
    return out


def _guess_columns(rows: list[list]) -> dict[str, int] | None:
    """A list with no headings (a phone's contact export, two columns copied from somewhere): the column where most
    cells are mobile numbers is the phone, the first mostly-letters column is the name. None when there is none."""
    body = [r for r in rows[:60] if any(_clean(c) for c in r)]
    if len(body) < 1:
        return None
    width = max(len(r) for r in body)

    def share(i, test):
        return sum(1 for r in body if i < len(r) and test(r[i])) / len(body)

    phones = [(share(i, lambda c: bool(phone_of(c))), i) for i in range(width)]
    best, col = max(phones)
    if best < 0.6:
        return None
    names = [i for i in range(width) if i != col and share(i, lambda c: bool(re.search(r"[^\W\d_]", _clean(c)))) >= 0.6]
    if not names:
        return None
    return {"name": names[0], "phone": col}


def _dedupe(rows: list[Party], warnings: list[str]) -> list[Party]:
    """The same person twice in one file (same mobile, GSTIN or name): kept once, blanks filled from the repeat."""
    out: list[Party] = []
    seen: dict[str, Party] = {}
    for p in rows:
        keys = [k for k in (p.phone and "m" + p.phone, p.gstin and "g" + p.gstin, "n" + p.name.lower()) if k]
        first = next((seen[k] for k in keys if k in seen), None)
        if first is None:
            out.append(p)
            for k in keys:
                seen[k] = p
            continue
        for attr in ("phone", "company", "gstin", "address", "state_code", "email", "credit_limit", "credit_days"):
            if not getattr(first, attr) and getattr(p, attr):
                setattr(first, attr, getattr(p, attr))
        if not first.balance and p.balance:
            first.balance = p.balance
        elif p.balance and p.balance != first.balance:
            warnings.append(f"{p.name} is in the file twice with different balances: kept the first one")
            continue
        warnings.append(f"{p.name} is in the file twice: added once")
    return out


# ---------------- phone contacts (.vcf) and pasted lists ----------------

def parse_vcf(data: bytes) -> ImportData:
    """Contacts exported from a phone (Android Contacts > Export / share as .vcf): name, mobile, email, company,
    address. Old Android exports write non-English names as quoted-printable UTF-8."""
    import quopri

    out = ImportData(source="Phone contacts")
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")
    text = re.sub(r"=\n", "", text) if "QUOTED-PRINTABLE" in text.upper() else text  # soft line breaks
    text = re.sub(r"\n[ \t]", "", text)  # folded lines
    for card in re.findall(r"BEGIN:VCARD(.*?)END:VCARD", text, re.S | re.I)[:MAX_ROWS]:
        f: dict[str, list[tuple[str, str]]] = {}
        for line in card.split("\n"):
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            parts = key.split(";")
            name, params = parts[0].split(".")[-1].upper(), ";".join(parts[1:]).upper()
            if "QUOTED-PRINTABLE" in params:
                value = quopri.decodestring(value.encode()).decode("utf-8", errors="replace")
            value = value.replace("\\,", ",").replace("\\;", "\x00").replace("\\n", " ").strip()
            f.setdefault(name, []).append((params, value))

        def first(k, f=f):
            return f[k][0][1] if f.get(k) else ""

        fn = first("FN").replace("\x00", ";")
        if not fn and first("N"):
            n = first("N").split(";")
            fn = " ".join(x for x in (n[1:2] + n[2:3] + n[0:1]) if x)
        tels = f.get("TEL", [])
        tel = next((v for p, v in tels if "CELL" in p and phone_of(v)), "") or next(
            (v for _, v in tels if phone_of(v)), "") or (tels[0][1] if tels else "")
        adr = ", ".join(x.strip() for x in first("ADR").split(";") if x.strip())
        p = _party(fn, tel, first("ORG").split(";")[0], "", adr, "", first("EMAIL"), None, out.warnings)
        if p:
            out.customers.append(p)
    return out


PHONE_IN_TEXT = re.compile(r"(?<![\d+])(?:\+?91[\s-]?|0)?[6-9](?:[\s-]?\d){9}(?!\d)")
AMOUNT_IN_TEXT = re.compile(r"(?:₹|rs\.?|inr)?\s*(-?\d[\d,]*(?:\.\d{1,2})?)\s*(dr|cr)?\b", re.I)


def parse_text(text: str, need_phones: bool = False) -> ImportData:
    """A pasted list: copied Excel cells (with or without headings), or lines like 'Ramesh 98765 43210 500' /
    'Anbu Stores - +91 91234 56789 - ₹1,200 dr'. Each line: the mobile, then an amount = what they owe, the rest =
    the name."""
    text = (text or "").strip()
    first = text.split("\n", 1)[0]
    if "\t" in first or "," in first or ";" in first:
        out = parse_sheet(text.encode("utf-8"), "pasted.csv")
        if out.customers or out.items or out.suppliers:
            out.source = "Pasted list"
            return out
    out = ImportData(source="Pasted list")
    lines = [x for x in text.splitlines()[:MAX_ROWS] if x.strip()]
    if need_phones and sum(1 for x in lines if PHONE_IN_TEXT.search(x)) * 2 < len(lines):
        return out  # a file that is not a list of people
    for line in lines:
        line = _clean(line.replace("\t", " "))
        if not line:
            continue
        m = PHONE_IN_TEXT.search(line)
        phone = m.group(0) if m else ""
        rest = (line[:m.start()] + " " + line[m.end():]) if m else line
        bal = None
        for a in AMOUNT_IN_TEXT.finditer(rest):
            if a.group(1).strip("-").replace(",", "").replace(".", "").isdigit():
                bal = _money(a.group(1) + (a.group(2) or ""))
                rest = rest[:a.start()] + " " + rest[a.end():]
                break
        name = _clean(re.sub(r"^[\s\-:,.|]+|[\s\-:,.|]+$", "", re.sub(r"\s[\-:|]+\s", " ", f" {rest} ")))
        if not name and phone:
            out.warnings.append(f"Row {_clean(phone)} skipped: no name")
            continue
        p = _party(name, phone, balance=bal, warnings=out.warnings)
        if p:
            out.customers.append(p)
    return out


def _supplier_money(raw) -> int | None:
    """What the shop owes a supplier: a plain number is owed; with Dr/Cr, Cr = owed, Dr = paid in advance."""
    paise = _money(raw)
    if paise is None:
        return None
    return -paise if re.search(r"(dr|cr)\s*$", _clean(raw).lower()) else paise


def parse(data: bytes, filename: str = "") -> ImportData:
    head = data[:2000].lstrip()
    if head.startswith(b"<") or head.startswith(b"\xef\xbb\xbf<") or head.startswith(b"\xff\xfe"):
        if head.startswith(b"\xff\xfe"):  # Tally often writes UTF-16
            data = data.decode("utf-16").encode("utf-8")
            data = re.sub(rb'encoding="[^"]+"', b'encoding="utf-8"', data, count=1)
        out = parse_tally(data)
    elif head.lstrip(b"\xef\xbb\xbf").upper().startswith(b"BEGIN:VCARD"):
        out = parse_vcf(data)
    else:
        out = parse_sheet(data, filename)
        if not (out.customers or out.items or out.suppliers) and data[:2] != b"PK":
            out = parse_text(data.decode("utf-8-sig", errors="replace"), need_phones=True)
    return finish(out)


def finish(out: ImportData) -> ImportData:
    """The same customer or supplier twice in one file is kept once."""
    out.customers = _dedupe(out.customers, out.warnings)
    out.suppliers = _dedupe(out.suppliers, out.warnings)
    return out


# ---------------- several files at once (item lists, customer list, supplier list) ----------------

MAX_FILES = 10


def parse_many(files: list[tuple[str, bytes]]) -> ImportData:
    """Each file read on its own (what it holds from its columns, its name and its sheet names), then put together:
    the same customer, supplier or item in two files is added once. A file that can't be read is listed, not fatal."""
    parts = []
    for name, data in files[:MAX_FILES]:
        try:
            d = parse(data, name)
        except Exception:  # noqa: BLE001 - any broken file: listed as not read
            parts.append({"name": name[:80], "error": "bad", "data": None})
            continue
        empty = not (d.customers or d.items or d.suppliers)
        parts.append({"name": name[:80], "error": "nothing" if empty else "", "data": None if empty else d.to_json()})
    return combine(parts)


def combine(parts: list[dict]) -> ImportData:
    read = [(f, ImportData.from_json(f["data"])) for f in parts if f.get("data")]
    if len(parts) == 1 and read:
        out = read[0][1]
        out.files = parts
        return out
    out = ImportData(source=f"{len(parts)} files", files=parts)
    for f, d in read:
        out.customers += d.customers
        out.suppliers += d.suppliers
        out.items += d.items
        out.warnings += [f"{f['name']}: {w}" for w in d.warnings]
        out.used_cols += [c for c in d.used_cols if c not in out.used_cols]
        out.unused_cols += [c for c in d.unused_cols if c not in out.unused_cols]
    out.customers = _dedupe(out.customers, out.warnings)
    out.suppliers = _dedupe(out.suppliers, out.warnings)
    out.items = _dedupe_items(out.items, out.warnings)
    return out


def _dedupe_items(rows: list[Product], warnings: list[str]) -> list[Product]:
    """The same item in two files (an item list and a stock list): kept once, blanks filled from the other file."""
    out: list[Product] = []
    seen: dict[str, Product] = {}
    for p in rows:
        first = seen.get(p.name.lower())
        if first is None:
            seen[p.name.lower()] = p
            out.append(p)
            continue
        for attr in ("hsn", "unit", "gst_bp", "price", "purchase", "stock", "mrp"):
            if not getattr(first, attr) and getattr(p, attr):
                setattr(first, attr, getattr(p, attr))
        warnings.append(f"{p.name} is in the files twice: added once")
    return out


def move_file(data: ImportData, index: int, to: str) -> ImportData:
    """The owner says a file's people are suppliers (or customers) after all: move them and read the balances again
    the other way (a plain amount is owed both ways; Dr/Cr and you-get/you-give swap)."""
    parts = [dict(f) for f in data.files]
    if to not in ("customers", "suppliers") or not 0 <= index < len(parts) or not parts[index].get("data"):
        return data
    d = ImportData.from_json(parts[index]["data"])
    for p in d.customers if to == "suppliers" else d.suppliers:
        if p.bal_raw:
            p.balance = (_supplier_money(p.bal_raw) if to == "suppliers" else _money(p.bal_raw)) or 0
        else:
            p.balance = -p.balance
    people = d.customers + d.suppliers
    d.customers, d.suppliers = (people, []) if to == "customers" else ([], people)
    parts[index] = {**parts[index], "data": d.to_json()}
    return combine(parts)


# ---------------- what the import changes for records already here (shown before Import now) ----------------

@dataclass
class Already:
    customers: list[tuple[str, int, int]] = field(default_factory=list)  # (name, owes now, opening that is added)
    items: list[tuple[str, str, str]] = field(default_factory=list)  # (name, on hand now, on hand after)
    customers_found: int = 0
    items_found: int = 0


def already(db: Session, business: Business, data: ImportData) -> Already:
    """Customers and items the file matches that the shop already has: an opening due is ADDED to what a customer
    already owes here (once), and an item's opening stock changes what is on hand. The owner sees both first."""
    from app.engines import stock

    out = Already()
    for p in data.customers[:MAX_ROWS]:
        c = _find(db, business, p)
        if c is None:
            continue
        out.customers_found += 1
        if p.balance and not db.scalar(select(LedgerEntry.id).where(
                LedgerEntry.business_id == business.id, LedgerEntry.contact_id == c.id,
                LedgerEntry.note == OPENING_NOTE)):
            now = credit.balance(db, c)
            if now:
                out.customers.append((c.name, now, p.balance))
    names = {p.name: p for p in data.items[:MAX_ROWS]}
    if names:
        found = list(db.scalars(select(Item).where(Item.business_id == business.id, Item.name.in_(list(names)))))
        out.items_found = len(found)
        held = stock.on_hand(db, business, found)
        for it in found:
            p = names[it.name]
            if p.stock and stock.dec(p.stock) != stock.dec(it.opening_stock):
                now = held.get(it.id, stock.dec(it.opening_stock))
                after = now - stock.dec(it.opening_stock) + stock.dec(p.stock)
                if now != stock.dec(it.opening_stock):  # bills / purchases moved it here already
                    out.items.append((it.name, gst.qty_text(now), gst.qty_text(after)))
    return out


# ---------------- apply ----------------

@dataclass
class Result:
    customers_new: int = 0
    customers_updated: int = 0
    items_new: int = 0
    items_updated: int = 0
    dues_paise: int = 0
    suppliers_new: int = 0
    suppliers_updated: int = 0
    owed_paise: int = 0  # opening dues to suppliers entered in the books
    stock_paise: int = 0  # opening stock value entered in the books


def _find(db: Session, business: Business, p: Party) -> Contact | None:
    for col, value in ((Contact.gstin, p.gstin), (Contact.wa_id, p.phone), (Contact.name, p.name)):
        if value:
            c = db.scalar(select(Contact).where(Contact.business_id == business.id, col == value))
            if c is not None:
                return c
    return None


def apply(db: Session, business: Business, data: ImportData, now: datetime) -> Result:
    """Create/update customers and items. Imported numbers never count as WhatsApp consent."""
    res = Result()
    for p in data.customers[:MAX_ROWS]:
        c = _find(db, business, p)
        if c is None:
            c = credit.create_contact(db, business, p.name)
            res.customers_new += 1
        else:
            res.customers_updated += 1
        if p.phone and not c.wa_id and not db.scalar(select(Contact.id).where(
                Contact.business_id == business.id, Contact.wa_id == p.phone)):
            c.wa_id = p.phone
        for attr in ("company", "gstin", "address", "state_code", "email"):
            if getattr(p, attr):
                setattr(c, attr, getattr(p, attr))
        if p.credit_limit:
            c.credit_limit_paise = p.credit_limit
        if p.credit_days:
            c.credit_days = p.credit_days
        db.flush()
        if p.balance and not db.scalar(select(LedgerEntry.id).where(
                LedgerEntry.business_id == business.id, LedgerEntry.contact_id == c.id,
                LedgerEntry.note == OPENING_NOTE)):
            credit.add_entry(db, business, c, "credit" if p.balance > 0 else "payment", abs(p.balance),
                             OPENING_NOTE, at=now)
            res.dues_paise += p.balance
    for p in data.items[:MAX_ROWS]:
        item = db.scalar(select(Item).where(Item.business_id == business.id, Item.name == p.name))
        if item is None:
            item = Item(business_id=business.id, name=p.name, created_at=now)
            db.add(item)
            res.items_new += 1
        else:
            res.items_updated += 1
        item.active = True
        item.hsn = p.hsn or item.hsn
        item.unit = p.unit or item.unit
        item.gst_bp = p.gst_bp or item.gst_bp or 0
        item.price_paise = p.price if p.price is not None else item.price_paise
        item.purchase_paise = p.purchase if p.purchase is not None else item.purchase_paise
        item.opening_stock = p.stock or item.opening_stock
        item.mrp_paise = p.mrp if p.mrp else item.mrp_paise
    db.flush()
    from app.engines import barcodes

    barcodes.assign_missing(db, business.id)  # imported items get the shop's own barcode, ready for labels
    if data.suppliers:
        _suppliers(db, business, data.suppliers[:MAX_ROWS], res, now)
    if data.items and books.is_on(business):
        res.stock_paise = post_opening_stock(db, business, now)
    return res


def _suppliers(db: Session, business: Business, rows: list[Party], res: Result, now: datetime) -> None:
    """Suppliers (own table, never customers) with what the shop owed each when the books started: once each."""
    from app.engines import purchases

    for p in rows:
        before = purchases.find_supplier(db, business, p.name, p.gstin)
        s = purchases.supplier_for(db, business, p.name, p.gstin, p.address, p.phone)
        res.suppliers_updated += before is not None
        res.suppliers_new += before is None
        if p.phone and not s.phone:
            s.phone = p.phone[:15]
        if p.state_code and not s.state_code:
            s.state_code = p.state_code
        acc = db.get(Account, s.account_id)
        if not p.balance or not books.is_on(business) or books.has_opening(db, business, acc):
            continue
        books.post(db, business, "opening", [(books.system(db, business, "opening"), p.balance), (acc, -p.balance)],
                   now, f"Opening balance owed to {s.name}" if p.balance > 0 else f"Opening advance to {s.name}",
                   "import", on=business.books_from)
        res.owed_paise += p.balance
    db.flush()


def post_opening_stock(db: Session, business: Business, now: datetime) -> int:
    """Imported opening stock goes into the books (Dr Stock-in-Hand, Cr Opening Balance Adjustment) so the P&L and
    balance sheet start from it, as customer dues do. Only the part not entered yet: a second import adds its
    difference. Returns the value posted (paise, may be negative when a re-import lowered it)."""
    from app.engines import stock

    acc = books.system(db, business, "stock")
    posted = sum(db.scalars(select(VoucherLine.amount_paise).join(Voucher, Voucher.id == VoucherLine.voucher_id).where(
        Voucher.business_id == business.id, Voucher.vtype == "opening", VoucherLine.account_id == acc.id)))
    diff = stock.opening_value(db, business) - posted
    if diff:
        books.post(db, business, "opening", [(acc, diff), (books.system(db, business, "opening"), -diff)], now,
                   "Opening stock (imported items)", "import", on=business.books_from)
    return diff
