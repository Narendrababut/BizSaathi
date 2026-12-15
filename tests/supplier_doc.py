# ruff: noqa: E501 - the heading rows are copied at their printed width
"""Made-up supplier documents in the layout big ERPs print (headings over 4 rows, each item over 3 rows, the
table running onto page 2 with its headings repeated). Every name, GSTIN, code and amount is invented.

text_invoice()/text_credit_note() give the text a PDF's text layer has (as pypdf's layout mode prints it);
pdf() turns such text into a real PDF (monospaced, one text line per row) for upload tests."""

SELLER = "ACME COOLING PRODUCTS LTD"
SELLER_GSTIN = "33AAPFU0939F1Z2"
SELLER_GSTIN_OTHER_STATE = "29AAPFU0939F1ZR"
BUYER = "RAVI TRADERS"
BUYER_GSTIN = "33ABCDE1234F1Z7"

HEAD = [  # the generic column headings, exactly as such ERPs print them
    '                                                                                                                                       Discount1     Discount2    Discount3     Discount4                            Total                            CGST              SGST',
    ' Sr           Item Code     /  Alternate Code           Sales Order      HSN        Qty        No of   Total Weight      Basic per        Rate          Rate         Rate          Rate         Discount #      Discount Rate        Taxable           Rate              Rate          Total Amt   (₹)',
    'No                                                                      Code                    Pkg                     Item   (₹)                                                                                                  Value (₹)',
    '                       Item Description                 No/Pos/Seq                  UOM                     UOM                          Amt (₹)      Amt (₹)       Amt (₹)      Amt (₹)         Amt (₹)        Total Amt    (₹)                       Amt (₹)           Amt (₹)',
]


def _row(cells: list[tuple[int, str, str]]) -> str:
    """cells: (column, 'l' = text starts there | 'r' = text ends there, text)."""
    line = ""
    for col, how, text in cells:
        start = col if how == "l" else col - len(text)
        line = line.ljust(start) + text
    return line


