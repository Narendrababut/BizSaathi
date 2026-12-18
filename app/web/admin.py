"""Founder admin web (/admin). Login = founder WhatsApp number + code + PIN. Reuses the founder console logic so
WhatsApp and web decisions behave the same. English only (founder-facing; see CLAUDE.md invariant 10)."""

import re
from datetime import UTC, date, datetime

import segno
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.billing.costs import all_costs
from app.billing.plans import PAID
from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import IST, ist_today, to_ist
from app.db import get_session
from app.engines import referrals
from app.engines.credit import normalize_phone
from app.founder import console, growth, partners, social
from app.founder.brief import brief_text, mrr_paise
from app.models import Approval, Business, Partner, Prospect, SocialPost, SupportTicket
from app.money import parse_amount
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


# ---------------- growth: the road to the first paying shops (app/founder/growth.py) ----------------

def _day(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw.strip()) if raw.strip() else None
    except ValueError:
        return None


@router.get("/growth")
def growth_page(request: Request, stage: str = "", v: Viewer = Depends(founder_viewer),
                db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    f = growth.funnel(db, now)
    today = ist_today(now)
    q = select(Prospect).order_by(Prospect.next_on.is_(None), Prospect.next_on, Prospect.id.desc())
    if stage == "due":
        rows = growth.due(db, today)
    else:
        rows = db.scalars(q.where(Prospect.stage == stage) if stage in growth.STAGES else
                          q.where(Prospect.stage.in_(growth.OPEN))).all()
    prospects = [(p, {lang: growth.wa_link(p, growth.draft(p, lang=lang)) for lang in growth.DRAFT_LANGS},
                  {lang: growth.draft(p, lang=lang) for lang in growth.DRAFT_LANGS}) for p in rows[:200]]
    return render(request, "admin_growth.html", v, f=f, prospects=prospects, stage=stage, today=today,
                  counts=growth.stage_counts(db), due_n=len(growth.due(db, today)), stages=growth.STAGES,
                  labels=growth.STAGE_LABEL, sources=growth.PROSPECT_SOURCES, report=growth.weekly_text(db, now),
                  qr_sources=referrals.SOURCES, back_to="/admin")


@router.post("/prospects")
def prospect_add(name: str = Form(""), owner_name: str = Form(""), phone: str = Form(""), area: str = Form(""),
                 kind: str = Form(""), source: str = Form("visit"), lang: str = Form("ta"), next_on: str = Form(""),
                 note: str = Form(""), v: Viewer = Depends(founder_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    if not 2 <= len(name.strip()) <= 120:
        raise fail("/admin/growth#add", "Type the shop's name.")
    wa = normalize_phone(phone) if phone.strip() else None
    if phone.strip() and wa is None:
        raise fail("/admin/growth#add", "That mobile number doesn't look right (10 digits).")
    if wa and db.scalar(select(Prospect.id).where(Prospect.phone == wa)):
        raise fail("/admin/growth#add", "That number is already on the list.")
    p = Prospect(name=name.strip()[:120], owner_name=owner_name.strip()[:80] or None, phone=wa,
                 area=area.strip()[:80] or None, kind=kind.strip()[:40] or None,
                 source=source if source in growth.PROSPECT_SOURCES else "other",
                 lang=lang if lang in growth.DRAFT_LANGS else "ta", next_on=_day(next_on) or ist_today(now),
                 note=note.strip()[:500] or None, created_at=now, updated_at=now)
    if wa and (b := db.scalar(select(Business).where(Business.owner_wa_id == wa))):  # already a BizSaathi shop
        p.business_id, p.stage = b.id, "paying" if b.plan in PAID else "trial"
    db.add(p)
    audit(db, v, "prospect_added", p.name, now)
    db.commit()
    raise back("/admin/growth", f"Added {p.name}.")


@router.post("/prospects/{prospect_id}")
def prospect_update(prospect_id: int, stage: str = Form(""), next_on: str = Form(""), note: str = Form(""),
                    lang: str = Form(""), v: Viewer = Depends(founder_post), db: Session = Depends(get_session),
                    now: datetime = Depends(get_now)):
    p = db.get(Prospect, prospect_id)
    if p is None:
        raise fail("/admin/growth", "That shop is not on the list.")
    if stage in growth.STAGES:
        p.stage = stage
    p.next_on = None if stage in ("paying", "not_now") and not next_on.strip() else _day(next_on)
    p.note = note.strip()[:500] or None
    if lang in growth.DRAFT_LANGS:
        p.lang = lang
    p.updated_at = now
    audit(db, v, "prospect_updated", f"{p.name}: {p.stage}", now)
    db.commit()
    raise back("/admin/growth", f"Saved {p.name}.")


@router.get("/growth/qr")
def growth_qr(request: Request, src: str = "standee", tag: str = "", v: Viewer = Depends(founder_viewer)):
    came = referrals.clean(src, tag)
    base = get_settings().public_base_url.rstrip("/")
    url = f"{base}/?src={came.source or 'standee'}" + (f"&tag={came.tag}" if came.tag else "")
    qr = segno.make(url, error="m").svg_inline(scale=10, border=2)
    return render(request, "admin_standee.html", v, url=url, qr=qr, back_to="/admin/growth")


# ---------------- partners: agents / CA offices / dealers who bring shops (app/founder/partners.py) ----------------

@router.get("/partners")
def partners_page(request: Request, month: str = "", v: Viewer = Depends(founder_viewer),
                  db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    month = month if re.fullmatch(r"\d{4}-\d{2}", month or "") else to_ist(now).strftime("%Y-%m")
    rows = []
    for p in db.scalars(select(Partner).order_by(Partner.active.desc(), Partner.name)):
        n, amount, done = partners.payout_for(db, p, month)
        rows.append((p, partners.stats(db, p, now), n, amount, done))
    base = get_settings().public_base_url.rstrip("/")
    return render(request, "admin_partners.html", v, rows=rows, month=month, base=base, back_to="/admin/growth")


@router.post("/partners")
def partner_add(name: str = Form(""), code: str = Form(""), commission: str = Form(""), phone: str = Form(""),
                area: str = Form(""), note: str = Form(""), v: Viewer = Depends(founder_post),
                db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    if not 2 <= len(name.strip()) <= 80:
        raise fail("/admin/partners#add", "Type the partner's name.")
    c = partners.clean_code(code or name)
    if c is None:
        raise fail("/admin/partners#add", "The link name needs 2-30 letters or digits, e.g. kumar-madurai.")
    if db.scalar(select(Partner.id).where(Partner.code == c)):
        raise fail("/admin/partners#add", f"The link name {c} is taken. Pick another.")
    paise = parse_amount(commission) if commission.strip() else 0
    if paise is None or paise < 0:
        raise fail("/admin/partners#add", "Commission per paying shop must be an amount like 300.")
    wa = normalize_phone(phone) if phone.strip() else None
    if phone.strip() and wa is None:
        raise fail("/admin/partners#add", "That mobile number doesn't look right (10 digits).")
    p = partners.create(db, name, c, paise, phone=wa, area=area, note=note, now=now)
    audit(db, v, "partner_added", f"{p.name} ({p.code})", now)
    db.commit()
    raise back("/admin/partners", f"Added {p.name}. Send them their page link.")


@router.post("/partners/{partner_id}/paid")
def partner_paid(partner_id: int, month: str = Form(""), note: str = Form(""), v: Viewer = Depends(founder_post),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    p = db.get(Partner, partner_id)
    if p is None or not re.fullmatch(r"\d{4}-\d{2}", month):
        raise fail("/admin/partners", "That partner or month is not right.")
    row = partners.mark_paid(db, p, month, now, note)
    if row is None:
        raise back(f"/admin/partners?month={month}", "Nothing to mark: already paid or no paying shops that month.",
                   "info")
    audit(db, v, "partner_paid", f"{p.code} {month} {row.shops} shops {row.amount_paise}", now)
    db.commit()
    raise back(f"/admin/partners?month={month}", f"Marked {p.name} paid for {month}.")


@router.post("/partners/{partner_id}/active")
def partner_active(partner_id: int, v: Viewer = Depends(founder_post), db: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    p = db.get(Partner, partner_id)
    if p is None:
        raise fail("/admin/partners", "That partner is not on the list.")
    p.active = not p.active
    audit(db, v, "partner_on" if p.active else "partner_off", p.code, now)
    db.commit()
    raise back("/admin/partners", f"{p.name}: link {'on' if p.active else 'off'}.")


# ---------------- social: BizSaathi's own Facebook + Instagram posts (app/founder/social.py) ----------------

@router.get("/social")
def social_page(request: Request, v: Viewer = Depends(founder_viewer), db: Session = Depends(get_session),
                now: datetime = Depends(get_now)):
    upcoming = db.scalars(select(SocialPost).where(SocialPost.status.in_(("draft", "approved", "posting")))
                          .order_by(SocialPost.at).limit(40)).all()
    done = db.scalars(select(SocialPost).where(SocialPost.status.in_(("posted", "failed")))
                      .order_by(SocialPost.at.desc()).limit(60)).all()
    joined = social.signups(db, list(done))
    rows = [(p, *social.engagement(p), *joined.get(p.id, (0, 0))) for p in done]
    scores = sorted(social.theme_scores(db).items(), key=lambda t: -t[1][1])
    return render(request, "admin_social.html", v, upcoming=upcoming, rows=rows, scores=scores,
                  s=social.summary(db, now), on=social.opt(db, "on") == "1" or bool(social.channels()),
                  per_day=social.per_day(db), auto=social.auto(db), paused=social.paused(db),
                  hours=social.best_hours(db, social.per_day(db)), to_ist=to_ist, back_to="/admin/growth")


@router.get("/social/{post_id}.png")
def social_preview(post_id: int, v: Viewer = Depends(founder_viewer), db: Session = Depends(get_session)):
    p = db.get(SocialPost, post_id)
    if p is None or not p.image:
        raise HTTPException(404)
    return Response(p.image, media_type="image/png", headers={"Cache-Control": "private, max-age=600"})


@router.post("/social/settings")
def social_settings(per_day: str = Form("1"), auto: str = Form(""), paused: str = Form(""),
                    v: Viewer = Depends(founder_post), db: Session = Depends(get_session),
                    now: datetime = Depends(get_now)):
    was = social.per_day(db)
    first = social.opt(db, "on") != "1"
    social.set_opt(db, "on", "1")
    social.set_opt(db, "per_day", per_day if per_day in ("1", "2", "3") else "1")
    social.set_opt(db, "auto", "1" if auto else "0")
    social.set_opt(db, "paused", "1" if paused else "0")
    audit(db, v, "social_settings", f"per_day={per_day} auto={bool(auto)} paused={bool(paused)}", now)
    db.commit()
    made = social.replan(db, now) if first or social.per_day(db) != was else 0
    raise back("/admin/social", f"Saved.{f' Planned {made} posts.' if made else ''}")


@router.post("/social/plan")
def social_replan(v: Viewer = Depends(founder_post), db: Session = Depends(get_session),
                  now: datetime = Depends(get_now)):
    social.set_opt(db, "on", "1")
    made = social.replan(db, now)
    audit(db, v, "social_replan", str(made), now)
    db.commit()
    raise back("/admin/social", f"Planned {made} new posts. Drafts you had not approved were replaced.")


@router.post("/social/approve-week")
def social_approve_week(v: Viewer = Depends(founder_post), db: Session = Depends(get_session),
                        now: datetime = Depends(get_now)):
    n = social.approve_week(db, now)
    audit(db, v, "social_approved", str(n), now)
    db.commit()
    raise back("/admin/social", f"Approved {n} posts. They go out at their times.")


@router.post("/social/{post_id}")
def social_edit(post_id: int, action: str = Form("save"), title: str = Form(""), body: str = Form(""),
                caption: str = Form(""), when: str = Form(""), v: Viewer = Depends(founder_post),
                db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    p = db.get(SocialPost, post_id)
    if p is None or p.status not in ("draft", "approved"):
        raise fail("/admin/social", "That post can't be changed any more.")
    if action == "skip":
        p.status = "skipped"
    else:
        if title.strip() and body.strip() and caption.strip():
            changed = (title.strip(), body.strip()) != (p.title, p.body)
            p.title, p.body, p.caption = title.strip()[:160], body.strip()[:400], caption.strip()[:2000]
            if changed:
                p.image, p.video = social.render_image(p), None
        if when.strip():
            try:
                at = datetime.fromisoformat(when.strip()).replace(tzinfo=IST).astimezone(UTC)
            except ValueError:
                raise fail("/admin/social", "That time doesn't look right.") from None
            if at <= now:
                raise fail("/admin/social", "Pick a time in the future.")
            p.at = at
        if action == "approve":
            p.status = "approved"
        elif action == "unapprove":
            p.status = "draft"
    audit(db, v, f"social_{action}", f"#{p.id} {p.theme}", now)
    db.commit()
    msg = {"skip": "Post skipped.", "approve": "Approved.", "unapprove": "Back to draft."}.get(action, "Saved.")
    raise back(f"/admin/social#p{p.id}" if action != "skip" else "/admin/social", msg)
