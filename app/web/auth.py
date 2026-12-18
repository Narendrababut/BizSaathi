"""Web login: mobile or email + password, one-time codes by SMS or email (sign-up, password reset, adding the
shop's mobile), Google sign-in, founder PIN. WhatsApp stays a channel for customers, not the login."""

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.accounts import google
from app.accounts import service as acc
from app.accounts.passwords import acceptable
from app.accounts.senders import get_mailer, get_sms
from app.bot.outbox import Outbox, SendFailed
from app.bot.packs import PACKS
from app.config import get_settings
from app.db import get_session
from app.engines import referrals
from app.models import User, WebSession
from app.web import security
from app.web.deps import Viewer, csrf_ok, get_now, gstin_error, render, viewer
from app.web.strings import t as wt
from app.whatsapp.webhook import get_wa_client

router = APIRouter(tags=["web-auth"])
LANGS = ("en", "hi", "ta", "te")
G_COOKIE = "bs_g"  # Google sign-in state, 10 minutes


def _ip(request: Request) -> str | None:
    """Client IP for rate limits. CLIENT_IP_HEADER if the host sets one (DigitalOcean: do-connecting-ip); else the
    LAST X-Forwarded-For entry, the one our front end added (earlier entries can be faked by the client)."""
    header = get_settings().client_ip_header
    if header and request.headers.get(header):
        return request.headers[header].strip()[:45]
    fwd = request.headers.get("x-forwarded-for")
    return (fwd.split(",")[-1].strip() if fwd else (request.client.host if request.client else None)) or None


def _lang(lang: str) -> str:
    return lang if lang in LANGS else "en"


def _secure() -> bool:
    return get_settings().env != "dev"


def _page(request: Request, step: str, lang: str = "en", **ctx):
    pre = request.cookies.get(security.PRE_COOKIE) or security.new_token()
    resp = render(request, "login.html", None, lang=_lang(lang), step=step, csrf=pre, google=google.enabled(),
                  **ctx)
    resp.set_cookie(security.PRE_COOKIE, pre, httponly=True, samesite="strict", secure=_secure(), max_age=3600)
    return resp


def _pre_ok(request: Request, csrf: str) -> bool:
    return security.same(csrf, request.cookies.get(security.PRE_COOKIE))


def _land(db: Session, user: User, now: datetime, wa, founder_ok: bool = False) -> RedirectResponse:
    """Start a session for this user where they belong and send them there."""
    place = acc.place_for(db, user)
    if founder_ok and acc.is_founder(user):
        place = acc.Place("founder")
    b = place.business
    token = security.start_session(db, place.role, user.mobile or "", b.id if b else None,
                                   place.staff.id if place.staff else None, now, user_id=user.id)
    if b is not None:  # tell the owner about every login, so a stolen password is noticed
        from app.i18n import tr

        who = place.staff.name if place.staff else "owner"
        try:
            Outbox(db, wa, now).notify_owner(b, tr("web_login_alert", b.language, who=who))
        except SendFailed:
            pass
    db.commit()
    to = {"founder": "/admin", "user": "/setup"}.get(place.role, "/app")
    resp = RedirectResponse(to, status_code=303)
    resp.set_cookie(security.COOKIE, token, httponly=True, samesite="lax", secure=_secure(),
                    max_age=int(security.SESSION_TTL.total_seconds()))
    resp.delete_cookie(security.PRE_COOKIE)
    return resp


def _shown(ident: acc.Ident) -> str:
    return f"+{ident.value}" if ident.kind == "mobile" else ident.value


# ---------------- log in ----------------

@router.get("/login")
def login_form(request: Request, lang: str = "en"):
    return _page(request, "login", lang=lang)


