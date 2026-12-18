"""Per-unit price after discount, and a selling price to suggest for what a purchase bill brings in.

All amounts are integer paise, worked out here in plain code (never by AI). A suggestion is only ever a suggestion:
the purchase form shows it in the "Sell at" box, the owner changes it or keeps it, and only what they save becomes
the item's price (CLAUDE.md: new or changed prices need the owner's approval).

Suggested selling price, in this order:
1. item: the item list's own sale price, as it is (the owner confirms any change before it is saved).
   Else last_bill: the price this item was last sold at on a bill (as typed: GST-inclusive when that bill used
   MRP-style rates); if this purchase costs more per unit than the last one, it goes up by the same proportion
   ("margin"), so the owner keeps the margin they had.
2. markup: a new item = cost per unit after discount (+ GST when the shop can't claim it back) + the shop's usual
   margin (median over items with both prices; DEFAULT_MARGIN_BP when fewer than 3 such items).
Never above the MRP when one is given (MRP always includes GST). Rounded to the rupee.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.engines import gst
from app.models import Bill, Business, Item, StockMove
from app.money import line_total

DEFAULT_MARGIN_BP = 2000  # 20 %
MAX_MARGIN_BP = 20000
RECENT_BILLS = 300


def _rhu(v: Decimal) -> int:
    return int(v.quantize(Decimal(1), ROUND_HALF_UP))


def to_rupee(paise: int) -> int:
    return (paise + 50) // 100 * 100


@dataclass
class Net:
    unit: int  # per unit after discount, before GST
    unit_tax: int  # per unit after discount, GST included
    qty: Decimal


def net_of(line: gst.LineIn, intra: bool = True, taxed: bool = True) -> Net | None:
    """The line's price per unit after its discount (a bill-level discount is not included)."""
    try:
        qty = Decimal(line.qty)
    except ArithmeticError:
        return None
    if qty <= 0:
        return None
    t = gst.compute([line], intra=intra, taxed=taxed, round_rupee=False).lines[0]
    return Net(_rhu(Decimal(t["taxable_paise"]) / qty), _rhu(Decimal(t["total_paise"]) / qty), qty)


def _ex_gst(paise: int, gst_bp: int) -> int:
    return _rhu(Decimal(paise) * 10000 / (10000 + gst_bp)) if gst_bp else paise


def base_of(line: gst.LineIn) -> tuple[int, int]:
    """The typed rate per unit before any discount: (before GST, with GST), whichever way it was typed."""
    if line.incl:
        return _ex_gst(line.price, line.gst_bp), line.price
    return line.price, _rhu(Decimal(line.price) * (10000 + line.gst_bp) / 10000)


def incl_prices(business: Business) -> bool:
    """The shop types GST-inclusive (MRP-style) rates on its bills."""
    return gst.charges_gst(business) and bool(business.prices_incl_gst)


