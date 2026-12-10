"""Owner commands: credit book, customers, reminders, promises, bills, summaries."""

from datetime import datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot import commands as C
from app.bot.actions import reason_text, send_payment_reminder
from app.bot.outbox import Outbox
from app.bot.packs import PACKS
from app.dates import IST, fmt_date, fmt_when, ist_today
from app.engines import bills, credit
from app.engines.schedule import cancel_jobs, schedule
from app.models import Business, Contact, PayLink, PaymentPromise, utcnow
from app.money import format_inr

CREATES_CONTACT = (C.Ledger, C.Bill, C.AddContact)
VOICE_SOON = "Voice notes and photos are coming very soon. For now, please type — for example *Ramesh 500*."


def handle(session: Session, ob: Outbox, business: Business, inbound, now: datetime) -> None:
    to = business.owner_wa_id

    def say(body: str) -> None:
        ob.text(to, body, business.id)

    if inbound.reply_id:
        _button(session, ob, business, inbound.reply_id, now, say)
        return
    if inbound.kind == "contacts":
        _add_cards(session, business, inbound.contacts, say)
        return
    if inbound.kind != "text":
        say(VOICE_SOON)
        return
    business.pending = None  # a new typed command abandons any half-finished one
    _run(session, ob, business, C.parse(inbound.text, now), now, say)


def _run(session, ob, business, cmd: C.Cmd, now, say, contact: Contact | None = None) -> None:
    name = getattr(cmd, "name", None)
    if name is not None and contact is None:
        res = credit.resolve_contact(session, business, name)
        if res.status == "found":
            contact = res.contact
        elif res.status == "ambiguous":
            business.pending = cmd.to_dict()
            buttons = [(f"pick:{c.id}", c.name) for c in res.candidates]
            if isinstance(cmd, CREATES_CONTACT):
                buttons.append(("pick:new", f"New: {name}"))
            ob.buttons(business.owner_wa_id, f"Which customer do you mean by *{name}*?", buttons, business.id)
            return
        elif isinstance(cmd, CREATES_CONTACT):
            contact = None  # created inside the handler (AddContact needs the phone first)
        elif isinstance(cmd, C.Statement) and not cmd.explicit:
            say("Sorry, I didn't get that. Send *help* to see what I can do.")
            return
        else:
            say(f"I don't have a customer called *{name}*. Send *dues* to see your customers.")
            return
    HANDLERS[type(cmd)](session, ob, business, cmd, contact, now, say)


# ---------------- handlers ----------------

def _help(session, ob, business, cmd, contact, now, say):
    say(PACKS[business.segment or "retail"].help)


def _unknown(session, ob, business, cmd, contact, now, say):
    if cmd.reason == "when":
        say("I couldn't understand the date. Try: *tomorrow 10am*, *20 dec*, *in 3 days*, *monday*.")
    elif cmd.reason == "amount":
        say("I couldn't read that amount. Try: *Ramesh 500* or *Ramesh paid 1,250*.")
    elif cmd.reason.startswith("item:"):
        say(f"I couldn't read the item *{cmd.reason[5:]}*. Write items like: *rice 2x60, oil 180*.")
    else:
        say("Sorry, I didn't get that. Send *help* to see what I can do.")


def _new_contact_hint(contact: Contact) -> str:
    first = contact.name.split()[0]
    return f"\n\n_New customer {contact.name} added. To send them reminders: *add {first} 98XXXXXXXX*_"


def _ledger(session, ob, business, cmd: C.Ledger, contact, now, say):
    hint = ""
    if contact is None:
        contact = credit.create_contact(session, business, cmd.name)
        hint = _new_contact_hint(contact)
    credit.add_entry(session, business, contact, cmd.kind, cmd.amount, cmd.note)
    bal = credit.balance(session, contact)
    note = f" ({cmd.note})" if cmd.note else ""
    if cmd.kind == "credit":
        msg = f"✅ *{contact.name}*: {format_inr(cmd.amount)} on credit{note}.\n{_bal_line(bal)}"
        if contact.credit_limit_paise and bal > contact.credit_limit_paise:
            msg += f"\n⚠️ Over the credit limit of {format_inr(contact.credit_limit_paise)}."
    else:
        msg = f"✅ *{contact.name}* paid {format_inr(cmd.amount)}{note}.\n{_bal_line(bal)}"
    say(msg + hint)


