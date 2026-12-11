"""Festival calendar for automatic offer drafts (7 days before). Names are in strings.py (fest_<key>).
langs = owner languages that celebrate it (None = everyone). Dates checked 2026-12-11 against public 2027 calendars;
lunar dates (Eid, Holi, Diwali...) can move by a day: RECHECK AND EXTEND THIS LIST EVERY DECEMBER."""

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Festival:
    key: str
    day: date
    langs: tuple[str, ...] | None = None

    @property
    def tag(self) -> str:
        return f"{self.key}:{self.day.year}"


FESTIVALS = [
    Festival("christmas", date(2026, 12, 25)),
    Festival("newyear", date(2027, 1, 1)),
    Festival("pongal", date(2027, 1, 15), ("ta",)),  # verify: Thai Pongal 14 or 15 Jan
    Festival("sankranti", date(2027, 1, 15), ("hi", "te", "en")),  # verify: Makar Sankranti 14 or 15 Jan
    Festival("republic", date(2027, 1, 26)),
    Festival("eid", date(2027, 3, 10)),  # Eid al-Fitr, depends on moon sighting
    Festival("holi", date(2027, 3, 22), ("hi", "en")),
    Festival("ugadi", date(2027, 4, 7), ("te", "ta")),  # Ugadi (te) / Tamil New Year is 14 Apr: kept simple
    Festival("independence", date(2027, 8, 15)),
    Festival("rakhi", date(2027, 8, 17), ("hi", "en")),
    Festival("ganesh", date(2027, 9, 4), ("hi", "te", "en")),
    Festival("dussehra", date(2027, 10, 9)),
    Festival("diwali", date(2027, 10, 29)),
    Festival("christmas", date(2027, 12, 25)),
]
LEAD_DAYS = 7


def upcoming(today: date, lang: str) -> list[Festival]:
    """Festivals 1-7 days away that this owner's language group celebrates."""
    return [f for f in FESTIVALS if timedelta(days=1) <= f.day - today <= timedelta(days=LEAD_DAYS)
            and (f.langs is None or lang in f.langs)]
