"""Owner commands: credit book, customers, reminders, promises, bills, summaries.

Typed text goes through the deterministic parser first. Only when it can't read a message does the AI
interpreter run; anything the AI or a voice note produces that changes data is shown back for a Yes/No."""

import logging
from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.claude import AI, AIError
from app.ai.intent import to_cmd
from app.billing import plans
from app.billing import service as billing
from app.billing.provider import BillingError, get_provider
from app.bot import commands as C
from app.bot import pricelist, sending
from app.bot.actions import reason_text, send_payment_reminder, usage_notice
from app.bot.outbox import Outbox
from app.bot.packs import help_text
from app.config import get_settings
from app.dates import IST, fmt_date, fmt_when, ist_today, parse_when
from app.engines import bills, credit, gst, leads
from app.engines.schedule import cancel_jobs, schedule
from app.i18n import tr
from app.models import Business, Contact, PayLink, PaymentPromise, utcnow
from app.money import format_inr, line_total
from app.support import agent as support

CREATES_CONTACT = (C.Ledger, C.Bill, C.AddContact)
NOT_A_CUSTOMER = (C.AddLead, C.FollowLead, C.CloseLead, C.CardContact)  # `name` isn't looked up as a customer
CHANGES_DATA = (C.Ledger, C.Bill, C.PriceList, C.AddLead, C.FollowLead, C.CloseLead, C.Limit, C.Promise, C.Remind,
                C.AddContact, C.SetUpi, C.Undo, C.CardContact)

log = logging.getLogger(__name__)


class Ctx:
    """Per-message context: the business, the outbox and a translator that follows language changes."""

    def __init__(self, session: Session, ob: Outbox, business: Business, now: datetime, ai: AI | None):
        self.session, self.ob, self.b, self.now, self.ai = session, ob, business, now, ai

    def t(self, key: str, **kw) -> str:
        return tr(key, self.b.language, **kw)

    def say(self, body: str) -> None:
        self.ob.text(self.b.owner_wa_id, body, self.b.id)

    def buttons(self, body: str, buttons: list[tuple[str, str]]) -> None:
        self.ob.buttons(self.b.owner_wa_id, body, buttons, self.b.id)


def handle(session: Session, ob: Outbox, business: Business, inbound, now: datetime, ai: AI | None = None) -> None:
    x = Ctx(session, ob, business, now, ai if business.ai_on else None)  # the shop's own AI switch (Settings)
    if inbound.reply_id:
        _button(x, inbound.reply_id)
        return
    if inbound.kind == "contacts":
        _add_cards(x, inbound.contacts)
        return
    if inbound.kind in ("image", "document"):
        _document(x, inbound)
        return
    if inbound.kind != "text" or not inbound.text.strip():
        x.say(x.t("didnt_get"))
        return
    business.pending = None  # a new message abandons any half-finished command
    from_voice = inbound.source == "voice"
    cmd = C.parse(inbound.text, now)
    if _needs_ai(x, cmd):
        _ask_ai(x, inbound.text, from_voice)
        return
    _run(x, cmd, confirm=from_voice)


def _document(x: Ctx, inbound) -> None:
    """Photo or file (PDF, Excel, Word...) of a bill, a customer's order, or a visiting card -> the same Yes/No
    confirmation as a typed command. The AI copies, our code adds up; nothing changes before Yes."""
    from app.ai import bill_photo

    if not inbound.media_id:
        x.say(x.t("bill_photo_unreadable"))
        return
    d, how = None, "failed"
    try:
        data, _ = x.ob.sender.download_media(inbound.media_id)
        content = bill_photo.prepare(data, inbound.filename or "")
        if content is not None:  # Excel/CSV/Word/text PDF: our own code, free; photos/scans: AI if allowed
            d, how = bill_photo.read(content, x.b.name or "", x.b.gstin or "", x.b.owner_wa_id or "", x.ai,
                                     lambda: plans.consume(x.session, x.b, "doc_ai", x.now)[0],
                                     plans.meter_for(x.session, x.b, x.now))
    except Exception:  # noqa: BLE001 - download failures etc.: ask for a clearer copy
        log.exception("document for business %s failed", x.b.id)
    if how == "needs_ai":
        x.say(x.t("photo_needs_ai"))
        return
    if how == "ai_limit":
        x.say(x.t("doc_ai_limit", n=plans.usage(x.session, x.b, "doc_ai", x.now)[1]))
        return
    if d is not None and d.kind == "card":
        name = inbound.text or d.details["name"] or d.details["company"]
        if not name or any(ch.isdigit() for ch in name):
            x.say(x.t("bill_photo_unreadable"))
            return
        det = d.details
        _run(x, C.CardContact(name, det["phone"], det["company"], det["email"], det["gstin"], det["address"]),
             confirm=True)
        return
    if d is None or d.kind == "not_a_bill" or not d.items:
        x.say(x.t("bill_photo_unreadable"))
        return
    if d.kind in ("purchase", "purchase_return"):  # supplier documents are checked on the web purchase form
        x.say(x.t("bill_photo_purchase_web", name=d.party or "?",
                  link=f"{get_settings().public_base_url.rstrip('/')}/app/purchases/upload"))
        return
    if d.kind == "sales_return":
        x.say(x.t("bill_photo_sales_return"))
        return
    name = inbound.text if inbound.kind == "image" and inbound.text else d.party
    if not name or any(ch.isdigit() for ch in name):
        x.say(x.t("bill_photo_no_name"))
        return
    notes = []
    if d.total_differs:
        notes.append(x.t("bill_photo_total_diff", written=format_inr(d.written_paise), ours=format_inr(d.total_paise)))
    if d.skipped:
        notes.append(x.t("bill_photo_skipped", n=d.skipped))
    if notes:
        x.say("\n".join(notes))
    items = [C.BillItem(i["name"], i["qty"], i["price"], i["hsn"], i["unit"], i["gst_bp"], i["disc"])
             for i in d.items]
    buyer = {k: d.details[k] for k in ("company", "gstin", "address", "email", "state_code") if d.details[k]}
    _run(x, C.Bill(name, items=items, paid=d.paid, buyer=buyer or None), confirm=True)


def _needs_ai(x: Ctx, cmd: C.Cmd) -> bool:
    if isinstance(cmd, C.Unknown):
        return cmd.reason in ("", "language")
    if isinstance(cmd, C.Statement) and not cmd.explicit:
        return credit.resolve_contact(x.session, x.b, cmd.name).status == "none"
    return False


def _ask_ai(x: Ctx, text: str, from_voice: bool) -> None:
    if x.ai is None:
        x.say(x.t("didnt_get"))
        return
    if not plans.consume(x.session, x.b, "ai", x.now)[0]:
        x.say(x.t("ai_limit"))
        return
    names = [c.name for c in x.session.scalars(select(Contact).where(Contact.business_id == x.b.id))]
    try:
        intent = x.ai.interpret(text, x.b.language, names, meter=plans.meter_for(x.session, x.b, x.now))
    except AIError:
        x.say(x.t("didnt_get"))
        return
    kind = intent.get("intent")
    if kind == "support":
        support.answer(x.session, x.ob, x.b, text, x.ai, x.now)
    elif kind == "chat":
        x.say(intent.get("reply") or x.t("didnt_get"))
    else:
        cmd = to_cmd(intent, x.now)
        if cmd is None:
            x.say(x.t("didnt_get"))
        else:
            _run(x, cmd, confirm=True)


def _run(x: Ctx, cmd: C.Cmd, confirm: bool = False, contact: Contact | None = None) -> None:
    if confirm and isinstance(cmd, CHANGES_DATA):
        x.b.pending = {"kind": "confirm", "cmd": cmd.to_dict()}
        x.buttons(x.t("confirm_q", what=_describe(x, cmd)), [("ok:cmd", x.t("yes")), ("no:cmd", x.t("no"))])
        return
    name = None if isinstance(cmd, NOT_A_CUSTOMER) else getattr(cmd, "name", None)
    if name is not None and contact is None:
        res = credit.resolve_contact(x.session, x.b, name)
        if res.status == "found":
            contact = res.contact
        elif res.status == "ambiguous":
            x.b.pending = {"kind": "pick", "cmd": cmd.to_dict()}
            buttons = [(f"pick:{c.id}", c.name) for c in res.candidates]
            if isinstance(cmd, CREATES_CONTACT):
                buttons.append(("pick:new", x.t("new_button", name=name)))
            x.buttons(x.t("which_customer", name=name), buttons)
            return
        elif not isinstance(cmd, CREATES_CONTACT):
            x.say(x.t("no_such_customer", name=name))
            return
    HANDLERS[type(cmd)](x, cmd, contact)


