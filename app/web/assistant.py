"""The assistant box (/app/assistant): the owner or staff types or speaks a request; app/agent answers it with the
app's own tools. Anything that would save, change or send comes back as a card with a confirm button, which posts to
the SAME endpoint the normal page uses (credit-book entry, reminder) or opens the normal form filled in (bill,
purchase). Price changes have their own small endpoint, owner only. Only shown when AI is on (AI_ENABLED).
One `ai` unit of the plan per question; every API call metered."""

import json
from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import assistant
from app.agent.tools import Proposal
from app.ai import bill_photo
from app.ai.claude import AIError
from app.billing import plans
from app.db import get_session
from app.engines import credit
from app.models import Contact, Item
from app.money import format_inr, parse_amount
from app.web.deps import Viewer, audit, back, fail, get_now, render, shop_ai_client, shop_viewer, viewer
from app.web.pages import owner_post, sales_form_from_draft, shop_post

router = APIRouter(prefix="/app", tags=["web-assistant"])
MAX_HISTORY_CHARS = 6000


def get_agent_ai(v: Viewer = Depends(viewer)):
    """None unless the server has AI and this shop switched it on (the assistant is then hidden). Overridden in
    tests."""
    return shop_ai_client(v)


def _history(raw: str) -> list[assistant.Turn]:
    """Earlier turns, carried in a hidden field (the person's own text and our answers: nothing secret)."""
    try:
        rows = json.loads(raw[:MAX_HISTORY_CHARS]) if raw else []
    except ValueError:
        return []
    if not isinstance(rows, list):
        return []
    return [assistant.Turn(str(r.get("q", ""))[:500], str(r.get("a", ""))[:1500])
            for r in rows[-assistant.MAX_HISTORY:] if isinstance(r, dict)]


def _cards(db: Session, v: Viewer, proposals: list[Proposal]) -> list[dict]:
    """What each card shows, worked out here from checked values (never text written by the AI)."""
    out = []
    for p in proposals:
        d = dict(p.data)
        if p.kind == "entry":
            if d.get("contact_id"):
                c = db.get(Contact, d["contact_id"])
                d["balance"] = credit.balance(db, c) if c and c.business_id == v.business.id else 0
            d["amount_text"] = _rupees(d["amount_paise"])
        if p.kind in ("sale", "purchase"):  # shown with Indian commas; the form gets the plain numbers
            d["lines"] = [{**ln, "shown": format_inr(parse_amount(ln["rate"]) or 0) if ln.get("rate") else ""}
                          for ln in d.get("lines", [])]
            d["total_shown"] = format_inr(parse_amount(d["total"]) or 0) if d.get("total") else ""
        if p.kind == "price":
            d["price_text"] = _rupees(d["new_paise"])
        out.append({"kind": p.kind, "d": d, "payload": json.dumps(p.data, ensure_ascii=False)})
    return out


def _rupees(paise: int) -> str:
    return f"{paise // 100}" if paise % 100 == 0 else f"{paise // 100}.{paise % 100:02d}"


def _page(request: Request, v: Viewer, **ctx):
    return render(request, "assistant.html", v, tab="home", **ctx)


@router.get("/assistant")
def assistant_page(request: Request, v: Viewer = Depends(shop_viewer), ai=Depends(get_agent_ai)):
    if ai is None:
        raise back("/app/voice")
    return _page(request, v, turns=[], history="")


@router.post("/assistant")
def assistant_ask(request: Request, text: str = Form(""), history: str = Form(""), v: Viewer = Depends(shop_post),
                  db: Session = Depends(get_session), now: datetime = Depends(get_now), ai=Depends(get_agent_ai)):
    return answer_page(request, v, db, now, ai, text, _history(history))


def answer_page(request: Request, v: Viewer, db: Session, now: datetime, ai, text: str,
                turns: list[assistant.Turn] | None = None):
    """Also used by /app/voice when our own parser didn't understand what was said."""
    if ai is None:
        raise back("/app/voice")
    turns = list(turns or [])
    question = " ".join((text or "").split())[:assistant.MAX_QUESTION]
    if not question:
        return _page(request, v, turns=turns, history=_dump(turns))
    allowed, _ = plans.consume(db, v.business, "ai", now)
    if not allowed:
        db.commit()
        return _page(request, v, turns=turns, history=_dump(turns), asked=question, error=v.t("asst_limit"))
    try:
        ans = assistant.ask(db, v.business, ai, question, now, v.is_owner, turns)
    except AIError:
        db.commit()  # keep the usage count and what the calls cost (the tools never change data)
        return _page(request, v, turns=turns, history=_dump(turns), asked=question, error=v.t("asst_failed"))
    audit(db, v, "assistant", f"{question[:150]} -> {','.join(ans.tools_used)[:140]}", now)
    db.commit()  # usage count, AI cost, audit line (the tools never change data)
    turns.append(assistant.Turn(question, ans.text))
    return _page(request, v, turns=turns, history=_dump(turns), cards=_cards(db, v, ans.proposals))


