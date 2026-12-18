"""Line rows for the bill and purchase forms: what each line shows besides what the owner typed.

- known: the name is in the item list (stock will count it); match: an existing item it looks like (ask the owner,
  engines/matching.py); dup: the same item is on this bill twice.
- net / net_tax: price per unit after the line's discount, without / with GST (engines/pricing.py).
- sell + sell_note (purchase bills): the selling price to suggest, when the owner hasn't typed one yet.
- cost (purchase bills): the final purchase rate per piece (after discount; with GST unless it is claimed back), an
  editable field: apply_costs() turns a typed one into the line's discount. margin: Sell at less that cost.
No maths here beyond calling the engines; nothing is saved."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation

from app.engines import gst, item_search, matching, pricing, units
from app.money import format_inr, parse_amount

PICKS = 4  # items offered under a line whose name isn't one of the shop's items but fits some


def _rupees(paise: int) -> str:
    return f"{paise // 100}" if paise % 100 == 0 else f"{paise // 100}.{paise % 100:02d}"


def line_of(r: dict, incl: bool = False) -> gst.LineIn | None:
    """The row as an engine line, or None while it is incomplete or doesn't parse."""
    rate = parse_amount(str(r.get("rate") or "").strip())
    try:
        qty = Decimal(str(r.get("qty") or "1").strip() or "1")
    except InvalidOperation:
        return None
    disc = gst.parse_discount(str(r.get("disc") or ""))
    bp = gst.parse_rate(str(r.get("gst") or ""))
    if not rate or qty <= 0 or disc is None or bp is None:
        return None
    return gst.LineIn(str(r.get("name") or ""), gst.qty_text(qty), rate, gst_bp=bp, discount=disc, incl=incl)


def merge_disc(form, max_lines: int = 60) -> dict:
    """The form as a dict with disc<i> made from the two discount fields: Discount % (disc_pct<i>) wins over
    Discount ₹ for the whole line (disc_amt<i>). Forms that still post disc<i> keep it."""
    data = {k: form.get(k) for k in form.keys()}
    for i in range(max_lines):
        pct = str(data.get(f"disc_pct{i}", "") or "").strip().rstrip("%").strip()
        amt = str(data.get(f"disc_amt{i}", "") or "").strip()
        if pct:
            data[f"disc{i}"] = pct + "%"
        elif amt:
            data[f"disc{i}"] = amt
        elif f"disc{i}" not in data and (f"disc_pct{i}" in data or f"disc_amt{i}" in data):
            data[f"disc{i}"] = ""
    return data


def split_disc(raw: str) -> tuple[str, str]:
    """disc text -> (value for the % field, value for the ₹ field)."""
    s = str(raw or "").strip()
    return (s.rstrip("%").strip(), "") if s.endswith("%") else ("", s)


def apply_costs(data: dict, *, incl: bool, taxed: bool = True, max_lines: int = 60) -> dict:
    """A purchase rate per piece incl. GST (cost<i>) the owner changed: the line's discount (or rate) is set so the
    line costs exactly that (pricing.line_for_cost). Runs after merge_disc, so disc<i> is the line's discount.
    The line total incl. GST (ltot<i>) works the same way and wins when both changed. A value equal to what the
    form showed (cost_was<i> / ltot_was<i>), or to what the line works out at, changes nothing."""
    for i in range(max_lines):
        if not str(data.get(f"item{i}", "") or "").strip():
            continue
        cost, tot = _changed(data, "cost", i), _changed(data, "ltot", i)  # a changed line total wins
        if not cost and not tot:
            continue  # *_was<i> = the value as the form showed it: not changed by the owner, the other fields win
        r = {"rate": data.get(f"rate{i}"), "qty": data.get(f"qty{i}"), "disc": data.get(f"disc{i}"),
             "gst": data.get(f"gst{i}"), "name": data.get(f"item{i}")}
        line = line_of(r, incl)
        if line is None:  # no rate typed yet: the final rate is the rate, no discount
            if not str(r["rate"] or "").strip():
                line = line_of(r | {"rate": "1", "disc": ""}, incl)
                if line is not None:
                    line = gst.LineIn(line.name, line.qty, 0, gst_bp=line.gst_bp, incl=incl)
            if line is None:
                continue
        else:
            c = gst.compute([line], taxed=taxed, round_rupee=False).lines[0]
            net = pricing.net_of(line, taxed=taxed)
            if (c["total_paise"] == tot) if tot else (net is not None and cost == net.unit_tax):
                continue  # what the line already comes to
        got = pricing.line_for_total(line, tot, True, taxed) if tot else pricing.line_for_cost(line, cost, True, taxed)
        if got is None:
            continue
        rate, disc = got
        data[f"rate{i}"], data[f"disc{i}"] = _rupees(rate), _rupees(disc) if disc else ""
        data[f"disc_pct{i}"], data[f"disc_amt{i}"] = "", data[f"disc{i}"]
    return data


