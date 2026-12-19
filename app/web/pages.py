"""Owner/staff web pages. Business logic lives in the engines; this file only reads forms, calls them and renders.
Every query is scoped to v.business.id (invariant 2)."""

import csv
import io
import re
import secrets
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from functools import partial

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.ai import bill_photo
from app.billing import plans
from app.billing import service as billing
from app.billing.costs import WA_PAISE
from app.billing.provider import get_provider
from app.bot import growth as growth_bot
from app.bot import pricelist, sending
from app.bot.actions import reason_text, send_payment_reminder, usage_notice
from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import IST, ist_today, to_ist
from app.db import get_session
from app.engines import bills, credit, growth, gst_lookup, leads, ocr, purchases, receipt
from app.i18n import SUPPORTED
from app.models import Bill, Contact, Lead, LedgerEntry, PaymentPromise, StaffUser, WebSession, shop_ai, utcnow
from app.money import format_inr, parse_amount
from app.web import lines
from app.web.deps import (
    Viewer,
    audit,
    back,
    csrf_ok,
    fail,
    get_now,
    gstin_error,
    owner_viewer,
    picked_ids,
    render,
    shop_ai_client,
    shop_viewer,
    viewer,
)
from app.whatsapp.webhook import get_wa_client

router = APIRouter(prefix="/app", tags=["web"])
UPI_RX = re.compile(r"^[\w.\-]{2,256}@[a-zA-Z]{2,64}$")
REVIEW_RX = re.compile(r"^https://[\w.\-]+\.[a-z]{2,}(/[\w\-./?=&%#+~]*)?$", re.IGNORECASE)  # no spaces/quotes


async def shop_post(v: Viewer = Depends(csrf_ok)) -> Viewer:
    return shop_viewer(v)


async def owner_post(v: Viewer = Depends(csrf_ok)) -> Viewer:
    return owner_viewer(shop_viewer(v))


def _contact(db: Session, v: Viewer, contact_id: int) -> Contact:
    c = db.get(Contact, contact_id)
    if c is None or c.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    return c


def _lead(db: Session, v: Viewer, lead_id: int) -> Lead:
    lead = db.get(Lead, lead_id)
    if lead is None or lead.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    return lead


def _ten_am(day: date) -> datetime:
    return datetime.combine(day, time(10, 0), IST)


def _effective(db: Session, b_id: int) -> list[LedgerEntry]:
    rows = db.scalars(select(LedgerEntry).where(LedgerEntry.business_id == b_id)).all()
    reversed_ids = {r.reverses_id for r in rows if r.reverses_id}
    return [r for r in rows if r.kind != "reversal" and r.id not in reversed_ids]


# ---------------- dashboard ----------------

@router.get("")
def dashboard(request: Request, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session),
              now: datetime = Depends(get_now)):
    b, today = v.business, ist_today(now)
    month_start = today.replace(day=1)
    end_of_today = _ten_am(today + timedelta(days=1)) - timedelta(hours=10)
    open_leads = leads.open_leads(db, b)
    follow = [lead for lead in open_leads if lead.next_follow_up and lead.next_follow_up <= end_of_today][:5]
    new_week = db.scalar(select(func.count(Lead.id)).where(
        Lead.business_id == b.id, Lead.created_at >= now - timedelta(days=7))) or 0
    won_month = db.scalar(select(func.count(Lead.id)).where(
        Lead.business_id == b.id, Lead.status == "won",
        Lead.closed_at >= datetime.combine(month_start, time(0), IST))) or 0
    ctx = {"follow": follow, "new_week": new_week, "won_month": won_month, "open_count": len(open_leads),
           "actions": growth.today_actions(db, b, now, v.is_owner)}
    if v.is_owner:
        all_dues = credit.dues(db, b, now)
        buckets = {"0_30": 0, "31_60": 0, "60": 0}
        for d in all_dues:
            a = credit.ageing(credit.effective_entries(db, d.contact), today).buckets
            buckets["0_30"] += a.get("0-30", 0)
            buckets["31_60"] += a.get("31-60", 0)
            buckets["60"] += a.get("61-90", 0) + a.get("90+", 0)
        eff = _effective(db, b.id)
        since = datetime.combine(month_start, time(0), IST)
        month_bills = db.scalars(select(Bill).where(Bill.business_id == b.id, Bill.created_at >= since,
                                                    Bill.cancelled_at.is_(None))).all()
        from app.models import CreditNote
        month_notes = db.scalars(select(CreditNote).where(CreditNote.business_id == b.id,
                                                          CreditNote.created_at >= since)).all()

        def _is_today(x) -> bool:
            return to_ist(x.created_at).date() == today

        # money in = payments in the credit book + bills paid in full at the counter (not cancelled)
        collected_today = (-sum(e.amount_paise for e in eff if e.kind == "payment" and _is_today(e))
                           + sum(x.total_paise for x in month_bills if x.paid and _is_today(x)))
        collected_month = (-sum(e.amount_paise for e in eff if e.kind == "payment"
                                and to_ist(e.created_at).date() >= month_start)
                           + sum(x.total_paise for x in month_bills if x.paid))
        from app.engines import stock as stock_engine
        from app.engines import wanted as wanted_engine
        ctx["low_stock"] = len(stock_engine.low_rows(db, b))
        ctx["to_order"] = wanted_engine.build(db, b).to_order
        ctx.update(sales_today=sum(x.total_paise for x in month_bills if _is_today(x))
                   - sum(n.total_paise for n in month_notes if _is_today(n)),
                   sales_month=sum(x.total_paise for x in month_bills) - sum(n.total_paise for n in month_notes),
                   bills_today=sum(1 for x in month_bills if _is_today(x)))
        promises = [p for p in db.scalars(select(PaymentPromise).where(
            PaymentPromise.business_id == b.id, PaymentPromise.status == "open")).all()
            if to_ist(p.due_at).date() <= today]
        oldest = sorted([d for d in all_dues if d.oldest_unpaid], key=lambda d: d.oldest_unpaid)[:5]
        ctx.update(total=sum(d.balance for d in all_dues), owing=len(all_dues), buckets=buckets,
                   collected_today=collected_today, collected_month=collected_month,
                   promises=[(p, db.get(Contact, p.contact_id)) for p in promises[:5]],
                   oldest=[(d, (today - d.oldest_unpaid).days) for d in oldest],
                   reorders=growth.reorder_due(db, b, now)[:5])
    return render(request, "dashboard.html", v, tab="home", **ctx)


# ---------------- customers ----------------

def _balances(db: Session, b_id: int) -> dict[int, int]:
    return dict(db.execute(select(LedgerEntry.contact_id, func.sum(LedgerEntry.amount_paise))
                           .where(LedgerEntry.business_id == b_id).group_by(LedgerEntry.contact_id)).all())


