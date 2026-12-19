"""Digital visiting card: a public page per shop at /card/{code}, opened by scanning the card's QR.

The page shows the shop (name, tagline, address, hours) with Call / WhatsApp / Directions / Save contact buttons,
then asks the visitor "How can we help you?" and a few questions for what they picked (price, order, call back, visit,
something else). The answers become an enquiry (Lead, source "card") and the owner is alerted at once; the visitor is
then sent on to the right place (WhatsApp the shop with their request typed, call, price list, directions).

Offers list: "Get our offers on WhatsApp" (/card/{code}/join, also a QR of its own, and a tick on every request form)
adds the visitor as a customer who agreed to offers (Contact.opt_in_source "card"), so Promote and price-list
broadcasts reach them; then the shop's WhatsApp group / channel invite link (Business.card_group_link) is offered.
WhatsApp lets nobody add a person to a group without them tapping the invite, so the visitor joins the group
themselves. A number that sent STOP earlier is never opted in again from the web (they send START REMINDERS).

Rules: the card is OFF until the owner switches it on in /app/card (it shows a public phone number). Visitors get
messages from us only if they tick the offers box: otherwise they only leave their number for the shop.
No session/CSRF cookie for the public form: a signed, 2-hour form token, a hidden honeypot field and per-IP and
per-shop limits stop drive-by spam. Plain HTML, no JS (the CSP has no inline script)."""

import hmac
import re
import time
from collections import deque
from datetime import datetime, timedelta
from urllib.parse import quote

import segno
from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bot import pricelist
from app.bot.outbox import Outbox
from app.config import get_settings
from app.dates import parse_when, quiet_adjust
from app.db import get_session
from app.engines import bill_design, credit, leads
from app.i18n import SUPPORTED, tr
from app.models import Business, Contact, Item, Lead, MediaAsset
from app.web import security
from app.web.deps import Viewer, audit, back, csrf_ok, fail, get_now, owner_viewer, render, shop_viewer
from app.web.strings import t as wt
from app.whatsapp.webhook import get_wa_client

router = APIRouter(tags=["card"])
owner_router = APIRouter(prefix="/app", tags=["web"])

NEEDS = ("price", "order", "callback", "visit", "other")
WHEN = ("now", "today", "tomorrow")
TOKEN_TTL = 2 * 3600  # seconds a card form stays valid
IP_LIMIT, IP_WINDOW = 5, 600  # enquiries per IP per 10 minutes
SHOP_DAY_LIMIT = 100  # card enquiries per shop per day (a flood can't bury the owner's real enquiries)
MAP_RX = re.compile(r"^https://(?:www\.)?(?:google\.[a-z.]+/maps|maps\.google\.[a-z.]+|maps\.app\.goo\.gl|goo\.gl/maps)"
                    r"[\w\-./?=&%#+~,:@!]*$", re.IGNORECASE)
GROUP_RX = re.compile(r"^https://(?:chat\.whatsapp\.com/[A-Za-z0-9]{10,40}|(?:www\.)?whatsapp\.com/channel/"
                      r"[A-Za-z0-9]{10,40})/?(?:\?[\w=&.%-]*)?$")
_hits: dict[str, deque] = {}  # ip -> submit times (one app instance; restarts just reset it)


# ---------------- helpers ----------------

def card_url(code: str) -> str:
    return f"{get_settings().public_base_url}/card/{code}"


def _shop(db: Session, code: str) -> Business:
    b = db.scalar(select(Business).where(Business.code == code)) if code.isdigit() else None
    if b is None or b.paused or not b.card_on:
        raise HTTPException(404)
    return b


def _lang(b: Business, lang: str | None) -> str:
    return lang if lang in SUPPORTED else (b.language if b.language in SUPPORTED else "en")


def _display(wa_id: str | None) -> str:
    return f"+91 {wa_id[2:7]} {wa_id[7:]}" if wa_id and len(wa_id) == 12 else ""


