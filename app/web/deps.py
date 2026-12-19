"""Shared web plumbing: templates, the logged-in viewer, CSRF check, clock, flash messages, audit log."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from fastapi import Depends, HTTPException, Request
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.db import get_session
from app.i18n import NAMES, SUPPORTED
from app.models import AuditLog, Business, StaffUser, User, WebSession, utcnow
from app.money import format_inr
from app.web import security
from app.web.assets import VERSION as ASSET_V
from app.web.strings import t as wt

templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.globals.update(asset_v=ASSET_V, inr=format_inr, LANGS=[(code, NAMES[code]) for code in SUPPORTED])


def support_contact() -> dict | None:
    """BizSaathi's own help email/phone from settings (SUPPORT_EMAIL, SUPPORT_PHONE), or None when unset."""
    from app.config import get_settings

    s = get_settings()
    email = s.support_email.strip() if "@" in s.support_email else ""
    digits = "".join(ch for ch in s.support_phone if ch.isdigit())
    phone = ("91" + digits) if len(digits) == 10 else (digits if len(digits) == 12 and digits.startswith("91") else "")
    if not (email or phone):
        return None
    return {"email": email, "phone": phone, "display": f"+91 {phone[2:7]} {phone[7:]}" if phone else ""}


templates.env.globals["support_contact"] = support_contact


def assistant_on(v=None) -> bool:
    """The assistant box (/app/assistant) is shown only when the server has AI and this shop switched AI on."""
    from app.models import shop_ai

    return shop_ai(v.business if v is not None else None)


templates.env.globals["assistant_on"] = assistant_on


def get_now() -> datetime:
    """Overridden in tests."""
    return utcnow()


@dataclass
class Viewer:
    row: WebSession
    role: str  # owner | staff | founder | user (logged in, no business yet)
    business: Business | None
    staff: StaffUser | None
    user: User | None = None

    @property
    def lang(self) -> str:
        return ((self.business.language if self.business else None)
                or (self.user.language if self.user else None) or "en")

    @property
    def is_owner(self) -> bool:
        return self.role == "owner"

    @property
    def actor(self) -> str:
        return f"staff:{self.staff.id}" if self.staff else self.role

    def t(self, key: str, **kw) -> str:
        return wt(key, self.lang, **kw)


def _redirect(to: str) -> HTTPException:
    return HTTPException(303, headers={"Location": to})


def viewer(request: Request, db: Session = Depends(get_session), now: datetime = Depends(get_now)) -> Viewer:
    row = security.find_session(db, request.cookies.get(security.COOKIE), now)
    if row is None:
        raise _redirect("/login")
    business = db.get(Business, row.business_id) if row.business_id else None
    staff = db.get(StaffUser, row.staff_id) if row.staff_id else None
    if row.role == "staff" and (staff is None or not staff.active or staff.business_id != row.business_id):
        row.revoked = True
        db.commit()
        raise _redirect("/login")
    user = db.get(User, row.user_id) if row.user_id else None
    return Viewer(row, row.role, business, staff, user)


def shop_ai_client(v: Viewer):
    """The AI client for this viewer's shop, or None when the server has no AI or the shop switched it off."""
    from app.ai.claude import get_ai

    return get_ai() if v.business is not None and v.business.ai_on else None  # get_ai(): None without AI_ENABLED


def shop_viewer(v: Viewer = Depends(viewer)) -> Viewer:
    if v.role not in ("owner", "staff") or v.business is None:
        raise _redirect({"founder": "/admin", "user": "/setup"}.get(v.role, "/login"))
    return v


def owner_viewer(v: Viewer = Depends(shop_viewer)) -> Viewer:
    if not v.is_owner:
        raise HTTPException(403, v.t("owner_only"))
    return v


def founder_viewer(v: Viewer = Depends(viewer)) -> Viewer:
    if v.role != "founder":
        raise HTTPException(403, "Founder only")
    return v


async def csrf_ok(request: Request, v: Viewer = Depends(viewer)) -> Viewer:
    form = await request.form()
    if not security.same(str(form.get("csrf") or ""), v.row.csrf):
        raise HTTPException(403, "Form expired. Go back, reload the page and try again.")
    return v


def audit(db: Session, v: Viewer, action: str, detail: str = "", now: datetime | None = None) -> None:
    db.add(AuditLog(business_id=v.business.id if v.business else None, actor=v.actor, action=action,
                    detail=detail[:300] or None, created_at=now or utcnow()))


# Bottom bar (like the leading billing apps): Home | Sales | Customers | Items | More. Pages that pass tab="more"
# but belong to Sales or Items light up that tab instead, by the start of their path.
NAV_OF = (("/app/bills", "bills"), ("/app/credit-notes", "bills"), ("/app/quotes", "bills"),
          ("/app/items", "items"), ("/app/stock", "items"), ("/app/places", "items"), ("/app/find", "items"),
          ("/app/wanted", "items"), ("/app/prices", "items"))


