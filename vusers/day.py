"""A shop's working day, done by a virtual owner and a virtual counter-staff member over HTTP: the same pages and form
fields a phone browser uses. Every step checks what a shopkeeper would check (the bill was made, the total is right,
the stock went down, the message says saved) and writes down what went wrong."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from vusers import forms
from vusers.http import User, refused
from vusers.personas import Good, Persona

BILL_URL = re.compile(r"/app/bills/(\d+)")
PURCHASE_URL = re.compile(r"/app/purchases/(\d+)")
QUOTE_URL = re.compile(r"/app/quotes/(\d+)")


def rupees(text: str) -> int | None:
    """₹1,23,456.50 -> paise."""
    m = re.search(r"₹\s?([\d,]+(?:\.\d{1,2})?)", text)
    if not m:
        return None
    return int((Decimal(m.group(1).replace(",", "")) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def supplier_gstin(p: Persona) -> str:
    if not p.supplier_gstin:
        return ""
    from app.engines import gst

    return p.supplier_gstin[:14] + gst.gstin_checksum(p.supplier_gstin[:14])


@dataclass
class Ledger:
    """What this shop's virtual users believe happened today, to check the app's figures against."""
    bills: list[int] = field(default_factory=list)
    purchases: list[int] = field(default_factory=list)
    quotes: list[int] = field(default_factory=list)
    stock_in: dict[str, Decimal] = field(default_factory=dict)
    stock_out: dict[str, Decimal] = field(default_factory=dict)
    sold_paise: int = 0
    collected_paise: int = 0
    expenses_paise: int = 0
    refused: list[str] = field(default_factory=list)  # edge cases the app rightly refused

    def moved(self, name: str, qty: Decimal, out: bool):
        d = self.stock_out if out else self.stock_in
        d[name] = d.get(name, Decimal(0)) + qty


class Shop:
    def __init__(self, persona: Persona, owner: User, staff: User | None, run_id: str, rng: random.Random):
        self.p, self.owner, self.staff, self.run_id, self.rng = persona, owner, staff, run_id, rng
        self.book = Ledger()
        self.customer_ids: dict[str, int] = {}

    # ---------- masters ----------
    def items(self, u: User):
        u.step = "items: add the shop's goods"
        for g in self.p.goods:
            found = u.get("/app/items/find", params={"q": g.name, "for": "name"},
                          headers={"accept": "application/json"}).json().get("items", [])
            if any(x.get("name") == g.name for x in found):
                continue
            r = u.submit("/app/items/new", "/app/items", has="name", name=g.name, unit=g.unit, hsn=g.hsn,
                         gst_rate=str(g.gst), purchase=str(g.cost), price_gst=str(g.sell) if self.p.gst else "",
                         price="" if self.p.gst else str(g.sell), reorder="5")
            if refused(r.text):
                u.problem("item not saved", refused(r.text))

    def customer(self, u: User, name: str) -> int | None:
        if name in self.customer_ids:
            return self.customer_ids[name]
        u.step = f"customers: find or add {name}"
        found = u.get("/app/customers/find", params={"q": name}, headers={"accept": "application/json"})
        try:
            rows = found.json()
        except ValueError:
            rows = []
            u.problem("customer search did not answer JSON", found.text[:120])
        rows = rows.get("items", rows) if isinstance(rows, dict) else rows
        for row in rows:
            if str(row.get("name", "")).strip() == name:
                self.customer_ids[name] = int(row["id"])
                return self.customer_ids[name]
        r = u.submit("/app/customers/new", "/app/customers/new", has="name", name=name, phone="")
        m = re.search(r"/app/customers/(\d+)", str(r.url))
        if not m:
            u.problem("new customer not saved", refused(r.text) or str(r.url))
            return None
        self.customer_ids[name] = int(m.group(1))
        return self.customer_ids[name]

    # ---------- purchase ----------
    def purchase(self, u: User, lines: list[tuple[Good, int]], doc_no: str):
        u.step = f"purchase bill {doc_no}"
        typed = {"s_name": self.p.supplier, "doc_no": doc_no, "s_gstin": supplier_gstin(self.p),
                 "price_mode": "excl", "paid_via": ""}
        for i, (g, q) in enumerate(lines):
            typed |= {f"item{i}": g.name, f"qty{i}": str(q), f"rate{i}": str(g.cost), f"gst{i}": str(g.gst),
                      f"unit{i}": g.unit, f"hsn{i}": g.hsn}
        page = u.get("/app/purchases/new").text
        r = u.submit_html(page, "/app/purchases", has="s_name", **typed)
        for _ in range(3):  # "Same as X?" / "Confirm the sale prices" come back as the form again
            if PURCHASE_URL.search(str(r.url)):
                break
            f = _form_or_none(r.text, "/app/purchases", "s_name")
            if f is None:
                break
            extra = {"confirm_prices": "1"} if "confirm_prices" in r.text else {}
            for n in f.names:
                if n.startswith("match"):
                    extra[n] = "yes"
            if not extra:
                break
            r = u.post(f.action, data=f.values(**extra))
        m = PURCHASE_URL.search(str(r.url))
        if not m:
            u.problem("purchase not saved", refused(r.text) or _title(r.text))
            return
        self.book.purchases.append(int(m.group(1)))
        for g, q in lines:
            self.book.moved(g.name, Decimal(q), out=False)
        want = sum(_with_gst(g.cost * q, g.gst if self.p.gst or g.gst else 0) for g, q in lines)
        got = rupees(_after(r.text, "Total")) if "Total" in r.text else None
        if got is not None and abs(got - want) > 100:
            u.problem("purchase total looks wrong", f"expected about ₹{want / 100:.2f}, page says ₹{got / 100:.2f}")

    # ---------- sales ----------
    def bill(self, u: User, lines: list[tuple[Good, Decimal]], who: str | None, pay: str, paid_amount: str = "",
             expect_refusal: bool = False, label: str = "") -> int | None:
        u.step = f"sales bill {label or ''} {'walk-in' if who is None else who} {pay}".strip()
        page = u.get("/app/bills/new").text
        typed = {"pay": pay, "paid_amount": paid_amount, "send": None}
        if who is None:
            typed["contact_id"] = "walkin"
        else:
            cid = self.customer_ids.get(who)
            typed |= {"contact_id": str(cid)} if cid else {"contact_id": "", "new_name": who}
        for i, (g, q) in enumerate(lines):
            typed |= {f"item{i}": g.name, f"qty{i}": str(q), f"rate{i}": str(g.sell), f"gst{i}": str(g.gst)}
        r = u.submit_html(page, "/app/bills/new", has="contact_id", **typed)
        m = BILL_URL.search(str(r.url))
        if expect_refusal:
            if m:
                u.problem("bill saved but should have been refused", label, url=str(r.url))
                self.book.bills.append(int(m.group(1)))
            else:
                self.book.refused.append(label)
            return None
        if not m:
            u.problem("bill not saved", refused(r.text) or _title(r.text))
            return None
        bid = int(m.group(1))
        self.book.bills.append(bid)
        if who is not None and who not in self.customer_ids:
            cm = re.search(r'href="/app/customers/(\d+)"', r.text)
            if cm:
                self.customer_ids[who] = int(cm.group(1))
        want = sum(int(Decimal(g.sell) * q * 100) for g, q in lines)
        want = int(Decimal(want / 100).quantize(Decimal(1), ROUND_HALF_UP)) * 100  # sales bills round to the rupee
        got = _bill_total(r.text)
        if got is None:
            u.problem("saved bill page shows no total")
        elif abs(got - want) > 100:
            u.problem("bill total looks wrong", f"expected ₹{want / 100:.2f}, page says ₹{got / 100:.2f}")
        self.book.sold_paise += got or want
        for g, q in lines:
            self.book.moved(g.name, q, out=True)
        return bid

    def payment(self, u: User, who: str, amount: int):
        cid = self.customer_ids.get(who)
        if not cid:
            return
        u.step = f"get payment from {who}"
        page = u.get(f"/app/customers/{cid}").text
        f = _form_or_none(page, f"/app/customers/{cid}/entry", "amount")
        if f is None:
            u.problem("no payment form on the customer page")
            return
        kind = "payment" if any(k == "kind" for k, _ in f.fields) or "kind" in f.names else None
        r = u.post(f.action, data=f.values(amount=str(amount), **({"kind": kind} if kind else {}),
                                           **({"via": "upi"} if "via" in f.names else {})))
        if refused(r.text):
            u.problem("payment not saved", refused(r.text))
            return
        self.book.collected_paise += amount * 100

    def quote_to_bill(self, u: User, who: str, lines: list[tuple[Good, Decimal]]):
        u.step = f"quotation for {who}"
        cid = self.customer_ids.get(who)
        typed = {"contact_id": str(cid)} if cid else {"contact_id": "", "new_name": who}
        for i, (g, q) in enumerate(lines):
            typed |= {f"item{i}": g.name, f"qty{i}": str(q), f"rate{i}": str(g.sell), f"gst{i}": str(g.gst)}
        r = u.submit("/app/quotes/new", "/app/quotes/new", has="contact_id", **typed)
        m = QUOTE_URL.search(str(r.url))
        if not m:
            u.problem("quotation not saved", refused(r.text) or _title(r.text))
            return
        qid = int(m.group(1))
        self.book.quotes.append(qid)
        u.get(f"/app/quotes/{qid}.pdf", ok=(200,))
        u.step = f"quotation {qid} -> bill"
        page = u.get(f"/app/quotes/{qid}/bill").text
        r = u.submit_html(page, "/app/bills/new", has="contact_id", pay="credit", send=None)
        bm = BILL_URL.search(str(r.url))
        if not bm:
            u.problem("bill from quotation not saved", refused(r.text) or _title(r.text))
            return
        self.book.bills.append(int(bm.group(1)))
        self.book.sold_paise += _bill_total(r.text) or 0
        for g, q in lines:
            self.book.moved(g.name, q, out=True)
        st = u.get(f"/app/quotes/{qid}").text
        if "billed" not in st.lower() and "made into" not in st.lower() and "/app/bills/" not in st:
            u.problem("quotation not marked as billed after Make bill")

    def expense(self, u: User, cat: str, amount: int):
        u.step = f"expense {cat}"
        page = u.get("/app/expenses").text
        f = forms.find(page, "/app/expenses", has="amount")
        cats = re.findall(r'name="cat"[^>]*value="([^"]+)"', page)
        pick = next((c for c in cats if cat in c), cats[0] if cats else "")
        r = u.post(f.action, data=f.values(amount=str(amount), cat=pick, via="cash", note=self.p.words.get("note", "")))
        if refused(r.text):
            u.problem("expense not saved", refused(r.text))
            return
        self.book.expenses_paise += amount * 100

    def stock_adjust(self, u: User, g: Good, qty: int, reason: str = "damaged"):
        u.step = f"stock adjust {g.name} -{qty}"
        page = u.get("/app/stock/adjust", params={"q": g.name}).text
        f = _form_or_none(page, "/app/stock/adjust", "reason")
        if f is None:
            u.problem("no stock adjust form")
            return
        box = _row_field(page, g.name, ("c",))
        if box is None:
            u.problem("item not found on stock adjust page", g.name)
            return
        r = u.post(f.action, data=f.values(**{box: str(qty), "reason": reason, "step": "check"}))
        r2 = r
        nxt = _form_or_none(r.text, "/app/stock/adjust", None)
        if nxt is not None and not re.search(r"/app/stock/adjust/\d+", str(r.url)):  # "Check changes" -> Save
            save = next(((n, v) for n, v in nxt.buttons if v != "check"), None)
            r2 = u.post(nxt.action, data=nxt.values(**({save[0]: save[1]} if save else {})))
        if not re.search(r"/app/stock/adjust/\d+", str(r2.url)):
            u.problem("stock adjustment not saved", refused(r2.text) or _title(r2.text))
            return
        self.book.moved(g.name, Decimal(qty), out=True)

    def wanted_and_order_list(self, u: User):
        u.step = "wanted list -> order list"
        item = self.p.words.get("wanted", "Item")
        r = u.submit("/app/wanted", "/app/wanted", has="name", name=item, qty="4", asked_by="Walk-in customer")
        if refused(r.text):
            u.problem("wanted item not saved", refused(r.text))
        page = u.get("/app/wanted/lists/new").text
        f = _form_or_none(page, "/app/wanted/lists", None)
        if f is None:
            u.problem("no new order list form")
            return
        r = u.post(f.action, data=f.values(**({"supplier_name": self.p.supplier} if "supplier_name" in f.names
                                               else {})))
        m = re.search(r"/app/wanted/lists/(\d+)", str(r.url))
        if not m:
            u.problem("order list not made", refused(r.text) or _title(r.text))
            return
        u.get(f"/app/wanted/lists/{m.group(1)}.pdf")

    # ---------- reading ----------
    def look_around(self, u: User, owner: bool):
        u.step = "looks at the screens"
        paths = ["/app", "/app/more", "/app/bills", "/app/bills/new", "/app/customers", "/app/items", "/app/stock",
                 "/app/payments", "/app/quotes", "/app/wanted"]
        if owner:
            paths += ["/app/purchases", "/app/suppliers", "/app/reports", "/app/expenses", "/app/books",
                      "/app/books/pnl", "/app/books/balance-sheet", "/app/books/trial", "/app/books/daybook",
                      "/app/gst", "/app/settings", "/app/stock/count", "/app/stock/adjust", "/app/prices"]
        for p in paths:
            u.get(p)
        if owner:
            for x in ("/app/reports.xlsx", "/app/stock.xlsx", "/app/customers.xlsx", "/app/books/pnl.xlsx"):
                r = u.get(x)
                if r.status_code == 200 and not r.content.startswith(b"PK"):
                    u.problem("Excel download is not an Excel file", x)

    def print_bill(self, u: User, bid: int):
        u.step = f"print/share bill {bid}"
        for size in ("58", "80", "a5", "a4"):
            r = u.get(f"/app/bills/{bid}.pdf", params={"size": size})
            if r.status_code == 200 and not r.content.startswith(b"%PDF"):
                u.problem("bill PDF is not a PDF", size)
        u.get(f"/app/bills/{bid}/receipt.png")

    def staff_limits(self, u: User):
        u.step = "staff tries owner-only screens"
        for p in ("/app/settings", "/app/books", "/app/reports", "/app/import", "/app/staff"):
            r = u.get(p, ok=(200, 403))
            if r.status_code == 200 and str(r.url).rstrip("/").endswith(p):
                u.problem("staff could open an owner-only screen", p)

    # ---------- edge cases ----------
    def edge_cases(self, u: User):
        g = self.p.goods[0]
        cases = [
            ("qty 0", [(g, Decimal(0))]),
            ("qty -2", [(g, Decimal(-2))]),
            ("qty 'two'", None),
        ]
        for label, lines in cases:
            if lines is None:
                continue
            self.bill(u, lines, None, "cash", expect_refusal=True, label=label)
        u.step = "edge: rate as words"
        page = u.get("/app/bills/new").text
        r = u.submit_html(page, "/app/bills/new", has="contact_id", contact_id="walkin", pay="cash", send=None,
                          item0=g.name, qty0="1", rate0="hundred", gst0=str(g.gst))
        if BILL_URL.search(str(r.url)):
            u.problem("bill saved with rate 'hundred'")
        u.step = "edge: script in a customer name"
        name = f'<script>alert(1)</script> {self.run_id}'
        r = u.submit("/app/customers/new", "/app/customers/new", has="name", name=name, phone="")
        if "<script>alert(1)</script>" in r.text:
            u.problem("customer name shown without escaping (XSS)")
        u.step = "edge: very long Indic item name"
        long = ("பெரிய " * 40)[:190] + self.run_id
        r = u.submit("/app/items/new", "/app/items", has="name", name=long, unit="pcs", price="10")
        u.step = "edge: walk-in on credit"
        self.bill(u, [(g, Decimal(1))], None, "credit", expect_refusal=True, label="walk-in on credit")
        u.step = "edge: huge amount"
        page = u.get("/app/bills/new").text
        r = u.submit_html(page, "/app/bills/new", has="contact_id", contact_id="walkin", pay="cash", send=None,
                          item0=g.name, qty0="1", rate0="99999999999", gst0=str(g.gst))
        if BILL_URL.search(str(r.url)):
            u.problem("bill saved for ₹99,999,999,999 (no sanity limit)", url=str(r.url))
        u.step = "edge: double tap on Make bill"
        page = u.get("/app/bills/new").text
        f = forms.find(page, "/app/bills/new", has="contact_id")
        data = f.values(contact_id="walkin", pay="cash", send=None, item0=g.name, qty0="1", rate0=str(g.sell),
                        gst0=str(g.gst))
        a = u.post(f.action, data=data)
        b = u.post(f.action, data=data)
        ids = {m.group(1) for m in (BILL_URL.search(str(a.url)), BILL_URL.search(str(b.url))) if m}
        for x in ids:
            self.book.bills.append(int(x))
        self.book.moved(g.name, Decimal(len(ids)), out=True)
        if len(ids) == 2:
            u.problem("the same bill form sent twice made two bills (network retry / double tap)", str(sorted(ids)))

    # ---------- the day ----------
    def run(self, rounds: int = 1):
        o = self.owner
        if not o.login():
            return
        self.items(o)
        for c in self.p.customers:
            self.customer(o, c)
        g = self.p.goods
        self.purchase(o, [(x, 20 + self.rng.randint(0, 20)) for x in g], f"VU-{self.run_id}-1")
        for n in range(self.p.bills_a_day * rounds):
            picks = self.rng.sample(g, k=min(len(g), self.rng.randint(1, 3)))
            lines = [(x, Decimal(self.rng.randint(1, 3))) for x in picks]
            who = None if n % 2 == 0 else self.rng.choice(self.p.customers)
            pay = "cash" if who is None else self.rng.choice(["credit", "upi", "credit"])
            bid = self.bill(o, lines, who, pay)
            if bid and n == 0:
                self.print_bill(o, bid)
        self.payment(o, self.p.customers[0], 500)
        self.quote_to_bill(o, self.p.customers[1], [(g[0], Decimal(2)), (g[1], Decimal(1))])
        self.expense(o, self.p.expense_cats[0], 750)
        self.stock_adjust(o, g[-1], 1)
        self.wanted_and_order_list(o)
        self.look_around(o, owner=True)
        self.edge_cases(o)
        if self.staff and self.staff.login():
            s = self.staff
            for _ in range(3):
                x = self.rng.choice(g)
                self.bill(s, [(x, Decimal(1))], None, "cash", label="staff")
            self.look_around(s, owner=False)
            self.staff_limits(s)


# ---------- helpers ----------
def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&#34;")


def _with_gst(rupees_: int, gst: int) -> int:
    """₹ before GST -> paise with GST."""
    return rupees_ * (100 + gst)


def _title(html: str) -> str:
    m = re.search(r"<title>(.*?)</title>", html, re.S)
    return m.group(1).strip() if m else ""


def _after(html: str, word: str) -> str:
    i = html.rfind(word)
    return re.sub(r"<[^>]+>", " ", html[i:i + 400]) if i >= 0 else ""


def _bill_total(html: str) -> int | None:
    m = re.search(r'data-bill-total[^>]*>(.*?)<', html, re.S)
    if m:
        return rupees(m.group(1))
    text = re.sub(r"<[^>]+>", " ", html)
    found = re.findall(r"(?:Total|மொத்தம்|कुल|మొత్తం)\s*:?\s*(₹\s?[\d,]+(?:\.\d\d)?)", text)
    return rupees(found[-1]) if found else None


def _form_or_none(html: str, action: str, has: str | None):
    try:
        return forms.find(html, action, has)
    except LookupError:
        return None


def _row_field(html: str, item_name: str, prefixes: tuple[str, ...]) -> str | None:
    """The qty box on the row that names this item (stock count / adjust tables)."""
    i = html.find(_esc(item_name))
    if i < 0:
        return None
    m = re.search(r'name="((?:' + "|".join(prefixes) + r')\d+)"', html[i:i + 3000])
    return m.group(1) if m else None
