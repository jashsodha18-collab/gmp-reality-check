"""Deterministic fake IPO seed data for development and the demo deployment."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from math import log1p

from sqlalchemy.orm import Session

from .clock import now_ist
from .db import get_engine, get_session_factory, init_db
from .models import IPO, GMPSnapshot, Listing, Subscription

COMPANY_WORDS_A = [
    "Bharat", "Indus", "Sagar", "Ajanta", "Chakra", "Nilgiri", "Vayu", "Agni",
    "Prithvi", "Kanchan", "Kesari", "Mahanadi", "Rudra", "Shakti", "Trishul",
    "Vijay", "Nirmala", "Vedanta", "Sampurna", "Suryoday", "Anand", "Amrit",
    "Mayur", "Pushpak", "Garuda", "Varun", "Mithila", "Konark",
]
COMPANY_WORDS_B = [
    "Industries", "Technologies", "Pharma", "Logistics", "Chemicals", "Housing",
    "Infratech", "Microfinance", "Capital", "Agro", "Foods", "Energy", "Metals",
    "Realty", "Textiles", "Electronics", "Auto", "Biosciences", "Wellness",
    "Networks", "Ventures",
]


@dataclass
class SeedRow:
    name: str
    segment: str
    exchange: str
    issue_price: float
    issue_size_cr: float
    open_date: date
    close_date: date
    listing_date: date
    gmp_rupees: float
    gmp_captured_at: datetime
    qib_x: float
    nii_x: float
    retail_x: float
    total_x: float
    subs_captured_at: datetime
    # None for upcoming (not-yet-listed) IPOs.
    listing_open: float | None = None
    listing_close: float | None = None


def _make_name(rng: random.Random, used: set[str]) -> str:
    for _ in range(80):
        name = f"{rng.choice(COMPANY_WORDS_A)} {rng.choice(COMPANY_WORDS_B)} Ltd"
        if name not in used:
            used.add(name)
            return name
    name = f"Fake IPO {len(used) + 1} Ltd"
    used.add(name)
    return name


def _issue_terms(rng: random.Random, segment: str) -> tuple[float, float]:
    if segment == "SME":
        return float(rng.randint(40, 300)), round(rng.uniform(5, 100), 1)
    tier = rng.random()
    if tier < 0.33:
        price = rng.randint(80, 150)
    elif tier < 0.75:
        price = rng.randint(150, 450)
    else:
        price = rng.randint(450, 900)
    return float(price), round(rng.uniform(100, 3000), 1)


def _total_subscription(rng: random.Random) -> float:
    r = rng.random()
    if r < 0.25:
        return round(rng.uniform(0.5, 5), 1)
    if r < 0.60:
        return round(rng.uniform(5, 20), 1)
    if r < 0.85:
        return round(rng.uniform(20, 50), 1)
    return round(rng.uniform(50, 400), 1)


def _gmp_pct(rng: random.Random, total_x: float) -> float:
    # Rises with subscription but flattens out (log), as real GMPs rarely run away.
    return max(-10.0, 3 + 12 * log1p(total_x) + rng.gauss(0, 8))


def _category_splits(rng: random.Random, total_x: float) -> tuple[float, float, float]:
    return (
        round(total_x * rng.uniform(0.3, 2.5), 1),
        round(total_x * rng.uniform(0.3, 3.0), 1),
        round(total_x * rng.uniform(0.3, 2.0), 1),
    )


def generate_rows(
    n_mainboard: int = 160,
    n_sme: int = 60,
    n_upcoming: int = 4,
    seed: int = 42,
    as_of: date = date(2026, 12, 1),
) -> list[SeedRow]:
    """Fake IPOs listed over the ~5 years before ``as_of``, plus a few in bidding now.

    Every GMP snapshot is captured before its IPO's listing-day cutoff, and
    nothing is captured after ``as_of``.
    """
    rng = random.Random(seed)
    rows: list[SeedRow] = []
    used_names: set[str] = set()
    midnight = datetime.combine(as_of, time(0))

    for _ in range(n_upcoming):
        name = _make_name(rng, used_names)
        segment = "Mainboard" if rng.random() < 0.7 else "SME"
        issue_price, size_cr = _issue_terms(rng, segment)
        open_dt = as_of - timedelta(days=rng.randint(1, 3))
        close_dt = open_dt + timedelta(days=2)
        listing_dt = close_dt + timedelta(days=3)
        captured = midnight - timedelta(hours=rng.randint(2, 12))
        total_x = _total_subscription(rng)
        qib, nii, retail = _category_splits(rng, total_x)
        rows.append(
            SeedRow(
                name=name,
                segment=segment,
                exchange=rng.choice(["BSE", "NSE", "BSE,NSE"]),
                issue_price=issue_price,
                issue_size_cr=size_cr,
                open_date=open_dt,
                close_date=close_dt,
                listing_date=listing_dt,
                gmp_rupees=round(issue_price * _gmp_pct(rng, total_x) / 100, 1),
                gmp_captured_at=captured,
                qib_x=qib,
                nii_x=nii,
                retail_x=retail,
                total_x=total_x,
                subs_captured_at=(
                    datetime.combine(close_dt, time(18, 0)) if close_dt < as_of else captured
                ),
            )
        )

    for segment, count in [("Mainboard", n_mainboard), ("SME", n_sme)]:
        for _ in range(count):
            name = _make_name(rng, used_names)
            issue_price, size_cr = _issue_terms(rng, segment)
            listing_dt = as_of - timedelta(days=rng.randint(30, 5 * 365))
            close_dt = listing_dt - timedelta(days=rng.randint(3, 6))
            open_dt = close_dt - timedelta(days=2)
            captured = datetime.combine(close_dt, time(18, 0))
            total_x = _total_subscription(rng)
            gmp_pct = _gmp_pct(rng, total_x)
            actual_pct = gmp_pct * rng.uniform(0.5, 1.05) + rng.gauss(0, 8)
            if rng.random() < 0.08:
                actual_pct = -abs(actual_pct) * rng.uniform(0.3, 0.9)
            listing_open = round(issue_price * (1 + actual_pct / 100), 2)
            qib, nii, retail = _category_splits(rng, total_x)
            rows.append(
                SeedRow(
                    name=name,
                    segment=segment,
                    exchange=rng.choice(["BSE", "NSE", "BSE,NSE"]),
                    issue_price=issue_price,
                    issue_size_cr=size_cr,
                    open_date=open_dt,
                    close_date=close_dt,
                    listing_date=listing_dt,
                    gmp_rupees=round(issue_price * gmp_pct / 100, 1),
                    gmp_captured_at=captured,
                    qib_x=qib,
                    nii_x=nii,
                    retail_x=retail,
                    total_x=total_x,
                    subs_captured_at=captured,
                    listing_open=listing_open,
                    listing_close=round(listing_open * (1 + rng.gauss(0, 5) / 100), 2),
                )
            )
    return rows


def seed_db(session: Session, rows: list[SeedRow] | None = None) -> int:
    if rows is None:
        rows = generate_rows(as_of=now_ist().date())
    for row in rows:
        ipo = IPO(
            name=row.name,
            segment=row.segment,
            exchange=row.exchange,
            issue_price=row.issue_price,
            issue_size_cr=row.issue_size_cr,
            open_date=row.open_date,
            close_date=row.close_date,
            listing_date=row.listing_date,
        )
        session.add(ipo)
        session.flush()
        session.add(
            GMPSnapshot(
                ipo_id=ipo.id,
                captured_at=row.gmp_captured_at,
                gmp_rupees=row.gmp_rupees,
                source="seed:fake",
            )
        )
        session.add(
            Subscription(
                ipo_id=ipo.id,
                qib_x=row.qib_x,
                nii_x=row.nii_x,
                retail_x=row.retail_x,
                total_x=row.total_x,
                source="seed:fake",
                captured_at=row.subs_captured_at,
            )
        )
        if row.listing_open is not None:
            session.add(
                Listing(
                    ipo_id=ipo.id,
                    listing_open=row.listing_open,
                    listing_close=row.listing_close,
                    source="seed:fake",
                    captured_at=datetime.combine(row.listing_date, time(16, 0)),
                )
            )
    session.commit()
    return len(rows)


def main() -> None:
    engine = get_engine()
    init_db(engine)
    SessionFactory = get_session_factory(engine)
    with SessionFactory() as session:
        count = seed_db(session)
    print(f"Seeded {count} fake IPOs into {engine.url}")


if __name__ == "__main__":
    main()