def _changed(data: dict, name: str, i: int) -> int | None:
    """An amount field the owner changed: its value, else None (empty, or the same as <name>_was<i>)."""
    raw = str(data.get(f"{name}{i}", "") or "").strip()
    val = parse_amount(raw) if raw else None
    was = str(data.get(f"{name}_was{i}", "") or "").strip()
    if not val or (was and parse_amount(was) == val):
        return None
    return val


def decided(form, i: int, name: str, existing: list[str]) -> tuple[str, bool]:
    """-> (name to use, needs asking). A line that looks like an existing item keeps its name only once the owner
    said "a new item" (match<i> = ""); "same" (match<i> = the existing name) puts that name on the line."""
    m = matching.similar(name, existing)
    if m is None:
        return name, False
    key = f"match{i}"
    if key not in form:
        return name, True
    chosen = str(form.get(key, ""))
    return (chosen, False) if chosen in existing else (name, False)


def _calc(line: gst.LineIn, intra: bool, taxed: bool, t) -> str:
    """Discount, taxable value, CGST/SGST (or IGST) and the line total, as the engine works them out."""
    c = gst.compute([line], intra=intra, taxed=taxed, round_rupee=False).lines[0]
    bits = []
    if c["discount_paise"] and c["gross_paise"]:
        pct = (Decimal(c["discount_paise"]) * 100 / c["gross_paise"]).quantize(Decimal("0.01"))
        bits.append(t("ln_disc", amt=format_inr(c["discount_paise"]), pct=f"{pct.normalize():f}"))
    bits.append(t("ln_taxable", amt=format_inr(c["taxable_paise"])))
    if c["igst_paise"]:
        bits.append(f"IGST {format_inr(c['igst_paise'])}")
    elif c["cgst_paise"] or c["sgst_paise"]:
        bits += [f"CGST {format_inr(c['cgst_paise'])}", f"SGST {format_inr(c['sgst_paise'])}"]
    bits.append(t("ln_total", amt=format_inr(c["total_paise"])))
    return " · ".join(bits)


def _sale_sum(line: gst.LineIn, net, intra: bool, taxed: bool, t) -> str:
    """A sales line in one sentence: "Discount ₹300 · 2 × ₹2,800 = ₹5,600 · GST ₹854 included"."""
    c = gst.compute([line], intra=intra, taxed=taxed, round_rupee=False).lines[0]
    tax = c["cgst_paise"] + c["sgst_paise"] + c["igst_paise"]
    each = net.unit_tax if taxed and line.gst_bp else net.unit
    bits = [t("ln_sum_disc", amt=format_inr(c["discount_paise"]))] if c["discount_paise"] else []
    bits.append(t("ln_sum", qty=line.qty, rate=format_inr(each), total=format_inr(c["total_paise"])))
    if tax:
        bits.append(t("ln_sum_tax", gst=format_inr(tax)))
    return " · ".join(bits)


def to_incl(rows: list[dict], items: list) -> list[dict]:
    """Rows whose rates (and ₹ discounts) were typed before GST, as a GST bill's rates are now typed: with GST
    (pricing.add_gst: exact, so the bill comes to the same total). A row's GST % is its own, else its item's.
    % discounts stay."""
    by_name = {i.name.lower(): i for i in items}
    out = []
    for r in rows:
        r = dict(r)
        raw = str(r.get("gst") or "").strip()
        item = by_name.get(str(r.get("name") or "").strip().lower())
        bp = gst.parse_rate(raw) if raw else (item.gst_bp if item is not None else 0)
        rate = parse_amount(str(r.get("rate") or "").strip()) if r.get("rate") else None
        if bp and rate:
            r["rate"] = _rupees(pricing.add_gst(rate, bp))
            disc = str(r.get("disc") or "").strip()
            amt = parse_amount(disc) if disc and not disc.endswith("%") else None
            if amt:
                r["disc"] = _rupees(pricing.add_gst(amt, bp))
        out.append(r)
    return out