def _bal_line(bal: int) -> str:
    if bal > 0:
        return f"Balance due: *{format_inr(bal)}*"
    if bal < 0:
        return f"Advance with you: *{format_inr(-bal)}*"
    return "All settled ✔️"


def _add_contact(session, ob, business, cmd: C.AddContact, contact, now, say):
    wa_id = credit.normalize_phone(cmd.phone)
    if not wa_id:
        say(f"*{cmd.phone}* doesn't look like an Indian mobile number. Please check and send again.")
        return
    other = session.scalar(select(Contact).where(Contact.business_id == business.id, Contact.wa_id == wa_id))
    if other and (contact is None or other.id != contact.id):
        say(f"That number is already saved for *{other.name}*.")
        return
    if contact is None:
        contact = credit.create_contact(session, business, cmd.name, wa_id, "owner_attested")
        verb = "Saved"
    else:
        contact.wa_id = wa_id
        if not contact.opted_out_at:
            contact.opted_in_at, contact.opt_in_source = utcnow(), "owner_attested"
        verb = "Updated"
    say(f"📇 {verb} *{contact.name}* — +{wa_id}.\nYou can now send reminders and bills: *remind "
        f"{contact.name.split()[0]}*")


def _add_cards(session, business, cards, say):
    added, skipped = [], []
    for name, phone in cards:
        wa_id = credit.normalize_phone(phone)
        exists = wa_id and session.scalar(
            select(Contact.id).where(Contact.business_id == business.id, Contact.wa_id == wa_id))
        if not wa_id or exists or not name:
            skipped.append(name or phone)
            continue
        credit.create_contact(session, business, name, wa_id, "contact_card")
        added.append(name)
    msg = f"📇 Saved: {', '.join(added)}." if added else "No new contacts saved."
    if skipped:
        msg += f"\nSkipped (already saved or not a valid Indian mobile): {', '.join(skipped)}."
    say(msg)


def _statement(session, ob, business, cmd, contact, now, say):
    entries = credit.effective_entries(session, contact)
    age = credit.ageing(entries, ist_today(now))
    lines = [f"*{contact.name}*" + (f" · +{contact.wa_id}" if contact.wa_id else ""), _bal_line(age.total)]
    if contact.credit_limit_paise:
        lines.append(f"Credit limit: {format_inr(contact.credit_limit_paise)}")
    if entries:
        lines.append("\nLast entries:")
        for e in entries[-8:]:
            sign = "+" if e.amount_paise > 0 else "−"
            word = "credit" if e.amount_paise > 0 else "paid"
            lines.append(f"{fmt_date(e.created_at)}  {sign}{format_inr(abs(e.amount_paise))} {word}"
                         + (f" · {e.note}" if e.note else ""))
    if age.total > 0 and age.oldest_unpaid:
        old = {k: v for k, v in age.buckets.items() if v and k != "0-30"}
        lines.append(f"\nOldest unpaid since {fmt_date(age.oldest_unpaid)}"
                     + ("".join(f"\n• {k} days: {format_inr(v)}" for k, v in old.items()) if old else ""))
    body = "\n".join(lines)
    if age.total > 0 and contact.can_message:
        ob.buttons(business.owner_wa_id, body, [(f"remind:{contact.id}", "Send reminder")], business.id)
    else:
        say(body)


