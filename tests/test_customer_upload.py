"""Customer upload made easy (founder: "Customer data upload"): phone contacts (.vcf file or the Android contact
picker), a pasted list, the Excel sample with its guide sheet, Hindi/Tamil/Telugu and Khatabook/Google headings,
the same person twice in one file, bad mobiles flagged, which columns were read."""

import io

from conftest import NOW
from openpyxl import Workbook, load_workbook
from sqlalchemy import select
from test_flow import OWNER
from test_web import biz, login, page_csrf, web  # noqa: F401 - web is a fixture

from app.engines import credit, importer
from app.models import Contact, ImportBatch


def _xlsx(rows, title="Sheet1", extra=None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for r in rows:
        ws.append(r)
    if extra:
        ws2 = wb.create_sheet(extra[0])
        for r in extra[1]:
            ws2.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_pasted_lines_name_mobile_amount():
    d = importer.finish(importer.parse_text(
        "Ramesh Kumar 98765 43210 1,500\n"
        "Anbu Stores - +91 91234 56789 - ₹1,200 dr\n"
        "முருகன் 9988776655\n"
        "Advance Wala 9876512345 300 cr\n"
        "Suresh 500\n"
        "9876501234\n\n"))
    got = [(p.name, p.phone, p.balance) for p in d.customers]
    assert got == [("Ramesh Kumar", "919876543210", 150000), ("Anbu Stores", "919123456789", 120000),
                   ("முருகன்", "919988776655", 0), ("Advance Wala", "919876512345", -30000), ("Suresh", "", 50000)]
    assert any("no name" in w for w in d.warnings)


def test_pasted_excel_cells_with_headings():
    d = importer.finish(importer.parse_text("Name\tMobile\tBalance\nRavi\t9876543210\t700\nSita\t98765 11111\t\n"))
    assert [(p.name, p.phone, p.balance) for p in d.customers] == [
        ("Ravi", "919876543210", 70000), ("Sita", "919876511111", 0)]


def test_vcf_from_phone_including_tamil_quoted_printable():
    vcf = (b"BEGIN:VCARD\r\nVERSION:2.1\r\n"
           b"N;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:;=E0=AE=AE=E0=AF=81=E0=AE=B0=E0=AF=81=E0=AE=95=E0=AE=A9=E0=AF=8D;;;\r\n"
           b"FN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:=E0=AE=AE=E0=AF=81=E0=AE=B0=E0=AF=81=E0=AE=95=E0=AE=A9=E0=AF=8D\r\n"
           b"TEL;CELL:+91 98400 12345\r\nEND:VCARD\r\n"
           b"BEGIN:VCARD\r\nVERSION:3.0\r\nFN:Lakshmi Traders\r\nORG:Lakshmi Traders Pvt\\, Ltd;\r\n"
           b"TEL;TYPE=WORK:044 2345 6789\r\nTEL;TYPE=CELL:98401-23456\r\nEMAIL:L@X.IN\r\n"
           b"ADR;TYPE=WORK:;;12 Market Road;Chennai;;600001;India\r\nEND:VCARD\r\n"
           b"BEGIN:VCARD\r\nVERSION:3.0\r\nN:Kumar;Ravi;;;\r\nTEL:9876500009\r\nEND:VCARD\r\n")
    d = importer.parse(vcf, "contacts.vcf")
    assert d.source == "Phone contacts"
    assert [(p.name, p.phone) for p in d.customers] == [
        ("முருகன்", "919840012345"), ("Lakshmi Traders", "919840123456"), ("Ravi Kumar", "919876500009")]
    lt = d.customers[1]
    assert (lt.company, lt.email, lt.address) == ("Lakshmi Traders Pvt, Ltd", "l@x.in",
                                                  "12 Market Road, Chennai, 600001, India")


def test_indian_language_headings_and_khatabook_get_give():
    csv = ("பெயர்,கைபேசி,ஊர்\nமுருகன்,9988776655,மதுரை\n").encode()
    d = importer.parse(csv)
    assert [(p.name, p.phone, p.address) for p in d.customers] == [("முருகன்", "919988776655", "மதுரை")]
    hi = "नाम,मोबाइल,बकाया\nरमेश,9876543210,1500\n".encode()
    assert [(p.name, p.balance) for p in importer.parse(hi).customers] == [("रमेश", 150000)]
    kb = b"Name,Phone Number,You will get,You will give\nRavi,9876543210,500,\nSita,9876511111,,200\n"
    assert [p.balance for p in importer.parse(kb).customers] == [50000, -20000]


def test_google_contacts_csv_and_headerless_list():
    g = (b"First Name,Middle Name,Last Name,Organization Name,Phone 1 - Label,Phone 1 - Value\n"
         b"Ramesh,,Kumar,RK Stores,Mobile,+91 98765 43210 ::: 044 1234 5678\n")
    p = importer.parse(g).customers[0]
    assert (p.name, p.phone, p.company) == ("Ramesh Kumar", "919876543210", "RK Stores")
    d = importer.parse(b"Raju,9876512345\nMani,98765 12346\n")
    assert [(p.name, p.phone) for p in d.customers] == [("Raju", "919876512345"), ("Mani", "919876512346")]
    assert importer.parse(b"foo,bar\n1,2\n").customers == []  # not a list of people


def test_excel_numbers_repeats_bad_mobiles_and_columns_read():
    data = _xlsx([["Party Name", "Mobile", "Opening Balance", "Credit Limit", "Credit Days", "Remarks"],
                  ["Ravi", 9876543210.0, 500, 20000, "30 days", "old"],
                  ["Ravi", 9876543210, None, None, None, ""],
                  ["Kumar", "12345", 100, None, None, ""],
                  ["Total", None, 600, None, None, None]])
    d = importer.parse(data, "p.xlsx")
    assert [(p.name, p.phone, p.balance) for p in d.customers] == [("Ravi", "919876543210", 50000),
                                                                    ("Kumar", "", 10000)]
    assert (d.customers[0].credit_limit, d.customers[0].credit_days) == (2000000, 30)
    assert any("twice" in w for w in d.warnings) and any("Mobile skipped for Kumar" in w for w in d.warnings)
    assert d.used_cols == ["Party Name", "Mobile", "Opening Balance", "Credit Limit", "Credit Days"]
    assert d.unused_cols == ["Remarks"]


def test_own_customer_export_reads_back(db, fake_wa):
    """The Customers Excel download can be uploaded again (its Total row is not a customer)."""
    data = _xlsx([["Shop"], ["Customer dues", "x"], ["note"], [],
                  ["Customer", "Mobile", "Company", "GSTIN", "State", "Due to you (Rs)"],
                  ["Ravi", "919876543210", "", "", "33", 120.5], ["Total due", "", "", "", "", 120.5]])
    d = importer.parse(data, "c.xlsx")
    assert [(p.name, p.phone, p.balance, p.state_code) for p in d.customers] == [
        ("Ravi", "919876543210", 12050, "33")]


def test_apply_sets_credit_limit_and_days(db, fake_wa):
    from test_flow import Chat

    chat = Chat(db, fake_wa)
    chat.say("hi")
    chat.tap("seg:retail")
    chat.say("Sri Lakshmi Stores")
    chat.say("madurai")
    b = biz(db)
    d = importer.parse(b"Name,Mobile,Balance,Credit Limit,Credit Days\nRavi,9876543210,500,20000,30\n")
    importer.apply(db, b, importer.ImportData.from_json(d.to_json()), NOW)
    db.commit()
    c = db.scalar(select(Contact).where(Contact.business_id == b.id, Contact.name == "Ravi"))
    assert (c.wa_id, c.credit_limit_paise, c.credit_days, credit.balance(db, c)) == ("919876543210", 2000000, 30,
                                                                                     50000)
    assert not c.can_message  # an upload is never permission to message


def test_web_sample_paste_and_contacts(web, fake_wa, db):  # noqa: F811
    login(web, fake_wa, OWNER)
    page = web.get("/app/import").text
    assert "Pick from phone contacts" in page and "data-contacts-form" in page and ".vcf" in page
    assert "Upload customers" in web.get("/app/customers").text
    t = web.get("/app/import/template-customers.xlsx")
    assert t.status_code == 200
    wb = load_workbook(io.BytesIO(t.content))
    assert wb.sheetnames == ["Customers", "How to fill"]
    assert [c.value for c in wb["Customers"][1]][:3] == ["Name", "Mobile", "Opening Balance"]
    # the filled sample reads back, and the guide sheet (with its example row) is never read as customers
    wb["Customers"].append(["Ramesh Kumar", "98765 43210", 1500])
    buf = io.BytesIO()
    wb.save(buf)
    d = importer.parse(buf.getvalue(), "s.xlsx")
    assert [(p.name, p.balance) for p in d.customers] == [("Ramesh Kumar", 150000)]

    r = web.post("/app/import", data={"csrf": page_csrf(web), "pasted": "Anbu 9123456789 750\nMani 9876512346"},
                 files={"file": ("", b"")})
    assert r.status_code == 200 and "Anbu" in r.text and "2 of 2 customers have a mobile number" in r.text
    assert db.scalar(select(Contact).where(Contact.name == "Anbu")) is None  # preview saves nothing
    batch = db.scalars(select(ImportBatch)).one()
    assert batch.source == "Pasted list"
    r = web.post(f"/app/import/{batch.id}/apply", data={"csrf": page_csrf(web)}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    anbu = db.scalar(select(Contact).where(Contact.name == "Anbu"))
    assert anbu.wa_id == "919123456789" and credit.balance(db, anbu) == 75000

    r = web.post("/app/import", data={"csrf": page_csrf(web), "src": "contacts",
                                      "pasted": "Name\tMobile\tEmail\nLatha\t+91 98450 00001 / 080 1234\t\n"},
                 files={"file": ("", b"")})
    assert r.status_code == 200 and "Latha" in r.text and "Phone contacts" in r.text
    r = web.post("/app/import", data={"csrf": page_csrf(web), "pasted": "   "}, files={"file": ("", b"")},
                 follow_redirects=True)
    assert "read that file" in r.text