def _describe(x: Ctx, cmd: C.Cmd) -> str:
    note = f" ({cmd.note})" if getattr(cmd, "note", "") else ""
    if isinstance(cmd, C.Ledger):
        key = "desc_credit" if cmd.kind == "credit" else "desc_payment"
        return x.t(key, name=cmd.name, amount=format_inr(cmd.amount), note=note)
    if isinstance(cmd, C.CardContact):
        parts = [p for p in (cmd.company, f"+{cmd.phone}" if cmd.phone else "", cmd.email,
                             f"GSTIN {cmd.gstin}" if cmd.gstin else "", cmd.address) if p]
        return x.t("desc_card", name=cmd.name, details=", ".join(parts) or "—")
    if isinstance(cmd, C.Bill):
        items = ", ".join(f"{i.name} {i.qty}×{format_inr(i.price)}" if i.qty != "1"
                          else f"{i.name} {format_inr(i.price)}" for i in cmd.items)
        total = (gst.compute(_invoice_lines(x, cmd), taxed=gst.charges_gst(x.b),
                             round_rupee=True if gst.numbered_doc(x.b) else None).total if _is_invoice(x, cmd)
                 else gst.to_rupee(sum(line_total(i.qty, i.price) for i in cmd.items)))
        paid = f" ({x.t('bill_paid')})" if cmd.paid else ""
        return x.t("desc_bill", name=cmd.name, items=items, amount=format_inr(total), paid=paid)
    if isinstance(cmd, C.Remind):
        return x.t("desc_remind", name=cmd.name, when=f" — {fmt_when(cmd.when)}" if cmd.when else "")
    if isinstance(cmd, C.Promise):
        return x.t("desc_promise", name=cmd.name, date=fmt_date(cmd.when))
    if isinstance(cmd, C.Limit):
        return x.t("desc_limit", name=cmd.name, amount=format_inr(cmd.amount))
    if isinstance(cmd, C.AddContact):
        return x.t("desc_add", name=cmd.name, phone=cmd.phone)
    if isinstance(cmd, C.SetUpi):
        return x.t("desc_upi", vpa=cmd.vpa)
    return x.t("desc_undo")


# ---------------- handlers ----------------

def _help(x: Ctx, cmd, contact):
    x.say(help_text(x.b.segment, x.b.language))


def _unknown(x: Ctx, cmd, contact):
    if cmd.reason == "when":
        x.say(x.t("bad_date"))
    elif cmd.reason == "amount":
        x.say(x.t("bad_amount"))
    elif cmd.reason.startswith("item:"):
        x.say(x.t("bad_item", item=cmd.reason[5:]))
    else:
        x.say(x.t("didnt_get"))


def _set_language(x: Ctx, cmd: C.SetLanguage, contact):
    x.b.language = cmd.lang
    x.say(x.t("language_set"))


def _new_contact_hint(x: Ctx, contact: Contact) -> str:
    return x.t("new_contact_hint", name=contact.name, first=contact.name.split()[0])


def _bal_line(x: Ctx, bal: int) -> str:
    if bal > 0:
        return x.t("bal_due", amount=format_inr(bal))
    if bal < 0:
        return x.t("bal_advance", amount=format_inr(-bal))
    return x.t("bal_settled")


def _ledger(x: Ctx, cmd: C.Ledger, contact):
    hint = ""
    if contact is None:
        contact = credit.create_contact(x.session, x.b, cmd.name, at=x.now)
        hint = _new_contact_hint(x, contact)
    credit.add_entry(x.session, x.b, contact, cmd.kind, cmd.amount, cmd.note, at=x.now)
    bal = credit.balance(x.session, contact)
    note = f" ({cmd.note})" if cmd.note else ""
    key = "credit_done" if cmd.kind == "credit" else "payment_done"
    msg = x.t(key, name=contact.name, amount=format_inr(cmd.amount), note=note) + "\n" + _bal_line(x, bal)
    if cmd.kind == "credit" and contact.credit_limit_paise and bal > contact.credit_limit_paise:
        msg += x.t("over_limit", limit=format_inr(contact.credit_limit_paise))
    x.say(msg + hint)


def _add_contact(x: Ctx, cmd: C.AddContact, contact):
    wa_id = credit.normalize_phone(cmd.phone)
    if not wa_id:
        x.say(x.t("bad_phone", phone=cmd.phone))
        return
    other = x.session.scalar(select(Contact).where(Contact.business_id == x.b.id, Contact.wa_id == wa_id))
    if other and (contact is None or other.id != contact.id):
        x.say(x.t("phone_taken", name=other.name))
        return
    if contact is None:
        contact = credit.create_contact(x.session, x.b, cmd.name, wa_id, "owner_attested", at=x.now)
        key = "contact_saved"
    else:
        contact.wa_id = wa_id
        if not contact.opted_out_at:
            contact.opted_in_at, contact.opt_in_source = utcnow(), "owner_attested"
        key = "contact_updated"
    x.say(x.t(key, name=contact.name, wa_id=wa_id, first=contact.name.split()[0]))


