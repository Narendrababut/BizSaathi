"""/app/expenses (owner): quick expense entry + the month's expenses by category (engines/expenses.py). Each one is
a payment voucher, so the books, cash/bank book and P&L follow by themselves."""

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.dates import to_ist
from app.db import get_session
from app.engines import books, expenses
from app.engines.expenses import ExpenseError
from app.money import format_inr, parse_amount
from app.web.deps import Viewer, audit, back, fail, get_now, owner_viewer, picked_ids, render
from app.web.pages import owner_post

router = APIRouter(prefix="/app", tags=["web-expenses"])

ERR = {"bad_cat": "ex_err_cat", "bad_amount": "bad_amount", "bad_via": "ex_err_via", "future": "ex_err_future",
       "too_old": "ex_err_old", "year_closed": "year_closed_date", "books_off": "books_off",
       "name_taken": "books_err_name_taken", "name_needed": "ex_err_new_name", "not_found": "not_found"}
FIELD = {"bad_cat": "cat", "bad_amount": "amount", "future": "day", "too_old": "day", "year_closed": "day",
         "name_taken": "new_cat", "name_needed": "new_cat"}


def _month(month: str, today: date) -> date:
    try:
        return date(int(month[:4]), int(month[5:7]), 1)
    except ValueError:
        return today.replace(day=1)


USED_DAYS = 90  # the categories used most in this many days come first on the form


def _label(v: Viewer, acc) -> str:
    k = expenses.choice_of(acc)
    return v.t("ex_cat_" + k) if k in expenses.CATS else acc.name


def _page(request: Request, v: Viewer, db: Session, now: datetime, month: str = "", cat: str = "", **kw):
    today = to_ist(now).date()
    first = _month(month, today)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    items = expenses.rows(db, v.business, first, last)
    cats = expenses.by_category(items)
    total = sum(n for _, n in cats)
    bars = [{"value": expenses.choice_of(a), "label": _label(v, a), "amount": n,
             "icon": expenses.ICONS.get(expenses.choice_of(a), expenses.OWN_ICON),
             "pct": round(n * 100 / total) if total else 0} for a, n in cats]
    cat = cat if any(b["value"] == cat for b in bars) else ""
    shown = [e for e in items if expenses.choice_of(e.account) == cat] if cat else items
    months, m = [], today.replace(day=1)
    for _ in range(12):
        months.append(m)
        m = (m - timedelta(days=1)).replace(day=1)
    used = expenses.most_used(expenses.rows(db, v.business, today - timedelta(days=USED_DAYS), today))
    tiles = [{"value": k, "label": v.t("ex_cat_" + k), "icon": expenses.ICONS[k]} for k in expenses.CATS]
    tiles += [{"value": f"a{a.id}", "label": a.name, "icon": expenses.OWN_ICON}
              for a in expenses.own_ledgers(db, v.business)]
    tiles.sort(key=lambda x: -used.get(x["value"], 0))  # stable: unused ones keep their usual order
    kw.setdefault("f", {})
    pick = kw["f"].get("cat") or (tiles[0]["value"] if used else "shop")
    return render(request, "expenses.html", v, tab="more", items=shown, bars=bars, total=total,
                  top=max((n for _, n in cats), default=0), month=first, months=months, today=today.isoformat(),
                  tiles=tiles, pick=pick, cat=cat,
                  icon_of=lambda a: expenses.ICONS.get(expenses.choice_of(a), expenses.OWN_ICON),
                  cat_label=next((b["label"] for b in bars if b["value"] == cat), ""), books_on=books.is_on(v.business),
                  **kw)


@router.get("/expenses")
def expense_page(request: Request, month: str = "", cat: str = "", v: Viewer = Depends(owner_viewer),
                 db: Session = Depends(get_session), now: datetime = Depends(get_now)):
    """cat = one category's expenses only (a tap on its bar)."""
    return _page(request, v, db, now, month, cat[:12])


@router.post("/expenses")
async def expense_add(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                      now: datetime = Depends(get_now)):
    form = await request.form()
    f = {k: str(form.get(k, "")).strip() for k in ("amount", "cat", "new_cat", "via", "day", "note")}

    def again(code: str):
        db.rollback()
        return _page(request, v, db, now, error=v.t(ERR.get(code, "ex_err_cat")), error_field=FIELD.get(code, ""),
                     f=f)

    amount = parse_amount(f["amount"]) if f["amount"] else None
    if amount is None:
        return again("bad_amount")
    try:
        day = date.fromisoformat(f["day"]) if f["day"] else to_ist(now).date()
    except ValueError:
        return again("future")
    try:
        cat = f["cat"]
        if cat == "new":
            acc = expenses.new_category(db, v.business, f["new_cat"])
        elif cat.startswith("a") and cat[1:].isdigit():
            acc = books.get_account(db, v.business, int(cat[1:]))
        else:
            acc = expenses.ledger(db, v.business, cat)
        vch = expenses.add(db, v.business, acc, amount, f["via"] or "cash", day, f["note"], v.actor, now)
    except ExpenseError as e:
        return again(e.code)
    except books.BooksError as e:
        return again("year_closed" if e.code == "year_closed" else "bad_cat")
    audit(db, v, "expense", f"{vch.number} {acc.name} {format_inr(amount)}", now)
    db.commit()
    raise back(f"/app/expenses?month={day.strftime('%Y-%m')}",
               v.t("ex_saved", what=format_inr(amount), cat=acc.name))


@router.post("/expenses/bulk")
async def expenses_bulk(request: Request, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                        now: datetime = Depends(get_now)):
    """Delete the ticked expenses (each one like its own 🗑: taken out of the books on its own date)."""
    from app.models import Voucher

    form = await request.form()
    month = str(form.get("month", ""))[:7]
    to = f"/app/expenses?month={month}" if len(month) == 7 and month[4] == "-" else "/app/expenses"
    if str(form.get("action", "")) != "delete":
        raise back(to)
    done, left = 0, 0
    for voucher_id in picked_ids(form):
        vch = db.get(Voucher, voucher_id)
        if vch is None or vch.business_id != v.business.id:
            continue
        try:
            expenses.cancel(db, v.business, vch, v.actor, now)  # checks come before anything is written
        except ExpenseError:
            left += 1  # e.g. in a closed year: stays as it was
            continue
        audit(db, v, "expense_deleted", vch.number, now)
        done += 1
    if not done:
        db.rollback()
        raise fail(to, v.t("sel_none") if not left else v.t("bk_skipped", n=0, k=left))
    db.commit()
    raise back(to, v.t("bk_skipped", n=done, k=left) if left else v.t("bk_ex_deleted", n=done))


@router.post("/expenses/{voucher_id:int}/delete")
def expense_delete(voucher_id: int, v: Viewer = Depends(owner_post), db: Session = Depends(get_session),
                   now: datetime = Depends(get_now)):
    from app.models import Voucher

    vch = db.get(Voucher, voucher_id)
    if vch is None or vch.business_id != v.business.id:
        raise fail("/app/expenses", v.t("not_found"))
    to = f"/app/expenses?month={vch.on.strftime('%Y-%m')}"
    try:
        expenses.cancel(db, v.business, vch, v.actor, now)
    except ExpenseError as e:
        db.rollback()
        raise fail(to, v.t(ERR.get(e.code, "not_found"))) from None
    audit(db, v, "expense_deleted", vch.number, now)
    db.commit()
    raise back(to, v.t("ex_deleted"))


