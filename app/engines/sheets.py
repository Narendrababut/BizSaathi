"""Excel downloads of the owner's reports (stock, P&L, balance sheet, trial balance, day book, cash/bank book,
supplier dues, customer dues, items). Read-only: every figure comes from the same engine function the page shows,
so the file and the screen never disagree. Money is written in rupees (2 decimals) from integer paise."""

from __future__ import annotations

import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Font

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def rs(paise: int | None) -> float:
    return round((paise or 0) / 100, 2)


def _safe(value):
    """No spreadsheet formulas from names typed by people (a customer called "=HYPERLINK(...)")."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


class Sheet:
    def __init__(self, title: str, business: str, period: str):
        self.wb = Workbook()
        self.ws = self.wb.active
        self.ws.title = title[:31]
        self.ws.append([_safe(business)])
        self.ws["A1"].font = Font(bold=True)
        self.ws.append([title, period])
        self.ws.append(["Prepared by BizSaathi from your records. Amounts in Rs."])
        self.ws.append([])

    def heading(self, *cells) -> None:
        self.ws.append([_safe(c) for c in cells])
        for c in self.ws[self.ws.max_row]:
            c.font = Font(bold=True)

    def row(self, *cells) -> None:
        self.ws.append([_safe(c) for c in cells])

    def blank(self) -> None:
        self.ws.append([])

    def new_sheet(self, title: str) -> None:
        self.ws = self.wb.create_sheet(title[:31])

    def bytes(self) -> bytes:
        for ws in self.wb.worksheets:
            ws.column_dimensions["A"].width = 38
        buf = io.BytesIO()
        self.wb.save(buf)
        return buf.getvalue()


def period(start: date | None, end: date) -> str:
    return f"{start:%d-%m-%Y} to {end:%d-%m-%Y}" if start else f"as on {end:%d-%m-%Y}"


def filename(kind: str, end: date) -> str:
    return f"bizsaathi-{kind}-{end.isoformat()}.xlsx"