def _add_cards(x: Ctx, cards):
    added, skipped = [], []
    for name, phone in cards:
        wa_id = credit.normalize_phone(phone)
        exists = wa_id and x.session.scalar(
            select(Contact.id).where(Contact.business_id == x.b.id, Contact.wa_id == wa_id))
        if not wa_id or exists or not name:
            skipped.append(name or phone)
            continue
        credit.create_contact(x.session, x.b, name, wa_id, "contact_card", at=x.now)
        added.append(name)
    msg = x.t("cards_saved", names=", ".join(added)) if added else x.t("cards_none")
    if skipped:
        msg += x.t("cards_skipped", names=", ".join(skipped))
    x.say(msg)


def _statement(x: Ctx, cmd, contact):
    entries = credit.effective_entries(x.session, contact)
    age = credit.ageing(entries, ist_today(x.now))
    lines = [f"*{contact.name}*" + (f" · +{contact.wa_id}" if contact.wa_id else ""), _bal_line(x, age.total)]
    if contact.credit_limit_paise:
        lines.append(x.t("stmt_limit", amount=format_inr(contact.credit_limit_paise)))
    if entries:
        lines.append(x.t("stmt_last"))
        for e in entries[-8:]:
            sign = "+" if e.amount_paise > 0 else "−"
            word = x.t("word_credit") if e.amount_paise > 0 else x.t("word_paid")
            lines.append(f"{fmt_date(e.created_at)}  {sign}{format_inr(abs(e.amount_paise))} {word}"
                         + (f" · {e.note}" if e.note else ""))
    if age.total > 0 and age.oldest_unpaid:
        old = "".join(x.t("stmt_bucket", bucket=k, amount=format_inr(v))
                      for k, v in age.buckets.items() if v and k != "0-30")
        lines.append(x.t("stmt_oldest", date=fmt_date(age.oldest_unpaid)) + old)
    body = "\n".join(lines)
    if age.total > 0 and contact.can_message:
        x.buttons(body, [(f"remind:{contact.id}", x.t("btn_send_reminder"))])
    else:
        x.say(body)


def _dues(x: Ctx, cmd, contact):
    all_dues = credit.dues(x.session, x.b, x.now)
    if not all_dues:
        x.say(x.t("dues_none"))
        return
    today = ist_today(x.now)
    lines = [x.t("dues_header", total=format_inr(sum(d.balance for d in all_dues)), count=len(all_dues))]
    for i, d in enumerate(all_dues[:25], 1):
        days = (today - d.oldest_unpaid).days if d.oldest_unpaid else 0
        lines.append(f"{i}. {d.contact.name} — {format_inr(d.balance)} · {days}d" + (" ⚠️" if days > 60 else ""))
    if len(all_dues) > 25:
        lines.append(x.t("dues_more", n=len(all_dues) - 25))
    lines.append(x.t("dues_footer"))
    x.say("\n".join(lines))


OVERDUE_AFTER_DAYS = 30
OVERDUE_TOP = 5


def _overdue(x: Ctx, cmd, contact):
    today = ist_today(x.now)
    rows = []
    for d in credit.dues(x.session, x.b, x.now):
        days = (today - d.oldest_unpaid).days if d.oldest_unpaid else 0
        if days > OVERDUE_AFTER_DAYS:
            rows.append((days, d))
    if not rows:
        x.say(x.t("overdue_none", days=OVERDUE_AFTER_DAYS))
        return
    rows.sort(key=lambda r: (-r[0], -r[1].balance))
    lines = [x.t("overdue_header", count=len(rows), total=format_inr(sum(d.balance for _, d in rows)),
                 days=OVERDUE_AFTER_DAYS)]
    for i, (days, d) in enumerate(rows[:OVERDUE_TOP], 1):
        lines.append(f"{i}. {d.contact.name} — {format_inr(d.balance)} · {days}d")
    lines.append(x.t("overdue_footer"))
    x.say("\n".join(lines))


def _summary(x: Ctx, cmd, contact):
    x.say(summary_text(x.session, x.b, ist_today(x.now)))


def summary_text(session: Session, business: Business, day) -> str:
    s = credit.day_summary(session, business, day)
    return tr("summary", business.language, shop=business.name, date=day.strftime("%d %b"),
              given=format_inr(s.credit_given), collected=format_inr(s.collected),
              dues=format_inr(s.total_dues), count=s.customers_owing)


def _plan_info(x: Ctx, cmd, contact):
    used, limit = plans.usage(x.session, x.b, "reminder", x.now)
    b_used, b_limit = plans.usage(x.session, x.b, "broadcast", x.now)
    end = plans.paid_through(x.b)
    if plans.access(x.b, x.now) == "read_only":
        trial = x.t("plan_ended_tag")
    elif end:
        trial = x.t("plan_trial_ends" if x.b.plan == "trial" else "plan_renews", date=fmt_date(end))
    else:
        trial = ""
    x.say(x.t("plan_info", plan=x.b.plan.title(), trial=trial, used=used, limit=limit, b_used=b_used,
              b_limit=b_limit))


