"""/app/wanted/lists: order lists per supplier (engines/orderlists.py), made from the wanted list or typed. Owner and
staff, like the wanted list; no money shown. Share on WhatsApp (wa.me from the owner's phone) or as a PDF; mark
ordered / not ordered yet; edit details and lines; delete."""

from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.db import get_session
from app.engines import orderlists
from app.engines.orderlists import OrderListError
from app.models import OrderList, Supplier
from app.web.deps import Viewer, audit, back, fail, get_now, render, shop_viewer
from app.web.pages import shop_post

router = APIRouter(prefix="/app/wanted/lists", tags=["web-orderlists"])


def _list(db: Session, v: Viewer, list_id: int) -> OrderList:
    try:
        return orderlists.get(db, v.business, list_id)
    except OrderListError:
        raise HTTPException(404, v.t("not_found")) from None


def _err(v: Viewer, e: Exception) -> str:
    return v.t(f"ol_err_{e}")


def _suppliers(db: Session, v: Viewer) -> list[str]:
    return db.scalars(select(Supplier.name).where(Supplier.business_id == v.business.id)
                      .order_by(Supplier.name).limit(300)).all()


def _form(request, v, db, ol=None, **kw):
    return render(request, "orderlist_form.html", v, tab="more", ol=ol, suppliers=_suppliers(db, v),
                  sup=orderlists.supplier_name(db, ol) if ol else "", picks=orderlists.picks(db, v.business), **kw)


def _fname(ol: OrderList) -> str:
    return f"order-list-{ol.id}.pdf"


@router.get("/new")
def list_new(request: Request, supplier: str = "", v: Viewer = Depends(shop_viewer),
             db: Session = Depends(get_session)):
    return _form(request, v, db, typed={"supplier": supplier})


@router.post("")
def list_create(supplier: str = Form(""), phone: str = Form(""), title: str = Form(""), note: str = Form(""),
                add_all: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                now: datetime = Depends(get_now)):
    try:
        ol = orderlists.create(db, v.business, supplier, phone, title, note, actor=v.actor, at=now)
        if add_all:
            ps = orderlists.picks(db, v.business, ol)
            orderlists.add_picked(db, v.business, ol, [p.id for p in ps if p.kind == "req"],
                                  {p.id: p.qty or "" for p in ps if p.kind == "low"}, now)
    except OrderListError as e:
        raise fail("/app/wanted/lists/new", _err(v, e)) from None
    audit(db, v, "orderlist_add", f"#{ol.id} {orderlists.supplier_name(db, ol) or '-'}", now)
    db.commit()
    raise back(f"/app/wanted/lists/{ol.id}", v.t("ol_saved"))