WHO = ("order", "follow")  # which WhatsApp number: orders, or enquiries/follow-up
QR_TO = WHO + ("join", "group")  # join = the offers sign-up page, group = straight into the WhatsApp group
# card colour themes: name -> (band start, band end) for the page (CSS .vc.t-<name>) and the card image (RGB)
THEMES = {"green": ((11, 122, 75), (20, 168, 107)), "blue": ((21, 80, 160), (45, 130, 220)),
          "maroon": ((128, 24, 48), (190, 50, 80)), "orange": ((196, 82, 10), (240, 140, 30)),
          "purple": ((84, 40, 150), (130, 80, 200)), "black": ((28, 32, 36), (70, 78, 86))}
EMAIL_RX = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,24}$")
WEB_RX = re.compile(r"^https://[A-Za-z0-9.-]{3,200}(?:/[\w\-./?=&%#+~,:@!]*)?$")


def number_for(b: Business, who: str = "follow") -> str | None:
    """Orders go to the order number when the owner set one; everything else to the follow-up number."""
    return (b.card_order_phone or b.card_phone) if who == "order" else (b.card_phone or b.card_order_phone)


def wa_chat(b: Business, text: str = "", who: str = "follow") -> str:
    number = number_for(b, who)
    if not number:
        return ""
    return f"https://wa.me/{number}" + (f"?text={quote(text)}" if text else "")


def two_numbers(b: Business) -> bool:
    return bool(b.card_phone and b.card_order_phone and b.card_phone != b.card_order_phone)


def calls_on(b: Business, who: str = "follow") -> bool:
    """Does this number take calls ("WhatsApp & calls"), or is it WhatsApp only?"""
    if not two_numbers(b):  # one number serves both: its own setting
        return bool(b.card_phone_calls if b.card_phone else b.card_order_calls)
    return bool(b.card_order_calls if who == "order" else b.card_phone_calls)


def call_buttons(b: Business) -> list[tuple[str, str]]:
    """(who, number) for each number that takes calls; one entry when one number serves both."""
    whos = ("follow", "order") if two_numbers(b) else ("follow",)
    return [(who, number_for(b, who)) for who in whos if number_for(b, who) and calls_on(b, who)]


def call_for(b: Business, who: str) -> str:
    """Number to call after a request: that person's if they take calls, else any number that does."""
    if number_for(b, who) and calls_on(b, who):
        return number_for(b, who)
    calls = call_buttons(b)
    return calls[0][1] if calls else ""


def form_token(code: str, now: float | None = None) -> str:
    ts = str(int(now if now is not None else time.time()))
    return f"{ts}.{security.keyed_hash(f'card:{code}:{ts}')[:20]}"


def token_ok(code: str, token: str, now: float | None = None) -> bool:
    ts, _, sig = (token or "").partition(".")
    if not ts.isdigit() or not sig:
        return False
    age = (now if now is not None else time.time()) - int(ts)
    return 0 <= age <= TOKEN_TTL and hmac.compare_digest(sig, security.keyed_hash(f"card:{code}:{ts}")[:20])


def _ip_limited(ip: str | None, now: float | None = None) -> bool:
    now = now if now is not None else time.time()
    q = _hits.setdefault(ip or "?", deque())
    while q and q[0] < now - IP_WINDOW:
        q.popleft()
    if len(q) >= IP_LIMIT:
        return True
    q.append(now)
    if len(_hits) > 10_000:  # keep memory bounded
        _hits.clear()
    return False


def _shop_limited(db: Session, b: Business, now: datetime) -> bool:
    n = db.scalar(select(func.count(Lead.id)).where(Lead.business_id == b.id, Lead.source == "card",
                                                    Lead.created_at > now - timedelta(days=1))) or 0
    return n >= SHOP_DAY_LIMIT


def _joins_limited(db: Session, b: Business, now: datetime) -> bool:
    n = db.scalar(select(func.count(Contact.id)).where(Contact.business_id == b.id, Contact.opt_in_source == "card",
                                                       Contact.opted_in_at > now - timedelta(days=1))) or 0
    return n >= SHOP_DAY_LIMIT


def subscribe(db: Session, b: Business, name: str, wa_id: str, now: datetime) -> str:
    """The visitor ticked "send me offers": joined | already | stopped (sent STOP before: left as it is)."""
    c = db.scalar(select(Contact).where(Contact.business_id == b.id, Contact.wa_id == wa_id))
    if c is None:
        credit.create_contact(db, b, name, wa_id, opt_in_source="card", at=now)
        return "joined"
    if c.opted_out_at:
        return "stopped"
    if c.opted_in_at:
        return "already"
    c.opted_in_at, c.opt_in_source = now, "card"
    return "joined"


