from __future__ import annotations

import re
from datetime import date, datetime, time

import pytest
from sqlalchemy.exc import IntegrityError

from gmp_check.analysis import prediction_cutoff
from gmp_check.db import (
    ModeMismatchError,
    default_db_path,
    get_engine,
    get_session_factory,
    init_db,
    open_mode,
)
from gmp_check.models import GMPSnapshot, IPO, Listing, Subscription
from gmp_check.seed import generate_rows, seed_db


@pytest.fixture
def session(tmp_path):
    engine = get_engine(tmp_path / "test.db")
    init_db(engine, "demo")
    SessionFactory = get_session_factory(engine)
    with SessionFactory() as s:
        yield s


def test_tables_created(session):
    assert session.query(IPO).count() == 0
    assert session.query(GMPSnapshot).count() == 0
    assert session.query(Subscription).count() == 0
    assert session.query(Listing).count() == 0


def test_insert_ipo(session):
    ipo = IPO(
        name="Foo Ltd",
        segment="Mainboard",
        exchange="BSE",
        issue_price=100.0,
        listing_date=date(2026, 1, 1),
    )
    session.add(ipo)
    session.commit()
    assert ipo.id is not None


def test_segment_check_constraint(session):
    session.add(IPO(name="Bad", segment="OTHER", exchange="BSE", issue_price=100))
    with pytest.raises(IntegrityError):
        session.commit()


def test_unique_name_listing(session):
    a = IPO(name="A", segment="Mainboard", exchange="BSE", issue_price=100, listing_date=date(2026, 1, 1))
    b = IPO(name="A", segment="Mainboard", exchange="BSE", issue_price=100, listing_date=date(2026, 1, 1))
    session.add_all([a, b])
    with pytest.raises(IntegrityError):
        session.commit()


def test_seed_counts(session):
    rows = generate_rows(n_mainboard=5, n_sme=3, n_upcoming=0, seed=1)
    count = seed_db(session, rows)
    assert count == 8
    assert session.query(IPO).count() == 8
    assert session.query(GMPSnapshot).count() == 8
    assert session.query(Subscription).count() == 8
    assert session.query(Listing).count() == 8


def test_seed_upcoming_has_no_listing(session):
    rows = generate_rows(n_mainboard=2, n_sme=1, n_upcoming=3, seed=1)
    seed_db(session, rows)
    assert session.query(IPO).count() == 6
    assert session.query(GMPSnapshot).count() == 6
    assert session.query(Subscription).count() == 6
    assert session.query(Listing).count() == 3


def test_seed_deterministic():
    rows1 = generate_rows(n_mainboard=5, n_sme=3, seed=42)
    rows2 = generate_rows(n_mainboard=5, n_sme=3, seed=42)
    assert rows1 == rows2


def test_seed_snapshots_respect_time():
    as_of = date(2026, 12, 1)
    for r in generate_rows(seed=3, as_of=as_of):
        # Never captured after the prior-day cutoff (no look-ahead) or in the future.
        assert r.gmp_captured_at <= prediction_cutoff(r.listing_date)
        assert r.gmp_captured_at < datetime.combine(as_of, time(0))
        assert r.subs_captured_at < datetime.combine(as_of, time(0))


class TestModes:
    def test_demo_and_real_live_in_different_files(self):
        assert default_db_path("demo") != default_db_path("real")

    def test_mode_is_stamped_and_enforced(self, tmp_path):
        engine = get_engine(tmp_path / "x.db")
        init_db(engine, "real")
        init_db(engine, "real")  # idempotent
        with pytest.raises(ModeMismatchError):
            init_db(engine, "demo")

    def test_seed_refuses_real_database(self, tmp_path):
        with open_mode("real", tmp_path / "real.db")() as s:
            with pytest.raises(ModeMismatchError):
                seed_db(s, generate_rows(n_mainboard=2, n_sme=0, n_upcoming=0))
            assert s.query(IPO).count() == 0

    def test_unknown_mode_rejected(self, tmp_path):
        with pytest.raises(ValueError):
            init_db(get_engine(tmp_path / "y.db"), "staging")  # type: ignore[arg-type]


def test_seed_names_are_obviously_fictional():
    names = [r.name for r in generate_rows(seed=5)]
    assert len(set(names)) == len(names)
    assert all(re.fullmatch(r"Demo [A-Za-z]+ \d{3}", n) for n in names)


def test_seed_segments_present():
    rows = generate_rows(n_mainboard=10, n_sme=5, n_upcoming=0, seed=7)
    segments = {r.segment for r in rows}
    assert segments == {"Mainboard", "SME"}