def _dues(session, ob, business, cmd, contact, now, say):
    all_dues = credit.dues(session, business, now)
    if not all_dues:
        say("Nobody owes you anything right now. 🎉")
        return
    total = sum(d.balance for d in all_dues)
    today = ist_today(now)
    lines = [f"*Dues: {format_inr(total)}* from {len(all_dues)} customer{'s' if len(all_dues) > 1 else ''}\n"]
    for i, d in enumerate(all_dues[:25], 1):
        days = (today - d.oldest_unpaid).days if d.oldest_unpaid else 0
        flag = " ⚠️" if days > 60 else ""
        lines.append(f"{i}. {d.contact.name} — {format_inr(d.balance)} · {days}d{flag}")
    if len(all_dues) > 25:
        lines.append(f"…and {len(all_dues) - 25} more")
    lines.append("\nSend a name to see their account, or *remind <name>*.")
    say("\n".join(lines))


def _summary(session, ob, business, cmd, contact, now, say):
    say(summary_text(session, business, ist_today(now)))


def summary_text(session: Session, business: Business, day) -> str:
    s = credit.day_summary(session, business, day)
    return (f"📊 *{business.name} — {day.strftime('%d %b')}*\n"
            f"Given on credit today: {format_inr(s.credit_given)}\n"
            f"Collected today: {format_inr(s.collected)}\n"
            f"Total dues: {format_inr(s.total_dues)} from {s.customers_owing} customers")


def _set_upi(session, ob, business, cmd: C.SetUpi, contact, now, say):
    business.upi_vpa = cmd.vpa
    say(f"✅ UPI ID saved: *{cmd.vpa}*\nPayment reminders will now include a *Pay now* button that "
        "opens the customer's UPI app. Money goes straight to you.")


def _limit(session, ob, business, cmd: C.Limit, contact, now, say):
    contact.credit_limit_paise = cmd.amount
    bal = credit.balance(session, contact)
    warn = f"\n⚠️ Already over the limit (owes {format_inr(bal)})." if bal > cmd.amount else ""
    say(f"✅ Credit limit for *{contact.name}*: {format_inr(cmd.amount)}.{warn}")


def _remind(session, ob, business, cmd: C.Remind, contact, now, say):
    if cmd.when is not None:
        if not contact.can_message or not business.upi_vpa:
            reason = "no_upi" if contact.can_message else (
                "no_number" if not contact.wa_id else "opted_out" if contact.opted_out_at else "no_consent")
            say(reason_text(reason, contact))
            return
        schedule(session, business, "customer_reminder", cmd.when, {"contact_id": contact.id})
        say(f"⏰ I'll remind *{contact.name}* on {fmt_when(cmd.when)}.")
        return
    result = send_payment_reminder(session, ob, business, contact, now)
    if result == "sent":
        say(f"📤 Reminder sent to *{contact.name}* for {format_inr(credit.balance(session, contact))} "
            "with a UPI pay link.")
    elif result == "scheduled":
        say(f"🌙 It's late, so I'll send *{contact.name}*'s reminder at 9 am.")
    else:
        say(reason_text(result, contact))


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


def _promise(session, ob, business, cmd: C.Promise, contact, now, say):
    bal = credit.balance(session, contact)
    if bal <= 0:
        say(f"*{contact.name}* has nothing pending, so there's no promise to track.")
        return
    _, reminded = record_promise(session, business, contact, cmd.when, now)
    tail = " I'll send them a reminder that morning." if reminded else ""
    say(f"📝 Noted: *{contact.name}* will pay {format_inr(bal)} by {fmt_date(cmd.when)}.{tail}")


def _owner_task(session, ob, business, cmd: C.OwnerTask, contact, now, say):
    schedule(session, business, "owner_task", cmd.when, {"text": cmd.text})
    say(f"⏰ OK, I'll remind you on {fmt_when(cmd.when)}: _{cmd.text}_")


