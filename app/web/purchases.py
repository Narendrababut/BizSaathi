"""Purchases (owner only): supplier invoices and credit notes into the books, suppliers with what is owed, payments.

Upload a supplier's PDF/photo (same reader as bills) or type it -> a form with every line -> Save posts the voucher
(engines/purchases.py does all maths and checks). Nothing is saved before the owner taps Save."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.bill_photo import MAX_LINES
from app.dates import to_ist
from app.db import get_session
from app.engines import barcodes, books, gst, item_images, pricing, purchases, reports, stock, units
from app.engines.purchases import PurchaseError
from app.models import Account, Item, PurchaseBill, Supplier
from app.money import format_inr, line_total, parse_amount
from app.web import lines
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, render
from app.web.pages import _doc_page, _rupees, get_bill_ai, gst_qty, owner_post, read_document

router = APIRouter(prefix="/app", tags=["web-purchases"])

ERRORS = {"books_off": "books_off", "doc_no_needed": "pur_err_doc_no", "duplicate": "pur_err_duplicate",
          "future_date": "pur_err_date", "bad_gstin": "bad_gstin", "name_needed": "pur_err_supplier",
          "no_lines": "no_items", "zero_total": "no_items", "bad_amount": "bad_amount",
          "year_closed": "year_closed_date"}
KIND_OF_DRAFT = {"purchase": "purchase", "purchase_return": "return"}


def _err(v: Viewer, e: PurchaseError) -> str:
    return v.t(ERRORS.get(e.code, "pur_err"), no=str(e).split(": ", 1)[-1])


def _margin_bp(raw: str) -> int | None:
    try:
        bp = int(Decimal(str(raw or "").strip().rstrip("%").strip()) * 100)
    except (InvalidOperation, ValueError):
        return None
    return bp if 0 <= bp <= pricing.MAX_MARGIN_BP else None


def _form(request: Request, v: Viewer, now: datetime, db: Session, **kw):
    kw.setdefault("kind", "purchase")
    kw.setdefault("doc_date", to_ist(now).date().isoformat())
    used = lines.on_lines(db, v.business, kw.get("rows") or [])  # the rest comes from /app/items/find as typed
    itc = gst.claims_itc(v.business, kw.get("s_gstin") or "")
    pricer = pricing.Pricer(db, v.business, itc=itc, items=used)
    margin_bp = _margin_bp(kw.get("margin", "")) if kw.get("margin") else None
    margin_bp = pricer.margin_bp if margin_bp is None else margin_bp
    kw["margin"] = f"{margin_bp / 100:g}"
    g, mine = gst.clean_gstin(kw.get("s_gstin") or "") or "", purchases.own_state(v.business)
    intra = not g or not mine or g[:2] == mine
    kw["price_mode"] = kw.get("price_mode") if kw.get("price_mode") in ("incl", "mrp") else "excl"
    incl = kw["price_mode"] != "excl"
    kw["rows"] = lines.rows_view(kw.get("rows") or [], used, taxed=True, incl=incl,
                                 names=stock.item_names(db, v.business) if kw.get("rows") else [],
                                 pricer=pricer if kw.get("kind") != "return" else None, margin_bp=margin_bp, t=v.t,
                                 intra=intra, itc=itc, sell_tax=gst.charges_gst(v.business))
    kw["totals"] = lines.bill_totals(kw["rows"], intra=intra, incl=incl, written=kw.get("written") or "")
    kw["intra"] = intra
    return render(request, "purchase_new.html", v, tab="more", books_on=books.is_on(v.business), taxed=True,
                  item_list=lines.item_data(used, pricer, convs=lines.unit_data(used, {})), itc=itc,
                  sell_incl=pricer.incl,
                  sell_tax=gst.charges_gst(v.business),
                  gst_shop=gst.charges_gst(v.business), **kw)


def purchase_form_from_draft(request: Request, v: Viewer, now: datetime, d, db: Session,
                             first_note: str = "") -> object:
    """The filled-in purchase form for a Draft read from a supplier's document. Lines get the owner's own names
    for this supplier's products (learned from earlier bills); the text is kept so its layout can be learned."""
    notes = [first_note or (v.t("draft_goods") if d.kind == "goods" else v.t("pur_read"))]
    if d.kind not in KIND_OF_DRAFT and d.kind != "goods":
        notes.append(v.t("pur_who_unknown"))
    supplier = d.details if d.kind in KIND_OF_DRAFT else {}
    known = purchases.find_supplier(db, v.business, supplier.get("company") or supplier.get("name") or "",
                                    supplier.get("gstin", "")) if supplier else None
    if d.learned:
        notes.append(v.t("pur_learned"))
    if not d.items and d.kind in KIND_OF_DRAFT:
        notes.append(v.t("pur_no_lines"))
    mapped = purchases.known_items(db, v.business, known, d.items)
    if mapped:
        notes.append(v.t("pur_mapped", n=mapped))
    if d.skipped:
        notes.append(v.t("photo_skipped", n=d.skipped))
    read_id = purchases.keep_text(db, v.business, d.text) if d.kind in KIND_OF_DRAFT else None
    db.commit()
    from app.web.pages import draft_rows

    rows = draft_rows(d)
    notes += lines.draft_notes(*lines.fill_from_items(rows, db.scalars(select(Item).where(
        Item.business_id == v.business.id, Item.active.is_(True))).all(), purchase=True), v.t)
    return _form(request, v, now, db, kind=KIND_OF_DRAFT.get(d.kind, "purchase"), notes=notes, rows=rows,
                 read_id=read_id or "",
                 s_name=(supplier.get("company") or supplier.get("name") or "") if supplier else "",
                 s_gstin=supplier.get("gstin", ""), s_address=supplier.get("address", ""),
                 doc_no=d.doc_no, doc_date=d.doc_date or to_ist(now).date().isoformat(), ref_no=d.ref_no,
                 written=_rupees(d.written_paise) if d.written_paise else "")


