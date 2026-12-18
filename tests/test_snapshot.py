from __future__ import annotations

from pathlib import Path

import pytest

from gmp_check.db import get_engine, get_session_factory, init_db
from gmp_check.ingest.snapshot import build_sources, run_sources
from gmp_check.models import GMPSnapshot, IPO
from gmp_check.sources.base import FetchResult, IPORecord
from gmp_check.sources.csv_source import CSVSource

FIXTURE = Path(__file__).parent / "fixtures" / "sample_ipos.csv"


@pytest.fixture
def session_factory(tmp_path):
    engine = get_engine(tmp_path / "snap.db")
    init_db(engine, "demo")
    return get_session_factory(engine)


class FakeSource:
    name = "fake"

    def __init__(self, result: FetchResult | None = None, raise_exc: Exception | None = None):
        self._result = result or FetchResult()
        self._exc = raise_exc

    def fetch(self) -> FetchResult:
        if self._exc is not None:
            raise self._exc
        return self._result


def test_run_single_csv(session_factory):
    outcomes = run_sources([CSVSource(FIXTURE)], session_factory)
    assert len(outcomes) == 1
    assert outcomes[0].ok
    assert outcomes[0].stats.ipos_added == 4
    with session_factory() as s:
        assert s.query(IPO).count() == 4


def test_failing_source_isolated(session_factory):
    good = CSVSource(FIXTURE)
    bad = FakeSource(raise_exc=RuntimeError("nope"))
    outcomes = run_sources([bad, good], session_factory)
    assert len(outcomes) == 2
    assert outcomes[0].error == "nope"
    assert outcomes[0].ok is False
    assert outcomes[1].ok
    with session_factory() as s:
        assert s.query(IPO).count() == 4   # good source committed


def test_dry_run_does_not_commit(session_factory):
    outcomes = run_sources([CSVSource(FIXTURE)], session_factory, dry_run=True)
    assert outcomes[0].ok
    with session_factory() as s:
        assert s.query(IPO).count() == 0
        assert s.query(GMPSnapshot).count() == 0


def test_build_sources_skips_missing(tmp_path):
    good = tmp_path / "ok.csv"
    good.write_text("name,segment,issue_price\nX,Mainboard,100\n")
    sources = build_sources([str(good), str(tmp_path / "missing.csv")])
    assert len(sources) == 1
    assert sources[0].path == good


def test_empty_fetch_still_reports(session_factory):
    outcomes = run_sources([FakeSource()], session_factory)
    assert outcomes[0].ok
    assert outcomes[0].stats.ipos_added == 0
