"""Items (product master with HSN/GST) and customer billing details. Owner edits prices; staff can view."""

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.engines import gst, matching, places, pricing, stock
from app.models import Item
from app.money import format_inr, parse_amount
from app.web.deps import Viewer, audit, back, get_now, owner_viewer, render, shop_viewer
from app.web.pages import _contact, owner_post, shop_post

router = APIRouter(prefix="/app", tags=["web-catalog"])


def _rupees(paise: int | None) -> str:
    if paise is None:
        return ""
    return f"{paise // 100}" if paise % 100 == 0 else f"{paise // 100}.{paise % 100:02d}"


@router.get("/items")
def item_list(request: Request, q: str = "", cat: str = "", v: Viewer = Depends(shop_viewer),
              db: Session = Depends(get_session)):
    return _items_page(request, v, db, q, cat)


@router.get("/items/{item_id}")
def item_edit(item_id: int, request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    item = db.get(Item, item_id)
    if item is None or item.business_id != v.business.id:
        raise back("/app/items", v.t("not_found"))
    return _items_page(request, v, db, "", "", edit=item)


def _items_page(request: Request, v: Viewer, db: Session, q: str, cat: str, edit: Item | None = None):
    """The item list as a table grouped by category (filter by category or search name/brand/HSN); the owner also
    sees cost, margin and stock on hand, and the add / edit form."""
    everything = list(db.scalars(select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))
                                 .order_by(Item.name)))
    categories = sorted({i.category for i in everything if i.category}, key=str.lower)
    brands = sorted({i.brand for i in everything if i.brand}, key=str.lower)
    rows = everything
    if cat == "-":
        rows = [i for i in rows if not i.category]
    elif cat:
        rows = [i for i in rows if (i.category or "").lower() == cat.lower()]
    if q.strip():
        n = q.strip().lower()[:40]
        rows = [i for i in rows if n in i.name.lower() or n in (i.brand or "").lower() or n in (i.hsn or "")]
    rows = rows[:300]
    info = {}
    if v.is_owner:
        incl = pricing.incl_prices(v.business)
        on_hand = {r.item.id: r.qty for r in stock.summary(db, v.business)}
        for it in rows:
            m = pricing.margin_of(it.price_paise, it.cost_paise, it.gst_bp, incl) if it.cost_paise else None
            qty = on_hand.get(it.id)
            info[it.id] = {"cost": format_inr(it.cost_paise) if it.cost_paise else "",
                           "margin": f"{m.bp / 100:.1f}".rstrip("0").rstrip(".") + "%" if m is not None else "",
                           "loss": m is not None and m.paise < 0,
                           "stock": gst.qty_text(qty) if qty is not None else ""}
    groups: dict[str, list[Item]] = {}
    for it in rows:
        groups.setdefault(it.category or "", []).append(it)
    ordered = sorted(groups.items(), key=lambda g: (g[0] == "", g[0].lower()))
    spots = {p.id: p.name for p in places.places(db, v.business)}
    return render(request, "items.html", v, tab="more", groups=ordered, count=len(rows), q=q, cat=cat,
                  categories=categories, brands=brands, info=info, rupees=_rupees, edit=edit, spots=spots,
                  sale_ex=gst.charges_gst(v.business) and not pricing.incl_prices(v.business))


def _qty(raw: str) -> str | None:
    from decimal import Decimal, InvalidOperation

    try:
        q = Decimal(raw.strip())
    except InvalidOperation:
        return None
    return gst.qty_text(q) if q >= 0 else None


@router.post("/items")
def item_save(request: Request, item_id: str = Form(""), name: str = Form(""), hsn: str = Form(""),
              unit: str = Form(""), gst_rate: str = Form(""), price: str = Form(""), purchase: str = Form(""),
              mrp: str = Form(""), opening: str = Form(""), reorder: str = Form(""), category: str = Form(""),
              brand: str = Form(""), v: Viewer = Depends(owner_post),
              db: Session = Depends(get_session),
              now: datetime = Depends(get_now)):
    name, hsn = " ".join(name.split())[:80], hsn.strip()
    bp = gst.parse_rate(gst_rate)
    if not name or bp is None or (hsn and not gst.HSN_RX.match(hsn)):
        raise back("/app/items", v.t("bad_line"))
    item = db.get(Item, int(item_id)) if item_id.isdigit() else None
    if item is not None and item.business_id != v.business.id:
        raise back("/app/items", v.t("not_found"))
    same = db.scalar(select(Item).where(Item.business_id == v.business.id, Item.name == name))
    if item is None and same is None:  # "Cylinder 61 KG" when "Cylinder 61kg" exists: don't make a second item
        others = list(db.scalars(select(Item.name).where(Item.business_id == v.business.id, Item.active.is_(True))))
        m = matching.similar(name, others)
        if m is not None and m.same:
            raise back("/app/items", v.t("item_same", name=m.name))
    if item is None:
        item = same or Item(business_id=v.business.id, name=name, created_at=now)
        db.add(item)
    elif same is not None and same.id != item.id:
        raise back("/app/items", v.t("item_exists"))
    item.name, item.hsn, item.unit, item.gst_bp, item.active = name, hsn or None, unit.strip()[:10] or None, bp, True
    item.price_paise = parse_amount(price) if price.strip() else None
    item.purchase_paise = parse_amount(purchase) if purchase.strip() else None
    item.mrp_paise = parse_amount(mrp) if mrp.strip() else item.mrp_paise
    item.category = " ".join(category.split())[:60] or None
    item.brand = " ".join(brand.split())[:60] or None
    item.opening_stock = _qty(opening) or item.opening_stock
    item.reorder_level = _qty(reorder) or item.reorder_level
    audit(db, v, "item", name, now)
    db.commit()
    raise back("/app/items", v.t("saved"))


@router.post("/items/{item_id}/remove")
def item_remove(item_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                now: datetime = Depends(get_now)):
    item = db.get(Item, item_id)
    if item is None or item.business_id != v.business.id:
        raise back("/app/items", v.t("not_found"))
    item.active = False  # old invoices keep their copy of the line
    audit(db, v, "item_remove", item.name, now)
    db.commit()
    raise back("/app/items", v.t("saved"))


@router.post("/customers/{contact_id}/details")
def customer_details(contact_id: int, company: str = Form(""), gstin: str = Form(""), address: str = Form(""),
                     state: str = Form(""), email: str = Form(""), v: Viewer = Depends(shop_post),
                     db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    c = _contact(db, v, contact_id)
    g = gst.clean_gstin(gstin) if gstin.strip() else None
    if gstin.strip() and g is None:
        raise back(f"/app/customers/{c.id}", v.t("bad_gstin"))
    c.company, c.gstin = company.strip()[:120] or None, g
    c.address = " ".join(address.split())[:300] or None
    c.state_code = g[:2] if g else (state if state in gst.STATES else None)
    c.email = email.strip()[:254] or None
    audit(db, v, "customer_details", c.name, now)
    db.commit()
    raise back(f"/app/customers/{c.id}", v.t("saved"))
