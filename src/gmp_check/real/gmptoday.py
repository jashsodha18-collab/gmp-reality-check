"""IPO GMP Today's licensed accuracy feed, turned into GMP observations.

https://gmptoday.in/api/accuracy.json is published under CC BY 4.0 ("Use it anywhere,
including commercially", with a link to https://gmptoday.in), and the site's robots.txt
allows this fetch. For each NSE listing it gives the site's last multi-tracker median
GMP before listing and the day it was read, so observations have date precision.
Coverage starts in August 2026 and contains no third-party history.

Usage:
    python -m gmp_check.real.gmptoday             # fetch (once per IST day) and write observations
    python -m gmp_check.real.gmptoday --offline   # use today's cached copy only
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib import robotparser

import httpx

from ..clock import now_ist
from ..db import DATA_DIR, REAL_DIR
from .gmp_observations import read_observations
from .nse import OfficialIssue, find_past_issues, read_past_issues
from .selection import select

FEED_URL = "https://gmptoday.in/api/accuracy.json"
ROBOTS_URL = "https://gmptoday.in/robots.txt"
SOURCE_NAME = "IPO GMP Today"
USER_AGENT = "gmp-reality-check/0.1 (non-commercial research tool)"
OUT_FILE = REAL_DIR / "gmp_observations_gmptoday.csv"
OBS_COLUMNS = ("symbol", "gmp_rupees", "observed_at", "precision", "source_name", "source_url", "notes")


def cache_path(day: date) -> Path:
    return DATA_DIR / "snapshots" / "gmptoday" / day.isoformat() / "accuracy.json"


def fetch_feed(day: date | None = None, transport: httpx.BaseTransport | None = None) -> Path:
    """Download the feed at most once per IST day, after checking robots.txt."""
    path = cache_path(day or now_ist().date())
    if path.exists():
        return path
    with httpx.Client(
        headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True, transport=transport
    ) as client:
        robots = robotparser.RobotFileParser()
        robots.parse(client.get(ROBOTS_URL).text.splitlines())
        if not robots.can_fetch(USER_AGENT, FEED_URL):
            raise PermissionError(f"robots.txt disallows {FEED_URL}")
        time.sleep(1)  # one request per second
        resp = client.get(FEED_URL)
        resp.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(resp.content)
    return path


@dataclass(frozen=True)
class FeedRow:
    name: str
    segment: str
    listed: date | None
    gmp: float | None
    gmp_min: float | None
    gmp_max: float | None
    trackers: int | None
    read_on: date | None
    issue: float | None = None
    open: float | None = None  # NSE's listing-day opening price, as the feed states


def _num(value) -> float | None:
    return None if value in (None, "") else float(value)


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def read_feed(path: Path) -> tuple[list[FeedRow], dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = [
        FeedRow(
            name=str(r.get("name", "")),
            segment=str(r.get("type", "")),
            listed=_day(r.get("listed")),
            gmp=_num(r.get("gmp")),
            gmp_min=_num(r.get("gmp_min")),
            gmp_max=_num(r.get("gmp_max")),
            trackers=int(r["n"]) if r.get("n") not in (None, "") else None,
            read_on=_day(r.get("read_on")),
            issue=_num(r.get("issue")),
            open=_num(r.get("open")),
        )
        for r in data.get("rows", [])
    ]
    meta = {k: data.get(k) for k in ("dataset", "licence", "generated_at", "coverage")}
    return rows, meta


_SUFFIX = re.compile(r"\b(limited|ltd)\b\.?", re.IGNORECASE)


def normalise_name(name: str) -> str:
    s = _SUFFIX.sub(" ", name.lower().replace("&", " and "))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", s)).strip()


@dataclass(frozen=True)
class Matched:
    row: FeedRow
    issue: OfficialIssue


def match(
    rows: list[FeedRow], issues: list[OfficialIssue]
) -> tuple[list[Matched], list[tuple[FeedRow, str]]]:
    """Pair feed rows with NSE issues listed the same day under the same company name."""
    by_day: dict[date, list[OfficialIssue]] = defaultdict(list)
    for issue in issues:
        by_day[issue.listing_date].append(issue)
    matched: list[Matched] = []
    unmatched: list[tuple[FeedRow, str]] = []
    for row in rows:
        target = normalise_name(row.name)
        same_day = by_day.get(row.listed, [])
        exact = [i for i in same_day if normalise_name(i.company) == target]
        candidates = exact or [
            i
            for i in same_day
            if normalise_name(i.company).startswith(target) or target.startswith(normalise_name(i.company))
        ]
        if len(candidates) == 1:
            matched.append(Matched(row, candidates[0]))
        elif candidates:
            unmatched.append((row, f"ambiguous: {sorted(i.symbol for i in candidates)}"))
        else:
            unmatched.append((row, "no main-board IPO of that name listed that day"))
    return matched, unmatched


def observation_rows(matched: list[Matched], skip_symbols: set[str]) -> list[dict[str, str]]:
    out = []
    for m in matched:
        r = m.row
        if r.gmp is None or r.read_on is None or m.issue.symbol in skip_symbols:
            continue
        spread = (
            f", range INR {r.gmp_min:g}-{r.gmp_max:g}"
            if r.gmp_min is not None and r.gmp_max is not None
            else ""
        )
        out.append(
            {
                "symbol": m.issue.symbol,
                "gmp_rupees": f"{r.gmp:g}",
                "observed_at": r.read_on.isoformat(),
                "precision": "date",
                "source_name": SOURCE_NAME,
                "source_url": FEED_URL,
                "notes": (
                    f"last multi-tracker median before listing ({r.trackers} trackers{spread}); "
                    "CC BY 4.0, data: https://gmptoday.in"
                ),
            }
        )
    return sorted(out, key=lambda o: (o["observed_at"], o["symbol"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GMP observations from IPO GMP Today (CC BY 4.0).")
    parser.add_argument("--offline", action="store_true", help="Use today's cached feed; don't fetch.")
    parser.add_argument("--feed", type=Path, help="A saved copy of the feed to use instead.")
    parser.add_argument("--raw-dir", type=Path, default=REAL_DIR / "raw")
    parser.add_argument("--manual", type=Path, default=REAL_DIR / "gmp_observations.csv")
    parser.add_argument("--out", type=Path, default=OUT_FILE)
    args = parser.parse_args(argv)

    feed = args.feed or (cache_path(now_ist().date()) if args.offline else fetch_feed())
    if not feed.exists():
        print(f"error: no feed at {feed}", file=sys.stderr)
        return 1
    past_issues = find_past_issues(args.raw_dir)
    if past_issues is None:
        print("error: the NSE Past Issues CSV is needed to match names to symbols", file=sys.stderr)
        return 1

    rows, meta = read_feed(feed)
    cohort = select(read_past_issues(past_issues)).cohort
    matched, unmatched = match(rows, cohort)
    curated, _ = read_observations(args.manual)
    keep_manual = {o.symbol for o in curated}
    out = observation_rows(matched, keep_manual)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=OBS_COLUMNS)
        writer.writeheader()
        writer.writerows(out)

    print(f"Feed: {feed} (generated {meta['generated_at']}, licence {meta['licence']})")
    print(f"  coverage: {meta['coverage']}")
    print(
        f"  {len(rows)} rows; matched to cohort IPOs: {len(matched)}; "
        f"kept from your curated file instead: {sum(1 for m in matched if m.issue.symbol in keep_manual)}"
    )
    for (reason, segment), n in Counter((r, row.segment) for row, r in unmatched).most_common():
        print(f"  not matched ({segment}): {n} - {reason}")
    print(f"Wrote {len(out)} observation(s) to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