def _bill(session, ob, business, cmd: C.Bill, contact, now, say):
    hint = ""
    if contact is None:
        contact = credit.create_contact(session, business, cmd.name)
        hint = _new_contact_hint(contact)
    bill = bills.create_bill(session, business, contact,
                             [{"name": i.name, "qty": i.qty, "price": i.price} for i in cmd.items], cmd.paid)
    pdf = bills.render_pdf(business, contact, bill, now)
    filename = f"Bill-{bill.number}.pdf"
    status = "Paid" if bill.paid else f"Added to credit. {_bal_line(credit.balance(session, contact))}"
    ob.document(business.owner_wa_id, pdf, filename,
                f"🧾 Bill {bill.number} · {contact.name} · {format_inr(bill.total_paise)}\n{status}", business.id)
    if contact.can_message:
        ob.template(contact.wa_id, "bill_document",
                    [contact.name, str(bill.number), business.name or "your shop", format_inr(bill.total_paise)],
                    business.id, contact.language, document=(pdf, filename))
        say(f"📤 Bill sent to {contact.name} on WhatsApp.{hint}")
    elif hint:
        say(hint.strip())


def _undo(session, ob, business, cmd, contact, now, say):
    entry = credit.undo_last(session, business, now)
    if entry is None:
        say("Nothing to undo from the last 24 hours.")
        return
    c = session.get(Contact, entry.contact_id)
    word = "credit" if entry.amount_paise > 0 else "payment"
    say(f"↩️ Cancelled: *{c.name}* {format_inr(abs(entry.amount_paise))} {word}.\n"
        f"{_bal_line(credit.balance(session, c))}")


HANDLERS = {
    C.Help: _help, C.Unknown: _unknown, C.Ledger: _ledger, C.AddContact: _add_contact, C.Statement: _statement,
    C.Dues: _dues, C.Summary: _summary, C.SetUpi: _set_upi, C.Limit: _limit, C.Remind: _remind,
    C.Promise: _promise, C.OwnerTask: _owner_task, C.Bill: _bill, C.Undo: _undo,
}


# ---------------- owner buttons ----------------

def _button(session, ob, business, reply_id: str, now, say) -> None:
    action, _, arg = reply_id.partition(":")
    if action == "pick":
        if not business.pending:
            say("That choice has expired. Please send the command again.")
            return
        cmd = C.from_dict(business.pending)
        business.pending = None
        if arg == "new":
            if not isinstance(cmd, CREATES_CONTACT):
                say("Please send the command again.")
                return
            contact = None  # CREATES_CONTACT handlers create the customer themselves
        else:
            contact = session.get(Contact, int(arg))
            if contact is None or contact.business_id != business.id:
                say("That customer wasn't found.")
                return
        HANDLERS[type(cmd)](session, ob, business, cmd, contact, now, say)
    elif action == "remind":
        contact = session.get(Contact, int(arg))
        if contact and contact.business_id == business.id:
            _remind(session, ob, business, C.Remind(contact.name), contact, now, say)
    elif action in ("confirm", "deny"):
        _confirm_payment(session, business, arg, action == "confirm", say)
    else:
        say(PACKS[business.segment or "retail"].help)


def _confirm_payment(session, business, token: str, ok: bool, say) -> None:
    link = session.scalar(select(PayLink).where(PayLink.token == token, PayLink.business_id == business.id))
    if link is None or link.status != "claimed":
        say("This payment was already handled.")
        return
    contact = session.get(Contact, link.contact_id)
    if not ok:
        link.status = "denied"
        say(f"OK, not recorded. *{contact.name}* still owes {format_inr(credit.balance(session, contact))}.")
        return
    link.status = "confirmed"
    bal = credit.balance(session, contact)
    if bal <= 0:
        say(f"*{contact.name}*'s account is already settled, so I didn't record it again.")
        return
    amount = min(link.amount_paise, bal)
    credit.add_entry(session, business, contact, "payment", amount, "UPI (confirmed)")
    say(f"✅ Recorded: *{contact.name}* paid {format_inr(amount)}.\n{_bal_line(credit.balance(session, contact))}")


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
        lines.append(f"• {c.name}: " + ("paid ✔️" if bal <= 0 else f"still owes {format_inr(bal)} ✗"))
    return lines