def bill_disc_incl(rows: list[dict], items: list, bill_disc: str) -> str:
    """A bill discount typed on a bill whose rates were before GST (it came off the taxable value) as the same
    discount on rates with GST: what it took off the bill's total. Rows as they were (before to_incl)."""
    amt = parse_amount(str(bill_disc or "").strip()) if bill_disc else None
    by_name = {i.name.lower(): i for i in items}

    def _gst(r):  # a row's GST % is its own, else its item's
        item = by_name.get(str(r.get("name") or "").strip().lower())
        return r.get("gst") or (f"{item.gst_bp / 100:g}" if item is not None else "0")

    lines = [ln for ln in (line_of(r | {"gst": _gst(r)}) for r in rows if str(r.get("name") or "").strip()) if ln]
    if not amt or not lines:
        return bill_disc
    full = gst.compute(lines, taxed=True, round_rupee=False).total
    less = gst.compute(lines, bill_discount=amt, taxed=True, round_rupee=False).total
    return _rupees(full - less)


def bill_totals(rows: list[dict], *, intra: bool = True, taxed: bool = True, incl: bool = False,
                written: str = "", round_rupee: bool = False) -> dict | None:
    """Taxable / CGST / SGST / IGST / total of the lines that parse, and whether that is the printed total.
    round_rupee: a sales bill, whose final total is rounded to the rupee (round off shown)."""
    lines = [ln for ln in (line_of(r, incl) for r in rows if str(r.get("name") or "").strip()) if ln]
    if not lines:
        return None
    tt = gst.compute(lines, intra=intra, taxed=taxed, round_rupee=round_rupee)
    w = parse_amount(str(written or "").strip()) if written else None
    return {"taxable": format_inr(tt.taxable), "cgst": format_inr(tt.cgst) if tt.cgst else "",
            "sgst": format_inr(tt.sgst) if tt.sgst else "", "igst": format_inr(tt.igst) if tt.igst else "",
            "total": format_inr(tt.total),
            "round": format_inr(tt.round_off) if tt.round_off else "", "written": format_inr(w) if w else "",
            "match": w is not None and abs(w - tt.total) <= 100}


def _conv(name: str, r: dict, by_name: dict):
    """A purchase line's second selling unit: the item's, else the size in the name ("R32 40Kg" -> kg, 40)."""
    item = by_name.get(name.lower()) or (by_name.get(r["match"].name.lower()) if r.get("match") else None)
    if item is not None:
        return units.of(item)
    g = units.guess(name, str(r.get("unit") or ""), str(r.get("hsn") or ""))
    return units.Conv(g[0], g[1], str(r.get("unit") or "") or "pcs") if g else None


def _pct(bp: int) -> str:
    return f"{(Decimal(bp) / 100).quantize(Decimal('0.1')).normalize():f}"


