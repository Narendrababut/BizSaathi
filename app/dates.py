"""Parse when-phrases ("tomorrow 10am", "on 15 dec", "in 3 days", "kal shaam") in India time."""

import re
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_TIME = time(10, 0)
QUIET_START, QUIET_END = 21, 9  # never message customers 9 pm – 9 am

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
WEEKDAYS = {d: i for i, d in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday",
                                        "saturday", "sunday"])}
WEEKDAYS.update({d[:3]: i for d, i in list(WEEKDAYS.items())})
PARTS_OF_DAY = {"morning": time(10), "subah": time(10), "afternoon": time(14), "dopahar": time(14),
                "evening": time(18), "shaam": time(18), "sham": time(18), "night": time(20), "raat": time(20),
                "tonight": time(20)}

_TIME = re.compile(r"(?:\s+|^)(?:at\s+)?(?P<h>\d{1,2})(?::(?P<m>\d{2}))?\s*(?P<ap>am|pm)?$")
_PART = re.compile(r"(?:\s+|^)(?P<p>" + "|".join(PARTS_OF_DAY) + r")$")


def to_ist(dt: datetime) -> datetime:
    return dt.astimezone(IST)


def ist_today(now: datetime) -> date:
    return to_ist(now).date()


def _month(word: str) -> int | None:
    return MONTHS.get(word[:3]) if len(word) >= 3 else None


def _parse_date(s: str, today: date) -> date | None:
    s = s.strip()
    if s in ("", "today", "aaj"):
        return today if s else None
    if s in ("tomorrow", "kal", "tmrw", "tmr"):
        return today + timedelta(days=1)
    if s in ("day after tomorrow", "parso", "parson"):
        return today + timedelta(days=2)
    if m := re.fullmatch(r"in\s+(\d{1,3})\s+(day|days|din|week|weeks|hafte)", s):
        n = int(m.group(1))
        return today + timedelta(days=n * (7 if m.group(2).startswith(("week", "haft")) else 1))
    if m := re.fullmatch(r"(?:next\s+)?([a-z]+)", s):
        if m.group(1) in WEEKDAYS:
            ahead = (WEEKDAYS[m.group(1)] - today.weekday()) % 7 or 7
            return today + timedelta(days=ahead)
    day = month = year = None
    if m := re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?\s+([a-z]+)(?:\s+(\d{4}))?", s):
        day, month, year = int(m.group(1)), _month(m.group(2)), m.group(3)
    elif m := re.fullmatch(r"([a-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?(?:\s+(\d{4}))?", s):
        day, month, year = int(m.group(2)), _month(m.group(1)), m.group(3)
    elif m := re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})(?:[/\-.](\d{2,4}))?", s):
        day, month, year = int(m.group(1)), int(m.group(2)), m.group(3)
    if not (day and month):
        return None
    y = int(year) if year else today.year
    if year and y < 100:
        y += 2000
    try:
        d = date(y, month, day)
    except ValueError:
        return None
    if not year and d < today:
        d = date(y + 1, month, day)
    return d


def _split_time(s: str) -> tuple[str, time | None]:
    if m := _PART.search(s):
        return s[: m.start()].strip(), PARTS_OF_DAY[m.group("p")]
    if m := _TIME.search(s):
        h, mi, ap = int(m.group("h")), int(m.group("m") or 0), m.group("ap")
        rest = s[: m.start()].strip()
        # A bare number with no am/pm or minutes is ambiguous ("15") unless it follows a date word.
        if not ap and m.group("m") is None and not rest:
            return s, None
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
        elif not ap and m.group("m") is None and 1 <= h <= 7:
            h += 12  # "kal 5" -> 5 pm; shops rarely mean 5 am
        if h > 23 or mi > 59:
            return s, None
        return rest, time(h, mi)
    return s, None


def parse_when(text: str, now: datetime) -> datetime | None:
    """Whole text must be a when-phrase. Returns aware UTC, or None."""
    s = re.sub(r"\s+", " ", text.lower().strip().rstrip(".!"))
    s = re.sub(r"^(on|by|at)\s+", "", s)
    today = ist_today(now)
    if m := re.fullmatch(r"in\s+(\d{1,3})\s+(hour|hours|hr|hrs|ghante|minute|minutes|min|mins)", s):
        n = int(m.group(1))
        return now + (timedelta(hours=n) if m.group(2).startswith(("h", "g")) else timedelta(minutes=n))
    if s == "tonight":
        date_part, t = "today", time(20)
    else:
        date_part, t = _split_time(s)
        date_part = re.sub(r"^(on|by)\s+", "", date_part).strip()
    d = _parse_date(date_part, today) if date_part else (today if t else None)
    if d is None and t is not None:  # "dec 15": the trailing number was a day, not an hour
        date_part, t = s, None
        d = _parse_date(s, today)
    if d is None:
        return None
    result = datetime.combine(d, t or DEFAULT_TIME, IST).astimezone(UTC)
    if result <= now:
        if d == today and t is None:
            return now + timedelta(minutes=5)
        if d == today and not date_part:  # "5pm" already passed today -> tomorrow
            return result + timedelta(days=1)
        return None
    return result


def split_trailing_when(text: str, now: datetime) -> tuple[str, datetime | None]:
    """'Ramesh tomorrow 10am' -> ('Ramesh', <dt>). Takes the longest tail that is a when-phrase."""
    words = text.split()
    for i in range(1, len(words)):
        when = parse_when(" ".join(words[i:]), now)
        if when:
            return " ".join(words[:i]), when
    return text, None


def split_leading_when(text: str, now: datetime) -> tuple[datetime | None, str]:
    """'tomorrow 10am call supplier' -> (<dt>, 'call supplier'). Takes the longest head."""
    words = text.split()
    for i in range(len(words) - 1, 0, -1):
        when = parse_when(" ".join(words[:i]), now)
        if when:
            rest = re.sub(r"^(to|ki|ke)\s+", "", " ".join(words[i:]))
            return when, rest
    return None, text


def quiet_adjust(when: datetime) -> datetime:
    """Move a customer-facing send out of quiet hours to 9:00 IST."""
    local = to_ist(when)
    if local.hour >= QUIET_START:
        local = datetime.combine(local.date() + timedelta(days=1), time(QUIET_END), IST)
    elif local.hour < QUIET_END:
        local = datetime.combine(local.date(), time(QUIET_END), IST)
    return local.astimezone(UTC)


def fmt_when(dt: datetime) -> str:
    local = to_ist(dt)
    return local.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


def fmt_date(dt: datetime | date) -> str:
    d = to_ist(dt).date() if isinstance(dt, datetime) else dt
    return d.strftime("%d %b").lstrip("0")
