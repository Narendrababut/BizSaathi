"""Promote: offer -> AI-drafted text (owner edits) -> posters + video -> WhatsApp to opted-in customers, Status
download, Facebook/Instagram post -> enquiries tracked by the offer code. Owner only (it costs money)."""

import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.claude import AIError, write_offer
from app.billing import plans
from app.bot import offers, sending
from app.bot.outbox import Outbox
from app.config import get_settings
from app.db import get_session
from app.engines import growth
from app.i18n import SUPPORTED
from app.models import Bill, Lead, LedgerEntry, MediaAsset, Promotion, SocialAccount
from app.promote import media, social
from app.web import security
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, render, shop_ai_client, viewer
from app.web.pages import confirm_page, owner_post
from app.whatsapp.webhook import get_wa_client

router = APIRouter(prefix="/app", tags=["promote"])
RESULT_DAYS = 14
AUDIENCES = {"all": None, "lapsed30": 30, "lapsed60": 60}  # win-back: customers who stopped coming


def _only(db: Session, v: Viewer, now: datetime, aud: str) -> set[int] | None:
    days = AUDIENCES.get(aud)
    return None if days is None else {c.id for c in growth.lapsed(db, v.business, now, days)}


def get_ai(v: Viewer = Depends(viewer)):
    """None unless the server has AI and this shop switched it on (Settings). Overridden in tests."""
    return shop_ai_client(v)


def _promo(db: Session, v: Viewer, promo_id: int) -> Promotion:
    p = db.get(Promotion, promo_id)
    if p is None or p.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    return p


def _asset(db: Session, business_id: int, kind: str, mime: str, data: bytes, now: datetime) -> MediaAsset:
    a = MediaAsset(business_id=business_id, token=secrets.token_urlsafe(24), kind=kind, mime=mime, data=data,
                   created_at=now)
    db.add(a)
    db.flush()
    return a


def enquiry_link(code: str) -> str:
    number = get_settings().wa_display_number
    return f"https://wa.me/{number}?text=OFFER%20{code}" if number else ""


def results(db: Session, p: Promotion) -> dict:
    lead_rows = db.scalars(select(Lead).where(Lead.business_id == p.business_id, Lead.promotion_id == p.id)).all()
    contact_ids = {lead.contact_id for lead in lead_rows if lead.contact_id}
    start, end = p.created_at, p.created_at + timedelta(days=RESULT_DAYS)
    sales = 0
    if contact_ids:
        sales = (db.scalar(select(func.sum(Bill.total_paise)).where(
            Bill.business_id == p.business_id, Bill.contact_id.in_(contact_ids),
            Bill.created_at >= start, Bill.created_at < end)) or 0) + (db.scalar(
            select(func.sum(LedgerEntry.amount_paise)).where(
                LedgerEntry.business_id == p.business_id, LedgerEntry.contact_id.in_(contact_ids),
                LedgerEntry.kind == "credit", LedgerEntry.bill_id.is_(None),
                LedgerEntry.created_at >= start, LedgerEntry.created_at < end)) or 0)
    return {"sent": p.sent_count, "enquiries": len(lead_rows),
            "referrals": sum(1 for lead in lead_rows if lead.referred_by),
            "won": sum(1 for lead in lead_rows if lead.status == "won"), "sales": sales}


@router.get("/promote")
def promote_home(request: Request, winback: int = 0, v: Viewer = Depends(owner_viewer),
                 db: Session = Depends(get_session)):
    rows = db.scalars(select(Promotion).where(Promotion.business_id == v.business.id)
                      .order_by(Promotion.id.desc()).limit(30)).all()
    return render(request, "promote.html", v, tab="promote", rows=[(p, results(db, p)) for p in rows],
                  prefill=v.t("winback_title") if winback else "")