def _client_ip(request: Request) -> str | None:
    from app.web.auth import _ip

    return _ip(request)


def initials(name: str | None) -> str:
    """Up to two letters for the round badge when the shop has no logo ("Sri Lakshmi Stores" -> "SL")."""
    words = [w for w in re.split(r"[\s&,.\-]+", name or "") if w and w[0].isalnum()]
    return "".join(w[0] for w in words[:2]).upper() or "🏪"


def logo_id(b: Business) -> int | None:
    """The logo uploaded in Bill design, shown on the card too (one picture for the shop everywhere)."""
    return bill_design.clean(b.bill_design).logo_id


def _ctx(b: Business, lang: str) -> dict:
    code = b.code or ""
    return {"b": b, "code": code, "initials": initials(b.name), "logo": bool(logo_id(b)),
            "phone_display": _display(number_for(b)), "wa": wa_chat(b),
            "wa_order": wa_chat(b, who="order"), "two": two_numbers(b),
            "order_display": _display(number_for(b, "order")), "calls": call_buttons(b),
            "follow_calls": calls_on(b, "follow"), "order_calls": calls_on(b, "order"),
            "call": call_for(b, "follow"),
            "self_url": card_url(code), "has_prices": bool(b.price_list), "price_link": pricelist.wa_link(code),
            "group": b.card_group_link or "", "theme": theme_of(b), "pay": pay_link(b),
            "web_host": _host(b.card_website)}


def theme_of(b: Business) -> str:
    return b.card_theme if b.card_theme in THEMES else "green"


def pay_link(b: Business) -> str:
    """upi:// link without an amount (the customer types it) when the owner ticked Pay by UPI and has a UPI ID."""
    if not (b.card_pay and b.upi_vpa):
        return ""
    q = "&".join(f"{k}={quote(v)}" for k, v in (("pa", b.upi_vpa), ("pn", (b.name or "Shop")[:50]), ("cu", "INR")))
    return f"upi://pay?{q}"


def _host(url: str | None) -> str:
    return url.split("://", 1)[1].split("/", 1)[0].removeprefix("www.") if url else ""


def summary(need: str, f: dict, lang: str) -> str:
    """One line of what the visitor asked, in the given language (owner alert, lead note, WhatsApp text)."""
    head = wt(f"card_need_{need}", lang)
    if need == "price":
        rest = f["product"] + (f" · {wt('card_qty', lang)} {f['qty']}" if f.get("qty") else "")
    elif need == "order":
        how = wt("card_delivery" if f.get("delivery") == "delivery" else "card_pickup", lang)
        rest = f"{f['items']} · {how}" + (f" · {f['address']}" if f.get("address") else "")
    elif need == "callback":
        rest = wt(f"card_when_{f['when']}", lang) + (f" · {f['topic']}" if f.get("topic") else "")
    elif need == "visit":
        rest = wt(f"card_when_{f['when']}", lang) + (f" · {f['topic']}" if f.get("topic") else "")
    else:
        rest = f["message"]
    return f"{head}: {rest}"


def _clean(value: str, size: int) -> str:
    return " ".join((value or "").split())[:size]


# ---------------- public pages ----------------

@router.get("/card/{code}")
def card_page(code: str, request: Request, lang: str | None = None, db: Session = Depends(get_session)):
    b = _shop(db, code)
    lang = _lang(b, lang)
    return render(request, "card.html", None, lang=lang, needs=NEEDS, **_ctx(b, lang))


@router.get("/card/{code}/ask/{need}")
def card_ask(code: str, need: str, request: Request, lang: str | None = None, db: Session = Depends(get_session)):
    b = _shop(db, code)
    if need not in NEEDS:
        raise HTTPException(404)
    lang = _lang(b, lang)
    items = [] if need not in ("price", "order") else list(db.scalars(
        select(Item.name).where(Item.business_id == b.id, Item.active.is_(True)).order_by(Item.name).limit(200)))
    return render(request, "card_ask.html", None, lang=lang, need=need, token=form_token(b.code), items=items,
                  whens=WHEN, f={}, **_ctx(b, lang))


