"""/app/stock/count: stock count (engines/stockcount.py). The owner types what is really on the shelf (on the page, a
category or search at a time, or by uploading a sheet for a big count), checks the changes, and saves: the stock
becomes the counted quantity. A saved count can be undone. Owner only, like the stock page."""

from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.db import get_session
from app.engines import sheets, stock, stockcount, units
from app.engines.gst import qty_text
from app.engines.stockcount import CountError
from app.money import format_inr
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, render
from app.web.pages import owner_post

router = APIRouter(prefix="/app", tags=["web-stock-count"])
PAGE = 100
MAX_BYTES = 5 * 1024 * 1024


def _err(v: Viewer, e: CountError) -> str:
    return v.t(f"count_err_{e.code}", what=e.detail)


@router.get("/stock/count")
def count_page(request: Request, q: str = "", cat: str = "", page: int = 1, v: Viewer = Depends(owner_viewer),
               db: Session = Depends(get_session)):
    page = max(page, 1)
    items, n = stockcount.items_for(db, v.business, q.strip()[:60], cat[:60], PAGE, (page - 1) * PAGE)
    have = stock.on_hand(db, v.business, items)
    return render(request, "stock_count.html", v, tab="more", step="enter", items=items, have=have, n=n, q=q,
                  cat=cat, page=page, pages=max((n + PAGE - 1) // PAGE, 1), cats=stockcount.categories(db, v.business),
                  counts=stockcount.recent(db, v.business), qty=qty_text, conv=units.of)


def _counted(form) -> dict[int, Decimal]:
    out: dict[int, Decimal] = {}
    for key, raw in form.items():
        if key.startswith("c") and key[1:].isdigit():
            q = stockcount.parse_qty(raw)
            if q is not None:
                out[int(key[1:])] = q
    return out


def _check(request: Request, v: Viewer, db: Session, counted: dict[int, Decimal], note: str = "",
           unknown: list[str] | None = None):
    found = stockcount.changes(db, v.business, counted)
    if not found:
        raise fail("/app/stock/count", v.t("count_nothing"))
    rows = {r.item.id: r for r in stock.summary(db, v.business)} if found else {}
    diff_value = sum(int(c.diff * (rows[c.item.id].avg_paise if c.item.id in rows else 0)) for c in found)
    return render(request, "stock_count.html", v, tab="more", step="check", found=found, note=note,
                  moved=sum(1 for c in found if c.diff != 0), unknown=unknown or [],
                  diff_value=diff_value, qty=qty_text, inr=format_inr)


@router.post("/stock/count")
async def count_save(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                     now: datetime = Depends(get_now)):
    form = await request.form()
    note = str(form.get("note", ""))[:200]
    try:
        counted = _counted(form)
        if form.get("step") != "save":
            return _check(request, v, db, counted, note)
        sc = stockcount.record(db, v.business, counted, v.actor, now, note)
    except CountError as e:
        db.rollback()
        raise fail("/app/stock/count", _err(v, e)) from None
    if sc is None:
        raise back("/app/stock/count", v.t("count_same"), "info")
    changed = sum(1 for ln in sc.lines if ln["was"] != ln["counted"])
    audit(db, v, "stock_count", f"#{sc.id}: {changed} items set to the counted stock", now)
    db.commit()
    raise back(f"/app/stock/counts/{sc.id}", v.t("count_saved", n=changed))


@router.post("/stock/count/upload")
async def count_upload(request: Request, file: UploadFile | None = File(None), v: Viewer = Depends(owner_post),
                       db: Session = Depends(get_session)):
    data = await file.read(MAX_BYTES + 1) if file is not None and file.filename else b""
    if not data or len(data) > MAX_BYTES:
        raise fail("/app/stock/count", v.t("import_bad_file"))
    try:
        counted, unknown = stockcount.read_sheet(db, v.business, data, file.filename or "")
    except CountError as e:
        raise fail("/app/stock/count", _err(v, e)) from None
    except Exception:  # noqa: BLE001 - any broken file: same friendly answer
        raise fail("/app/stock/count", v.t("import_bad_file")) from None
    if not counted:
        raise fail("/app/stock/count", v.t("count_sheet_empty"))
    return _check(request, v, db, counted, "", unknown)


@router.get("/stock/count.xlsx")
def count_sheet(v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                now: datetime = Depends(get_now)):
    """Every item with its stock in the app and an empty Counted column, to fill in and upload back."""
    day = to_ist(now).date()
    items, _ = stockcount.items_for(db, v.business, limit=stockcount.MAX_LINES)
    have = stock.on_hand(db, v.business, items)
    sh = sheets.Sheet("Stock count", v.business.legal_name or v.business.name or "", sheets.period(None, day))
    sh.heading("Item", "Category", "Unit", "In the app", "Counted")
    for it in items:
        sh.row(it.name, it.category or "", it.unit or "", float(have[it.id]), "")
    audit(db, v, "report_download", "stock count sheet", now)
    db.commit()
    return Response(sh.bytes(), media_type=sheets.XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{sheets.filename("stock-count", day)}"'})


@router.get("/stock/counts/{count_id:int}")
def count_view(request: Request, count_id: int, v: Viewer = Depends(owner_viewer),
               db: Session = Depends(get_session)):
    try:
        sc = stockcount.get(db, v.business, count_id)
    except CountError:
        raise fail("/app/stock/count", v.t("not_found")) from None
    return render(request, "stock_count.html", v, tab="more", step="view", sc=sc, to_ist=to_ist,
                  dec=stock.dec, qty=qty_text)


@router.post("/stock/counts/{count_id:int}/undo")
def count_undo(count_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
               now: datetime = Depends(get_now)):
    try:
        sc = stockcount.get(db, v.business, count_id)
        stockcount.cancel(db, v.business, sc, now)
    except CountError as e:
        db.rollback()
        raise fail(f"/app/stock/counts/{count_id}", _err(v, e)) from None
    audit(db, v, "stock_count_undone", f"#{sc.id}", now)
    db.commit()
    raise back(f"/app/stock/counts/{count_id}", v.t("count_undone"))