@router.post("/promote")
async def promote_create(request: Request, title: str = Form(...), details: str = Form(""),
                         language: str = Form("en"), photo: UploadFile | None = File(None),
                         v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                         now: datetime = Depends(get_now), ai=Depends(get_ai)):
    b = v.business
    title, details = title.strip()[:80], details.strip()[:500]
    lang = language if language in SUPPORTED else b.language
    photo_id = None
    if photo is not None and photo.filename:
        cleaned = media.clean_photo(await photo.read(media.MAX_PHOTO_BYTES + 1))
        if cleaned is None:
            raise fail("/app/promote", v.t("bad_photo"))
        photo_id = _asset(db, b.id, "photo", "image/jpeg", cleaned, now).id
    text = f"{title}. {details}".strip(" .") + "."
    if ai is not None and plans.consume(db, b, "ai", now)[0]:
        try:
            text = write_offer(ai, b.name or "", title, details, lang, plans.meter_for(db, b, now))
        except AIError:
            pass  # the plain text above is fine; the owner edits it anyway
    p = Promotion(business_id=b.id, code=offers.new_code(db), title=title, text=text[:600], language=lang,
                  photo_id=photo_id, created_at=now)
    db.add(p)
    db.flush()
    audit(db, v, "promo_create", p.title, now)
    db.commit()
    raise back(f"/app/promote/{p.id}/edit")


@router.get("/promote/{promo_id}/edit")
def promote_edit(request: Request, promo_id: int, v: Viewer = Depends(owner_viewer),
                 db: Session = Depends(get_session)):
    return render(request, "promo_edit.html", v, tab="promote", p=_promo(db, v, promo_id))


