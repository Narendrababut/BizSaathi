"""Books (owner only): switch accounting on, chart of accounts, ledgers, day book, trial balance, manual vouchers.
All maths and checks live in engines/books.py; these handlers only parse forms and show results.

Manual vouchers cannot touch customer/supplier ledgers: customer credit and payments go through the customer page
(credit book), which posts the matching voucher, so the credit book and the party ledgers never disagree."""

from collections import defaultdict
from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.db import get_session
from app.engines import books, reports, sheets, stock
from app.engines.books import BooksError
from app.models import Account, Voucher
from app.money import parse_amount
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, render
from app.web.pages import owner_post

router = APIRouter(prefix="/app/books", tags=["web-books"])

MANUAL_TYPES = ("receipt", "payment", "contra", "journal")
FORM_ROWS = 6
ERRORS = {"unbalanced": "books_err_unbalanced", "too_few_lines": "books_err_lines", "zero_line": "books_err_lines",
          "name_taken": "books_err_name_taken", "name_needed": "books_err_name", "bad_group": "books_err_name",
          "year_closed": "year_closed_date"}


def _err(v: Viewer, e: BooksError) -> str:
    return v.t(ERRORS.get(e.code, "books_err"))


def _need_on(v: Viewer) -> None:
    if not books.is_on(v.business):
        raise fail("/app/books", v.t("books_off"))


def _manual_accounts(db: Session, v: Viewer) -> list[Account]:
    return list(db.scalars(select(Account).where(Account.business_id == v.business.id, Account.active.is_(True),
                                                 Account.contact_id.is_(None),
                                                 Account.group.not_in(("sundry_debtors", "sundry_creditors")))
                               .order_by(Account.name)))


