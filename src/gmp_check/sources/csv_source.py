"""CSV source adapter.

Accepts a single CSV with one row per IPO. All columns optional except
``name``, ``segment``, ``issue_price``.

Recognized columns (any subset):
    name, segment, exchange,
    issue_price, issue_price_low, issue_price_high,
    issue_size_cr, open_date, close_date, listing_date,
    gmp_rupees, gmp_low, gmp_high, gmp_captured_at, gmp_source_url,
    total_x, qib_x, nii_x, retail_x, subs_captured_at,
    listing_open, listing_close, listing_high, listing_low, listing_captured_at,
    source

Blanks are treated as NULL (per CLAUDE.md: never fabricate missing data).
Extra columns are ignored. Dates accept ``YYYY-MM-DD``, ``DD/MM/YYYY``,
``DD-MM-YYYY`` or ``DD MMM YYYY``.

``gmp_captured_at`` (IST) is required whenever ``gmp_rupees`` is given. A value
with a time is stored as exact; a date alone is stored with ``date`` precision.
"""
from __future__ import annotations

import csv
from datetime import date, datetime, time
from pathlib import Path

from .base import (
    FetchResult,
    GMPRecord,
    IPORecord,
    ListingRecord,
    SubscriptionRecord,
)

REQUIRED_COLUMNS = ("name", "segment", "issue_price")
VALID_SEGMENTS = {"Mainboard", "SME"}
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d %b %Y")
_DATETIME_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def _clean(value: str | None) -> str:
    return (value or "").strip()


def parse_float(value: str | None) -> float | None:
    s = _clean(value)
    if not s:
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def parse_date(value: str | None) -> date | None:
    s = _clean(value)
    if not s:
        return None
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def parse_datetime(value: str | None) -> datetime | None:
    s = _clean(value)
    if not s:
        return None
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def parse_observed_at(value: str | None) -> tuple[datetime, str] | None:
    """An observation time and its precision: ("datetime") with a time, ("date") without."""
    s = _clean(value)
    if not s:
        return None
    for fmt in _DATETIME_FORMATS:
        if fmt == "%Y-%m-%d":
            continue
        try:
            return datetime.strptime(s, fmt), "datetime"
        except ValueError:
            continue
    day = parse_date(s)
    return (datetime.combine(day, time.min), "date") if day else None


class CSVSource:
    """Reads IPO data from a CSV file. Row-level parse errors include the line number."""

    name = "csv"

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.source_tag = f"csv:{self.path.name}"

    def fetch(self) -> FetchResult:
        result = FetchResult()
        with self.path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames is None:
                raise ValueError(f"{self.path.name}: empty CSV")
            missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
            if missing:
                raise ValueError(
                    f"{self.path.name}: missing required column(s): {missing}"
                )
            for lineno, row in enumerate(reader, start=2):
                try:
                    self._emit_row(row, result)
                except ValueError as exc:
                    raise ValueError(f"{self.path.name}:{lineno}: {exc}") from exc
        return result

    def _emit_row(self, row: dict[str, str], result: FetchResult) -> None:
        name = _clean(row.get("name"))
        if not name:
            raise ValueError("'name' is blank")
        segment = _clean(row.get("segment"))
        if segment not in VALID_SEGMENTS:
            raise ValueError(
                f"'segment' must be one of {sorted(VALID_SEGMENTS)}, got {segment!r}"
            )
        issue_price = parse_float(row.get("issue_price"))
        if issue_price is None or issue_price <= 0:
            raise ValueError(
                f"'issue_price' must be positive, got {row.get('issue_price')!r}"
            )

        listing_date = parse_date(row.get("listing_date"))
        source = _clean(row.get("source")) or self.source_tag
        exchange = _clean(row.get("exchange")) or "NSE"

        result.ipos.append(
            IPORecord(
                name=name,
                segment=segment,
                exchange=exchange,
                issue_price=issue_price,
                issue_price_low=parse_float(row.get("issue_price_low")),
                issue_price_high=parse_float(row.get("issue_price_high")),
                issue_size_cr=parse_float(row.get("issue_size_cr")),
                open_date=parse_date(row.get("open_date")),
                close_date=parse_date(row.get("close_date")),
                listing_date=listing_date,
            )
        )

        gmp_rupees = parse_float(row.get("gmp_rupees"))
        if gmp_rupees is not None:
            observed = parse_observed_at(row.get("gmp_captured_at"))
            if observed is None:
                raise ValueError(
                    "'gmp_captured_at' is required with a GMP: without it the value "
                    "can't be checked against the pre-listing cutoff"
                )
            captured, precision = observed
            result.gmp_snapshots.append(
                GMPRecord(
                    ipo_name=name,
                    listing_date=listing_date,
                    captured_at=captured,
                    captured_precision=precision,
                    gmp_rupees=gmp_rupees,
                    gmp_low=parse_float(row.get("gmp_low")),
                    gmp_high=parse_float(row.get("gmp_high")),
                    source=source,
                    source_url=_clean(row.get("gmp_source_url")) or None,
                )
            )

        total_x = parse_float(row.get("total_x"))
        qib_x = parse_float(row.get("qib_x"))
        nii_x = parse_float(row.get("nii_x"))
        retail_x = parse_float(row.get("retail_x"))
        if any(v is not None for v in (total_x, qib_x, nii_x, retail_x)):
            result.subscriptions.append(
                SubscriptionRecord(
                    ipo_name=name,
                    listing_date=listing_date,
                    source=source,
                    total_x=total_x,
                    qib_x=qib_x,
                    nii_x=nii_x,
                    retail_x=retail_x,
                    captured_at=parse_datetime(row.get("subs_captured_at")),
                )
            )

        listing_open = parse_float(row.get("listing_open"))
        if listing_open is not None:
            listing_captured = parse_datetime(row.get("listing_captured_at")) or (
                datetime.combine(listing_date, datetime.min.time())
                if listing_date
                else None
            )
            result.listings.append(
                ListingRecord(
                    ipo_name=name,
                    listing_date=listing_date,
                    listing_open=listing_open,
                    listing_close=parse_float(row.get("listing_close")),
                    listing_high=parse_float(row.get("listing_high")),
                    listing_low=parse_float(row.get("listing_low")),
                    source=source,
                    captured_at=listing_captured,
                )
            )
