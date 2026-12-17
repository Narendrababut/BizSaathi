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

    def to_json(self) -> dict:
        return asdict(self)

    @classmethod
    def from_json(cls, d: dict) -> "ImportData":
        return cls(d.get("source", ""), [Party(**p) for p in d.get("customers", [])],
                   [Product(**p) for p in d.get("items", [])], d.get("warnings", []),
                   [Party(**p) for p in d.get("suppliers", [])])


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


def _party(name, phone="", company="", gstin="", address="", state="", email="", balance=None,
           warnings=None) -> Party | None:
    name = _clean(name)[:120]
    if not name:
        return None
    g = gst.clean_gstin(gstin) if _clean(gstin) else None
    if _clean(gstin) and g is None and warnings is not None:
        warnings.append(f"GSTIN skipped for {name}: not valid")
    st = _clean(state)
    code = g[:2] if g else (st if st in gst.STATES else next(
        (k for k, v in gst.STATES.items() if v.lower() == st.lower()), ""))
    mail = _clean(email).lower()
    return Party(name, credit.normalize_phone(_clean(phone)) or "", _clean(company)[:120], g or "",
                 _clean(address)[:300], code, mail if "@" in mail else "", balance or 0)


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
             "client name", "account name", "display name") + SUPPLIER_NAMES,
    "phone": ("phone", "mobile", "mobile no", "mobile number", "phone no", "phone number", "contact no",
              "contact number", "whatsapp"),
    "company": ("company", "company name", "firm", "firm name", "business name", "mailing name"),
    "gstin": ("gstin", "gst no", "gst number", "gstin/uin", "gst in", "gst"),
    "address": ("address", "billing address", "address line 1", "full address"),
    "state": ("state", "billing state", "place of supply", "state name"),
    "email": ("email", "email id", "e-mail", "email address"),
    "balance": ("opening balance", "balance", "receivable", "receivable balance", "outstanding", "due",
                "amount due", "closing balance", "current balance", "total due", "payable", "payable balance"),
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
    return re.sub(r"\s+", " ", re.sub(r"[_*:]", " ", str(h or "")).strip().lower())


def _map(headers: list[str], spec: dict) -> dict[str, int]:
    found = {}
    norm = [_norm(h) for h in headers]
    for key, names in spec.items():
        for n in names:  # earlier synonyms win
            if n in norm and norm.index(n) not in found.values():
                found[key] = norm.index(n)
                break
    return found


def _rows(data: bytes, filename: str) -> list[list[list]]:
    """Every sheet as rows. xlsx via openpyxl; anything else as CSV text."""
    if data[:2] == b"PK":
        from openpyxl import load_workbook

        from app.ai.bill_photo import check_zip

        check_zip(data)
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        return [[list(r) for r in ws.iter_rows(values_only=True)][:MAX_ROWS + 20] for ws in wb.worksheets]
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    return [list(csv.reader(io.StringIO(text)))[:MAX_ROWS + 20]]


def _cell(row: list, m: dict, k: str):
    return row[m[k]] if k in m and m[k] < len(row) and row[m[k]] is not None else ""


def parse_sheet(data: bytes, filename: str = "") -> ImportData:
    out = ImportData(source="Excel/CSV")
    for rows in _rows(data, filename):
        # the header is the first row (in the top 10) that names a name column
        for h, header in enumerate(rows[:10]):  # noqa: B007 - h is used after the loop
            heads = ["" if c is None else str(c) for c in header]
            cmap, imap = _map(heads, CUSTOMER_COLS), _map(heads, ITEM_COLS)
            is_items = "name" in imap and len(set(imap) & {"hsn", "rate", "price", "stock", "unit"}) >= 2 and (
                _norm(heads[imap["name"]]) in ITEM_COLS["name"][:5] or "hsn" in imap)
            if is_items or "name" in cmap:
                break
        else:
            continue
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
                kind = _norm(cell(cmap, "type"))
                supplier = _norm(heads[cmap["name"]]) in SUPPLIER_NAMES or any(w in kind for w in SUPPLIER_WORDS)
                raw = cell(cmap, "balance")
                p = _party(cell(cmap, "name"), cell(cmap, "phone"), cell(cmap, "company"), cell(cmap, "gstin"),
                           cell(cmap, "address"), cell(cmap, "state"), cell(cmap, "email"),
                           _supplier_money(raw) if supplier else _money(raw), out.warnings)
                if p:
                    (out.suppliers if supplier else out.customers).append(p)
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
        return parse_tally(data)
    return parse_sheet(data, filename)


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
