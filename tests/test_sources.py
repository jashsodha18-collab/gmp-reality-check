from __future__ import annotations

import textwrap
from datetime import date, datetime
from pathlib import Path

import pytest

from gmp_check.db import ModeMismatchError, get_engine, get_session_factory, init_db, open_mode
from gmp_check.models import GMPSnapshot, IPO, Listing, Subscription
from gmp_check.sources.csv_source import CSVSource, parse_date, parse_datetime, parse_float
from gmp_check.sources.importer import apply_fetch

FIXTURE = Path(__file__).parent / "fixtures" / "sample_ipos.csv"


@pytest.fixture
def session(tmp_path):
    engine = get_engine(tmp_path / "test.db")
    init_db(engine, "demo")
    SF = get_session_factory(engine)
    with SF() as s:
        yield s


def _write_csv(tmp_path, content: str) -> Path:
    path = tmp_path / "ipo.csv"
    path.write_text(textwrap.dedent(content).lstrip())
    return path


class TestParsers:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("100", 100.0),
            ("1,234.5", 1234.5),
            ("  42 ", 42.0),
            ("", None),
            (None, None),
            ("not a number", None),
        ],
    )
    def test_parse_float(self, raw, expected):
        assert parse_float(raw) == expected

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("2024-09-17", date(2024, 9, 17)),
            ("17/09/2024", date(2024, 9, 17)),
            ("17-09-2024", date(2024, 9, 17)),
            ("17 Sep 2024", date(2024, 9, 17)),
            ("", None),
            ("garbage", None),
        ],
    )
    def test_parse_date(self, raw, expected):
        assert parse_date(raw) == expected

    def test_parse_datetime_formats(self):
        assert parse_datetime("2024-09-12 18:00:00") == datetime(2024, 9, 12, 18, 0)
        assert parse_datetime("2024-09-12T18:30:00") == datetime(2024, 9, 12, 18, 30)
        assert parse_datetime("2024-09-12") == datetime(2024, 9, 12)
        assert parse_datetime("") is None