def _price_text(x: Ctx, plan: str, period: str) -> str:
    return billing.price_label(plan, period) + x.t("per_year" if period == "yearly" else "per_month")


def _plan_label(x: Ctx, plan: str, period: str) -> str:
    return f"{plan.title()} {_price_text(x, plan, period)}"


def _upgrade(x: Ctx, cmd, contact):
    if x.b.plan in plans.PAID and plans.access(x.b, x.now) == "full":
        x.say(x.t("plan_change", plan=x.b.plan.title()))
        return
    if x.b.segment == "clinic":
        options, lines = [("clinic", "yearly"), ("clinic", "monthly")], x.t("line_clinic")
    else:
        options = [("pro", "yearly"), ("pro", "monthly"), ("basic", "monthly")]
        lines = x.t("line_pro") + "\n" + x.t("line_basic")
    x.buttons(x.t("upgrade_body", lines=lines), [(f"up:{p}:{per}", _plan_label(x, p, per)) for p, per in options])


def _start_plan(x: Ctx, arg: str) -> None:
    plan, _, period = arg.partition(":")
    try:
        sub = billing.start_plan(x.session, x.b, plan, period, get_provider())
    except (BillingError, ValueError):
        log.exception("start plan failed")
        x.say(x.t("billing_error"))
        return
    x.say(x.t("plan_checkout", plan=plan.title(), price=_price_text(x, plan, period), url=sub.url))


def _pay_plan(x: Ctx, cmd, contact):
    sub = billing.pending_checkout(x.session, x.b)
    if sub is None:
        _upgrade(x, cmd, contact)
        return
    x.say(x.t("plan_checkout", plan=sub.plan.title(), price=_price_text(x, sub.plan, sub.period),
              url=sub.url))


def _buy_topup(x: Ctx, cmd, contact):
    try:
        sub = billing.start_topup(x.session, x.b, get_provider(), cmd.counter)
    except BillingError:
        log.exception("topup failed")
        x.say(x.t("billing_error"))
        return
    key = "topup_checkout_offers" if cmd.counter == "broadcast" else "topup_checkout"
    x.say(x.t(key, price=format_inr(sub.amount_paise).removesuffix(".00"), units=sub.units, url=sub.url))


def _set_upi(x: Ctx, cmd: C.SetUpi, contact):
    x.b.upi_vpa = cmd.vpa
    x.say(x.t("upi_saved", vpa=cmd.vpa))


def _limit(x: Ctx, cmd: C.Limit, contact):
    contact.credit_limit_paise = cmd.amount
    bal = credit.balance(x.session, contact)
    warn = x.t("limit_over", amount=format_inr(bal)) if bal > cmd.amount else ""
    x.say(x.t("limit_set", name=contact.name, amount=format_inr(cmd.amount)) + warn)


def _remind(x: Ctx, cmd: C.Remind, contact):
    if cmd.when is not None:
        if not contact.can_message or not x.b.upi_vpa:
            reason = "no_upi" if contact.can_message else (
                "no_number" if not contact.wa_id else "opted_out" if contact.opted_out_at else "no_consent")
            x.say(reason_text(reason, contact, x.b.language))
            return
        schedule(x.session, x.b, "customer_reminder", cmd.when, {"contact_id": contact.id})
        x.say(x.t("remind_scheduled", name=contact.name, when=fmt_when(cmd.when)))
        return
    result = send_payment_reminder(x.session, x.ob, x.b, contact, x.now)
    if result == "sent":
        x.say(x.t("remind_sent", name=contact.name, amount=format_inr(credit.balance(x.session, contact))))
    elif result == "scheduled":
        x.say(x.t("remind_late", name=contact.name))
    else:
        x.say(reason_text(result, contact, x.b.language))


def record_promise(session, business, contact, when: datetime, now: datetime) -> tuple[PaymentPromise, bool]:
    """Track a promise and schedule a reminder that morning. Returns (promise, reminder_scheduled)."""
    for p in session.scalars(select(PaymentPromise).where(
            PaymentPromise.contact_id == contact.id, PaymentPromise.status == "open")):
        p.status = "replaced"
        cancel_jobs(session, business, "customer_reminder", promise_id=p.id)
    promise = PaymentPromise(business_id=business.id, contact_id=contact.id, due_at=when,
                             balance_at_promise_paise=credit.balance(session, contact))
    session.add(promise)
    session.flush()
    remind = contact.can_message and bool(business.upi_vpa)
    if remind:
        at = datetime.combine(when.astimezone(IST).date(), time(10), IST)
        schedule(session, business, "customer_reminder", max(at, now),
                 {"contact_id": contact.id, "promise_id": promise.id})
    return promise, remind


