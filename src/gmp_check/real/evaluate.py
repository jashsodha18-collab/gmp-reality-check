"""Walk-forward evaluation of the Real database: model vs GMP-only, with coverage.

Usage:
    python -m gmp_check.real.evaluate [--db data/real/real.db]
"""
from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from sqlalchemy.orm import Session

from ..analysis import (
    MIN_COMPARABLES_FOR_ESTIMATE,
    BacktestResult,
    IPORow,
    backtest,
    select_reference_snapshot,
)
from ..db import default_db_path, open_mode, require_mode
from ..models import IPO
from .selection import COHORT_START, COMPLETED_BY, PILOT_SIZE, RULE_FIXED_ON


@dataclass(frozen=True)
class RealRow:
    row: IPORow
    ticker: str
    gmp_status: str
    open_kind: str | None = None  # "official" (NSE file) or "secondary" (rule revision 3)


def load_rows(session: Session) -> list[RealRow]:
    require_mode(session, "real")
    rows = []
    for ipo in session.query(IPO).all():
        snap = select_reference_snapshot(ipo.gmp_snapshots, ipo.listing_date)
        status = ipo.gmp_status or (
            "missing" if snap is None else "zero" if snap.gmp_rupees == 0 else "ok"
        )
        rows.append(
            RealRow(
                row=IPORow(
                    id=ipo.id,
                    name=ipo.name,
                    segment=ipo.segment,
                    issue_price=ipo.issue_price,
                    gmp_rupees=snap.gmp_rupees if snap and status in ("ok", "zero") else None,
                    listing_open=ipo.listing.listing_open if ipo.listing else None,
                    listing_close=ipo.listing.listing_close if ipo.listing else None,
                    listing_date=ipo.listing_date,
                ),
                ticker=ipo.ticker or "",
                gmp_status=status,
                open_kind=(
                    None
                    if ipo.listing is None
                    else "secondary"
                    if (ipo.listing.source or "").startswith("secondary:")
                    else "official"
                ),
            )
        )
    return rows


def pilot_rows(rows: list[RealRow]) -> list[RealRow]:
    """The selection rule's pilot: the 10 most recent completed main-board IPOs."""
    done = [
        r
        for r in rows
        if r.row.segment == "Mainboard" and r.row.listing_date and r.row.listing_date <= COMPLETED_BY
    ]
    done.sort(key=lambda r: (-r.row.listing_date.toordinal(), r.ticker))
    return sorted(done[:PILOT_SIZE], key=lambda r: (r.row.listing_date, r.ticker))


def cohort_rows(rows: list[RealRow]) -> list[RealRow]:
    return sorted(
        (
            r
            for r in rows
            if r.row.segment == "Mainboard"
            and r.row.listing_date
            and COHORT_START <= r.row.listing_date <= COMPLETED_BY
        ),
        key=lambda r: (r.row.listing_date, r.ticker),
    )


@dataclass(frozen=True)
class Coverage:
    n: int
    first_listing: date | None
    last_listing: date | None
    issue_price: int
    listing_open: int
    open_secondary: int  # of listing_open, how many came from the verified secondary source
    gmp_ok: int  # non-zero reference GMP
    gmp_zero: int
    gmp_missing: int
    gmp_after_cutoff_only: int
    gmp_conflict: int
    gmp_and_open: int  # usable as a prediction target

    @property
    def gmp_reference(self) -> int:
        return self.gmp_ok + self.gmp_zero


def coverage(rows: list[RealRow]) -> Coverage:
    def count(status: str) -> int:
        return sum(1 for r in rows if r.gmp_status == status)

    dates = [r.row.listing_date for r in rows if r.row.listing_date]
    return Coverage(
        n=len(rows),
        first_listing=min(dates) if dates else None,
        last_listing=max(dates) if dates else None,
        issue_price=sum(1 for r in rows if r.row.issue_price is not None),
        listing_open=sum(1 for r in rows if r.row.listing_open is not None),
        open_secondary=sum(1 for r in rows if r.open_kind == "secondary"),
        gmp_ok=count("ok"),
        gmp_zero=count("zero"),
        gmp_missing=count("missing"),
        gmp_after_cutoff_only=count("after_cutoff_only"),
        gmp_conflict=count("conflict"),
        gmp_and_open=sum(
            1
            for r in rows
            if r.row.gmp_rupees is not None
            and r.row.listing_open is not None
            and r.row.issue_price is not None
        ),
    )


def projected_eligible(
    targets: list[tuple[date, float]],
    k: int = 20,
    distance_cutoff: float = 2.0,
    min_n: int = MIN_COMPARABLES_FOR_ESTIMATE,
) -> int:
    """How many targets would have enough earlier comparables once every listing price is in.

    ``targets`` are (listing date, implied GMP %) for one segment. Only listing order and
    the GMP-only distance are used, never an outcome, so this is a planning projection,
    not a result.
    """
    eligible = 0
    for day, implied in targets:
        earlier = sum(
            1
            for other_day, other in targets
            if other_day < day and abs(implied - other) / 5.0 <= distance_cutoff
        )
        if min(earlier, k) >= min_n:
            eligible += 1
    return eligible


