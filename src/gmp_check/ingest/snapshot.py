"""Daily snapshot runner.

Fetches from every configured source and persists new records. One failing
source does not stop the others. Exit code is 0 if every source succeeded,
1 if any errored or no sources were configured.

Usage:
    python -m gmp_check.ingest.snapshot --mode real --csv path/to/file.csv [--csv another.csv]
    python -m gmp_check.ingest.snapshot --mode real --csv file.csv --dry-run

Schedule example (cron, 6 PM daily):
    0 18 * * *  cd ~/gmp-reality-check && .venv/bin/python -m gmp_check.ingest.snapshot \\
                    --mode real --csv ~/Downloads/gmp_latest.csv >> data/logs/cron.out 2>&1
"""
from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable

from sqlalchemy.orm import Session

from ..db import DATA_DIR, MODES, Mode, open_mode
from ..sources.base import Source
from ..sources.csv_source import CSVSource
from ..sources.importer import ImportStats, apply_fetch

log = logging.getLogger("gmp_check.snapshot")

SessionFactory = Callable[[], Session]


@dataclass
class SourceOutcome:
    name: str
    stats: ImportStats | None
    error: str | None

    @property
    def ok(self) -> bool:
        return self.error is None


def _source_label(source: Source) -> str:
    label = getattr(source, "name", type(source).__name__)
    path = getattr(source, "path", None)
    return f"{label}:{path.name}" if path else label


def run_sources(
    sources: list[Source],
    session_factory: SessionFactory,
    dry_run: bool = False,
) -> list[SourceOutcome]:
    """Run every source in order. Never raises — errors land in the returned outcomes."""
    outcomes: list[SourceOutcome] = []
    for source in sources:
        label = _source_label(source)
        log.info("Running source: %s", label)
        try:
            result = source.fetch()
            log.info(
                "  fetched: %d IPOs, %d GMP, %d subs, %d listings",
                len(result.ipos),
                len(result.gmp_snapshots),
                len(result.subscriptions),
                len(result.listings),
            )
            if dry_run:
                log.info("  dry-run: not committing")
                outcomes.append(SourceOutcome(name=label, stats=ImportStats(), error=None))
                continue
            with session_factory() as session:
                stats = apply_fetch(session, result)
            log.info("  committed: %s", stats.as_dict())
            outcomes.append(SourceOutcome(name=label, stats=stats, error=None))
        except Exception as exc:  # noqa: BLE001
            log.exception("source %s failed", label)
            outcomes.append(SourceOutcome(name=label, stats=None, error=str(exc)))
    return outcomes


def build_sources(csv_paths: list[str] | None) -> list[Source]:
    sources: list[Source] = []
    for raw in csv_paths or []:
        p = Path(raw)
        if not p.exists():
            log.error("CSV not found, skipping: %s", p)
            continue
        sources.append(CSVSource(p))
    return sources


def _session_factory(mode: Mode) -> SessionFactory:
    return open_mode(mode)


def _setup_logging(verbose: bool, log_file: Path | None) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = "%(asctime)s %(levelname)s %(message)s"
    root = logging.getLogger()
    root.setLevel(level)
    # Only configure handlers once (idempotent for repeated invocations).
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        stderr = logging.StreamHandler(sys.stderr)
        stderr.setFormatter(logging.Formatter(fmt))
        root.addHandler(stderr)
    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        if not any(
            isinstance(h, logging.FileHandler) and Path(h.baseFilename) == log_file
            for h in root.handlers
        ):
            fh = logging.FileHandler(log_file)
            fh.setFormatter(logging.Formatter(fmt))
            root.addHandler(fh)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Daily GMP snapshot runner.")
    parser.add_argument(
        "--csv",
        action="append",
        metavar="PATH",
        help="CSV file to import (may be passed multiple times).",
    )
    parser.add_argument(
        "--mode",
        choices=MODES,
        required=True,
        help="Database to write to. The Real database refuses synthetic rows.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse each source but do not commit.",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)

    _setup_logging(args.verbose, DATA_DIR / "logs" / "snapshot.log")
    log.info("Snapshot run start: %s", datetime.now().isoformat(timespec="seconds"))

    sources = build_sources(args.csv)
    if not sources:
        log.warning("No sources configured. Pass --csv PATH (or wire up another adapter).")
        return 1

    outcomes = run_sources(sources, _session_factory(args.mode), dry_run=args.dry_run)
    ok = sum(1 for o in outcomes if o.ok)
    errored = len(outcomes) - ok
    log.info("Snapshot run done. Succeeded: %d, errored: %d", ok, errored)
    for o in outcomes:
        if o.error:
            log.error("  %s: %s", o.name, o.error)
    return 1 if errored else 0


if __name__ == "__main__":
    sys.exit(main())