def _promise(x: Ctx, cmd: C.Promise, contact):
    bal = credit.balance(x.session, contact)
    if bal <= 0:
        x.say(x.t("promise_nothing", name=contact.name))
        return
    _, reminded = record_promise(x.session, x.b, contact, cmd.when, x.now)
    tail = x.t("promise_will_remind") if reminded else ""
    x.say(x.t("promise_noted", name=contact.name, amount=format_inr(bal), date=fmt_date(cmd.when)) + tail)


def _owner_task(x: Ctx, cmd: C.OwnerTask, contact):
    schedule(x.session, x.b, "owner_task", cmd.when, {"text": cmd.text})
    x.say(x.t("task_set", when=fmt_when(cmd.when), text=cmd.text))


def _is_invoice(x: Ctx, cmd: C.Bill) -> bool:
    return bool(x.b.gstin) or any(i.disc for i in cmd.items)


def _invoice_lines(x: Ctx, cmd: C.Bill) -> list:
    """Bill items -> GST engine lines; the item master fills HSN/unit/GST rate the document didn't give."""
    from app.models import Item

    master = {i.name.lower(): i for i in x.session.scalars(select(Item).where(Item.business_id == x.b.id,
                                                                            Item.active.is_(True)))}
    out = []
    for i in cmd.items:
        m = master.get(i.name.lower())
        out.append(gst.LineIn(i.name, i.qty, i.price, i.hsn or (m.hsn if m else "") or "",
                              i.unit or (m.unit if m else "") or "", i.gst_bp or (m.gst_bp if m else 0),
                              gst.parse_discount(i.disc) or ("amt", 0), incl=bool(x.b.prices_incl_gst)))
    return out


def _bill(x: Ctx, cmd: C.Bill, contact):
    hint = ""
    if contact is None:
        contact = credit.create_contact(x.session, x.b, cmd.name, at=x.now)
        hint = _new_contact_hint(x, contact)
    if cmd.order and not (cmd.approved or cmd.paid) and contact.credit_limit_paise and _hold_order(x, cmd, contact):
        return
    for key, value in (cmd.buyer or {}).items():  # details read from the document
        if key in ("company", "gstin", "address", "email", "state_code") and value and not getattr(contact, key):
            setattr(contact, key, value)
    if _is_invoice(x, cmd):
        buyer = {k: getattr(contact, k) for k in ("company", "gstin", "address", "state_code", "email")}
        bill = bills.create_invoice(x.session, x.b, contact, _invoice_lines(x, cmd), cmd.paid, at=x.now, buyer=buyer)
    else:
        bill = bills.create_bill(x.session, x.b, contact,
                                 [{"name": i.name, "qty": i.qty, "price": i.price} for i in cmd.items], cmd.paid,
                                 at=x.now)
    pdf = bills.render_pdf(x.b, contact, bill, x.now)
    filename = f"{(bill.invoice_no or f'Bill-{bill.number}').replace('/', '-')}.pdf"
    status = x.t("bill_paid") if bill.paid else x.t("bill_added", balance=_bal_line(
        x, credit.balance(x.session, contact)))
    x.ob.document(x.b.owner_wa_id, pdf, filename, x.t("bill_caption", number=bill.invoice_no or bill.number,
                                                       name=contact.name,
                                                       amount=format_inr(bill.total_paise), status=status), x.b.id)
    status, notice = sending.send_bill(x.session, x.ob, x.b, contact, bill, pdf, filename, x.now)
    if status == "sent":
        x.say(x.t("bill_sent", name=contact.name) + hint)
        usage_notice(x.session, x.ob, x.b, notice, x.now)
    elif status != "no_consent":
        x.say(x.t(status) + hint)
    elif hint:
        x.say(hint.strip())


def _card_contact(x: Ctx, cmd: C.CardContact, contact):
    """Save a visiting card. Never counts as WhatsApp consent: the owner ticks that on the customer page."""
    wa_id = credit.normalize_phone(cmd.phone) if cmd.phone else None
    found = None
    if wa_id:
        found = x.session.scalar(select(Contact).where(Contact.business_id == x.b.id, Contact.wa_id == wa_id))
    if found is None:
        found = x.session.scalar(select(Contact).where(Contact.business_id == x.b.id, Contact.name == cmd.name))
    key = "card_updated" if found else "card_saved"
    if found is None:
        found = credit.create_contact(x.session, x.b, cmd.name, at=x.now)
    if wa_id and not found.wa_id:
        found.wa_id = wa_id
    g = gst.clean_gstin(cmd.gstin)
    for attr, value in (("company", cmd.company[:120]), ("email", cmd.email[:254]), ("address", cmd.address[:300]),
                        ("gstin", g), ("state_code", g[:2] if g else None)):
        if value:
            setattr(found, attr, value)
    x.say(x.t(key, name=found.name))


