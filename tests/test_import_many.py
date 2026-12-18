"""All master files in one go (founder: "3 or 4 item master files, customer master and vendor/supplier master
separately; instead of uploading them separately can we do it once"): several files in one upload, each read on its
own (columns, file name, sheet names say what it holds), put together with repeats added once, a file that can't be
read listed and left out, and a file of people moved between customers and suppliers before importing."""

import io

from openpyxl import Workbook
from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, login, page_csrf, web  # noqa: F401 - web is a fixture

from app.engines import importer
from app.models import Contact, ImportBatch, Item


def _xlsx(rows, title="Sheet1", more=()) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    for t, rr in more:
        ws2 = wb.create_sheet(t)
        for r in rr:
            ws2.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


ITEMS_A = _xlsx([["Item Name", "HSN", "GST Rate", "Sale Price", "Unit"], ["LED Bulb 9W", "8539", "12", "120", "Pcs"],
                 ["MCB 32A", "8536", "18", "260", "Pcs"]])
ITEMS_B = b"Name,Price\nPVC Pipe 1 inch,85\nWire 1.5 sqmm,1450\n"  # a price list with only a Name column
STOCK = b"Name,Qty\nLED Bulb 9W,40\nWire 1.5 sqmm,12\n"  # only stock: alone it would look like a customer list
CUSTOMERS = _xlsx([["Name", "Mobile", "Balance"], ["Ramesh Kumar", "98765 43210", "1500"],
                   ["Anbu Stores", "91234 56789", ""]])
VENDORS = b"Name,Mobile,GSTIN,Balance\nSri Murugan Traders,9840012345,,5000 Cr\nKaveri Agencies,9840098400,,2000\n"
FILES = [("Item Master 1.xlsx", ITEMS_A), ("item-master-2.csv", ITEMS_B), ("Stock.csv", STOCK),
         ("Customer Master.xlsx", CUSTOMERS), ("Vendor Master.csv", VENDORS)]


def test_kind_from_file_or_sheet_name():
    assert importer.kind_hint("Item Master 1.xlsx") == "items"
    assert importer.kind_hint("PRODUCT_LIST.csv") == "items"
    assert importer.kind_hint("Vendor Master.csv") == "suppliers"
    assert importer.kind_hint("supplier-list.xlsx") == "suppliers"
    assert importer.kind_hint("Customer Master.xlsx") == "customers"
    assert importer.kind_hint("Debtors.xml") == "customers"
    assert importer.kind_hint("வாடிக்கையாளர் பட்டியல்.xlsx") == "customers"
    assert importer.kind_hint("Party list.xlsx") is None
    assert importer.kind_hint("Supplier items.xlsx") is None  # two kinds named: the columns decide


def test_many_files_each_read_for_what_it_holds():
    d = importer.parse_many(FILES)
    assert sorted(p.name for p in d.items) == ["LED Bulb 9W", "MCB 32A", "PVC Pipe 1 inch", "Wire 1.5 sqmm"]
    led = next(p for p in d.items if p.name == "LED Bulb 9W")
    assert (led.hsn, led.gst_bp, led.price, led.stock) == ("8539", 1200, 12000, "40")  # stock file filled it in
    assert next(p for p in d.items if p.name == "Wire 1.5 sqmm").stock == "12"
    assert [(p.name, p.balance) for p in d.customers] == [("Ramesh Kumar", 150000), ("Anbu Stores", 0)]
    assert [(p.name, p.balance) for p in d.suppliers] == [("Sri Murugan Traders", 500000), ("Kaveri Agencies", 200000)]
    assert [f["name"] for f in d.files] == [n for n, _ in FILES] and not any(f["error"] for f in d.files)
    assert d.source == "5 files"
    assert any(w.startswith("Stock.csv: LED Bulb 9W is in the files twice") for w in d.warnings) or any(
        "LED Bulb 9W is in the files twice" in w for w in d.warnings)


def test_sheet_names_inside_one_workbook():
    book = _xlsx([["Name", "Price"], ["Cement 50kg", "410"]], "Items",
                 [("Vendors", [["Name", "Mobile"], ["Ultra Depot", "9840011111"]]),
                  ("Customers", [["Name", "Mobile"], ["Ravi", "9876500001"]])])
    d = importer.parse_many([("Masters.xlsx", book)])
    assert [p.name for p in d.items] == ["Cement 50kg"]
    assert [p.name for p in d.suppliers] == ["Ultra Depot"]
    assert [p.name for p in d.customers] == ["Ravi"]


def test_a_bad_file_is_listed_not_fatal_and_people_move_to_suppliers():
    d = importer.parse_many([("Customer Master.xlsx", CUSTOMERS), ("broken.xlsx", b"PK\x03\x04garbage"),
                             ("notes.csv", b"foo,bar\n1,2\n"),
                             ("Parties.csv", b"Name,Mobile,Balance\nLakshmi Steels,9840055555,700 Cr\n")])
    assert [f["error"] for f in d.files] == ["", "bad", "nothing", ""]
    assert [(p.name, p.balance) for p in d.customers] == [
        ("Ramesh Kumar", 150000), ("Anbu Stores", 0), ("Lakshmi Steels", -70000)]
    moved = importer.move_file(importer.ImportData.from_json(d.to_json()), 3, "suppliers")
    assert [p.name for p in moved.customers] == ["Ramesh Kumar", "Anbu Stores"]
    assert [(p.name, p.balance) for p in moved.suppliers] == [("Lakshmi Steels", 70000)]  # Cr = the shop owes them
    back = importer.move_file(moved, 3, "customers")
    assert [(p.name, p.balance) for p in back.customers][-1] == ("Lakshmi Steels", -70000)


def test_web_upload_many_preview_move_apply(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    page = web.get("/app/import").text
    assert "Upload all your master files at once" in page and 'name="file" type="file" multiple' in page
    upload = FILES + [("Parties.csv", b"Name,Mobile\nGopal,9840077777\n")]
    r = web.post("/app/import", data={"csrf": page_csrf(web)}, files=[("file", (n, data)) for n, data in upload])
    assert r.status_code == 200
    assert "What each file holds" in r.text and "Vendor Master.csv" in r.text and "2 suppliers" in r.text
    assert db.scalar(select(Item).where(Item.name == "MCB 32A")) is None  # preview saves nothing
    batch = db.scalars(select(ImportBatch)).one()
    r = web.post(f"/app/import/{batch.id}/kind", data={"csrf": page_csrf(web), "f": "5", "to": "suppliers"})
    assert r.status_code == 200 and "These are customers" in r.text
    r = web.post(f"/app/import/{batch.id}/apply", data={"csrf": page_csrf(web)}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    b = biz(db)
    assert {i.name for i in db.scalars(select(Item).where(Item.business_id == b.id))} == {
        "LED Bulb 9W", "MCB 32A", "PVC Pipe 1 inch", "Wire 1.5 sqmm"}
    names = {c.name for c in db.scalars(select(Contact).where(Contact.business_id == b.id))}
    assert {"Ramesh Kumar", "Anbu Stores"} <= names and "Gopal" not in names and "Kaveri Agencies" not in names
    from app.engines import purchases

    for s in ("Sri Murugan Traders", "Kaveri Agencies", "Gopal"):
        assert purchases.find_supplier(db, b, s, "") is not None


def test_web_too_many_files(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    r = web.post("/app/import", data={"csrf": page_csrf(web)}, follow_redirects=True,
                 files=[("file", (f"c{i}.csv", b"Name,Mobile\nA,9840000000\n")) for i in range(11)])
    assert "Up to 10 files" in r.text
