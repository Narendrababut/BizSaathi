"""Import customers and items from other billing software (Tally XML, Excel/CSV). Upload -> preview -> apply."""

import csv
import io
from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUpload

from app.db import get_session
from app.engines import importer
from app.models import ImportBatch
from app.money import format_inr
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, render
from app.web.pages import owner_post

router = APIRouter(prefix="/app", tags=["web-import"])
MAX_BYTES = 12 * 1024 * 1024
TEMPLATES = {
    "customers": ["Party Name", "Mobile", "Company", "GSTIN", "Address", "State", "Email", "Opening Balance"],
    "items": ["Item Name", "HSN", "Unit", "GST Rate", "Sale Price", "Purchase Price", "Opening Stock"],
    "suppliers": ["Supplier Name", "Mobile", "GSTIN", "Address", "State", "Opening Balance"],
}


CUSTOMER_SAMPLE = [  # (heading the importer reads, help string key, example)
    ("Name", "import_tpl_name", "Ramesh Kumar"), ("Mobile", "import_tpl_mobile", "98765 43210"),
    ("Opening Balance", "import_tpl_balance", "1500"), ("GSTIN", "import_tpl_gstin", ""),
    ("Company", "import_tpl_company", "Sri Lakshmi Electricals"), ("Address", "import_tpl_address", "12 Market Road"),
    ("City", "import_tpl_city", "Madurai"), ("State", "import_tpl_state", "Tamil Nadu"),
    ("Email", "import_tpl_email", ""), ("Credit Limit", "import_tpl_limit", "20000"),
    ("Credit Days", "import_tpl_days", "30"),
]


@router.get("/import")
def import_form(request: Request, v: Viewer = Depends(owner_viewer)):
    return render(request, "import.html", v, tab="more", step="upload", max_files=importer.MAX_FILES)


