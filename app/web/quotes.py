"""/app/quotes: quotations (engines/quotes.py). The New bill form in quotation mode (no date, payment or stock),
a list (Open | Made into bill | Lost), the quotation page with Share PDF / WhatsApp words / Make bill / Lost, and the
PDF (A4 or A5, the shop's bill design). Owner and staff, like bills. Make bill opens the normal New bill form filled
in; saving that bill marks the quotation as billed (pages.bill_create)."""

from datetime import datetime
from urllib.parse import quote as urlquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import bill_photo
from app.dates import to_ist
from app.db import get_session
from app.engines import bills, credit, quotes
from app.engines.quotes import QuoteError
from app.models import Contact, Quote
from app.money import format_inr
from app.web.deps import Viewer, audit, back, fail, get_now, picked_ids, render, shop_viewer
from app.web.pages import _bill_form, _contact, _refill, shop_post

router = APIRouter(prefix="/app", tags=["web-quotes"])

SHOWN = 200


def _quote(db: Session, v: Viewer, quote_id: int) -> Quote:
    q = db.get(Quote, quote_id)
    if q is None or q.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    return q


def _form(request, v, db, now, **kw):
    kw.setdefault("valid_days", str(quotes.VALID_DAYS))
    return _bill_form(request, v, db, now=now, quote_mode=True, **kw)


