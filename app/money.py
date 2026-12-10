"""All money math lives here. Amounts are integer paise. AI agents never compute amounts."""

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


def gst_on(paise: int, rate_percent: int) -> int:
    """GST amount in paise for a taxable value, rounded half-up to the paisa."""
    return int((Decimal(paise) * rate_percent / 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