@router.get("/purchases")
def purchase_list(request: Request, q: str = "", kind: str = "", month: str = "", period: str = "", frm: str = "",
                  to: str = "", item: str = "", amin: str = "", amax: str = "", sort: str = "",
                  v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                  now: datetime = Depends(get_now)):
    """Past purchase bills, inside the Purchase bill screen (founder 2026-12-18): a New bill | Past bills switch on
    top, then filters to find the right bill: supplier / bill no. / supplier GSTIN, a period or From-To dates,
    Purchases | Returns | Cancelled, an item on the bill, amount from-to, sort; the total (returns take away)."""
    from app.web import pastbills as pbx

    today = to_ist(now).date()
    per = pbx.period(today, period, frm, to, month)
    sups = {s.id: s for s in db.scalars(select(Supplier).where(Supplier.business_id == v.business.id))}
    names = {sid: s.name for sid, s in sups.items()}
    rows = [pb for pb in db.scalars(select(PurchaseBill).where(
        PurchaseBill.business_id == v.business.id, PurchaseBill.doc_date >= per.start,
        PurchaseBill.doc_date <= per.end).order_by(PurchaseBill.doc_date.desc(), PurchaseBill.id.desc()))]
    q = q.strip()[:60]
    if q:
        ql = q.lower().lstrip("#")
        rows = [pb for pb in rows if ql in (names.get(pb.supplier_id) or "").lower() or ql in pb.doc_no.lower()
                or ql in (pb.ref_no or "").lower()
                or (len(ql) >= 4 and ql.upper() in (getattr(sups.get(pb.supplier_id), "gstin", "") or ""))]
    kind = kind if kind in ("purchase", "return", "cancelled") else ""
    if kind == "cancelled":
        rows = [pb for pb in rows if pb.cancelled_at]
    elif kind:
        rows = [pb for pb in rows if pb.kind == kind and not pb.cancelled_at]
    lo, hi, ws = pbx.amount(amin), pbx.amount(amax), pbx.words(item)
    rows = [pb for pb in rows if pbx.in_amount(pb.total_paise, lo, hi) and pbx.has_item(pb.lines, ws)]
    sort = pbx.sort_key(sort)
    if sort == "old":
        rows = rows[::-1]
    elif sort in ("big", "small"):
        rows = sorted(rows, key=lambda pb: pb.total_paise, reverse=sort == "big")
    live = [pb for pb in rows if not pb.cancelled_at]
    return render(request, "purchases.html", v, tab="more", rows=rows[:200], names=names, q=q, kind=kind,
                  per=per, months=pbx.months(today), periods=pbx.PERIODS, item=item.strip()[:60],
                  amin=amin.strip()[:12], amax=amax.strip()[:12], sort=sort,
                  more_on=pbx.filters_on(lo, hi, ws, sort, per.key == "custom"), count=len(live),
                  more=len(rows) > 200,
                  total=sum(-pb.total_paise if pb.kind == "return" else pb.total_paise for pb in live),
                  books_on=books.is_on(v.business), gstin=v.business.gstin)


