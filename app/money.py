"""All money math lives here. Amounts are integer paise. AI agents never compute amounts."""

import re
from decimal import ROUND_HALF_UP, Decimal


def rupees_to_paise(value: str | int | Decimal) -> int:
    """Parse a rupee amount ("1,250.50", 1250, Decimal) into integer paise."""
    if isinstance(value, str):
        value = value.replace(",", "").replace("₹", "").strip()
    paise = (Decimal(value) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return int(paise)


def format_inr(paise: int) -> str:
    """Format paise as Indian-grouped rupees, e.g. 12345678 -> '₹1,23,456.78'."""
    sign = "-" if paise < 0 else ""
    rupees, p = divmod(abs(paise), 100)
    s = str(rupees)
    if len(s) > 3:
        head, tail = s[:-3], s[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        s = ",".join(groups) + "," + tail
    return f"{sign}₹{s}" + (f".{p:02d}" if p else "")


_AMOUNT = re.compile(
    r"^(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*"
    r"(k|l|lakh|lakhs|lac|hazaa?r|hajaa?r|thousand|sau|hundred|हज़ार|हजार|सौ)?$", re.IGNORECASE
)
AMOUNT_PATTERN = (r"(?:₹|rs\.?\s*|inr\s*)?\d[\d,]*(?:\.\d{1,2})?"
                  r"(?:\s*(?:k|lakhs?|lac|l|hazaa?r|hajaa?r|thousand|sau|hundred|हज़ार|हजार|सौ)(?![\w\u0900-\u097F]))?")
MULTIPLIERS = {"": 1, "k": 1000, "l": 100000, "lakh": 100000, "lakhs": 100000, "lac": 100000, "hazar": 1000,
               "hazaar": 1000, "hajar": 1000, "hajaar": 1000, "thousand": 1000, "हज़ार": 1000, "हजार": 1000,
               "sau": 100, "hundred": 100, "सौ": 100}
MAX_AMOUNT_PAISE = 10_000_000_00  # ₹1 crore: anything above is almost surely a typo or a phone number


def parse_amount(text: str) -> int | None:
    """'500', '1,250.50', '₹2k', 'rs 1.5 lakh' -> paise. None if not a sensible amount."""
    m = _AMOUNT.match(text.strip())
    if not m:
        return None
    digits, unit = m.group(1).replace(",", ""), (m.group(2) or "").lower()
    if len(digits.split(".")[0]) >= 9:  # phone numbers etc.
        return None
    value = Decimal(digits) * MULTIPLIERS[unit]
    paise = rupees_to_paise(value)
    return paise if 0 < paise <= MAX_AMOUNT_PAISE else None


def line_total(qty: str | Decimal, price_paise: int) -> int:
    """Quantity (may be decimal, e.g. 1.5 kg) x unit price, rounded half-up to the paisa."""
    return int((Decimal(qty) * price_paise).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def gst_on(paise: int, rate_percent: int) -> int:
    """GST amount in paise for a taxable value, rounded half-up to the paisa."""
    return int((Decimal(paise) * rate_percent / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
