"""Source adapter interface and record types.

Every source (CSV, Moneycontrol, exchange sites) returns the same kinds of records.
The importer then applies them to the database idempotently.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Protocol


@dataclass(frozen=True)
class IPORecord:
    name: str
    segment: str  # "Mainboard" or "SME"
    exchange: str
    issue_price: float | None
    issue_price_low: float | None = None
    issue_price_high: float | None = None
    issue_size_cr: float | None = None
    open_date: date | None = None
    close_date: date | None = None
    listing_date: date | None = None
    ticker: str | None = None
    price_exchange: str | None = None  # exchange whose prices are used
    issue_source: str | None = None
    issue_source_url: str | None = None
    gmp_status: str | None = None


@dataclass(frozen=True)
class GMPRecord:
    ipo_name: str
    listing_date: date | None  # for matching to the right IPO row
    captured_at: datetime
    gmp_rupees: float
    source: str
    captured_precision: str = "datetime"  # or "date" when only the day is known
    gmp_low: float | None = None
    gmp_high: float | None = None
    source_url: str | None = None
    raw_html_path: str | None = None


@dataclass(frozen=True)
class SubscriptionRecord:
    ipo_name: str
    listing_date: date | None
    source: str
    total_x: float | None = None
    qib_x: float | None = None
    nii_x: float | None = None
    retail_x: float | None = None
    captured_at: datetime | None = None


@dataclass(frozen=True)
class ListingRecord:
    ipo_name: str
    listing_date: date | None
    listing_open: float
    source: str
    listing_close: float | None = None
    listing_high: float | None = None
    listing_low: float | None = None
    captured_at: datetime | None = None
    source_url: str | None = None


@dataclass
class FetchResult:
    ipos: list[IPORecord] = field(default_factory=list)
    gmp_snapshots: list[GMPRecord] = field(default_factory=list)
    subscriptions: list[SubscriptionRecord] = field(default_factory=list)
    listings: list[ListingRecord] = field(default_factory=list)

    def total(self) -> int:
        return (
            len(self.ipos)
            + len(self.gmp_snapshots)
            + len(self.subscriptions)
            + len(self.listings)
        )


class Source(Protocol):
    """A data source for IPOs and their GMP / subscription / listing records."""

    name: str

    def fetch(self) -> FetchResult: ...
