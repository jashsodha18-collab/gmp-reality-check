"""Join official NSE records with GMP observations, and report every data problem.

Nothing is filled in: an unverifiable value becomes missing and gets a finding.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, time
from typing import Literal

from ..analysis import effective_time, prediction_cutoff, select_reference_snapshot
from ..sources.base import FetchResult, GMPRecord, IPORecord, ListingRecord
from .gmp_observations import GMPObservation, RejectedRow
from .nse import PAST_ISSUES_URL, REPORTS_URL, DailyOpen, OfficialIssue
from .secondary import SecondaryOpen
from .selection import MAINBOARD_SERIES

GMPStatus = Literal["ok", "zero", "missing", "after_cutoff_only", "conflict"]


@dataclass(frozen=True)
class Finding:
    severity: Literal["error", "warning", "info"]
    code: str
    symbol: str | None
    message: str


@dataclass
class AssembledIPO:
    issue: OfficialIssue
    listing_open: DailyOpen | None
    observations: list[GMPObservation]  # verifiable rows to store for this IPO
    reference: GMPObservation | None  # the GMP it is judged by, or None
    gmp_status: GMPStatus
    # Rule revision 3: used only when listing_open (NSE's file) is missing.
    secondary_open: SecondaryOpen | None = None


def _drop_same_source_conflicts(
    symbol: str, obs: list[GMPObservation], findings: list[Finding]
) -> list[GMPObservation]:
    """Exact duplicates collapse to one; same moment + same source with different values is dropped."""
    groups: dict[tuple, list[GMPObservation]] = defaultdict(list)
    for o in obs:
        groups[(o.captured_at, o.captured_precision, o.source_name)].append(o)
    kept: list[GMPObservation] = []
    for (moment, _, source), members in groups.items():
        values = {m.gmp_rupees for m in members}
        if len(values) > 1:
            findings.append(
                Finding(
                    "warning",
                    "gmp_conflict_same_source",
                    symbol,
                    f"{source} gives {sorted(values)} at {moment:%Y-%m-%d %H:%M}; "
                    "all dropped as unverifiable",
                )
            )
            continue
        if len(members) > 1:
            findings.append(
                Finding(
                    "warning",
                    "gmp_duplicate",
                    symbol,
                    f"{len(members) - 1} duplicate observation(s) from {source} "
                    f"at {moment:%Y-%m-%d %H:%M} ignored",
                )
            )
        kept.append(members[0])
    return kept


def assemble(
    selected: list[OfficialIssue],
    opens: list[DailyOpen],
    observations: list[GMPObservation],
    rejected: list[RejectedRow],
) -> tuple[list[AssembledIPO], list[Finding]]:
    findings: list[Finding] = []
    symbols = {i.symbol for i in selected}

    for r in rejected:
        findings.append(
            Finding("warning", "gmp_row_rejected", r.symbol or None, f"line {r.line}: {r.reason}")
        )
    outside = Counter(o.symbol for o in observations if o.symbol not in symbols)
    if outside:
        findings.append(
            Finding(
                "info",
                "gmp_out_of_scope",
                None,
                f"{sum(outside.values())} observation(s) for {len(outside)} symbol(s) "
                "outside this selection were ignored",
            )
        )

    opens_by_key: dict[tuple, list[DailyOpen]] = defaultdict(list)
    for d in opens:
        opens_by_key[(d.trade_date, d.symbol)].append(d)
    obs_by_symbol: dict[str, list[GMPObservation]] = defaultdict(list)
    for o in observations:
        if o.symbol in symbols:
            obs_by_symbol[o.symbol].append(o)

    assembled: list[AssembledIPO] = []
    for issue in selected:
        sym = issue.symbol
        if issue.issue_price is None:
            findings.append(
                Finding(
                    "error",
                    "issue_price_missing",
                    sym,
                    f"issue price {issue.issue_price_raw!r} is not a single price; "
                    "treated as missing",
                )
            )

        rows = opens_by_key.get((issue.listing_date, sym), [])
        main = [d for d in rows if d.series in MAINBOARD_SERIES]
        listing_open = None
        if len(main) == 1:
            listing_open = main[0]
        elif len(main) > 1:
            findings.append(
                Finding(
                    "error",
                    "open_ambiguous",
                    sym,
                    f"{len(main)} main-board rows on {issue.listing_date}; open treated as missing",
                )
            )
        elif rows:
            findings.append(
                Finding(
                    "warning",
                    "open_missing",
                    sym,
                    f"only series {sorted({d.series for d in rows})} on {issue.listing_date}, "
                    f"not {list(MAINBOARD_SERIES)}; open treated as missing",
                )
            )
        else:
            findings.append(
                Finding(
                    "warning",
                    "open_missing",
                    sym,
                    f"no bhavcopy row on {issue.listing_date}; is that day's file downloaded?",
                )
            )

        obs = _drop_same_source_conflicts(sym, obs_by_symbol.get(sym, []), findings)
        cutoff = prediction_cutoff(issue.listing_date)
        late = [o for o in obs if effective_time(o) > cutoff]
        if late:
            findings.append(
                Finding(
                    "warning",
                    "gmp_after_cutoff",
                    sym,
                    f"{len(late)} observation(s) after the cutoff "
                    f"({cutoff:%Y-%m-%d} end of day IST) excluded",
                )
            )
        reference = select_reference_snapshot(obs, issue.listing_date)
        on_time = [o for o in obs if effective_time(o) <= cutoff]
        if reference is not None:
            status: GMPStatus = "zero" if reference.gmp_rupees == 0 else "ok"
        elif on_time:
            status = "conflict"
            findings.append(
                Finding(
                    "error",
                    "gmp_conflict",
                    sym,
                    "observations at the latest pre-cutoff moment disagree; GMP unverifiable",
                )
            )
        elif obs:
            status = "after_cutoff_only"
        else:
            status = "missing"
            findings.append(Finding("info", "gmp_missing", sym, "no GMP observation recorded"))

        assembled.append(
            AssembledIPO(
                issue=issue,
                listing_open=listing_open,
                # A conflicted IPO stores no GMP, so nothing downstream can pick one.
                observations=[] if status == "conflict" else obs,
                reference=reference,
                gmp_status=status,
            )
        )
    return assembled, findings


def to_fetch_result(assembled: list[AssembledIPO]) -> FetchResult:
    """Records for the Real database, each carrying its source and URL."""
    result = FetchResult()
    for a in assembled:
        i = a.issue
        result.ipos.append(
            IPORecord(
                name=i.company,
                segment="Mainboard",
                exchange="NSE",
                issue_price=i.issue_price,
                open_date=i.issue_start,
                close_date=i.issue_end,
                listing_date=i.listing_date,
                ticker=i.symbol,
                price_exchange="NSE",
                issue_source=f"nse:past-issues:{i.source_file}",
                issue_source_url=PAST_ISSUES_URL,
                gmp_status=a.gmp_status,
            )
        )
        for o in a.observations:
            result.gmp_snapshots.append(
                GMPRecord(
                    ipo_name=i.company,
                    listing_date=i.listing_date,
                    captured_at=o.captured_at,
                    captured_precision=o.captured_precision,
                    gmp_rupees=o.gmp_rupees,
                    source=f"gmp:{o.source_name}",
                    source_url=o.source_url,
                )
            )
        if a.listing_open is not None:
            result.listings.append(
                ListingRecord(
                    ipo_name=i.company,
                    listing_date=i.listing_date,
                    listing_open=a.listing_open.open,
                    source=f"nse:bhavcopy:{a.listing_open.source_file}",
                    source_url=REPORTS_URL,
                    captured_at=datetime.combine(a.listing_open.trade_date, time.min),
                )
            )
        elif a.secondary_open is not None:
            result.listings.append(
                ListingRecord(
                    ipo_name=i.company,
                    listing_date=i.listing_date,
                    listing_open=a.secondary_open.open,
                    source=a.secondary_open.source,
                    source_url=a.secondary_open.source_url,
                    captured_at=datetime.combine(i.listing_date, time.min),
                )
            )
    return result