def _dump(turns: list[assistant.Turn]) -> str:
    return json.dumps([{"q": t.question, "a": t.answer} for t in turns[-assistant.MAX_HISTORY:]], ensure_ascii=False)


def _payload(raw: str) -> dict:
    try:
        data = json.loads(raw[:20000])
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise HTTPException(400, "Bad card")
    return data


def _raw_draft(kind: str, party: str, lines: list, total: str = "", paid: bool = False) -> dict:
    """The card's lines in the same shape as a bill read from a photo, so the same form-filling code is used.
    Every number is parsed again by bill_photo.to_draft (the card is just form data from the browser)."""
    blank = {"code": "", "hsn": "", "unit": "", "discount": "", "gst_rate": ""}
    items = [{**blank, "name": str(ln.get("name", ""))[:80], "qty": str(ln.get("qty", "1"))[:12],
              "rate": str(ln.get("rate", ""))[:16]} for ln in lines[:60] if isinstance(ln, dict)]
    return {"kind": kind, "party": {"name": party[:80], "company": "", "phone": "", "email": "", "gstin": "",
                                    "address": ""},
            "items": items, "total": total[:16], "paid": paid, "doc_no": "", "doc_date": "", "ref_no": ""}


@router.post("/assistant/open")
def assistant_open(request: Request, kind: str = Form(...), payload: str = Form(...), v: Viewer = Depends(shop_post),
                   db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """A card's button: open the normal form filled in (bill, purchase) or the customer pick list. Saves nothing."""
    data = _payload(payload)
    lines = data.get("lines") if isinstance(data.get("lines"), list) else []
    note = v.t("asst_check")
    if kind == "sale":
        d = bill_photo.to_draft(_raw_draft("sales", str(data.get("customer") or ""), lines,
                                           paid=data.get("paid") is True), rate_later=True)
        cid = data.get("contact_id")
        c = db.get(Contact, cid) if isinstance(cid, int) else None
        if c is not None and c.business_id == v.business.id:
            d.party = c.name
        return sales_form_from_draft(request, v, db, now, d, first_note=note)
    if kind == "purchase":
        if not v.is_owner:
            raise HTTPException(403, v.t("owner_only"))
        from app.web.purchases import purchase_form_from_draft

        d = bill_photo.to_draft(_raw_draft("purchase", str(data.get("supplier") or ""), lines,
                                           str(data.get("total") or "")), rate_later=True)
        return purchase_form_from_draft(request, v, now, d, db, first_note=note)
    if kind == "pick":  # udhaar / payment for a name we couldn't match: the same pick list as voice
        paise = data.get("amount_paise")
        if data.get("kind") not in ("credit", "payment") or not isinstance(paise, int) or paise <= 0:
            raise HTTPException(400, "Bad card")
        ids = [i for i in (data.get("picks") or []) if isinstance(i, int)][:3]
        picks = [c for c in db.scalars(select(Contact).where(Contact.business_id == v.business.id,
                                                             Contact.id.in_(ids)))] if ids else []
        entry = {"kind": data["kind"], "amount": _rupees(paise), "note": str(data.get("note") or "")[:200],
                 "shown": format_inr(paise)}
        return render(request, "voice_pick.html", v, tab="customers", heard="", picks=picks, entry=entry,
                      new_name=str(data.get("customer") or "")[:80])
    raise HTTPException(400, "Bad card")


@router.post("/assistant/price")
def assistant_price(item_id: int = Form(...), price: str = Form(...), v: Viewer = Depends(owner_post),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """The owner confirmed a new selling price on a card."""
    it = db.get(Item, item_id)
    if it is None or it.business_id != v.business.id:
        raise fail("/app/assistant", v.t("not_found"))
    paise = parse_amount(price)
    if not paise:
        raise fail(f"/app/items/{it.id}", v.t("bad_amount"))
    old = it.price_paise
    it.price_paise = paise
    audit(db, v, "item_price", f"{it.name}: {format_inr(old) if old else '-'} -> {format_inr(paise)} (assistant)", now)
    db.commit()
    raise back(f"/app/items/{it.id}", v.t("asst_price_done", name=it.name, price=format_inr(paise)))