@router.get("/quotes")
def quote_list(request: Request, status: str = "open", v: Viewer = Depends(shop_viewer),
               db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    status = status if status in quotes.STATUSES + ("all",) else "open"
    where = [Quote.business_id == v.business.id]
    if status != "all":
        where.append(Quote.status == status)
    rows = db.scalars(select(Quote).where(*where).order_by(Quote.id.desc()).limit(SHOWN)).all()
    names = {c.id: c.name for c in db.scalars(select(Contact).where(Contact.business_id == v.business.id))}
    today = to_ist(now).date()
    return render(request, "quotes.html", v, tab="bills", rows=rows, names=names, status=status, today=today,
                  expired=quotes.expired, total=sum(q.total_paise for q in rows), to_ist=to_ist)


@router.get("/quotes/new")
def quote_new(request: Request, contact: int | None = None, v: Viewer = Depends(shop_viewer),
              db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    return _form(request, v, db, now, selected=contact)


@router.post("/quotes/new")
async def quote_create(request: Request, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                       now: datetime = Depends(get_now)):
    from app.engines import stock
    from app.web import billform, lines

    form = lines.merge_disc(await request.form(), bill_photo.MAX_LINES)
    again = _refill(form) | {"valid_days": str(form.get("valid_days", "")), "qnote": str(form.get("qnote", ""))}
    data, ask = lines.apply_matches(form, stock.item_names(db, v.business), bill_photo.MAX_LINES)
    if ask:
        return _form(request, v, db, now, error=v.t("match_ask"), **again)
    p = billform.parse(data, db, v.business)
    if p.error:
        return _form(request, v, db, now, error=v.t(p.error), **again)
    contact_id, new_name = str(data.get("contact_id", "")), str(data.get("new_name", "")).strip()
    if contact_id.isdigit():
        c = _contact(db, v, int(contact_id))
    elif new_name and not any(ch.isdigit() for ch in new_name):
        c, same = credit.contact_for_typed_name(db, v.business, new_name)
        if same > 1:  # several customers already have this name: the owner picks the right one
            return _form(request, v, db, now, error=v.t("cp_many_same", name=new_name), error_field="contact_id",
                         **again)
        c = c or credit.create_contact(db, v.business, new_name, at=now)
    else:
        return _form(request, v, db, now, error=v.t("qt_pick_customer"), error_field="contact_id", **again)
    for key in ("company", "gstin", "address", "state_code", "email"):  # remember the customer's details
        if p.buyer.get(key):
            setattr(c, key, p.buyer[key])
    buyer = {k: getattr(c, k) for k in ("company", "gstin", "address", "state_code", "email")}
    raw_days = str(data.get("valid_days", "")).strip() or str(quotes.VALID_DAYS)
    try:
        q = quotes.create(db, v.business, c, p.lines, _refill(data) | {"selected": c.id}, at=now,
                          bill_discount=p.bill_discount, buyer=buyer,
                          valid_days=int(raw_days) if raw_days.isdigit() else -1,
                          note=str(data.get("qnote", "")), actor=v.actor)
    except QuoteError as e:
        db.rollback()
        field = "valid_days" if str(e) == "qt_err_valid" else ""
        return _form(request, v, db, now, error=v.t(str(e)), error_field=field, **again)
    audit(db, v, "quote", f"{q.number} {c.name} {format_inr(q.total_paise)}", now)
    db.commit()
    raise back(f"/app/quotes/{q.id}?made=1", v.t("qt_made", n=q.number, total=format_inr(q.total_paise)))


@router.get("/quotes/{quote_id:int}")
def quote_view(request: Request, quote_id: int, made: str = "", v: Viewer = Depends(shop_viewer),
               db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    q = _quote(db, v, quote_id)
    c = db.get(Contact, q.contact_id)
    text = quotes.share_text(v.business, q, c)
    phone = (c.wa_id or "") if c else ""
    wa = f"https://wa.me/{phone}?text={urlquote(text)}" if phone else f"https://wa.me/?text={urlquote(text)}"
    from app.models import Bill

    bill = db.get(Bill, q.bill_id) if q.bill_id else None
    return render(request, "quote.html", v, tab="bills", q=q, c=c, made=made == "1", wa=wa, bill=bill,
                  expired=quotes.expired(q, to_ist(now).date()), fname=q.number.replace("/", "-") + ".pdf",
                  to_ist=to_ist)


@router.get("/quotes/{quote_id:int}.pdf")
def quote_pdf(quote_id: int, size: str = "", v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    q = _quote(db, v, quote_id)
    size = size if size in ("a4", "a5") else None
    b = quotes.as_bill(q)
    style = "gst" if q.doc_kind == "tax_invoice" else "simple"
    pdf = bills.render_pdf(v.business, db.get(Contact, q.contact_id), b, q.created_at,
                           size=size or ("a4" if style == "gst" else "a5"), style=style)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{q.number.replace("/", "-")}.pdf"'})


@router.get("/quotes/{quote_id:int}/bill")
def quote_to_bill(request: Request, quote_id: int, v: Viewer = Depends(shop_viewer),
                  db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """The New bill form filled in from the quotation (same customer, lines, rates, discounts)."""
    q = _quote(db, v, quote_id)
    if q.status != "open":
        raise fail(f"/app/quotes/{q.id}", v.t("qt_err_closed"))
    kept = {k: val for k, val in (q.form or {}).items() if k in ("rows", "buyer", "bill_disc", "incl")}
    return _bill_form(request, v, db, now=now, selected=q.contact_id, from_quote=q.id,
                      notes=[v.t("qt_bill_note", n=q.number)], **kept)


@router.post("/quotes/bulk")
async def quotes_bulk(request: Request, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                      now: datetime = Depends(get_now)):
    """Mark the ticked open quotations lost (the customer didn't buy); billed or lost ones are left as they are."""
    form = await request.form()
    status = str(form.get("status", "open"))
    to = f"/app/quotes?status={status}" if status in ("open", "billed", "lost", "all") else "/app/quotes"
    if str(form.get("action", "")) != "lost":
        raise back(to)
    done = 0
    for quote_id in picked_ids(form):
        q = db.get(Quote, quote_id)
        if q is None or q.business_id != v.business.id or q.status != "open":
            continue
        quotes.mark_lost(q, now)
        audit(db, v, "quote_lost", q.number, now)
        done += 1
    if not done:
        raise fail(to, v.t("sel_none"))
    db.commit()
    raise back(to, v.t("bk_done", n=done))


@router.post("/quotes/{quote_id:int}/lost")
def quote_lost(quote_id: int, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
               now: datetime = Depends(get_now)):
    q = _quote(db, v, quote_id)
    try:
        quotes.mark_lost(q, now)
    except QuoteError as e:
        raise fail(f"/app/quotes/{q.id}", v.t(str(e))) from None
    audit(db, v, "quote_lost", q.number, now)
    db.commit()
    raise back(f"/app/quotes/{q.id}", v.t("qt_lost_done"))


@router.post("/quotes/{quote_id:int}/reopen")
def quote_reopen(quote_id: int, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    q = _quote(db, v, quote_id)
    try:
        quotes.reopen(q)
    except QuoteError as e:
        raise fail(f"/app/quotes/{q.id}", v.t(str(e))) from None
    audit(db, v, "quote_reopen", q.number, now)
    db.commit()
    raise back(f"/app/quotes/{q.id}", v.t("qt_reopened"))