@router.post("/promote/{promo_id}/make")
def promote_make(promo_id: int, title: str = Form(...), text: str = Form(...), v: Viewer = Depends(owner_post),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    from app.web.strings import t as wt

    p = _promo(db, v, promo_id)
    p.title, p.text = title.strip()[:80] or p.title, text.strip()[:600] or p.text
    photo = db.get(MediaAsset, p.photo_id).data if p.photo_id else None
    shop = v.business.name or ""
    footer = wt("poster_offer", p.language, code=p.code)
    square = media.poster(shop, p.title, p.text, footer, (1080, 1080), photo)
    story = media.poster(shop, p.title, p.text, footer, (1080, 1920), photo)
    p.poster_id = _asset(db, p.business_id, "poster", "image/png", square, now).id
    p.story_id = _asset(db, p.business_id, "poster", "image/png", story, now).id
    clip = media.video(story)
    p.video_id = _asset(db, p.business_id, "video", "video/mp4", clip, now).id if clip else None
    audit(db, v, "promo_make", p.title, now)
    db.commit()
    raise fail(f"/app/promote/{p.id}", None if clip else v.t("media_failed"))


@router.get("/promote/{promo_id}")
def promote_detail(request: Request, promo_id: int, v: Viewer = Depends(owner_viewer),
                   db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    p = _promo(db, v, promo_id)
    tokens = {k: (db.get(MediaAsset, getattr(p, f"{k}_id")).token if getattr(p, f"{k}_id") else None)
              for k in ("poster", "story", "video")}
    accounts = {a.network: a for a in db.scalars(select(SocialAccount).where(
        SocialAccount.business_id == v.business.id))}
    return render(request, "promo.html", v, tab="promote", p=p, tokens=tokens, link=enquiry_link(p.code),
                  res=results(db, p), accounts=accounts, social_on=social.enabled(),
                  lapsed=len(growth.lapsed(db, v.business, now)))


@router.get("/media/{token}")
def owner_media(token: str, download: int = 0, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    a = db.scalar(select(MediaAsset).where(MediaAsset.token == token, MediaAsset.business_id == v.business.id))
    if a is None:
        raise HTTPException(404, v.t("not_found"))
    ext = {"image/png": "png", "image/jpeg": "jpg", "video/mp4": "mp4"}.get(a.mime, "bin")
    headers = {"Content-Disposition": f'attachment; filename="offer-{a.id}.{ext}"'} if download else {}
    return Response(a.data, media_type=a.mime, headers=headers)


@router.get("/promote/{promo_id}/send")
def promote_send_confirm(request: Request, promo_id: int, aud: str = "all", v: Viewer = Depends(owner_viewer),
                         db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    p = _promo(db, v, promo_id)
    aud = aud if aud in AUDIENCES else "all"
    return confirm_page(request, v, db, now, p.title, f"/app/promote/{p.id}/send?aud={aud}", f"/app/promote/{p.id}",
                        only=_only(db, v, now, aud))


@router.post("/promote/{promo_id}/send")
def promote_send(promo_id: int, aud: str = "all", v: Viewer = Depends(owner_post),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    p = _promo(db, v, promo_id)
    if not p.poster_id:
        raise back(f"/app/promote/{p.id}/edit")
    poster = db.get(MediaAsset, p.poster_id).data
    flat = " ".join(p.text.split())[:700]
    sent = sending.broadcast(db, Outbox(db, wa, now), v.business, now, "promo_offer",
                             lambda c: [v.business.name or "", flat, p.code], image=(poster, "offer.png"),
                             only=_only(db, v, now, aud))
    p.sent_count += sent
    audit(db, v, "promo_send", f"{p.title} ({aud}): {sent}", now)
    db.commit()
    raise back(f"/app/promote/{p.id}", v.t("sent_count", count=sent))


@router.post("/promote/{promo_id}/post")
def promote_post(promo_id: int, network: str = Form(...), v: Viewer = Depends(owner_post),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    p = _promo(db, v, promo_id)
    acct = db.scalar(select(SocialAccount).where(SocialAccount.business_id == v.business.id,
                                                 SocialAccount.network == network))
    token = security.decrypt(acct.token_enc) if acct else None
    if not (acct and token and p.poster_id):
        raise fail(f"/app/promote/{p.id}", v.t("post_failed"))
    poster = db.get(MediaAsset, p.poster_id)
    poster.public = True  # Meta fetches the image from this unguessable URL
    db.commit()
    caption = f"{p.text}\n\nWhatsApp: OFFER {p.code}"
    link = enquiry_link(p.code)
    if link:
        caption += f"\n{link}"
    try:
        social.post(network, acct.account_id, token, f"{get_settings().public_base_url}/m/{poster.token}", caption)
    except social.SocialError:
        raise fail(f"/app/promote/{p.id}", v.t("post_failed")) from None
    p.posted = sorted(set(p.posted or []) | {network})
    audit(db, v, f"post_{network}", p.title, now)
    db.commit()
    raise back(f"/app/promote/{p.id}", v.t("posted"))


@router.get("/social/connect")
def social_connect(v: Viewer = Depends(owner_viewer)):
    if not social.enabled():
        raise back("/app/promote", v.t("social_soon"), "info")
    return RedirectResponse(social.connect_url(security.keyed_hash("social:" + v.row.csrf)[:32]), status_code=303)


@router.get("/social/callback")
def social_callback(code: str = "", state: str = "", v: Viewer = Depends(owner_viewer),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    if not (code and security.same(state, security.keyed_hash("social:" + v.row.csrf)[:32])):
        raise fail("/app/promote", v.t("post_failed"))
    try:
        found = social.accounts_from_code(code)
    except social.SocialError:
        raise fail("/app/promote", v.t("post_failed")) from None
    for a in found:
        row = db.scalar(select(SocialAccount).where(SocialAccount.business_id == v.business.id,
                                                    SocialAccount.network == a["network"]))
        if row is None:
            row = SocialAccount(business_id=v.business.id, network=a["network"], created_at=now)
            db.add(row)
        row.account_id, row.name, row.token_enc = a["account_id"], a["name"], security.encrypt(a["token"])
    audit(db, v, "social_connect", ",".join(a["network"] for a in found), now)
    db.commit()
    raise back("/app/promote", v.t("saved"))
