"""Remove a line or change any line of a sales bill, while making it and after saving it: the saved bill keeps its
number and date, and its stock moves (price batches too), the customer's dues, the books and GST are taken back and
posted again. A paid bill stays paid; a bill with credit notes or a cancelled bill can't be edited. Every bill and
purchase line has a ✕ to remove it."""

from html.parser import HTMLParser

from conftest import NOW
from sqlalchemy import select
from test_flow import OWNER
from test_purchase_e2e import _item, _post
from test_purchases import _web_shop
from test_web import login, page_csrf
from test_web import web as web  # noqa: F401 - fixture

from app.engines import books, credit, returns, stock
from app.engines.gst import LineIn
from app.models import Bill, Contact, StockMove, Voucher

FAN, BULB = "Ceiling Fan 1200mm", "LED Bulb 9W"


class _Form(HTMLParser):
    """The bill form's fields as a browser sends them (checked boxes only, the selected option of each select)."""

    def __init__(self):
        super().__init__()
        self.data, self._sel, self._first = {}, None, None
        self.action = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and "data-billform" in a:
            self.action = a.get("action")
        if tag == "input" and a.get("name"):
            if a.get("type") == "checkbox" and "checked" not in a:
                return
            if a.get("type") == "file":
                return
            self.data[a["name"]] = a.get("value") or ""
        elif tag == "select":
            self._sel, self._first = a.get("name"), True
        elif tag == "option" and self._sel:
            if self._first or "selected" in a:
                self.data[self._sel] = a.get("value") or ""
            self._first = False

    def handle_endtag(self, tag):
        if tag == "select":
            self._sel = None


def _form(html):
    f = _Form()
    f.feed(html)
    return f


def _shop(web, fake_wa, db):
    b = _web_shop(db)
    login(web, fake_wa, OWNER)
    _post(web, [{"item": FAN, "qty": "10", "rate": "1000", "gst": "18", "sell": "1416"},
                {"item": BULB, "qty": "20", "rate": "100", "gst": "18", "sell": "150"}], doc_no="P-1")
    return b


def _sell(web, **extra):
    data = {"csrf": page_csrf(web, "/app/bills/new"), "new_name": "Ravi", "pay": "credit",
            "item0": FAN, "qty0": "2", "rate0": "1500", "gst0": "18", "disc_pct0": "10",
            "item1": BULB, "qty1": "3", "rate1": "150", "gst1": "18", "disc_amt1": "20",
            "bill_disc": "50"} | extra
    return web.post("/app/bills/new", data=data)


def _live_sales(db, bill):
    gone = set(db.scalars(select(Voucher.reverses_id).where(Voucher.reverses_id.is_not(None))))
    return [v for v in db.scalars(select(Voucher).where(Voucher.bill_id == bill.id, Voucher.vtype == "sales",
                                                         Voucher.reverses_id.is_(None))) if v.id not in gone]


def _bal(db, b, key):
    return books.balance(db, books.system(db, b, key))


def test_edit_form_round_trip_keeps_the_bill_exactly(web, fake_wa, db):
    b = _shop(web, fake_wa, db)
    _sell(web)
    db.expire_all()
    bill = db.scalar(select(Bill))
    before = (bill.total_paise, bill.taxable_paise, bill.cgst_paise, bill.discount_paise, bill.invoice_no)
    assert "bill_disc_paise" in bill.items[0]
    page = web.get(f"/app/bills/{bill.id}").text
    assert f"/app/bills/{bill.id}/edit" in page and "Edit this bill" in page
    r = web.get(f"/app/bills/{bill.id}/edit")
    assert r.status_code == 200 and "Editing " + bill.invoice_no in r.text
    f = _form(r.text)
    assert f.action == f"/app/bills/{bill.id}/edit"
    assert f.data["item0"] == FAN and f.data["qty0"] == "2" and f.data["disc_pct0"] == "10"
    # a GST bill's rates come back with GST (founder 2026-12-18: one price per piece with GST), the ₹ discount too
    assert f.data["incl"] == "1" and f.data["disc_amt1"] == "23.60" and f.data["bill_disc"] == "59"
    assert "send" not in f.data and "new_name" not in f.data  # customer fixed, WhatsApp off unless ticked
    r = web.post(f.action, data=f.data)
    assert "updated" in r.text
    db.expire_all()
    bill = db.get(Bill, bill.id)
    assert (bill.total_paise, bill.taxable_paise, bill.cgst_paise, bill.discount_paise, bill.invoice_no) == before
    c = db.get(Contact, bill.contact_id)
    assert credit.balance(db, c) == bill.total_paise
    assert len(_live_sales(db, bill)) == 1 and books.trial_balance(db, b).balanced
    assert stock.dec(_qty(db, b, FAN)) == 8 and stock.dec(_qty(db, b, BULB)) == 17


def _qty(db, b, name):
    return next(r.qty for r in stock.summary(db, b) if r.item.name == name)