def _money(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"


def item(sr: int, name: str, hsn: str, qty: int, rate: int, disc_pct: str, disc: int) -> list[str]:
    """rate and disc in paise; GST 18% intra-state (9% + 9%)."""
    taxable = qty * rate - disc
    half = taxable * 9 // 100
    return [
        _row([(1, "l", str(sr)), (21, "l", f"{sr:02d}7700SD00{sr:03d}"), (56, "l", "SO12345/"), (71, "l", hsn),
              (92, "r", f"{qty}.00"), (117, "r", "12.50"), (132, "r", _money(rate)), (146, "r", "0.00%"),
              (159, "r", "0.00%"), (172, "r", "0.00%"), (186, "r", disc_pct), (205, "r", "0.00%"),
              (222, "r", disc_pct), (258, "r", "9.00%"), (276, "r", "9.00%")]),
        _row([(61, "l", f"{sr}/0"), (75, "l", "0"), (101, "r", str(qty)), (239, "r", _money(taxable)),
              (292, "r", _money(taxable + 2 * half))]),
        _row([(14, "l", name), (88, "l", "NOS"), (114, "l", "KG"), (129, "l", "NOS"), (146, "r", "0.00"),
              (160, "r", "0.00"), (173, "r", "0.00"), (186, "r", _money(disc)), (206, "r", "0.00"),
              (222, "r", _money(disc)), (258, "r", _money(half)), (276, "r", _money(half))]),
        "",
    ]


ITEMS = [  # name, hsn, qty, rate, discount % text, discount paise
    ("Copper Coil 9mm Soft", "74111000", 5, 120000, "10.00%", 60000),
    ("Wall Bracket 40kg Steel", "73089090", 20, 35000, "0.00%", 0),
    ("Gas Can R134 400g", "29034990", 12, 45000, "5.00%", 27000),
]


INVOICE_TAXABLE = sum(q * r - d for _, _, q, r, _, d in ITEMS)  # 17,530.00
INVOICE_TOTAL = sum((q * r - d) + 2 * ((q * r - d) * 9 // 100) for _, _, q, r, _, d in ITEMS)  # 20,685.40


def _header(title: str, doc_no: str, date: str, seller_gstin: str, extra: list[str]) -> list[str]:
    return [
        " " * 124 + title, "",
        f"{SELLER}          Regd. Office: 12 Industrial Road, Chennai 600058",
        "",
        _row([(0, "l", "Details of Consignor (Despatching Warehouse)"), (82, "l", "Company Address"),
              (164, "l", f"Sales Invoice No :     {doc_no}")]),
        _row([(0, "l", SELLER), (82, "l", SELLER), (164, "l", f"Date  : {date}")]),
        _row([(0, "l", "PLOT 4, PHASE 2"), (82, "l", "12 INDUSTRIAL ROAD"), (164, "l", "Currency   : INR")]),
        "CHENNAI TN 600058",
        "State Code         :  33   / Tamil Nadu",
        _row([(0, "l", f"GSTIN ID           :  {seller_gstin}"), (82, "l", f"GSTIN ID              : {seller_gstin}")]),
        "",
        _row([(0, "l", "Details of Receiver (Billed To)"), (82, "l", "Details Of Consignee(Shipped to)"),
              (164, "l", "Customer Code/Name:        CU000123")]),
        _row([(0, "l", f"CU000123/     {BUYER}"), (82, "l", f"CU000123/    {BUYER}")]),
        _row([(0, "l", BUYER), (82, "l", BUYER), (164, "l", "Customer P.O. No & Date :")]),
        _row([(0, "l", "7 MARKET STREET"), (82, "l", "7 MARKET STREET")] + extra[:1]),
        _row([(0, "l", "TIRUVALLUR TN 602024"), (82, "l", "TIRUVALLUR TN 602024")] + extra[1:2]),
        _row([(0, "l", "Place of Supply        :   33  /Tamil Nadu"), (82, "l", "Contact No :")]),
        _row([(0, "l", f"Customer GSTIN ID :        {BUYER_GSTIN}"), (82, "l", "State Code:             33")]),
        " " * 82 + f"Customer GSTIN ID :     {BUYER_GSTIN}",
        "",
    ]


def _footer(total_line: str, page: int) -> list[str]:
    return ["", total_line, "", "Whether the tax is payable on reverse charge basis: NO", "",
            " " * 230 + f"Page No -      {page}"]


def text_invoice(seller_gstin: str = SELLER_GSTIN) -> str:
    """Two items on page 1, one on page 2 (headings repeated). Taxable 17,530.00 + 18% GST = 20,685.40."""
    lines = _header("TAX INVOICE", "AC26INV0042", "30-11-2026", seller_gstin, [])
    lines += HEAD + [""]
    for sr, it in enumerate(ITEMS[:2], 1):
        lines += item(sr, *it)
    lines += ["", "", " " * 230 + "Page No -      1", "", " " * 124 + "TAX INVOICE", "",
              f"Receiver  :  CU000123/{BUYER}" + " " * 60 + "Sales Invoice No :        AC26INV0042", ""]
    lines += HEAD + [""]
    lines += item(3, *ITEMS[2])
    taxable, total = INVOICE_TAXABLE, INVOICE_TOTAL
    lines += _footer(_row([(11, "l", "Total"), (101, "r", "37"), (239, "r", _money(taxable)),
                           (292, "r", _money(total))]), 2)
    lines.insert(-5, _row([(0, "l", "Net Amount Payable"), (239, "r", _money(taxable)), (292, "r", _money(total))]))
    return "\n".join(lines)


def text_credit_note() -> str:
    """Returns 2 wall brackets of invoice AC26INV0042: 700.00 + 18% GST = 826.00."""
    lines = _header("CREDIT NOTE", "AC26CRN0007", "08-12-2026", SELLER_GSTIN,
                    [(164, "l", "Original Invoice No :   AC26INV0042"),
                     (164, "l", "Original Invoice Date :   30/11/2026")])
    lines += HEAD + [""]
    lines += item(1, "Wall Bracket 40kg Steel", "73089090", 2, 35000, "0.00%", 0)
    lines += _footer(_row([(11, "l", "Total"), (239, "r", "700.00"), (292, "r", "826.00")]), 1)
    lines.insert(-5, _row([(0, "l", "Net Amount Payable"), (239, "r", "700.00"), (292, "r", "826.00")]))
    return "\n".join(lines)


def pdf(text: str) -> bytes:
    from fpdf import FPDF

    rows = text.split("\n")
    p = FPDF(orientation="L", format="A3")
    p.set_auto_page_break(False)
    p.set_font("Courier", size=5)
    for chunk_start in range(0, len(rows), 70):
        p.add_page()
        for i, row in enumerate(rows[chunk_start:chunk_start + 70]):
            p.text(5, 8 + i * 3.9, row.replace("₹", "R"))  # built-in fonts have no ₹; same width
    return bytes(p.output())


# ---------------- a layout none of the general readers can read ----------------
# Headings our readers don't know ("Mat.No.", "Text", "Net Val."), no serial numbers, the description on its own
# row above the numbers, and a net value after discount (so qty x rate != the amount on the row).

ODD_SELLER = "NOVA LOCKS AND STEEL PVT LTD"
ODD_GSTIN = "33AAACN4567K1ZB"

ODD_ITEMS_1 = [  # code, description, hsn, qty, rate paise, discount %
    ("NL-4471", "Mortise Lock Body 65mm SS", "83014090", 12, 85000, 5),
    ("NL-2208", "Pad Lock 50mm Brass Hardened", "83011000", 30, 42050, 2),
    ("NL-9013", "Door Closer Hydraulic 40kg", "83024190", 4, 189900, 10),
]
ODD_ITEMS_2 = [
    ("NL-2208", "Pad Lock 50mm Brass Hardened", "83011000", 18, 43000, 0),
    ("NL-7720", "Glass Door Handle 300mm Steel", "83024110", 6, 120000, 5),
]


def _odd_lines(items) -> tuple[list[str], int]:
    from app.engines import gst

    rows, lines = [], []
    for code, desc, hsn, qty, rate, pct in items:
        ln = gst.LineIn(desc, str(qty), rate, hsn, "NOS", 1800, ("pct", pct * 100))
        lines.append(ln)
        net = gst.compute([ln], taxed=False).total
        rows += [_row([(4, "l", desc)]),
                 _row([(4, "l", code), (30, "l", hsn), (52, "r", str(qty)), (55, "l", "NOS"), (72, "r", _money(rate)),
                       (82, "r", f"{pct}%"), (90, "r", "18%"), (106, "r", _money(net))]),
                 ""]
    total = gst.compute(lines, intra=True, taxed=True).total
    return rows, total


def odd_invoice(doc_no: str = "NL/26/0101", date: str = "01-12-2026", items=None, buyer_gstin: str = BUYER_GSTIN):
    """-> (text, printed total in paise)."""
    rows, total = _odd_lines(items or ODD_ITEMS_1)
    head = [
        " " * 40 + "TAX INVOICE",
        ODD_SELLER,
        "45 Lock Street, Dindigul 624001",
        f"GSTIN : {ODD_GSTIN}" + " " * 30 + f"Invoice No : {doc_no}",
        " " * 58 + f"Date : {date}",
        "",
        "Sold To Party",
        BUYER,
        "7 MARKET STREET, TIRUVALLUR",
        f"GSTIN : {buyer_gstin}",
        "",
        "    Mat.No.                Tariff        Bill.Qty   UoM     Unit Pr.     Off.    Levy        Net Val.",
        "    Text",
        "",
    ]
    tail = ["", _row([(4, "l", "Net Amount Payable"), (106, "r", _money(total))]), "",
            "E & O E. Goods once sold will not be taken back."]
    return "\n".join(head + rows + tail), total


# ---------------- an invoice with all four discount columns, HSN and sales order wrapped over two rows ----------------
# Each item: Sr + code + HSN (first 7 digits) + qty + weight + basic rate + Discount1-4 / Total rates on row 1;
# sales order seq, last HSN digit, No of Pkg, taxable value and total on row 2; description, units and the
# discount / GST amounts on row 3.

ITEMS_4DISC = [  # code, name, hsn, qty, weight, rate paise, discount4 %, discount paise, gst % half
    ("39121041SD00167", "VlStb 85-280V 4kVA AL-TD (AT)", "90328910", 25, "322.50", 530800, "18.05%", 2395000),
    ("39121041SD00155", "VlStb 130-280V 4kVA AL-TD (SI)", "90328910", 10, "80.00", 345480, "33.43%", 1154800),
    ("39121041SD00130", "Servo Stab 2kVA Wall Mount", "85044040", 10, "27.80", 163600, "9.54%", 156000),
]


HEAD_WIDE = [  # the same headings as another print run of that ERP spaces them (wider columns)
    '                                                                                                                                        Discount1     Discount2      Discount3       Discount4                              Total                             CGST              SGST',
    ' Sr          Item Code     /  Alternate Code            Sales Order      HSN         Qty       No of   Total Weight       Basic per        Rate          Rate           Rate             Rate          Discount #      Discount Rate        Taxable           Rate              Rate           Total Amt   (₹)',
    'No                                                                      Code                    Pkg                      Item   (₹)                                                                                                         Value (₹)',
    '                      Item Description                  No/Pos/Seq                  UOM                      UOM                          Amt (₹)      Amt (₹)        Amt (₹)          Amt (₹)           Amt (₹)       Total Amt    (₹)                       Amt (₹)           Amt (₹)',
]


def item_4disc(sr: int, code: str, name: str, hsn: str, qty: int, weight: str, rate: int, d4: str,
               disc: int) -> list[str]:
    taxable = qty * rate - disc
    half = taxable * 9 // 100
    return [
        _row([(1, "l", str(sr)), (12, "l", code), (56, "l", "HOS288589/"), (71, "l", hsn[:7]),
              (93, "r", f"{qty}.00"), (117, "r", weight), (133, "r", _money(rate)), (147, "r", "0.00%"),
              (160, "r", "0.00%"), (177, "r", "0.00%"), (193, "r", d4), (212, "r", "0.00%"), (230, "r", d4),
              (265, "r", "9.00%"), (283, "r", "9.00%")]),
        _row([(61, "l", f"{sr + 1}/0"), (75, "l", hsn[7:]), (102, "r", str(qty)), (247, "r", _money(taxable)),
              (300, "r", _money(taxable + 2 * half))]),
        _row([(15, "l", name), (88, "l", "ECH"), (115, "l", "KG"), (130, "l", "ECH"), (148, "r", "0.00"),
              (161, "r", "0.00"), (178, "r", "0.00"), (194, "r", _money(disc)), (213, "r", "0.00"),
              (231, "r", _money(disc)), (265, "r", _money(half)), (283, "r", _money(half))]),
        "",
    ]


def text_invoice_4disc() -> str:
    lines = _header("TAX INVOICE", "10007AP11127301", "12-12-2026", SELLER_GSTIN, [])
    lines += HEAD_WIDE + [""]
    for sr, it in enumerate(ITEMS_4DISC, 1):
        lines += item_4disc(sr, *it)
    taxable = sum(q * r - d for _, _, _, q, _, r, _, d in ITEMS_4DISC)
    total = sum((q * r - d) + 2 * ((q * r - d) * 9 // 100) for _, _, _, q, _, r, _, d in ITEMS_4DISC)
    lines += _footer(_row([(11, "l", "Total"), (101, "r", "45"), (247, "r", _money(taxable)),
                           (300, "r", _money(total))]), 1)
    lines.insert(-5, _row([(0, "l", "Net Amount Payable"), (247, "r", _money(taxable)), (300, "r", _money(total))]))
    return "\n".join(lines)


# ---------------- small billing software (Vyapar-style): one row per item, rupee sign "₨" ----------------
# Columns: #, Item name (code first, name wraps), HSN/SAC, DP (list price), Qty, "Taxable Price/ Unit" (heading over
# two rows), GST %, Amount (incl. GST). Bill To = our shop. Amounts print without ".00".

def _inr(paise: int, sign: str = "", short: bool = True) -> str:
    """Indian grouping: 1,23,456.50 ("1,530" when whole and short)."""
    r, p = divmod(abs(paise), 100)
    s = str(r)
    head, tail = s[:-3], s[-3:]
    while len(head) > 2:
        tail = head[-2:] + "," + tail
        head = head[:-2]
    s = (head + "," + tail) if head else tail
    if p or not short:
        s += f".{p:02d}" if (p % 10 or not short) else f".{p // 10}"
    return (sign + " " if sign else "") + s


SMALL_SELLER = "VELAN HARDWARES"
SMALL_GSTIN = "33AAPFU0939F1Z2"
SMALL_ITEMS = [  # code + name, second name row, hsn, list price (rupees), qty, taxable rate per unit (paise)
    ("VD20668 Brushless Cordless", "Impact Drill", "84672100", 8100, 1, 514831),
    ("RH9028 Rotary Hammer 26mm", "", "84678990", 6300, 3, 400424),
    ("SI0160 Soldering Iron 70W", "", "85151100", 510, 4, 32415),
    ("SC0204 Spring Clamp 4\"", "", "82057000", 65, 8, 4131),
    ("QC0312 3 Pcs hose quick", "connectors set", "74122012", 180, 5, 11441),
    ("GC03 Glass Cutter", "", "82034090", 225, 2, 14301),
]


def _small_amount(qty: int, rate: int) -> int:
    return (qty * rate * 118 + 50) // 100


SMALL_TOTAL = sum(_small_amount(q, r) for *_, q, r in SMALL_ITEMS)


def text_small_invoice(buyer: str = BUYER, buyer_gstin: str = BUYER_GSTIN) -> str:
    rows = [
        _row([(93, "l", SMALL_SELLER)]),
        _row([(94, "l", "12, Market Road, Chennai 600 003.")]),
        _row([(84, "l", f"GSTIN: {SMALL_GSTIN}, State: 33-Tamil Nadu")]),
        "",
        _row([(58, "l", "Tax Invoice")]),
        "",
        _row([(0, "l", "Bill To"), (44, "l", "Ship To"), (116, "l", "Invoice Details")]),
        _row([(0, "l", buyer + ","), (44, "l", "Same as billing"), (117, "l", "Invoice No. : 31207")]),
        _row([(0, "l", "No 4, Main Street, Chennai"), (118, "l", "Date : 14-11-2026")]),
        _row([(0, "l", f"GSTIN : {buyer_gstin}")]),
        "",
        _row([(0, "l", "#"), (6, "l", "Item name"), (50, "l", "HSN/ SAC"), (72, "l", "DP"), (80, "l", "Qty"),
              (91, "l", "Taxable"), (111, "l", "GST"), (123, "l", "Amount")]),
        _row([(87, "l", "Price/ Unit")]),
        "",
    ]
    for n, (name, name2, hsn, dp, qty, rate) in enumerate(SMALL_ITEMS, 1):
        rows.append(_row([(0, "l", str(n)), (6, "l", name), (50, "l", hsn), (73, "r", _inr(dp * 100, "₨")),
                          (83, "r", str(qty)), (98, "r", _inr(rate, "₨")), (114, "r", "18%"),
                          (131, "r", _inr(_small_amount(qty, rate), "₨"))]))
        if name2:
            rows.append(_row([(6, "l", name2)]))
        rows.append("")
    taxable = sum(q * r for *_, q, r in SMALL_ITEMS)
    rows += [
        _row([(6, "l", "Total"), (83, "r", str(sum(q for *_, q, _r in SMALL_ITEMS))),
              (131, "r", _inr(SMALL_TOTAL, "₨"))]),
        "",
        _row([(0, "l", "Tax type"), (28, "l", "Taxable"), (46, "l", "Rate"), (56, "l", "Tax amount"),
              (74, "l", "Amounts")]),
        _row([(74, "l", "Sub Total"), (131, "r", _inr(SMALL_TOTAL, "₨"))]),
        _row([(0, "l", "SGST"), (24, "l", _inr(taxable, "₨")), (44, "l", "9%"), (56, "l", _inr(taxable * 9 // 100, "₨")),
              (74, "l", "Total"), (131, "r", _inr(SMALL_TOTAL, "₨"))]),
        _row([(0, "l", "CGST"), (24, "l", _inr(taxable, "₨")), (44, "l", "9%"), (56, "l", _inr(taxable * 9 // 100, "₨"))]),
        "",
        "Invoice Amount In Words",
        "Some Rupees only",
    ]
    return "\n".join(rows)


# ---------------- Tally print (proforma / tax invoice): boxed header, serial glued to the code ----------------
# "Invoice No." / "Dated" boxes with the values on the next row, "10 NOS" and "82.00 NOS" (rate + per printed
# together), discount %, GST only in the footer ("CGST @ 9%") and the HSN summary, two pages, rupee sign "ī".

TALLY_SELLER = "KAVERI TOOLS AND CO"
TALLY_GSTIN = "33AAACN4567K1ZB"
TALLY_ITEMS = [  # name (first row), more name rows, hsn, qty, rate (paise), discount %
    ("HD6110 SDS HAMMER DRILL", ["TAPARIA"], "82075000", 10, 8200, 38),
    ("HD 6160 SDS HAMMER DRILL", [], "82075000", 10, 9100, 38),
    ("1223 WATER PUMP PLIER", [], "82032000", 2, 39200, 38),
    ("GW12 GEAR WRENCH", ["COMBINATION SPANNER"], "82041110", 10, 25400, 38),
    ("DE 14X15 D/E SPANNER", [], "82041110", 20, 4200, 38),
    ("SR36MM SINGLE OPEN END", ["SPANNER"], "82041110", 2, 26800, 38),
    ("CW0314 CROSS RIM WRENCH", [], "82041110", 2, 30400, 38),
    ("CH450 GMS CLAW HAMMER", [], "82052000", 2, 42200, 38),
    ("BP HAMMER 500GMS", [], "82052000", 2, 36700, 38),
    ("1735 ANGLE HANDLE", [], "82042000", 4, 27900, 38),  # serial 10 glued: "101735 ANGLE HANDLE"
    ("1736 ANGLE HANDLE", [], "82042000", 2, 38800, 38),
    ("TRY SQUARE 10\"", [], "82055990", 2, 75000, 40),
    ("PACKING FORWARDING", [], "82032000", 2, 5000, 0),
]
TALLY_PAGE1 = 9  # items on page 1


def _tally_amount(qty: int, rate: int, disc: int) -> int:
    return (qty * rate * (100 - disc) + 50) // 100


TALLY_TAXABLE = sum(_tally_amount(q, r, d) for _, _, _, q, r, d in TALLY_ITEMS)
TALLY_TAX = (TALLY_TAXABLE * 9 + 50) // 100  # each of CGST and SGST
TALLY_TOTAL = (TALLY_TAXABLE + 2 * TALLY_TAX + 50) // 100 * 100  # rounded to the rupee


def _tally_head(title: str, buyer: str, buyer_gstin: str, page: str) -> list[str]:
    return [
        _row([(50, "l", title + page)]),
        _row([(18, "l", TALLY_SELLER), (66, "l", "Invoice No."), (97, "l", "Dated")]),
        _row([(18, "l", "OLD NO 10, NEW NO 21, BAZAAR STREET,"), (66, "l", "11122026KT-1"), (97, "l", "11-Dec-26")]),
        _row([(18, "l", "CHENNAI 600001. TAMILNADU"), (66, "l", "Delivery Note"), (97, "l", "Mode/Terms of Payment")]),
        _row([(18, "l", f"GSTIN/UIN: {TALLY_GSTIN}"), (66, "l", "Reference No. & Date."), (97, "l", "Other References")]),
        _row([(18, "l", "Buyer (Bill to)"), (66, "l", "Buyer’s Order No."), (97, "l", "Dated")]),
        _row([(18, "l", buyer)]),
        _row([(18, "l", f"GSTIN/UIN       : {buyer_gstin}")]),
        "",
        _row([(0, "l", "Sl"), (15, "l", "Description of Goods"), (53, "l", "HSN/SAC"), (68, "l", "Quantity"),
              (85, "l", "Rate"), (96, "l", "per"), (101, "l", "Disc. %"), (116, "l", "Amount")]),
        "No.",
        "",
    ]


def _tally_item(n: int, name: str, more: list[str], hsn: str, qty: int, rate: int, disc: int) -> list[str]:
    first = f"{n} {name}" if n < 10 else f"{n}{name}"  # Tally leaves no space after a two-digit serial
    rows = [_row([(0, "l", first), (52, "l", hsn), (77, "r", f"{qty} NOS"), (98, "r", f"{_money(rate)} NOS")]
                 + ([(108, "r", f"{disc} %")] if disc else [])
                 + [(129, "r", _inr(_tally_amount(qty, rate, disc), short=False))])]
    return rows + [_row([(2, "l", m)]) for m in more]


def text_tally_invoice(buyer: str = BUYER, buyer_gstin: str = BUYER_GSTIN, title: str = "TAX INVOICE") -> str:
    rows = _tally_head(title, buyer, buyer_gstin, "")
    for n, it in enumerate(TALLY_ITEMS[:TALLY_PAGE1], 1):
        rows += _tally_item(n, *it)
    rows += [_row([(118, "l", "continued to page number 2")]), "\f"]
    rows += _tally_head(title, buyer, buyer_gstin, " (Page 2)")
    for n, it in enumerate(TALLY_ITEMS[TALLY_PAGE1:], TALLY_PAGE1 + 1):
        rows += _tally_item(n, *it)
    rows += [
        _row([(130, "r", _inr(TALLY_TAXABLE, short=False))]),
        "",
        _row([(39, "l", "SGST @ 9%"), (102, "l", "9 %"), (130, "r", _inr(TALLY_TAX, short=False))]),
        _row([(39, "l", "CGST @ 9%"), (102, "l", "9 %"), (130, "r", _inr(TALLY_TAX, short=False))]),
        _row([(35, "l", "ROUNDED OFF"), (130, "r", _money(TALLY_TOTAL - TALLY_TAXABLE - 2 * TALLY_TAX))]),
        _row([(50, "l", "Total"), (76, "l", f"{sum(q for _, _, _, q, _, _ in TALLY_ITEMS)} NOS"),
              (130, "r", "ī " + _inr(TALLY_TOTAL, short=False))]),
        _row([(0, "l", "Amount Chargeable (in words)"), (130, "r", "E. & O.E")]),
        "",
        _row([(19, "l", "HSN/SAC"), (51, "l", "Taxable"), (75, "l", "CGST"), (100, "l", "SGST/UTGST"), (127, "l", "Total")]),
        _row([(51, "l", "Value"), (70, "l", "Rate"), (80, "l", "Amount"), (96, "l", "Rate"), (106, "l", "Amount"),
              (125, "l", "Tax Amount")]),
    ]
    by_hsn: dict[str, int] = {}
    for _, _, hsn, q, r, d in TALLY_ITEMS:
        by_hsn[hsn] = by_hsn.get(hsn, 0) + _tally_amount(q, r, d)
    for hsn, taxable in by_hsn.items():
        tax = (taxable * 9 + 50) // 100
        rows.append(_row([(0, "l", hsn), (62, "r", _inr(taxable, short=False)), (70, "l", "9%"),
                          (88, "r", _inr(tax, short=False)), (96, "l", "9%"), (114, "r", _inr(tax, short=False)),
                          (133, "r", _inr(2 * tax, short=False))]))
    rows += [
        _row([(45, "l", "Total"), (62, "r", _inr(TALLY_TAXABLE, short=False)), (88, "r", _inr(TALLY_TAX, short=False)),
              (114, "r", _inr(TALLY_TAX, short=False)), (133, "r", _inr(2 * TALLY_TAX, short=False))]),
        "Tax Amount (in words)  :   Indian Rupees Some Amount Only",
    ]
    return "\n".join(rows)


# ---------------- printed estimate without GST, two pages (as two photos come out of OCR) ----------------
# "ESTIMATE INVOICE", "Party : <our shop>", no seller name, Quantity "10 NOS" / "1 pkt", Rate, per, Amount;
# page 1 ends "continued ...", the total is only on page 2.

ESTIMATE_ITEMS = [  # name, qty, unit, rate (rupees)
    ("5\" Marble Cutting Blade", 10, "NOS", 100), ("4\" Marble Cutting Blade", 10, "NOS", 70),
    ("26mm Hammer Drill Machine", 5, "NOS", 2100), ("5\" Velcro Pad", 5, "NOS", 50),
    ("7\" Woolen Pad", 5, "NOS", 250), ("8mm Nut Runner", 1, "pkt", 225),
    ("6\" Golden Core Star", 2, "pkt", 525), ("64mm Hole Saw", 1, "NOS", 350),
    ("Granite Core Bit 40mm", 2, "NOS", 480),
]
ESTIMATE_PAGE1 = 6
ESTIMATE_TOTAL = sum(q * r for _, q, _, r in ESTIMATE_ITEMS) * 100  # paise


def _estimate_head(party: str, page: str) -> list[str]:
    return [
        _row([(8, "l", "Invoice No. 5150"), (30, "l", "ESTIMATE (Original)"), (52, "l", "Dated 26-Oct-2026")]),
        _row([(30, "l", "INVOICE" + page)]),
        _row([(26, "l", f"Party : {party}")]),
        _row([(32, "l", "Thiruninravur")]),
        _row([(8, "l", "Sl"), (14, "l", "Description of Goods"), (46, "l", "Quantity"), (58, "l", "Rate"),
              (66, "l", "per"), (76, "l", "Amount")]),
    ]


def _estimate_row(n: int, name: str, qty: int, unit: str, rate: int) -> str:
    return _row([(8, "l", str(n)), (14, "l", name), (53, "r", f"{qty} {unit}"), (63, "r", f"{rate:,}.00"),
                 (66, "l", unit), (82, "r", f"{qty * rate:,}.00")])


def estimate_pages(party: str = BUYER) -> list[str]:
    """Each page's text, as OCR gives it for one photo."""
    p1 = _estimate_head(party, "")
    for n, it in enumerate(ESTIMATE_ITEMS[:ESTIMATE_PAGE1], 1):
        p1.append(_estimate_row(n, *it))
    p1.append(_row([(55, "l", "continued ...")]))
    p2 = _estimate_head(party, "(Page 2)")
    for n, it in enumerate(ESTIMATE_ITEMS[ESTIMATE_PAGE1:], ESTIMATE_PAGE1 + 1):
        p2.append(_estimate_row(n, *it))
    p2 += ["", _row([(32, "l", "Total"), (82, "r", f"{ESTIMATE_TOTAL // 100:,}.00"), (84, "l", "E.&O.E")]),
           _row([(9, "l", "Amount Chargeable (in words)")]), _row([(58, "l", "for ESTIMATE")])]
    return ["\n".join(p1), "\n".join(p2)]
