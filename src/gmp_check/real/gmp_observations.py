"""Read hand-recorded GMP observations (data/real/gmp_observations.csv).

Columns: symbol, gmp_rupees, observed_at, precision, source_name, source_url, notes.
Every column but notes is required. A row missing any of them is unverifiable and
rejected with a reason; it is never guessed. ``0`` is a real observation.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path

from .nse import parse_nse_date

REQUIRED_COLUMNS = (
    "symbol",
    "gmp_rupees",
    "observed_at",
    "precision",
    "source_name",
    "source_url",
)
_DATETIME_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S")


@dataclass(frozen=True)
class GMPObservation:
    symbol: str
    gmp_rupees: float
    captured_at: datetime  # IST; 00:00 when captured_precision is "date"
    captured_precision: str  # "date" or "datetime"
    source_name: str
    source_url: str
    line: int


@dataclass(frozen=True)
class RejectedRow:
    line: int
    symbol: str
    reason: str


def _parse_gmp(value: str) -> float | None:
    s = value.strip().replace(",", "").removeprefix("₹").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_datetime(value: str) -> datetime | None:
    for fmt in _DATETIME_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    return None


def read_observations(path: Path) -> tuple[list[GMPObservation], list[RejectedRow]]:
    path = Path(path)
    if not path.exists():
        return [], []
    observations: list[GMPObservation] = []
    rejected: list[RejectedRow] = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name}: missing column(s) {missing}")
        for line, row in enumerate(reader, start=2):
            cells = {k: (v or "").strip() for k, v in row.items() if k}
            # A row with only a symbol (and maybe notes) is a placeholder still to fill in.
            if not any(cells[c] for c in REQUIRED_COLUMNS if c != "symbol"):
                continue
            symbol = cells["symbol"].upper()
            problems = []
            if not symbol:
                problems.append("no symbol")
            value = _parse_gmp(cells["gmp_rupees"])
            if value is None:
                problems.append("GMP missing or not a number")
            precision = cells["precision"].lower()
            captured = None
            if precision == "datetime":
                captured = _parse_datetime(cells["observed_at"])
                if captured is None:
                    problems.append("precision 'datetime' needs a date and time (YYYY-MM-DD HH:MM)")
            elif precision == "date":
                day = parse_nse_date(cells["observed_at"].split(" ")[0].split("T")[0])
                if day is None:
                    problems.append("observed_at is not a date")
                else:
                    captured = datetime.combine(day, time.min)
            else:
                problems.append("precision must be 'date' or 'datetime'")
            if not cells["source_name"]:
                problems.append("no source name")
            if not cells["source_url"].startswith(("https://", "http://")):
                problems.append("no source URL")

            if problems:
                rejected.append(RejectedRow(line=line, symbol=symbol, reason="; ".join(problems)))
            else:
                observations.append(
                    GMPObservation(
                        symbol=symbol,
                        gmp_rupees=value,
                        captured_at=captured,
                        captured_precision=precision,
                        source_name=cells["source_name"],
                        source_url=cells["source_url"],
                        line=line,
                    )
                )
    return observations, rejected
