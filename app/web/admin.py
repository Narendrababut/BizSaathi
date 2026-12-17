"""Founder admin web (/admin). Login = founder WhatsApp number + code + PIN. Reuses the founder console logic so
WhatsApp and web decisions behave the same. English only (founder-facing; see CLAUDE.md invariant 10)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.billing.costs import all_costs
from app.bot.outbox import Outbox
from app.db import get_session
from app.founder import console
from app.founder.brief import brief_text, mrr_paise
from app.models import Approval, Business, SupportTicket
from app.web.deps import Viewer, audit, back, csrf_ok, fail, founder_viewer, get_now, render
from app.whatsapp.webhook import get_wa_client

router = APIRouter(prefix="/admin", tags=["admin"])


async def founder_post(v: Viewer = Depends(csrf_ok)) -> Viewer:
    return founder_viewer(v)


@router.get("")
def admin_home(request: Request, v: Viewer = Depends(founder_viewer), db: Session = Depends(get_session),
               now: datetime = Depends(get_now)):
    paying, mrr = mrr_paise(db, now)
    costs = sorted(all_costs(db, now), key=lambda bc: bc[1].revenue - bc[1].total)
    approvals = db.scalars(select(Approval).where(Approval.status == "open").order_by(Approval.id)).all()
    tickets = db.scalars(select(SupportTicket).where(SupportTicket.status == "open")
                         .order_by(SupportTicket.id.desc()).limit(30)).all()
    names = {b.id: b.name or f"#{b.id}" for b in db.scalars(select(Business))}
    return render(request, "admin.html", v, paying=paying, mrr=mrr, costs=costs, approvals=approvals,
                  tickets=tickets, names=names, brief=brief_text(db, now))


@router.post("/approvals/{approval_id}")
def decide(approval_id: int, decision: str = Form(...), note: str = Form(""), v: Viewer = Depends(founder_post),
           db: Session = Depends(get_session), now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    if decision == "reject" and not note.strip():
        raise fail("/admin", "A reason is needed to reject.")
    msg = console._decide(db, Outbox(db, wa, now), now, str(approval_id), decision == "approve", note.strip() or None)
    audit(db, v, f"approval_{decision}", f"#{approval_id}", now)
    db.commit()
    raise back("/admin", msg)


@router.post("/business/{business_id}/{action}")
def pause_resume(business_id: int, action: str, reason: str = Form(""), v: Viewer = Depends(founder_post),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    ob = Outbox(db, wa, now)
    if action == "pause":
        msg = console._pause(db, ob, now, business_id, reason.strip() or None)
    elif action == "resume":
        msg = console._resume(db, ob, now, business_id)
    else:
        raise back("/admin")
    audit(db, v, action, f"business {business_id}", now)
    db.commit()
    raise back("/admin", msg.replace("*", ""))