@router.get("")
def home(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    if not books.is_on(v.business):
        return render(request, "books_off.html", v, tab="more")
    bal = books.balances(db, v.business)
    by_group: dict[str, list[tuple[Account, int]]] = defaultdict(list)
    for a in db.scalars(select(Account).where(Account.business_id == v.business.id).order_by(Account.name)):
        if (a.contact_id is None and a.group != "sundry_creditors") or bal.get(a.id):
            by_group[a.group].append((a, bal.get(a.id, 0)))
    groups = [(key, label, by_group[key]) for key, (label, _, _) in books.GROUPS.items() if by_group.get(key)]
    tb = books.trial_balance(db, v.business)
    return render(request, "books.html", v, tab="more", groups=groups, tb=tb, all_groups=books.GROUPS)


# pages that offer "Start accounting" in one tap and want the owner back where they were (review 2026-12-17:
# Expense / Purchase used to be a dead end that only linked to the Books page)
ENABLE_BACK = ("/app/expenses", "/app/purchases", "/app/purchases/new", "/app/purchases/upload")


@router.post("/enable")
def enable(next: str = Form(""), v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
           now: datetime = Depends(get_now)):
    to = next if next in ENABLE_BACK else "/app/books"
    try:
        books.enable(db, v.business, v.actor, now)
    except BooksError:
        raise back(to) from None
    audit(db, v, "books_on", "", now)
    db.commit()
    raise back(to, v.t("books_started"))


@router.post("/accounts")
def add_account(name: str = Form(""), group: str = Form(""), v: Viewer = Depends(owner_post),
                db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    try:
        acc = books.create_account(db, v.business, name, group)
    except BooksError as e:
        raise fail("/app/books", _err(v, e)) from None
    audit(db, v, "account_add", f"{acc.name} ({acc.group})", now)
    db.commit()
    raise back("/app/books", v.t("saved"))


@router.get("/accounts/{account_id:int}")
def ledger(request: Request, account_id: int, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    _need_on(v)
    try:
        acc = books.get_account(db, v.business, account_id)
    except BooksError:
        raise fail("/app/books", v.t("not_found")) from None
    return render(request, "books_ledger.html", v, tab="more", acc=acc, rows=books.ledger(db, acc),
                  group=books.GROUPS[acc.group][0])


def _purchase_vouchers(db: Session, v: Viewer, ids: list[int]) -> set[int]:
    """Vouchers posted by a saved purchase bill / supplier credit note: cancelled or edited on the purchase page
    (purchases.cancel also takes the stock back out and frees the bill number), never from the day book."""
    from app.models import PurchaseBill

    return set(db.scalars(select(PurchaseBill.voucher_id).where(PurchaseBill.business_id == v.business.id,
                                                                PurchaseBill.voucher_id.in_(ids))))


@router.get("/daybook")
def daybook(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    _need_on(v)
    vs = books.vouchers(db, v.business, 100)
    names = {a.id: a.name for a in db.scalars(select(Account).where(Account.business_id == v.business.id))}
    cancelled = set(db.scalars(select(Voucher.reverses_id).where(
        Voucher.business_id == v.business.id, Voucher.reverses_id.in_([x.id for x in vs]))))
    from_purchase = _purchase_vouchers(db, v, [x.id for x in vs])
    rows = [(x, [(names[ln.account_id], ln.amount_paise) for ln in books.lines_of(db, x)]) for x in vs]
    return render(request, "books_daybook.html", v, tab="more", rows=rows, cancelled=cancelled,
                  from_purchase=from_purchase,
                  labels={k: lbl for k, (_, lbl) in books.VTYPES.items()})


@router.get("/trial")
def trial(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    _need_on(v)
    return render(request, "books_trial.html", v, tab="more", tb=books.trial_balance(db, v.business),
                  labels={k: lbl for k, (lbl, _, _) in books.GROUPS.items()})


def _day(text: str | None, default: date) -> date:
    try:
        return date.fromisoformat(text) if text else default
    except ValueError:
        return default


def _today(now: datetime) -> date:
    return to_ist(now).date()


def _fy_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def _pnl_dates(v: Viewer, start: str, end: str, now: datetime) -> tuple[date, date]:
    end_d = _day(end, _today(now))
    return min(_day(start, max(_fy_start(end_d), v.business.books_from)), end_d), end_d


def _cash_dates(start: str, end: str, now: datetime) -> tuple[date, date]:
    end_d = _day(end, _today(now))
    return min(_day(start, end_d.replace(day=1)), end_d), end_d


def _xlsx(sheet: sheets.Sheet, kind: str, end: date, v: Viewer, db: Session, now: datetime) -> Response:
    audit(db, v, "report_download", kind, now)
    db.commit()
    return Response(sheet.bytes(), media_type=sheets.XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{sheets.filename(kind, end)}"'})


def _name(v: Viewer) -> str:
    return v.business.legal_name or v.business.name or ""


@router.get("/pnl.xlsx")
def pnl_xlsx(start: str = "", end: str = "", v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
             now: datetime = Depends(get_now)):
    _need_on(v)
    start_d, end_d = _pnl_dates(v, start, end, now)
    p = reports.pnl(db, v.business, start_d, end_d)
    sh = sheets.Sheet("Profit and loss", _name(v), sheets.period(start_d, end_d))
    sh.heading("", "Rs")

    def section(title: str, lines: list, sign: str = "") -> None:
        if lines:
            sh.heading(sign + title)
            for x in lines:
                sh.row(x.name, sheets.rs(x.amount))
    section("Sales", p.sales)
    section("Direct income", p.direct_income)
    sh.row("Closing stock", sheets.rs(p.closing_stock))
    sh.row("Less: opening stock", sheets.rs(p.opening_stock))
    section("Purchases", p.purchases, "Less: ")
    section("Direct expenses", p.direct_expenses, "Less: ")
    sh.heading("Gross profit", sheets.rs(p.gross_profit))
    section("Indirect income", p.indirect_income)
    section("Indirect expenses", p.indirect_expenses, "Less: ")
    sh.heading("Net profit", sheets.rs(p.net_profit))
    return _xlsx(sh, "profit-loss", end_d, v, db, now)


@router.get("/balance-sheet.xlsx")
def balance_sheet_xlsx(upto: str = "", v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                       now: datetime = Depends(get_now)):
    _need_on(v)
    day = _day(upto, _today(now))
    bs = reports.balance_sheet(db, v.business, day)
    sh = sheets.Sheet("Balance sheet", _name(v), sheets.period(None, day))
    sh.heading("Capital", "Rs")
    for x in bs.capital:
        sh.row(x.name, sheets.rs(x.amount))
    sh.row("Profit since the books started", sheets.rs(bs.profit))
    sh.heading("Liabilities")
    for x in bs.liabilities:
        sh.row(x.name, sheets.rs(x.amount))
    sh.heading("Total", sheets.rs(bs.total_liabilities))
    sh.blank()
    sh.heading("Assets", "Rs")
    for x in bs.assets:
        sh.row(x.name, sheets.rs(x.amount))
    sh.row("Closing stock", sheets.rs(bs.closing_stock))
    sh.heading("Total", sheets.rs(bs.total_assets))
    return _xlsx(sh, "balance-sheet", day, v, db, now)


@router.get("/trial.xlsx")
def trial_xlsx(v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
               now: datetime = Depends(get_now)):
    _need_on(v)
    tb = books.trial_balance(db, v.business)
    day = _today(now)
    sh = sheets.Sheet("Trial balance", _name(v), sheets.period(None, day))
    sh.heading("Ledger", "Group", "Debit (Rs)", "Credit (Rs)")
    for r in tb.rows:
        sh.row(r.account.name, books.GROUPS.get(r.account.group, (r.account.group,))[0],
               sheets.rs(r.debit) if r.debit else None, sheets.rs(r.credit) if r.credit else None)
    sh.heading("Total", "", sheets.rs(tb.debit), sheets.rs(tb.credit))
    return _xlsx(sh, "trial-balance", day, v, db, now)


@router.get("/daybook.xlsx")
def daybook_xlsx(start: str = "", end: str = "", v: Viewer = Depends(owner_viewer),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """Every voucher between the dates (the page shows the latest 100), one row per ledger line."""
    _need_on(v)
    start_d, end_d = _pnl_dates(v, start, end, now)
    names = {a.id: a.name for a in db.scalars(select(Account).where(Account.business_id == v.business.id))}
    vs = list(db.scalars(select(Voucher).where(Voucher.business_id == v.business.id, Voucher.on >= start_d,
                                               Voucher.on <= end_d).order_by(Voucher.on, Voucher.id)))
    cancelled = set(db.scalars(select(Voucher.reverses_id).where(Voucher.business_id == v.business.id,
                                                                 Voucher.reverses_id.is_not(None))))
    sh = sheets.Sheet("Day book", _name(v), sheets.period(start_d, end_d))
    sh.heading("Date", "Number", "Type", "Narration", "Ledger", "Debit (Rs)", "Credit (Rs)", "Status")
    for x in vs:
        status = "cancelled" if x.id in cancelled else ("cancels another" if x.reverses_id else "")
        for ln in books.lines_of(db, x):
            sh.row(x.on.strftime("%d-%m-%Y"), x.number, books.VTYPES.get(x.vtype, ("", x.vtype))[1],
                   x.narration or "", names.get(ln.account_id, ""),
                   sheets.rs(ln.amount_paise) if ln.amount_paise > 0 else None,
                   sheets.rs(-ln.amount_paise) if ln.amount_paise < 0 else None, status)
    return _xlsx(sh, "day-book", end_d, v, db, now)


@router.get("/cashbook.xlsx")
def cashbook_xlsx(acc: str = "cash", start: str = "", end: str = "", v: Viewer = Depends(owner_viewer),
                  db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    acc = "bank" if acc == "bank" else "cash"
    start_d, end_d = _cash_dates(start, end, now)
    opening, rows = reports.money_book(db, v.business, acc, start_d, end_d)
    sh = sheets.Sheet("Cash book" if acc == "cash" else "Bank book", _name(v), sheets.period(start_d, end_d))
    sh.heading("Date", "Number", "Narration", "Money in (Rs)", "Money out (Rs)", "Balance (Rs)")
    sh.row("", "", "Opening balance", None, None, sheets.rs(opening))
    for r in rows:
        sh.row(r.on.strftime("%d-%m-%Y"), r.number, r.narration, sheets.rs(r.amount) if r.amount > 0 else None,
               sheets.rs(-r.amount) if r.amount < 0 else None, sheets.rs(r.running))
    sh.heading("", "", "Closing balance", None, None, sheets.rs(rows[-1].running if rows else opening))
    return _xlsx(sh, f"{acc}-book", end_d, v, db, now)


@router.get("/pnl")
def pnl(request: Request, start: str = "", end: str = "", v: Viewer = Depends(owner_viewer),
        db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    start_d, end_d = _pnl_dates(v, start, end, now)
    unposted = 0
    if not books.has_opening(db, v.business, books.system(db, v.business, "stock")):
        unposted = stock.opening_value(db, v.business)
    return render(request, "books_pnl.html", v, tab="more", p=reports.pnl(db, v.business, start_d, end_d),
                  unposted=unposted)


@router.get("/balance-sheet")
def balance_sheet(request: Request, upto: str = "", v: Viewer = Depends(owner_viewer),
                  db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    return render(request, "books_bs.html", v, tab="more",
                  bs=reports.balance_sheet(db, v.business, _day(upto, _today(now))))


@router.get("/cashbook")
def cashbook(request: Request, acc: str = "cash", start: str = "", end: str = "", v: Viewer = Depends(owner_viewer),
             db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    acc = "bank" if acc == "bank" else "cash"
    start_d, end_d = _cash_dates(start, end, now)
    opening, rows = reports.money_book(db, v.business, acc, start_d, end_d)
    return render(request, "books_cashbook.html", v, tab="more", acc=acc, start=start_d, end=end_d,
                  opening=opening, rows=rows, closing=rows[-1].running if rows else opening)


@router.get("/voucher/new")
def voucher_form(request: Request, vtype: str = "journal", v: Viewer = Depends(owner_viewer),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    vtype = vtype if vtype in MANUAL_TYPES else "journal"
    return render(request, "books_voucher.html", v, tab="more", vtype=vtype, types=MANUAL_TYPES,
                  labels={k: books.VTYPES[k][1] for k in MANUAL_TYPES}, accounts=_manual_accounts(db, v),
                  rows=range(FORM_ROWS), today=to_ist(now).date().isoformat())


@router.post("/voucher")
async def voucher_save(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                       now: datetime = Depends(get_now)):
    _need_on(v)
    form = await request.form()
    vtype = str(form.get("vtype", ""))
    back_to = f"/app/books/voucher/new?vtype={vtype if vtype in MANUAL_TYPES else 'journal'}"
    if vtype not in MANUAL_TYPES:
        raise fail(back_to, v.t("books_err"))
    allowed = {a.id: a for a in _manual_accounts(db, v)}
    lines: list[tuple[Account | int, int]] = []
    for i in range(FORM_ROWS):
        acc_raw, dr_raw, cr_raw = (str(form.get(f"{k}{i}", "")).strip() for k in ("acc", "dr", "cr"))
        if not (dr_raw or cr_raw):
            continue
        acc = allowed.get(int(acc_raw)) if acc_raw.isdigit() else None
        dr = parse_amount(dr_raw) if dr_raw else 0
        cr = parse_amount(cr_raw) if cr_raw else 0
        if acc is None or dr is None or cr is None or (dr and cr):
            raise fail(back_to, v.t("books_err_row", n=i + 1))
        lines.append((acc, dr - cr))
    try:
        day = date.fromisoformat(str(form.get("on", "")))
    except ValueError:
        day = to_ist(now).date()
    if day > to_ist(now).date() or (v.business.books_from and day < v.business.books_from):
        raise fail(back_to, v.t("books_err_date"))
    try:
        vch = books.post(db, v.business, vtype, lines, now, str(form.get("narration", "")).strip()[:200] or None,
                         v.actor, on=day)
    except BooksError as e:
        raise fail(back_to, _err(v, e)) from None
    audit(db, v, "voucher", vch.number, now)
    db.commit()
    raise back("/app/books/daybook", v.t("voucher_saved", no=vch.number))


@router.post("/voucher/{voucher_id:int}/cancel")
def voucher_cancel(voucher_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    _need_on(v)
    try:
        vch = books.get_voucher(db, v.business, voucher_id)
        if vch.bill_id or vch.ledger_entry_id or vch.vtype == "opening":
            raise BooksError("linked")  # bills/credit-book rows are undone where they were made
        if _purchase_vouchers(db, v, [vch.id]):
            raise BooksError("purchase")  # else the stock and the purchase bill would stay as if it still stood
        r = books.cancel(db, v.business, vch, v.actor, now)
    except BooksError as e:
        msg = {"linked": v.t("books_err_linked"), "purchase": v.t("books_err_purchase")}.get(e.code) or _err(v, e)
        raise fail("/app/books/daybook", msg) from None
    audit(db, v, "voucher_cancel", vch.number, now)
    db.commit()
    raise back("/app/books/daybook", v.t("voucher_cancelled", no=vch.number, rev=r.number))


# ---------------- opening balances ----------------

@router.get("/opening")
def opening_form(request: Request, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    return _opening(request, v, db)


def _opening(request, v, db, **kw):
    from app.engines import stock

    if not books.is_on(v.business):
        return render(request, "books_off.html", v, tab="more")
    done = {k: books.has_opening(db, v.business, books.system(db, v.business, k)) for k in ("cash", "bank", "stock")}
    return render(request, "books_opening.html", v, tab="more", done=done,
                  stock_value=stock.opening_value(db, v.business), **kw)


@router.post("/opening")
async def opening_save(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                       now: datetime = Depends(get_now)):
    from app.engines import purchases, stock

    form = await request.form()

    def amount(key: str) -> int | None:
        raw = str(form.get(key, "")).strip()
        if not raw:
            return 0
        neg = raw.startswith("-")
        paise = parse_amount(raw.lstrip("-"))
        return None if paise is None else (-paise if neg else paise)

    cash, bank = amount("cash"), amount("bank")
    if cash is None or bank is None:
        return _opening(request, v, db, error=v.t("bad_amount"))
    sv = stock.opening_value(db, v.business) if form.get("stock") else 0
    try:
        books.post_opening(db, v.business, cash, bank, sv, v.actor, now)
        for i in range(5):
            name = str(form.get(f"s_name{i}", "")).strip()
            if not name:
                continue
            due = amount(f"s_amt{i}")
            if not due or due < 0:
                raise purchases.PurchaseError("bad_amount")
            purchases.opening_due(db, v.business, name, str(form.get(f"s_gstin{i}", "")), due, v.actor, now)
    except (BooksError, purchases.PurchaseError) as e:
        db.rollback()
        key = {"opening_done": "opening_done", "bad_gstin": "bad_gstin"}.get(e.code, "bad_amount")
        return _opening(request, v, db, error=v.t(key))
    audit(db, v, "opening_balances", "", now)
    db.commit()
    raise back("/app/books/opening", v.t("saved"))


# ---------------- year-end closing (engines/yearend.py) ----------------

def _year_of(v: Viewer, db: Session, fy: str, today: date) -> str:
    from app.engines import yearend

    choices = yearend.years(db, v.business, today)
    if fy in choices:
        return fy
    want = yearend.to_close(db, v.business)
    if want in choices and yearend.bounds(want)[1] < today:
        return want  # the year waiting to be closed first
    return choices[0]


@router.get("/year-end")
def year_end(request: Request, fy: str = "", v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
             now: datetime = Depends(get_now)):
    from app.engines import yearend

    _need_on(v)
    today = _today(now)
    fy = _year_of(v, db, fy, today)
    start, end = yearend.bounds(fy)
    closed = yearend.is_closed(v.business, fy)
    yc = yearend.last_close(db, v.business, fy) if closed else None
    s = yearend.Summary.from_dict(yc.summary) if yc is not None else yearend.summary(db, v.business, fy,
                                                                                   upto=min(end, today))
    return render(request, "books_yearend.html", v, tab="more", fy=fy, s=s, years=yearend.years(db, v.business, today),
                  closed=closed, yc=yc, over=end < today, year_end=end, to_close=yearend.to_close(db, v.business),
                  last_closed=v.business.books_closed_upto == end, next_fy=yearend.next_fy(fy), to_ist=to_ist)


@router.post("/year-end/close")
def year_end_close(fy: str = Form(""), v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    from app.engines import yearend

    _need_on(v)
    try:
        yc = yearend.close(db, v.business, fy, v.actor, now)
    except yearend.YearError as e:
        db.rollback()
        raise fail(f"/app/books/year-end?fy={fy[:7]}", v.t(f"ye_err_{e.code}", what=e.detail)) from None
    s = yc.summary
    audit(db, v, "year_closed", f"{fy}: sales {s['sales']}, net profit {s['net_profit']}, "
                                f"closing stock {s['closing_stock']}", now)
    db.commit()
    raise back(f"/app/books/year-end?fy={fy}", v.t("ye_closed_msg", fy=fy, next=yearend.next_fy(fy)))


@router.post("/year-end/reopen")
def year_end_reopen(fy: str = Form(""), reason: str = Form(""), v: Viewer = Depends(owner_post),
                    db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    from app.engines import yearend

    _need_on(v)
    reason = reason.strip()[:200]
    if not reason:
        raise fail(f"/app/books/year-end?fy={fy[:7]}", v.t("ye_reason_needed"))
    try:
        yearend.reopen(db, v.business, fy, v.actor, now)
    except yearend.YearError as e:
        db.rollback()
        raise fail(f"/app/books/year-end?fy={fy[:7]}", v.t(f"ye_err_{e.code}", what=e.detail)) from None
    audit(db, v, "year_reopened", f"{fy}: {reason}", now)
    db.commit()
    raise back(f"/app/books/year-end?fy={fy}", v.t("ye_reopened_msg", fy=fy), "info")


@router.get("/year-end.xlsx")
def year_end_xlsx(fy: str = "", v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session),
                  now: datetime = Depends(get_now)):
    """The year's summary, then every item's closing stock on 31 March (qty, average cost, value)."""
    from app.engines import yearend

    _need_on(v)
    today = _today(now)
    fy = _year_of(v, db, fy, today)
    start, end = yearend.bounds(fy)
    upto = min(end, today)
    yc = yearend.last_close(db, v.business, fy) if yearend.is_closed(v.business, fy) else None
    s = yearend.Summary.from_dict(yc.summary) if yc is not None else yearend.summary(db, v.business, fy, upto=upto)
    sh = sheets.Sheet(f"Year end {fy}", _name(v), sheets.period(start, upto))
    sh.heading("", "Rs")
    for label, amount in (("Sales (net of returns, before GST)", s.sales), ("Purchases (net of returns)", s.purchases),
                          ("Opening stock", s.opening_stock), ("Closing stock", s.closing_stock),
                          ("Direct expenses", s.direct_expenses), ("Gross profit", s.gross_profit),
                          ("Other income", s.other_income), ("Indirect expenses", s.indirect_expenses),
                          ("Net profit", s.net_profit), ("GST collected on sales", s.gst_collected),
                          ("GST paid on purchases (claimed)", s.gst_paid_on_buying),
                          ("Stock written off (damaged, expired, lost, free, own use)", s.written_off)):
        sh.row(label, sheets.rs(amount))
    sh.blank()
    sh.heading(f"On {s.end.strftime('%d %b %Y')} (opening balances of {yearend.next_fy(fy)})", "Rs")
    for label, amount in (("Cash", s.cash), ("Bank", s.bank), ("Customers owe you", s.customers_owe),
                          ("You owe suppliers", s.owed_to_suppliers), ("Closing stock", s.closing_stock)):
        sh.row(label, sheets.rs(amount))
    sh.new_sheet("Closing stock")
    sh.heading("Item", "Unit", "Qty", "Average cost (Rs)", "Value (Rs)")
    for r in stock.summary(db, v.business, s.end):
        if r.qty:
            sh.row(r.item.name, r.item.unit or "", float(r.qty), sheets.rs(r.avg_paise), sheets.rs(r.value_paise))
    return _xlsx(sh, f"year-end-{fy}", s.end, v, db, now)
