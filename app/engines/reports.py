"""Financial statements from the double-entry books (read-only, integer paise): profit and loss, balance sheet,
cash / bank book and what is owed to suppliers by age.

Stock is periodic, as in Tally: the Stock-in-Hand ledger holds only the opening stock; closing stock is the
valuation from engines/stock.py (weighted average). So:
- P&L: Sales + Direct incomes + Closing stock - Opening stock - Purchases - Direct expenses = Gross profit;
  Gross profit + Indirect incomes - Indirect expenses = Net profit.
- Balance sheet: closing stock replaces the Stock-in-Hand ledger; profit since the books started sits with capital.
  Assets always equal liabilities + capital + profit (the books balance, checked in tests).
The balance sheet's profit is everything since the books started; once a year is closed (engines/yearend.py) it
shows the closed years' part and this year's part separately.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engines import books, stock
from app.models import Account, Business, Voucher, VoucherLine


def _period_balances(session: Session, business: Business, start: date, end: date) -> dict[int, int]:
    """account_id -> signed movement (debit > 0) of vouchers dated start..end (inclusive)."""
    after = books.balances(session, business, end)
    before = books.balances(session, business, start - timedelta(days=1))
    return {a: after.get(a, 0) - before.get(a, 0) for a in set(after) | set(before)}


def _accounts(session: Session, business: Business) -> dict[int, Account]:
    return {a.id: a for a in session.scalars(select(Account).where(Account.business_id == business.id))}


@dataclass
class Line:
    name: str
    amount: int  # positive = the side's normal direction (income credit, expense debit, asset debit, ...)


@dataclass
class PnL:
    start: date
    end: date
    sales: list[Line] = field(default_factory=list)
    direct_income: list[Line] = field(default_factory=list)
    purchases: list[Line] = field(default_factory=list)
    direct_expenses: list[Line] = field(default_factory=list)
    indirect_income: list[Line] = field(default_factory=list)
    indirect_expenses: list[Line] = field(default_factory=list)
    opening_stock: int = 0
    closing_stock: int = 0

    @staticmethod
    def _sum(lines: list[Line]) -> int:
        return sum(x.amount for x in lines)

    @property
    def gross_profit(self) -> int:
        return (self._sum(self.sales) + self._sum(self.direct_income) + self.closing_stock - self.opening_stock
                - self._sum(self.purchases) - self._sum(self.direct_expenses))

    @property
    def net_profit(self) -> int:
        return self.gross_profit + self._sum(self.indirect_income) - self._sum(self.indirect_expenses)


def _opening_stock(session: Session, business: Business, start: date) -> int:
    """The Stock-in-Hand ledger (opening stock) for a period from the start of the books; for a later period the
    closing stock the day before, so one year's closing stock is the next year's opening stock. The books start at
    the earlier of books_from and the oldest voucher (missed bills entered later with their own older date)."""
    first = session.scalar(select(func.min(Voucher.on)).where(Voucher.business_id == business.id))
    starts = [d for d in (business.books_from, first) if d is not None]
    if starts and start > min(starts):
        return stock.closing_value(session, business, start - timedelta(days=1))
    return books.balance(session, books.system(session, business, "stock"))


def pnl(session: Session, business: Business, start: date, end: date) -> PnL:
    out = PnL(start, end)
    accs = _accounts(session, business)
    groups = {"sales": "sales", "direct_income": "direct_income", "purchase": "purchases",
              "direct_expenses": "direct_expenses", "indirect_income": "indirect_income",
              "indirect_expenses": "indirect_expenses"}
    for acc_id, amount in sorted(_period_balances(session, business, start, end).items()):
        acc = accs.get(acc_id)
        if acc is None or not amount or acc.group not in groups:
            continue
        sign = -1 if books.nature(acc.group) == "income" else 1
        getattr(out, groups[acc.group]).append(Line(acc.name, sign * amount))
    out.opening_stock = _opening_stock(session, business, start)
    out.closing_stock = stock.closing_value(session, business, end)
    return out


@dataclass
class BalanceSheet:
    upto: date
    capital: list[Line] = field(default_factory=list)
    liabilities: list[Line] = field(default_factory=list)
    assets: list[Line] = field(default_factory=list)
    profit: int = 0  # since the books started
    closing_stock: int = 0
    # part of `profit` earned in years already closed (engines/yearend.py), up to closed_upto; None = none closed
    earlier_profit: int | None = None
    closed_upto: date | None = None

    @property
    def total_liabilities(self) -> int:
        return sum(x.amount for x in self.capital) + sum(x.amount for x in self.liabilities) + self.profit

    @property
    def total_assets(self) -> int:
        return sum(x.amount for x in self.assets) + self.closing_stock

    @property
    def balanced(self) -> bool:
        return self.total_assets == self.total_liabilities


def balance_sheet(session: Session, business: Business, upto: date) -> BalanceSheet:
    out = BalanceSheet(upto)
    accs = _accounts(session, business)
    stock_acc = books.system(session, business, "stock")
    debtors = creditors = 0
    income_less_expense = 0
    all_bal = books.balances(session, business, upto)
    for acc_id, amount in sorted(all_bal.items()):
        acc = accs.get(acc_id)
        if acc is None or not amount or acc.id == stock_acc.id:
            continue
        nature = books.nature(acc.group)
        if nature in ("income", "expense"):
            income_less_expense -= amount
            continue
        if acc.group == "sundry_debtors":  # customers: one line each side, not one per customer
            if amount > 0:
                debtors += amount
            else:
                creditors -= amount
            continue
        if acc.group == "sundry_creditors":
            if amount < 0:
                creditors -= amount
            else:
                debtors += amount
            continue
        if nature == "asset":
            out.assets.append(Line(acc.name, amount))
        elif acc.group in ("capital", "reserves"):
            out.capital.append(Line(acc.name, -amount))
        else:
            out.liabilities.append(Line(acc.name, -amount))
    if debtors:
        out.assets.append(Line("Sundry Debtors (customers)", debtors))
    if creditors:
        out.liabilities.append(Line("Sundry Creditors (suppliers)", creditors))
    # profit since the books started = income - expenses + closing stock - opening stock (the Stock-in-Hand ledger)
    out.closing_stock = stock.closing_value(session, business, upto)
    out.profit = income_less_expense + out.closing_stock - all_bal.get(stock_acc.id, 0)
    closed = business.books_closed_upto
    if closed is not None and closed < upto:
        out.earlier_profit, out.closed_upto = profit_upto(session, business, closed), closed
    return out


def profit_upto(session: Session, business: Business, upto: date) -> int:
    """Profit since the books started, up to a day (as the balance sheet works it out)."""
    accs = _accounts(session, business)
    stock_acc = books.system(session, business, "stock")
    bal = books.balances(session, business, upto)
    income_less_expense = -sum(amt for acc_id, amt in bal.items()
                               if acc_id in accs and books.nature(accs[acc_id].group) in ("income", "expense"))
    return income_less_expense + stock.closing_value(session, business, upto) - bal.get(stock_acc.id, 0)


@dataclass
class BookLine:
    on: date
    number: str
    narration: str
    amount: int  # + money in, - money out
    running: int


def money_book(session: Session, business: Business, key: str, start: date, end: date) -> tuple[int, list[BookLine]]:
    """Cash book (key=cash) or bank book (key=bank): balance before start, then every entry in start..end."""
    acc = books.system(session, business, key)
    run = books.balance(session, acc, start - timedelta(days=1))
    opening = run
    rows = session.execute(
        select(Voucher, VoucherLine.amount_paise).join(VoucherLine, VoucherLine.voucher_id == Voucher.id)
        .where(VoucherLine.business_id == business.id, VoucherLine.account_id == acc.id, Voucher.on >= start,
               Voucher.on <= end).order_by(Voucher.on, Voucher.id))
    out = []
    for v, amount in rows:
        run += amount
        out.append(BookLine(v.on, v.number, v.narration or "", amount, run))
    return opening, out


AGE_BUCKETS = ("0-30", "31-60", "61-90", "90+")


@dataclass
class Payable:
    supplier: object
    total: int
    buckets: dict[str, int]
    oldest: date | None


def payables(session: Session, business: Business, today: date) -> list[Payable]:
    """What is owed to each supplier, aged FIFO: payments and debit notes clear the oldest bills first."""
    from app.models import Supplier

    out = []
    for s in session.scalars(select(Supplier).where(Supplier.business_id == business.id)):
        rows = session.execute(
            select(Voucher.on, VoucherLine.amount_paise).join(VoucherLine, VoucherLine.voucher_id == Voucher.id)
            .where(VoucherLine.business_id == business.id, VoucherLine.account_id == s.account_id)
            .order_by(Voucher.on, Voucher.id)).all()
        owed = [[on, -amt] for on, amt in rows if amt < 0]
        paid = sum(amt for _, amt in rows if amt > 0)
        for o in owed:
            used = min(paid, o[1])
            o[1] -= used
            paid -= used
        buckets = dict.fromkeys(AGE_BUCKETS, 0)
        oldest = None
        for on, amt in owed:
            if amt <= 0:
                continue
            oldest = oldest or on
            days = (today - on).days
            key = "0-30" if days <= 30 else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+"
            buckets[key] += amt
        total = -sum(amt for _, amt in rows)
        if total > 0:
            out.append(Payable(s, total, buckets, oldest))
    return sorted(out, key=lambda p: -p.total)