@router.get("/{list_id:int}")
def list_view(request: Request, list_id: int, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    ol = _list(db, v, list_id)
    text = orderlists.share_text(db, v.business, ol, v.t("wanted_order_title"), v.t("ol_general"))
    phone = orderlists.phone_of(db, ol) or ""
    return render(request, "orderlist.html", v, tab="more", ol=ol, sup=orderlists.supplier_name(db, ol),
                  phone=phone, share=text, wa=f"https://wa.me/{phone}?text={quote(text)}",
                  picks=orderlists.picks(db, v.business, ol) if ol.status == "draft" else [],
                  came=orderlists.arrived(db, ol), fname=_fname(ol), to_ist=to_ist)


@router.get("/{list_id:int}/edit")
def list_edit(request: Request, list_id: int, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    return _form(request, v, db, ol=_list(db, v, list_id))


@router.post("/{list_id:int}/edit")
def list_update(list_id: int, supplier: str = Form(""), phone: str = Form(""), title: str = Form(""),
                note: str = Form(""), v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                now: datetime = Depends(get_now)):
    ol = _list(db, v, list_id)
    try:
        orderlists.update(db, v.business, ol, supplier, phone, title, note, at=now)
    except OrderListError as e:
        raise fail(f"/app/wanted/lists/{list_id}/edit", _err(v, e)) from None
    audit(db, v, "orderlist_edit", f"#{ol.id}", now)
    db.commit()
    raise back(f"/app/wanted/lists/{list_id}", v.t("ol_saved"))


@router.post("/{list_id:int}/line")
def list_add_line(list_id: int, name: str = Form(""), qty: str = Form(""), unit: str = Form(""),
                  v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                  now: datetime = Depends(get_now)):
    ol = _list(db, v, list_id)
    try:
        ln = orderlists.add_line(db, v.business, ol, name, qty, unit, at=now)
    except OrderListError as e:
        raise fail(f"/app/wanted/lists/{list_id}#addline", _err(v, e)) from None
    audit(db, v, "orderlist_line", f"#{ol.id} {orderlists.line_text(ln)}", now)
    db.commit()
    raise back(f"/app/wanted/lists/{list_id}#addline", v.t("wanted_added", name=ln["name"]))


@router.post("/{list_id:int}/pick")
async def list_pick(request: Request, list_id: int, v: Viewer = Depends(shop_post),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Ticked wanted-list rows: req=<WantedItem id> repeated, low=<Item id> repeated with lowq<id>=qty."""
    ol = _list(db, v, list_id)
    form = await request.form()
    reqs = [int(x) for x in form.getlist("req") if str(x).isdigit()]
    low = {int(x): str(form.get(f"lowq{x}", "")) for x in form.getlist("low") if str(x).isdigit()}
    try:
        n = orderlists.add_picked(db, v.business, ol, reqs, low, now)
    except OrderListError as e:
        raise fail(f"/app/wanted/lists/{list_id}", _err(v, e)) from None
    if not n:
        raise fail(f"/app/wanted/lists/{list_id}", v.t("sel_none"))
    audit(db, v, "orderlist_pick", f"#{ol.id} {n}", now)
    db.commit()
    raise back(f"/app/wanted/lists/{list_id}", v.t("ol_added", n=n))


@router.post("/{list_id:int}/lines")
async def list_lines(request: Request, list_id: int, v: Viewer = Depends(shop_post),
                     db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Save the quantities (q<i>); remove=<i> takes that one line off."""
    ol = _list(db, v, list_id)
    form = await request.form()
    n = len(ol.lines or [])
    qtys = {i: str(form.get(f"q{i}")) for i in range(n) if form.get(f"q{i}") is not None}
    rm = str(form.get("remove", ""))
    remove = {int(rm)} if rm.isdigit() else set()
    try:
        orderlists.save_lines(db, v.business, ol, qtys, remove, now)
    except OrderListError as e:
        raise fail(f"/app/wanted/lists/{list_id}", _err(v, e)) from None
    audit(db, v, "orderlist_lines", f"#{ol.id}", now)
    db.commit()
    raise back(f"/app/wanted/lists/{list_id}", v.t("ol_saved"))


@router.post("/{list_id:int}/ordered")
def list_ordered(list_id: int, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    ol = _list(db, v, list_id)
    try:
        orderlists.mark_ordered(db, v.business, ol, actor=v.actor, at=now)
    except OrderListError as e:
        raise fail(f"/app/wanted/lists/{list_id}", _err(v, e)) from None
    audit(db, v, "orderlist_ordered", f"#{ol.id}", now)
    db.commit()
    raise back(f"/app/wanted/lists/{list_id}", v.t("ol_marked"))


@router.post("/{list_id:int}/unorder")
def list_unorder(list_id: int, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    ol = _list(db, v, list_id)
    orderlists.unmark(db, v.business, ol, at=now)
    audit(db, v, "orderlist_unorder", f"#{ol.id}", now)
    db.commit()
    raise back(f"/app/wanted/lists/{list_id}", v.t("ol_unmarked"))


@router.post("/{list_id:int}/delete")
def list_delete(list_id: int, v: Viewer = Depends(shop_post), db: Session = Depends(get_session),
                now: datetime = Depends(get_now)):
    ol = _list(db, v, list_id)
    detail = f"#{ol.id} {orderlists.supplier_name(db, ol) or '-'} {len(ol.lines or [])} lines"
    orderlists.delete(db, v.business, ol, at=now)
    audit(db, v, "orderlist_delete", detail, now)
    db.commit()
    raise back("/app/wanted", v.t("ol_deleted"))


@router.get("/{list_id:int}.pdf")
def list_pdf(list_id: int, v: Viewer = Depends(shop_viewer), db: Session = Depends(get_session)):
    ol = _list(db, v, list_id)
    words = {k: v.t(f"ol_pdf_{k}") for k in ("title", "to", "item", "date", "made")}
    words.update(general=v.t("ol_general"), qty=v.t("stock_qty"), unit=v.t("ol_unit"), note=v.t("ol_note_short"))
    return Response(orderlists.pdf(db, v.business, ol, words), media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="{_fname(ol)}"'})
