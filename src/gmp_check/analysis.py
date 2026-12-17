"""Pure analysis functions. No I/O, no DB. Easy to test and reuse."""
from __future__ import annotations

from dataclasses import dataclass
from math import log1p, sqrt
from statistics import mean, median
from typing import Iterable, Literal, Sequence

SubsBucket = Literal["<5x", "5-20x", "20-50x", "50x+"]
SizeBucket = Literal["<100cr", "100-500cr", "500-2000cr", "2000cr+"]
Segment = Literal["Mainboard", "SME"]
ListingPrice = Literal["open", "close"]


@dataclass(frozen=True)
class IPORow:
    """Flat view of one IPO for analysis. Fields other than id/name/segment/issue_price may be None."""

    id: int
    name: str
    segment: Segment
    issue_price: float
    issue_size_cr: float | None = None
    gmp_rupees: float | None = None
    total_subs_x: float | None = None
    listing_open: float | None = None
    listing_close: float | None = None


def implied_gain_pct(gmp: float | None, issue_price: float) -> float | None:
    if gmp is None or issue_price <= 0:
        return None
    return (gmp / issue_price) * 100.0


def actual_gain_pct(listing_price: float | None, issue_price: float) -> float | None:
    if listing_price is None or issue_price <= 0:
        return None
    return ((listing_price - issue_price) / issue_price) * 100.0


def error_pts(actual: float | None, implied: float | None) -> float | None:
    if actual is None or implied is None:
        return None
    return actual - implied


def direction_match(actual: float | None, implied: float | None) -> bool | None:
    """True if actual and implied share direction (both > 0, or both <= 0)."""
    if actual is None or implied is None:
        return None
    return (actual > 0) == (implied > 0)


def subscription_bucket(total_x: float | None) -> SubsBucket | None:
    if total_x is None:
        return None
    if total_x < 5:
        return "<5x"
    if total_x < 20:
        return "5-20x"
    if total_x < 50:
        return "20-50x"
    return "50x+"


def issue_size_bucket(size_cr: float | None) -> SizeBucket | None:
    if size_cr is None:
        return None
    if size_cr < 100:
        return "<100cr"
    if size_cr < 500:
        return "100-500cr"
    if size_cr < 2000:
        return "500-2000cr"
    return "2000cr+"


@dataclass(frozen=True)
class AccuracySummary:
    n: int
    n_with_error: int
    n_with_direction: int
    hit_rate: float | None
    mean_error: float | None
    median_error: float | None
    p25_error: float | None
    p75_error: float | None


def _percentile(values: Sequence[float], p: float) -> float:
    if not values:
        raise ValueError("percentile of empty sequence")
    xs = sorted(values)
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    frac = k - lo
    return xs[lo] * (1 - frac) + xs[hi] * frac


def accuracy_summary(
    rows: Iterable[IPORow], use: ListingPrice = "open"
) -> AccuracySummary:
    errors: list[float] = []
    directions: list[bool] = []
    n = 0
    for r in rows:
        n += 1
        implied = implied_gain_pct(r.gmp_rupees, r.issue_price)
        price = r.listing_open if use == "open" else r.listing_close
        actual = actual_gain_pct(price, r.issue_price)
        err = error_pts(actual, implied)
        if err is not None:
            errors.append(err)
        dm = direction_match(actual, implied)
        if dm is not None:
            directions.append(dm)
    return AccuracySummary(
        n=n,
        n_with_error=len(errors),
        n_with_direction=len(directions),
        hit_rate=(sum(directions) / len(directions)) if directions else None,
        mean_error=mean(errors) if errors else None,
        median_error=median(errors) if errors else None,
        p25_error=_percentile(errors, 0.25) if errors else None,
        p75_error=_percentile(errors, 0.75) if errors else None,
    )


def breakdown_by(
    rows: Iterable[IPORow],
    dim: Literal["subs", "segment", "size"],
    use: ListingPrice = "open",
) -> dict[str, AccuracySummary]:
    """Group rows by the chosen dimension and return per-bucket accuracy summaries."""
    groups: dict[str, list[IPORow]] = {}
    for r in rows:
        if dim == "subs":
            key: str | None = subscription_bucket(r.total_subs_x)
        elif dim == "segment":
            key = r.segment
        elif dim == "size":
            key = issue_size_bucket(r.issue_size_cr)
        else:
            raise ValueError(f"unknown dimension: {dim}")
        if key is None:
            continue
        groups.setdefault(key, []).append(r)
    return {k: accuracy_summary(v, use=use) for k, v in groups.items()}


@dataclass(frozen=True)
class Comparable:
    row: IPORow
    distance: float
    implied_gain_pct: float
    total_subs_x: float


# Distance normalization constants:
#   a 5-percentage-point gap in implied gain contributes distance 1
#   a 5x gap in subscription (on the log1p scale) contributes distance 1
_GMP_SCALE = 5.0
_SUBS_SCALE = log1p(5.0)


def _comparable_distance(
    gmp_pct_a: float, subs_a: float, gmp_pct_b: float, subs_b: float
) -> float:
    gmp_component = (gmp_pct_a - gmp_pct_b) / _GMP_SCALE
    subs_component = (log1p(subs_a) - log1p(subs_b)) / _SUBS_SCALE
    return sqrt(gmp_component**2 + subs_component**2)


def find_comparables(
    target_gmp_pct: float,
    target_total_subs_x: float,
    universe: Iterable[IPORow],
    k: int = 20,
    distance_cutoff: float = 2.0,
    same_segment: Segment | None = None,
) -> list[Comparable]:
    """Return up to k nearest past IPOs within distance_cutoff, sorted ascending."""
    scored: list[Comparable] = []
    for r in universe:
        if same_segment is not None and r.segment != same_segment:
            continue
        implied = implied_gain_pct(r.gmp_rupees, r.issue_price)
        if implied is None or r.total_subs_x is None:
            continue
        d = _comparable_distance(
            target_gmp_pct, target_total_subs_x, implied, r.total_subs_x
        )
        if d <= distance_cutoff:
            scored.append(
                Comparable(
                    row=r,
                    distance=d,
                    implied_gain_pct=implied,
                    total_subs_x=r.total_subs_x,
                )
            )
    scored.sort(key=lambda c: c.distance)
    return scored[:k]


MIN_COMPARABLES_FOR_ESTIMATE = 10


def comparables_are_sufficient(comps: Sequence[Comparable]) -> bool:
    """Caller uses this to decide whether to show a point estimate or a small-sample warning."""
    return len(comps) >= MIN_COMPARABLES_FOR_ESTIMATE