@router.get("/customers")
def customers(request: Request, q: str = "", v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    stmt = select(Contact).where(Contact.business_id == v.business.id)
    if q.strip():
        stmt = stmt.where(Contact.name.ilike(f"%{q.strip()[:60]}%"))
    rows = db.scalars(stmt.limit(500)).all()
    bal = _balances(db, v.business.id)
    rows = sorted(rows, key=lambda c: (-(bal.get(c.id) or 0), c.name.lower()))
    return render(request, "customers.html", v, tab="customers", rows=[(c, bal.get(c.id) or 0) for c in rows], q=q)


@router.get("/payments")
def payments(request: Request, q: str = "", v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    """Get payment (Home tile): who owes you, most first, one tap to that customer's Received payment box. A search
    looks through every customer (an advance or a first payment from someone who owes nothing yet)."""
    q = q.strip()[:60]
    bal = _balances(db, v.business.id)
    stmt = select(Contact).where(Contact.business_id == v.business.id, Contact.name != credit.CASH_SALE)
    if q:
        rows = db.scalars(stmt.where(Contact.name.ilike(f"%{q}%")).limit(200)).all()
    else:
        owing = [cid for cid, b in bal.items() if (b or 0) > 0]
        rows = db.scalars(stmt.where(Contact.id.in_(owing))).all() if owing else []
    rows = sorted(rows, key=lambda c: (-(bal.get(c.id) or 0), c.name.lower()))
    return render(request, "payments.html", v, tab="home", rows=[(c, bal.get(c.id) or 0) for c in rows], q=q,
                  total=sum(b for b in bal.values() if (b or 0) > 0))


@router.get("/customers/find")
def customers_find(q: str = "", v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    """Customer search for the bill / quotation customer box (owner + staff): the best 8 by name or number, so the
    form never carries the whole customer list. The shared walk-in contact is left out (it has its own button)."""
    q = " ".join(q.split())[:60]
    if not q:
        return {"items": []}
    like = "%" + q.replace("\\", "").replace("%", "").replace("_", " ") + "%"
    digits = "".join(ch for ch in q if ch.isdigit())
    cond = Contact.name.ilike(like)
    if len(digits) >= 4:
        cond = or_(cond, Contact.wa_id.like(f"%{digits}%"))
    rows = db.scalars(select(Contact).where(Contact.business_id == v.business.id, Contact.name != credit.CASH_SALE,
                                            cond).limit(40)).all()
    low = q.lower()
    rows = sorted(rows, key=lambda c: (not c.name.lower().startswith(low), c.name.lower()))[:8]
    bal = _balances(db, v.business.id)
    return {"items": [{"id": c.id, "name": c.name, "cust": True,
                       "show": " · ".join(x for x in (c.company or "", ("+" + c.wa_id[-10:]) if c.wa_id else "",
                                                       v.t("cp_owes", amt=format_inr(bal[c.id]))
                                                       if (bal.get(c.id) or 0) > 0 else "") if x)}
                      for c in rows]}


@router.get("/customers/new")
def customer_new(request: Request, name: str = "", v: Viewer = Depends(shop_viewer)):
    from app.engines.gst import STATES

    return render(request, "customer_new.html", v, tab="customers", states=STATES, nm=name.strip()[:120])


@router.post("/customers/new")
def customer_create(request: Request, name: str = Form(...), phone: str = Form(""), agreed: str = Form(""),
                    company: str = Form(""), gstin: str = Form(""), address: str = Form(""), state: str = Form(""),
                    email: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                    now: datetime = Depends(get_now)):
    from app.engines import gst

    name = name.strip()
    again = {"nm": name, "phone": phone, "company": company, "gstin": gstin, "address": address, "state": state,
             "email": email, "states": gst.STATES}

    def refused(field: str, msg: str):
        return render(request, "customer_new.html", v, tab="customers", error=msg, error_field=field, **again)

    if not name or any(ch.isdigit() for ch in name):
        return refused("name", v.t("name_bad"))
    g = gst.clean_gstin(gstin) if gstin.strip() else None
    if gstin.strip() and g is None:
        return refused("gstin", gstin_error(v, gstin))
    wa_id = None
    if phone.strip():
        wa_id = credit.normalize_phone(phone)
        if not wa_id:
            return refused("phone", v.t("bad_phone"))
        if db.scalar(select(Contact.id).where(Contact.business_id == v.business.id, Contact.wa_id == wa_id)):
            return refused("phone", v.t("phone_taken_web"))
    c = credit.create_contact(db, v.business, name, wa_id, "owner_attested" if (wa_id and agreed) else None)
    c.company, c.gstin, c.email = company.strip()[:120] or None, g, email.strip()[:254] or None
    c.address = " ".join(address.split())[:300] or None
    c.state_code = g[:2] if g else (state if state in gst.STATES else None)
    if c.opted_in_at:
        c.opted_in_at = now
    audit(db, v, "customer_add", c.name, now)
    db.commit()
    raise back(f"/app/customers/{c.id}", v.t("saved"))


@router.get("/customers/{contact_id:int}")
def customer(request: Request, contact_id: int, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session),
             now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    last = credit.undoable(db, v.business, now, contact=c) if v.is_owner else None
    entries = db.scalars(select(LedgerEntry).where(LedgerEntry.business_id == v.business.id,
                                                   LedgerEntry.contact_id == c.id)
                         .order_by(LedgerEntry.id.desc()).limit(60)).all()
    from app.engines.gst import STATES

    return render(request, "customer.html", v, tab="customers", c=c, states=STATES, balance=credit.balance(db, c),
                  entries=entries, undo_entry=last, to_ist=to_ist, pay=request.query_params.get("pay") == "1",
                  from_pay=request.query_params.get("from") == "payments")


@router.post("/customers/{contact_id}/entry")
def customer_entry(contact_id: int, kind: str = Form(...), amount: str = Form(...), note: str = Form(""),
                   via: str = Form("cash"), came_from: str = Form("", alias="from"), v: Viewer = Depends(shop_post),
                   db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    paise = parse_amount(amount)
    keep = "&from=payments" if came_from == "payments" else ""  # opened from Get payment: Back goes back there
    if kind not in ("credit", "payment") or not paise:
        raise fail(f"/app/customers/{c.id}", v.t("bad_amount"))
    via = via if via in bills.PAY_MODES else "cash"
    text = note.strip()[:200] or (via.upper() if kind == "payment" and via != "cash" else None)
    credit.add_entry(db, v.business, c, kind, paise, text, at=now, actor=v.actor,
                     via=bills.books_via(via) if kind == "payment" else "cash")
    audit(db, v, f"ledger_{kind}", f"{c.name} {format_inr(paise)}", now)
    db.commit()
    bal = credit.balance(db, c)
    raise back(f"/app/customers/{c.id}?added=1{keep}", v.t("entry_added", bal=format_inr(bal)) if bal >= 0 else
               v.t("entry_added_advance", amt=format_inr(-bal)))


@router.post("/customers/{contact_id}/remind")
def customer_remind(contact_id: int, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                    now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    c = _contact(db, v, contact_id)
    res = send_payment_reminder(db, Outbox(db, wa, now), v.business, c, now)
    audit(db, v, "remind", f"{c.name}: {res}", now)
    db.commit()
    msg = {"sent": v.t("reminder_sent"), "scheduled": v.t("reminder_scheduled")}.get(res) or _why(res, c, v)
    raise back(f"/app/customers/{c.id}", msg, "ok" if res in ("sent", "scheduled") else "error")


def _bill_not_sent(status: str, c, v: Viewer) -> str:
    """Why a saved bill didn't go on WhatsApp, said on the bill page. Nothing for a walk-in (cash sale) bill: there is
    nobody to send to. No number: the Share button on the bill page is the way ("on this page" would be wrong here)."""
    if c.name == credit.CASH_SALE:
        return ""
    if not c.wa_id:
        return " " + v.t("bill_no_number", name=(c.name or "?").split()[0])
    return " " + _why(status, c, v)


WEB_REASONS = {"no_upi": "web_no_upi", "no_number": "web_no_number", "limit_reached": "web_limit_reached"}


def _why(reason: str, c, v: Viewer) -> str:
    """Why nothing went to the customer. The WhatsApp texts name bot commands (*upi ...*, *add ...*, *buy 100*):
    on the web the owner is pointed at the page that fixes it instead."""
    key = WEB_REASONS.get(reason)
    return v.t(key, name=(c.name or "?").split()[0]) if key else reason_text(reason, c, v.lang)


@router.post("/customers/{contact_id}/reorder")
def customer_reorder(contact_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                     now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    """'Your usual order?' to a regular customer (marketing message: 1 promotional message from the plan)."""
    c = _contact(db, v, contact_id)
    res = growth_bot.send_reorder(db, Outbox(db, wa, now), v.business, c, now)
    audit(db, v, "reorder", f"{c.name}: {res}", now)
    db.commit()
    if res == "sent":
        raise back("/app", v.t("reorder_sent", name=c.name))
    from app.i18n import tr

    _, limit = plans.usage(db, v.business, "broadcast", now)
    raise fail("/app", tr(res, v.lang, name=c.name.split()[0], limit=limit))


@router.post("/customers/{contact_id}/phone")
def customer_phone(contact_id: int, phone: str = Form(...), agreed: str = Form(""), v: Viewer = Depends(shop_post),
                   db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    wa_id = credit.normalize_phone(phone)
    if not wa_id:
        raise fail(f"/app/customers/{c.id}", v.t("bad_phone"))
    other = db.scalar(select(Contact).where(Contact.business_id == v.business.id, Contact.wa_id == wa_id,
                                            Contact.id != c.id))
    if other:
        raise back(f"/app/customers/{other.id}", v.t("saved"))
    c.wa_id = wa_id
    if agreed and not c.opted_out_at:
        c.opted_in_at, c.opt_in_source = now, "owner_attested"
    audit(db, v, "customer_phone", c.name, now)
    db.commit()
    raise back(f"/app/customers/{c.id}", v.t("saved"))


@router.post("/customers/{contact_id}/undo")
def customer_undo(contact_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                  now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    entry = credit.undo_last(db, v.business, now, contact=c)
    if entry is not None:
        audit(db, v, "undo", f"{c.name} #{entry.id}", now)
    db.commit()
    raise back(f"/app/customers/{c.id}", v.t("undone") if entry else v.t("nothing_to_undo"), "ok" if entry else "info")


@router.post("/undo")
def undo(v: Viewer = Depends(owner_post), db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    entry = credit.undo_last(db, v.business, now)
    if entry is not None:
        audit(db, v, "undo", str(entry.id), now)
    db.commit()
    raise back("/app/customers", v.t("undone") if entry else v.t("nothing_to_undo"), "ok" if entry else "info")


# ---------------- bills ----------------

BILLS_SHOWN = 200


@router.get("/bills")
def bill_list(request: Request, q: str = "", status: str = "", month: str = "", period: str = "", frm: str = "",
              to: str = "", item: str = "", amin: str = "", amax: str = "", sort: str = "",
              v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Past sales bills, inside the Sales bill screen (founder 2026-12-18): a New bill | Past bills switch on top,
    then filters to find the right bill: bill no. / customer / phone, a period (today, this week, a month, this FY...)
    or From-To dates, On credit | Paid | Cancelled, an item on the bill, amount from-to, sort. "On credit" = not fully
    paid when the bill was made (later payments go to the customer's account, not to one bill)."""
    from app.web import pastbills as pb

    b = v.business
    today = to_ist(now).date()
    per = pb.period(today, period, frm, to, month)
    where = [Bill.business_id == b.id, Bill.created_at >= datetime.combine(per.start, time(0), IST),
             Bill.created_at < datetime.combine(per.end + timedelta(days=1), time(0), IST)]
    contacts = {c.id: c for c in db.scalars(select(Contact).where(Contact.business_id == b.id))}
    names = {cid: c.name for cid, c in contacts.items()}
    q = q.strip()[:60]
    if q:
        ql = q.lower().lstrip("#")
        digits = "".join(ch for ch in ql if ch.isdigit())
        ids = [cid for cid, c in contacts.items() if ql in (c.name or "").lower()
               or (len(digits) >= 4 and digits == ql.replace(" ", "") and digits in (c.wa_id or ""))]
        conds = [Bill.contact_id.in_(ids)] if ids else []
        conds.append(Bill.invoice_no.ilike(f"%{ql}%"))
        if ql.isdigit():
            conds.append(Bill.number == int(ql))
        where.append(or_(*conds))
    rows = db.scalars(select(Bill).where(*where).order_by(Bill.created_at.desc(), Bill.id.desc())).all()

    def state(x: Bill) -> str:
        return "paid" if x.paid else ("part" if (x.paid_now_paise or 0) > 0 else "unpaid")

    status = status if status in ("paid", "unpaid", "cancelled") else ""
    if status == "cancelled":
        rows = [x for x in rows if x.cancelled_at]
    elif status:
        rows = [x for x in rows if not x.cancelled_at and (state(x) == "paid") == (status == "paid")]
    lo, hi, ws = pb.amount(amin), pb.amount(amax), pb.words(item)
    rows = [x for x in rows if pb.in_amount(x.total_paise, lo, hi) and pb.has_item(x.items, ws)]
    sort = pb.sort_key(sort)
    if sort == "old":
        rows = rows[::-1]
    elif sort in ("big", "small"):
        rows = sorted(rows, key=lambda x: x.total_paise, reverse=sort == "big")
    live = [x for x in rows if not x.cancelled_at]
    return render(request, "bills.html", v, tab="bills", rows=rows[:BILLS_SHOWN], names=names, to_ist=to_ist,
                  q=q, status=status, per=per, months=pb.months(today), periods=pb.PERIODS,
                  item=item.strip()[:60], amin=amin.strip()[:12], amax=amax.strip()[:12], sort=sort,
                  more_on=pb.filters_on(lo, hi, ws, sort, per.key == "custom"),
                  total=sum(x.total_paise for x in live), count=len(live), state=state,
                  more=len(rows) > BILLS_SHOWN)


def _bill_form(request, v, db, **kw):
    from app.engines import gst as gst_engine
    from app.engines.gst import STATES

    # only the picked customer is loaded: the search box asks /app/customers/find as the name is typed
    sel = kw.get("selected")
    picked = None
    if isinstance(sel, int) or (isinstance(sel, str) and sel.isdigit()):
        picked = db.scalar(select(Contact).where(Contact.business_id == v.business.id, Contact.id == int(sel)))
    from app.engines import pricing, stock
    from app.web import lines

    # only the items on the lines are loaded: the rest of the item list comes from /app/items/find as it is typed
    used = lines.on_lines(db, v.business, kw.get("rows") or [])
    taxed = gst_engine.charges_gst(v.business)
    incl = kw.get("incl") if "incl" in kw else bool(v.business.prices_incl_gst)
    if taxed and not incl:  # a GST bill's rates are typed with GST (founder: "make the rates simple"): rows from a
        if kw.get("bill_disc"):
            kw["bill_disc"] = lines.bill_disc_incl(kw.get("rows") or [], used, kw["bill_disc"])
        kw["rows"] = lines.to_incl(kw.get("rows") or [], used)  # draft, a quotation or an older bill come before GST
    incl = incl or taxed
    kw["incl"] = incl
    kw["rows"] = lines.rows_view(kw.get("rows") or [], used, taxed=taxed, incl=bool(incl) and taxed, t=v.t,
                                 names=stock.item_names(db, v.business) if kw.get("rows") else [])
    kw["totals"] = lines.bill_totals(kw["rows"], taxed=taxed, incl=bool(incl) and taxed, round_rupee=True)
    kw["intra"] = True
    from app.web.catalog import photo_urls

    lots = stock.lots_for_sale(db, v.business, used)
    photos = photo_urls(db, v.business, used)
    by_id = {it.id: it.name.lower() for it in used}
    lot_opts = {by_id[i]: lines.lot_options(ls, v.t) for i, ls in lots.items()}
    from app.engines import units

    convs = lines.unit_data(used, units.usual(db, v.business, used))
    sold = pricing.last_sale_prices(db, v.business)
    from types import SimpleNamespace

    pricer = SimpleNamespace(sold=sold, costs=pricing.last_costs(db, v.business, [it.id for it in used]))
    kw.setdefault("gst_scheme", gst_engine.scheme_of(v.business))
    at = kw.pop("now", None) or utcnow()
    first_day = bills.earliest_bill_date(at, v.business)
    kw["form_key"] = kw.get("form_key") or secrets.token_urlsafe(16)  # kept when the form comes back with an error
    return render(request, "bill_new.html", v, tab="more", picked=picked, states=STATES,
                  item_list=lines.item_data(used, pricer, lots, v.t, photos, convs),
                  conv_of={by_id[i]: c for i, c in convs.items()},
                  lot_opts=lot_opts, photo_of={by_id[i]: u for i, u in photos.items()},
                  snap_on=shop_ai(v.business), earliest=first_day.isoformat(),
                  earliest_shown=first_day.strftime("%d %b %Y"), today=to_ist(at).date().isoformat(), taxed=taxed,
                  **kw)


@router.get("/bills/new")
def bill_new(request: Request, contact: int | None = None, v: Viewer = Depends(shop_viewer),
             db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    return _bill_form(request, v, db, selected=contact, now=now)


@router.post("/bills/new")
async def bill_create(request: Request, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                      now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    from app.engines import stock
    from app.web import billform, lines

    form = lines.merge_disc(await request.form(), bill_photo.MAX_LINES)
    from app.engines import gst as gst_engine

    form_key = _form_key(form)
    made = _made_from(db, v, form_key)
    if made is not None:  # this form was sent before (Back + Make bill again, a retried request): no second bill
        raise back(f"/app/bills/{made.id}?made=1", v.t("bill_already_made", n=made.invoice_no or f"#{made.number}"))
    if form.get("want_gst") and not gst_engine.charges_gst(v.business):  # GST bill picked, shop has no GSTIN yet
        if not v.is_owner:
            return _bill_form(request, v, db, now=now, error=v.t("kind_staff"), **_refill(form))
        return _gst_on(request, v, db, now, form)
    data, ask = lines.apply_matches(form, stock.item_names(db, v.business), bill_photo.MAX_LINES)
    if ask:  # a line looks like an item the shop already has: the owner says same or new before the bill is made
        return _bill_form(request, v, db, now=now, error=v.t("match_ask"), **_refill(form))
    p = billform.parse(data, db, v.business)
    if p.error:
        return _bill_form(request, v, db, now=now, error=v.t(p.error), **_refill(form))
    form = data
    contact_id, new_name = str(form.get("contact_id", "")), str(form.get("new_name", "")).strip()
    walkin = contact_id == "walkin"
    if walkin:
        if (str(form.get("pay", "")) or ("cash" if form.get("paid") else "credit")) not in bills.PAY_MODES:
            return _bill_form(request, v, db, now=now, error=v.t("walkin_pays"), **_refill(form))
        c = credit.cash_sale_contact(db, v.business)
    elif contact_id.isdigit():
        c = _contact(db, v, int(contact_id))
    elif new_name and not any(ch.isdigit() for ch in new_name):
        c, same = credit.contact_for_typed_name(db, v.business, new_name)
        if same > 1:  # several customers already have this name: the owner picks the right one
            return _bill_form(request, v, db, now=now, error=v.t("cp_many_same", name=new_name),
                              error_field="contact_id", **_refill(form))
        c = c or credit.create_contact(db, v.business, new_name)
    else:
        return _bill_form(request, v, db, now=now, error=v.t("bill_pick_customer"), error_field="contact_id",
                          **_refill(form))
    if walkin:  # details typed for one walk-in buyer stay on that bill, not on the shared contact
        buyer = {k: p.buyer.get(k) for k in ("company", "gstin", "address", "state_code", "email")}
    else:
        for key in ("company", "gstin", "address", "state_code", "email"):  # remember the customer's details
            if p.buyer.get(key):
                setattr(c, key, p.buyer[key])
        buyer = {k: getattr(c, k) for k in ("company", "gstin", "address", "state_code", "email")}
    from app.engines import gst

    total = gst.compute(p.lines, p.bill_discount, taxed=gst.charges_gst(v.business),
                        round_rupee=True if gst.numbered_doc(v.business) else None).total
    problem = gst.invoice_problem(v.business, p.lines, buyer, total)
    day, at = to_ist(now).date(), now
    raw_day = str(form.get("bill_date", "")).strip()
    if raw_day:
        try:
            day = date.fromisoformat(raw_day)
        except ValueError:
            problem = problem or "bad_bill_date"
        else:
            problem = problem or bills.date_problem(day, now, v.business)
            at = bills.bill_time(day, now)
    mode = str(form.get("pay", "")) or ("cash" if form.get("paid") else "credit")
    paid, paid_now = False, 0
    if mode in bills.PAY_MODES:
        raw_amt = str(form.get("paid_amount", "")).strip()
        amt = parse_amount(raw_amt) if raw_amt else total
        if amt is None:
            problem = problem or "bad_amount"
        elif amt >= total:
            paid = True
        else:
            paid_now = amt
    if problem:
        db.rollback()
        field = {"bad_bill_date": "bill_date", "year_closed_date": "bill_date",
                 "bad_amount": "paid_amount"}.get(problem, "")
        return _bill_form(request, v, db, now=now, error=v.t(problem), error_field=field, **_refill(form))
    bill = bills.create_invoice(db, v.business, c, p.lines, paid, at=at, bill_discount=p.bill_discount, buyer=buyer,
                                via=mode if mode in bills.PAY_MODES else "cash", paid_now=paid_now)
    if form_key:
        bill.form_key = form_key
        try:
            db.flush()  # the same form sent twice at the same moment: the second one waits here, then is refused
        except IntegrityError:
            db.rollback()
            made = _made_from(db, v, form_key)
            if made is not None:
                raise back(f"/app/bills/{made.id}?made=1",
                           v.t("bill_already_made", n=made.invoice_no or f"#{made.number}")) from None
            raise
    label = bill.invoice_no or f"#{bill.number}"
    msg = v.t("bill_made", n=label, total=format_inr(bill.total_paise))
    msg += _old_month_note(v, bill, now)
    msg += _quote_billed(db, v, form, bill, now)
    short = [m.name for m in stock.effect(db, v.business, bill.items, bill_id=bill.id)[0] if m.on_hand < 0]
    if short:  # sold more than the books have: a purchase or opening stock is missing
        msg += " " + v.t("stock_below_zero", names=", ".join(short))
    if form.get("send"):
        pdf = partial(bills.render_pdf, v.business, c, bill, now)  # made only if it really goes to the customer
        ob = Outbox(db, wa, now)
        fname = f"{(bill.invoice_no or f'Bill-{bill.number}').replace('/', '-')}.pdf"
        status, notice = sending.send_bill(db, ob, v.business, c, bill, pdf, fname, now)
        if status == "sent":
            msg += v.t("bill_sent_web")
            usage_notice(db, ob, v.business, notice, now)
        else:
            msg += _bill_not_sent(status, c, v)
    audit(db, v, "bill", f"{label} {c.name} {format_inr(bill.total_paise)}", now)
    db.commit()
    style = "&style=simple" if form.get("print_style") == "simple" else ""  # Simple bill picked on the form
    raise back(f"/app/bills/{bill.id}?made=1{style}", msg)  # the bill, with Next bill / Share / customer buttons


@router.post("/bills/gst-on")
async def bill_gst_on(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                      now: datetime = Depends(get_now)):
    """GST bill picked on New bill by a shop without a GSTIN: save the GSTIN (regular dealer, state from the
    GSTIN, as Settings does) and give the form back as a tax invoice with everything typed kept."""
    from app.web import lines

    return _gst_on(request, v, db, now, lines.merge_disc(await request.form(), bill_photo.MAX_LINES))


def _gst_on(request, v, db, now, form):
    from app.engines import gst

    raw = str(form.get("shop_gstin", "")).strip() or (v.business.gstin or "")  # already in Settings: use it
    g = gst.clean_gstin(raw) if raw else None
    again = _refill(form) | {"want_gst": True, "shop_gstin": raw}
    if gst.scheme_of(v.business) == "composition":
        return _bill_form(request, v, db, now=now, error=v.t("kind_composition"), **again)
    if g is None:
        err = gstin_error(v, raw) if raw else v.t("kind_need_gstin")
        return _bill_form(request, v, db, now=now, error=err, **again)
    b = v.business
    b.gstin, b.gst_scheme, b.state_code = g, "regular", g[:2]
    legal = str(form.get("shop_legal", "")).strip()[:120]
    if legal:
        b.legal_name = legal
    audit(db, v, "gst_on", g, now)
    db.commit()
    return _bill_form(request, v, db, now=now, notes=[v.t("gst_switched")], **_refill(form))


def _quote_billed(db: Session, v: Viewer, form, bill: Bill, now: datetime) -> str:
    """A bill made from a quotation (Make bill on the quotation page): the quotation is marked as billed."""
    from app.engines import quotes
    from app.models import Quote

    raw = str(form.get("from_quote", ""))
    q = db.get(Quote, int(raw)) if raw.isdigit() else None
    if q is None or q.business_id != v.business.id or q.status != "open":
        return ""
    quotes.mark_billed(db, v.business, q, bill, now)
    return " " + v.t("qt_billed_note", n=q.number)


def _old_month_note(v: Viewer, bill: Bill, now: datetime) -> str:
    """A GST bill entered late, dated in an earlier month: that month's return may already be filed."""
    day = to_ist(bill.created_at).date()
    if not bill.invoice_no or not bills.past_month(day, now):
        return ""
    return v.t("bill_old_month", month=day.strftime("%b %Y"))


def _form_key(form) -> str:
    key = str(form.get("form_key", "")).strip()
    return key if re.fullmatch(r"[A-Za-z0-9_-]{8,32}", key) else ""


def _made_from(db: Session, v: Viewer, form_key: str) -> Bill | None:
    if not form_key:
        return None
    return db.scalar(select(Bill).where(Bill.business_id == v.business.id, Bill.form_key == form_key))


def _refill(form) -> dict:
    """Give the owner back what they typed after an error."""
    from app.ai.bill_photo import MAX_LINES

    rows = [{k: str(form.get(f"{k}{i}", "")) for k in ("item", "hsn", "qty", "unit", "rate", "disc", "gst", "batch",
                                                     "sunit")}
            for i in range(MAX_LINES)]
    rows = [{"name": r["item"], **r} | ({"choice": str(form.get(f"match{i}", ""))} if f"match{i}" in form else {})
            for i, r in enumerate(rows) if r["item"]]
    buyer = {k: str(form.get(f"b_{k}", "")) for k in ("company", "gstin", "address", "state", "email")}
    sel = str(form.get("contact_id", ""))
    return {"rows": rows, "buyer": buyer, "new_name": str(form.get("new_name", "")),
            "selected": int(sel) if sel.isdigit() else (sel or None),
            "bill_disc": str(form.get("bill_disc", "")), "paid": bool(form.get("paid")),
            "pay": str(form.get("pay", "")), "paid_amount": str(form.get("paid_amount", "")),
            "bill_date": str(form.get("bill_date", "")), "incl": bool(form.get("incl")),
            "form_key": _form_key(form),
            "print_style": str(form.get("print_style", "")), "want_gst": bool(form.get("want_gst")),
            "from_quote": int(fq) if (fq := str(form.get("from_quote", ""))).isdigit() else None}


def get_bill_ai(v: Viewer = Depends(viewer)):
    """None unless the server has AI and this shop switched it on (Settings). Overridden in tests."""
    return shop_ai_client(v)


def _rupees(paise: int) -> str:
    return f"{paise // 100}" if paise % 100 == 0 else f"{paise // 100}.{paise % 100:02d}"


@router.get("/bills/photo")
def bill_photo_form(request: Request, v: Viewer = Depends(shop_viewer), ai=Depends(get_bill_ai),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    return _doc_page(request, v, db, now, ai, tab="more", action="/app/bills/photo", bill_type="sales")


async def read_document(upload: UploadFile | list[UploadFile] | None, v: Viewer, db: Session, now: datetime, ai,
                        back_to: str, want_card: bool = False, purchase: bool = False, source: str = ""):
    """Upload(s) -> Draft, or raise back(...) with the reason. Several photos = pages of one bill. Digital files
    (Excel, CSV, Word, text PDF) are read by our own code for free; only photos/scans use the AI, one unit of the
    plan's monthly bill-reading allowance. source "video": the pictures are frames the browser took from a video or
    the live camera (one scene: a bill or the goods themselves), read by the AI with the shop's item names."""
    uploads = [u for u in (upload if isinstance(upload, list) else [upload]) if u is not None and u.filename]
    files = [(await u.read(bill_photo.MAX_BYTES + 1), u.filename) for u in uploads[:bill_photo.MAX_PAGES]]
    content = bill_photo.prepare_pages(files) if files else None
    if content is None:
        raise fail(back_to, v.t("bad_bill_photo"))
    b = v.business
    if content.kind == "image" and not want_card:
        content.source = "video" if source == "video" else ""
        if content.source == "video" or not purchase:  # sales bills / goods: the AI writes the shop's own names
            content.hints = item_names(db, b)
    d, how = bill_photo.read(content, b.name or "", b.gstin or "", b.owner_wa_id or "", ai,
                             lambda: plans.consume(db, b, "doc_ai", now)[0], plans.meter_for(db, b, now),
                             want_card=want_card, layout_for=purchases.layout_for(db, b), purchase=purchase)
    db.commit()  # keep the usage count and cost
    if how == "needs_ai":
        raise fail(back_to, v.t("doc_ai_off"))
    if how == "ai_limit":
        raise fail(back_to, v.t("doc_ai_limit", n=plans.usage(db, b, "doc_ai", now)[1]))
    if d is None or d.kind == "not_a_bill" or (d.kind != "card" and not d.items and not d.party):
        raise fail(back_to, v.t("photo_unreadable"))
    return d


def item_names(db: Session, business) -> list[str]:
    from app.models import Item

    return list(db.scalars(select(Item.name).where(Item.business_id == business.id, Item.active.is_(True))
                           .order_by(Item.name).limit(bill_photo.MAX_HINTS)))


def _doc_page(request: Request, v: Viewer, db: Session, now: datetime, ai, **ctx):
    used, limit = plans.usage(db, v.business, "doc_ai", now)
    ctx.setdefault("ocr_on", ocr.available())
    return render(request, "bill_photo.html", v, ai_on=ai is not None, accept=bill_photo.ACCEPT,
                  ai_left=max(limit - used, 0), ai_limit=limit, **ctx)


def _buyer_form(d) -> dict:
    det = d.details
    return {"company": det["company"], "gstin": det["gstin"], "address": det["address"],
            "state": det["state_code"], "email": det["email"]}


@router.post("/bills/photo")
async def bill_photo_read(request: Request, photo: list[UploadFile] | None = File(None), bill_type: str = Form(""),
                          source: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                          now: datetime = Depends(get_now), ai=Depends(get_bill_ai)):
    """Read a photo/PDF/spreadsheet into the normal New bill form. Nothing is saved until the owner taps Make bill.
    Bill type: purchase = the purchase form (owner only); sales = the bill form even when the document looks like
    a supplier's (the owner is told); none (older pages) = what the document looks like."""
    if bill_type == "purchase":
        if not v.is_owner:
            raise fail("/app/bills/photo", v.t("pur_owner_only", name="?"))
        from app.web.purchases import read_purchase

        return await read_purchase(request, photo, v, db, now, ai, "/app/bills/photo", source)
    d = await read_document(photo, v, db, now, ai, "/app/bills/photo", source=source)
    if d.kind in ("purchase", "purchase_return") and bill_type != "sales":  # a supplier's document to this shop
        if not v.is_owner:
            raise fail("/app/bills/photo", v.t("pur_owner_only", name=d.party or "?"))
        from app.web.purchases import purchase_form_from_draft

        audit(db, v, "purchase_read", f"{d.kind}: {len(d.items)} lines read", now)
        db.commit()
        return purchase_form_from_draft(request, v, now, d, db)
    return sales_form_from_draft(request, v, db, now, d,
                                 v.t("draft_video") if source == "video" and d.kind != "goods" else "")


def sales_form_from_draft(request: Request, v: Viewer, db: Session, now: datetime, d, first_note: str = ""):
    """The New bill form filled from a document read as a sale (or a draft from the camera or from speech:
    first_note then says where it came from)."""
    if d.kind == "sales_return":
        raise fail("/app/bills/photo", v.t("doc_sales_return"))
    notes = [first_note or (v.t("draft_goods") if d.kind == "goods" else v.t("photo_read") if d.items
                            else v.t("doc_details_only"))]
    if d.kind in ("purchase", "purchase_return"):
        notes.append(v.t("bt_looks_purchase", name=d.party or "?"))
    if d.total_differs:
        notes.append(v.t("photo_total_diff", written=format_inr(d.written_paise), ours=format_inr(d.total_paise)))
    if d.skipped:
        notes.append(v.t("photo_skipped", n=d.skipped))
    selected, new_name = _match_customer(db, v, d)
    rows = draft_rows(d)
    notes += lines.draft_notes(*lines.fill_from_items(rows, _items(db, v)), v.t)
    audit(db, v, "bill_photo", f"{d.kind}: {len(rows)} lines read", now)
    db.commit()
    return _bill_form(request, v, db, selected=selected, new_name=new_name, rows=rows, paid=d.paid, notes=notes,
                      buyer=_buyer_form(d), now=now)


def draft_rows(d) -> list[dict]:
    """Form rows from a Draft; a line read without a price gets an empty rate (filled from the item list)."""
    return [{"name": i["name"], "qty": i["qty"], "rate": _rupees(i["price"]) if i["price"] else "", "hsn": i["hsn"],
             "unit": i["unit"], "disc": i["disc"], "gst": f"{i['gst_bp'] / 100:g}" if i["gst_bp"] else "",
             "code": i.get("code", ""), "vname": i.get("vname", "")} for i in d.items]


def _items(db: Session, v: Viewer) -> list:
    from app.models import Item

    return list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))))


def _match_customer(db: Session, v: Viewer, d) -> tuple[int | None, str]:
    """Existing customer by GSTIN, phone or name; else the name for a new one."""
    det = d.details
    for col, value in ((Contact.gstin, det["gstin"]), (Contact.wa_id, det["phone"])):
        if value:
            c = db.scalar(select(Contact).where(Contact.business_id == v.business.id, col == value))
            if c is not None:
                return c.id, ""
    name = d.party
    if name:
        res = credit.resolve_contact(db, v.business, name)
        if res.status == "found":
            return res.contact.id, ""
    return None, name


@router.get("/customers/scan")
def customer_scan_form(request: Request, v: Viewer = Depends(shop_viewer), ai=Depends(get_bill_ai),
                       db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    return _doc_page(request, v, db, now, ai, tab="customers", action="/app/customers/scan",
                     title_key="scan_card_title", help_key="scan_card_help", ocr_on=False)


@router.post("/customers/scan")
async def customer_scan(request: Request, photo: UploadFile | None = File(None), v: Viewer = Depends(shop_post),
                        db: Session = Depends(get_session), now: datetime = Depends(get_now),
                        ai=Depends(get_bill_ai)):
    """Visiting card / letterhead / any document -> the New customer form, filled in. Saved only on Save."""
    from app.engines.gst import STATES

    d = await read_document(photo, v, db, now, ai, "/app/customers/scan", want_card=True)
    det = d.details
    audit(db, v, "card_scan", d.kind, now)
    db.commit()
    return render(request, "customer_new.html", v, tab="customers", nm=det["name"] or det["company"],
                  phone=(det["phone"] or "")[2:], company=det["company"], gstin=det["gstin"], address=det["address"],
                  state=det["state_code"], email=det["email"], states=STATES, notes=[v.t("card_read")])


BILL_PHOTO_BYTES = 12 * 1024 * 1024


@router.get("/bills/{bill_id}.pdf")
def bill_pdf(bill_id: int, size: str | None = None, style: str | None = None, v: Viewer = Depends(shop_viewer),
             db: Session = Depends(get_session)):
    """The bill in any format: ?size=58|80|a5|a4&style=simple|gst (else the shop's default, bills.bill_format)."""
    bill = db.get(Bill, bill_id)
    if bill is None or bill.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    pdf = bills.render_pdf(v.business, db.get(Contact, bill.contact_id), bill, bill.created_at, size=size,
                           style=style)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="Bill-{bill.number}.pdf"'})


def _receipt_of(v, db, bill_id: int, w: str | None, style: str | None = None):
    bill = db.get(Bill, bill_id)
    if bill is None or bill.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    width = receipt.paper(w or v.business.receipt_width)
    style = bills.bill_format(v.business, bill, None, style)[1]
    return receipt.build(v.business, db.get(Contact, bill.contact_id), bill, width, style=style), width


@router.get("/bills/{bill_id}/receipt.bin")
def bill_receipt(bill_id: int, w: str | None = None, style: str | None = None, v: Viewer = Depends(shop_viewer),
                 db: Session = Depends(get_session)):
    """ESC/POS bytes for a Bluetooth thermal printer (app.js sends them by Web Bluetooth or the RawBT app)."""
    rows, width = _receipt_of(v, db, bill_id, w, style)
    return Response(receipt.escpos(rows, width), media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="receipt-{bill_id}.bin"'})


@router.get("/bills/{bill_id}/receipt.png")
def bill_receipt_png(bill_id: int, w: str | None = None, style: str | None = None,
                     v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    rows, width = _receipt_of(v, db, bill_id, w, style)
    return Response(receipt.preview(rows, width), media_type="image/png")


@router.get("/bills/{bill_id:int}")
def bill_view(request: Request, bill_id: int, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    return _bill_page(request, v, db, bill_id)


def _bill_page(request, v, db, bill_id, **kw):
    from app.engines import returns, stock

    bill = db.get(Bill, bill_id)
    if bill is None or bill.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    done = returns.returned_qty(db, bill)
    moved, untracked = stock.effect(db, v.business, bill.items, bill_id=bill.id)
    return render(request, "bill.html", v, tab="more", bill=bill, contact=db.get(Contact, bill.contact_id),
                  moved=moved, untracked=untracked, qty=gst_qty,
                  notes=returns.notes_of(db, bill), done=[gst_qty(q) for q in done], to_ist=to_ist,
                  label=returns.label(bill), cash_name=credit.CASH_SALE,
                  fmt=bills.bill_format(v.business, bill, style=request.query_params.get("style")),
                  made=request.query_params.get("made") == "1" and not bill.cancelled_at, **kw)


def _ret_err(v, code: str) -> str:
    from app.web.strings import W

    key = f"ret_err_{code}"
    return v.t(key if key in W else "ret_err_no_lines")


def gst_qty(q) -> str:
    from app.engines.gst import qty_text

    return qty_text(q)


def _bill_delete_effects(v: Viewer, db: Session, bill: Bill) -> list[str]:
    """What deleting (cancelling) the bill takes back, in the owner's words."""
    from app.engines import stock

    c = db.get(Contact, bill.contact_id)
    day = to_ist(bill.created_at).date()
    month = day.strftime("%b %Y")
    out = [v.t("del_bill_sale", amount=format_inr(bill.total_paise), month=month)]
    if bill.invoice_no:
        out.append(v.t("del_bill_gst", month=month))
    for m in stock.effect(db, v.business, bill.items, bill_id=bill.id)[0]:
        if m.qty:
            out.append(v.t("del_stock_back", name=m.name, qty=gst_qty(-m.qty), unit=m.unit))
    if bill.paid:
        out.append(v.t("del_bill_paid", amount=format_inr(bill.total_paise),
                       where=v.t("pay_" + (bill.paid_via or "cash"))))
    else:
        out.append(v.t("del_bill_owed", amount=format_inr(bill.total_paise), name=c.name))
        if bill.paid_now_paise:
            out.append(v.t("del_bill_advance", amount=format_inr(bill.paid_now_paise), name=c.name))
    out.append(v.t("del_books", day=day.strftime("%d %b %Y")))
    return out


@router.get("/bills/{bill_id}/delete")
def bill_delete(request: Request, bill_id: int, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    """Delete a bill made by mistake: first show what it takes back (sale, stock, customer's account, books, GST
    month), then the owner gives a reason and confirms. The bill is kept, marked cancelled (GST: the number stays
    used), so the audit trail shows what was deleted, when, by whom and why."""
    from app.engines import returns

    bill = _owned_bill(db, v, bill_id)
    label = returns.label(bill)
    blocked = None
    if bill.cancelled_at is not None:
        blocked = v.t("ret_err_already_cancelled")
    elif returns.notes_of(db, bill):
        blocked = v.t("ret_err_has_returns")
    return render(request, "delete_confirm.html", v, tab="more", title=v.t("del_bill_title", no=label),
                  effects=[] if blocked else _bill_delete_effects(v, db, bill), blocked=blocked,
                  action=f"/app/bills/{bill_id}/cancel", back_url=f"/app/bills/{bill_id}",
                  button=v.t("bill_cancel"))


@router.post("/bills/{bill_id}/cancel")
def bill_cancel(request: Request, bill_id: int, reason: str = Form(""), v: Viewer = Depends(owner_post),
                db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    from app.engines import returns

    bill = db.get(Bill, bill_id)
    if bill is None or bill.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    try:
        returns.cancel_bill(db, v.business, bill, v.actor, now, reason)
    except returns.ReturnError as e:
        db.rollback()
        return _bill_page(request, v, db, bill_id, error=_ret_err(v, e.code))
    c = db.get(Contact, bill.contact_id)
    audit(db, v, "bill_cancelled", f"{returns.label(bill)} {c.name} {format_inr(bill.total_paise)} dated "
          f"{to_ist(bill.created_at):%d %b %Y}" + (f": {bill.cancel_reason}" if bill.cancel_reason else ""), now)
    db.commit()
    raise back(f"/app/bills/{bill_id}", v.t("bill_cancelled", no=returns.label(bill)))


def _owned_bill(db, v, bill_id: int) -> Bill:
    bill = db.get(Bill, bill_id)
    if bill is None or bill.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    return bill


def _edit_rows(bill: Bill) -> tuple[list[dict], str, bool]:
    """A saved bill's lines back as the New bill form typed them: (rows, bill discount, rates incl. GST). A % discount
    comes back as a %, a GST-inclusive rate with GST, and each line's share of the bill discount is taken out of its
    own discount again (older bills kept no share: their whole discount stays on the line, the total is the same)."""
    from app.engines.returns import _taxed
    from app.money import line_total

    incl = any(it.get("mrp_paise") for it in bill.items)
    taxed = _taxed(bill)
    rows, bill_disc = [], 0
    for it in bill.items:
        share = int(it.get("bill_disc_paise") or 0)
        bill_disc += share
        rate = it["mrp_paise"] if incl and it.get("mrp_paise") else it["price_paise"]
        if it.get("disc_bp"):
            disc = f"{(Decimal(it['disc_bp']) / 100).normalize():f}%"
        else:
            off = (line_total(it["qty"], rate) - it["total_paise"] if incl and it.get("mrp_paise")
                   else it.get("discount_paise", 0)) - share
            disc = _rupees(off) if off > 0 else ""
        rows.append({"name": it["name"], "item": it["name"], "qty": str(it["qty"]), "rate": _rupees(rate),
                     "disc": disc, "gst": f"{it.get('gst_bp', 0) / 100:g}" if taxed else "",
                     "hsn": it.get("hsn") or "", "unit": it.get("unit") or "", "batch": str(it.get("batch_id") or ""),
                     "sunit": "alt" if it.get("per") else "base"})
    return rows, _rupees(bill_disc) if bill_disc else "", incl


def _edit_form(request, v, db, bill: Bill, now, **kw):
    from app.engines import returns

    c = db.get(Contact, bill.contact_id)
    buyer = dict(bill.buyer or {})
    buyer["state"] = buyer.get("state_code") or ""
    if "rows" not in kw:
        rows, bill_disc, incl = _edit_rows(bill)
        kw.update(rows=rows, bill_disc=bill_disc, incl=incl)
    kw.setdefault("buyer", buyer)
    kw["bill_date"] = kw.get("bill_date") or to_ist(bill.created_at).date().isoformat()
    return _bill_form(request, v, db, now=now, edit=bill, edit_contact=c, selected=bill.contact_id,
                      notes=[v.t("bill_editing", no=returns.label(bill))], **kw)


def _edit_blocked(v, db, bill: Bill) -> str | None:
    from app.engines import returns

    if bill.cancelled_at is not None:
        return v.t("bill_edit_cancelled")
    if returns.notes_of(db, bill):
        return v.t("bill_edit_has_returns")
    return None


@router.get("/bills/{bill_id}/edit")
def bill_edit(request: Request, bill_id: int, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
              now: datetime = Depends(get_now)):
    """The saved bill back in the bill form: remove a line, change a quantity or rate. Saving corrects the same bill
    (returns.edit_bill): same number and date, stock, credit book and books taken back and posted again."""
    bill = _owned_bill(db, v, bill_id)
    blocked = _edit_blocked(v, db, bill)
    if blocked:
        raise fail(f"/app/bills/{bill_id}", blocked)
    return _edit_form(request, v, db, bill, now)


@router.post("/bills/{bill_id}/edit")
async def bill_edit_save(request: Request, bill_id: int, v: Viewer = Depends(owner_post),
                         db: Session = Depends(get_session), now: datetime = Depends(get_now),
                         wa=Depends(get_wa_client)):
    from app.engines import gst, returns, stock
    from app.web import billform

    bill = _owned_bill(db, v, bill_id)
    blocked = _edit_blocked(v, db, bill)
    if blocked:
        raise fail(f"/app/bills/{bill_id}", blocked)
    form = lines.merge_disc(await request.form(), bill_photo.MAX_LINES)
    data, ask = lines.apply_matches(form, stock.item_names(db, v.business), bill_photo.MAX_LINES)
    if ask:
        return _edit_form(request, v, db, bill, now, error=v.t("match_ask"), **_edit_refill(form))
    p = billform.parse(data, db, v.business)
    if p.error:
        return _edit_form(request, v, db, bill, now, error=v.t(p.error), **_edit_refill(form))
    c = db.get(Contact, bill.contact_id)
    if c.name == credit.CASH_SALE:  # a walk-in buyer's details stay on this bill only
        buyer = {k: p.buyer.get(k) for k in ("company", "gstin", "address", "state_code", "email")}
    else:
        for key in ("company", "gstin", "address", "state_code", "email"):
            if p.buyer.get(key):
                setattr(c, key, p.buyer[key])
        buyer = {k: getattr(c, k) for k in ("company", "gstin", "address", "state_code", "email")}
    total = gst.compute(p.lines, p.bill_discount, taxed=returns._taxed(bill),
                        round_rupee=True if bill.invoice_no else None).total
    problem = gst.invoice_problem(v.business, p.lines, buyer, total) if returns._taxed(bill) else None
    new_at = None
    raw_day = str(form.get("bill_date", "")).strip()
    if raw_day and raw_day != to_ist(bill.created_at).date().isoformat():
        try:
            day = date.fromisoformat(raw_day)
        except ValueError:
            problem = problem or "bad_bill_date"
        else:
            problem = problem or bills.date_problem(day, now, v.business)
            if not problem and bill.fy and gst.fy_of(day) != bill.fy:
                problem = "ret_err_other_fy"
            new_at = bills.bill_time(day, now)
    if problem:
        db.rollback()
        return _edit_form(request, v, db, db.get(Bill, bill_id), now, error=v.t(problem), **_edit_refill(form))
    was = bill.total_paise
    try:
        was_day = to_ist(bill.created_at).date()
        returns.edit_bill(db, v.business, bill, p.lines, p.bill_discount, buyer, v.actor, now, new_at=new_at)
    except returns.ReturnError as e:
        db.rollback()
        return _bill_page(request, v, db, bill_id, error=_ret_err(v, e.code))
    label = returns.label(bill)
    msg = v.t("bill_edited", no=label, total=format_inr(bill.total_paise))
    if form.get("send"):
        pdf = partial(bills.render_pdf, v.business, c, bill, now)  # made only if it really goes to the customer
        ob = Outbox(db, wa, now)
        fname = f"{(bill.invoice_no or f'Bill-{bill.number}').replace('/', '-')}.pdf"
        status, notice = sending.send_bill(db, ob, v.business, c, bill, pdf, fname, now)
        if status == "sent":
            msg += v.t("bill_sent_web")
            usage_notice(db, ob, v.business, notice, now)
        else:
            msg += _bill_not_sent(status, c, v)
    moved = to_ist(bill.created_at).date() != was_day
    if moved:
        msg += _old_month_note(v, bill, now)
    audit(db, v, "bill_edited", f"{label} {c.name} {format_inr(was)} -> {format_inr(bill.total_paise)}"
          + (f" date {was_day:%d %b %Y} -> {to_ist(bill.created_at):%d %b %Y}" if moved else ""), now)
    db.commit()
    raise back(f"/app/bills/{bill_id}", msg)


def _edit_refill(form) -> dict:
    r = _refill(form)
    return {k: r[k] for k in ("rows", "buyer", "bill_disc", "incl", "bill_date")}


@router.post("/bills/{bill_id}/return")
async def bill_return(request: Request, bill_id: int, v: Viewer = Depends(owner_post),
                      db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    from app.engines import returns

    bill = db.get(Bill, bill_id)
    if bill is None or bill.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    form = await request.form()
    qtys = [returns.parse_qty(str(form.get(f"q{i}", ""))) for i in range(len(bill.items))]
    if any(q is None for q in qtys):
        return _bill_page(request, v, db, bill_id, error=v.t("ret_err_no_lines"))
    try:
        cn = returns.credit_note(db, v.business, bill, qtys, refund=bool(form.get("refund")), actor=v.actor,
                                 at=now, reason=str(form.get("reason", "")))
    except returns.ReturnError as e:
        db.rollback()
        return _bill_page(request, v, db, bill_id, error=_ret_err(v, e.code))
    audit(db, v, "credit_note", f"{cn.number} {format_inr(cn.total_paise)}", now)
    db.commit()
    raise back(f"/app/bills/{bill_id}", v.t("cn_made", no=cn.number, amount=format_inr(cn.total_paise)))


@router.get("/credit-notes/{cn_id}.pdf")
def credit_note_pdf(cn_id: int, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    from app.models import CreditNote

    cn = db.get(CreditNote, cn_id)
    if cn is None or cn.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    bill = db.get(Bill, cn.bill_id)
    pdf = bills.render_credit_note(v.business, db.get(Contact, cn.contact_id), bill, cn)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{cn.number.replace("/", "-")}.pdf"'})


# ---------------- GST returns data ----------------

def _month(month: str, now: datetime) -> str:
    from app.engines import gst_reports

    if month:
        try:
            gst_reports.month_range(month)
            return month
        except (ValueError, TypeError):
            pass
    return to_ist(now).strftime("%Y-%m")


@router.get("/gst")
def gst_page(request: Request, month: str = "", v: Viewer = Depends(owner_viewer),
             db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    from app.engines import gst_reports

    month = _month(month, now)
    rep = gst_reports.report(db, v.business, month)
    return render(request, "gst.html", v, tab="more", rep=rep, month=month)


@router.get("/gst/{month}.{ext}")
def gst_download(month: str, ext: str, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    from app.engines import gst_reports

    if ext not in ("xlsx", "json"):
        raise HTTPException(404, v.t("not_found"))
    month = _month(month, now)
    rep = gst_reports.report(db, v.business, month)
    audit(db, v, "gst_download", f"{month}.{ext}", now)
    db.commit()
    name = f"bizsaathi-gst-{month}.{ext}"
    if ext == "json":
        return Response(gst_reports.to_json(rep), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{name}"'})
    return Response(gst_reports.to_xlsx(rep),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------- stock ----------------

STOCK_SHOWN = 300  # rows on the stock page: 10,000 rows were 1.3 MB on a phone; search or a filter finds the rest
STOCK_FILTERS = ("all", "in", "low", "out", "neg")  # out = none left; neg = sold more than was entered (shown if any)


@router.get("/stock")
def stock_page(request: Request, q: str = "", show: str = "all", v: Viewer = Depends(owner_viewer),
               db: Session = Depends(get_session)):
    from app.engines import item_search, stock, units

    rows = stock.summary(db, v.business)
    total, low = sum(r.value_paise for r in rows), sum(1 for r in rows if r.low)
    show = show if show in STOCK_FILTERS else "all"
    test = {"all": lambda r: True, "in": lambda r: r.qty > 0, "low": lambda r: r.low, "out": lambda r: r.qty == 0,
            "neg": lambda r: r.qty < 0}
    counts = {f: sum(1 for r in rows if test[f](r)) for f in STOCK_FILTERS}
    picked = [r for r in rows if test[show](r)]
    q = q.strip()[:40]
    if q:  # best matches first, the same search as the bill forms (short forms, spellings)
        rank = {h.id: k for k, h in enumerate(item_search.find(db, v.business.id, q.lower(), limit=STOCK_SHOWN))}
        picked = sorted((r for r in picked if r.item.id in rank), key=lambda r: rank[r.item.id])
    return render(request, "stock.html", v, tab="more", rows=picked[:STOCK_SHOWN], total=total, low=low,
                  count=len(picked), q=q, show=show, filters=STOCK_FILTERS, counts=counts, neg=counts["neg"],
                  picked_value=sum(r.value_paise for r in picked), qty=gst_qty, conv=units.of)


@router.get("/stock.xlsx")
def stock_xlsx(v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    from app.engines import sheets, stock, units

    day = to_ist(now).date()
    rows = stock.summary(db, v.business)
    sh = sheets.Sheet("Stock", v.business.legal_name or v.business.name or "", sheets.period(None, day))
    sh.heading("Item", "HSN", "Unit", "Opening qty", "On hand", "Also in", "Average cost (Rs)", "Value (Rs)",
               "Reorder level", "Low")
    for r in rows:
        c = units.of(r.item)
        sh.row(r.item.name, r.item.hsn or "", r.item.unit or "", float(r.opening), float(r.qty),
               f"{gst_qty(r.qty * c.per)} {c.unit}" if c else "", sheets.rs(r.avg_paise), sheets.rs(r.value_paise),
               r.item.reorder_level or "", "yes" if r.low else "")
    sh.heading("Total", "", "", "", "", "", "", sheets.rs(sum(r.value_paise for r in rows)))
    audit(db, v, "report_download", "stock", now)
    db.commit()
    return Response(sh.bytes(), media_type=sheets.XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{sheets.filename("stock", day)}"'})


@router.get("/customers.xlsx")
def customers_xlsx(v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    """Customer dues (receivables) as an Excel sheet, biggest first."""
    from app.engines import sheets

    day = to_ist(now).date()
    bal = _balances(db, v.business.id)
    people = sorted(db.scalars(select(Contact).where(Contact.business_id == v.business.id)),
                    key=lambda c: (-(bal.get(c.id) or 0), c.name.lower()))
    sh = sheets.Sheet("Customer dues", v.business.legal_name or v.business.name or "", sheets.period(None, day))
    sh.heading("Customer", "Mobile", "Company", "GSTIN", "State", "Due to you (Rs)")
    for c in people:
        sh.row(c.name, c.wa_id or "", c.company or "", c.gstin or "", c.state_code or "", sheets.rs(bal.get(c.id)))
    sh.heading("Total due", "", "", "", "", sheets.rs(sum(x for x in bal.values() if x and x > 0)))
    audit(db, v, "report_download", "customers", now)
    db.commit()
    return Response(sh.bytes(), media_type=sheets.XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{sheets.filename("customers", day)}"'})


@router.get("/stock/{item_id:int}")
def stock_item(request: Request, item_id: int, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    from app.engines import stock
    from app.models import Item

    item = db.get(Item, item_id)
    if item is None or item.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    run, moves = stock.dec(item.opening_stock), []
    for m in stock.item_ledger(db, v.business, item):
        run += stock.dec(m.qty)
        moves.append((m, run))
    return render(request, "stock_item.html", v, tab="more", item=item, moves=moves, qty=gst_qty)


# ---------------- price list ----------------

@router.get("/pricelist")
def price_list(request: Request, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):

    code = pricelist.ensure_code(db, v.business)
    db.commit()
    return render(request, "pricelist.html", v, tab="more", code=code, link=pricelist.wa_link(code),
                  page=f"{get_settings().public_base_url}/shop/{code}")


@router.post("/pricelist")
def price_list_save(text: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                    now: datetime = Depends(get_now)):
    v.business.price_list = text.strip()[:3000] or None
    v.business.price_list_at = now
    audit(db, v, "pricelist_save", "", now)
    db.commit()
    raise back("/app/pricelist", v.t("saved"))


def confirm_page(request, v, db, now, title: str, action: str, back_to: str, only: set[int] | None = None):
    a = sending.broadcast_allowance(db, v.business, now, only)
    if a.reason:
        from app.i18n import tr

        raise fail(back_to, tr(a.reason, v.lang, limit=a.limit))
    cost = a.count * WA_PAISE["marketing"]
    return render(request, "confirm.html", v, tab="more", title=title, action=action, back_to=back_to,
                  question=v.t("confirm_send", count=a.count, left=a.left, cost=format_inr(cost).lstrip("₹")))


@router.get("/pricelist/send")
def price_list_send_confirm(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                            now: datetime = Depends(get_now)):
    if not v.business.price_list:
        raise back("/app/pricelist", v.t("pricelist_help", code=v.business.code or ""), "info")
    return confirm_page(request, v, db, now, v.t("pricelist"), "/app/pricelist/send", "/app/pricelist")


@router.post("/pricelist/send")
def price_list_send(v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                    now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    b = v.business
    if not b.price_list:
        raise back("/app/pricelist")
    flat = " · ".join(line.strip() for line in b.price_list.splitlines() if line.strip())[:900]
    sent = sending.broadcast(db, Outbox(db, wa, now), b, now, "price_list", lambda c: [b.name or "", flat])
    audit(db, v, "pricelist_send", str(sent), now)
    db.commit()
    raise back("/app/pricelist", v.t("sent_count", count=sent))


# ---------------- leads ----------------

@router.get("/leads")
def lead_list(request: Request, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session),
              now: datetime = Depends(get_now)):
    rows = leads.open_leads(db, v.business)
    return render(request, "leads.html", v, tab="leads", rows=rows, now=now, to_ist=to_ist, cold=growth.is_cold,
                  tomorrow=(ist_today(now) + timedelta(days=1)).isoformat())


def _day(value: str, now: datetime) -> date:
    try:
        d = date.fromisoformat(value)
    except ValueError:
        d = ist_today(now) + timedelta(days=1)
    return max(d, ist_today(now))


@router.post("/leads")
def lead_add(name: str = Form(...), phone: str = Form(...), note: str = Form(""), follow: str = Form(""),
             v: Viewer = Depends(shop_post), db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    wa_id = credit.normalize_phone(phone)
    if not wa_id or not name.strip():
        raise fail("/app/leads", v.t("bad_phone"))
    lead = leads.by_phone(db, v.business, wa_id) or leads.add(db, v.business, name, wa_id, note,
                                                              _ten_am(_day(follow, now)))
    audit(db, v, "lead_add", lead.name, now)
    db.commit()
    raise back("/app/leads", v.t("saved"))


@router.post("/leads/{lead_id}/follow")
def lead_follow(lead_id: int, follow: str = Form(""), v: Viewer = Depends(shop_post),
                db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    lead = _lead(db, v, lead_id)
    leads.set_follow_up(db, v.business, lead, _ten_am(_day(follow, now)))
    db.commit()
    raise back("/app/leads", v.t("saved"))


@router.post("/leads/{lead_id}/close")
def lead_close(lead_id: int, status: str = Form(...), v: Viewer = Depends(shop_post),
               db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    lead = _lead(db, v, lead_id)
    if status not in ("won", "lost") or lead.status != "open":
        raise back("/app/leads")
    contact = leads.close(db, v.business, lead, status, now)
    audit(db, v, f"lead_{status}", lead.name, now)
    db.commit()
    raise back(f"/app/customers/{contact.id}" if contact else "/app/leads", v.t("saved"))


@router.post("/leads/bulk")
async def leads_bulk(request: Request, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                     now: datetime = Depends(get_now)):
    """The ticked enquiries at once: lost (not interested), won (each becomes a customer) or a follow-up day."""
    form = await request.form()
    action = str(form.get("action", ""))
    rows = [lead for lead in (db.get(Lead, i) for i in picked_ids(form))
            if lead is not None and lead.business_id == v.business.id and lead.status == "open"]
    if not rows:
        raise fail("/app/leads", v.t("sel_none"))
    if action in ("won", "lost"):
        for lead in rows:
            leads.close(db, v.business, lead, action, now)
            audit(db, v, f"lead_{action}", lead.name, now)
    elif action == "follow":
        when = _ten_am(_day(str(form.get("follow", "")), now))
        for lead in rows:
            leads.set_follow_up(db, v.business, lead, when)
    else:
        raise back("/app/leads")
    db.commit()
    raise back("/app/leads", v.t("bk_done", n=len(rows)))


# ---------------- more / plan / settings / staff / export ----------------

@router.get("/more")
def more(request: Request, v: Viewer = Depends(shop_viewer)):
    from app.bot import push

    vapid = get_settings().vapid_public_key if v.is_owner and push.enabled() else ""
    return render(request, "more.html", v, tab="more", vapid=vapid)


@router.get("/plan")
def plan_page(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
              now: datetime = Depends(get_now)):
    b = v.business
    usage = []
    kinds = [("reminder", "usage_reminders"), ("broadcast", "usage_broadcasts"), ("ai", "usage_ai"),
             ("doc_ai", "usage_doc_ai")]
    if gst_lookup.enabled():
        kinds.append(("gst_lookup", "usage_gst_lookup"))
    for kind, key in kinds:
        used, limit = plans.usage(db, b, kind, now)
        pct = min(100, round(used * 100 / limit, -1)) if limit else 0
        usage.append((v.t(key), used, limit, int(pct)))
    offers = [(p, billing.price_label(p, "monthly"), billing.price_label(p, "yearly")) for p in plans.PAID]
    packs = [(counter, units, format_inr(price)) for counter, (units, price) in plans.TOPUPS.items()]
    return render(request, "plan.html", v, tab="more", usage=usage, offers=offers, packs=packs,
                  until=plans.paid_through(b), access=plans.access(b, now), to_ist=to_ist)


@router.post("/plan/upgrade")
def plan_upgrade(plan: str = Form(...), period: str = Form(...), v: Viewer = Depends(owner_post),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    if plan not in plans.PAID or period not in billing.PERIODS:
        raise back("/app/plan")
    sub = billing.start_plan(db, v.business, plan, period, get_provider())
    audit(db, v, "upgrade", f"{plan} {period}", now)
    db.commit()
    return RedirectResponse(sub.url, status_code=303)


@router.post("/plan/topup")
def plan_topup(counter: str = Form(...), v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
               now: datetime = Depends(get_now)):
    if counter not in plans.TOPUPS:
        raise back("/app/plan")
    sub = billing.start_topup(db, v.business, get_provider(), counter)
    audit(db, v, "topup", counter, now)
    db.commit()
    return RedirectResponse(sub.url, status_code=303)


SETTINGS_TICKS = ("prices_incl_gst", "ai_on", "auto_remind", "thanks_on")


def _settings(request, v, typed: dict | None = None, **kw):
    """The Settings form. typed = what the owner sent when a Save was refused: shown again as typed (with the box
    at fault marked), so one wrong GSTIN doesn't wipe the other changes."""
    from app.engines.gst import STATES, scheme_of

    b = v.business
    cur = {"name": b.name or "", "city": b.city or "", "upi": b.upi_vpa or "", "language": b.language,
           "gst_scheme": scheme_of(b), "legal_name": b.legal_name or "", "gstin": b.gstin or "",
           "address": b.address or "", "state": b.state_code or "", "invoice_prefix": b.invoice_prefix or "",
           "bank_details": b.bank_details or "", "bill_size": b.bill_size or "", "bill_style": b.bill_style or "",
           "receipt_width": str(b.receipt_width or 58), "review_url": b.review_url or "",
           "prices_incl_gst": bool(b.prices_incl_gst), "ai_on": bool(b.ai_on), "auto_remind": bool(b.auto_remind),
           "thanks_on": bool(b.thanks_on)}
    if typed is not None:
        for key in cur:
            if key in SETTINGS_TICKS:
                if key != "ai_on" or typed.get("ai_shown"):
                    cur[key] = bool(typed.get(key))
            elif key in typed:
                cur[key] = str(typed[key])
    return render(request, "settings.html", v, tab="more", states=STATES, scheme=cur["gst_scheme"], cur=cur,
                  ai_server=get_settings().ai_enabled, **kw)


@router.get("/settings")
def settings_page(request: Request, v: Viewer = Depends(owner_viewer)):
    return _settings(request, v)


@router.post("/settings")
def settings_save(request: Request, name: str = Form(""), city: str = Form(""), upi: str = Form(""),
                  language: str = Form("en"), review_url: str = Form(""), auto_remind: str = Form(""),
                  thanks_on: str = Form(""), legal_name: str = Form(""), gstin: str = Form(""),
                  address: str = Form(""), state: str = Form(""), invoice_prefix: str = Form(""),
                  bank_details: str = Form(""), gst_scheme: str = Form(""), prices_incl_gst: str = Form(""),
                  ai_on: str = Form(""), ai_shown: str = Form(""), receipt_width: str = Form(""),
                  bill_size: str = Form(""), bill_style: str = Form(""), bill_shown: str = Form(""),
                  v: Viewer = Depends(owner_post),
                  db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    from app.engines import gst

    b = v.business
    upi, review_url = upi.strip(), review_url.strip()
    typed = dict(name=name, city=city, upi=upi, language=language, review_url=review_url, auto_remind=auto_remind,
                 thanks_on=thanks_on, legal_name=legal_name, gstin=gstin, address=address, state=state,
                 invoice_prefix=invoice_prefix, bank_details=bank_details, gst_scheme=gst_scheme,
                 prices_incl_gst=prices_incl_gst, ai_on=ai_on, ai_shown=ai_shown, receipt_width=receipt_width,
                 bill_size=bill_size, bill_style=bill_style)

    def refused(field: str, msg: str):
        return _settings(request, v, typed=typed, error=msg, error_field=field)

    if upi and not UPI_RX.match(upi):
        return refused("upi", v.t("upi_bad"))
    if review_url and not REVIEW_RX.match(review_url):
        return refused("review_url", v.t("review_bad"))
    scheme = gst_scheme if gst_scheme in gst.SCHEMES else ("regular" if gstin.strip() else "unregistered")
    g = gst.clean_gstin(gstin) if gstin.strip() else None
    if gstin.strip() and g is None:
        return refused("gstin", gstin_error(v, gstin))
    if g and scheme == "unregistered" and not b.gstin:  # a new GSTIN typed = registered (left on "Not registered")
        scheme = "regular"
    if scheme == "unregistered":
        g = None  # "Not registered" picked for a shop that had a GSTIN: it is taken off
    if scheme != "unregistered" and g is None:
        return refused("gstin", v.t("gstin_needed"))
    b.gst_scheme, b.gstin, b.legal_name = scheme, g, legal_name.strip()[:120] or None
    b.prices_incl_gst = bool(prices_incl_gst)
    if receipt_width:
        b.receipt_width = receipt.paper(receipt_width)
    if bill_shown:  # the bill format selects were on the page ("" = automatic)
        b.bill_size = bill_size if bill_size in bills.SIZES else None
        b.bill_style = bill_style if bill_style in bills.STYLES else None
    if ai_shown and bool(ai_on) != bool(b.ai_on):  # the switch is only on the page when the server has AI
        b.ai_on = bool(ai_on)
        audit(db, v, "ai_on" if b.ai_on else "ai_off", "", now)
    b.state_code = g[:2] if g else (state if state in gst.STATES else None)
    b.address = " ".join(address.split())[:300] or None
    b.invoice_prefix = re.sub(r"[^A-Z0-9]", "", invoice_prefix.upper())[:5] or None
    b.bank_details = " ".join(bank_details.split())[:200] or None
    b.review_url = review_url or None
    b.auto_remind, b.thanks_on = bool(auto_remind), bool(thanks_on and review_url)
    b.name = name.strip()[:120] or b.name
    b.city = city.strip()[:80] or b.city
    b.upi_vpa = upi or b.upi_vpa
    if language in SUPPORTED:
        b.language = language
    audit(db, v, "settings", "", now)
    db.commit()
    raise back("/app/settings", v.t("settings_saved"))


@router.get("/staff")
def staff_page(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    rows = db.scalars(select(StaffUser).where(StaffUser.business_id == v.business.id, StaffUser.active.is_(True))).all()
    return render(request, "staff.html", v, tab="more", rows=rows, allowed=plans.plan_of(v.business).staff)


@router.post("/staff")
def staff_add(name: str = Form(...), phone: str = Form(...), v: Viewer = Depends(owner_post),
              db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    wa_id = credit.normalize_phone(phone)
    if not wa_id or wa_id == v.business.owner_wa_id or not name.strip():
        raise fail("/app/staff", v.t("bad_phone"))
    active = db.scalars(select(StaffUser).where(StaffUser.business_id == v.business.id,
                                                StaffUser.active.is_(True))).all()
    if len(active) >= plans.plan_of(v.business).staff:
        raise fail("/app/staff", v.t("staff_full"))
    row = db.scalar(select(StaffUser).where(StaffUser.business_id == v.business.id, StaffUser.wa_id == wa_id))
    if row:
        row.active, row.name = True, name.strip()[:80]
    else:
        db.add(StaffUser(business_id=v.business.id, wa_id=wa_id, name=name.strip()[:80], created_at=now))
    audit(db, v, "staff_add", name.strip()[:80], now)
    db.commit()
    raise back("/app/staff", v.t("saved"))


@router.post("/staff/{staff_id}/remove")
def staff_remove(staff_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    row = db.get(StaffUser, staff_id)
    if row is None or row.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    row.active = False
    for s in db.scalars(select(WebSession).where(WebSession.staff_id == row.id)):
        s.revoked = True
    audit(db, v, "staff_remove", row.name, now)
    db.commit()
    raise back("/app/staff", v.t("saved"))


@router.get("/export.csv")
def export(v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """The owner's own data (DPDP): customers and every ledger row."""
    out = io.StringIO()
    w = csv.writer(out)
    names = {}
    w.writerow(["customers"])
    w.writerow(["id", "name", "whatsapp", "agreed_to_messages", "stopped_messages", "balance_rupees"])
    bal = _balances(db, v.business.id)
    for c in db.scalars(select(Contact).where(Contact.business_id == v.business.id)):
        names[c.id] = c.name
        w.writerow([c.id, _safe(c.name), c.wa_id or "", bool(c.opted_in_at), bool(c.opted_out_at),
                    f"{(bal.get(c.id) or 0) / 100:.2f}"])
    w.writerow([])
    w.writerow(["ledger"])
    w.writerow(["id", "date_ist", "customer", "kind", "amount_rupees", "note", "reverses_id"])
    for e in db.scalars(select(LedgerEntry).where(LedgerEntry.business_id == v.business.id).order_by(LedgerEntry.id)):
        w.writerow([e.id, to_ist(e.created_at).strftime("%Y-%m-%d %H:%M"), _safe(names.get(e.contact_id, "")),
                    e.kind, f"{e.amount_paise / 100:.2f}", _safe(e.note or ""), e.reverses_id or ""])
    w.writerow([])
    w.writerow(["bills"])
    w.writerow(["id", "date_ist", "number", "kind", "customer", "buyer_gstin", "taxable_rupees", "igst", "cgst",
                "sgst", "total_rupees", "paid", "paid_via", "cancelled"])
    for bl in db.scalars(select(Bill).where(Bill.business_id == v.business.id).order_by(Bill.id)):
        w.writerow([bl.id, to_ist(bl.created_at).strftime("%Y-%m-%d"), bl.invoice_no or f"#{bl.number}",
                    bl.doc_kind or ("tax_invoice" if bl.invoice_no else "bill"), _safe(names.get(bl.contact_id, "")),
                    (bl.buyer or {}).get("gstin") or "", _csv_rs(bl.taxable_paise if bl.taxable_paise is not None
                                                                  else bl.total_paise),
                    _csv_rs(bl.igst_paise), _csv_rs(bl.cgst_paise), _csv_rs(bl.sgst_paise), _csv_rs(bl.total_paise),
                    bl.paid, bl.paid_via or "", bool(bl.cancelled_at)])
    from app.models import CreditNote, PurchaseBill, Supplier
    w.writerow([])
    w.writerow(["credit_notes"])
    w.writerow(["id", "date_ist", "number", "bill_id", "customer", "taxable_rupees", "igst", "cgst", "sgst",
                "total_rupees", "refund", "reason"])
    for cn in db.scalars(select(CreditNote).where(CreditNote.business_id == v.business.id).order_by(CreditNote.id)):
        w.writerow([cn.id, to_ist(cn.created_at).strftime("%Y-%m-%d"), cn.number, cn.bill_id,
                    _safe(names.get(cn.contact_id, "")), _csv_rs(cn.taxable_paise), _csv_rs(cn.igst_paise),
                    _csv_rs(cn.cgst_paise), _csv_rs(cn.sgst_paise), _csv_rs(cn.total_paise), cn.refund,
                    _safe(cn.reason or "")])
    suppliers = {s.id: s for s in db.scalars(select(Supplier).where(Supplier.business_id == v.business.id))}
    w.writerow([])
    w.writerow(["purchases"])
    w.writerow(["id", "doc_date", "doc_no", "kind", "supplier", "supplier_gstin", "taxable_rupees", "igst", "cgst",
                "sgst", "total_rupees", "input_credit", "cancelled"])
    for pb in db.scalars(select(PurchaseBill).where(PurchaseBill.business_id == v.business.id)
                         .order_by(PurchaseBill.id)):
        sup = suppliers.get(pb.supplier_id)
        w.writerow([pb.id, pb.doc_date.isoformat(), _safe(pb.doc_no), pb.kind, _safe(sup.name if sup else ""),
                    (sup.gstin if sup else "") or "", _csv_rs(pb.taxable_paise), _csv_rs(pb.igst_paise),
                    _csv_rs(pb.cgst_paise), _csv_rs(pb.sgst_paise), _csv_rs(pb.total_paise), pb.itc,
                    bool(pb.cancelled_at)])
    audit(db, v, "export", "", now)
    db.commit()
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="bizsaathi-export.csv"'})


def _csv_rs(paise: int | None) -> str:
    return f"{(paise or 0) / 100:.2f}"


def _safe(value: str) -> str:
    """Stop spreadsheet formula injection when the CSV is opened in Excel."""
    return "'" + value if value[:1] in ("=", "+", "-", "@") else value
