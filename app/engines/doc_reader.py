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

from app.engines import doc_layout, gst

MAX_ROWS = 400

# Header words, lower case, matched against whole cells (spaces/dots/brackets ignored).
HEADERS = {
    "name": ("item", "items", "itemname", "description", "descriptionofgoods", "itemdescription", "particulars",
             "product", "productname", "goods", "material", "name", "itemdetails", "descriptionofgoodsservices"),
    "hsn": ("hsn", "sac", "hsnsac", "hsncode", "hsnsaccode"),
    "code": ("code", "itemcode", "productcode", "materialcode", "partno", "partnumber", "partcode", "sku",
             "skucode", "articleno", "articlecode", "catno", "catalogueno", "catalogno", "modelno", "itemno",
             "productid", "itemid", "materialno", "article"),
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
GSTIN_RX = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
PHONE_RX = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?([6-9]\d{4}[\s-]?\d{5})(?!\d)")
EMAIL_RX = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PARTY_LABEL = re.compile(r"^\s*(?:bill(?:ed)?\s*to|buyer|customer|party|consignee|ship(?:ped)?\s*to|sold\s*to|"
                         r"to|m/s\.?)\s*[:\-]?\s*(.*)$", re.I)


NOT_A_NAME = re.compile(r"(?i)^(gstin|gst|code|id|no\b|name\s*:|p\.?\s*o\b|phone|mobile|contact|state|address|"
                        r"details|place)")
# Words that mark the buyer's part of a document ("Details of Receiver (Billed To)", "Customer GSTIN").
BUYER_RX = re.compile(r"(?i)\b(bill(?:ed)?\s*to|buyer|receiver|consignee|ship(?:ped)?\s*to|sold\s*to|customer|"
                      r"(?<!for )recipient|purchaser|party\s*(?:name)?\s*:)")
TITLE_RX = re.compile(r"(?i)^(proforma\s*invoice|tax\s*invoice|invoice|bill\s*of\s*supply|credit\s*note|debit\s*note|"
                      r"cash\s*memo|"
                      r"estimate|quotation|original|duplicate|triplicate|retail\s*invoice|sales\s*invoice)\b")
DOC_NO_RX = re.compile(r"(?i)\b(?:invoice|inv|bill|credit\s*note|debit\s*note|document|voucher)\s*(?:no|number|#)"
                       r"\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{2,24})")
DATE_RX = re.compile(r"(?i)\bdate[d]?\s*[:\-]?\s*(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b")
REF_RX = re.compile(r"(?i)\boriginal\s*(?:invoice|bill)\s*(?:no|number)\.?\s*[:\-]?\s*([A-Z0-9][A-Z0-9/\-]{2,24})")
MONEY_RX = re.compile(r"(?<![\d.%/-])(\d{1,3}(?:,\d{2,3})+(?:\.\d{1,2})?|\d+\.\d{1,2}|\d+)(?![\d%])")
TOTAL_WORDS = (re.compile(r"(?i)net\s*amount\s*payable|amount\s*payable|net\s*payable|invoice\s*value"),
               re.compile(r"(?i)grand\s*total|invoice\s*total|bill\s*total|net\s*amount|total\s*amount"),
               re.compile(r"(?i)\btotal\b"))


def _key(cell: str) -> str:
    return re.sub(r"[\s.()\[\]/_:-]+", "", str(cell or "").lower())


CURRENCY = re.compile(r"(?i)^\s*(?:rs\.?|inr|[₹₨ī])\s*")


def _num(text: str) -> Decimal | None:
    try:
        return Decimal(CURRENCY.sub("", str(text)).replace(",", "").replace("₹", "").replace("₨", "").strip())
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
    return CURRENCY.sub("", text.strip()).replace(",", "")


def _code(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9/._-]", "", text or "")[:40]


def _item(name: str, qty: str, rate: str, *, hsn="", unit="", disc="", gst_rate="", code="") -> dict:
    return {"name": name, "code": _code(code), "hsn": hsn, "qty": qty or "1", "unit": unit, "rate": _money(rate),
            "discount": disc, "gst_rate": gst_rate}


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
                               code=next((t for t in reversed(cell.get("code", "").split()) if CODE_RX.match(t)), ""),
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


# ---------------- ERP layouts: headings and each item spread over several rows ----------------
# (big-ERP invoices: row 1 code + qty + rates, row 2 taxable value + total, row 3 description + tax amounts)

Span = tuple[int, int, str]


def _spans(line: str) -> list[Span]:
    return [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]


SERIAL_RX = re.compile(r"^\s{0,4}(\d{1,6})\.?\s{2,}\S")


def _first_serial(m) -> bool:
    return m is not None and int(m.group(1)) in (1, 10)  # 1, 01, 0001 / SAP's 10, 20, 30


def _columns(header_lines: list[str]) -> list[list]:
    """Header spans from all heading rows, merged where they overlap: [[start, end, 'label words'], ...]."""
    cols: list[list] = []
    for start, end, text in sorted(sp for line in header_lines for sp in _spans(line)):
        for c in cols:
            if start < c[1] and end > c[0]:
                c[0], c[1], c[2] = min(c[0], start), max(c[1], end), c[2] + " " + text.lower()
                break
        else:
            cols.append([start, end, text.lower()])
    return cols


def _role(label: str) -> str | None:
    lab = " ".join(label.split())
    if re.search(r"description|particular|product|item\s*name", lab):
        return "name"
    if re.search(r"\b(hsn|sac)\b", lab):
        return "hsn"
    if re.search(r"\b(item|material|product|part|article|cat(alogue)?|model|sku)\s*(code|no|number|id|#)|\bsku\b",
                 lab):
        return "code"
    if re.search(r"\bqty\b|quantity", lab):
        return "qty"
    for tax in ("cgst", "sgst", "igst"):
        if tax in lab:
            return tax
    if "taxable" in lab:
        return "taxable"
    if "discount" in lab or re.search(r"\bdisc\b", lab):
        return "disc_total" if "total" in lab else "disc"
    if re.search(r"\bbasic\b|\brate\b|\bprice\b|\bmrp\b", lab):
        return "rate"
    if re.search(r"\btotal\b|\bamount\b|\bamt\b", lab):
        return "total"
    return None


def _first_num(values: list[str], pct: bool = False) -> str:
    for v in values:
        v = v.strip()
        if v.endswith("%") == pct and _num(v.rstrip("%")) is not None:
            return v.rstrip("%").strip()
    return ""


HEADER_WORDS = re.compile(r"(?i)\b(qty|rate|hsn|discount\d?|description|amt|uom|taxable|sr|code|item|value|pkg)\b")
PAGE_JUNK = re.compile(r"(?i)page\s*no|invoice\s*no|receiver\s*:|consignee|continued")


def _roles(cols: list[list]) -> dict[int, str] | None:
    roles: dict[int, str] = {}
    for i, c in enumerate(cols):
        role = _role(c[2])
        if role and (role not in roles.values() or role in ("disc", "total")):
            roles[i] = role
    for i, c in enumerate(cols):  # "Item Code" next to the description: long descriptions spill into it
        if roles.get(i) in (None, "code") and re.search(r"\bitem\b", c[2]) and roles.get(i + 1) == "name":
            roles[i] = "name2"
    ok = "name" in roles.values() and "qty" in roles.values() and {"rate", "taxable"} & set(roles.values())
    return roles if ok else None


def _cells(block: list[str], cols: list[list], roles: dict[int, str]) -> dict[str, list[str]]:
    cells: dict[str, list[str]] = {}
    for ln in block:
        for start, end, value in _spans(ln):
            best = max(range(len(cols)), key=lambda i: (min(end, cols[i][1]) - max(start, cols[i][0]),
                                                        -abs((start + end) / 2 - (cols[i][0] + cols[i][1]) / 2)))
            if best in roles:
                cells.setdefault(roles[best], []).append(value)
    return cells


CODE_RX = re.compile(r"^(?=.*\d)[A-Za-z0-9][A-Za-z0-9/._-]{3,39}$")


def _block_item(block: list[str], cols: list[list], roles: dict[int, str]) -> dict | None:
    cells = _cells(block, cols, roles)
    names = [v for v in cells.get("name", []) if re.search(r"[A-Za-z]", v)]
    spill = [v for v in cells.get("name2", []) if re.search(r"[A-Za-z]", v)]
    name = next((v for v in reversed(names + spill) if " " in v), (names or spill or [""])[0])
    code = next((v for v in cells.get("code", []) if CODE_RX.match(v)), "")
    if not code:  # "Item Code / Item Description" in one column: the code is the single word with digits
        label = " ".join(c[2] for i, c in enumerate(cols) if roles.get(i) in ("name", "name2"))
        if re.search(r"\bcode\b", label):
            code = next((v for v in cells.get("name", []) + cells.get("name2", [])
                         if CODE_RX.match(v) and v != name), "")
    qty = _first_num(cells.get("qty", []))
    rate = _first_num(cells.get("rate", []))
    taxable = _first_num(cells.get("taxable", []))
    if not name or not qty or not (rate or taxable):
        return None
    disc = _first_num(cells.get("disc_total", [])) or _first_num(cells.get("disc", []))
    if not rate:  # only the taxable value: keep it as one line at that value
        rate, qty, disc = taxable, "1", ""
    gst_rate = ""
    c_rate, s_rate, i_rate = (_first_num(cells.get(t, []), pct=True) for t in ("cgst", "sgst", "igst"))
    if i_rate and _num(i_rate):
        gst_rate = format(_num(i_rate).normalize(), "f")
    elif c_rate and s_rate:
        gst_rate = format((_num(c_rate) + _num(s_rate)).normalize(), "f")
    unit = next((v for v in cells.get("qty", []) if re.fullmatch(r"[A-Za-z]{1,6}", v)), "")
    hsn = re.sub(r"\D", "", "".join(cells.get("hsn", [])))[:8]
    return _item(name[:80], qty, rate, hsn=hsn if gst.HSN_RX.match(hsn) else "", unit=unit,
                 disc=disc if disc and _num(disc) else "", gst_rate=gst_rate, code=code)


def _from_blocks(text: str) -> list[dict]:
    lines = [ln for ln in text.expandtabs(8).splitlines()[:MAX_ROWS] if ln.strip()]
    first = next((n for n, ln in enumerate(lines) if _first_serial(SERIAL_RX.match(ln))
                  and len(_spans(ln)) >= 4), None)
    if first is None:
        return _from_anchors(lines)
    header = [ln for ln in lines[max(0, first - 6):first] if len(HEADER_WORDS.findall(ln)) >= 2]
    cols = _columns(header)
    roles = _roles(cols)
    if roles is None:
        return []
    items, block, pending = [], None, []
    for ln in lines[first:]:
        if SERIAL_RX.match(ln) and len(_spans(ln)) >= 4:
            if block:
                items.append(_block_item(block, cols, roles))
            if len(pending) >= 2 and _roles(_columns(pending)):  # the next page repeats the headings
                cols = _columns(pending)
                roles = _roles(cols)
            block, pending = [ln], []
        elif re.match(r"(?i)\s*(total|sub\s*total|net\s*amount|grand)\b", ln):
            break
        elif len(HEADER_WORDS.findall(ln)) >= 2 or PAGE_JUNK.search(ln) or TITLE_RX.match(ln.strip()):
            if block:  # page footer/header: this item is complete
                items.append(_block_item(block, cols, roles))
                block = None
            if len(HEADER_WORDS.findall(ln)) >= 2:
                pending.append(ln)
        elif block is not None:
            block.append(ln)
        if len(items) >= 50:
            break
    if block:
        items.append(_block_item(block, cols, roles))
    return [i for i in items if i]


def _from_anchors(lines: list[str]) -> list[dict]:
    """No serial numbers: the headings give the columns, and an item starts at each row with a number under the
    quantity heading and one under the rate (or taxable value) heading."""
    for h in range(len(lines)):
        if len(HEADER_WORDS.findall(lines[h])) < 2:
            continue
        header = [ln for ln in lines[h:h + 4] if len(HEADER_WORDS.findall(ln)) >= 1]
        cols = _columns(header)
        roles = _roles(cols)
        if roles is None:
            continue
        items, block = [], None
        for ln in lines[h + len(header):]:
            if re.match(r"(?i)\s*(total|sub\s*total|net\s*amount|grand|amount\s*in\s*words)\b", ln):
                break
            c = _cells([ln], cols, roles)
            if _first_num(c.get("qty", [])) and (_first_num(c.get("rate", [])) or _first_num(c.get("taxable", []))):
                if block:
                    items.append(_block_item(block, cols, roles))
                block = [ln]
            elif block is not None and not PAGE_JUNK.search(ln) and len(HEADER_WORDS.findall(ln)) < 2:
                block.append(ln)
            if len(items) >= 50:
                break
        if block:
            items.append(_block_item(block, cols, roles))
        items = [i for i in items if i]
        if items:
            return items
    return []


# ---------------- one-row tables (Tally, Vyapar, most billing software) ----------------
# A heading row (plus a second heading row under it: "No.", "Price/ Unit"), then per item one row with its numbers
# and maybe more rows with the rest of its description. Columns are found from the heading on every page (each
# page can place them differently). The serial number may be glued to the code ("10GWCS12" = item 10, GWCS12).

GRID_STOP = re.compile(r"(?i)^\s*(sub\s*-?\s*total|total|grand\s*total|net\s*amount|amount\s*chargeable|"
                       r"tax\s*type|(c|s|i|ut)gst\b|round(ed)?\s*off|continued|less\b|add\b)")
GRID_ROLE_WORDS = re.compile(r"(?i)\b(qty|quantity|rate|price|hsn|sac|disc|discount|description|particulars|item|"
                             r"amount|amt|taxable|gst|per|uom|unit|mrp)\b")
TAX_AT = re.compile(r"(?i)\b(cgst|sgst|igst|utgst)\b[^%\n]{0,12}?(\d{1,2}(?:\.\d{1,2})?)\s*%")
HSN_RATE = re.compile(r"^\s*(\d{4,8})\s+[\d,]+\.\d{2}\s+(\d{1,2}(?:\.\d{1,2})?)\s*%")


def _grid_role(label: str) -> str | None:
    lab = " ".join(label.lower().split())
    if re.fullmatch(r"(sl|sr|s)\.?\s*(no\.?)?|#|no\.?", lab):
        return "serial"
    if re.search(r"taxable", lab) and re.search(r"price|unit|rate", lab):
        return "rate"  # "Taxable Price/ Unit": the rate before GST
    if re.fullmatch(r"(dp|mrp|list\s*price)", lab):
        return None  # a list price before the trade discount: the taxable rate is the one to copy
    if re.fullmatch(r"per|uom|unit", lab):
        return "unit"
    if re.search(r"\bgst\b|tax\s*%|rate\s*of\s*tax", lab) and not re.search(r"amt|amount", lab):
        return "gst"
    return _role(lab)


def _grid_header(lines: list[str], n: int) -> tuple[list[list], dict[int, str]] | None:
    ln = lines[n]
    if len(GRID_ROLE_WORDS.findall(ln)) < 3 or re.search(r"\d{3,}", ln):
        return None
    heads = [ln]
    if n + 1 < len(lines) and not re.search(r"\d", lines[n + 1]) and len(_spans(lines[n + 1])) <= 4:
        heads.append(lines[n + 1])  # "No." / "Price/ Unit" under the heading
    cols = _columns(heads)
    roles = {}
    for i, c in enumerate(cols):
        role = _grid_role(c[2])
        if role and role not in roles.values():
            roles[i] = role
    if "name" not in roles.values() or "qty" not in roles.values() or not {"rate", "total"} & set(roles.values()):
        return None
    return cols, roles


def _bill_gst(text: str) -> tuple[str, dict[str, str]]:
    """GST printed once for the bill ("CGST @ 9%", HSN summary rows) when the lines carry none:
    -> (one rate for every line or "", rate per HSN)."""
    per_hsn = {}
    for ln in text.splitlines():
        m = HSN_RATE.match(ln)
        if m:
            per_hsn[m.group(1)] = m.group(2)
    rates: dict[str, set] = {}
    for kind, r in TAX_AT.findall(text):
        rates.setdefault(kind.lower(), set()).add(Decimal(r))
    one = ""
    if rates.get("igst") and len(rates["igst"]) == 1 and not rates.get("cgst"):
        one = format(next(iter(rates["igst"])).normalize(), "f")
    elif rates.get("cgst") and len(rates["cgst"]) == 1 and rates.get("sgst") == rates["cgst"]:
        one = format((2 * next(iter(rates["cgst"]))).normalize(), "f")
    if not per_hsn and not one:
        return "", {}
    if per_hsn and set(per_hsn) and len({r for r in per_hsn.values()}) >= 1:
        # the summary's column is CGST (half) when the bill is split CGST/SGST
        half = bool(rates.get("cgst")) or "cgst" in text.lower()
        per_hsn = {h: format((Decimal(r) * (2 if half else 1)).normalize(), "f") for h, r in per_hsn.items()}
    return one, per_hsn


def _grid_item(cells: dict[str, list[str]], serial: int) -> dict | None:
    # a short "4 GW12 GEAR WRENCH" starting under "Sl" is still the description
    names = [v for v in cells.get("serial", []) + cells.get("name", []) if re.search(r"[A-Za-zऀ-ൿ]", v)]
    if not names:
        return None
    name = " ".join(names)
    if serial:  # "10GWCS12", and for two-digit serials "191735" (item 19, code 1735)
        glued = r"|(?=\d{3})" if serial >= 10 else ""
        name = re.sub(rf"^\s*0*{serial}(?:[.)]\s*|\s+|(?=[A-Za-z]){glued})", "", name)
    qty_cell = " ".join(cells.get("qty", []))
    q = re.search(r"\d[\d,]*(?:\.\d+)?", qty_cell)
    rate_cell = " ".join(cells.get("rate", []))
    unit_cell = " ".join(cells.get("unit", []))
    if not re.search(r"\d", rate_cell) and re.match(r"\s*[\d,]+\.\d+\s", unit_cell + " "):
        # "82.00 NOS" printed across the Rate and per columns
        rate_cell, unit_cell = unit_cell.split()[0], " ".join(unit_cell.split()[1:])
    r = re.search(r"\d[\d,]*(?:\.\d+)?", CURRENCY.sub("", rate_cell))
    amount = _money(" ".join(cells.get("total", [])).split(" ")[0] if cells.get("total") else "")
    if not q:
        return None
    qty = q.group(0).replace(",", "")
    rate = r.group(0).replace(",", "") if r else ""
    if not rate and amount and _num(amount):
        rate, qty = amount, "1"
    if not rate or not _num(rate) or not _num(qty):
        return None
    unit = unit_cell or re.sub(r"[\d.,\s]", "", qty_cell) or re.sub(r"[\d.,\s₹₨]", "", rate_cell)
    disc = "".join(cells.get("disc", [])).replace(" ", "")
    gst_cell = "".join(cells.get("gst", [])).replace(" ", "")
    g = re.search(r"\d+(?:\.\d+)?", gst_cell)
    hsn = re.sub(r"\D", "", "".join(cells.get("hsn", [])))[:8]
    code = next((v for v in cells.get("code", []) if CODE_RX.match(v)), "")
    if not code:  # "HDC6110 SDS HAMMERING DRILL": the first word, when it has letters and digits
        first = name.split(" ", 1)[0]
        if CODE_RX.match(first) and re.search(r"[A-Za-z]", first) and " " in name:
            code = first
    it = _item(name[:80], qty, rate, hsn=hsn if gst.HSN_RX.match(hsn) else "", unit=unit[:10],
               disc=disc if disc and _num(disc.rstrip("%")) is not None and _num(disc.rstrip("%")) > 0 else "",
               gst_rate=g.group(0) if g else "", code=code)
    if amount and _num(amount) is not None:
        it["amount"] = amount
    return it


def _from_grid(text: str) -> list[dict]:
    lines = [ln for ln in text.expandtabs(8).splitlines()[:MAX_ROWS] if ln.strip()]
    items: list[dict] = []
    head = None
    cur: dict[str, list[str]] | None = None
    serial = 0
    for n, ln in enumerate(lines):
        found = _grid_header(lines, n)
        if found:
            if cur:
                items.append(_grid_item(cur, serial))
            head, cur = found, None
            continue
        if head is None:
            continue
        if GRID_STOP.match(ln) or PAGE_JUNK.search(ln):
            if cur:
                items.append(_grid_item(cur, serial))
            cur = None
            if GRID_STOP.match(ln) and items and not re.search(r"(?i)continued", ln):
                head = None  # the totals: wait for the next page's heading (if any)
            continue
        cols, roles = head
        cells = _cells([ln], cols, roles)
        numbers = [v for k in ("qty", "rate", "total") for v in cells.get(k, []) if re.search(r"\d", v)]
        if cells.get("qty") and re.search(r"\d", " ".join(cells["qty"])) and len(numbers) >= 2:
            if cur:
                items.append(_grid_item(cur, serial))
            serial = sum(1 for i in items if i) + 1
            cur = cells
        elif cur is not None and (cells.get("name") or cells.get("serial")) and not numbers \
                and not SKIP_WORDS.search(ln):
            # the rest of the description
            cur.setdefault("name", []).extend(cells.get("serial", []) + cells.get("name", []))
        elif cur is not None and numbers:
            items.append(_grid_item(cur, serial))
            cur = None
    if cur:
        items.append(_grid_item(cur, serial))
    items = [i for i in items if i]
    if items and not any(i["gst_rate"] for i in items):
        one, per_hsn = _bill_gst(text)
        for i in items:
            i["gst_rate"] = per_hsn.get(i["hsn"], one)
    return items


def _consistent(it: dict) -> bool:
    """The printed line amount is qty x rate less discount (with or without the line's GST)."""
    amount = _num(it.get("amount") or "")
    if amount is None:
        return False
    qty, rate = _num(it.get("qty") or "1") or 0, _num(it.get("rate") or "") or 0
    gross = qty * rate
    d = str(it.get("discount") or "").strip()
    off = gross * (_num(d.rstrip("%")) or 0) / 100 if d.endswith("%") else (_num(d) or 0) if d else 0
    net = gross - off
    g = _num(it.get("gst_rate") or "") or 0
    return min(abs(net - amount), abs(net * (100 + g) / 100 - amount)) <= Decimal("1.0")


# ---------------- learned layout vs the general readers ----------------

def _line_total(it: dict) -> Decimal | None:
    """qty x rate - discount + GST of one read line, as printed (None when a number doesn't read)."""
    qty, rate = _num(it.get("qty") or "1"), _num(it.get("rate") or "")
    if qty is None or rate is None:
        return None
    gross = qty * rate
    d = str(it.get("discount") or "").strip()
    if d.endswith("%"):
        off = gross * (_num(d.rstrip("% ")) or 0) / 100
    else:
        off = (_num(d) or Decimal(0)) if d else Decimal(0)
    rate_pct = _num(it.get("gst_rate") or "") or Decimal(0)
    return (gross - off) * (100 + rate_pct) / 100


def _adds_up(items: list[dict], written: str) -> bool:
    """The lines come to the printed total (within Rs 2 for rounding)."""
    total = _num(written) if written else None
    if not items or total is None:
        return False
    parts = [_line_total(i) for i in items]
    return None not in parts and abs(sum(parts) - total) <= 2


FILL = ("hsn", "discount", "gst_rate", "unit", "code")


def _general(rows, text: str, kind: str) -> list[dict]:
    """The general readers in order; a one-row table reading (_from_grid) replaces their answer when it adds up
    to the printed total and theirs doesn't, or when its lines each agree with their printed amounts."""
    first = _from_table(rows, kind == "csv") or (_from_blocks(text) if kind != "csv" else []) or _from_lines(rows)
    if kind == "csv":
        return first
    written = _total(text)
    if first and _adds_up(first, written):
        return first
    grid = _from_grid(text)
    if not grid:
        return first
    if _adds_up(grid, written) or not first or (all(_consistent(i) for i in grid) and len(grid) >= len(first)):
        return grid
    return first


def _pick(learned: list[dict], general: list[dict], written: str) -> list[dict]:
    """A layout learned from one document can miss what that document didn't have (no discount on it, an HSN
    printed over two rows) or misplace a column. The general reader's lines win when only they add up to the
    printed total; when both read the same quantities and rates, the learned lines take what they left empty."""
    if not learned:
        return general
    if not general:
        return learned
    if _adds_up(general, written) and not _adds_up(learned, written):
        return general
    same = len(learned) == len(general) and all(
        _num(a.get("qty")) == _num(b.get("qty")) and _num(a.get("rate")) == _num(b.get("rate"))
        for a, b in zip(learned, general, strict=True))
    if same:
        learned = [a | {k: b[k] for k in FILL if not str(a.get(k) or "").strip() and b.get(k)}
                   for a, b in zip(learned, general, strict=True)]
    return learned


# ---------------- who is buying, document number, date, total ----------------

def _total(text: str) -> str:
    """The amount on the strongest 'total' line (Net amount payable > Grand total > Total), last number on it."""
    lines = text.splitlines()
    for level, rx in enumerate(TOTAL_WORDS):
        found = ""
        for ln in lines:
            if rx.search(ln) and not re.search(r"(?i)in\s*words", ln):
                nums = MONEY_RX.findall(re.sub(r"₹|₨|Rs\.|(?<=\s)ī(?=\s)", " ", ln))
                if nums and (level < 2 or not found or (_num(nums[-1]) or 0) > (_num(found) or 0)):
                    found = nums[-1]  # plain "Total" lines: the biggest (not the HSN summary's tax total)
        if found:
            return found
    return ""


def _own_is_buyer(text: str, own_gstin: str, own_name: str) -> bool:
    lines = text.splitlines()
    zone: set[int] = set()
    for i, ln in enumerate(lines):
        if BUYER_RX.search(ln):
            zone.update(range(i, i + 9))
    name = " ".join(own_name.lower().split())
    for i, ln in enumerate(lines):
        low = " ".join(ln.lower().split())
        if own_gstin and own_gstin.lower() in low:
            left = low[:low.index(own_gstin.lower())]
            if BUYER_RX.search(left[-60:]) or (i in zone and not left.strip()):
                return True
        if len(name) >= 4 and name in low and i in zone:
            return True
    return False


def _seller_name(text: str) -> str:
    for ln in text.splitlines()[:8]:
        if BUYER_RX.match(ln.strip()):
            break  # the buyer's block starts: the seller's name, if any, was above it
        first = (re.split(r"\s{2,}|\t", ln.strip()) or [""])[0].strip(" ,:")
        if first and not TITLE_RX.match(first) and re.search(r"[A-Za-z]{3}", first) and not GSTIN_RX.search(first) \
                and not BUYER_RX.search(first) and not DOC_NO_RX.search(first) \
                and not re.match(r"(?i)(estimate|quotation|original|duplicate|page)\b", first):
            return first[:120]
    return ""


MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                          "nov", "dec"))}
DATE_WORD_RX = re.compile(r"(?i)\b(\d{1,2})[\s\-/.]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[\s\-/.,]*"
                          r"(\d{2,4})\b")
