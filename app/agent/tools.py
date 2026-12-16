"""Tools for the shop assistant. Every tool works on ONE business (invariant 2) through the same engine functions
as the web app. Read-only tools return facts as JSON. Change tools (bill, purchase, udhaar/payment, reminder, price)
never change anything: they check what the AI copied, work out the numbers in our own code (invariant 1) and add a
Proposal that the owner confirms on screen. The AI copies numbers as the owner said them; parse_amount reads them.

Staff see only what staff may see on the web: no purchases, suppliers, costs, sales totals or price changes."""

import json
from dataclasses import dataclass, field
from datetime import datetime, time
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import IST, ist_today, to_ist
from app.engines import credit, places, pricing, stock
from app.models import Bill, Business, Contact, CreditNote, Item
from app.money import format_inr, parse_amount

MAX_LINES = 30
_STR = {"type": "string"}


def _tool(name: str, description: str, props: dict | None = None) -> dict:
    props = props or {}
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "properties": props, "required": list(props),
                             "additionalProperties": False}}


_LINES = {"type": "array", "description": "One entry per item, in the order said.", "items": {
    "type": "object", "properties": {
        "item": {"type": "string", "description": "Item name as said."},
        "qty": {"type": "string", "description": "Quantity as said, digits (\"3\", \"2.5\"). \"1\" if not said."},
        "rate": {"type": "string", "description": "Price of ONE unit exactly as said (\"41,536\", \"450\"); \"\" if "
                                                  "not said or if only a total for the line was said."},
        "line_total": {"type": "string", "description": "Amount for the whole line if the owner said a total "
                                                        "instead of a price per unit, as said; else \"\"."}},
    "required": ["item", "qty", "rate", "line_total"], "additionalProperties": False}}

READ_TOOLS = [
    _tool("find_items", "Look up items in the shop's item list by name (words in any order, Hindi/Tamil/Telugu "
          "sound match): stock on hand, unit, selling price, where it is kept (rack/shelf), and for the owner the "
          "purchase cost and profit. Use for price, stock and 'where is X' questions.",
          {"query": {"type": "string", "description": "Item name or words from it."}}),
    _tool("customer_balance", "One customer's balance (how much they owe), how long the oldest unpaid amount is "
          "pending, and whether reminders can be sent to them on WhatsApp.",
          {"name": {"type": "string", "description": "Customer name as said."}}),
    _tool("top_dues", "Customers who owe money, biggest first (up to 10), with days since the oldest unpaid "
          "amount, and the total owed to the shop."),
]
OWNER_READ_TOOLS = [
    _tool("sales_summary", "Sales and money received today and this month (bills not cancelled, less returns)."),
    _tool("low_stock", "Items at or below their reorder level, with stock on hand."),
    _tool("supplier_balance", "How much the shop owes a supplier, or all suppliers when name is empty.",
          {"name": {"type": "string", "description": "Supplier name as said, or \"\" for all."}}),
]
ACTION_TOOLS = [
    _tool("draft_sales_bill", "Prepare a sales bill for a customer. Nothing is saved: the owner sees the filled "
          "bill form and saves it. Rates not said are taken from the item list.",
          {"customer": {"type": "string", "description": "Customer name as said; \"\" for a walk-in."},
           "lines": _LINES,
           "paid": {"type": "boolean", "description": "True only if the owner said it is already paid."}}),
    _tool("draft_ledger_entry", "Prepare an udhaar (credit: customer took goods, will pay later) or a payment "
          "(customer paid) entry in the credit book. Nothing is saved until the owner confirms.",
          {"kind": {"type": "string", "enum": ["credit", "payment"]},
           "customer": {"type": "string", "description": "Customer name as said."},
           "amount": {"type": "string", "description": "Amount exactly as said (\"500\", \"2k\", \"1.5 lakh\")."},
           "note": {"type": "string", "description": "What it was for, or \"\"."}}),
    _tool("draft_payment_reminder", "Prepare a WhatsApp payment reminder (with UPI pay link) to a customer who "
          "owes money. Nothing is sent until the owner confirms.",
          {"customer": {"type": "string", "description": "Customer name as said."}}),
]
OWNER_ACTION_TOOLS = [
    _tool("draft_purchase_bill", "Prepare a purchase (goods bought from a supplier). Nothing is saved: the owner "
          "sees the filled purchase form and saves it.",
          {"supplier": {"type": "string", "description": "Supplier name as said."},
           "lines": _LINES,
           "bill_total": {"type": "string", "description": "Total of the supplier's bill if said, else \"\"."}}),
    _tool("draft_price_change", "Prepare a change of an item's selling price in the item list. Nothing changes "
          "until the owner confirms.",
          {"item": {"type": "string", "description": "Item name as said."},
           "new_price": {"type": "string", "description": "New selling price of one unit, exactly as said."}}),
]