# The name in the green top bar (founder review 2026-12-17: every page said the shop's name, so the owner couldn't
# tell where they were). Exact paths first, then the section a deeper page belongs to; Home keeps the shop's name,
# and a template's own {% block heading %} (customer name, voice, card) still wins.
PAGE_TITLES = {
    "/app/bills": "bt_sales", "/app/bills/new": "bt_sales", "/app/bills/photo": "photo_bill_title",
    "/app/payments": "q_payment",
    "/app/quotes": "qt_list", "/app/quotes/new": "qt_new", "/app/pricelist": "pricelist",
    "/app/purchases": "pur_new_title", "/app/purchases/new": "pur_new_title", "/app/purchases/upload": "pur_from_doc",
    "/app/suppliers": "suppliers", "/app/items": "items_title", "/app/items/labels": "lb_title",
    "/app/items/categories": "cat_title",
    "/app/stock": "stock_title", "/app/invite": "inv_title",
    "/app/stock/count": "stk_title", "/app/stock/adjust": "stk_title", "/app/prices": "rp_title",
    "/app/wanted": "wanted_title", "/app/wanted/lists/new": "ol_new",
    "/app/places": "places_title", "/app/find": "places_title", "/app/leads": "leads",
    "/app/promote": "promote", "/app/card": "card_title", "/app/reports": "rpt_title", "/app/expenses": "ex_title",
    "/app/books": "books_title", "/app/books/daybook": "daybook", "/app/books/trial": "trial_balance",
    "/app/books/pnl": "pnl_title", "/app/books/balance-sheet": "bs_title", "/app/books/cashbook": "cashbook",
    "/app/books/opening": "opening_title", "/app/books/voucher/new": "new_voucher", "/app/books/year-end": "ye_title",
    "/app/gst": "gst_title", "/app/settings": "settings", "/app/settings/bill": "bd_title", "/app/staff": "staff",
    "/app/settings/delete": "del_title",
    "/app/plan": "plan", "/app/import": "import_title", "/app/customers": "customers",
    "/app/customers/new": "add_customer", "/app/customers/scan": "add_customer", "/app/more": "more",
}
TITLE_SECTIONS = (("/app/wanted/lists/", "wanted_order_title"),
                  ("/app/bills/", "bills"), ("/app/credit-notes/", "bills"), ("/app/quotes/", "qt_list"),
                  ("/app/purchases/", "purchases"), ("/app/suppliers/", "suppliers"), ("/app/items/", "items_title"),
                  ("/app/stock/", "stock_title"), ("/app/places/", "places_title"), ("/app/promote/", "promote"),
                  ("/app/books/", "books_title"), ("/app/customers/", "customers"))


def page_title(path: str) -> str | None:
    """The string key of the page's name for the top bar, or None (Home and pages outside the shop app)."""
    if path in PAGE_TITLES:
        return PAGE_TITLES[path]
    for start, key in TITLE_SECTIONS:
        if path.startswith(start):
            return key
    return None


def nav_tab(path: str, tab: str | None) -> str | None:
    if tab in (None, "more"):
        for start, name in NAV_OF:
            if path == start or path.startswith(start + "/") or path.startswith(start + "."):
                return name
    return tab


def render(request: Request, name: str, v: Viewer | None, lang: str = "en", **ctx):
    lang = v.lang if v else lang
    ctx["tab"] = nav_tab(request.url.path, ctx.get("tab"))
    if v and v.business and "page_title" not in ctx and (key := page_title(request.url.path)):
        ctx["page_title"] = wt(key, lang)
    ctx.update(request=request, v=v, lang=lang, t=lambda key, **kw: wt(key, lang, **kw),
               csrf=v.row.csrf if v else ctx.get("csrf", ""))
    ctx["flash"], ctx["flash_kind"] = _flash(request)
    if ctx["flash_kind"] == "error" and not ctx.get("error"):  # a refusal carried over a redirect: the red box
        ctx["error"], ctx["flash"] = ctx["flash"], None
    elif ctx.get("error") and "error_title" not in ctx and request.method == "POST" and request.url.path[:4] == "/app":
        ctx["error_title"] = wt("err_not_saved", lang)  # a shop form shown again: say plainly nothing was saved
    return templates.TemplateResponse(request, name, ctx)


KINDS = ("ok", "info", "error")  # how the next page shows a message: green toast | grey toast | red box


def _sig(msg: str, kind: str) -> str:
    return security.keyed_hash("flash:" + msg if kind == "ok" else f"flash:{kind}:" + msg)[:20]


def _flash(request: Request) -> tuple[str | None, str]:
    """Only messages we made ourselves are shown (signed, kind included), so a crafted link can't put text on our
    pages or turn a success into an error."""
    q = request.query_params
    msg, sig, kind = q.get("msg"), q.get("s"), q.get("k") or "ok"
    if not msg or kind not in KINDS or not security.same(sig, _sig(msg, kind)):
        return None, "ok"
    return msg, kind


def back(to: str, msg: str | None = None, kind: str = "ok") -> HTTPException:
    """Redirect after a POST (post-redirect-get), with an optional one-line message shown on the next page:
    kind "ok" = done (green toast), "info" = nothing changed / a tip (grey toast), "error" = refused (red box)."""
    to, hash_, frag = to.partition("#")  # the message goes before a #part, which the browser keeps to itself
    sep = "&" if "?" in to else "?"
    if not msg:
        return _redirect(to + hash_ + frag)
    k = "" if kind == "ok" else f"&k={kind}"
    return _redirect(f"{to}{sep}msg={quote(msg)}{k}&s={_sig(msg, kind)}{hash_}{frag}")


def fail(to: str, msg: str) -> HTTPException:
    """back() for a refusal: the next page shows msg in the red "couldn't save" box, not a green toast."""
    return back(to, msg, "error")


def gstin_error(v, raw: str) -> str:
    """The owner-facing reason a typed GSTIN was refused (length, state code, layout or check character)."""
    from app.engines.gst import gstin_problem

    key, values = gstin_problem(raw)
    return v.t(key, **values)


BULK_MAX = 500  # rows one bulk action (_bulk.html) may touch


def picked_ids(form) -> list[int]:
    """The ticked rows of a bulk bar (_bulk.html): ids=<n> repeated, each once, at most BULK_MAX. The handler still
    loads them filtered by business_id."""
    out: list[int] = []
    for raw in form.getlist("ids"):
        raw = str(raw).strip()
        if raw.isdigit() and int(raw) not in out:
            out.append(int(raw))
        if len(out) >= BULK_MAX:
            break
    return out