@router.post("/card/{code}/ask/{need}")
def card_submit(code: str, need: str, request: Request, lang: str = Form("en"), token: str = Form(""),
                website: str = Form(""), name: str = Form(""), phone: str = Form(""), product: str = Form(""),
                qty: str = Form(""), items: str = Form(""), delivery: str = Form("pickup"), address: str = Form(""),
                when: str = Form("today"), topic: str = Form(""), message: str = Form(""), offers: str = Form(""),
                db: Session = Depends(get_session), wa=Depends(get_wa_client), now: datetime = Depends(get_now)):
    b = _shop(db, code)
    if need not in NEEDS:
        raise HTTPException(404)
    lang = _lang(b, lang)
    f = {"name": _clean(name, 80), "phone": phone.strip()[:20], "product": _clean(product, 120), "qty": _clean(qty, 30),
         "items": " ".join(items.split())[:200], "delivery": "delivery" if delivery == "delivery" else "pickup",
         "address": _clean(address, 120), "when": when if when in WHEN else "today", "topic": _clean(topic, 120),
         "message": _clean(message, 200), "offers": bool(offers)}

    def again(error_key: str, status: int = 400):
        resp = render(request, "card_ask.html", None, lang=lang, need=need, token=form_token(b.code), items=[],
                      whens=WHEN, f=f, error=wt(error_key, lang), **_ctx(b, lang))
        resp.status_code = status
        return resp

    if website:  # honeypot: people never see this field
        return render(request, "card_done.html", None, lang=lang, visitor=f["name"], chat="", **_ctx(b, lang))
    if not token_ok(b.code, token):
        return again("card_expired")
    wa_id = credit.normalize_phone(f["phone"])
    if not f["name"] or not wa_id:
        return again("card_need_contact")
    missing = {"price": not f["product"], "order": not f["items"], "other": not f["message"]}.get(need, False)
    if missing:
        return again("card_need_detail")
    if _ip_limited(_client_ip(request)) or _shop_limited(db, b, now):
        return again("too_many", 429)

    owner_line = summary(need, f, b.language)
    joined = subscribe(db, b, f["name"], wa_id, now) if f["offers"] else ""
    if joined == "joined":
        owner_line += " · " + wt("card_also_offers", b.language)
    note = f"{owner_line}"[:300]
    follow = quiet_adjust(now) if need == "callback" and f["when"] in ("now", "today") else parse_when("tomorrow", now)
    lead = leads.by_phone(db, b, wa_id)
    if lead is None:
        lead = leads.add(db, b, f["name"], wa_id, note, follow)
        lead.source = "card"
        leads.schedule_reply_nudge(db, b, lead, now)
    else:
        lead.note = f"{lead.note} | {note}"[-300:] if lead.note else note
        if lead.next_follow_up is None or follow < lead.next_follow_up:
            leads.set_follow_up(db, b, lead, follow)
    if wa_id != b.owner_wa_id:
        Outbox(db, wa, now).notify_owner(b, tr("card_new_lead", b.language, name=f["name"], phone=wa_id,
                                               what=owner_line))
    db.commit()
    shop = b.name or wt("card_the_shop", lang)
    chat = wa_chat(b, wt("card_wa_text", lang, shop=shop, name=f["name"], what=summary(need, f, lang)),
                   who="order" if need == "order" else "follow")
    ctx = _ctx(b, lang) | {"call": call_for(b, "order" if need == "order" else "follow")}
    return render(request, "card_done.html", None, lang=lang, visitor=f["name"], chat=chat, need=need, joined=joined,
                  **ctx)


@router.get("/card/{code}/join")
def card_join(code: str, request: Request, lang: str | None = None, db: Session = Depends(get_session)):
    b = _shop(db, code)
    lang = _lang(b, lang)
    return render(request, "card_join.html", None, lang=lang, token=form_token(b.code), f={}, **_ctx(b, lang))


@router.post("/card/{code}/join")
def card_join_submit(code: str, request: Request, lang: str = Form("en"), token: str = Form(""),
                     website: str = Form(""), name: str = Form(""), phone: str = Form(""), agree: str = Form(""),
                     db: Session = Depends(get_session), wa=Depends(get_wa_client), now: datetime = Depends(get_now)):
    b = _shop(db, code)
    lang = _lang(b, lang)
    f = {"name": _clean(name, 80), "phone": phone.strip()[:20], "agree": bool(agree)}

    def again(error_key: str, status: int = 400):
        resp = render(request, "card_join.html", None, lang=lang, token=form_token(b.code), f=f,
                      error=wt(error_key, lang), **_ctx(b, lang))
        resp.status_code = status
        return resp

    if website:  # honeypot
        return render(request, "card_joined.html", None, lang=lang, visitor=f["name"], joined="joined", chat="",
                      **_ctx(b, lang))
    if not token_ok(b.code, token):
        return again("card_expired")
    wa_id = credit.normalize_phone(f["phone"])
    if not f["name"] or not wa_id:
        return again("card_need_contact")
    if not f["agree"]:
        return again("card_join_tick")
    if _ip_limited(_client_ip(request)) or _joins_limited(db, b, now):
        return again("too_many", 429)
    joined = subscribe(db, b, f["name"], wa_id, now)
    if joined == "joined" and wa_id != b.owner_wa_id:
        Outbox(db, wa, now).notify_owner(b, tr("card_new_member", b.language, name=f["name"], phone=wa_id))
    db.commit()
    shop = b.name or wt("card_the_shop", lang)
    chat = wa_chat(b, wt("card_join_hello", lang, shop=shop, name=f["name"]))
    return render(request, "card_joined.html", None, lang=lang, visitor=f["name"], joined=joined, chat=chat,
                  **_ctx(b, lang))


def _vcard_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", r"\;").replace(",", r"\,").replace("\n", r"\n")


