"""Move-in from other billing software: Tally XML and Excel/CSV, preview then apply, never doubled."""

import io

import pytest
from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, login, page_csrf, web  # noqa: F401 - web is a fixture

from app.engines import credit, importer
from app.models import Contact, ImportBatch, Item

GSTIN = "33AAPFU0939F1Z2"

TALLY = f"""<ENVELOPE><BODY><IMPORTDATA><REQUESTDATA>
<TALLYMESSAGE><LEDGER NAME="Ravi Hardware" RESERVEDNAME="">
  <PARENT>Sundry Debtors</PARENT><MAILINGNAME>Ravi Hardware Pvt Ltd</MAILINGNAME>
  <ADDRESS.LIST><ADDRESS>12 Main Road</ADDRESS><ADDRESS>Madurai</ADDRESS></ADDRESS.LIST>
  <LEDSTATENAME>Tamil Nadu</LEDSTATENAME><PARTYGSTIN>{GSTIN}</PARTYGSTIN>
  <LEDGERMOBILE>98765 43210</LEDGERMOBILE><OPENINGBALANCE>-5000.00</OPENINGBALANCE>
</LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Bad GST Traders"><PARENT>Sundry Debtors</PARENT>
  <PARTYGSTIN>33AAPFU0939F1Z9</PARTYGSTIN></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><LEDGER NAME="Electricity"><PARENT>Indirect Expenses</PARENT></LEDGER></TALLYMESSAGE>
<TALLYMESSAGE><STOCKITEM NAME="PVC Pipe 1 inch"><BASEUNITS>pcs</BASEUNITS>
  <GSTDETAILS.LIST><HSNCODE>3917</HSNCODE><STATEWISEDETAILS.LIST>
  <RATEDETAILS.LIST><GSTRATEDUTYHEAD>IGST</GSTRATEDUTYHEAD><GSTRATE>18</GSTRATE></RATEDETAILS.LIST>
  </STATEWISEDETAILS.LIST></GSTDETAILS.LIST>
  <OPENINGBALANCE> 40 pcs</OPENINGBALANCE><OPENINGRATE>95.00/pcs</OPENINGRATE>
</STOCKITEM></TALLYMESSAGE>
</REQUESTDATA></IMPORTDATA></BODY></ENVELOPE>""".encode()

CUSTOMERS_CSV = (b"Party Name,Mobile,GSTIN,State,Opening Balance\n"
                 b"Kumar Electricals,9876500001,,Tamil Nadu,\"1,200\"\n"
                 b"Advance Ltd,9876500002,,29,300 Cr\n"
                 b",,,,\n")


def xlsx_items() -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["My Shop item list"])
    ws.append(["Item Name", "HSN Code", "Unit", "GST %", "Sale Price", "Purchase Price", "Opening Stock"])
    ws.append(["LED Bulb 9W", 8539, "pcs", "12%", 85, 60, 100])
    ws.append(["Wire 1.5mm", "8544", "roll", "abc", "1,450", None, None])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_tally_masters():
    d = importer.parse(TALLY, "Master.xml")
    assert d.source == "Tally"
    assert [p.name for p in d.customers] == ["Ravi Hardware", "Bad GST Traders"]
    ravi = d.customers[0]
    assert (ravi.gstin, ravi.state_code, ravi.phone, ravi.balance) == (GSTIN, "33", "919876543210", 500000)
    assert ravi.company == "Ravi Hardware Pvt Ltd" and ravi.address == "12 Main Road, Madurai"
    assert d.customers[1].gstin == "" and any("Bad GST" in w for w in d.warnings)
    pipe = d.items[0]
    assert (pipe.hsn, pipe.unit, pipe.gst_bp, pipe.purchase, pipe.stock) == ("3917", "pcs", 1800, 9500, "40")


def test_tally_utf16():
    data = TALLY.decode().replace("<ENVELOPE>", '<?xml version="1.0" encoding="UTF-16"?><ENVELOPE>', 1)
    d = importer.parse(data.encode("utf-16"), "Master.xml")
    assert len(d.customers) == 2 and len(d.items) == 1


def test_csv_customers_dr_cr_and_state_names():
    d = importer.parse(CUSTOMERS_CSV, "parties.csv")
    assert [(p.name, p.state_code, p.balance) for p in d.customers] == [
        ("Kumar Electricals", "33", 120000), ("Advance Ltd", "29", -30000)]
    assert importer._money("5000 Dr") == 500000 and importer._money("x") is None


def test_xlsx_items_header_below_title_and_bad_rate():
    d = importer.parse(xlsx_items(), "items.xlsx")
    assert not d.customers
    bulb, wire = d.items
    assert (bulb.hsn, bulb.gst_bp, bulb.price, bulb.purchase, bulb.stock) == ("8539", 1200, 8500, 6000, "100")
    assert wire.gst_bp == 0 and wire.price == 145000 and any("Wire" in w for w in d.warnings)


def test_zip_bomb_refused():
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", b"0" * (61 * 1024 * 1024))
    data = out.getvalue()
    assert len(data) < 1024 * 1024
    with pytest.raises(ValueError):
        importer.parse(data, "bomb.xlsx")
    from app.ai.bill_photo import prepare
    assert prepare(data, "bomb.xlsx") is None


