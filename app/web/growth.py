"""Public landing page (/), shop invite links (/join/<code>) and the owner's Invite a shop page (/app/invite).

Where a visitor came from (?src=&tag=, or an invite) is kept in a cookie until the shop is made at /setup
(engines/referrals.attach). Landing text is in web strings (4 languages, Tamil first for Tamil Nadu)."""

from datetime import datetime

import segno
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_session
from app.engines import referrals
from app.web import security
from app.web.deps import Viewer, get_now, owner_viewer, render

router = APIRouter(tags=["web-growth"])
LANGS = ("ta", "en", "hi", "te")


def _lang(lang: str | None) -> str:
    return lang if lang in LANGS else "ta"


def _landing(request: Request, lang: str, came: referrals.Came, invited_by: str | None = None):
    st = get_settings()
    days = max(0, int(st.referral_reward_days))
    links = (("Instagram", st.social_instagram_url), ("Facebook", st.social_facebook_url),
             ("YouTube", st.social_youtube_url))
    follow = [(name, url) for name, url in links if url.startswith("https://")]
    resp = render(request, "landing.html", None, lang=_lang(lang), invited_by=invited_by, days=days,
                  both=st.referral_reward_both, langs=LANGS, here=request.url.path, follow=follow)
    if came.source or came.ref:  # a new pick replaces an older one (the last link they used brought them)
        resp.set_cookie(referrals.SOURCE_COOKIE, referrals.to_cookie(came), max_age=referrals.SOURCE_DAYS * 86400,
                        httponly=True, samesite="lax", secure=get_settings().env != "dev")
    return resp


@router.get("/")
def landing(request: Request, src: str = "", tag: str = "", lang: str = "", db: Session = Depends(get_session),
            now: datetime = Depends(get_now)):
    if not (src or tag) and security.find_session(db, request.cookies.get(security.COOKIE), now) is not None:
        return RedirectResponse("/app", status_code=303)  # logged in: straight to the shop
    return _landing(request, lang, referrals.clean(src, tag))


@router.get("/join/{code}")
def join(code: str, request: Request, lang: str = "", db: Session = Depends(get_session)):
    by = referrals.inviter(db, code)
    if by is None:
        return RedirectResponse("/", status_code=303)
    lang = lang or (by.language if by.language in LANGS else "ta")
    return _landing(request, lang, referrals.Came(source="invite", ref=by.code), invited_by=by.name or "")


@router.get("/app/invite")
def invite_page(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    url = referrals.invite_url(db, v.business)
    db.commit()
    qr = segno.make(url, error="m").svg_inline(scale=6, border=2)
    st = referrals.stats(db, v.business)
    s = get_settings()
    return render(request, "invite.html", v, url=url, qr=qr, st=st, days=max(0, int(s.referral_reward_days)),
                  both=s.referral_reward_both, bonus=v.business.bonus_days or 0, tab="more", back_to="/app/more")


# ---------------- partner links + the partner's own page (founder/partners.py) ----------------

@router.get("/p/{code}")
def partner_link(code: str, request: Request, lang: str = "", db: Session = Depends(get_session)):
    from app.models import Partner

    p = db.scalar(select(Partner).where(Partner.code == code.lower(), Partner.active.is_(True)))
    if p is None:
        return RedirectResponse("/", status_code=303)
    return _landing(request, lang, referrals.Came(source="partner", tag=p.code))


@router.get("/partner/{token}")
def partner_page(token: str, request: Request, lang: str = "", db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    from app.founder import partners
    from app.models import Partner

    p = db.scalar(select(Partner).where(Partner.token == token)) if len(token) >= 20 else None
    if p is None:
        raise HTTPException(404)
    url = f"{get_settings().public_base_url.rstrip('/')}/p/{p.code}"
    qr = segno.make(url, error="m").svg_inline(scale=6, border=2)
    resp = render(request, "partner.html", None, lang=_lang(lang), p=p, url=url, qr=qr, st=partners.stats(db, p, now),
                  shops=[(b, partners.stage_of(b, now)) for b in partners.shops(db, p)][:200], here=request.url.path)
    resp.headers["Referrer-Policy"] = "no-referrer"  # the secret link must not leak to other sites
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp
