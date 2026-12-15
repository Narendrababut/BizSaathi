"""Voice control: the 🎤 button in the header (app.js) sends what the owner said here; typing works too.
Nothing is saved from this page. Entries open a confirm screen whose Yes posts to the normal entry form; bills open
the normal New bill form filled in; everything else just opens a page (invariant 9: voice changes need a Yes).
Every lookup is scoped to v.business.id (invariant 2)."""

import re
from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot import commands as C
from app.db import get_session
from app.engines import credit, voice
from app.models import Contact, Item
from app.money import format_inr
from app.translit import is_latin, sounds_like
from app.web.deps import Viewer, back, get_now, render, shop_viewer
from app.web.pages import _bill_form, _rupees, shop_post

router = APIRouter(prefix="/app", tags=["web-voice"])
SPEECH_LANG = {"en": "en-IN", "hi": "hi-IN", "ta": "ta-IN", "te": "te-IN"}


@router.get("/voice")
def voice_page(request: Request, v: Viewer = Depends(shop_viewer)):
    return render(request, "voice.html", v, tab="more", heard="")


@router.post("/voice")
def voice_do(request: Request, text: str = Form(""), v: Viewer = Depends(shop_post),
             db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    heard = voice._clean(text)
    intent = voice.understand(heard, now)
    if intent.kind == "empty":
        return render(request, "voice.html", v, tab="more", heard="")
    if intent.kind == "page":
        raise back(intent.path)
    if intent.kind == "where":
        from urllib.parse import quote

        raise back(f"/app/find?q={quote(intent.query)}")
    if intent.kind == "search":
        return _search(request, v, db, intent, heard)
    if parts := voice.bill_parts(heard):
        return _spoken_bill(request, v, db, parts, heard, now)
    return _command(request, v, db, intent.cmd, heard)


def _spoken_bill(request, v, db, parts, heard: str, now: datetime):
    """'bill Ramesh Kumar sugar 2 x 45 rice 1 x 60': the longest run of first words that is a customer's name is
    the customer; the rest are the lines. No known name -> the first word is the (new) customer's name."""
    word, words = parts
    split = 1
    for n in range(min(len(words), 4), 1, -1):  # longest known name first; one word is the default anyway
        if credit.resolve_contact(db, v.business, " ".join(words[:n])).status == "found":
            split = n
            break
    name, rest = " ".join(words[:split]), " ".join(words[split:])
    if not rest:  # "bill Ramesh": empty form for that customer
        return _bill(request, v, db, C.Bill(name), heard)
    rest = re.sub(r"(\d)\s+(?!(?:x|kg|g|gm|l|ltr|pc|pcs|nos|rs|rupees?|paid|cash)\b)(?=[^\d\s])", r"\1, ", rest,
                  flags=re.IGNORECASE)  # "sugar 2 x 45 rice 1 x 60" -> "..45, rice.."
    cmd = C.parse(f"{word} {name}: {rest}", now)
    return _bill(request, v, db, cmd if isinstance(cmd, C.Bill) else C.Bill(name), heard)


def _go(path: str):
    return back(path)


def _not_understood(request, v, heard, reason="voice_didnt_get", **kw):
    return render(request, "voice.html", v, tab="more", heard=heard, error=v.t(reason, **kw))


def _search(request, v, db, intent: voice.Intent, heard: str):
    from urllib.parse import quote

    q = intent.query
    if intent.target != "item":
        names = [c.name for c in _customers(db, v)]
        hits = [n for n in names if q.lower() in n.lower()]
        if not hits and not is_latin(q):  # "रमेश खोजो" -> Ramesh
            hits = sounds_like(q, names, limit=1)
            q = hits[0] if hits else q
        if hits or intent.target == "customer":
            raise back(f"/app/customers?q={quote(q)}")
    items = db.scalars(select(Item.name).where(Item.business_id == v.business.id, Item.active.is_(True))).all()
    hits = [n for n in items if q.lower() in n.lower()]
    if not hits and not is_latin(q):
        hits = sounds_like(q, list(items), limit=1)
        q = hits[0] if hits else q
    if hits or intent.target == "item":
        raise back(f"/app/items?q={quote(q)}")
    return _not_understood(request, v, heard, "voice_nothing_found", q=intent.query)


def _customers(db: Session, v: Viewer) -> list[Contact]:
    return db.scalars(select(Contact).where(Contact.business_id == v.business.id)).all()


def _find(db: Session, v: Viewer, name: str) -> tuple[Contact | None, list[Contact]]:
    """(the customer, None) when sure; else (None, up to 3 candidates to pick from). Spoken Hindi/Tamil/Telugu
    names are matched to Latin-script names by sound, but only ever offered as a choice."""
    res = credit.resolve_contact(db, v.business, name)
    if res.status == "found":
        return res.contact, []
    picks = list(res.candidates or [])
    if len(picks) < 3:
        contacts = _customers(db, v)
        by_name = {c.name: c for c in contacts}
        for n in sounds_like(name, list(by_name)):
            if by_name[n] not in picks:
                picks.append(by_name[n])
    return None, picks[:3]


def _command(request, v, db, cmd: C.Cmd, heard: str):
    if isinstance(cmd, (C.Dues, C.Overdue)):
        raise _go("/app/customers")
    if isinstance(cmd, C.Summary):
        raise _go("/app")
    if isinstance(cmd, (C.PlanInfo, C.Upgrade, C.PayPlan, C.BuyTopup)):
        raise _go("/app/plan")
    if isinstance(cmd, C.Leads):
        raise _go("/app/leads")
    if isinstance(cmd, C.PriceList) and not cmd.text:
        raise _go("/app/pricelist")
    if isinstance(cmd, C.Help):
        return render(request, "voice.html", v, tab="more", heard=heard)
    if isinstance(cmd, C.AddContact):
        from app.engines.gst import STATES

        return render(request, "customer_new.html", v, tab="customers", states=STATES, nm=cmd.name,
                      phone=cmd.phone)
    if isinstance(cmd, C.Ledger):
        return _ledger(request, v, db, cmd, heard)
    if isinstance(cmd, C.Bill):
        return _bill(request, v, db, cmd, heard)
    if isinstance(cmd, (C.Statement, C.Remind, C.Promise, C.Limit)):
        if isinstance(cmd, C.Statement) and not cmd.explicit and not _customers(db, v):
            return _not_understood(request, v, heard)
        c, picks = _find(db, v, cmd.name)
        if c is None and len(picks) == 1:  # only opens a page: one likely customer is enough
            c = picks[0]
        if c is not None:
            raise _go(f"/app/customers/{c.id}")
        if picks:
            return render(request, "voice_pick.html", v, tab="customers", heard=heard, picks=picks, entry=None)
        if isinstance(cmd, C.Statement) and not cmd.explicit:
            return _not_understood(request, v, heard)
        return _not_understood(request, v, heard, "voice_no_customer", name=cmd.name)
    return _not_understood(request, v, heard)


def _ledger(request, v, db, cmd: C.Ledger, heard: str):
    entry = {"kind": cmd.kind, "amount": _rupees(cmd.amount), "note": cmd.note[:200], "shown": format_inr(cmd.amount)}
    c, picks = _find(db, v, cmd.name)
    if c is None and not picks:
        return render(request, "voice_pick.html", v, tab="customers", heard=heard, picks=[], entry=entry,
                      new_name=cmd.name)
    if c is None:
        return render(request, "voice_pick.html", v, tab="customers", heard=heard, picks=picks, entry=entry,
                      new_name=cmd.name)
    return render(request, "voice_confirm.html", v, tab="customers", heard=heard, c=c, entry=entry,
                  balance=credit.balance(db, c))


def _bill(request, v, db, cmd: C.Bill, heard: str):
    selected, new_name = None, ""
    c, picks = _find(db, v, cmd.name)
    if c is not None:
        selected = c.id
    elif len(picks) == 1:
        selected = picks[0].id
    else:
        new_name = cmd.name
    rows = [{"name": i.name, "qty": i.qty, "rate": _rupees(i.price), "hsn": i.hsn, "unit": i.unit, "disc": i.disc,
             "gst": f"{i.gst_bp / 100:g}" if i.gst_bp else ""} for i in cmd.items]
    notes = [v.t("voice_check_bill", heard=heard)]
    return _bill_form(request, v, db, selected=selected, new_name=new_name, rows=rows, paid=cmd.paid, notes=notes)


@router.post("/voice/pick/{contact_id:int}")
def voice_pick(request: Request, contact_id: int, kind: str = Form(""), amount: str = Form(""), note: str = Form(""),
               v: Viewer = Depends(shop_post), db: Session = Depends(get_session)):
    """The owner picked a customer from the list: show the same confirm screen (still nothing saved)."""
    from app.money import parse_amount

    c = db.get(Contact, contact_id)
    if c is None or c.business_id != v.business.id:
        raise back("/app/voice", v.t("not_found"))
    paise = parse_amount(amount)
    if kind not in ("credit", "payment") or not paise:
        raise back(f"/app/customers/{c.id}")
    entry = {"kind": kind, "amount": _rupees(paise), "note": note[:200], "shown": format_inr(paise)}
    return render(request, "voice_confirm.html", v, tab="customers", heard="", c=c, entry=entry,
                  balance=credit.balance(db, c))