def test_apply_twice_never_doubles(db, fake_wa):
    from test_flow import Chat

    chat = Chat(db, fake_wa)
    chat.say("hi")
    chat.tap("seg:retail")
    chat.say("Sri Lakshmi Stores")
    chat.say("madurai")
    b = biz(db)
    d = importer.ImportData.from_json(importer.parse(TALLY, "m.xml").to_json())
    r1 = importer.apply(db, b, d, NOW)
    r2 = importer.apply(db, b, d, NOW)
    db.commit()
    assert (r1.customers_new, r1.items_new, r1.dues_paise) == (2, 1, 500000)
    assert (r2.customers_new, r2.customers_updated, r2.items_updated, r2.dues_paise) == (0, 2, 1, 0)
    ravi = db.scalar(select(Contact).where(Contact.business_id == b.id, Contact.gstin == GSTIN))
    assert credit.balance(db, ravi) == 500000
    assert not ravi.can_message  # imported numbers are not consent


def test_web_upload_preview_apply(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    assert "Tally" in web.get("/app/import").text
    t = web.get("/app/import/template-items.csv")
    assert t.status_code == 200 and t.text.startswith("Item Name,HSN")
    r = web.post("/app/import", data={"csrf": page_csrf(web)}, files={"file": ("items.xlsx", xlsx_items())})
    assert r.status_code == 200 and "LED Bulb 9W" in r.text
    assert db.scalar(select(Item).where(Item.name == "LED Bulb 9W")) is None  # preview saves nothing
    batch = db.scalars(select(ImportBatch)).one()
    r = web.post(f"/app/import/{batch.id}/apply", data={"csrf": page_csrf(web)}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.scalar(select(Item).where(Item.name == "LED Bulb 9W")).gst_bp == 1200
    r = web.post(f"/app/import/{batch.id}/apply", data={"csrf": page_csrf(web)}, follow_redirects=True)
    assert "already imported" in r.text


def test_web_import_refusals(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    r = web.post("/app/import", data={"csrf": page_csrf(web)}, files={"file": ("x.csv", b"foo,bar\n1,2\n")},
                 follow_redirects=True)
    assert "No customers or items" in r.text
    r = web.post("/app/import", data={"csrf": page_csrf(web)}, files={"file": ("x.xml", b"<not xml")},
                 follow_redirects=True)
    assert "read that file" in r.text
    other = ImportBatch(business_id=biz(db, "919800000002").id, source="Tally", data={}, created_at=NOW)
    db.add(other)
    db.commit()
    assert web.post(f"/app/import/{other.id}/apply", data={"csrf": page_csrf(web)}).status_code == 404


# ---------------- phone pass 2026-12-17: what an import changes for records already here ----------------

def test_preview_warns_about_dues_and_stock_already_here(web, fake_wa, db):  # noqa: F811
    """Before: 'Ramesh Kumar 1,200' was shown like a new customer and then added to the ₹1,500 he already owed here;
    an item with sales here got the file's opening stock on top without a word. The MRP column was dropped."""
    from app.models import StockMove

    login(web, fake_wa, OWNER)
    b = biz(db)
    c = credit.create_contact(db, b, "Ramesh Kumar")
    credit.add_entry(db, b, c, "credit", 150000, "cement", at=NOW)
    bulb = Item(business_id=b.id, name="LED Bulb 9W", price_paise=11000, opening_stock="20")
    db.add(bulb)
    db.flush()
    db.add(StockMove(business_id=b.id, item_id=bulb.id, kind="sale", qty="-5", on=NOW.date()))  # 5 sold here
    db.commit()
    sheet = (b"Party Name,Mobile,Opening Balance\nRamesh Kumar,,1200\nNew Person,,300\n")
    r = web.post("/app/import", data={"csrf": page_csrf(web)}, files={"file": ("parties.csv", sheet)})
    assert "Already in BizSaathi: 1 customers and 0 items" in r.text
    assert "Ramesh Kumar already owes ₹1,500 here: the file&#39;s opening due of ₹1,200 will be added" in r.text
    items = (b"Item Name,HSN,GST %,Sale Price,Opening Stock,MRP\nLED Bulb 9W,8539,12,99,100,120\n"
             b"Teflon Tape,3919,18,15,50,20\n")
    r = web.post("/app/import", data={"csrf": page_csrf(web)}, files={"file": ("items.csv", items)})
    assert "0 customers and 1 items" in r.text
    assert "LED Bulb 9W: 15 on hand now from bills and purchases here; with the file&#39;s opening stock it becomes " \
           "95" in r.text
    batch = db.scalars(select(ImportBatch).order_by(ImportBatch.id.desc())).first()
    web.post(f"/app/import/{batch.id}/apply", data={"csrf": page_csrf(web)})
    db.expire_all()
    tape = db.scalar(select(Item).where(Item.name == "Teflon Tape"))
    assert tape.mrp_paise == 2000 and tape.price_paise == 1500


def test_mrp_only_sheet_still_gives_the_price():
    data = importer.parse(b"Item Name,HSN,GST %,MRP\nTeflon Tape,3919,18,20\n", "x.csv")
    assert data.items[0].price == 2000


def test_saved_supplier_credit_note_is_called_that(web, fake_wa, db):  # noqa: F811
    import supplier_doc as sd
    from test_purchases import _web_shop

    _web_shop(db)
    login(web, fake_wa, OWNER)
    data = {"csrf": page_csrf(web, "/app/purchases/new"), "kind": "return", "s_name": sd.SELLER,
            "s_gstin": sd.SELLER_GSTIN, "doc_no": "CN-1", "doc_date": "2026-12-01", "price_mode": "excl",
            "item0": "Ceiling Fan 1200mm", "qty0": "1", "rate0": "1000", "gst0": "18"}
    r = web.post("/app/purchases", data=data, follow_redirects=False)
    html = web.get(r.headers["location"]).text
    assert "Supplier credit note saved" in html and "Purchase bill saved" not in html