def test_remove_a_line_and_change_qty_after_saving(web, fake_wa, db):
    b = _shop(web, fake_wa, db)
    _sell(web)
    db.expire_all()
    bill = db.scalar(select(Bill))
    no, made = bill.invoice_no, bill.created_at
    f = _form(web.get(f"/app/bills/{bill.id}/edit").text)
    for k in [k for k in f.data if k.endswith("1") and not k.endswith("01")]:
        f.data[k] = ""  # the ✕ on the bulb line empties it
    f.data["qty0"], f.data["bill_disc"] = "3", ""
    r = web.post(f.action, data=f.data)
    assert "updated" in r.text
    db.expire_all()
    bill = db.get(Bill, bill.id)
    assert bill.invoice_no == no and bill.created_at == made and [x["name"] for x in bill.items] == [FAN]
    assert bill.items[0]["qty"] == "3" and bill.items[0]["disc_bp"] == 1000
    assert bill.taxable_paise == 405000 and bill.cgst_paise == bill.sgst_paise == 36450
    assert bill.total_paise == 477900
    c = db.get(Contact, bill.contact_id)
    assert credit.balance(db, c) == bill.total_paise
    assert _bal(db, b, "sales") == -405000 and _bal(db, b, "cgst_out") == -36450
    assert books.trial_balance(db, b).balanced and len(_live_sales(db, bill)) == 1
    assert stock.dec(_qty(db, b, FAN)) == 7 and stock.dec(_qty(db, b, BULB)) == 20
    # the sale still takes from the fan's price batch
    moves = [m for m in db.scalars(select(StockMove).where(StockMove.bill_id == bill.id))
             if m.id not in stock.cancelled_ids(db, b) and m.cancels_id is None]
    assert [(m.item_id, m.qty) for m in moves] == [(_item(db, b, FAN).id, "-3")] and moves[0].batch_id
    # cancelling the edited bill takes back only what stands now
    r = web.post(f"/app/bills/{bill.id}/cancel", data={"csrf": page_csrf(web, f"/app/bills/{bill.id}")})
    db.expire_all()
    assert credit.balance(db, c) == 0 and _bal(db, b, "sales") == 0 and books.trial_balance(db, b).balanced
    assert stock.dec(_qty(db, b, FAN)) == 10
    assert "be edited" in web.get(f"/app/bills/{bill.id}/edit", follow_redirects=True).text


def test_paid_walkin_bill_stays_paid_at_the_new_total(web, fake_wa, db):
    b = _shop(web, fake_wa, db)
    _sell(web, new_name="", contact_id="walkin", pay="cash")
    db.expire_all()
    bill = db.scalar(select(Bill))
    assert bill.paid
    f = _form(web.get(f"/app/bills/{bill.id}/edit").text)
    f.data["qty1"] = "1"
    web.post(f.action, data=f.data)
    db.expire_all()
    bill = db.get(Bill, bill.id)
    assert bill.paid and _bal(db, b, "cash") >= bill.total_paise
    assert credit.balance(db, db.get(Contact, bill.contact_id)) == 0
    v = _live_sales(db, bill)
    assert len(v) == 1 and books.trial_balance(db, b).balanced
    cash = books.system(db, b, "cash").id
    assert [ln.amount_paise for ln in books.lines_of(db, v[0]) if ln.account_id == cash] == [bill.total_paise]


def test_part_paid_credit_bill_owes_new_total_less_paid(web, fake_wa, db):
    b = _shop(web, fake_wa, db)
    _sell(web, paid_amount="1000", pay="cash")
    db.expire_all()
    bill = db.scalar(select(Bill))
    c = db.get(Contact, bill.contact_id)
    assert credit.balance(db, c) == bill.total_paise - 100000
    f = _form(web.get(f"/app/bills/{bill.id}/edit").text)
    f.data["qty0"] = "1"
    web.post(f.action, data=f.data)
    db.expire_all()
    bill = db.get(Bill, bill.id)
    assert credit.balance(db, c) == bill.total_paise - 100000 and books.trial_balance(db, b).balanced


def test_bill_with_credit_note_cannot_be_edited_and_errors_keep_typing(web, fake_wa, db):
    b = _shop(web, fake_wa, db)
    _sell(web)
    db.expire_all()
    bill = db.scalar(select(Bill))
    f = _form(web.get(f"/app/bills/{bill.id}/edit").text)
    f.data["qty0"] = "-1"
    r = web.post(f.action, data=f.data)
    assert r.status_code == 200 and f'action="/app/bills/{bill.id}/edit"' in r.text  # still editing
    db.expire_all()
    assert db.get(Bill, bill.id).items[0]["qty"] == "2"  # nothing changed
    returns.credit_note(db, b, db.get(Bill, bill.id), [stock.dec("1"), stock.dec("0")], at=NOW)
    db.commit()
    r = web.get(f"/app/bills/{bill.id}/edit", follow_redirects=True)
    assert "credit notes, so it can" in r.text and "be edited" in r.text
    assert f"/app/bills/{bill.id}/edit\"" not in web.get(f"/app/bills/{bill.id}").text


def test_engine_edit_plain_bill(db):
    from test_gst_scheme import _shop as shop

    b = shop(db, "regular")
    c = credit.create_contact(db, b, "Ramesh")
    from app.engines import bills

    bill = bills.create_invoice(db, b, c, [LineIn("Drill", "2", 250000, "8467", "pcs", 1800),
                                           LineIn("Screws", "3", 9950, "7318", "box", 1200)], paid=False, at=NOW)
    returns.edit_bill(db, b, bill, [LineIn("Drill", "1", 250000, "8467", "pcs", 1800)], at=NOW)
    assert bill.invoice_no == "INV/26-27/0001" and bill.total_paise == 295000
    assert credit.balance(db, c) == 295000 and books.trial_balance(db, b).balanced
    # undo from the customer page after an edit cancels the bill as before
    credit.undo_last(db, b, NOW, c)
    assert bill.cancelled_at is not None and credit.balance(db, c) == 0 and _bal(db, b, "sales") == 0


def test_every_line_has_a_remove_button(web, fake_wa, db):
    _web_shop(db)
    login(web, fake_wa, OWNER)
    for path in ("/app/bills/new", "/app/purchases/new"):
        page = web.get(path).text
        assert 'data-rmline' in page and 'data-trm="Remove this line?"' in page
