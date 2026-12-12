"""Read bills from DIGITAL documents without AI: Excel, CSV, Word, text PDFs (the kind Tally, Vyapar, Busy, Zoho
or a spreadsheet produce). Free, so it runs first; only photos and scanned PDFs need the AI.

It returns the same dict shape the AI answers with (bill_photo.SCHEMA), so bill_photo.to_draft() does the rest and
our own code adds everything up. Like the AI, it only COPIES what is written: a line is taken only when its columns
are labelled (a header row) or when its own numbers agree (qty x rate = amount), so totals, tax rows and addresses
are not mistaken for items. The owner always checks the filled-in form before anything is saved.
"""

import csv
import io
import re
from decimal import Decimal, InvalidOperation

from app.engines import gst

MAX_ROWS = 400

# Header words, lower case, matched against whole cells (spaces/dots/brackets ignored).
HEADERS = {
    "name": ("item", "items", "itemname", "description", "descriptionofgoods", "itemdescription", "particulars",
             "product", "productname", "goods", "material", "name", "itemdetails", "descriptionofgoodsservices"),
    "hsn": ("hsn", "sac", "hsnsac", "hsncode", "hsnsaccode"),
    "qty": ("qty", "quantity", "nos", "pcs", "qtyunit"),
    "unit": ("unit", "uom", "per", "units"),
    "rate": ("rate", "price", "unitprice", "rateperunit", "mrp", "ratersp", "rate₹", "priceperunit", "rateincl"),
    "disc": ("disc", "discount", "disc%", "discount%", "dis", "dis%"),
    "gst": ("gst", "gst%", "gstrate", "taxrate", "tax%", "igst%", "gstrate%", "rateoftax"),
    "amount": ("amount", "amt", "total", "value", "linetotal", "taxablevalue", "taxable", "amount₹", "totalamount"),
    # Columns we recognise only so their numbers don't spill into a neighbour: never copied.
    "skip": ("#", "sl", "slno", "sno", "sr", "srno", "s", "no", "tax", "taxamt", "taxamount", "cgst", "sgst", "igst",
             "cess", "cgstamt", "sgstamt", "igstamt", "gstamt", "gstamount", "batch", "exp", "expiry", "mfg"),
}
SKIP_WORDS = re.compile(
    r"\b(sub\s*-?\s*total|grand\s*total|total|cgst|sgst|igst|utgst|cess|round(ed)?\s*off|tax(able)?|discount|"
    r"amount\s+in\s+words|rupees|balance|received|paid|freight|e\s*&\s*o\s*e|bank|ifsc|a/c|terms)\b", re.I)
TOTAL_RX = re.compile(r"\b(grand\s*total|net\s*amount|total\s*amount|invoice\s*total|amount\s*payable|total)\b"
                      r"[^\d₹]*(?:rs\.?|inr|₹)?\s*([\d,]+(?:\.\d{1,2})?)", re.I)
GSTIN_RX = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
PHONE_RX = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{4}[\s-]?\d{5})(?!\d)")
EMAIL_RX = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PARTY_LABEL = re.compile(r"^\s*(?:bill(?:ed)?\s*to|buyer|customer|party|consignee|ship(?:ped)?\s*to|sold\s*to|"
                         r"to|m/s\.?)\s*[:\-]?\s*(.*)$", re.I)


def _key(cell: str) -> str:
    return re.sub(r"[\s.()\[\]/_:-]+", "", str(cell or "").lower())


