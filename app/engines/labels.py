"""Barcode labels to stick on goods: item name, its barcode (engines/barcodes.py) and the price the customer pays.

Sizes: an A4 sheet of 24 labels (3 x 8, 70 x 37 mm: the common "24 per sheet" sticker paper) as PDF, or a 58 / 80 mm
roll for the Bluetooth thermal printer (ESC/POS bytes via engines/receipt.py, or a PDF as wide as the roll).
Prices are worked out in code from the item list (pricing.shown_sell: with GST when the shop charges it)."""

from __future__ import annotations

from dataclasses import dataclass

from app.engines import pricing, receipt
from app.models import Business, Item
from app.money import format_inr

MAX_LABELS = 1000  # one print run
MAX_COPIES = 200  # of one item
A4_COLS, A4_ROWS = 3, 8
A4_W, A4_H = 70.0, 297 / 8  # mm


@dataclass
class Label:
    item: Item
    copies: int


def price_text(business: Business, item: Item, with_price: bool = True, with_mrp: bool = True) -> str:
    parts = []
    if with_price and item.price_paise:
        parts.append(format_inr(pricing.shown_sell(item.price_paise, item.gst_bp or 0, business)))
    if with_mrp and item.mrp_paise:
        parts.append(f"MRP {format_inr(item.mrp_paise)}")
    return "  ·  ".join(parts)


def each(labels: list[Label]):
    """Every label to print, copies spelled out, only items with a barcode, at most MAX_LABELS."""
    n = 0
    for lb in labels:
        if not lb.item.barcode:
            continue
        for _ in range(max(0, min(lb.copies, MAX_COPIES))):
            if n >= MAX_LABELS:
                return
            n += 1
            yield lb.item


def roll_rows(business: Business, labels: list[Label], with_price: bool = True, with_mrp: bool = True
              ) -> list[receipt.Row]:
    """Rows for the thermal printer: name, bars, price, a gap; one block per label."""
    rows = []
    for it in each(labels):
        rows.append(receipt.Row(left=it.name, align="C", bold=True))
        rows.append(receipt.Row(kind="barcode", data=it.barcode))
        p = price_text(business, it, with_price, with_mrp)
        if p:
            rows.append(receipt.Row(left=p, align="C", bold=True))
        rows.append(receipt.Row(kind="feed"))
    return rows


def a4_pdf(business: Business, labels: list[Label], with_price: bool = True, with_mrp: bool = True,
           shop: bool = True) -> bytes:
    """A4 sticker sheets, 24 labels a page, filled row by row."""
    from app.engines.barcodes import draw_pdf
    from app.engines.bills import _PDF

    doc = _PDF(format="A4")
    doc.set_auto_page_break(False)
    doc.set_margins(0, 0, 0)
    shown = list(each(labels))
    per_page = A4_COLS * A4_ROWS
    for k, it in enumerate(shown):
        if k % per_page == 0:
            doc.add_page()
        col, row = k % A4_COLS, (k % per_page) // A4_COLS
        x, y = col * A4_W + 4, row * A4_H + 3
        w = A4_W - 8
        top = y
        if shop and business.name:
            doc.set_font("Helvetica", "", 6.5)
            doc.set_xy(x, top)
            doc.cell(w, 2.8, business.name[:50], align="C")
            top += 3
        doc.set_font("Helvetica", "B", 8.5)
        doc.set_xy(x, top)
        doc.multi_cell(w, 3.6, it.name[:70], align="C", max_line_height=3.6, new_x="LMARGIN", new_y="NEXT")
        top = min(doc.get_y(), y + 10.5) + 0.6
        p = price_text(business, it, with_price, with_mrp)
        bar_h = (y + A4_H - 6) - top - (4.4 if p else 0)
        draw_pdf(doc, it.barcode, x + 3, top, w - 6, max(bar_h, 10))
        if p:
            doc.set_font("Helvetica", "B", 9)
            doc.set_xy(x, top + max(bar_h, 10) + 0.4)
            doc.cell(w, 4, p, align="C")
    if not shown:
        doc.add_page()
    return bytes(doc.output())


def roll_pdf(business: Business, labels: list[Label], width: int, with_price: bool = True,
             with_mrp: bool = True) -> bytes:
    return receipt.pdf(roll_rows(business, labels, with_price, with_mrp), width)