@router.get("/import/template-customers.xlsx")
def import_template_xlsx(v: Viewer = Depends(owner_viewer)):
    """An empty Customers sheet with the headings we read, and a 'How to fill' sheet (never read back) that says
    what goes in each column, in the shop's language, with an example."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    from app.engines import sheets

    wb = Workbook()
    ws = wb.active
    ws.title = "Customers"
    ws.append([h for h, _, _ in CUSTOMER_SAMPLE])
    for i, c in enumerate(ws[1]):
        c.font = Font(bold=True)
        ws.column_dimensions[c.column_letter].width = 24 if i < 2 else 16
    ws.freeze_panes = "A2"
    guide = wb.create_sheet(importer.HELP_SHEET)
    guide.append([v.t("import_tpl_intro")])
    guide.append([])
    guide.append(["Column", "", "Example"])
    for c in guide[3]:
        c.font = Font(bold=True)
    for head, key, example in CUSTOMER_SAMPLE:
        guide.append([head, v.t(key), example])
    guide.column_dimensions["A"].width = 18
    guide.column_dimensions["B"].width = 70
    guide.column_dimensions["C"].width = 26
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), media_type=sheets.XLSX,
                    headers={"Content-Disposition": 'attachment; filename="bizsaathi-customers.xlsx"'})


@router.get("/import/template-{kind}.csv")
def import_template(kind: str, v: Viewer = Depends(owner_viewer)):
    if kind not in TEMPLATES:
        raise HTTPException(404)
    out = io.StringIO()
    csv.writer(out).writerow(TEMPLATES[kind])
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="bizsaathi-{kind}.csv"'})


@router.post("/import")
async def import_upload(request: Request, pasted: str = Form(""),
                        src: str = Form(""), v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                        now: datetime = Depends(get_now)):
    """One or several files (Excel, CSV, Tally XML, phone contacts .vcf: item lists, customer list, supplier list
    together), or a pasted list / contacts picked on the phone (app.js writes them into `pasted` as tab-separated
    rows, src=contacts)."""
    form = await request.form()  # read by hand: a browser sends an empty file box as a part with no file name
    picked = [f for f in form.getlist("file") if isinstance(f, StarletteUpload) and f.filename]
    if len(picked) > importer.MAX_FILES:
        raise fail("/app/import", v.t("import_too_many", n=importer.MAX_FILES))
    files = []
    for f in picked:
        data = await f.read(MAX_BYTES + 1)
        if not data or len(data) > MAX_BYTES:
            raise fail("/app/import", v.t("import_bad_file") if len(picked) == 1 else
                       v.t("import_file_too_big", name=(f.filename or "")[:60]))
        files.append((f.filename or "", data))
    if not files and pasted.strip():
        if len(pasted) > MAX_BYTES:
            raise fail("/app/import", v.t("import_bad_file"))
        parsed = importer.finish(importer.parse_text(pasted))
        if src == "contacts":
            parsed.source = "Phone contacts"
        filename = parsed.source
    else:
        if not files:
            raise fail("/app/import", v.t("import_bad_file"))
        parsed = importer.parse_many(files)
        if len(files) == 1 and parsed.files and parsed.files[0]["error"] == "bad":
            raise fail("/app/import", v.t("import_bad_file"))
        filename = ", ".join(n for n, _ in files)
    if not parsed.customers and not parsed.items and not parsed.suppliers:
        raise fail("/app/import", v.t("import_nothing"))
    batch = ImportBatch(business_id=v.business.id, source=parsed.source[:20], filename=filename[:120],
                        data=parsed.to_json(), created_at=now)
    db.add(batch)
    db.commit()
    return _preview(request, v, db, batch, parsed)


def _preview(request: Request, v: Viewer, db: Session, batch: ImportBatch, parsed: importer.ImportData):
    dues = sum(p.balance for p in parsed.customers if p.balance > 0)
    owed = sum(p.balance for p in parsed.suppliers if p.balance > 0)
    return render(request, "import.html", v, tab="more", step="preview", batch=batch, data=parsed,
                  dues=format_inr(dues), owed=format_inr(owed), already=importer.already(db, v.business, parsed),
                  with_phone=sum(1 for p in parsed.customers if p.phone),
                  parts=[(i, f, importer.ImportData.from_json(f["data"]) if f.get("data") else None)
                         for i, f in enumerate(parsed.files)] if len(parsed.files) > 1 else [])


def _open_batch(db: Session, v: Viewer, batch_id: int) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.business_id != v.business.id:
        raise HTTPException(404, v.t("not_found"))
    if batch.applied_at is not None:
        raise fail("/app/import", v.t("import_done_before"))
    return batch


@router.post("/import/{batch_id}/kind")
def import_file_kind(request: Request, batch_id: int, f: int = Form(...), to: str = Form(...),
                     v: Viewer = Depends(owner_post), db: Session = Depends(get_session)):
    """Before importing: the people in one of the files are suppliers (or customers) after all."""
    batch = _open_batch(db, v, batch_id)
    parsed = importer.move_file(importer.ImportData.from_json(batch.data), f, to)
    batch.data = parsed.to_json()
    db.commit()
    return _preview(request, v, db, batch, parsed)


@router.post("/import/{batch_id}/apply")
def import_apply(batch_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                 now: datetime = Depends(get_now)):
    batch = _open_batch(db, v, batch_id)
    res = importer.apply(db, v.business, importer.ImportData.from_json(batch.data), now)
    batch.applied_at = now
    audit(db, v, "import", f"{batch.source}: {res.customers_new}+{res.customers_updated} customers, "
                           f"{res.items_new}+{res.items_updated} items", now)
    db.commit()
    msg = v.t("import_result", new=res.customers_new, upd=res.customers_updated, items=res.items_new +
              res.items_updated, dues=format_inr(max(res.dues_paise, 0)))
    if res.suppliers_new + res.suppliers_updated:
        msg += " " + v.t("import_result_suppliers", new=res.suppliers_new, upd=res.suppliers_updated,
                         owed=format_inr(max(res.owed_paise, 0)))
    if res.stock_paise:
        msg += " " + v.t("import_result_stock", value=format_inr(res.stock_paise))
    if res.customers_new + res.customers_updated:
        to = "/app/customers"
    elif res.suppliers_new + res.suppliers_updated:
        to = "/app/suppliers"
    else:
        to = "/app/items"
    raise back(to, msg)