def rows_view(rows: list[dict], items: list, *, taxed: bool, incl: bool = False, pricer: pricing.Pricer | None = None,
              margin_bp: int | None = None, t=None, intra: bool = True, itc: bool | None = None,
              sell_tax: bool = False, names: list[str] | None = None) -> list[dict]:
    """itc: a purchase bill (True when its GST is claimed back): each line gets its purchase rate per piece with GST
    (cost), the line total, and the profit on the selling price. sell_tax: selling prices shown with GST.
    names: every item name of the shop, when `items` holds only the items on these rows (lines.on_lines)."""
    names = [i.name for i in items] if names is None else names
    known = {n.lower() for n in names}
    by_name = {i.name.lower(): i for i in items}
    twice = matching.repeats([str(r.get("name") or "") for r in rows])
    out = []
    for n, r in enumerate(rows):
        r = dict(r)
        name = str(r.get("name") or "").strip()
        r["known"] = bool(name) and name.lower() in known
        r["match"] = matching.similar(name, names) if name and not r["known"] else None
        # "stabilizer" said or read, the list has "Stblzr 4KVA", "Stab 1KVA"...: offer them to tap (nothing chosen)
        r["picks"] = item_search.candidates(names, name, PICKS) if name and not r["known"] and not r["match"] else []
        r["dup"] = n in twice
        line = line_of(r, incl)
        net = pricing.net_of(line, taxed=taxed) if line else None
        r["net"] = format_inr(net.unit) if net else ""
        r["net_tax"] = format_inr(net.unit_tax) if net and taxed and line.gst_bp else ""
        r["calc"] = _calc(line, intra, taxed, t) if line and t is not None else ""
        r["disc_pct"], r["disc_amt"] = split_disc(r.get("disc") or "")
        r["disc_pct_hint"] = r["disc_amt_hint"] = ""
        if line and line.discount[1]:  # the other field shows the same discount worked out (greyed)
            c = gst.compute([line], intra=intra, taxed=taxed, round_rupee=False).lines[0]
            if c["gross_paise"]:
                pct = (Decimal(c["discount_paise"]) * 100 / c["gross_paise"]).quantize(Decimal("0.01"))
                r["disc_pct_hint"] = f"{pct.normalize():f}"
            r["disc_amt_hint"] = _rupees(c["discount_paise"])
        r["base"] = r["base_tax"] = ""
        if line and line.gst_bp and taxed and (line.discount[1] or incl):
            excl, with_tax = pricing.base_of(line)
            r["base"], r["base_tax"] = format_inr(excl), format_inr(with_tax)
        if pricer is not None and "sell" not in r and name:
            mrp = parse_amount(str(r.get("mrp") or "").strip()) if r.get("mrp") else None
            target = r["match"].name if r["match"] and r["match"].same else name
            s = pricer.suggest(target, net, line.gst_bp if line else 0, mrp, margin_bp)
            if s is not None:
                shown = pricing.shown_sell(s.paise, line.gst_bp if line else 0, pricer.business)
                if mrp and shown > mrp:
                    shown = mrp
                r["sell"] = _rupees(shown)
                r["sell_src"] = s.source
                if t is not None:
                    pct = f"{(pricer.margin_bp if margin_bp is None else margin_bp) / 100:g}"
                    note = {"last_bill": t("sugg_last_bill", price=format_inr(s.old_paise)),
                            "item": t("sugg_item", price=format_inr(s.old_paise)),
                            "margin": t("sugg_margin", price=format_inr(s.old_paise)),
                            "markup": t("sugg_markup", pct=pct)}[s.source]
                    note += " · " + t("sugg_capped") if s.capped else ""
                    if net is not None:  # which cost the suggestion stands on
                        cost = pricer.cost(net)
                        note += " · " + t("sugg_cost_excl" if pricer.itc else "sugg_cost_incl", cost=format_inr(cost))
                    r["sell_note"] = note
        r["margin"] = r["line_total"] = ""
        if sell_tax and r.get("sell"):  # the selling price with GST, and the same before GST beside it
            sp, sbp = parse_amount(str(r["sell"]).strip()), gst.parse_rate(str(r.get("gst") or ""))
            r["sellx"] = _rupees(pricing.ex_gst(sp, sbp or 0)) if sp else ""
        if itc is not None and net is not None:
            r["cost"] = _rupees(net.unit_tax)
            c = gst.compute([line], intra=intra, taxed=taxed, round_rupee=False).lines[0]
            r["ltot"] = _rupees(c["total_paise"])
            if t is not None:
                r["line_total"] = t("ln_qty_x_rate", qty=line.qty, rate=format_inr(net.unit_tax))
            basis = pricing.final_rate(net, itc, line.gst_bp, taxed)  # what a piece costs the shop
            sell = parse_amount(str(r.get("sell") or "").strip()) if r.get("sell") else None
            conv = _conv(name, r, by_name)
            g = line.gst_bp if taxed else 0
            r["alt_unit"], r["alt_per"] = (conv.unit, gst.qty_text(conv.per)) if conv else ("", "")
            noalt = bool(r.get("noalt"))  # owner ticked "not sold per kg"
            if (conv is not None and sell and not noalt and not r.get("sella")
                    and units.looks_per_alt(sell, net.unit_tax, conv.per)):
                r["sella"], r["sell"], sell = r["sell"], "", None  # typed per kg in the per-cylinder field
            m = pricing.margin_of(sell, basis, g, sell_tax)
            if m is not None and t is not None:
                pct = f"{(Decimal(m.bp) / 100).quantize(Decimal('0.1')).normalize():f}"
                r["margin"] = t("ln_profit" if m.paise >= 0 else "ln_loss", amt=format_inr(abs(m.paise)), pct=pct)
                r["loss"] = m.paise < 0
                item = by_name.get(name.lower())
                old = pricer.costs.get(item.id) if pricer is not None and item is not None else None
                usual = (pricer.margin_bp if margin_bp is None else margin_bp) if pricer is not None else None
                mrp = parse_amount(str(r.get("mrp") or "").strip()) if r.get("mrp") else None
                d = pricing.margin_drop(sell, basis, old, g, sell_tax, usual, mrp) if usual is not None else None
                if d is not None:
                    r["mwarn"] = t("ln_margin_drop", was=_pct(d.was_bp), now=_pct(d.now_bp), usual=_pct(d.usual_bp))
                    r["mwarn_price"] = _rupees(d.price) if d.price else ""
                    r["mwarn_label"] = t("ln_use_price", price=format_inr(d.price)) if d.price else ""
            sella = parse_amount(str(r.get("sella") or "").strip()) if conv and r.get("sella") and not noalt else None
            ma = pricing.margin_of(sella, units.per_alt(basis, conv.per), g, sell_tax) if sella else None
            if ma is not None and t is not None:
                pct = f"{(Decimal(ma.bp) / 100).quantize(Decimal('0.1')).normalize():f}"
                r["margin_alt"] = t("ln_profit_alt" if ma.paise >= 0 else "ln_loss_alt", amt=format_inr(abs(ma.paise)),
                                    pct=pct, unit=conv.unit,
                                    cost=format_inr(units.per_alt(basis, conv.per) or 0))
                r["loss_alt"] = ma.paise < 0
        if itc is None and line is not None and t is not None:  # sales line: one sum, and the price before GST
            r["sum"] = _sale_sum(line, net, intra, taxed, t)
            r["ratex"] = _rupees(pricing.ex_gst(line.price, line.gst_bp)) if taxed and incl and line.gst_bp else (
                _rupees(line.price) if taxed else "")
        bits = [r.get(k) for k in ("code", "hsn", "unit") if r.get(k)]
        r["more"] = " · ".join(str(b) for b in bits)
        out.append(r)
    return out