@router.get("/card/{code}/contact.vcf")
def card_vcf(code: str, db: Session = Depends(get_session)):
    b = _shop(db, code)
    name = _vcard_escape(b.name or "Shop")
    lines = ["BEGIN:VCARD", "VERSION:3.0", f"FN:{name}", f"ORG:{name}"]
    whos = ("follow", "order") if two_numbers(b) else ("follow",)
    for who in whos:
        if number_for(b, who):
            lines.append(f"TEL;TYPE=CELL{',VOICE' if calls_on(b, who) else ''}:+{number_for(b, who)}")
    if b.address or b.city:
        lines.append(f"ADR;TYPE=WORK:;;{_vcard_escape(b.address or '')};{_vcard_escape(b.city or '')};;;India")
    if b.card_tagline:
        lines.append(f"NOTE:{_vcard_escape(b.card_tagline)}")
    lines += [f"URL:{card_url(b.code)}", "END:VCARD"]
    safe = re.sub(r"[^\w\-]+", "-", b.name or "shop").strip("-")[:40] or "shop"
    return Response("\r\n".join(lines) + "\r\n", media_type="text/vcard",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.vcf"'})


def qr_target(code: str, to: str | None) -> str:
    """What a QR opens: the card itself (asks the customer what they need), or straight into WhatsApp with the
    order or follow-up person. The WhatsApp QRs go through /card/{code}/wa/{who}, so a printed QR keeps working
    when the owner changes a number."""
    if to in ("join", "group"):
        return f"{card_url(code)}/{to}"
    return f"{card_url(code)}/wa/{to}" if to in WHO else card_url(code)


@router.get("/card/{code}/group")
def card_group(code: str, db: Session = Depends(get_session)):
    """One tap / one scan into the shop's WhatsApp group (or channel); back to the card when none is set. Printed
    group QRs point here, so they keep working when the owner makes a new invite link."""
    from fastapi.responses import RedirectResponse

    b = _shop(db, code)
    return RedirectResponse(b.card_group_link or f"/card/{b.code}", status_code=303)


@router.get("/card/{code}/wa/{who}")
def card_wa(code: str, who: str, lang: str | None = None, db: Session = Depends(get_session)):
    """Scanned WhatsApp QR: open a chat with the right person, a greeting already typed."""
    from fastapi.responses import RedirectResponse

    b = _shop(db, code)
    if who not in WHO:
        raise HTTPException(404)
    lang = _lang(b, lang)
    link = wa_chat(b, wt(f"card_wa_hello_{who}", lang, shop=b.name or wt("card_the_shop", lang)), who=who)
    return RedirectResponse(link or f"/card/{b.code}", status_code=303)


@router.get("/card/{code}/qr.{ext}")
def card_qr(code: str, ext: str, to: str | None = None, db: Session = Depends(get_session)):
    import io

    b = _shop(db, code)
    if ext not in ("svg", "png") or (to is not None and to not in QR_TO):
        raise HTTPException(404)
    buf = io.BytesIO()
    qr = segno.make(qr_target(b.code, to), error="m")
    if ext == "svg":
        qr.save(buf, kind="svg", scale=8, border=2)
        return Response(buf.getvalue(), media_type="image/svg+xml")
    qr.save(buf, kind="png", scale=16, border=2)
    return Response(buf.getvalue(), media_type="image/png",
                    headers={"Content-Disposition": f'attachment; filename="card-qr-{to or "card"}-{b.code}.png"'})


@router.get("/card/{code}/logo.png")
def card_logo(code: str, db: Session = Depends(get_session)):
    """The shop's logo (from Bill design) for the card's badge; 404 when the shop has none."""
    b = _shop(db, code)
    asset_id = logo_id(b)
    a = db.get(MediaAsset, asset_id) if asset_id else None
    if a is None or a.business_id != b.id or a.kind != "logo":
        raise HTTPException(404)
    return Response(a.data, media_type=a.mime or "image/png", headers={"Cache-Control": "public, max-age=3600"})


def image_rows(b: Business, lang: str) -> list[tuple[str, str]]:
    """Label + value rows for the card image, the same facts the card page shows."""
    rows = []
    if two_numbers(b):
        rows.append((wt("card_for_follow", lang), _display(number_for(b))))
        rows.append((wt("card_for_order", lang), _display(number_for(b, "order"))
                     + ("" if calls_on(b, "order") else f" ({wt('card_wa_only', lang)})")))
    elif number_for(b):
        rows.append((wt("card_for_follow", lang), _display(number_for(b))
                     + ("" if calls_on(b, "follow") else f" ({wt('card_wa_only', lang)})")))
    if b.address or b.city:
        rows.append((wt("card_address", lang), ", ".join(x for x in (b.address, b.city) if x)))
    if b.card_hours:
        rows.append((wt("card_hours", lang), b.card_hours))
    if b.card_email:
        rows.append(("Email", b.card_email))
    if b.card_website:
        rows.append((wt("card_website", lang), _host(b.card_website)))
    return rows


@router.get("/card/{code}/card.png")
def card_image(code: str, lang: str | None = None, db: Session = Depends(get_session)):
    """The card as one picture, to share on WhatsApp Status or forward (QR opens the live card)."""
    import io

    from app.promote import media

    b = _shop(db, code)
    lang = _lang(b, lang)
    buf = io.BytesIO()
    segno.make(card_url(b.code), error="m").save(buf, kind="png", scale=10, border=1)
    asset_id = logo_id(b)
    a = db.get(MediaAsset, asset_id) if asset_id else None
    logo = a.data if a is not None and a.business_id == b.id and a.kind == "logo" else None
    png = media.visiting_card(b.name or wt("card_the_shop", lang), b.card_tagline or "", image_rows(b, lang),
                              buf.getvalue(), wt("card_scan", lang), THEMES[theme_of(b)], initials(b.name), logo,
                              card_url(b.code).split("://", 1)[-1])
    safe = re.sub(r"[^\w\-]+", "-", b.name or "shop").strip("-")[:40] or "shop"
    return Response(png, media_type="image/png",
                    headers={"Content-Disposition": f'inline; filename="{safe}-card.png"', "Cache-Control": "no-cache"})


@router.get("/card/{code}/poster")
def card_poster(code: str, request: Request, lang: str | None = None, db: Session = Depends(get_session)):
    b = _shop(db, code)
    lang = _lang(b, lang)
    return render(request, "card_poster.html", None, lang=lang, **_ctx(b, lang))


# ---------------- owner page ----------------

@owner_router.get("/card")
def card_owner(request: Request, view: str = "", v: Viewer = Depends(shop_viewer),
               db: Session = Depends(get_session)):
    """Owner's card page in two views (founder: "Visiting Card lengthy scroll to edit"): Share & QR (preview, link,
    picture, QR codes, offers) and Edit (the form alone, right at the top). A card that is off opens on Edit."""
    b = v.business
    editing = v.is_owner and (view == "edit" or not b.card_on)
    code = pricelist.ensure_code(db, b)
    db.commit()
    phone = b.card_phone or b.owner_wa_id
    qr = segno.make(card_url(code), error="m").svg_inline(scale=6, border=2)
    whos = WHO if two_numbers(b) else ("follow",) if number_for(b) else ()  # one number: one WhatsApp QR
    wa_qrs = [(who, segno.make(qr_target(code, who), error="m").svg_inline(scale=4, border=2), qr_target(code, who))
              for who in whos]
    join_qr = segno.make(qr_target(code, "join"), error="m").svg_inline(scale=4, border=2, svgclass="joinqr")
    group_qr = segno.make(qr_target(code, "group"), error="m").svg_inline(scale=4, border=2, svgclass="joinqr") \
        if b.card_group_link else ""
    members = db.scalar(select(func.count(Contact.id)).where(
        Contact.business_id == b.id, Contact.wa_id.is_not(None), Contact.opted_in_at.is_not(None),
        Contact.opted_out_at.is_(None))) or 0
    return render(request, "card_owner.html", v, tab="more", **(_ctx(b, v.lang) | {
                  "url": card_url(code), "qr": qr, "wa_qrs": wa_qrs}),
                  join_qr=join_qr, join_url=qr_target(code, "join"), members=members, group_qr=group_qr,
                  themes=THEMES, editing=editing,
                  phone10=phone[2:] if phone and len(phone) == 12 else "",
                  order10=b.card_order_phone[2:] if b.card_order_phone else "",
                  phone_calls=b.card_phone_calls, order_calls_set=b.card_order_calls)


async def _owner_post(v: Viewer = Depends(csrf_ok)) -> Viewer:
    return owner_viewer(shop_viewer(v))


EDIT_URL = "/app/card?view=edit"


@owner_router.post("/card")
def card_owner_save(on: str = Form(""), phone: str = Form(""), order_phone: str = Form(""), tagline: str = Form(""),
                    hours: str = Form(""), phone_mode: str = Form("calls"), order_mode: str = Form("wa"),
                    map_url: str = Form(""), group_link: str = Form(""), theme: str = Form(""), pay: str = Form(""),
                    email: str = Form(""), website: str = Form(""), v: Viewer = Depends(_owner_post),
                    db: Session = Depends(get_session),
                    now: datetime = Depends(get_now)):
    b = v.business
    wa_id = credit.normalize_phone(phone) if phone.strip() else None
    order_id = credit.normalize_phone(order_phone) if order_phone.strip() else None
    if (phone.strip() and not wa_id) or (order_phone.strip() and not order_id):
        raise fail(EDIT_URL, v.t("bad_phone"))
    map_url = map_url.strip()
    if map_url and not MAP_RX.match(map_url):
        raise fail(EDIT_URL, v.t("card_bad_map"))
    group_link = group_link.strip()
    if group_link and not GROUP_RX.match(group_link):
        raise fail(EDIT_URL, v.t("card_bad_group"))
    email, website = email.strip(), website.strip()
    if email and not EMAIL_RX.match(email):
        raise fail(EDIT_URL, v.t("card_bad_email"))
    if website and not website.lower().startswith(("http://", "https://")):
        website = "https://" + website
    if website and not WEB_RX.match(website):
        raise fail(EDIT_URL, v.t("card_bad_website"))
    b.card_group_link = group_link[:300] or None
    b.card_email, b.card_website = email.lower() or None, website[:300] or None
    b.card_theme = theme if theme in THEMES and theme != "green" else None
    b.card_pay = bool(pay) and bool(b.upi_vpa)
    b.card_phone, b.card_tagline, b.card_hours = wa_id, _clean(tagline, 120) or None, _clean(hours, 80) or None
    b.card_map_url = map_url[:300] or None
    b.card_order_phone = order_id if order_id != wa_id else None
    b.card_phone_calls, b.card_order_calls = phone_mode == "calls", order_mode == "calls"
    b.card_on = bool(on)
    pricelist.ensure_code(db, b)
    audit(db, v, "card_save", "on" if b.card_on else "off", now)
    db.commit()
    raise back("/app/card", v.t("saved"))