DATE_ANY_RX = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{2,4})\b")
LABEL_WORDS = re.compile(r"(?i)^(dated?|no\.?|number|delivery|mode|buyer|reference|other)\b")


def _ymd(d: int, mth: int, y: int) -> str:
    y = y + 2000 if y < 100 else y
    if 1 <= d <= 31 and 1 <= mth <= 12 and 2000 <= y <= 2100:
        return f"{y:04d}-{mth:02d}-{d:02d}"
    return ""


def _date_in(s: str) -> str:
    m = DATE_ANY_RX.search(s)
    if m and _ymd(*(int(x) for x in m.groups())):
        return _ymd(*(int(x) for x in m.groups()))
    m = DATE_WORD_RX.search(s)
    return _ymd(int(m.group(1)), MONTHS[m.group(2).lower()[:3]], int(m.group(3))) if m else ""


def _below(text: str, label: re.Pattern) -> str:
    """Boxed headers (Tally): the label on one line, its value right under it in the same column."""
    lines = text.expandtabs(8).splitlines()[:40]
    for i, ln in enumerate(lines):
        m = label.search(ln)
        if not m:
            continue
        for nxt in lines[i + 1:i + 3]:
            for sm in re.finditer(r"\S+(?: \S+)*", nxt):
                if sm.start() <= m.start() + 3 and sm.end() > m.start():
                    return sm.group(0).split("  ")[0].strip()
            if nxt.strip():
                break
    return ""