class TestCSVSource:
    def test_fixture_parses(self):
        result = CSVSource(FIXTURE).fetch()
        assert len(result.ipos) == 4
        assert len(result.gmp_snapshots) == 3  # Delta has no GMP
        assert len(result.subscriptions) == 3
        assert len(result.listings) == 3

        alpha = next(i for i in result.ipos if i.name == "Fixture Alpha Ltd")
        assert alpha.segment == "Mainboard"
        assert alpha.issue_price == 320
        assert alpha.listing_date == date(2024, 9, 17)

        delta = next(i for i in result.ipos if i.name == "Fixture Delta Ltd")
        assert delta.listing_date is None

    def test_missing_required_column(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment
            Foo Ltd,Mainboard
            """,
        )
        with pytest.raises(ValueError, match="missing required column"):
            CSVSource(path).fetch()

    def test_invalid_segment(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price
            Foo Ltd,UNKNOWN,100
            """,
        )
        with pytest.raises(ValueError, match="segment"):
            CSVSource(path).fetch()

    def test_invalid_issue_price(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price
            Foo Ltd,Mainboard,0
            """,
        )
        with pytest.raises(ValueError, match="issue_price"):
            CSVSource(path).fetch()

    def test_blank_optional_fields_become_none(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price,gmp_rupees,total_x,listing_open
            Foo Ltd,Mainboard,100,,,
            """,
        )
        result = CSVSource(path).fetch()
        assert len(result.ipos) == 1
        assert result.gmp_snapshots == []
        assert result.subscriptions == []
        assert result.listings == []

    def test_subscription_emitted_when_any_field_present(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price,qib_x
            Foo Ltd,Mainboard,100,12.5
            """,
        )
        result = CSVSource(path).fetch()
        assert len(result.subscriptions) == 1
        assert result.subscriptions[0].qib_x == 12.5
        assert result.subscriptions[0].total_x is None

    def test_source_defaults_to_filename(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price,gmp_rupees,gmp_captured_at,listing_date
            Foo Ltd,Mainboard,100,10,2024-01-14 18:00,2024-01-15
            """,
        )
        result = CSVSource(path).fetch()
        assert result.gmp_snapshots[0].source == "csv:ipo.csv"
        assert result.gmp_snapshots[0].captured_precision == "datetime"

    def test_gmp_without_timestamp_is_rejected(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price,gmp_rupees,listing_date
            Foo Ltd,Mainboard,100,10,2024-01-15
            """,
        )
        with pytest.raises(ValueError, match="gmp_captured_at"):
            CSVSource(path).fetch()

    def test_date_only_timestamp_has_date_precision(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price,gmp_rupees,gmp_captured_at,listing_date
            Foo Ltd,Mainboard,100,0,2024-01-14,2024-01-15
            """,
        )
        snap = CSVSource(path).fetch().gmp_snapshots[0]
        assert snap.captured_precision == "date"
        assert snap.gmp_rupees == 0  # zero GMP is a value, not a blank

    def test_line_number_in_error(self, tmp_path):
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price
            Good Ltd,Mainboard,100
            Bad Ltd,Wrong,100
            """,
        )
        with pytest.raises(ValueError, match=r":3:"):
            CSVSource(path).fetch()


class TestImporter:
    def test_fresh_import(self, session):
        result = CSVSource(FIXTURE).fetch()
        stats = apply_fetch(session, result)
        assert stats.ipos_added == 4
        assert stats.gmp_snapshots_added == 3
        assert stats.subs_added == 3
        assert stats.listings_added == 3
        assert stats.skipped_orphans == 0
        assert session.query(IPO).count() == 4
        assert session.query(GMPSnapshot).count() == 3
        assert session.query(Listing).count() == 3

    def test_idempotent_reimport(self, session):
        result = CSVSource(FIXTURE).fetch()
        apply_fetch(session, result)

        result2 = CSVSource(FIXTURE).fetch()
        stats = apply_fetch(session, result2)
        assert stats.ipos_added == 0
        assert stats.gmp_snapshots_added == 0
        assert stats.gmp_snapshots_skipped == 3
        assert stats.subs_added == 0
        assert stats.listings_added == 0
        assert session.query(IPO).count() == 4
        assert session.query(GMPSnapshot).count() == 3

    def test_update_fills_missing_fields_only(self, session, tmp_path):
        # Initial: Alpha with issue_size_cr=850.5
        apply_fetch(session, CSVSource(FIXTURE).fetch())
        before = session.query(IPO).filter(IPO.name == "Fixture Alpha Ltd").one()
        assert before.issue_size_cr == 850.5
        assert before.exchange == "NSE"

        # Re-import with blank issue_size_cr; existing value must be preserved
        path = _write_csv(
            tmp_path,
            """
            name,segment,issue_price,listing_date,issue_size_cr,exchange
            Fixture Alpha Ltd,Mainboard,320,2024-09-17,,BSE
            """,
        )
        apply_fetch(session, CSVSource(path).fetch())
        after = session.query(IPO).filter(IPO.name == "Fixture Alpha Ltd").one()
        assert after.issue_size_cr == 850.5   # preserved (new was None)
        assert after.exchange == "BSE"        # overwritten

    def test_orphan_record_counted(self, session):
        # A FetchResult with a GMP / subscription / listing for an IPO that was
        # never inserted — this is what a non-CSV source might emit if it
        # couldn't resolve the IPO. The importer must not crash and must count
        # each orphan.
        from gmp_check.sources.base import (
            FetchResult,
            GMPRecord,
            ListingRecord,
            SubscriptionRecord,
        )
        result = FetchResult(
            gmp_snapshots=[
                GMPRecord(
                    ipo_name="Ghost Ltd",
                    listing_date=date(2024, 1, 15),
                    captured_at=datetime(2024, 1, 10, 9, 0),
                    gmp_rupees=10,
                    source="test",
                ),
            ],
            subscriptions=[
                SubscriptionRecord(
                    ipo_name="Ghost Ltd",
                    listing_date=date(2024, 1, 15),
                    source="test",
                    total_x=5.0,
                ),
            ],
            listings=[
                ListingRecord(
                    ipo_name="Ghost Ltd",
                    listing_date=date(2024, 1, 15),
                    listing_open=120.0,
                    source="test",
                ),
            ],
        )
        stats = apply_fetch(session, result)
        assert stats.skipped_orphans == 3
        assert stats.gmp_snapshots_added == 0
        assert stats.subs_added == 0
        assert stats.listings_added == 0

    def test_real_database_refuses_synthetic_rows(self, tmp_path):
        with open_mode("real", tmp_path / "real.db")() as s:
            with pytest.raises(ModeMismatchError, match="synthetic"):
                apply_fetch(s, CSVSource(FIXTURE).fetch())
            assert s.query(IPO).count() == 0

    def test_listing_optional(self, session):
        result = CSVSource(FIXTURE).fetch()
        apply_fetch(session, result)
        delta = session.query(IPO).filter(IPO.name == "Fixture Delta Ltd").one()
        assert delta.listing is None
        assert delta.gmp_snapshots == []