def _hold_order(x: Ctx, cmd: C.Bill, contact: Contact) -> bool:
    """Over the credit limit: keep the order as a pending confirmation and ask the owner."""
    total = sum(line_total(i.qty, i.price) for i in cmd.items)
    bal = credit.balance(x.session, contact)
    if bal + total <= contact.credit_limit_paise:
        return False
    x.b.pending = {"kind": "confirm", "cmd": {**cmd.to_dict(), "approved": True}}
    x.buttons(x.t("order_hold", name=contact.name, after=format_inr(bal + total),
                  limit=format_inr(contact.credit_limit_paise), balance=format_inr(bal)),
              [("ok:cmd", x.t("approve_btn")), ("no:cmd", x.t("no"))])
    return True


def _price_list(x: Ctx, cmd: C.PriceList, contact):
    share = "\n\n" + pricelist.share_text(x.session, x.b)
    if cmd.text:
        x.b.price_list, x.b.price_list_at = cmd.text, x.now
        x.say(x.t("pricelist_saved") + share)
    elif x.b.price_list:
        x.say(x.t("pricelist_show", date=fmt_date(x.b.price_list_at), text=x.b.price_list) + share)
    else:
        x.say(x.t("pricelist_none"))


def _send_price_list(x: Ctx, cmd: C.SendPriceList, contact):
    if not x.b.price_list:
        x.say(x.t("pricelist_none"))
        return
    a = sending.broadcast_allowance(x.session, x.b, x.now)
    if a.reason:
        x.say(x.t(a.reason, limit=a.limit))
        return
    if not cmd.confirmed:
        x.b.pending = {"kind": "confirm", "cmd": C.SendPriceList(confirmed=True).to_dict()}
        body = x.t("broadcast_confirm", count=a.count, left=a.left)
        if len(a.recipients) > a.count:
            body += x.t("broadcast_partial", total=len(a.recipients), count=a.count)
        x.buttons(body, [("ok:cmd", x.t("yes")), ("no:cmd", x.t("no"))])
        return
    flat = " · ".join(line.strip() for line in x.b.price_list.splitlines() if line.strip())[:900]
    sent = sending.broadcast(x.session, x.ob, x.b, x.now, "price_list", lambda c: [x.b.name or "", flat])
    x.say(x.t("broadcast_sent", count=sent))


def _one_lead(x: Ctx, name: str):
    found = leads.find(x.session, x.b, name)
    if not found:
        x.say(x.t("lead_not_found", name=name))
    elif len(found) > 1:
        x.say(x.t("lead_ambiguous", names=", ".join(lead.name for lead in found[:5])))
    else:
        return found[0]
    return None


def _add_lead(x: Ctx, cmd: C.AddLead, contact):
    wa_id = credit.normalize_phone(cmd.phone)
    if not wa_id:
        x.say(x.t("bad_phone", phone=cmd.phone))
        return
    if existing := leads.by_phone(x.session, x.b, wa_id):
        x.say(x.t("lead_exists", name=existing.name))
        return
    when = parse_when("tomorrow", x.now)
    lead = leads.add(x.session, x.b, cmd.name, wa_id, cmd.note, when)
    x.say(x.t("lead_saved", name=lead.name, when=fmt_when(when)))


def _leads(x: Ctx, cmd, contact):
    rows = leads.open_leads(x.session, x.b)
    if not rows:
        x.say(x.t("leads_none"))
        return
    lines = [x.t("leads_header", count=len(rows))]
    for lead in rows[:30]:
        nxt = x.t("lead_next", when=fmt_when(lead.next_follow_up)) if lead.next_follow_up else ""
        note = f" — {lead.note}" if lead.note else ""
        lines.append(f"• {lead.name} (+{lead.wa_id}){note}{nxt}")
    x.say("\n".join(lines))


def _follow_lead(x: Ctx, cmd: C.FollowLead, contact):
    if lead := _one_lead(x, cmd.name):
        leads.set_follow_up(x.session, x.b, lead, cmd.when)
        x.say(x.t("lead_follow_set", name=lead.name, when=fmt_when(cmd.when)))


def _close_lead(x: Ctx, cmd: C.CloseLead, contact):
    if lead := _one_lead(x, cmd.name):
        c = leads.close(x.session, x.b, lead, "won" if cmd.won else "lost")
        x.say(x.t("lead_won", name=c.name) if c else x.t("lead_lost", name=lead.name))