def lot_options(lots, t) -> list[dict]:
    """A sales line's choice of price batch: key (form value), label, sale price (rupees, as the item list keeps
    it)."""
    out = []
    for lot in lots:
        qty = gst.qty_text(lot.qty)
        if lot.batch is None:
            label = t("lot_old", qty=qty)
        else:
            label = t("lot_label", cost=format_inr(lot.cost_paise or 0), qty=qty,
                      on=lot.batch.first_on.strftime("%d %b"))
        if lot.sell_paise:
            label += " · " + t("lot_sell", price=format_inr(lot.sell_paise))
        alt = lot.batch.sell_alt_paise if lot.batch is not None else None
        out.append({"key": lot.key, "label": label, "sell": _rupees(lot.sell_paise) if lot.sell_paise else "",
                    "sella": _rupees(alt) if alt else ""})
    return out


def unit_data(items, usual: dict[int, str]) -> dict[int, dict]:
    """Item id -> its second selling unit for the forms: unit, per, base, sale price per unit, usual way of selling."""
    out = {}
    for it in items:
        c = units.of(it)
        if c is None:
            continue
        price = it.alt_price_paise or (units.per_alt(it.price_paise, c.per) if it.price_paise else None)
        out[it.id] = {"unit": c.unit, "per": gst.qty_text(c.per), "base": c.base,
                      "price": _rupees(price) if price else "", "usual": usual.get(it.id, "")}
    return out


def item_data(items, pricer: pricing.Pricer | None = None, lots: dict | None = None, t=None,
              photos: dict | None = None, convs: dict | None = None) -> list[dict]:
    """Datalist entries with what the browser needs to fill a line when the owner picks an item; on the sales bill
    also the item's price batches (when its stock is at more than one purchase price) and its picture."""
    import json

    out = []
    for it in items:
        d = {"name": it.name, "hsn": it.hsn or "", "unit": it.unit or "",
             "gst": f"{it.gst_bp / 100:g}" if it.gst_bp else "", "price": "", "cost": "",
             "mrp": _rupees(it.mrp_paise) if it.mrp_paise else "", "src": ""}
        price = it.price_paise or (pricer.sold.get(it.name.lower()) if pricer else None)  # item list first
        if price:
            d["price"] = _rupees(price)
            d["src"] = "item" if it.price_paise else "bill"
        if pricer and pricer.costs.get(it.id):
            d["cost"] = str(pricer.costs[it.id])
        d["lots"] = json.dumps(lot_options(lots[it.id], t), ensure_ascii=False) if lots and it.id in lots and t else ""
        d["photo"] = (photos or {}).get(it.id, "")
        cv = (convs or {}).get(it.id)
        d["alt"], d["per"], d["altprice"], d["usual"], d["base"] = (
            (cv["unit"], cv["per"], cv["price"], cv["usual"], cv["base"]) if cv else ("", "", "", "", ""))
        out.append(d)
    return out


