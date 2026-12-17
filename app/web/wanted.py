"""/app/wanted: the wanted list (engines/wanted.py). Owner and staff: staff at the counter note what customers ask
for. Shows no money (low-stock rows show quantities only)."""

from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.engines import wanted
from app.engines.gst import qty_text
from app.engines.wanted import WantedError
from app.models import Item
from app.web.deps import Viewer, audit, back, fail, get_now, render, shop_viewer
from app.web.pages import shop_post

router = APIRouter(prefix="/app", tags=["web-wanted"])
ACTIONS = {"ordered": "ordered", "arrived": "arrived", "done": "done", "drop": "dropped", "reopen": "open"}


@router.get("/wanted")
def wanted_page(request: Request, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    w = wanted.build(db, v.business)
    text = wanted.share_text(v.business, w, v.t("wanted_order_title"))
    names = db.scalars(select(Item.name).where(Item.business_id == v.business.id, Item.active.is_(True))
                       .order_by(Item.name).limit(500)).all()
    return render(request, "wanted.html", v, tab="more", w=w, share=text, names=names,
                  share_link="https://wa.me/?text=" + quote(text), qty=qty_text, quote=quote)


@router.post("/wanted")
def wanted_add(name: str = Form(""), qty: str = Form(""), asked_by: str = Form(""), phone: str = Form(""),
               note: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
               now: datetime = Depends(get_now)):
    try:
        w = wanted.add(db, v.business, name, qty, asked_by, phone, note, actor=v.actor, at=now)
    except WantedError as e:
        raise fail("/app/wanted", v.t(f"wanted_err_{e}")) from None
    audit(db, v, "wanted_add", f"{w.name} {w.qty or ''}".strip(), now)
    db.commit()
    raise back("/app/wanted", v.t("wanted_added", name=w.name))


@router.post("/wanted/{wanted_id:int}")
def wanted_set(wanted_id: int, action: str = Form(""), v: Viewer = Depends(shop_post),
               db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    if action not in ACTIONS:
        raise back("/app/wanted")
    try:
        w = wanted.set_status(db, v.business, wanted.get(db, v.business, wanted_id), ACTIONS[action], now)
    except WantedError as e:
        raise fail("/app/wanted", v.t(f"wanted_err_{e}")) from None
    audit(db, v, "wanted_" + action, w.name, now)
    db.commit()
    raise back("/app/wanted")


@router.post("/wanted/low/{item_id:int}")
def wanted_order_low(item_id: int, qty: str = Form(""), v: Viewer = Depends(shop_post),
                     db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    item = db.get(Item, item_id)
    try:
        if item is None:
            raise WantedError("not_found")
        w = wanted.order_low_item(db, v.business, item, qty, actor=v.actor, at=now)
    except WantedError as e:
        raise fail("/app/wanted", v.t(f"wanted_err_{e}")) from None
    audit(db, v, "wanted_ordered", f"{w.name} {w.qty or ''}".strip(), now)
    db.commit()
    raise back("/app/wanted")