def usual_margin_bp(session: Session, business: Business) -> int:
    """The shop's usual margin over cost, from items that have a sale and a purchase price."""
    incl = incl_prices(business)
    margins = []
    for price, gst_bp, cost_paise, purchase_paise in session.execute(
            select(Item.price_paise, Item.gst_bp, Item.cost_paise, Item.purchase_paise)
            .where(Item.business_id == business.id, Item.active.is_(True), Item.price_paise.is_not(None),
                   or_(Item.cost_paise > 0, Item.purchase_paise > 0))):
        sale = _ex_gst(price, gst_bp) if incl else price
        cost = cost_paise or purchase_paise
        margins.append((sale - cost) * 10000 // cost)
    if len(margins) < 3:
        return DEFAULT_MARGIN_BP
    return max(0, min(MAX_MARGIN_BP, int(median(margins))))


def last_sale_prices(session: Session, business: Business) -> dict[str, int]:
    """Item name (lower case) -> price on the most recent bill that sold it, as the owner typed it."""
    out: dict[str, int] = {}
    for bill in session.scalars(select(Bill).where(Bill.business_id == business.id, Bill.cancelled_at.is_(None))
                                .order_by(Bill.id.desc()).limit(RECENT_BILLS)):
        for ln in bill.items or []:
            name = str(ln.get("name", "")).strip().lower()
            price = ln.get("mrp_paise") or ln.get("price_paise")
            if name and price and name not in out:
                out[name] = int(price)
    return out


def last_costs(session: Session, business: Business, item_ids: list[int] | None = None) -> dict[int, int]:
    """Item id -> cost per unit of its latest purchase (as stock values it). item_ids: only these items."""
    from app.engines.stock import cancelled_ids

    out: dict[int, int] = {}
    gone = cancelled_ids(session, business)  # a cancelled (or edited) purchase is no longer a cost
    q = select(StockMove).where(StockMove.business_id == business.id, StockMove.kind == "purchase",
                                StockMove.cancels_id.is_(None), StockMove.value_paise > 0)
    if item_ids is not None:
        q = q.where(StockMove.item_id.in_(item_ids))
    for m in session.scalars(q.order_by(StockMove.id.desc())):
        if m.item_id not in out and m.id not in gone:
            try:
                q = Decimal(m.qty)
            except ArithmeticError:
                continue
            if q > 0:
                out[m.item_id] = _rhu(Decimal(m.value_paise) / q)
    return out


@dataclass
class Suggestion:
    paise: int
    source: str  # last_bill | item | margin | markup
    old_paise: int = 0  # the price it was based on (last_bill / item / margin)
    capped: bool = False  # brought down to the MRP


class Pricer:
    """Loads what suggestions need once per form."""

    def __init__(self, session: Session, business: Business, itc: bool = True, items: list[Item] | None = None):
        """items: only these items will be asked about (the form's lines), else the whole item list is loaded."""
        self.business = business
        self.itc = itc  # this purchase's GST is input credit (else it is part of the cost)
        self.incl = incl_prices(business)
        self.margin_bp = usual_margin_bp(session, business)
        if items is None:
            items = list(session.scalars(select(Item).where(Item.business_id == business.id, Item.active.is_(True))))
            self.costs = last_costs(session, business)
        else:
            self.costs = last_costs(session, business, [i.id for i in items]) if items else {}
        self.items = {i.name.lower(): i for i in items}
        self.sold = last_sale_prices(session, business)

    def cost(self, net: Net) -> int:
        """What one unit costs the shop: after discount, with GST unless it is claimed back."""
        return net.unit if self.itc else net.unit_tax

    def suggest(self, name: str, net: Net | None, gst_bp: int, mrp_paise: int | None = None,
                margin_bp: int | None = None) -> Suggestion | None:
        item = self.items.get(name.strip().lower())
        cost = self.cost(net) if net else 0
        s = None
        if item is not None and item.price_paise:  # the item list's sale price always comes first (founder)
            s = Suggestion(item.price_paise, "item", item.price_paise)
        elif self.sold.get(name.strip().lower()):
            base = self.sold[name.strip().lower()]
            s = Suggestion(base, "last_bill", base)
            old = self.costs.get(item.id) if item is not None else None
            if old and cost > old:
                s = Suggestion(to_rupee(_rhu(Decimal(base) * cost / old)), "margin", base)
        elif cost:
            m = self.margin_bp if margin_bp is None else margin_bp
            sell = _rhu(Decimal(cost) * (10000 + m) / 10000)  # before GST
            if self.incl and gst_bp:
                sell = _rhu(Decimal(sell) * (10000 + gst_bp) / 10000)
            s = Suggestion(to_rupee(sell), "markup")
        if s is None:
            return None
        if mrp_paise:
            cap = mrp_paise if (self.incl or not gst.charges_gst(self.business)) else _ex_gst(mrp_paise, gst_bp)
            if s.paise > cap:
                s.paise, s.capped = cap, True
        return s


def cost_is_incl(itc: bool, gst_bp: int, taxed: bool = True) -> bool:
    """The final purchase rate includes GST when the shop can't claim that GST back."""
    return bool(taxed and gst_bp and not itc)


def final_rate(net: Net, itc: bool, gst_bp: int, taxed: bool = True) -> int:
    """The final purchase rate per piece: after discount, with GST when it can't be claimed back."""
    return net.unit_tax if cost_is_incl(itc, gst_bp, taxed) else net.unit


def line_for_cost(line: gst.LineIn, cost: int, cost_incl: bool = True, taxed: bool = True
                  ) -> tuple[int, int | None] | None:
    """The owner typed the purchase rate per piece after discount (with GST when cost_incl): what the line needs to
    cost exactly that. -> (rate, discount ₹ for the whole line or None for no discount), in the units the rate is
    typed in (with GST when line.incl). The basic rate stays and the discount takes the difference; a rate above the
    basic rate becomes the rate itself. None when the quantity doesn't parse or the cost is not positive."""
    try:
        qty = Decimal(line.qty)
    except ArithmeticError:
        return None
    if qty <= 0 or cost <= 0:
        return None
    return line_for_total(line, Decimal(cost) * qty, cost_incl, taxed)


def line_for_total(line: gst.LineIn, total: Decimal | int, total_incl: bool = True, taxed: bool = True
                   ) -> tuple[int, int | None] | None:
    """The owner typed the line's total (with GST when total_incl): the line's (rate, discount ₹) to come to it,
    as line_for_cost."""
    try:
        qty = Decimal(line.qty)
    except ArithmeticError:
        return None
    total = Decimal(total)
    if qty <= 0 or total <= 0:
        return None
    cost_incl = total_incl
    g = line.gst_bp if taxed else 0
    with_tax = bool(cost_incl and g)
    if line.incl and g and not with_tax:
        total = total * (10000 + g) / 10000
    elif not line.incl and with_tax:
        total = total * 10000 / (10000 + g)
    after = _rhu(total)
    gross = line_total(line.qty, line.price) if line.price else 0
    if gross and after <= gross:
        return line.price, (gross - after) or None
    return _rhu(Decimal(after) / qty), None


def ex_gst(paise: int, gst_bp: int) -> int:
    return _ex_gst(paise, gst_bp)


def for_bill(paise: int, gst_bp: int, business: Business, bill_incl: bool) -> int:
    """A sale price from the item list (or a price batch), kept the shop's way (before GST unless the shop types
    GST-inclusive prices), as a rate on a bill whose rates are typed with GST (bill_incl) or before GST. So a Fan at
    Rs 100 + GST fills Rs 118 on a bill with "Rates include GST" ticked, and the customer still pays Rs 118."""
    stored_incl = incl_prices(business)
    if not gst_bp or not gst.charges_gst(business) or bill_incl == stored_incl:
        return paise
    return with_gst(paise, gst_bp) if bill_incl else _ex_gst(paise, gst_bp)


def with_gst(paise: int, gst_bp: int) -> int:
    """A price before GST with the GST added, rounded to the nearest rupee (founder: item prices are whole rupees):
    ₹84.75 before GST shows as ₹100 (not ₹100.01), ₹85 + 18% as ₹100 (not ₹100.30), and a bill filled from the item
    list charges that whole-rupee price with the GST inside it."""
    if not gst_bp:
        return paise
    return to_rupee(_rhu(Decimal(paise) * (10000 + gst_bp) / 10000))


def add_gst(paise: int, gst_bp: int) -> int:
    """A typed or billed amount before GST, with GST added exactly (to the paisa; the whole rupee only when it gives
    back the same amount before GST). For moving a bill's own rates and ₹ discounts to "with GST" without changing
    what the bill comes to; item list prices use with_gst (whole rupees)."""
    if not gst_bp:
        return paise
    exact = _rhu(Decimal(paise) * (10000 + gst_bp) / 10000)
    whole = to_rupee(exact)
    return whole if _ex_gst(whole, gst_bp) == paise else exact


def sale_prices(paise: int | None, gst_bp: int, business: Business) -> tuple[int | None, int | None]:
    """An item's sale price as (before GST, with GST), from the way the shop keeps it (incl_prices)."""
    if paise is None:
        return None, None
    if incl_prices(business):
        return _ex_gst(paise, gst_bp), paise
    return paise, with_gst(paise, gst_bp)


def sale_price_typed(before: int | None, with_tax: int | None, gst_bp: int, business: Business) -> int | None:
    """The sale price to keep on the item from the two boxes "before GST" and "with GST" (the page keeps them in step;
    when only one is filled the other is worked out from the item's GST %). Kept the shop's way: with GST when the shop
    types GST-inclusive prices, else before GST. Both filled: the shop's own way wins."""
    if incl_prices(business):
        return with_tax if with_tax else (with_gst(before, gst_bp) if before else None)
    return before if before else (_ex_gst(with_tax, gst_bp) if with_tax else None)


def shown_sell(paise: int, gst_bp: int, business: Business) -> int:
    """A selling price as the purchase form shows it: with GST whenever the shop charges GST (rupee-rounded)."""
    if gst.charges_gst(business) and not incl_prices(business) and gst_bp:
        return to_rupee(_rhu(Decimal(paise) * (10000 + gst_bp) / 10000))
    return paise


def stored_sell(paise: int, gst_bp: int, business: Business) -> int:
    """The purchase form's selling price (with GST when the shop charges it) as the item keeps it: before GST unless
    the shop types GST-inclusive prices."""
    if gst.charges_gst(business) and not incl_prices(business) and gst_bp:
        return _ex_gst(paise, gst_bp)
    return paise


@dataclass
class Margin:
    paise: int  # per piece, selling price (before GST when GST is charged on top) less the final purchase rate
    bp: int  # on cost, basis points


def margin_of(sell: int | None, cost: int | None, gst_bp: int, sell_incl: bool) -> Margin | None:
    """Margin per piece. sell_incl: the selling price includes GST (backed out first, the GST goes to the
    government). The cost is the final purchase rate as the shop bears it."""
    if not sell or not cost or cost <= 0:
        return None
    net = _ex_gst(sell, gst_bp) if sell_incl and gst_bp else sell
    m = net - cost
    return Margin(m, _rhu(Decimal(m) * 10000 / cost))


@dataclass
class MarginDrop:
    was_bp: int  # margin the same selling price gave on the last purchase's cost
    now_bp: int  # margin on this bill's cost
    usual_bp: int
    price: int | None  # selling price (as the form shows it) that keeps the old margin; None when the MRP stops it


def margin_drop(sell: int | None, cost: int | None, old_cost: int | None, gst_bp: int, sell_incl: bool,
                usual_bp: int, mrp: int | None = None) -> MarginDrop | None:
    """A supplier's price rise cut this item's margin below the shop's usual margin: what it was, what it is now,
    and the selling price that keeps the old margin (rounded up to the rupee, never above the MRP). None when the
    cost didn't rise or the margin is still at least the usual one."""
    if not old_cost or not cost or cost <= old_cost:
        return None
    now, was = margin_of(sell, cost, gst_bp, sell_incl), margin_of(sell, old_cost, gst_bp, sell_incl)
    if now is None or was is None or now.bp >= usual_bp or was.bp - now.bp < 50:
        return None
    net = _rhu(Decimal(cost) * (10000 + was.bp) / 10000)
    if sell_incl and gst_bp:
        net = _rhu(Decimal(net) * (10000 + gst_bp) / 10000)
    price = (net + 99) // 100 * 100
    if mrp and price > mrp:
        price = mrp
    return MarginDrop(was.bp, now.bp, usual_bp, price if sell and price > sell else None)