@router.get("/purchases/new")
def purchase_new(request: Request, kind: str = "", v: Viewer = Depends(owner_viewer), now: datetime = Depends(get_now),
                 db: Session = Depends(get_session)):
    return _form(request, v, now, db, kind="return" if kind == "return" else "purchase")


@router.get("/purchases/upload")
def purchase_upload_form(request: Request, v: Viewer = Depends(owner_viewer), ai=Depends(get_bill_ai),
                         db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    return _doc_page(request, v, db, now, ai, tab="more", action="/app/purchases/upload",
                     title_key="pur_upload_title", help_key="pur_upload_help", bill_type="purchase")


async def read_purchase(request: Request, photo, v: Viewer, db: Session, now: datetime, ai, back_to: str,
                        source: str = ""):
    d = await read_document(photo, v, db, now, ai, back_to, purchase=True, source=source)
    audit(db, v, "purchase_read", f"{d.kind}: {len(d.items)} lines read", now)
    db.commit()
    return purchase_form_from_draft(request, v, now, d, db)


@router.post("/purchases/upload")
async def purchase_upload(request: Request, photo: list[UploadFile] | None = File(None), bill_type: str = Form(""),
                          source: str = Form(""), v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                          now: datetime = Depends(get_now), ai=Depends(get_bill_ai)):
    if bill_type == "sales":  # the owner picked Sales bill on this page: read it as a sale
        from app.web.pages import sales_form_from_draft

        d = await read_document(photo, v, db, now, ai, "/app/purchases/upload", source=source)
        return sales_form_from_draft(request, v, db, now, d)
    return await read_purchase(request, photo, v, db, now, ai, "/app/purchases/upload", source)


ROW_FIELDS = ("qty", "rate", "hsn", "unit", "disc", "gst", "code", "vname", "sell", "mrp", "cost", "sella", "noalt",
              "bc")


def _refill(form) -> dict:
    rows = []
    for i in range(MAX_LINES):
        if str(form.get(f"item{i}", "")).strip():
            rows.append({k: str(form.get(f"{k}{i}", "")) for k in ROW_FIELDS}
                        | {"name": str(form.get(f"item{i}", ""))}
                        | ({"choice": str(form.get(f"match{i}", ""))} if f"match{i}" in form else {}))
    return {k: str(form.get(k, "")) for k in ("kind", "s_name", "s_gstin", "s_address", "doc_no", "doc_date",
                                                  "ref_no", "written", "paid_via", "read_id", "add_items",
                                                  "set_prices", "margin", "price_mode", "edit_of",
                                                  "accept_diff")} | {"rows": rows}


def _saved_rows(rows: list[dict]) -> list[purchases.SavedRow]:
    """Rows as saved; a line the owner matched to an existing item is remembered under that item's name."""
    out = []
    for r in rows:
        if not r["rate"].strip():
            continue
        name = r.get("choice") or r["name"]
        out.append(purchases.SavedRow(name=" ".join(name.split())[:80], vendor_name=" ".join(r["vname"].split()),
                                      **{k: r[k].strip() for k in ROW_FIELDS[:7]}))
    return out


def _price_changes(db: Session, business, form: dict) -> list[dict]:
    """The sale prices Save would put on items (new items too, when they are being added), for the owner to confirm
    first: name, the item list's price now and the new one, both as the form shows them (with GST when charged)."""
    items = stock._items(db, business, _line_names(form))
    adding = form.get("add_items") == "1"
    out = []
    for i in range(MAX_LINES):
        name = " ".join(str(form.get(f"item{i}", "") or "").split())
        sell_raw = str(form.get(f"sell{i}", "") or "").strip()
        if not name or not sell_raw or not str(form.get(f"rate{i}", "") or "").strip():
            continue
        sell = parse_amount(sell_raw)
        bp = gst.parse_rate(str(form.get(f"gst{i}", "") or "")) or 0
        item = items.get(name.lower())
        if not sell or (item is None and not adding):
            continue
        new = pricing.stored_sell(sell, bp, business)
        if item is not None and item.price_paise and (item.price_paise == new or
                                                      pricing.shown_sell(item.price_paise, bp, business) == sell):
            continue  # the item list's price as the form shows it (with GST, rupee-rounded): no change
        old = pricing.shown_sell(item.price_paise, bp, business) if item is not None and item.price_paise else None
        out.append({"name": name, "old": format_inr(old) if old else "", "new": format_inr(sell)})
    return out


def _line_names(form: dict) -> list[str]:
    return [str(form.get(f"item{i}", "") or "") for i in range(MAX_LINES)]


def _save_prices(db: Session, business, form: dict) -> int:
    """The owner's "Sell at" (and MRP) per line onto the item it bought. -> items whose price was set."""
    items = stock._items(db, business, _line_names(form))
    n = 0
    for i in range(MAX_LINES):
        item = items.get(" ".join(str(form.get(f"item{i}", "") or "").split()).lower())
        if item is None or not str(form.get(f"rate{i}", "") or "").strip():
            continue
        mrp_raw = str(form.get(f"mrp{i}", "") or "").strip()
        mrp = parse_amount(mrp_raw) if mrp_raw else None
        if mrp:
            item.mrp_paise = mrp
        sell_raw = str(form.get(f"sell{i}", "") or "").strip()
        sell = parse_amount(sell_raw) if sell_raw else None
        bp = gst.parse_rate(str(form.get(f"gst{i}", "") or "")) or 0
        if sell and item.price_paise and pricing.shown_sell(item.price_paise, bp, business) == sell:
            sell = None  # the item list's own price, only shown with GST: left as it is
        if sell:  # shown with GST when the shop charges it; kept the way the shop's prices are kept
            sell = pricing.stored_sell(sell, bp, business)
        if sell and sell != item.price_paise:
            item.price_paise = sell
            n += 1
    db.flush()
    return n


def _alt_prices_typed(db: Session, business, form: dict) -> None:
    """A price per kg typed in the per-cylinder Sell at field (far below the cost, sensible per kg) moves to the
    line's "Selling price per kg" field, so it is neither a loss nor the cylinder's price."""
    items = stock._items(db, business, _line_names(form), active=False)
    for i in range(MAX_LINES):
        name = " ".join(str(form.get(f"item{i}", "") or "").split())
        sell = parse_amount(str(form.get(f"sell{i}", "") or "").strip() or "0")
        cost = parse_amount(str(form.get(f"cost{i}", "") or "").strip() or "0")
        if not cost:  # no purchase rate field sent: the basic rate, with GST as the field would show it
            cost = parse_amount(str(form.get(f"rate{i}", "") or "").strip() or "0") or 0
            bp = gst.parse_rate(str(form.get(f"gst{i}", "") or "")) or 0
            cost = cost if form.get("incl") == "1" else cost * (10000 + bp) // 10000
        if (not name or not sell or not cost or str(form.get(f"sella{i}", "") or "").strip()
                or form.get(f"noalt{i}")):
            continue
        conv = _conv_for(items.get(name.lower()), name, str(form.get(f"unit{i}", "") or ""),
                         str(form.get(f"hsn{i}", "") or ""))
        if conv is not None and units.looks_per_alt(sell, cost, conv.per):
            form[f"sella{i}"], form[f"sell{i}"] = form[f"sell{i}"], ""


def _conv_for(item, name: str, unit: str, hsn: str = ""):
    if item is not None:
        return units.of(item)
    g = units.guess(name, unit, hsn)
    return units.Conv(g[0], g[1], unit or "pcs") if g else None


def _save_alt_units(db: Session, business, form: dict, set_prices: bool) -> dict[str, int]:
    """Each line's second selling unit onto its item (from the name when the item has none yet) and, when the
    owner keeps prices, its price per kg. -> item name lowercased -> price per kg as stored, for the batches."""
    items = stock._items(db, business, _line_names(form))
    out = {}
    for i in range(MAX_LINES):
        item = items.get(" ".join(str(form.get(f"item{i}", "") or "").split()).lower())
        if item is None or not str(form.get(f"rate{i}", "") or "").strip():
            continue
        conv = units.of(item)
        if conv is None:
            continue
        if form.get(f"noalt{i}"):  # owner: not sold per kg (an empty cylinder): never guess it again
            item.alt_unit, item.alt_per, item.alt_price_paise = units.NONE, None, None
            continue
        if not item.alt_unit:  # the size in the name, kept on the item
            item.alt_unit, item.alt_per = conv.unit, gst.qty_text(conv.per)
        raw = str(form.get(f"sella{i}", "") or "").strip()
        price = parse_amount(raw) if raw else None
        if price:
            stored = pricing.stored_sell(price, gst.parse_rate(str(form.get(f"gst{i}", "") or "")) or 0, business)
            out[item.name.lower()] = stored
            if set_prices:
                item.alt_price_paise = stored
    db.flush()
    return out


def _barcode_problem(form: dict) -> tuple[str, str] | None:
    """(why, field) for the first line whose Barcode box can't be a real code (a digit typed wrong...)."""
    for i in range(MAX_LINES):
        raw = str(form.get(f"bc{i}", "") or "").strip()
        if raw and str(form.get(f"item{i}", "") or "").strip() and barcodes.problem(raw):
            return barcodes.problem(raw), f"bc{i}"
    return None


def _save_barcodes(db: Session, business, form: dict) -> int:
    """A barcode scanned onto a purchase line goes onto its item, when the item has none yet and no other item of
    the shop has that code. -> items that got one."""
    items = stock._items(db, business, _line_names(form))
    n = 0
    for i in range(MAX_LINES):
        code = barcodes.clean(str(form.get(f"bc{i}", "") or ""))
        item = items.get(" ".join(str(form.get(f"item{i}", "") or "").split()).lower())
        if code is None or item is None or item.barcode == code or (item.barcode and not barcodes.generated(
                item.barcode)):  # a code the shop made gives way to the pack's own
            continue
        if barcodes.owner_of(db, business.id, code) is None:
            item.barcode = code
            db.flush()
            n += 1
    return n


def _batch_sells(business, form: dict) -> dict[str, int]:
    """Sell at per line (item name lowercased -> price stored like Item.price_paise), for the price batches."""
    out = {}
    for i in range(MAX_LINES):
        name = " ".join(str(form.get(f"item{i}", "") or "").split()).lower()
        sell_raw = str(form.get(f"sell{i}", "") or "").strip()
        sell = parse_amount(sell_raw) if name and sell_raw else None
        if sell:
            out[name] = pricing.stored_sell(sell, gst.parse_rate(str(form.get(f"gst{i}", "") or "")) or 0, business)
    return out


@router.post("/purchases")
async def purchase_save(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                        now: datetime = Depends(get_now)):
    from app.web import billform

    form = lines.merge_disc(await request.form(), MAX_LINES)
    if form.get("kind") != "return":  # every purchase line is an item of the item list (new ones are added)
        form["add_items"] = "1"
    for i in range(MAX_LINES):  # only "Selling price before GST" filled: the price with GST from it
        sx = str(form.get(f"sellx{i}", "") or "").strip()
        if sx and not str(form.get(f"sell{i}", "") or "").strip() and (px := parse_amount(sx)):
            bp = gst.parse_rate(str(form.get(f"gst{i}", "") or "")) or 0
            form[f"sell{i}"] = lines._rupees(pricing.with_gst(px, bp) if gst.charges_gst(v.business) else px)
    mode = str(form.get("price_mode", ""))
    form["incl"] = "1" if mode in ("incl", "mrp") else ""  # rates typed with GST in them: GST is backed out
    if mode == "mrp":  # the rate typed is the MRP: keep it as the item's MRP too
        for i in range(MAX_LINES):
            if str(form.get(f"rate{i}", "") or "").strip() and not str(form.get(f"mrp{i}", "") or "").strip():
                form[f"mrp{i}"] = form[f"rate{i}"]
    # a purchase rate per piece (incl. GST) the owner changed sets that line's discount
    form = lines.apply_costs(form, incl=form["incl"] == "1", max_lines=MAX_LINES)
    _alt_prices_typed(db, v.business, form)
    again = _refill(form)
    form, ask = lines.apply_matches(form, stock.item_names(db, v.business), MAX_LINES)
    if ask:  # a line looks like an item the shop already has: same item, or a new one? Asked before saving
        return _form(request, v, now, db, error=v.t("match_ask"), **again)
    p = billform.parse(form, db, v.business, purchase=True)
    if p.error:
        return _form(request, v, now, db, error=v.t(p.error), **again)
    bad_code = _barcode_problem(form)
    if bad_code:
        return _form(request, v, now, db, error=v.t(f"barcode_{bad_code[0]}"), error_field=bad_code[1], **again)
    try:
        doc_date = date.fromisoformat(str(form.get("doc_date", "")))
    except ValueError:
        return _form(request, v, now, db, error=v.t("pur_err_date"), error_field="doc_date", **again)
    written_raw = str(form.get("written", "")).strip()
    written = parse_amount(written_raw) if written_raw else None
    if written_raw and not written:
        return _form(request, v, now, db, error=v.t("bad_amount"), error_field="written", **again)
    kind = "return" if form.get("kind") == "return" else "purchase"
    pin = purchases.PurchaseIn(kind=kind, supplier_name=str(form.get("s_name", "")), doc_no=str(form.get("doc_no", "")),
                               doc_date=doc_date, lines=p.lines, supplier_gstin=str(form.get("s_gstin", "")).strip(),
                               supplier_address=" ".join(str(form.get("s_address", "")).split()),
                               ref_no=str(form.get("ref_no", "")), written_paise=written)
    old = None
    if str(form.get("edit_of", "")).isdigit():  # correcting a saved bill: it is replaced on Save
        try:
            old = purchases.get_bill(db, v.business, int(form["edit_of"]))
        except PurchaseError:
            return _form(request, v, now, db, error=v.t("not_found"), **again)
    try:
        w = purchases.work_out(v.business, pin.supplier_gstin, pin.lines, written)
        if w.mismatch and form.get("accept_diff") != "1":  # printed total far from ours: owner must look first
            return _form(request, v, now, db, ask_diff=True, error=v.t(
                "pur_total_diff", written=format_inr(written), ours=format_inr(w.totals.total)), **again)
        set_prices = kind == "purchase" and form.get("set_prices") == "1" and form.get("confirm_prices") != "no"
        if set_prices and form.get("confirm_prices") != "1":  # sale prices change only once the owner says so
            changes = _price_changes(db, v.business, form)
            if changes:
                return _form(request, v, now, db, price_confirm=changes, **again)
        added = stock.add_new_items(db, v.business, pin.lines, now) if (
            kind == "purchase" and form.get("add_items") == "1") else []
        pb = (purchases.edit(db, v.business, old, pin, v.actor, now) if old is not None
              else purchases.record(db, v.business, pin, v.actor, now))
        priced = _save_prices(db, v.business, form) if set_prices else 0
        coded = _save_barcodes(db, v.business, form) if kind == "purchase" else 0
        if kind == "purchase":  # each line's Sell at is the sale price of the price batch it filled
            alts = _save_alt_units(db, v.business, form, set_prices)
            stock.set_batch_prices(db, v.business, pb.id, _batch_sells(v.business, form), alts)
        s = purchases.get_supplier(db, v.business, pb.supplier_id)
        learned = purchases.remember(db, v.business, s, _saved_rows(again["rows"]),
                                     purchases.take_text(db, v.business, form.get("read_id")), now)
        via = str(form.get("paid_via", ""))
        if via in ("cash", "bank") and kind == "purchase" and old is None:  # an edit never pays again
            purchases.pay(db, v.business, s, pb.total_paise, via, v.actor, now, f"bill {pb.doc_no}")
    except PurchaseError as e:
        db.rollback()
        return _form(request, v, now, db, error=_err(v, e), **again)
    if kind == "purchase":  # items without a picture get one from the web, after Save (scheduler job)
        item_images.ask_later(db, v.business, stock.batch_items(db, v.business, pb.id), now)
    audit(db, v, "purchase_edited" if old is not None else "purchase_saved",
          f"{kind} {pb.doc_no} {pb.total_paise}" + (f" replaces #{old.id}" if old is not None else ""), now)
    db.commit()
    msg = v.t("pur_saved", total=format_inr(pb.total_paise))
    msg += " " + v.t("pur_items_added", n=len(added)) if added else ""
    msg += " " + v.t("pur_prices_saved", n=priced) if priced else ""
    msg += " " + v.t("pur_barcodes_saved", n=coded) if coded else ""
    raise back(f"/app/purchases/{pb.id}?made=1", msg + (" " + v.t("pur_layout_kept") if learned else ""))


def _shown_no(doc_no: str) -> str:
    return doc_no.split("~x")[0]


@router.get("/purchases/{bill_id}")
def purchase_view(bill_id: int, request: Request, v: Viewer = Depends(owner_viewer),
                  db: Session = Depends(get_session)):
    try:
        pb = purchases.get_bill(db, v.business, bill_id)
    except PurchaseError:
        raise fail("/app/purchases", v.t("not_found")) from None
    s = purchases.get_supplier(db, v.business, pb.supplier_id)
    voucher = books.get_voucher(db, v.business, pb.voucher_id)
    moved, untracked = stock.effect(db, v.business, pb.lines, purchase_id=pb.id)
    return render(request, "purchase.html", v, tab="more", pb=pb, s=s, voucher=voucher, doc_no=_shown_no(pb.doc_no),
                  moved=moved, untracked=untracked, qty=gst_qty, to_ist=to_ist,
                  made=request.query_params.get("made") == "1" and not pb.cancelled_at)


@router.get("/purchases/{bill_id}/edit")
def purchase_edit(bill_id: int, request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                  now: datetime = Depends(get_now)):
    """The saved bill back in the purchase form. Saving it replaces the bill (purchases.edit)."""
    try:
        pb = purchases.get_bill(db, v.business, bill_id)
    except PurchaseError:
        raise fail("/app/purchases", v.t("not_found")) from None
    if pb.cancelled_at is not None:
        raise back(f"/app/purchases/{bill_id}", v.t("pur_edit_cancelled"))
    s = purchases.get_supplier(db, v.business, pb.supplier_id)
    items = stock._items(db, v.business, [ln.get("name") for ln in pb.lines], active=False)
    incl = any(ln.get("mrp_paise") for ln in pb.lines)  # saved from GST-inclusive / MRP rates
    rows = [_edit_row(ln, incl, items.get(str(ln.get("name", "")).lower())) for ln in pb.lines]
    return _form(request, v, now, db, rows=rows, kind=pb.kind, s_name=s.name, s_gstin=s.gstin or "",
                 s_address=s.address or "", doc_no=_shown_no(pb.doc_no), doc_date=pb.doc_date.isoformat(),
                 ref_no=pb.ref_no or "", written=_rupees(pb.written_paise) if pb.written_paise else "",
                 edit_of=str(pb.id), add_items="1", price_mode="incl" if incl else "excl",
                 notes=[v.t("pur_editing", no=_shown_no(pb.doc_no))])


def _edit_row(ln: dict, incl: bool, item: Item | None) -> dict:
    """A saved line back as the form typed it: the rate with GST when the bill was typed that way, a % discount as
    a % (so a changed quantity keeps it), and no Sell at, so the form offers the item list's price again."""
    rate = ln.get("mrp_paise") if incl and ln.get("mrp_paise") else ln["price_paise"]
    if ln.get("disc_bp"):
        disc = f"{(Decimal(ln['disc_bp']) / 100).normalize():f}%"
    elif incl and ln.get("mrp_paise"):  # the discount came off the GST-inclusive amount
        off = line_total(ln["qty"], rate) - ln["total_paise"]
        disc = _rupees(off) if off > 0 else ""
    else:
        disc = _rupees(ln["discount_paise"]) if ln.get("discount_paise") else ""
    mrp = item.mrp_paise if item is not None and item.mrp_paise else None
    return {"name": ln["name"], "qty": str(ln["qty"]), "rate": _rupees(rate), "disc": disc,
            "gst": f"{ln['gst_bp'] / 100:g}" if ln.get("gst_bp") else "", "hsn": ln.get("hsn") or "",
            "unit": ln.get("unit") or "", "code": ln.get("code") or "", "vname": "", "mrp": _rupees(mrp) if mrp else ""}


@router.get("/purchases/{bill_id}/delete")
def purchase_delete(bill_id: int, request: Request, v: Viewer = Depends(owner_viewer),
                    db: Session = Depends(get_session)):
    """Delete a purchase entered by mistake: what it takes back first, then a reason and confirm. The entry is kept,
    marked cancelled, for the audit trail; its number can be entered again."""
    try:
        pb = purchases.get_bill(db, v.business, bill_id)
    except PurchaseError:
        raise fail("/app/purchases", v.t("not_found")) from None
    s = purchases.get_supplier(db, v.business, pb.supplier_id)
    day, effects = pb.doc_date, []
    month = day.strftime("%b %Y")
    buy = pb.kind == "purchase"
    if pb.cancelled_at is None:
        effects.append(v.t("del_pur_buy" if buy else "del_pur_return", amount=format_inr(pb.total_paise),
                           name=s.name, month=month))
        if pb.itc and (pb.cgst_paise or pb.sgst_paise or pb.igst_paise):
            effects.append(v.t("del_pur_gst", month=month))
        for m in stock.effect(db, v.business, pb.lines, purchase_id=pb.id)[0]:
            if m.qty:
                effects.append(v.t("del_stock_out" if m.qty > 0 else "del_stock_back", name=m.name,
                                   qty=gst_qty(abs(m.qty)), unit=m.unit))
        effects.append(v.t("del_pur_owed" if buy else "del_pur_owed_back", amount=format_inr(pb.total_paise),
                           name=s.name))
        effects.append(v.t("del_books", day=day.strftime("%d %b %Y")))
        effects.append(v.t("del_pur_again"))
    return render(request, "delete_confirm.html", v, tab="more",
                  title=v.t("del_pur_title", no=_shown_no(pb.doc_no)), effects=effects,
                  blocked=v.t("pur_cancelled_tag") if pb.cancelled_at else None,
                  action=f"/app/purchases/{bill_id}/cancel", back_url=f"/app/purchases/{bill_id}",
                  button=v.t("pur_cancel"))


@router.post("/purchases/{bill_id}/cancel")
def purchase_cancel(bill_id: int, reason: str = Form(""), v: Viewer = Depends(owner_post),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    try:
        pb = purchases.get_bill(db, v.business, bill_id)
        shown = _shown_no(pb.doc_no)
        purchases.cancel(db, v.business, pb, v.actor, now, reason)
        pb.cancel_reason = (reason or "").strip()[:200] or None
    except (PurchaseError, books.BooksError):
        raise fail(f"/app/purchases/{bill_id}", v.t("pur_err")) from None
    audit(db, v, "purchase_cancelled", f"{shown} {format_inr(pb.total_paise)} dated {pb.doc_date:%d %b %Y}"
          + (f": {pb.cancel_reason}" if pb.cancel_reason else ""), now)
    db.commit()
    raise back(f"/app/purchases/{bill_id}", v.t("pur_cancelled"))


@router.get("/suppliers")
def supplier_list(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                  now: datetime = Depends(get_now)):
    rows = purchases.suppliers(db, v.business)
    aged = reports.payables(db, v.business, to_ist(now).date())
    return render(request, "suppliers.html", v, tab="more", rows=rows, total=sum(o for _, o in rows if o > 0),
                  aged=aged, buckets=reports.AGE_BUCKETS)


@router.get("/suppliers.xlsx")
def suppliers_xlsx(v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    """What the shop owes each supplier, with how old it is (FIFO, the same as the page)."""
    from fastapi.responses import Response

    from app.engines import sheets

    day = to_ist(now).date()
    aged = {p.supplier.id: p for p in reports.payables(db, v.business, day)}
    sh = sheets.Sheet("Supplier dues", v.business.legal_name or v.business.name or "", sheets.period(None, day))
    sh.heading("Supplier", "GSTIN", "Phone", "You owe (Rs)", *[f"{k} days (Rs)" for k in reports.AGE_BUCKETS])
    rows = purchases.suppliers(db, v.business)
    for s, owed in rows:
        p = aged.get(s.id)
        sh.row(s.name, s.gstin or "", s.phone or "", sheets.rs(owed),
               *[sheets.rs(p.buckets.get(k, 0)) if p else None for k in reports.AGE_BUCKETS])
    sh.heading("Total", "", "", sheets.rs(sum(o for _, o in rows if o > 0)))
    audit(db, v, "report_download", "suppliers", now)
    db.commit()
    return Response(sh.bytes(), media_type=sheets.XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{sheets.filename("suppliers", day)}"'})


@router.get("/suppliers/{supplier_id}")
def supplier_view(supplier_id: int, request: Request, v: Viewer = Depends(owner_viewer),
                  db: Session = Depends(get_session)):
    try:
        s = purchases.get_supplier(db, v.business, supplier_id)
    except PurchaseError:
        raise fail("/app/suppliers", v.t("not_found")) from None
    lines = books.ledger(db, db.get(Account, s.account_id))
    return render(request, "supplier.html", v, tab="more", s=s, owed=purchases.owed(db, s), lines=lines,
                  bills=purchases.bills(db, v.business, s), shown_no=_shown_no, books_on=books.is_on(v.business),
                  states=gst.STATES)


@router.post("/suppliers/{supplier_id}/pay")
def supplier_pay(supplier_id: int, amount: str = Form(""), via: str = Form("cash"), note: str = Form(""),
                 v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    to = f"/app/suppliers/{supplier_id}"
    paise = parse_amount(amount)
    if not paise:
        raise fail(to, v.t("bad_amount"))
    try:
        s = purchases.get_supplier(db, v.business, supplier_id)
        purchases.pay(db, v.business, s, paise, via, v.actor, now, " ".join(note.split())[:80])
    except PurchaseError as e:
        db.rollback()
        raise fail(to, _err(v, e)) from None
    audit(db, v, "supplier_paid", f"{s.id} {paise} {via}", now)
    db.commit()
    raise back(to, v.t("pur_paid", amount=format_inr(paise), name=s.name))
