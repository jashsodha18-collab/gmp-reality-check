"""Pure analysis functions. No I/O, no DB, no Streamlit.

All timestamps are naive datetimes in IST (Asia/Kolkata); see CLAUDE.md.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import log1p, sqrt
from statistics import mean, median
from typing import Iterable, Literal, Protocol, Sequence, TypeVar

SubsBucket = Literal["<5x", "5-20x", "20-50x", "50x+"]
SizeBucket = Literal["<100cr", "100-500cr", "500-2000cr", "2000cr+"]
Segment = Literal["Mainboard", "SME"]
ListingPrice = Literal["open", "close"]

# Public bidding closes at 17:00 IST on the issue's close date.
BIDDING_CLOSE = time(17, 0)

MIN_COMPARABLES_FOR_ESTIMATE = 10


@dataclass(frozen=True)
class IPORow:
    """Flat view of one IPO for analysis. Everything after issue_price may be None."""

    id: int
    name: str
    segment: Segment
    issue_price: float | None
    issue_size_cr: float | None = None
    gmp_rupees: float | None = None
    total_subs_x: float | None = None
    listing_open: float | None = None
    listing_close: float | None = None
    listing_date: date | None = None


# ---------------------------------------------------------------- formulas


def implied_gain_pct(gmp: float | None, issue_price: float | None) -> float | None:
    """GMP-only prediction. A GMP of 0 predicts 0%; only a missing GMP gives None."""
    if gmp is None or issue_price is None or issue_price <= 0:
        return None
    return (gmp / issue_price) * 100.0


def actual_gain_pct(
    listing_price: float | None, issue_price: float | None
) -> float | None:
    if listing_price is None or issue_price is None or issue_price <= 0:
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


# ------------------------------------------------------- which data to trust


class _Snapshot(Protocol):
    captured_at: datetime
    gmp_rupees: float


_S = TypeVar("_S", bound=_Snapshot)


def prediction_cutoff(listing_date: date) -> datetime:
    """Last moment a GMP can be observed and still count: end of the prior day, IST."""
    return datetime.combine(listing_date - timedelta(days=1), time.max)


def effective_time(snapshot: _Snapshot) -> datetime:
    """When an observation was known by. A date-only observation counts at the end of its day."""
    if getattr(snapshot, "captured_precision", "datetime") == "date":
        return datetime.combine(snapshot.captured_at.date(), time.max)
    return snapshot.captured_at


def select_reference_snapshot(
    snapshots: Iterable[_S], listing_date: date | None
) -> _S | None:
    """The GMP an IPO is judged by: the latest observation available by the end of the
    calendar day before listing (IST).

    Without a listing date (not yet scheduled) the latest observation is used. If the
    latest moment holds observations that disagree, the GMP is unverifiable: None.
    """
    pool = list(snapshots)
    if listing_date is not None:
        cutoff = prediction_cutoff(listing_date)
        pool = [s for s in pool if effective_time(s) <= cutoff]
    if not pool:
        return None
    latest = max(effective_time(s) for s in pool)
    tied = [s for s in pool if effective_time(s) == latest]
    if len({s.gmp_rupees for s in tied}) > 1:
        return None
    return tied[0]


def subscription_is_partial(
    captured_at: datetime | None, close_date: date | None
) -> bool | None:
    """True if the subscription figure was captured before bidding closed; None if unknown."""
    if captured_at is None or close_date is None:
        return None
    return captured_at < datetime.combine(close_date, BIDDING_CLOSE)


# ----------------------------------------------------------------- statistics


def _percentile(values: Sequence[float], p: float) -> float:
    if not values:
        raise ValueError("percentile of empty sequence")
    xs = sorted(values)
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    frac = k - lo
    return xs[lo] * (1 - frac) + xs[hi] * frac


def wilson_interval(
    successes: int, n: int, z: float = 1.96
) -> tuple[float, float] | None:
    """Wilson score interval for a proportion (95% by default). None when n == 0."""
    if n == 0:
        return None
    p = successes / n
    z2 = z * z
    denom = 1 + z2 / n
    centre = (p + z2 / (2 * n)) / denom
    half = z * sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def _ranks(values: Sequence[float]) -> list[float]:
    """1-based ranks; tied values share the average of their positions."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for idx in order[i : j + 1]:
            ranks[idx] = avg
        i = j + 1
    return ranks


def spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    """Spearman rank correlation. None with fewer than 3 pairs or a constant series."""
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = mean(rx), mean(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    if vx == 0 or vy == 0:
        return None
    return cov / sqrt(vx * vy)


# ----------------------------------------------------------------- accuracy


@dataclass(frozen=True)
class AccuracySummary:
    n: int  # rows considered
    n_with_data: int  # rows with both a GMP and a listing price
    n_hits: int
    hit_rate: float | None
    hit_rate_ci: tuple[float, float] | None  # Wilson 95%
    share_listed_positive: float | None  # hit rate of always assuming a gain
    mean_error: float | None
    median_error: float | None
    p25_error: float | None
    p75_error: float | None
    mean_abs_error: float | None
    median_abs_error: float | None
    rank_correlation: float | None  # Spearman, implied vs actual


def _gains(r: IPORow, use: ListingPrice) -> tuple[float | None, float | None]:
    price = r.listing_open if use == "open" else r.listing_close
    return implied_gain_pct(r.gmp_rupees, r.issue_price), actual_gain_pct(price, r.issue_price)


def accuracy_summary(rows: Iterable[IPORow], use: ListingPrice = "open") -> AccuracySummary:
    n = 0
    pairs: list[tuple[float, float]] = []
    for r in rows:
        n += 1
        implied, actual = _gains(r, use)
        if implied is not None and actual is not None:
            pairs.append((implied, actual))

    m = len(pairs)
    if m == 0:
        return AccuracySummary(
            n=n, n_with_data=0, n_hits=0, hit_rate=None, hit_rate_ci=None,
            share_listed_positive=None, mean_error=None, median_error=None,
            p25_error=None, p75_error=None, mean_abs_error=None,
            median_abs_error=None, rank_correlation=None,
        )  # fmt: skip

    errors = [a - i for i, a in pairs]
    abs_errors = [abs(e) for e in errors]
    hits = sum(1 for i, a in pairs if direction_match(a, i))
    return AccuracySummary(
        n=n,
        n_with_data=m,
        n_hits=hits,
        hit_rate=hits / m,
        hit_rate_ci=wilson_interval(hits, m),
        share_listed_positive=sum(1 for _, a in pairs if a > 0) / m,
        mean_error=mean(errors),
        median_error=median(errors),
        p25_error=_percentile(errors, 0.25),
        p75_error=_percentile(errors, 0.75),
        mean_abs_error=mean(abs_errors),
        median_abs_error=median(abs_errors),
        rank_correlation=spearman([i for i, _ in pairs], [a for _, a in pairs]),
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


def describe_bias(median_error: float | None, threshold_pts: float = 1.0) -> str:
    """Descriptive sentence about GMP's historical bias. Never a recommendation."""
    if median_error is None:
        return "Not enough data to describe how GMP compared with listing gains."
    if abs(median_error) < threshold_pts:
        return (
            "Historically, GMP has been close to listing gains "
            f"(median error {median_error:+.1f} points)."
        )
    if median_error < 0:
        return (
            "Historically, GMP overstated listing gains by a median of "
            f"{abs(median_error):.1f} points."
        )
    return (
        "Historically, GMP understated listing gains by a median of "
        f"{median_error:.1f} points."
    )


# -------------------------------------------------------------- comparables


@dataclass(frozen=True)
class Comparable:
    row: IPORow
    distance: float
    implied_gain_pct: float


# Distance normalization:
#   a 5-percentage-point gap in implied gain contributes distance 1
#   a 5x gap in subscription (on the log1p scale) contributes distance 1
_GMP_SCALE = 5.0
_SUBS_SCALE = log1p(5.0)


def _comparable_distance(
    gmp_pct_a: float,
    subs_a: float | None,
    gmp_pct_b: float,
    subs_b: float | None,
) -> float:
    gmp_component = (gmp_pct_a - gmp_pct_b) / _GMP_SCALE
    if subs_a is None or subs_b is None:
        return abs(gmp_component)
    subs_component = (log1p(subs_a) - log1p(subs_b)) / _SUBS_SCALE
    return sqrt(gmp_component**2 + subs_component**2)


def find_comparables(
    target_gmp_pct: float,
    target_total_subs_x: float | None,
    universe: Iterable[IPORow],
    k: int = 20,
    distance_cutoff: float = 2.0,
    same_segment: Segment | None = None,
    listed_before: date | None = None,
) -> list[Comparable]:
    """Up to k nearest past IPOs (with listing data) within distance_cutoff, nearest first.

    ``target_total_subs_x=None`` matches on GMP % alone. ``listed_before`` keeps
    only IPOs that listed strictly before that date, so an estimate never uses
    outcomes that were not yet known.
    """
    scored: list[Comparable] = []
    for r in universe:
        if r.listing_open is None:
            continue
        if same_segment is not None and r.segment != same_segment:
            continue
        if listed_before is not None and (
            r.listing_date is None or r.listing_date >= listed_before
        ):
            continue
        implied = implied_gain_pct(r.gmp_rupees, r.issue_price)
        if implied is None:
            continue
        if target_total_subs_x is not None and r.total_subs_x is None:
            continue
        d = _comparable_distance(
            target_gmp_pct, target_total_subs_x, implied, r.total_subs_x
        )
        if d <= distance_cutoff:
            scored.append(Comparable(row=r, distance=d, implied_gain_pct=implied))
    scored.sort(key=lambda c: c.distance)
    return scored[:k]


@dataclass(frozen=True)
class AdjustedEstimate:
    implied: float
    median: float
    p25: float
    p75: float
    summary: AccuracySummary  # of the comparables


def reality_adjusted(
    implied: float,
    comps: Sequence[Comparable],
    use: ListingPrice = "open",
    min_n: int = MIN_COMPARABLES_FOR_ESTIMATE,
) -> AdjustedEstimate | None:
    """This IPO's implied gain shifted by its comparables' historical errors.

    Each comparable contributes its error (actual - implied); adding those errors
    to this IPO's implied gain gives the outcomes the comparables would have
    produced at this GMP level. Returns None when fewer than ``min_n``
    comparables have the listing price: show a small-sample warning instead.
    """
    summary = accuracy_summary([c.row for c in comps], use=use)
    if summary.n_with_data < min_n:
        return None
    return AdjustedEstimate(
        implied=implied,
        median=implied + summary.median_error,
        p25=implied + summary.p25_error,
        p75=implied + summary.p75_error,
        summary=summary,
    )


# ----------------------------------------------------------------- backtest


@dataclass(frozen=True)
class BacktestResult:
    n_evaluated: int  # eligible: GMP, listing price and enough earlier comparables
    n_skipped: int  # GMP and listing price, but too few earlier comparables
    median_abs_error_raw: float | None
    median_abs_error_adjusted: float | None
    mean_abs_error_raw: float | None
    mean_abs_error_adjusted: float | None
    iqr_coverage: float | None  # share of actuals inside the stated middle-50% range
    n_model_closer: int = 0  # same eligible IPOs, paired: model nearer the actual
    n_gmp_closer: int = 0
    n_tied: int = 0


def backtest(
    rows: Sequence[IPORow],
    use: ListingPrice = "open",
    k: int = 20,
    distance_cutoff: float = 2.0,
    min_n: int = MIN_COMPARABLES_FOR_ESTIMATE,
) -> BacktestResult:
    """Walk-forward check of the reality-adjusted estimate against raw GMP.

    Every listed IPO's estimate is rebuilt from same-segment IPOs that listed
    before it, then compared with what happened. IPOs with fewer than ``min_n``
    earlier comparables are skipped, just as the UI refuses to show an estimate.
    """
    raw_abs: list[float] = []
    adj_abs: list[float] = []
    covered = 0
    skipped = 0
    for target in rows:
        implied, actual = _gains(target, use)
        if implied is None or actual is None or target.listing_date is None:
            continue
        comps = find_comparables(
            implied,
            target.total_subs_x,
            rows,
            k=k,
            distance_cutoff=distance_cutoff,
            same_segment=target.segment,
            listed_before=target.listing_date,
        )
        est = reality_adjusted(implied, comps, use=use, min_n=min_n)
        if est is None:
            skipped += 1
            continue
        raw_abs.append(abs(actual - implied))
        adj_abs.append(abs(actual - est.median))
        if est.p25 <= actual <= est.p75:
            covered += 1

    n = len(adj_abs)
    pairs = list(zip(adj_abs, raw_abs))
    return BacktestResult(
        n_evaluated=n,
        n_skipped=skipped,
        median_abs_error_raw=median(raw_abs) if n else None,
        median_abs_error_adjusted=median(adj_abs) if n else None,
        mean_abs_error_raw=mean(raw_abs) if n else None,
        mean_abs_error_adjusted=mean(adj_abs) if n else None,
        iqr_coverage=covered / n if n else None,
        n_model_closer=sum(1 for a, r in pairs if a < r - 1e-9),
        n_gmp_closer=sum(1 for a, r in pairs if r < a - 1e-9),
        n_tied=sum(1 for a, r in pairs if abs(a - r) <= 1e-9),
    )