def _undo(x: Ctx, cmd, contact):
    entry = credit.undo_last(x.session, x.b, x.now)
    if entry is None:
        x.say(x.t("undo_none"))
        return
    c = x.session.get(Contact, entry.contact_id)
    kind = x.t("word_credit") if entry.amount_paise > 0 else x.t("word_paid")
    x.say(x.t("undo_done", name=c.name, amount=format_inr(abs(entry.amount_paise)), kind=kind) + "\n"
          + _bal_line(x, credit.balance(x.session, c)))


HANDLERS = {
    C.Help: _help, C.Unknown: _unknown, C.Ledger: _ledger, C.AddContact: _add_contact, C.Statement: _statement,
    C.Dues: _dues, C.Overdue: _overdue, C.Summary: _summary, C.SetUpi: _set_upi, C.Limit: _limit, C.Remind: _remind,
    C.Promise: _promise, C.OwnerTask: _owner_task, C.Bill: _bill, C.Undo: _undo, C.SetLanguage: _set_language,
    C.CardContact: _card_contact,
    C.PlanInfo: _plan_info,
    C.Upgrade: _upgrade,
    C.PayPlan: _pay_plan,
    C.BuyTopup: _buy_topup,
    C.PriceList: _price_list,
    C.SendPriceList: _send_price_list,
    C.AddLead: _add_lead,
    C.Leads: _leads,
    C.FollowLead: _follow_lead,
    C.CloseLead: _close_lead,
}


# ---------------- owner buttons ----------------

def _button(x: Ctx, reply_id: str) -> None:
    action, _, arg = reply_id.partition(":")
    pending = x.b.pending or {}
    if action in ("pick", "ok", "no"):
        x.b.pending = None
        want = "pick" if action == "pick" else "confirm"
        if pending.get("kind") != want:
            x.say(x.t("choice_expired"))
            return
        cmd = C.from_dict(pending["cmd"])
        if action == "no":
            x.say(x.t("confirm_cancelled"))
        elif action == "ok":
            _run(x, cmd)
        elif arg == "new":
            if isinstance(cmd, CREATES_CONTACT):
                HANDLERS[type(cmd)](x, cmd, None)  # these handlers create the customer themselves
            else:
                x.say(x.t("choice_expired"))
        else:
            contact = x.session.get(Contact, int(arg))
            if contact is None or contact.business_id != x.b.id:
                x.say(x.t("customer_not_found"))
                return
            HANDLERS[type(cmd)](x, cmd, contact)
    elif action == "remind":
        contact = x.session.get(Contact, int(arg))
        if contact and contact.business_id == x.b.id:
            _remind(x, C.Remind(contact.name), contact)
    elif action in ("confirm", "deny"):
        _confirm_payment(x, arg, action == "confirm")
    elif action == "up":
        _start_plan(x, arg)
    elif action == "rate":
        it_id, _, verdict = arg.partition(":")
        support.rate(x.session, x.ob, x.b, int(it_id), verdict == "up")
    else:
        _help(x, None, None)


def _confirm_payment(x: Ctx, token: str, ok: bool) -> None:
    link = x.session.scalar(select(PayLink).where(PayLink.token == token, PayLink.business_id == x.b.id))
    if link is None or link.status != "claimed":
        x.say(x.t("payment_handled"))
        return
    contact = x.session.get(Contact, link.contact_id)
    if not ok:
        link.status = "denied"
        x.say(x.t("payment_denied", name=contact.name, amount=format_inr(credit.balance(x.session, contact))))
        return
    link.status = "confirmed"
    bal = credit.balance(x.session, contact)
    if bal <= 0:
        x.say(x.t("payment_settled", name=contact.name))
        return
    amount = min(link.amount_paise, bal)
    credit.add_entry(x.session, x.b, contact, "payment", amount, "UPI (confirmed)", at=x.now, via="bank")
    x.say(x.t("payment_recorded", name=contact.name, amount=format_inr(amount)) + "\n"
          + _bal_line(x, credit.balance(x.session, contact)))


def promise_due_lines(session: Session, business: Business, day) -> list[str]:
    """Settle promises due on or before `day` and describe them for the evening summary."""
    lines = []
    end = datetime.combine(day + timedelta(days=1), time(0), IST)
    for p in session.scalars(select(PaymentPromise).where(
            PaymentPromise.business_id == business.id, PaymentPromise.status == "open",
            PaymentPromise.due_at < end)):
        c = session.get(Contact, p.contact_id)
        bal = credit.balance(session, c)
        p.status = "kept" if bal <= 0 else "broken"
        key = "promise_kept" if bal <= 0 else "promise_broken"
        lines.append(tr(key, business.language, name=c.name, amount=format_inr(bal)))
    return lines
