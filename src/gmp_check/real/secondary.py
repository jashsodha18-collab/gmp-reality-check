"""Listing-day opens from a licensed secondary source (rule revision 3, docs/REAL_DATA.md).

Used only where NSE's own file is missing, and only while the source agrees with
NSE's files on every IPO both cover. The one source so far is IPO GMP Today's CC BY
4.0 accuracy feed, whose ``open`` is NSE's listing-day opening price.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import gmptoday
from .nse import DailyOpen, OfficialIssue

MIN_AGREEMENTS = 5
TOLERANCE = 0.005  # rupees; prices are quoted in paise


@dataclass(frozen=True)
class SecondaryOpen:
    symbol: str
    listing_date: date
    open: float
    source: str
    source_url: str


@dataclass
class CrossCheck:
    agreed: list[str] = field(default_factory=list)
    disagreed: list[tuple[str, float, list[float]]] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return not self.disagreed and len(self.agreed) >= MIN_AGREEMENTS

    def summary(self) -> str:
        if self.disagreed:
            return f"{len(self.disagreed)} disagreement(s) with NSE files: source disabled"
        if len(self.agreed) < MIN_AGREEMENTS:
            return (
                f"only {len(self.agreed)} overlap(s) with NSE files, need {MIN_AGREEMENTS}: "
                "source not yet verified"
            )
        return f"agrees with NSE files on {len(self.agreed)}/{len(self.agreed)} overlapping IPOs"


def from_gmptoday(
    feed_path: Path, issues: list[OfficialIssue]
) -> tuple[list[SecondaryOpen], list[str]]:
    """Opens from the feed for IPOs whose name, listing date and issue price match NSE's list.

    Returns the opens and a note for every feed row left out because its issue price
    differs from NSE's.
    """
    rows, _ = gmptoday.read_feed(feed_path)
    matched, _ = gmptoday.match(rows, issues)
    label = f"secondary:gmptoday:{feed_path.parent.name}/{feed_path.name}"
    opens: list[SecondaryOpen] = []
    notes: list[str] = []
    for m in matched:
        if m.row.open is None:
            continue
        if m.row.issue is None or m.issue.issue_price is None or abs(m.row.issue - m.issue.issue_price) > TOLERANCE:
            notes.append(
                f"{m.issue.symbol}: feed issue price {m.row.issue} differs from NSE's "
                f"{m.issue.issue_price}; its open is not used"
            )
            continue
        opens.append(
            SecondaryOpen(m.issue.symbol, m.issue.listing_date, m.row.open, label, gmptoday.FEED_URL)
        )
    return opens, notes


def cross_check(secondary: list[SecondaryOpen], official: list[DailyOpen]) -> CrossCheck:
    """Compare with NSE's files wherever both hold the same symbol on the same day."""
    nse: dict[tuple, list[float]] = defaultdict(list)
    for d in official:
        nse[(d.trade_date, d.symbol)].append(d.open)
    check = CrossCheck()
    for s in secondary:
        prices = nse.get((s.listing_date, s.symbol))
        if not prices:
            continue
        if any(abs(p - s.open) <= TOLERANCE for p in prices):
            check.agreed.append(s.symbol)
        else:
            check.disagreed.append((s.symbol, s.open, sorted(prices)))
    return check


def latest_feed(snapshots_dir: Path) -> Path | None:
    feeds = sorted(Path(snapshots_dir).glob("*/accuracy.json"))
    return feeds[-1] if feeds else None