@router.post("/login")
def login(request: Request, ident: str = Form(""), password: str = Form(""), pin: str = Form(""),
          csrf: str = Form(""), lang: str = Form("en"), db: Session = Depends(get_session),
          now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    lang = _lang(lang)
    who = acc.parse_identifier(ident)
    if not _pre_ok(request, csrf) or who is None:
        return _page(request, "login", lang=lang, error=wt("bad_login", lang), ident=ident)
    ip = _ip(request)
    if acc.ip_blocked(db, ip, now):
        return _page(request, "login", lang=lang, error=wt("too_many", lang), ident=ident)
    result, user = acc.check_login(db, who, password, ip, now)
    if result == "ok" and acc.is_founder(user):
        stored = get_settings().founder_pin_hash
        if not (pin and stored and security.check_pin(pin, stored)):
            db.commit()
            return _page(request, "login", lang=lang, ident=ident, founder=True,
                         error=wt("pin_needed", lang) if not pin else wt("bad_login", lang))
        return _land(db, user, now, wa, founder_ok=True)
    if result == "ok":
        return _land(db, user, now, wa)
    db.commit()
    if result == "unverified":
        return _page(request, "login", lang=lang, ident=ident, error=wt("not_verified", lang))
    return _page(request, "login", lang=lang, ident=ident,
                 error=wt("locked" if result == "locked" else "bad_login", lang))


# ---------------- sign up ----------------

@router.get("/signup")
def signup_form(request: Request, lang: str = "en"):
    return _page(request, "signup", lang=lang)


@router.post("/signup")
def signup(request: Request, name: str = Form(""), ident: str = Form(""), password: str = Form(""),
           csrf: str = Form(""), lang: str = Form("en"), db: Session = Depends(get_session),
           now: datetime = Depends(get_now), sms=Depends(get_sms), mailer=Depends(get_mailer)):
    lang = _lang(lang)
    who = acc.parse_identifier(ident)
    back = {"nm": name, "ident": ident}
    if not _pre_ok(request, csrf) or who is None:
        return _page(request, "signup", lang=lang, error=wt("bad_identifier", lang), error_field="ident", **back)
    if not acceptable(password):
        return _page(request, "signup", lang=lang, error=wt("weak_pw", lang), error_field="password", **back)
    if acc.otp_rate_limited(db, who.value, _ip(request), now):
        return _page(request, "signup", lang=lang, error=wt("too_many", lang), **back)
    user = acc.start_signup(db, who, name, password, lang, now)
    if user is None:
        return _page(request, "signup", lang=lang, error=wt("exists", lang), **back)
    acc.send_otp(sms, mailer, who, acc.issue_otp(db, who.value, "verify", _ip(request), now), lang)
    db.commit()
    return _page(request, "verify", lang=lang, ident=who.value, info=wt("otp_sent", lang, target=_shown(who)))


@router.post("/verify")
def verify(request: Request, ident: str = Form(""), code: str = Form(""), csrf: str = Form(""),
           lang: str = Form("en"), db: Session = Depends(get_session), now: datetime = Depends(get_now),
           wa=Depends(get_wa_client)):
    lang = _lang(lang)
    who = acc.parse_identifier(ident)
    user = acc.find_user(db, who) if who else None
    if not (who and user and _pre_ok(request, csrf) and acc.check_otp(db, who.value, "verify", code, now)):
        db.commit()  # keep the attempt count
        return _page(request, "verify", lang=lang, ident=ident, error=wt("code_wrong", lang), error_field="code")
    acc.mark_verified(db, user, who, now)
    if acc.is_founder(user):  # founder rights only with password + PIN
        db.commit()
        return _page(request, "login", lang=lang, ident=who.value[2:], founder=True, info=wt("pw_set_login", lang))
    return _land(db, user, now, wa)


@router.post("/verify/resend")
def resend(request: Request, ident: str = Form(""), csrf: str = Form(""), lang: str = Form("en"),
           db: Session = Depends(get_session), now: datetime = Depends(get_now), sms=Depends(get_sms),
           mailer=Depends(get_mailer)):
    lang = _lang(lang)
    who = acc.parse_identifier(ident)
    user = acc.find_user(db, who) if who else None
    if not (who and _pre_ok(request, csrf)):
        return _page(request, "login", lang=lang)
    if acc.otp_rate_limited(db, who.value, _ip(request), now):
        return _page(request, "verify", lang=lang, ident=who.value, error=wt("too_many", lang))
    if user is not None and not acc.is_verified(user, who):
        acc.send_otp(sms, mailer, who, acc.issue_otp(db, who.value, "verify", _ip(request), now), lang)
    db.commit()
    return _page(request, "verify", lang=lang, ident=who.value, info=wt("otp_sent", lang, target=_shown(who)))


# ---------------- forgot password ----------------

@router.get("/forgot")
def forgot_form(request: Request, lang: str = "en"):
    return _page(request, "forgot", lang=lang)


@router.post("/forgot")
def forgot(request: Request, ident: str = Form(""), csrf: str = Form(""), lang: str = Form("en"),
           db: Session = Depends(get_session), now: datetime = Depends(get_now), sms=Depends(get_sms),
           mailer=Depends(get_mailer)):
    lang = _lang(lang)
    who = acc.parse_identifier(ident)
    if not _pre_ok(request, csrf) or who is None:
        return _page(request, "forgot", lang=lang, error=wt("bad_identifier", lang), error_field="ident", ident=ident)
    if acc.otp_rate_limited(db, who.value, _ip(request), now):
        return _page(request, "forgot", lang=lang, error=wt("too_many", lang), ident=ident)
    user = acc.find_user(db, who)
    code = acc.issue_otp(db, who.value, "reset", _ip(request), now)  # same database writes either way
    # A mobile that owns a shop on WhatsApp but has no web account yet: the code proves the number; reset
    # then creates the account. Otherwise only existing accounts get a code. The page never says which.
    from app.models import Business

    owns_shop = who.kind == "mobile" and db.scalar(select(Business.id).where(Business.owner_wa_id == who.value))
    if user is not None or owns_shop:
        acc.send_otp(sms, mailer, who, code, (user.language if user else None) or lang)
    db.commit()
    return _page(request, "reset", lang=lang, ident=who.value, info=wt("forgot_sent", lang))


@router.post("/reset")
def reset(request: Request, ident: str = Form(""), code: str = Form(""), password: str = Form(""),
          csrf: str = Form(""), lang: str = Form("en"), db: Session = Depends(get_session),
          now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    lang = _lang(lang)
    who = acc.parse_identifier(ident)
    if not acceptable(password):
        return _page(request, "reset", lang=lang, ident=ident, error=wt("weak_pw", lang), error_field="password")
    if not (who and _pre_ok(request, csrf) and acc.check_otp(db, who.value, "reset", code, now)):
        db.commit()
        return _page(request, "reset", lang=lang, ident=ident, error=wt("code_wrong", lang), error_field="code")
    user = acc.find_user(db, who)
    if user is None:
        user = User(language=lang, created_at=now)
        setattr(user, who.kind, who.value)
        db.add(user)
        db.flush()
    acc.set_password(user, password)
    acc.mark_verified(db, user, who, now)  # the code proved they hold this number / inbox
    for row in db.scalars(select(WebSession).where(WebSession.user_id == user.id, WebSession.revoked.is_(False))):
        row.revoked = True  # a reset logs out every other browser
    if acc.is_founder(user):
        db.commit()
        return _page(request, "login", lang=lang, ident=ident, founder=True, info=wt("pw_set_login", lang))
    return _land(db, user, now, wa)


# ---------------- Google ----------------

@router.get("/login/google")
def google_start(request: Request):
    if not google.enabled():
        return RedirectResponse("/login", status_code=303)
    state = security.new_token()
    resp = RedirectResponse(google.auth_url(state, security.keyed_hash("gnonce:" + state)[:32]), status_code=303)
    resp.set_cookie(G_COOKIE, state, httponly=True, samesite="lax", secure=_secure(), max_age=600)
    return resp


def google_exchange(code: str, nonce: str, now: datetime):
    """Overridden in tests."""
    return google.exchange(code, nonce, now)


def get_google_exchange():
    return google_exchange


@router.get("/login/google/callback")
def google_back(request: Request, state: str = "", code: str = "", db: Session = Depends(get_session),
                now: datetime = Depends(get_now), wa=Depends(get_wa_client), exchange=Depends(get_google_exchange)):
    saved = request.cookies.get(G_COOKIE)
    gid = None
    if google.enabled() and code and security.same(state, saved):
        gid = exchange(code, security.keyed_hash("gnonce:" + state)[:32], now)
    if gid is None or not (gid.email and gid.email_verified):
        return _page(request, "login", error=wt("google_failed", "en"))
    user = db.scalar(select(User).where(User.google_sub == gid.sub))
    if user is None:
        user = db.scalar(select(User).where(User.email == gid.email))
        if user is None:
            user = User(email=gid.email, name=(gid.name or "")[:80] or None, created_at=now)
            db.add(user)
        user.google_sub = gid.sub
        if not user.email_verified_at:
            user.email_verified_at = now
        db.flush()
    resp = _land(db, user, now, wa)  # Google never gives founder rights: the founder logs in with mobile + PIN
    resp.delete_cookie(G_COOKIE)
    return resp


# ---------------- first-time setup (logged in, no business yet) ----------------

def _setup_page(request: Request, v: Viewer, step: str, **ctx):
    from app.engines.gst import STATES

    segs = [(k, p.label(v.lang)) for k, p in PACKS.items()]
    return render(request, "setup.html", v, step=step, segments=segs, states=STATES, **ctx)


def user_viewer(v: Viewer = Depends(viewer)) -> Viewer:
    from fastapi import HTTPException

    if v.role != "user" or v.user is None:
        raise HTTPException(303, headers={"Location": "/admin" if v.role == "founder" else "/app"})
    return v


@router.get("/setup")
def setup_form(request: Request, v: Viewer = Depends(user_viewer)):
    u = v.user
    return _setup_page(request, v, "details" if u.mobile and u.mobile_verified_at else "mobile")


def _user_csrf(v: Viewer = Depends(csrf_ok)) -> Viewer:
    return user_viewer(v)


@router.post("/setup/mobile")
def setup_mobile(request: Request, mobile: str = Form(""), v: Viewer = Depends(_user_csrf),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now), sms=Depends(get_sms),
                 mailer=Depends(get_mailer)):
    who = acc.parse_identifier(mobile)
    if who is None or who.kind != "mobile":
        return _setup_page(request, v, "mobile", error=v.t("bad_phone"), error_field="mobile", mobile=mobile)
    other = acc.find_user(db, who)
    if other is not None and other.id != v.user.id and other.mobile_verified_at:
        return _setup_page(request, v, "mobile", error=v.t("mobile_taken"), error_field="mobile", mobile=mobile)
    if acc.otp_rate_limited(db, who.value, _ip(request), now):
        return _setup_page(request, v, "mobile", error=v.t("too_many"), mobile=mobile)
    acc.send_otp(sms, mailer, who, acc.issue_otp(db, who.value, "verify", _ip(request), now), v.lang)
    db.commit()
    return _setup_page(request, v, "mobile_code", mobile=who.value, info=v.t("otp_sent", target=_shown(who)))


@router.post("/setup/mobile/verify")
def setup_mobile_verify(request: Request, mobile: str = Form(""), code: str = Form(""),
                        v: Viewer = Depends(_user_csrf), db: Session = Depends(get_session),
                        now: datetime = Depends(get_now), wa=Depends(get_wa_client)):
    who = acc.parse_identifier(mobile)
    if not (who and who.kind == "mobile" and acc.check_otp(db, who.value, "verify", code, now)):
        db.commit()
        return _setup_page(request, v, "mobile_code", mobile=mobile, error=v.t("code_wrong"), error_field="code")
    other = acc.find_user(db, who)
    if other is not None and other.id != v.user.id:
        if other.mobile_verified_at:
            return _setup_page(request, v, "mobile", error=v.t("mobile_taken"))
        other.mobile = None  # an unfinished sign-up with this number: the verified person wins it
        db.flush()
    user = db.get(User, v.user.id)
    acc.mark_verified(db, user, who, now)
    db.get(WebSession, v.row.id).revoked = True
    return _land(db, user, now, wa)  # straight into the shop if this number already owns one


@router.post("/setup")
def setup(request: Request, name: str = Form(""), city: str = Form(""), segment: str = Form(""),
          gst_scheme: str = Form("unregistered"), gstin: str = Form(""), state: str = Form(""),
          v: Viewer = Depends(_user_csrf), db: Session = Depends(get_session), now: datetime = Depends(get_now),
          wa=Depends(get_wa_client)):
    from app.engines import gst

    user = db.get(User, v.user.id)
    if not (user.mobile and user.mobile_verified_at):
        return _setup_page(request, v, "mobile")
    again = {"nm": name, "city": city, "scheme": gst_scheme, "gstin": gstin, "state": state}
    if not (2 <= len(name.strip()) <= 80 and 2 <= len(city.strip()) <= 60 and segment in PACKS):
        return _setup_page(request, v, "details", error=v.t("setup_fill"), **again)
    scheme = gst_scheme if gst_scheme in gst.SCHEMES else "unregistered"
    g = gst.clean_gstin(gstin) if gstin.strip() else None
    if g and scheme == "unregistered":  # a GSTIN typed means the shop is registered: never drop it silently
        scheme = "regular"
    if (scheme != "unregistered" or gstin.strip()) and g is None:
        return _setup_page(request, v, "details", error=gstin_error(v, gstin) if gstin.strip() else v.t("gstin_needed"),
                           error_field="gstin", **again)
    b = acc.create_business(db, user, name, city, segment, now)
    b.gst_scheme, b.gstin = scheme, g
    b.state_code = g[:2] if g else (state if state in gst.STATES else None)
    referrals.attach(db, b, referrals.from_cookie(request.cookies.get(referrals.SOURCE_COOKIE)))
    db.get(WebSession, v.row.id).revoked = True
    resp = _land(db, user, now, wa)
    resp.delete_cookie(referrals.SOURCE_COOKIE)
    return resp


# ---------------- log out ----------------

@router.post("/logout")
def logout(v: Viewer = Depends(csrf_ok), db: Session = Depends(get_session)):
    db.get(type(v.row), v.row.id).revoked = True
    db.commit()
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(security.COOKIE)
    return resp


@router.post("/logout-all")
def logout_all(v: Viewer = Depends(csrf_ok), db: Session = Depends(get_session)):
    q = select(WebSession).where(WebSession.revoked.is_(False))
    q = q.where(WebSession.user_id == v.row.user_id) if v.row.user_id else q.where(WebSession.wa_id == v.row.wa_id)
    for row in db.scalars(q):
        row.revoked = True
    db.commit()
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie(security.COOKIE)
    return resp
