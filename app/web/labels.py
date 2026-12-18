"""Barcode labels (engines/labels.py) and the shop's own barcodes for items without one (engines/barcodes.py).

/app/items/labels: pick items and how many labels of each (from a search, one item, or what a purchase brought in),
paper A4 sheet / 58 / 80 mm roll, price + MRP on or off -> labels.pdf (open, share, print) or labels.bin (ESC/POS
bytes for the Bluetooth printer, sent by app.js like a bill receipt). Owner and staff (prices are on the shelf anyway).
POST /app/items/barcodes (owner): codes for every item that has none."""

from decimal import ROUND_CEILING, Decimal, InvalidOperation

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.engines import barcodes, gst, item_search, labels, pricing, receipt, stock
from app.models import Item, PurchaseBill, StockMove
from app.web.deps import Viewer, audit, back, get_now, render, shop_viewer
from app.web.pages import owner_post

router = APIRouter(prefix="/app", tags=["web-labels"])
SIZES = ("a4", "58", "80")
SHOWN = 200  # items on the page at a time


def _copies(raw: str | None) -> int:
    try:
        return max(0, min(int((raw or "").strip() or 0), labels.MAX_COPIES))
    except ValueError:
        return 0


def _whole(q: Decimal) -> int:
    return max(0, min(int(q.to_integral_value(rounding=ROUND_CEILING)), labels.MAX_COPIES))


def _bought(db: Session, v: Viewer, purchase_id: int) -> dict[int, int]:
    """Item id -> labels for what this purchase brought in (qty rounded up)."""
    pb = db.get(PurchaseBill, purchase_id)
    if pb is None or pb.business_id != v.business.id:
        return {}
    got: dict[int, Decimal] = {}
    for item_id, qty in db.execute(select(StockMove.item_id, StockMove.qty).where(
            StockMove.business_id == v.business.id, StockMove.purchase_id == pb.id, StockMove.kind == "purchase",
            StockMove.cancels_id.is_(None))):
        try:
            got[item_id] = got.get(item_id, Decimal(0)) + Decimal(qty)
        except InvalidOperation:
            continue
    return {k: _whole(q) for k, q in got.items() if q > 0}


@router.get("/items/labels")
def labels_page(request: Request, q: str = "", cat: str = "", id: str = "", purchase: str = "", ids: str = "",
                v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    """ids=1,2,3: the items ticked on the item list (one label each to start with)."""
    base = select(Item).where(Item.business_id == v.business.id, Item.active.is_(True))
    preset: dict[int, int] = {}
    picked = [int(x) for x in ids.split(",") if x.strip().isdigit()][:SHOWN] if ids else []
    if picked:
        rows = list(db.scalars(base.where(Item.id.in_(picked)).order_by(Item.name)))
        preset = {r.id: 1 for r in rows}
    elif purchase.isdigit():
        preset = _bought(db, v, int(purchase))
        rows = list(db.scalars(base.where(Item.id.in_(list(preset) or [0])).order_by(Item.name)))
    elif id.isdigit():
        rows = list(db.scalars(base.where(Item.id == int(id))))
        preset = {r.id: 1 for r in rows}
    elif q.strip():
        hit = barcodes.find(db, v.business.id, q[:80]) if barcodes.looks_like(q) else None
        if hit is not None:
            rows = [hit]
        else:
            ids = [h.id for h in item_search.find(db, v.business.id, q.strip()[:80], limit=SHOWN)]
            found = {it.id: it for it in db.scalars(base.where(Item.id.in_(ids or [0])))}
            rows = [found[i] for i in ids if i in found]
    else:
        stmt = base.order_by(Item.name).limit(SHOWN)
        if cat == "-":
            stmt = stmt.where(Item.category.is_(None))
        elif cat:
            stmt = stmt.where(Item.category == cat)
        rows = list(db.scalars(stmt))
    categories = sorted({c for c in db.scalars(select(Item.category).where(
        Item.business_id == v.business.id, Item.active.is_(True), Item.category.is_not(None)).distinct()) if c},
        key=str.lower)
    on_hand = stock.on_hand(db, v.business, rows)
    rw = str(v.business.receipt_width or 58)
    return render(request, "item_labels.html", v, tab="more", rows=rows, q=q, cat=cat, categories=categories,
                  preset=preset, id=id, picked=bool(picked), purchase=purchase if purchase.isdigit() else "", rw=rw,
                  stock={k: _whole(qty) for k, qty in on_hand.items() if qty is not None and qty > 0},
                  price_of=lambda it: labels.price_text(v.business, it), missing=barcodes.missing(db, v.business.id),
                  qty=gst.qty_text, shown_max=SHOWN, sizes=SIZES, price_incl=pricing.incl_prices(v.business))


def _picked(request: Request, v: Viewer, db: Session) -> list[labels.Label]:
    """n<item id>=copies from the query string; only this shop's items."""
    want: dict[int, int] = {}
    for key, raw in request.query_params.multi_items():
        if key.startswith("n") and key[1:].isdigit():
            c = _copies(raw)
            if c:
                want[int(key[1:])] = c
        if len(want) > labels.MAX_LABELS:
            break
    if not want:
        return []
    items = {it.id: it for it in db.scalars(select(Item).where(Item.business_id == v.business.id,
                                                               Item.id.in_(list(want))))}
    return [labels.Label(items[i], c) for i, c in want.items() if i in items]


def _opts(request: Request) -> tuple[bool, bool, bool]:
    p = request.query_params
    if p.get("set") != "1":  # a link with no ticks given: price and MRP on
        return True, True, True
    return p.get("price") == "1", p.get("mrp") == "1", p.get("shop") == "1"


@router.get("/items/labels.pdf")
def labels_pdf(request: Request, size: str = "a4", v: Viewer = Depends(shop_viewer),
               db: Session = Depends(get_session)):
    picked = _picked(request, v, db)
    price, mrp, shop = _opts(request)
    if size in ("58", "80"):
        data = labels.roll_pdf(v.business, picked, int(size), price, mrp)
    else:
        data = labels.a4_pdf(v.business, picked, price, mrp, shop)
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="barcode-labels.pdf"',
                             "Cache-Control": "no-store"})


def _roll(request: Request, v: Viewer, db: Session, size: str):
    width = receipt.paper(size if size in ("58", "80") else v.business.receipt_width)
    price, mrp, _ = _opts(request)
    return labels.roll_rows(v.business, _picked(request, v, db), price, mrp), width


@router.get("/items/labels.bin")
def labels_bin(request: Request, size: str = "", v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    """ESC/POS bytes for the Bluetooth label / receipt printer (58 or 80 mm; A4 picked -> the shop's printer width)."""
    rows, width = _roll(request, v, db, size)
    return Response(receipt.escpos(rows, width), media_type="application/octet-stream",
                    headers={"Content-Disposition": 'attachment; filename="labels.bin"', "Cache-Control": "no-store"})


@router.get("/items/labels.png")
def labels_png(request: Request, size: str = "", v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    rows, width = _roll(request, v, db, size)
    return Response(receipt.preview(rows, width), media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/items/barcodes")
def make_barcodes(v: Viewer = Depends(owner_post), db: Session = Depends(get_session), now=Depends(get_now)):
    """The shop's own barcode for every item that has none (a real pack barcode can be typed or scanned over it)."""
    n = barcodes.assign_missing(db, v.business.id)
    if not n:
        raise back("/app/items/labels", v.t("bc_none_missing"), "info")
    audit(db, v, "barcodes_made", str(n), now)
    db.commit()
    raise back("/app/items/labels", v.t("bc_made", n=n))