def _meta(text: str) -> dict:
    out = {"doc_no": "", "doc_date": "", "ref_no": ""}
    for m in DOC_NO_RX.finditer(text):
        if not re.search(r"(?i)original\s*$", text[max(0, m.start() - 12):m.start()]):
            if not LABEL_WORDS.match(m.group(1)):
                out["doc_no"] = m.group(1)
            break
    if not out["doc_no"]:
        v = _below(text, re.compile(r"(?i)\b(?:invoice|bill|estimate|voucher)\s*no\b"))
        if re.fullmatch(r"[A-Z0-9][A-Z0-9/\-]{0,24}", v or ""):
            out["doc_no"] = v
    for m in DATE_RX.finditer(text):
        if re.search(r"(?i)original\s*(invoice\s*)?$", text[max(0, m.start() - 20):m.start()]):
            continue
        out["doc_date"] = _ymd(*(int(x) for x in m.groups()))
        if out["doc_date"]:
            break
    if not out["doc_date"]:
        for m in re.finditer(r"(?i)\bdated?\b\s*[:\-]?\s*(.{0,14})", text):
            if re.search(r"(?i)original\s*(invoice\s*)?$", text[max(0, m.start() - 20):m.start()]):
                continue
            out["doc_date"] = _date_in(m.group(1))
            if out["doc_date"]:
                break
    if not out["doc_date"]:
        out["doc_date"] = _date_in(_below(text, re.compile(r"(?i)\bdated?\b")))
    m = REF_RX.search(text)
    out["ref_no"] = m.group(1) if m else ""
    return out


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
        if NOT_A_NAME.match(rest):  # "Customer GSTIN ID :", "Customer Code/Name:" are labels, not names
            continue
        if rest and not any(ch.isdigit() for ch in rest) and len(rest) <= 80:
            party["name"] = rest
            break
    return party


