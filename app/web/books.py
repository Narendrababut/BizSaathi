"""Books (owner only): switch accounting on, chart of accounts, ledgers, day book, trial balance, manual vouchers.
All maths and checks live in engines/books.py; these handlers only parse forms and show results.

Manual vouchers cannot touch customer/supplier ledgers: customer credit and payments go through the customer page
(credit book), which posts the matching voucher, so the credit book and the party ledgers never disagree."""

from collections import defaultdict
from datetime import date, datetime

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.db import get_session
from app.engines import books, reports, stock
from app.engines.books import BooksError
from app.models import Account, Voucher
from app.money import parse_amount
from app.web.deps import Viewer, audit, back, get_now, owner_viewer, render
from app.web.pages import owner_post

router = APIRouter(prefix="/app/books", tags=["web-books"])

MANUAL_TYPES = ("receipt", "payment", "contra", "journal")
FORM_ROWS = 6
ERRORS = {"unbalanced": "books_err_unbalanced", "too_few_lines": "books_err_lines", "zero_line": "books_err_lines",
          "name_taken": "books_err_name_taken", "name_needed": "books_err_name", "bad_group": "books_err_name"}


def _err(v: Viewer, e: BooksError) -> str:
    return v.t(ERRORS.get(e.code, "books_err"))


def _need_on(v: Viewer) -> None:
    if not books.is_on(v.business):
        raise back("/app/books", v.t("books_off"))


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


@router.post("/enable")
def enable(v: Viewer = Depends(owner_post), db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    try:
        books.enable(db, v.business, v.actor, now)
    except BooksError:
        raise back("/app/books") from None
    audit(db, v, "books_on", "", now)
    db.commit()
    raise back("/app/books", v.t("books_started"))


@router.post("/accounts")
def add_account(name: str = Form(""), group: str = Form(""), v: Viewer = Depends(owner_post),
                db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    try:
        acc = books.create_account(db, v.business, name, group)
    except BooksError as e:
        raise back("/app/books", _err(v, e)) from None
    audit(db, v, "account_add", f"{acc.name} ({acc.group})", now)
    db.commit()
    raise back("/app/books", v.t("saved"))


@router.get("/accounts/{account_id:int}")
def ledger(request: Request, account_id: int, v: Viewer = Depends(owner_viewer), db: Session = Depends(get_session)):
    _need_on(v)
    try:
        acc = books.get_account(db, v.business, account_id)
    except BooksError:
        raise back("/app/books", v.t("not_found")) from None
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


@router.get("/pnl")
def pnl(request: Request, start: str = "", end: str = "", v: Viewer = Depends(owner_viewer),
        db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    _need_on(v)
    today = _today(now)
    end_d = _day(end, today)
    start_d = min(_day(start, max(_fy_start(end_d), v.business.books_from)), end_d)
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
    today = _today(now)
    end_d = _day(end, today)
    start_d = min(_day(start, end_d.replace(day=1)), end_d)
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
        raise back(back_to, v.t("books_err"))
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
            raise back(back_to, v.t("books_err_row", n=i + 1))
        lines.append((acc, dr - cr))
    try:
        day = date.fromisoformat(str(form.get("on", "")))
    except ValueError:
        day = to_ist(now).date()
    if day > to_ist(now).date() or (v.business.books_from and day < v.business.books_from):
        raise back(back_to, v.t("books_err_date"))
    try:
        vch = books.post(db, v.business, vtype, lines, now, str(form.get("narration", "")).strip()[:200] or None,
                         v.actor, on=day)
    except BooksError as e:
        raise back(back_to, _err(v, e)) from None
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
        raise back("/app/books/daybook", msg) from None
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