@dataclass(frozen=True)
class CohortEvaluation:
    coverage: Coverage
    backtest: BacktestResult

    @property
    def comparable(self) -> bool:
        return self.backtest.n_evaluated >= MIN_COMPARABLES_FOR_ESTIMATE


def evaluate(rows: list[RealRow]) -> CohortEvaluation:
    return CohortEvaluation(coverage=coverage(rows), backtest=backtest([r.row for r in rows]))


def _coverage_lines(c: Coverage) -> list[str]:
    split = (
        f" ({c.listing_open - c.open_secondary} from NSE files, {c.open_secondary} verified secondary)"
        if c.open_secondary
        else ""
    )
    return [
        f"  IPOs: {c.n}, listed {c.first_listing} to {c.last_listing}",
        f"  final issue price: {c.issue_price}/{c.n}   listing-day open: {c.listing_open}/{c.n}{split}",
        f"  reference GMP: {c.gmp_reference}/{c.n} (of which zero: {c.gmp_zero})",
        f"  GMP missing: {c.gmp_missing}   only after cutoff: {c.gmp_after_cutoff_only}"
        f"   unverifiable (conflicting): {c.gmp_conflict}",
        f"  usable targets (GMP, issue price and open): {c.gmp_and_open}/{c.n}",
    ]


def format_report(rows: list[RealRow]) -> str:
    lines = [f"Real-data evaluation (rules fixed {RULE_FIXED_ON}; see docs/REAL_DATA.md)", ""]
    if not rows:
        lines.append("No real data imported. See docs/REAL_DATA.md, 'Running the pilot'.")
        return "\n".join(lines)

    pilot = pilot_rows(rows)
    lines.append(f"Import pilot ({len(pilot)} of {PILOT_SIZE} IPOs):")
    lines += _coverage_lines(coverage(pilot))
    lines += ["  The pilot checks the import. No accuracy claim is made from it.", ""]

    cohort = cohort_rows(rows)
    lines.append(f"Evaluation cohort ({COHORT_START} to {COMPLETED_BY}):")
    lines += _coverage_lines(coverage(cohort))
    if any(r.open_kind == "secondary" for r in cohort):
        lines.append("  With NSE files only:")
        lines += _comparison_lines(evaluate(official_only(cohort)), "    ")
        lines.append("  Including verified secondary opens (rule revision 3):")
        lines += _comparison_lines(evaluate(cohort), "    ")
    else:
        lines += _comparison_lines(evaluate(cohort), "  ")
    return "\n".join(lines)


def official_only(rows: list[RealRow]) -> list[RealRow]:
    """The same rows with every secondary open removed, as if only NSE files were held."""
    return [
        replace(r, row=replace(r.row, listing_open=None, listing_close=None), open_kind=None)
        if r.open_kind == "secondary"
        else r
        for r in rows
    ]


def _comparison_lines(result: CohortEvaluation, indent: str) -> list[str]:
    bt = result.backtest
    lines = [
        f"{indent}eligible (>= {MIN_COMPARABLES_FOR_ESTIMATE} earlier comparables): "
        f"{bt.n_evaluated}   skipped for too few comparables: {bt.n_skipped}"
    ]
    if not result.comparable:
        lines.append(
            f"{indent}Too few eligible IPOs to compare the model with GMP-only "
            f"(need {MIN_COMPARABLES_FOR_ESTIMATE}, have {bt.n_evaluated}). "
            "No rule was relaxed and no edge is claimed."
        )
        return lines
    diff = bt.mean_abs_error_adjusted - bt.mean_abs_error_raw
    return lines + [
        f"{indent}On the same {bt.n_evaluated} eligible IPOs (listing-day open):",
        f"{indent}  mean absolute error, GMP-only: {bt.mean_abs_error_raw:.2f} pp",
        f"{indent}  mean absolute error, model:    {bt.mean_abs_error_adjusted:.2f} pp ({diff:+.2f} pp)",
        f"{indent}  median absolute error, GMP-only {bt.median_abs_error_raw:.2f} pp, "
        f"model {bt.median_abs_error_adjusted:.2f} pp",
        f"{indent}  model closer: {bt.n_model_closer}   GMP-only closer: {bt.n_gmp_closer}"
        f"   tied: {bt.n_tied}",
        f"{indent}  actual inside the model's middle-50% range: {bt.iqr_coverage:.0%}",
        f"{indent}Descriptive only: one cohort, no significance test, not a forecast.",
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the Real database.")
    parser.add_argument("--db", type=Path, default=default_db_path("real"))
    args = parser.parse_args(argv)
    if not args.db.exists():
        print(format_report([]))
        return 1
    with open_mode("real", args.db)() as session:
        print(format_report(load_rows(session)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
