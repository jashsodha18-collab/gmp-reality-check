"""Deterministic fake IPO seed data for development and tests."""
from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy.orm import Session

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
    qib_x: float
    nii_x: float
    retail_x: float
    total_x: float
    # Listing may be None for upcoming (not-yet-listed) IPOs.
    listing_open: float | None = None
    listing_close: float | None = None

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SeedRow):
            return NotImplemented
        return vars(self) == vars(other)


def _make_name(rng: random.Random, used: set[str]) -> str:
    for _ in range(80):
        name = f"{rng.choice(COMPANY_WORDS_A)} {rng.choice(COMPANY_WORDS_B)} Ltd"
        if name not in used:
            used.add(name)
            return name
    name = f"Fake IPO {len(used) + 1} Ltd"
    used.add(name)
    return name


def generate_rows(
    n_mainboard: int = 42,
    n_sme: int = 18,
    n_upcoming: int = 4,
    seed: int = 42,
    as_of: date = date(2026, 12, 1),
) -> list[SeedRow]:
    """Generate fake IPOs spanning the last ~5 years, plus a few upcoming ones (no listing yet)."""
    rng = random.Random(seed)
    rows: list[SeedRow] = []
    used_names: set[str] = set()

    for _ in range(n_upcoming):
        name = _make_name(rng, used_names)
        listing_dt = as_of + timedelta(days=rng.randint(3, 30))
        close_dt = listing_dt - timedelta(days=rng.randint(4, 10))
        open_dt = close_dt - timedelta(days=rng.randint(2, 3))
        segment = "Mainboard" if rng.random() < 0.7 else "SME"
        if segment == "Mainboard":
            issue_price = float(rng.randint(150, 600))
            size_cr = round(rng.uniform(200, 2000), 1)
        else:
            issue_price = float(rng.randint(60, 250))
            size_cr = round(rng.uniform(10, 80), 1)
        total_x = round(rng.uniform(3, 60), 1)
        base_gmp_pct = 5 + total_x * 0.5 + rng.gauss(0, 10)
        base_gmp_pct = max(-5, base_gmp_pct)
        gmp_rupees = round(issue_price * base_gmp_pct / 100, 1)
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
                gmp_rupees=gmp_rupees,
                qib_x=round(total_x * rng.uniform(0.3, 2.5), 1),
                nii_x=round(total_x * rng.uniform(0.3, 3.0), 1),
                retail_x=round(total_x * rng.uniform(0.3, 2.0), 1),
                total_x=total_x,
                listing_open=None,
                listing_close=None,
            )
        )

    for segment, count in [("Mainboard", n_mainboard), ("SME", n_sme)]:
        for _ in range(count):
            name = _make_name(rng, used_names)
            days_ago = rng.randint(30, 5 * 365)
            listing_dt = as_of - timedelta(days=days_ago)
            close_dt = listing_dt - timedelta(days=rng.randint(4, 10))
            open_dt = close_dt - timedelta(days=rng.randint(2, 3))

            if segment == "Mainboard":
                tier = rng.random()
                if tier < 0.33:
                    issue_price = float(rng.randint(80, 150))
                elif tier < 0.75:
                    issue_price = float(rng.randint(150, 450))
                else:
                    issue_price = float(rng.randint(450, 900))
                size_cr = round(rng.uniform(100, 3000), 1)
            else:
                issue_price = float(rng.randint(40, 300))
                size_cr = round(rng.uniform(5, 100), 1)

            r = rng.random()
            if r < 0.25:
                total_x = round(rng.uniform(0.5, 5), 1)
            elif r < 0.60:
                total_x = round(rng.uniform(5, 20), 1)
            elif r < 0.85:
                total_x = round(rng.uniform(20, 50), 1)
            else:
                total_x = round(rng.uniform(50, 400), 1)

            base_gmp_pct = 2 + total_x * 0.8 + rng.gauss(0, 15)
            base_gmp_pct = max(-12, base_gmp_pct)
            gmp_rupees = round(issue_price * base_gmp_pct / 100, 1)

            actual_pct = base_gmp_pct * rng.uniform(0.4, 1.1) + rng.gauss(0, 10)
            if rng.random() < 0.08:
                actual_pct = -abs(actual_pct) * rng.uniform(0.3, 0.9)
            listing_open = round(issue_price * (1 + actual_pct / 100), 2)
            close_delta = rng.gauss(0, 5)
            listing_close = round(listing_open * (1 + close_delta / 100), 2)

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
                    gmp_rupees=gmp_rupees,
                    qib_x=round(total_x * rng.uniform(0.3, 2.5), 1),
                    nii_x=round(total_x * rng.uniform(0.3, 3.0), 1),
                    retail_x=round(total_x * rng.uniform(0.3, 2.0), 1),
                    total_x=total_x,
                    listing_open=listing_open,
                    listing_close=listing_close,
                )
            )
    return rows


def seed_db(session: Session, rows: list[SeedRow] | None = None) -> int:
    if rows is None:
        rows = generate_rows()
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
        captured = datetime.combine(row.close_date, datetime.min.time())
        session.add(
            GMPSnapshot(
                ipo_id=ipo.id,
                captured_at=captured,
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
                captured_at=captured,
            )
        )
        if row.listing_open is not None:
            session.add(
                Listing(
                    ipo_id=ipo.id,
                    listing_open=row.listing_open,
                    listing_close=row.listing_close,
                    source="seed:fake",
                    captured_at=datetime.combine(row.listing_date, datetime.min.time()),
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
