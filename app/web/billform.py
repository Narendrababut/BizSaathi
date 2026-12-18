"""Parse the New bill form (rows + discounts + buyer) into GST engine input. Item master fills HSN, unit, GST rate
and rate when the owner leaves them empty. No maths here: engines/gst.py does it."""

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from app.ai.bill_photo import MAX_LINES
from app.engines import gst, pricing, stock, units
from app.models import Business
from app.money import parse_amount


@dataclass
class Parsed:
    lines: list[gst.LineIn]
    bill_discount: int
    buyer: dict
    error: str | None = None  # web string key


def parse(form, db: Session, business: Business, purchase: bool = False) -> Parsed:
    """purchase: a supplier bill, so a line without a rate takes the item's purchase rate, never its sale price."""
    master = stock._items(db, business, [str(form.get(f"item{i}", "")).strip()[:80] for i in range(MAX_LINES)])
    lines: list[gst.LineIn] = []
    out = Parsed(lines, 0, {})
    incl = bool(form.get("incl"))
    for i in range(MAX_LINES):
        name = str(form.get(f"item{i}", "")).strip()[:80]
        if not name:
            continue
        item = master.get(name.lower())
        batch = str(form.get(f"batch{i}", "") or "").strip()[:12]
        lot = stock.get_batch(db, business, int(batch)) if batch.isdigit() and batch != stock.OLD_STOCK else None
        if item is None or (batch != stock.OLD_STOCK and (lot is None or lot.item_id != item.id)):
            batch, lot = "", None  # a batch of another item, or none: the sale takes the oldest stock
        # sales bill: the line's unit select (sunit<i>) says per kg (second unit) or per cylinder (stock unit)
        conv = units.of(item) if f"sunit{i}" in form else None
        alt = conv is not None and str(form.get(f"sunit{i}", "")) == units.ALT
        rate_raw = str(form.get(f"rate{i}", "")).strip()
        ratex = str(form.get(f"ratex{i}", "")).strip() if not purchase else ""
        if not rate_raw and ratex and parse_amount(ratex):  # only the price before GST typed (sales line)
            g_raw = str(form.get(f"gst{i}", "")).strip()
            g_bp = gst.parse_rate(g_raw) if g_raw else (item.gst_bp if item else 0)
            ex = parse_amount(ratex)
            rate_raw = str(Decimal(pricing.with_gst(ex, g_bp or 0) if incl else ex) / 100)
        if purchase:
            rate = parse_amount(rate_raw) if rate_raw else (item.purchase_paise if item else None)
        elif alt:
            rate = parse_amount(rate_raw) if rate_raw else (
                (lot.sell_alt_paise if lot is not None and lot.sell_alt_paise else None) or item.alt_price_paise)
        else:
            lot_price = lot.sell_paise if lot is not None and lot.sell_paise else None
            rate = parse_amount(rate_raw) if rate_raw else (lot_price or (item.price_paise if item else None))
        if not rate:
            continue  # a name without a rate: an empty row the owner started
        try:
            qty = Decimal(str(form.get(f"qty{i}", "") or "1").strip())
        except InvalidOperation:
            qty = Decimal(0)
        if qty <= 0 or qty > 100000:
            out.error = "no_items"
            return out
        gst_raw = str(form.get(f"gst{i}", "")).strip()
        gst_bp = gst.parse_rate(gst_raw) if gst_raw else (item.gst_bp if item else 0)
        disc = gst.parse_discount(str(form.get(f"disc{i}", "")))
        hsn = str(form.get(f"hsn{i}", "")).strip() or (item.hsn if item else "") or ""
        if gst_bp is None or disc is None or (hsn and not gst.HSN_RX.match(hsn)):
            out.error = "bad_line"
            return out
        if not rate_raw and purchase and incl and gst_bp:  # the item's purchase rate is kept before GST
            rate = gst._rhu(Decimal(rate) * (10000 + gst_bp) / 10000)
        elif not rate_raw and not purchase:  # the item list's / batch's sale price, kept the shop's way: as this
            rate = pricing.for_bill(rate, gst_bp, business, incl)  # bill types its rates (with or before GST)
        unit = str(form.get(f"unit{i}", "")).strip()[:10] or (item.unit if item else "") or ""
        if conv is not None:  # the unit select decides: the second unit, or the unit stock is kept in
            unit = conv.unit if alt else (item.unit or "")
        code = re.sub(r"[^A-Za-z0-9/._-]", "", str(form.get(f"code{i}", "")))[:40]  # supplier's code (purchases)
        lines.append(gst.LineIn(name, gst.qty_text(qty), rate, hsn, unit, gst_bp, disc, code,
                                incl=incl, batch=batch,
                                per=gst.qty_text(conv.per) if alt else ""))
    if not lines:
        out.error = "no_items"
        return out
    bd = str(form.get("bill_disc", "")).strip()
    out.bill_discount = (parse_amount(bd) or -1) if bd else 0
    if out.bill_discount < 0:
        out.error = "bad_line"
        return out
    raw_gstin = str(form.get("b_gstin", "")).strip()
    g = gst.clean_gstin(raw_gstin) if raw_gstin else None
    if raw_gstin and g is None:
        out.error = "bad_gstin"
        return out
    state = str(form.get("b_state", "")).strip()
    out.buyer = {"company": str(form.get("b_company", "")).strip()[:120], "gstin": g,
                 "address": " ".join(str(form.get("b_address", "")).split())[:300],
                 "state_code": (g[:2] if g else (state if state in gst.STATES else None)),
                 "email": str(form.get("b_email", "")).strip()[:254]}
    return out
