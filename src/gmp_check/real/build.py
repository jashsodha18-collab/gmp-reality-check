"""Build the Real database from hand-downloaded NSE files and GMP observations.

Usage:
    python -m gmp_check.real.build --scope pilot --plan   # what is selected, what is missing
    python -m gmp_check.real.build --scope pilot          # validate and import
    python -m gmp_check.real.build --scope cohort

The Real database is rebuilt from the raw files on every run, so fix data in the
raw files, not in the database.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

from ..analysis import implied_gain_pct
from ..db import DATA_DIR, REAL_DIR, default_db_path, open_mode
from ..models import IPO
from ..sources.importer import apply_fetch
from .evaluate import _coverage_lines, coverage, load_rows, projected_eligible
from .gmp_observations import GMPObservation, RejectedRow, read_observations
from .nse import (
    PAST_ISSUES_URL,
    REPORTS_URL,
    DailyOpen,
    find_past_issues,
    read_bhavcopy,
    read_past_issues,
)
from .secondary import cross_check, from_gmptoday, latest_feed
from .selection import COHORT_START, COMPLETED_BY, PILOT_SIZE, select
from .validate import Finding, assemble, to_fetch_result


def _load_opens(bhav_dir: Path) -> list[DailyOpen]:
    opens: list[DailyOpen] = []
    for f in sorted(bhav_dir.glob("*")):
        if f.suffix.lower() in (".csv", ".zip"):
            opens += read_bhavcopy(f)
    return opens


def _default_gmp_files() -> list[Path]:
    """Your curated file first, then any generated ones (gmp_observations_*.csv)."""
    return [REAL_DIR / "gmp_observations.csv", *sorted(REAL_DIR.glob("gmp_observations_*.csv"))]


def _load_observations(files: list[Path]) -> tuple[list[GMPObservation], list[RejectedRow]]:
    observations: list[GMPObservation] = []
    rejected: list[RejectedRow] = []
    for f in files:
        obs, rej = read_observations(f)
        observations += obs
        rejected += [RejectedRow(r.line, r.symbol, f"{f.name}: {r.reason}") for r in rej]
    return observations, rejected


def _print_findings(findings: list[Finding]) -> None:
    if not findings:
        print("Validation: no problems found.")
        return
    by_severity = Counter(f.severity for f in findings)
    print(
        "Validation: "
        + ", ".join(f"{by_severity[s]} {s}(s)" for s in ("error", "warning", "info") if by_severity[s])
    )
    for f in sorted(findings, key=lambda f: ("error", "warning", "info").index(f.severity)):
        print(f"  [{f.severity}] {f.code} {f.symbol or ''}: {f.message}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Real database from local files.")
    parser.add_argument("--scope", choices=("pilot", "cohort"), required=True)
    parser.add_argument("--plan", action="store_true", help="List the selection and the files still needed.")
    parser.add_argument(
        "--secondary-opens",
        action="store_true",
        help="Fill missing NSE opens from the verified secondary source (rule revision 3).",
    )
    parser.add_argument("--secondary-feed", type=Path, help="Feed file to use (default: latest cached).")
    parser.add_argument("--raw-dir", type=Path, default=REAL_DIR / "raw")
    parser.add_argument(
        "--gmp",
        type=Path,
        action="append",
        help="GMP observation file (repeatable). Default: data/real/gmp_observations*.csv",
    )
    parser.add_argument("--db", type=Path, default=default_db_path("real"))
    args = parser.parse_args(argv)

    try:
        past_issues = find_past_issues(args.raw_dir)
        if past_issues is None:
            print(
                f"No NSE Past Issues CSV in {args.raw_dir}.\nDownload it by hand from "
                f"{PAST_ISSUES_URL} (Past Issues tab, Download (.csv)) and save it there "
                "unchanged. See docs/REAL_DATA.md.",
                file=sys.stderr,
            )
            return 1
        issues = read_past_issues(past_issues)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    sel = select(issues)
    chosen = sel.pilot if args.scope == "pilot" else sel.cohort
    types = Counter(i.security_type or "(blank)" for i in issues)
    print(f"{past_issues.name}: {len(issues)} rows; security types {dict(types)}")
    for reason, n in Counter(r for _, r in sel.excluded).most_common():
        print(f"  excluded {n}: {reason}")
    print(
        f"Selected {len(chosen)} IPO(s) for the {args.scope} "
        f"({'10 most recent' if args.scope == 'pilot' else f'{COHORT_START} to {COMPLETED_BY}'}; "
        f"completed by {COMPLETED_BY})."
    )
    if args.scope == "pilot" and len(chosen) < PILOT_SIZE:
        print(f"  Only {len(chosen)} match the rule; the file may not cover enough dates.")
    if not chosen:
        return 1

    opens = _load_opens(args.raw_dir / "nse_bhavcopy")
    have_dates = {d.trade_date for d in opens}
    gmp_files = args.gmp or _default_gmp_files()
    try:
        observations, rejected = _load_observations(gmp_files)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.plan:
        assembled, _ = assemble(chosen, opens, observations, rejected)
        if len(chosen) <= 20:
            for i in chosen:
                print(f"  {i.listing_date}  {i.symbol:<14} {i.company}")
        needed = sorted({i.listing_date for i in chosen})
        missing = [d for d in needed if d not in have_dates]
        print(f"CM bhavcopy needed for {len(needed)} listing date(s) from {REPORTS_URL}:")
        if len(needed) <= 20:
            for d in needed:
                print(f"  {d}  {'have' if d in have_dates else 'MISSING'}")
        print(f"{len(missing)} still to download into {args.raw_dir / 'nse_bhavcopy'}.")

        with_gmp = [a for a in assembled if a.reference is not None and a.issue.issue_price]
        eval_dates = sorted({a.issue.listing_date for a in with_gmp})
        eval_missing = [d for d in eval_dates if d not in have_dates]
        print(
            f"For the evaluation only IPOs with a reference GMP matter: {len(with_gmp)} IPO(s) "
            f"on {len(eval_dates)} listing date(s), {len(eval_missing)} of them still to download."
        )
        if eval_missing:
            dates_file = args.raw_dir.parent / f"bhavcopy_dates_needed_{args.scope}.txt"
            dates_file.write_text("".join(f"{d}\n" for d in eval_missing))
            print(f"  those dates are listed in {dates_file}")
        targets = [
            (a.issue.listing_date, implied_gain_pct(a.reference.gmp_rupees, a.issue.issue_price))
            for a in with_gmp
        ]
        print(
            f"Projected eligible walk-forward comparisons once those prices are in: "
            f"{projected_eligible(targets)} (planning estimate from GMP and listing order only, "
            "not a result)."
        )
        print(
            f"GMP: {len(chosen) - len(with_gmp)} IPO(s) have no usable reference GMP. Record "
            "observations in data/real/gmp_observations.csv, each by the end of the day "
            "before its listing date (IST)."
        )
        return 0

    assembled, findings = assemble(chosen, opens, observations, rejected)
    findings = [
        Finding("error", "duplicate_symbol", i.symbol, f"line {i.line} of {i.source_file} excluded")
        for i, reason in sel.excluded
        if reason.startswith("duplicate")
    ] + findings

    if args.secondary_opens:
        feed = args.secondary_feed or latest_feed(DATA_DIR / "snapshots" / "gmptoday")
        if feed is None or not feed.exists():
            print("error: no cached feed; run python -m gmp_check.real.gmptoday first", file=sys.stderr)
            return 1
        secondary, notes = from_gmptoday(feed, [i for i in issues if i.listing_date])
        check = cross_check(secondary, opens)
        print(f"Secondary opens from {feed}: {check.summary()}.")
        findings += [Finding("warning", "secondary_issue_mismatch", None, n) for n in notes]
        findings += [
            Finding("error", "secondary_open_mismatch", sym, f"source open {o} vs NSE {nse}")
            for sym, o, nse in check.disagreed
        ]
        if check.usable:
            by_key = {(s.listing_date, s.symbol): s for s in secondary}
            used = 0
            for a in assembled:
                if a.listing_open is None and (s := by_key.get((a.issue.listing_date, a.issue.symbol))):
                    a.secondary_open = s
                    used += 1
            findings.append(
                Finding("info", "secondary_opens_used", None, f"{used} open(s) taken from the verified secondary source")
            )
    _print_findings(findings)

    # Build into a side file and swap it in, so a failed build leaves the old database intact.
    tmp = args.db.with_name(args.db.name + ".building")
    tmp.unlink(missing_ok=True)
    factory = open_mode("real", tmp)
    with factory() as session:
        stats = apply_fetch(session, to_fetch_result(assembled))
        cov = coverage(load_rows(session))
        imported = session.query(IPO).count()
    factory.kw["bind"].dispose()
    os.replace(tmp, args.db)
    print(
        f"Rebuilt {args.db}: {imported} IPO(s), {stats.gmp_snapshots_added} GMP observation(s), "
        f"{stats.listings_added} listing price(s)."
    )
    print("Coverage:")
    for line in _coverage_lines(cov):
        print(line)
    print("Next: python -m gmp_check.real.evaluate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
