"""/app/prices: price adjustment (engines/repricing.py). The owner picks which items (category, brand, supplier,
words), how (up/down by % or Rs, or a margin on cost) and rounding, checks every new price, and saves; a saved
change can be undone. Owner only: prices are an owner decision."""

from datetime import datetime

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.db import get_session
from app.engines import repricing, stockcount
from app.engines.repricing import PriceError, Rule, Which
from app.models import Supplier
from app.money import format_inr
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, render
from app.web.pages import owner_post

router = APIRouter(prefix="/app", tags=["web-prices"])


def _err(v: Viewer, e: PriceError) -> str:
    return v.t(f"rp_err_{e.code}", what=e.detail)


def _which(form) -> Which:
    sup = str(form.get("supplier", "")).strip()
    return Which(category=str(form.get("cat", ""))[:60], brand=str(form.get("brand", ""))[:60],
                 supplier_id=int(sup) if sup.isdigit() else None, q=str(form.get("q", "")).strip()[:60])


def _rule(form) -> Rule:
    rounding = str(form.get("rounding", "0"))
    return Rule(field=str(form.get("field", "sale")), how=str(form.get("how", "up_pct")),
                value=repricing.parse_value(str(form.get("value", ""))),
                rounding=int(rounding) if rounding.isdigit() else -1)


SHOWN = 30  # matching items listed under the search (all of them still change)


def _found(db: Session, v: Viewer, form) -> tuple[list, int, str]:
    """The items the filters + words find now (shown as the owner types), how many, and a problem code."""
    try:
        found = repricing.items(db, v.business, _which(form))
    except PriceError as e:
        return [], 0, e.code
    return found[:SHOWN], len(found), ""


def _form_page(request: Request, v: Viewer, db: Session, form=None, **kw):
    form = form or {}
    shown, total, problem = _found(db, v, form)
    return render(request, "prices.html", v, tab="more", step="enter", shown=shown, total=total,
                  find_problem=problem, more=max(0, total - len(shown)),
                  cats=stockcount.categories(db, v.business), brands=repricing.brands(db, v.business),
                  suppliers=repricing.suppliers(db, v.business), f=form, past=repricing.recent(db, v.business),
                  hows=repricing.HOWS, roundings=repricing.ROUNDINGS, inr=format_inr, **kw)


@router.get("/prices")
def prices_page(request: Request, cat: str = "", brand: str = "", supplier: str = "", q: str = "",
                v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    return _form_page(request, v, db, {"cat": cat, "brand": brand, "supplier": supplier, "q": q})


@router.post("/prices")
async def prices_save(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                      now: datetime = Depends(get_now)):
    form = await request.form()
    keep = {k: str(form.get(k, "")) for k in ("cat", "brand", "supplier", "q", "field", "how", "value", "rounding",
                                              "note")}
    try:
        which, rule = _which(form), _rule(form)
        sup = db.get(Supplier, which.supplier_id) if which.supplier_id else None
        sup_name = sup.name if sup is not None and sup.business_id == v.business.id else ""
        if form.get("step") != "save":
            changes = repricing.preview(db, v.business, which, rule)
            if not changes:
                none = not repricing.items(db, v.business, which)
                return _form_page(request, v, db, keep, error=v.t("rp_none_found" if none else "rp_nothing"),
                                  error_field="q" if none else "value")
            return render(request, "prices.html", v, tab="more", step="check", changes=changes, f=keep,
                          rule=rule, which=which.words(sup_name), inr=format_inr,
                          ready=sum(1 for c in changes if c.ok and not c.above_mrp))
        chosen = {int(k[2:]) for k in form if k.startswith("on") and k[2:].isdigit()}
        pc = repricing.record(db, v.business, which, rule, chosen, v.actor, now, keep["note"], sup_name)
    except PriceError as e:
        db.rollback()
        return _form_page(request, v, db, keep, error=_err(v, e))
    if pc is None:
        return _form_page(request, v, db, keep, error=v.t("rp_nothing_ticked"))
    audit(db, v, "price_change", f"#{pc.id} {pc.field} {pc.how} {pc.value} on {len(pc.lines)} items ({pc.which})",
          now)
    db.commit()
    raise back(f"/app/prices/{pc.id}", v.t("rp_saved", n=len(pc.lines)))


@router.get("/prices/{change_id:int}")
def price_change_view(request: Request, change_id: int, v: Viewer = Depends(owner_viewer),
                      db: Session = Depends(get_session)):
    try:
        pc = repricing.get(db, v.business, change_id)
    except PriceError:
        raise fail("/app/prices", v.t("not_found")) from None
    return render(request, "prices.html", v, tab="more", step="view", pc=pc, inr=format_inr, to_ist=to_ist)


@router.post("/prices/{change_id:int}/undo")
def price_change_undo(change_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                      now: datetime = Depends(get_now)):
    try:
        pc = repricing.get(db, v.business, change_id)
        put_back, left = repricing.undo(db, v.business, pc, now)
    except PriceError as e:
        db.rollback()
        raise fail(f"/app/prices/{change_id}", _err(v, e)) from None
    audit(db, v, "price_change_undone", f"#{pc.id}: {put_back} back, {left} changed since", now)
    db.commit()
    msg = v.t("rp_undone", n=put_back) + (" " + v.t("rp_undone_left", n=left) if left else "")
    raise back(f"/app/prices/{change_id}", msg)