def form_items(db, business, items, *, purchase: bool, t) -> list[dict]:
    """item_data() for a few items (the ones a search found, or the ones already on the form's lines): only their
    own price batches, pictures, last costs and units are looked up, so the cost doesn't grow with the item list."""
    from types import SimpleNamespace

    from app.engines import stock
    from app.web.catalog import photo_urls

    items = list(items)
    if not items:
        return []
    ids = [it.id for it in items]
    pricer = SimpleNamespace(sold=pricing.last_sale_prices(db, business), costs=pricing.last_costs(db, business, ids))
    if purchase:
        return item_data(items, pricer, convs=unit_data(items, {}))
    lots = stock.lots_for_sale(db, business, items)
    return item_data(items, pricer, lots, t, photo_urls(db, business, items),
                     unit_data(items, units.usual(db, business, items)))


def on_lines(db, business, rows: list[dict]) -> list:
    """The shop's items named on these form rows (case ignored), loaded on their own: not the whole item list."""
    from sqlalchemy import func, select

    from app.models import Item

    names = sorted({str(r.get("name") or "").strip().lower() for r in rows} - {""})
    if not names:
        return []
    return list(db.scalars(select(Item).where(Item.business_id == business.id, Item.active.is_(True),
                                              func.lower(Item.name).in_(names))))


def apply_matches(form, existing: list[str], max_lines: int = 30) -> tuple[dict, bool]:
    """The form as a plain dict with each line's item name as the owner decided (decided()), and whether some line
    still needs asking. Only lines with a rate count: a name alone is an empty row the owner started."""
    data = {k: form.get(k) for k in form.keys()}
    ask = False
    for i in range(max_lines):
        name = str(data.get(f"item{i}", "") or "").strip()
        if not name or not str(data.get(f"rate{i}", "") or "").strip():
            continue
        data[f"item{i}"], need = decided(form, i, name, existing)
        ask = ask or need
    return data, ask


def fill_from_items(rows: list[dict], items, purchase: bool = False) -> tuple[int, int]:
    """Lines drafted from the camera or from speech often come without a rate: take the item list's sale price
    (purchase: its purchase rate), and its HSN / unit / GST when the line has none. Only lines without a rate are
    touched (a rate read from a document stays as read), and names are never changed here: a close name is still
    asked about on the form ("Same as X?"). Rows change in place; nothing is saved: the owner checks every price.
    -> (lines whose rate came from the item list, lines still without a rate)."""
    by_name = {i.name.lower(): i for i in items}
    names = [i.name for i in items]
    filled = missing = 0
    for r in rows:
        name = str(r.get("name") or "").strip()
        if not name or str(r.get("rate") or "").strip():
            continue
        it = by_name.get(name.lower())
        if it is None and (m := matching.similar(name, names)) is not None and m.same:
            it = by_name.get(m.name.lower())
        price = (it.purchase_paise if purchase else it.price_paise) if it is not None else None
        conv = units.of(it) if it is not None and not purchase and r.get("sunit") == units.ALT else None
        if conv is not None:  # said per kg: the price of a kg, not of the whole cylinder
            price = it.alt_price_paise or units.per_alt(price, conv.per)
        if not price:
            missing += 1
            continue
        r["rate"] = _rupees(price)
        filled += 1
        unit = conv.unit if conv is not None else it.unit
        for key, value in (("hsn", it.hsn), ("unit", unit), ("gst", f"{it.gst_bp / 100:g}" if it.gst_bp else "")):
            if value and not str(r.get(key) or "").strip():
                r[key] = value
    return filled, missing


def draft_notes(filled: int, missing: int, t) -> list[str]:
    return ([t("draft_rates_filled", n=filled)] if filled else []) + (
        [t("draft_rates_missing", n=missing)] if missing else [])
