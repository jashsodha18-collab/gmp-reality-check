"""CLI: import a CSV of IPO data into the database."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from ..db import get_engine, get_session_factory, init_db
from ..sources.csv_source import CSVSource
from ..sources.importer import apply_fetch


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Import IPO data from a CSV file (see src/gmp_check/sources/csv_source.py for column reference)."
    )
    parser.add_argument("path", type=Path, help="Path to the CSV file.")
    args = parser.parse_args(argv)

    if not args.path.exists():
        print(f"error: file not found: {args.path}", file=sys.stderr)
        return 1

    try:
        source = CSVSource(args.path)
        result = source.fetch()
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Parsed from {args.path.name}: "
        f"{len(result.ipos)} IPOs, "
        f"{len(result.gmp_snapshots)} GMP snapshots, "
        f"{len(result.subscriptions)} subscriptions, "
        f"{len(result.listings)} listings."
    )

    engine = get_engine()
    init_db(engine)
    SF = get_session_factory(engine)
    with SF() as session:
        stats = apply_fetch(session, result)

    print("Committed to DB:")
    for key, value in stats.as_dict().items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
