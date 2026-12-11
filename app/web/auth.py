"""Login with a 6-digit code sent on WhatsApp. Owners, invited staff and the founder (who also needs a PIN)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bot.outbox import Outbox, SendFailed
from app.config import get_settings
from app.db import get_session
from app.engines.credit import normalize_phone
from app.founder.console import is_founder
from app.models import Business, StaffUser
from app.web import security
from app.web.deps import Viewer, csrf_ok, get_now, render
from app.web.strings import t as wt
from app.whatsapp.webhook import get_wa_client

router = APIRouter(tags=["web-auth"])


def _ip(request: Request) -> str | None:
    """Client IP for rate limits. CLIENT_IP_HEADER if the host sets one (DigitalOcean: do-connecting-ip); else the
    LAST X-Forwarded-For entry, the one Google's front end added (earlier entries can be faked by the client)."""
    header = get_settings().client_ip_header
    if header and request.headers.get(header):
        return request.headers[header].strip()[:45]
    fwd = request.headers.get("x-forwarded-for")
    return (fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else None)) or None


def _who(db: Session, wa_id: str) -> tuple[str, Business | None, StaffUser | None] | None:
    """Who may log in with this number: founder, owner of a set-up shop, or active staff."""
    if is_founder(wa_id):
        return "founder", None, None
    b = db.scalar(select(Business).where(Business.owner_wa_id == wa_id, Business.onboarding_step == "done"))
    if b:
        return "owner", b, None
    s = db.scalar(select(StaffUser).where(StaffUser.wa_id == wa_id, StaffUser.active.is_(True)))
    if s:
        return "staff", db.get(Business, s.business_id), s
    return None


def _page(request: Request, step: str, lang: str = "en", **ctx):
    pre = request.cookies.get(security.PRE_COOKIE) or security.new_token()
    resp = render(request, "login.html", None, lang=lang, step=step, csrf=pre,
                  wa_number=get_settings().wa_display_number, **ctx)
    resp.set_cookie(security.PRE_COOKIE, pre, httponly=True, samesite="strict", secure=_secure(), max_age=3600)
    return resp


def _secure() -> bool:
    return get_settings().env != "dev"


def _pre_ok(request: Request, csrf: str) -> bool:
    return security.same(csrf, request.cookies.get(security.PRE_COOKIE))


@router.get("/login")
def login_form(request: Request, lang: str = "en"):
    return _page(request, "phone", lang=lang if lang in ("en", "hi", "ta", "te") else "en")


@router.post("/login")
def send_code(request: Request, phone: str = Form(""), csrf: str = Form(""), lang: str = Form("en"),
              db: Session = Depends(get_session), now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    if not _pre_ok(request, csrf):
        return _page(request, "phone", lang=lang, error=wt("code_wrong", lang))
    wa_id = normalize_phone(phone)
    if not wa_id:
        return _page(request, "phone", lang=lang, error=wt("bad_phone", lang), phone=phone)
    if security.rate_limited(db, wa_id, _ip(request), now):
        return _page(request, "phone", lang=lang, error=wt("too_many", lang), phone=phone)
    who = _who(db, wa_id)
    if who:
        role, b, _ = who
        code = security.issue_code(db, wa_id, _ip(request), now)
        lang = (b.language if b else None) or lang
        try:
            Outbox(db, wa, now).template(wa_id, "login_code", [code], b.id if b else None, lang, url_suffix=code)
        except SendFailed:
            pass  # same answer either way; the person can ask again
    else:
        # Same answer and same database write pattern for unknown numbers: we don't reveal who uses BizSaathi.
        security.issue_code(db, wa_id, _ip(request), now)
    db.commit()
    return _page(request, "code", lang=lang, phone=wa_id[2:], founder=bool(who and who[0] == "founder"),
                 info=wt("code_sent", lang))


@router.post("/login/code")
def check_code(request: Request, phone: str = Form(""), code: str = Form(""), pin: str = Form(""),
               csrf: str = Form(""), lang: str = Form("en"), db: Session = Depends(get_session),
               now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    wa_id = normalize_phone(phone)
    who = _who(db, wa_id) if wa_id else None
    ok = bool(wa_id) and _pre_ok(request, csrf) and security.check_code(db, wa_id, code, now)
    if ok and who and who[0] == "founder":
        stored = get_settings().founder_pin_hash
        ok = bool(stored) and security.check_pin(pin, stored)
    if not (ok and who):
        db.commit()  # keep the attempt count
        return _page(request, "code", lang=lang, phone=phone, founder=bool(who and who[0] == "founder"),
                     error=wt("code_wrong", lang))
    role, b, staff = who
    token = security.start_session(db, role, wa_id, b.id if b else None, staff.id if staff else None, now)
    if b is not None:  # tell the owner about every login, so a stolen code is noticed
        from app.i18n import tr

        who = staff.name if staff else "owner"
        try:
            Outbox(db, wa, now).notify_owner(b, tr("web_login_alert", b.language, who=who))
        except SendFailed:
            pass
    db.commit()
    resp = RedirectResponse("/admin" if role == "founder" else "/app", status_code=303)
    resp.set_cookie(security.COOKIE, token, httponly=True, samesite="lax", secure=_secure(),
                    max_age=int(security.SESSION_TTL.total_seconds()))
    resp.delete_cookie(security.PRE_COOKIE)
    return resp


@router.post("/logout")
def logout(v: Viewer = Depends(csrf_ok), db: Session = Depends(get_session)):
    db.get(type(v.row), v.row.id).revoked = True
    db.commit()
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(security.COOKIE)
    return resp


@router.post("/logout-all")
def logout_all(v: Viewer = Depends(csrf_ok), db: Session = Depends(get_session)):
    from app.models import WebSession

    for row in db.scalars(select(WebSession).where(WebSession.wa_id == v.row.wa_id, WebSession.revoked.is_(False))):
        row.revoked = True
    db.commit()
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(security.COOKIE)
    return resp
