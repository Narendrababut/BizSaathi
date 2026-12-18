"""Past bills inside the bill screens (founder 2026-12-18: "View previous purchase bills should be inside purchase
bill, proper filters to filter and identify the correct bill"; the same for sales). Pure helpers shared by the Sales
bill and Purchase bill screens: which days a period covers, amount bounds, item words, sort order."""

from dataclasses import dataclass
from datetime import date, timedelta

from app.money import parse_amount

# quick periods, in the order the select shows them (the last 12 months follow as "YYYY-MM")
PERIODS = ("today", "yesterday", "week", "month", "last_month", "fy", "last_fy", "all")
SORTS = ("new", "old", "big", "small")
ALL_FROM = date(2000, 1, 1)


@dataclass
class Period:
    key: str  # one of PERIODS, "YYYY-MM" or "custom"
    start: date  # first day shown
    end: date  # last day shown (inclusive)


def _fy_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


def _month(raw: str) -> date | None:
    try:
        return date(int(raw[:4]), int(raw[5:7]), 1) if len(raw) == 7 and raw[4] == "-" else None
    except ValueError:
        return None


def _day(raw: str) -> date | None:
    try:
        return date.fromisoformat((raw or "").strip()[:10])
    except ValueError:
        return None


def _month_end(first: date) -> date:
    return (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)


def months(today: date, n: int = 12) -> list[date]:
    out, m = [], today.replace(day=1)
    for _ in range(n):
        out.append(m)
        m = (m - timedelta(days=1)).replace(day=1)
    return out


def period(today: date, key: str = "", frm: str = "", to: str = "", month: str = "") -> Period:
    """From / To dates typed win; then a quick period or a month ("2026-11", also the old ?month= links);
    anything unknown = this month."""
    a, b = _day(frm), _day(to)
    if a or b:
        a, b = a or ALL_FROM, b or today
        if a > b:
            a, b = b, a
        return Period("custom", a, b)
    key = (key or month or "").strip()
    if (m := _month(key)) is not None:
        return Period(key, m, _month_end(m))
    first = today.replace(day=1)
    if key == "today":
        return Period(key, today, today)
    if key == "yesterday":
        y = today - timedelta(days=1)
        return Period(key, y, y)
    if key == "week":  # Monday to today
        return Period(key, today - timedelta(days=today.weekday()), today)
    if key == "last_month":
        lm = (first - timedelta(days=1)).replace(day=1)
        return Period(key, lm, _month_end(lm))
    if key == "fy":
        return Period(key, _fy_start(today), today)
    if key == "last_fy":
        s = _fy_start(today)
        return Period(key, s.replace(year=s.year - 1), s - timedelta(days=1))
    if key == "all":
        return Period(key, ALL_FROM, today)
    return Period("month", first, _month_end(first))


def amount(raw: str) -> int | None:
    """'500', '1,250', '2k' -> paise; blank or nonsense -> no bound."""
    return parse_amount(raw) if (raw or "").strip() else None


def words(raw: str) -> list[str]:
    return [w for w in (raw or "").lower().replace(",", " ").split() if w][:6]


def has_item(lines: list | None, ws: list[str]) -> bool:
    """A line whose name (or the supplier's code / HSN) holds every typed word, in any order."""
    if not ws:
        return True
    for ln in lines or []:
        text = " ".join(str(ln.get(k) or "") for k in ("name", "code", "hsn")).lower()
        if all(w in text for w in ws):
            return True
    return False


def in_amount(paise: int, lo: int | None, hi: int | None) -> bool:
    return (lo is None or paise >= lo) and (hi is None or paise <= hi)


def sort_key(sort: str):
    return sort if sort in SORTS else "new"


def filters_on(lo, hi, item: str, sort: str, custom: bool) -> int:
    """How many of the folded "More filters" are in use (shown on its summary)."""
    return sum(1 for x in (lo is not None, hi is not None, bool(item), sort != "new", custom) if x)