def tools_for(is_owner: bool) -> list[dict]:
    if is_owner:
        return READ_TOOLS + OWNER_READ_TOOLS + ACTION_TOOLS + OWNER_ACTION_TOOLS
    return READ_TOOLS + ACTION_TOOLS


OWNER_ONLY = {t["name"] for t in OWNER_READ_TOOLS + OWNER_ACTION_TOOLS}


@dataclass
class Proposal:
    """Something the assistant prepared. kind: sale | purchase | entry | remind | price. data holds only values our
    code checked (paise as integers, ids of this business's own rows)."""
    kind: str
    data: dict


class ToolError(Exception):
    """Told back to the AI (is_error), which then asks the owner."""


def _qty(raw: str) -> str | None:
    text = str(raw or "").strip().replace(",", "") or "1"
    try:
        q = Decimal(text)
    except InvalidOperation:
        return None
    return format(q.normalize(), "f") if 0 < q <= 100000 else None


def _rupees(paise: int) -> str:
    return f"{paise // 100}" if paise % 100 == 0 else f"{paise // 100}.{paise % 100:02d}"


@dataclass
class Toolbox:
    session: Session
    business: Business
    now: datetime
    is_owner: bool = True
    proposals: list[Proposal] = field(default_factory=list)

    def run(self, name: str, args: dict) -> str:
        if name in OWNER_ONLY and not self.is_owner:
            raise ToolError("Only the shop owner can do this.")
        fn = getattr(self, f"t_{name}", None)
        if fn is None:
            raise ToolError(f"unknown tool {name}")
        return json.dumps(fn(**args), ensure_ascii=False, default=str)

    # ---------------- read-only ----------------

    def _on_hand(self, items: list[Item]) -> dict[int, Decimal]:
        return stock.on_hand(self.session, self.business, items)  # only these items, not the whole list

    def _sell_text(self, it: Item) -> str:
        """The item list keeps prices before GST when the shop adds GST on top: say so, with what the customer pays."""
        if not it.price_paise:
            return "not set"
        with_gst = pricing.shown_sell(it.price_paise, it.gst_bp or 0, self.business)
        if with_gst != it.price_paise:
            return f"{format_inr(it.price_paise)} before GST ({format_inr(with_gst)} with GST)"
        return format_inr(it.price_paise)

    def t_find_items(self, query: str) -> dict:
        found = places.find(self.session, self.business, query, limit=8)
        if not found:
            return {"found": 0, "note": "No item with that name in the item list."}
        qty = self._on_hand([f.item for f in found])
        out = []
        for f in found:
            it = f.item
            row = {"name": it.name, "unit": it.unit or "",
                   "in_stock": format(qty.get(it.id, Decimal(0)).normalize(), "f"),
                   "selling_price": self._sell_text(it),
                   "gst_percent": f"{it.gst_bp / 100:g}" if it.gst_bp else "",
                   "kept_at": (f.place.name + (f" ({f.place.note})" if f.place.note else "")) if f.place else ""}
            if self.is_owner and it.cost_paise:
                row["purchase_cost"] = format_inr(it.cost_paise) + (" incl. GST" if it.cost_incl_gst else
                                                                   " before GST")
            out.append(row)
        return {"found": len(out), "items": out}

    def _contact(self, name: str) -> Contact:
        res = credit.resolve_contact(self.session, self.business, name)
        if res.status == "found":
            return res.contact
        if res.status == "ambiguous":
            raise ToolError("Not sure which customer. Ask the owner: " + " or ".join(c.name for c in res.candidates))
        raise ToolError(f"No customer called {name!r}.")

    def t_customer_balance(self, name: str) -> dict:
        c = self._contact(name)
        a = credit.ageing(credit.effective_entries(self.session, c), ist_today(self.now))
        return {"name": c.name, "owes": format_inr(max(a.total, 0)),
                "advance_with_shop": format_inr(-a.total) if a.total < 0 else "",
                "oldest_unpaid_days": (ist_today(self.now) - a.oldest_unpaid).days if a.oldest_unpaid else 0,
                "whatsapp_reminders_possible": bool(c.can_message)}

    def t_top_dues(self) -> dict:
        today = ist_today(self.now)
        dues = credit.dues(self.session, self.business, self.now)
        return {"total_owed": format_inr(sum(d.balance for d in dues)), "customers_owing": len(dues),
                "top": [{"name": d.contact.name, "owes": format_inr(d.balance),
                         "oldest_unpaid_days": (today - d.oldest_unpaid).days if d.oldest_unpaid else 0}
                        for d in dues[:10]]}

    def t_sales_summary(self) -> dict:
        b, today = self.business, ist_today(self.now)
        since = datetime.combine(today.replace(day=1), time(0), IST)
        bills = self.session.scalars(select(Bill).where(Bill.business_id == b.id, Bill.created_at >= since,
                                                        Bill.cancelled_at.is_(None))).all()
        notes = self.session.scalars(select(CreditNote).where(CreditNote.business_id == b.id,
                                                              CreditNote.created_at >= since)).all()

        def today_(x) -> bool:
            return to_ist(x.created_at).date() == today

        day = credit.day_summary(self.session, b, today)
        return {"sales_today": format_inr(sum(x.total_paise for x in bills if today_(x))
                                          - sum(n.total_paise for n in notes if today_(n))),
                "bills_today": sum(1 for x in bills if today_(x)),
                "sales_this_month": format_inr(sum(x.total_paise for x in bills) - sum(n.total_paise for n in notes)),
                "bills_this_month": len(bills),
                "paid_in_full_at_counter_today": format_inr(sum(x.total_paise for x in bills if x.paid and today_(x))),
                "credit_book_payments_today": format_inr(day.collected),
                "udhaar_given_today": format_inr(day.credit_given)}

    def t_low_stock(self) -> dict:
        rows = [r for r in stock.summary(self.session, self.business) if r.low]
        return {"low": [{"name": r.item.name, "in_stock": format(r.qty.normalize(), "f"),
                         "reorder_level": r.item.reorder_level} for r in rows[:20]], "count": len(rows)}

    def t_supplier_balance(self, name: str) -> dict:
        from app.engines import purchases

        rows = purchases.suppliers(self.session, self.business)
        if name.strip():
            key = name.strip().lower()
            rows = [r for r in rows if key in r[0].name.lower()]
            if not rows:
                raise ToolError(f"No supplier called {name!r}.")
        return {"suppliers": [{"name": s.name, "shop_owes_them": format_inr(max(o, 0)),
                               "they_owe_shop": format_inr(-o) if o < 0 else ""} for s, o in rows[:10]]}

    # ---------------- proposals (nothing changes here) ----------------

    def _lines(self, lines: list[dict]) -> list[dict]:
        out = []
        for ln in (lines or [])[:MAX_LINES]:
            name = " ".join(str(ln.get("item") or "").split())[:80]
            qty = _qty(ln.get("qty"))
            if not name or qty is None:
                raise ToolError(f"Could not read the line {ln!r}: ask the owner for the item and quantity.")
            rate_said, total_said = str(ln.get("rate") or "").strip(), str(ln.get("line_total") or "").strip()
            rate = parse_amount(rate_said) if rate_said else None
            if rate_said and rate is None:
                raise ToolError(f"Could not read the price {rate_said!r} for {name}: ask the owner.")
            if rate is None and total_said:  # "3 cylinders for 41,536": price of one = total / qty, in our code
                total = parse_amount(total_said)
                if total is None:
                    raise ToolError(f"Could not read the amount {total_said!r} for {name}: ask the owner.")
                rate = int((Decimal(total) / Decimal(qty)).quantize(Decimal(1)))
            out.append({"name": name, "qty": qty, "rate": _rupees(rate) if rate else ""})
        if not out:
            raise ToolError("No items: ask the owner what was sold or bought.")
        return out

    def _add(self, kind: str, data: dict) -> dict:
        self.proposals.append(Proposal(kind, data))
        return {"status": "prepared", "next": "The owner sees a card with a confirm button. Tell them to check it; "
                "do not say it is saved or sent."}

    def t_draft_sales_bill(self, customer: str, lines: list[dict], paid: bool) -> dict:
        rows = self._lines(lines)
        name = " ".join(customer.split())[:80]
        contact_id = None
        if name:
            res = credit.resolve_contact(self.session, self.business, name)
            if res.status == "found":
                contact_id, name = res.contact.id, res.contact.name
        return self._add("sale", {"customer": name, "contact_id": contact_id, "lines": rows, "paid": bool(paid)})

    def t_draft_purchase_bill(self, supplier: str, lines: list[dict], bill_total: str) -> dict:
        rows = self._lines(lines)
        total = parse_amount(bill_total) if bill_total.strip() else None
        return self._add("purchase", {"supplier": " ".join(supplier.split())[:120], "lines": rows,
                                      "total": _rupees(total) if total else ""})

    def t_draft_ledger_entry(self, kind: str, customer: str, amount: str, note: str) -> dict:
        if kind not in ("credit", "payment"):
            raise ToolError("kind must be credit or payment")
        paise = parse_amount(amount)
        if not paise:
            raise ToolError(f"Could not read the amount {amount!r}: ask the owner.")
        name = " ".join(customer.split())[:80]
        if not name:
            raise ToolError("Which customer? Ask the owner.")
        res = credit.resolve_contact(self.session, self.business, name)
        data = {"kind": kind, "customer": name, "contact_id": None, "amount_paise": paise, "note": note.strip()[:200],
                "picks": [c.id for c in (res.candidates or [])]}
        if res.status == "found":
            data.update(contact_id=res.contact.id, customer=res.contact.name)
        return self._add("entry", data)

    def t_draft_payment_reminder(self, customer: str) -> dict:
        c = self._contact(customer)
        bal = credit.balance(self.session, c)
        if bal <= 0:
            raise ToolError(f"{c.name} owes nothing: no reminder needed.")
        if not c.can_message:
            raise ToolError(f"{c.name} has no WhatsApp number with consent saved, so no reminder can be sent. "
                            "Tell the owner to add the number on the customer's page.")
        return self._add("remind", {"contact_id": c.id, "customer": c.name, "balance_paise": bal})

    def t_draft_price_change(self, item: str, new_price: str) -> dict:
        paise = parse_amount(new_price)
        if not paise:
            raise ToolError(f"Could not read the price {new_price!r}: ask the owner.")
        found = places.find(self.session, self.business, item, limit=3)
        exact = [f for f in found if f.item.name.lower() == " ".join(item.split()).lower()]
        if len(exact) == 1:
            found = exact
        if len(found) != 1:
            names = ", ".join(f.item.name for f in found)
            raise ToolError(f"Which item? Ask the owner: {names}" if found else f"No item called {item!r}.")
        it: Item = found[0].item
        return self._add("price", {"item_id": it.id, "item": it.name, "old_paise": it.price_paise,
                                   "new_paise": paise,  # kept as the item list keeps it (before GST when added on top)
                                   "with_gst_paise": pricing.shown_sell(paise, it.gst_bp or 0, self.business)})
