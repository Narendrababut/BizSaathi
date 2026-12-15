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
