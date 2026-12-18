"""Read files downloaded by hand from NSE: the Past Issues list and CM bhavcopies."""
from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from ..clock import IST

PAST_ISSUES_URL = "https://www.nseindia.com/market-data/all-upcoming-issues-ipo"
REPORTS_URL = "https://www.nseindia.com/all-reports"

_DATE_FORMATS = ("%d-%b-%Y", "%d-%b-%y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y")


def parse_nse_date(value: str | None) -> date | None:
    s = (value or "").strip()
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_price(value: str | None) -> float | None:
    """One price such as '123', 'Rs.123.50' or '₹ 1,234'. A range or text gives None."""
    s = re.sub(r"(?i)^\s*(rs\.?|inr|₹)\s*", "", value or "").replace(",", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def _norm(header: str) -> str:
    return re.sub(r"\s+", " ", header.replace("\ufeff", "").strip().strip('"')).upper()


@dataclass(frozen=True)
class OfficialIssue:
    company: str
    symbol: str
    security_type: str
    issue_description: str
    issue_price: float | None  # None when NSE's field isn't a single price
    issue_price_raw: str
    listing_date: date | None
    issue_start: date | None
    issue_end: date | None
    source_file: str
    line: int


_PAST_ISSUE_COLUMNS = {
    "company": "COMPANY NAME",
    "description": "ISSUE DESCRIPTION",
    "security_type": "SECURITY TYPE",
    "issue_price": "ISSUE PRICE",
    "symbol": "SYMBOL",
    "issue_start": "ISSUE START DATE",
    "issue_end": "ISSUE END DATE",
    "listing_date": "DATE OF LISTING",
}


def find_past_issues(raw_dir: Path) -> Path | None:
    """NSE's Past Issues CSV in raw_dir: NSE's own name (IPO-PastIssue-*.csv) or nse_past_issues.csv."""
    candidates = sorted(Path(raw_dir).glob("IPO-PastIssue-*.csv"))
    named = Path(raw_dir) / "nse_past_issues.csv"
    if named.exists():
        candidates.append(named)
    if len(candidates) > 1:
        raise ValueError(
            f"{len(candidates)} Past Issues files in {raw_dir}: "
            f"{[c.name for c in candidates]}; keep exactly one"
        )
    return candidates[0] if candidates else None


def read_past_issues(path: Path) -> list[OfficialIssue]:
    """Parse NSE's Past Issues CSV (Past Issues tab, 'Download (.csv)')."""
    path = Path(path)
    file_time = datetime.fromtimestamp(path.stat().st_mtime, IST)
    source_label = f"{path.name} (file time {file_time:%Y-%m-%d %H:%M} IST)"
    rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
    if not rows:
        raise ValueError(f"{path.name}: empty file")
    header = [_norm(h) for h in rows[0]]
    missing = [col for col in _PAST_ISSUE_COLUMNS.values() if col not in header]
    if missing:
        raise ValueError(f"{path.name}: missing column(s) {missing}; found {header}")
    idx = {key: header.index(col) for key, col in _PAST_ISSUE_COLUMNS.items()}

    issues = []
    for line, row in enumerate(rows[1:], start=2):
        if not any(cell.strip() for cell in row):
            continue

        def cell(key: str) -> str:
            i = idx[key]
            return row[i].strip() if i < len(row) else ""

        issues.append(
            OfficialIssue(
                company=cell("company"),
                symbol=cell("symbol").upper(),
                security_type=cell("security_type"),
                issue_description=cell("description"),
                issue_price=parse_price(cell("issue_price")),
                issue_price_raw=cell("issue_price"),
                listing_date=parse_nse_date(cell("listing_date")),
                issue_start=parse_nse_date(cell("issue_start")),
                issue_end=parse_nse_date(cell("issue_end")),
                source_file=source_label,
                line=line,
            )
        )
    return issues


@dataclass(frozen=True)
class DailyOpen:
    trade_date: date
    symbol: str
    series: str
    open: float
    source_file: str


_BHAVCOPY_LAYOUTS = (
    # UDiFF, NSE's CM bhavcopy format since July 2024.
    {"date": "TRADDT", "symbol": "TCKRSYMB", "series": "SCTYSRS", "open": "OPNPRIC"},
    # The older CM bhavcopy layout.
    {"date": "TIMESTAMP", "symbol": "SYMBOL", "series": "SERIES", "open": "OPEN"},
)


def _csv_texts(path: Path) -> list[tuple[str, str]]:
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            return [
                (f"{path.name}:{member}", zf.read(member).decode("utf-8-sig"))
                for member in zf.namelist()
                if member.lower().endswith(".csv")
            ]
    return [(path.name, path.read_text(encoding="utf-8-sig"))]


def read_bhavcopy(path: Path) -> list[DailyOpen]:
    """Every (trade date, symbol, series, open) row in one NSE CM bhavcopy (.csv or .zip)."""
    out: list[DailyOpen] = []
    for name, text in _csv_texts(Path(path)):
        rows = list(csv.reader(io.StringIO(text)))
        if not rows:
            continue
        header = [_norm(h) for h in rows[0]]
        layout = next(
            (lay for lay in _BHAVCOPY_LAYOUTS if all(c in header for c in lay.values())), None
        )
        if layout is None:
            raise ValueError(f"{name}: not a recognised NSE CM bhavcopy; columns {header[:12]}")
        idx = {key: header.index(col) for key, col in layout.items()}
        width = max(idx.values())
        for row in rows[1:]:
            if len(row) <= width:
                continue
            trade_date = parse_nse_date(row[idx["date"]])
            price = parse_price(row[idx["open"]])
            if trade_date is None or price is None:
                continue
            out.append(
                DailyOpen(
                    trade_date=trade_date,
                    symbol=row[idx["symbol"]].strip().upper(),
                    series=row[idx["series"]].strip().upper(),
                    open=price,
                    source_file=name,
                )
            )
    return out
