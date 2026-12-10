"""Commands the founder sends from FOUNDER_WA_ID. English only (internal tool); anything sent on to an owner comes
from strings.py in the owner's language. Text that is not a founder command falls through to the normal bot, so
the founder can also run a test shop from the same number."""

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.billing import plans
from app.billing.costs import month_cost
from app.bot.outbox import Outbox
from app.config import get_settings
from app.founder.brief import brief_text
from app.i18n import tr
from app.models import Approval, Business, SupportTicket
from app.money import format_inr

HELP = ("*Founder console*\n"
        "approvals · approve <id> [note] · reject <id> <reason>\n"
        "tickets · ticket <id> · reply <ticket> <text> · close <ticket>\n"
        "pause <business> [reason] · resume <business> · cost <business> · brief")

COMMANDS = [
    (re.compile(r"^(?:admin|founder help)$", re.I), "help"),
    (re.compile(r"^approvals$", re.I), "approvals"),
    (re.compile(r"^approve #?(\d+)(?:\s+(.+))?$", re.I | re.S), "approve"),
    (re.compile(r"^reject #?(\d+)\s+(.+)$", re.I | re.S), "reject"),
    (re.compile(r"^tickets$", re.I), "tickets"),
    (re.compile(r"^ticket #?(\d+)$", re.I), "ticket"),
    (re.compile(r"^reply #?(\d+)\s+(.+)$", re.I | re.S), "reply"),
    (re.compile(r"^close #?(\d+)$", re.I), "close"),
    (re.compile(r"^pause #?(\d+)(?:\s+(.+))?$", re.I | re.S), "pause"),
    (re.compile(r"^resume #?(\d+)$", re.I), "resume"),
    (re.compile(r"^brief$", re.I), "brief"),
    (re.compile(r"^cost #?(\d+)$", re.I), "cost"),
]


def is_founder(wa_id: str) -> bool:
    founder = get_settings().founder_wa_id
    return bool(founder) and wa_id == founder


def handle(session: Session, ob: Outbox, wa_id: str, text: str, now: datetime) -> bool:
    """True if the text was a founder command (and was answered)."""
    text = text.strip()
    for rx, name in COMMANDS:
        m = rx.match(text)
        if m:
            reply = globals()[f"_{name}"](session, ob, now, *m.groups())
            session.commit()
            ob.text(wa_id, reply)
            session.commit()
            return True
    return False


def _help(session, ob, now) -> str:
    return HELP


def _owner(session: Session, business_id: int) -> Business | None:
    return session.get(Business, business_id)


def _label(b: Business | None) -> str:
    return f"{b.name or '?'} (#{b.id}, +{b.owner_wa_id})" if b else "?"


def _approvals(session, ob, now) -> str:
    rows = session.scalars(select(Approval).where(Approval.status == "open").order_by(Approval.id)).all()
    if not rows:
        return "No open approvals."
    return "*Open approvals*\n" + "\n".join(
        f"#{a.id} {a.kind} — {_label(_owner(session, a.business_id))}: {a.summary}" for a in rows[:20])


def _decide(session: Session, ob: Outbox, now: datetime, approval_id: str, ok: bool, text: str | None) -> str:
    a = session.get(Approval, int(approval_id))
    if a is None:
        return f"No approval #{approval_id}."
    if a.status != "open":
        return f"Approval #{a.id} is already {a.status}."
    a.status, a.note, a.decided_at = ("approved" if ok else "rejected"), (text or None), now
    if a.ticket_id and (t := session.get(SupportTicket, a.ticket_id)):
        t.status = "closed"
    b = _owner(session, a.business_id)
    kind = tr(f"kind_{a.kind}", b.language)
    if ok:
        ob.notify_owner(b, tr("approval_approved", b.language, kind=kind, note=f"\n{text}" if text else ""))
        todo = {"refund": " Do the refund yourself in the Razorpay dashboard: the bot never moves money.",
                "discount": " Apply it yourself (Razorpay offer or plan change)."}.get(a.kind, "")
        return f"Approved #{a.id}; {b.name} told.{todo}"
    ob.notify_owner(b, tr("approval_rejected", b.language, kind=kind, reason=text))
    return f"Rejected #{a.id}; {b.name} told."


def _approve(session, ob, now, approval_id, note=None) -> str:
    return _decide(session, ob, now, approval_id, True, note)


def _reject(session, ob, now, approval_id, reason) -> str:
    return _decide(session, ob, now, approval_id, False, reason)


def _tickets(session, ob, now) -> str:
    rows = session.scalars(select(SupportTicket).where(
        SupportTicket.status == "open", SupportTicket.needs_founder.is_(True)).order_by(SupportTicket.id)).all()
    if not rows:
        return "No open tickets for you."
    return "*Open tickets*\n" + "\n".join(
        f"#{t.id} {t.category} — {_label(_owner(session, t.business_id))}: {t.summary}" for t in rows[:20])


def _ticket(session, ob, now, ticket_id) -> str:
    t = session.get(SupportTicket, int(ticket_id))
    if t is None:
        return f"No ticket #{ticket_id}."
    b = _owner(session, t.business_id)
    return (f"*Ticket #{t.id}* {t.category} ({t.status})\n{_label(b)}, plan {b.plan}, {b.segment}, {b.city}\n"
            f"{t.summary}\n{(t.details or '')[:800]}")


def _reply(session, ob, now, ticket_id, text) -> str:
    t = session.get(SupportTicket, int(ticket_id))
    if t is None:
        return f"No ticket #{ticket_id}."
    b = _owner(session, t.business_id)
    ob.notify_owner(b, tr("team_reply", b.language, text=text.strip()))
    return f"Sent to {b.name}. *close {t.id}* when done."


def _close(session, ob, now, ticket_id) -> str:
    t = session.get(SupportTicket, int(ticket_id))
    if t is None:
        return f"No ticket #{ticket_id}."
    t.status = "closed"
    return f"Closed #{t.id}."


def _pause(session, ob, now, business_id, reason=None) -> str:
    b = _owner(session, int(business_id))
    if b is None:
        return f"No business #{business_id}."
    b.paused, b.paused_reason = True, (reason or "")[:200] or None
    return f"Paused {_label(b)}: nothing goes to its customers. *resume {b.id}* to undo."


def _resume(session, ob, now, business_id) -> str:
    b = _owner(session, int(business_id))
    if b is None:
        return f"No business #{business_id}."
    b.paused, b.paused_reason = False, None
    return f"Resumed {_label(b)}."


def _cost(session, ob, now, business_id) -> str:
    b = _owner(session, int(business_id))
    if b is None:
        return f"No business #{business_id}."
    c = month_cost(session, b, now)
    rs = lambda p: format_inr(p).removesuffix(".00")  # noqa: E731
    used = {k: "{} of {}".format(*plans.usage(session, b, k, now)) for k in ("reminder", "broadcast", "ai")}
    return (f"*{_label(b)}* — plan {b.plan}, this month (estimate)\n"
            f"WhatsApp {rs(c.whatsapp)} · AI {rs(c.ai)} · voice {rs(c.voice)} = *{rs(c.total)}*\n"
            f"Revenue {rs(c.revenue)} · margin {rs(c.revenue - c.total)}\n"
            f"Used: reminders/bills {used['reminder']}, offers {used['broadcast']}, AI+voice {used['ai']}")


def _brief(session, ob, now) -> str:
    return brief_text(session, now)