def read(text: str, kind: str = "text", own_gstin: str = "", own_phone: str = "", own_name: str = "",
         layout_for=None, purchase: bool = False) -> dict | None:
    """Text of a digital document -> AI-shaped dict, or None when nothing usable is found (then AI may try).
    kind: 'csv' for spreadsheet text, anything else for free text.
    A document addressed TO this shop (its GSTIN or name in the buyer part) is a supplier's bill: kind 'purchase'
    ('purchase_return' for a supplier's credit note) and party = the supplier. layout_for(gstin, name) gives the
    layout learned for that supplier (engines/doc_layout.py), tried before the general readers. A supplier's bill
    whose lines can't be read still comes back (no items) so the owner can type them once and BizSaathi learns.
    purchase=True: the owner uploaded it as a supplier bill, so it is one even if our GSTIN/name isn't found."""
    if not text or not text.strip():
        return None
    own_gstin = (own_gstin or "").upper()
    rows = _rows(text, kind)
    ours = purchase or _own_is_buyer(text, own_gstin, own_name)
    seller = next((g for g in GSTIN_RX.findall(text.upper()) if g != own_gstin and gst.clean_gstin(g)), "") \
        if ours else ""
    items: list[dict] = []
    learned = False
    general = _general(rows, text, kind)
    if ours and layout_for is not None and kind != "csv":
        items = doc_layout.apply(text, layout_for(seller, _seller_name(text)))
        items = _pick(items, general, _total(text))
        learned = bool(items) and items is not general
    items = items or general
    head = " ".join(ln.strip() for ln in text.splitlines()[:6]).lower()
    credit_note = "credit note" in head
    if ours and (items or seller):
        party = {"name": "", "company": _seller_name(text), "phone": "", "email": "", "gstin": seller,
                 "address": ""}
        doc_kind = "purchase_return" if credit_note else "purchase"
    else:
        party = _party(text, own_gstin, own_phone or "")
        doc_kind = ("sales_return" if credit_note else "sales") if items else "card"
    if not items and not (party["phone"] or party["email"] or party["gstin"]):
        return None
    return {"kind": doc_kind, "party": party, "items": items[:60], "total": _total(text), "paid": False,
            "learned": learned, **_meta(text)}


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