def _num(text: str) -> Decimal | None:
    try:
        return Decimal(str(text).replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").strip())
    except (InvalidOperation, ValueError):
        return None


Cell = tuple[float, str]  # (position, text): column index for CSV, character centre for text


def _rows(text: str, kind: str) -> list[list[Cell]]:
    """Cells per row with their position. CSV text (from Excel/CSV) splits on commas; Word/PDF text on tabs or
    2+ spaces, keeping where each cell sits so values line up under their header even when a column is empty."""
    rows: list[list[Cell]] = []
    if kind == "csv":
        for r in csv.reader(io.StringIO(text)):
            rows.append([(float(i), c.strip()) for i, c in enumerate(r) if c.strip()])
    else:
        for line in text.expandtabs(8).splitlines():
            rows.append([((m.start() + m.end()) / 2, m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)])
    return [r for r in rows if r][:MAX_ROWS]


def _header(row: list[Cell]) -> dict[str, float] | None:
    cols: dict[str, float] = {}
    for pos, cell in row:
        k = _key(cell)
        for field, words in HEADERS.items():
            if field == "skip" and k in words:
                cols[f"skip{pos}"] = pos
                break
            if field not in cols and (k in words or (field == "gst" and k.startswith("gst") and "%" in k)):
                cols[field] = pos
                break
    return cols if "name" in cols and ("qty" in cols or "rate" in cols or "amount" in cols) else None


def _money(text: str) -> str:
    return re.sub(r"^(?:rs\.?|inr|₹)\s*", "", text.strip(), flags=re.I)


def _item(name: str, qty: str, rate: str, *, hsn="", unit="", disc="", gst_rate="") -> dict:
    return {"name": name, "hsn": hsn, "qty": qty or "1", "unit": unit, "rate": _money(rate), "discount": disc,
            "gst_rate": gst_rate}


def _place(row: list[Cell], cols: dict[str, float], csv_mode: bool) -> dict[str, str]:
    """Each cell goes to the header column nearest to it (exact column for CSV)."""
    out: dict[str, str] = {}
    for pos, text in row:
        if csv_mode:
            field = next((f for f, c in cols.items() if c == pos), None)
        else:
            field = min(cols, key=lambda f: abs(cols[f] - pos))
        if field and not field.startswith("skip"):
            out[field] = (out[field] + " " + text) if field in out else text
    return out


def _from_table(rows: list[list[Cell]], csv_mode: bool) -> list[dict]:
    """Rows under a header row; stops at the totals block after some items."""
    for h, row in enumerate(rows):
        cols = _header(row)
        if cols is None:
            continue
        items: list[dict] = []
        for r in rows[h + 1:]:
            cell = _place(r, cols, csv_mode)
            name = cell.get("name", "").strip()
            line = " ".join(t for _, t in r)
            if not name or _num(name) is not None or SKIP_WORDS.search(name):
                if items and SKIP_WORDS.search(line):
                    break  # the totals block
                continue
            qty_cell = cell.get("qty", "")
            qty_raw = (re.findall(r"\d[\d,]*(?:\.\d+)?", qty_cell) or ["1"])[0].replace(",", "")
            unit = cell.get("unit") or re.sub(r"[\d.,\s]", "", qty_cell)[:10]
            rate, amount = _money(cell.get("rate", "")), _money(cell.get("amount", ""))
            if not rate and amount:  # only a line amount: rate = amount / qty would be maths, so keep qty 1
                rate, qty_raw = amount, "1"
            if not rate or _num(rate) is None or _num(qty_raw) is None:
                continue
            items.append(_item(name, qty_raw, rate, hsn=re.sub(r"\D", "", cell.get("hsn", "")), unit=unit,
                               disc=cell.get("disc", "").strip(),
                               gst_rate=(re.findall(r"\d+(?:\.\d+)?", cell.get("gst", "")) or [""])[0]))
        if items:
            return items
    return []


NUM_TOKEN = re.compile(r"^(?:rs\.?|₹)?(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,3})?|\d+(?:\.\d{1,3})?)$", re.I)


def _from_lines(rows: list[list[Cell]]) -> list[dict]:
    """No header: a line counts only if two of its numbers multiply to a third (qty x rate = amount).
    The name is everything before the first of those numbers ("Putty 40kg 6 850 5100" -> "Putty 40kg")."""
    items = []
    for r in rows:
        line = " ".join(t for _, t in r)
        if SKIP_WORDS.search(line) or GSTIN_RX.search(line):
            continue
        tokens = re.sub(r"(?i)\b(rs\.?)\s+(?=\d)", r"\1", line).split()
        nums = [(i, NUM_TOKEN.match(t).group(1)) for i, t in enumerate(tokens) if NUM_TOKEN.match(t)]
        found = None
        for a in range(len(nums)):
            for b in range(a + 1, len(nums)):
                for c in range(b + 1, len(nums)):
                    x, y, z = (_num(nums[n][1]) for n in (a, b, c))
                    if x and y and z and abs(x * y - z) <= Decimal("0.5"):
                        found = (nums[a], nums[b])
                        break
                if found:
                    break
            if found:
                break
        if not found:
            continue
        (first, qty), (_, rate) = found
        name_tokens = tokens[:first]
        if name_tokens and re.fullmatch(r"\d{1,3}[.)]?", name_tokens[0]):
            name_tokens = name_tokens[1:]  # serial number
        name = " ".join(name_tokens).strip(" -:|")
        if not name or not re.search(r"[A-Za-z\u0900-\u0D7F]", name):
            continue
        if _num(qty) > _num(rate):  # "Cement 400 10 4000": rate written first
            qty, rate = rate, qty
        items.append(_item(name, qty.replace(",", ""), rate))
    return items


def _party(text: str, own_gstin: str, own_phone: str) -> dict:
    party = {"name": "", "company": "", "phone": "", "email": "", "gstin": "", "address": ""}
    for g in GSTIN_RX.findall(text.upper()):
        if g != own_gstin and gst.clean_gstin(g):
            party["gstin"] = g
            break
    own_digits = own_phone[-10:] if own_phone else ""
    for p in PHONE_RX.findall(text):
        digits = re.sub(r"\D", "", p)
        if digits != own_digits:
            party["phone"] = digits
            break
    m = EMAIL_RX.search(text)
    party["email"] = m.group(0) if m else ""
    lines = [ln.strip() for ln in text.splitlines()]
    for n, line in enumerate(lines):
        lab = PARTY_LABEL.match(line)
        if not lab:
            continue
        rest = re.split(r"\s{2,}|\t", lab.group(1).strip())[0].strip(" ,:")
        if not rest:  # "Bill to:" with the name on the next line
            rest = next((ln for ln in lines[n + 1:n + 3] if ln), "")
            rest = re.split(r"\s{2,}|\t", rest)[0].strip(" ,:")
        if rest and not any(ch.isdigit() for ch in rest) and len(rest) <= 80:
            party["name"] = rest
            break
    return party


def read(text: str, kind: str = "text", own_gstin: str = "", own_phone: str = "") -> dict | None:
    """Text of a digital document -> AI-shaped dict, or None when nothing usable is found (then AI may try).
    kind: 'csv' for spreadsheet text, anything else for free text."""
    if not text or not text.strip():
        return None
    rows = _rows(text, kind)
    items = _from_table(rows, kind == "csv") or _from_lines(rows)
    party = _party(text, (own_gstin or "").upper(), own_phone or "")
    total = ""
    for m in TOTAL_RX.finditer(text):
        total = m.group(2)  # the last "total" in the document is the grand total
    if not items and not (party["phone"] or party["email"] or party["gstin"]):
        return None
    return {"kind": "sales" if items else "card", "party": party, "items": items[:30], "total": total,
            "paid": False}


def pdf_text(data: bytes) -> str:
    """Text layer of a PDF (empty for scanned PDFs: those need the AI)."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        out = []
        for page in reader.pages[:10]:
            try:
                out.append(page.extract_text(extraction_mode="layout") or "")
            except Exception:  # noqa: BLE001 - one odd page: keep the rest
                out.append(page.extract_text() or "")
        return "\n".join(out)[:60_000]
    except Exception:  # noqa: BLE001 - broken/encrypted PDF: let the AI (or the owner) handle it
        return ""
