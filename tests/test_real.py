"""Real-data pipeline tests. Every company and value here is fictional, and every
file lives in a temporary folder: nothing touches data/real/."""
from __future__ import annotations

import textwrap
import zipfile
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from gmp_check.analysis import IPORow
from gmp_check.db import is_synthetic_source, open_mode
from gmp_check.models import GMPSnapshot, IPO, Listing
from gmp_check.real import build, gmptoday, secondary
from gmp_check.real.evaluate import (
    RealRow,
    coverage,
    evaluate,
    format_report,
    load_rows,
    official_only,
    pilot_rows,
    projected_eligible,
)
from gmp_check.real.gmp_observations import GMPObservation, RejectedRow, read_observations
from gmp_check.real.nse import (
    DailyOpen,
    OfficialIssue,
    find_past_issues,
    parse_nse_date,
    parse_price,
    read_bhavcopy,
    read_past_issues,
)
from gmp_check.real.selection import COHORT_START, COMPLETED_BY, select
from gmp_check.real.validate import assemble, to_fetch_result

PAST_HEADER = (
    "COMPANY NAME,ISSUE DESCRIPTION,SECURITY TYPE,ISSUE PRICE,SYMBOL,"
    "ISSUE START DATE,ISSUE END DATE,PRICE RANGE,DATE OF LISTING"
)
UDIFF_HEADER = "TradDt,BizDt,Sgmt,Src,FinInstrmTp,ISIN,TckrSymb,SctySrs,OpnPric,HghPric,LwPric,ClsPric"
LEGACY_HEADER = "SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,TOTALTRADES,ISIN,"
OBS_HEADER = "symbol,gmp_rupees,observed_at,precision,source_name,source_url,notes"
URL = "https://example.test/gmp"


def nse_date(d: date | None) -> str:
    return d.strftime("%d-%b-%Y").upper() if d else ""


def past_line(symbol, listing, *, sec="Equity", desc="Initial Public Offer", price="100"):
    start = listing - timedelta(days=7) if listing else None
    end = listing - timedelta(days=5) if listing else None
    return (
        f"Fixture {symbol} Ltd,{desc},{sec},{price},{symbol},{nse_date(start)},"
        f"{nse_date(end)},Rs.95 to Rs.100,{nse_date(listing)}"
    )


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text).lstrip())
    return path


def official(symbol, listing, price=100.0, raw="100") -> OfficialIssue:
    return OfficialIssue(
        company=f"Fixture {symbol} Ltd",
        symbol=symbol,
        security_type="Equity",
        issue_description="Initial Public Offer",
        issue_price=price,
        issue_price_raw=raw,
        listing_date=listing,
        issue_start=None,
        issue_end=None,
        source_file="past.csv",
        line=2,
    )


def obs(symbol, when, value, precision="datetime", source="Fixture GMP") -> GMPObservation:
    return GMPObservation(symbol, value, when, precision, source, URL, line=2)


class TestNSEParsers:
    @pytest.mark.parametrize(
        "raw,expected",
        [("100", 100.0), ("Rs.123.50", 123.5), ("₹ 1,234", 1234.0), ("95 to 100", None), ("", None)],
    )
    def test_parse_price(self, raw, expected):
        assert parse_price(raw) == expected

    @pytest.mark.parametrize("raw", ["17-DEC-2026", "17-Dec-2026", "2026-12-17", "17/12/2026"])
    def test_parse_nse_date(self, raw):
        assert parse_nse_date(raw) == date(2026, 12, 17)

    def test_read_past_issues(self, tmp_path):
        header = PAST_HEADER.replace("SYMBOL", " Symbol ")  # NSE files have stray spacing
        path = tmp_path / "past.csv"
        path.write_text(
            "\ufeff" + header + "\n" + past_line("FXTA", date(2026, 12, 1), price="Rs.123") + "\n",
            encoding="utf-8",
        )
        [issue] = read_past_issues(path)
        assert issue.symbol == "FXTA"
        assert issue.issue_price == 123.0
        assert issue.listing_date == date(2026, 12, 1)
        assert issue.issue_end == date(2026, 11, 26)

    def test_read_past_issues_missing_column(self, tmp_path):
        path = write(tmp_path / "past.csv", "COMPANY NAME,SYMBOL\nFixture Ltd,FXT\n")
        with pytest.raises(ValueError, match="missing column"):
            read_past_issues(path)

    def test_bhavcopy_udiff_zip(self, tmp_path):
        csv_text = UDIFF_HEADER + "\n2026-12-03,2026-12-03,CM,NSE,STK,INE0,FXTA,EQ,115.5,120,110,118\n"
        path = tmp_path / "BhavCopy_NSE_CM_20261203.csv.zip"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("BhavCopy_NSE_CM_20261203.csv", csv_text)
        [row] = read_bhavcopy(path)
        assert (row.trade_date, row.symbol, row.series, row.open) == (
            date(2026, 12, 3), "FXTA", "EQ", 115.5,
        )  # fmt: skip

    def test_bhavcopy_legacy_csv(self, tmp_path):
        path = write(
            tmp_path / "cm03DEC2026bhav.csv",
            LEGACY_HEADER + "\nFXTB,BE,95.5,99,90,97,97,0,1000,100000,03-DEC-2026,50,INE1,\n",
        )
        [row] = read_bhavcopy(path)
        assert (row.symbol, row.series, row.open) == ("FXTB", "BE", 95.5)

    def test_bhavcopy_unknown_layout(self, tmp_path):
        path = write(tmp_path / "other.csv", "a,b,c\n1,2,3\n")
        with pytest.raises(ValueError, match="not a recognised"):
            read_bhavcopy(path)


class TestSelection:
    def test_rule(self, tmp_path):
        lines = [past_line(f"FXT{i:02d}", date(2026, 11, i)) for i in range(1, 31)]
        lines += [
            past_line("SMEX", date(2026, 12, 10), sec="SME"),
            past_line("INVX", date(2026, 12, 10), sec="InvITs"),
            past_line("FPOX", date(2026, 12, 10), desc="Further Public Offer"),
            past_line("NOLIST", None),
            past_line("LATE", COMPLETED_BY + timedelta(days=1)),
            past_line("OLD", COHORT_START - timedelta(days=10)),
            past_line("FXT05", date(2026, 12, 1)),  # duplicate symbol
        ]
        path = write(tmp_path / "past.csv", PAST_HEADER + "\n" + "\n".join(lines) + "\n")
        sel = select(read_past_issues(path))

        assert [i.symbol for i in sel.pilot] == [f"FXT{i:02d}" for i in range(21, 31)]
        assert [i.symbol for i in sel.cohort] == [f"FXT{i:02d}" for i in range(1, 31)]
        assert sel.before_cohort == 1
        reasons = {i.symbol: r for i, r in sel.excluded}
        assert "not NSE main board" in reasons["SMEX"]
        assert "not NSE main board" in reasons["INVX"]
        assert reasons["FPOX"] == "not an initial public offer"
        assert reasons["NOLIST"] == "no listing date"
        assert reasons["LATE"].startswith("listed after")
        assert reasons["FXT05"].startswith("duplicate")

    def test_pilot_ties_broken_by_symbol(self):
        day = date(2026, 12, 1)
        issues = [official(f"N{i:02d}", day + timedelta(days=i)) for i in range(1, 10)]
        issues += [official("ZZZ", day), official("AAA", day)]  # both on the oldest date
        sel = select(issues)
        assert "AAA" in [i.symbol for i in sel.pilot]
        assert "ZZZ" not in [i.symbol for i in sel.pilot]
        assert len(sel.pilot) == 10


class TestObservations:
    def test_valid_rows_and_zero(self, tmp_path):
        path = write(
            tmp_path / "gmp.csv",
            f"""
            {OBS_HEADER}
            fxta,25,2026-12-02 18:30,datetime,Fixture GMP,{URL},
            FXTB,0,2026-12-02,date,Fixture GMP,{URL},zero is a value
            FXTC,-4.5,2026-12-02 10:00,date,Fixture GMP,{URL},time dropped for date precision
            """,
        )
        good, bad = read_observations(path)
        assert bad == []
        assert [(o.symbol, o.gmp_rupees, o.captured_precision) for o in good] == [
            ("FXTA", 25.0, "datetime"),
            ("FXTB", 0.0, "date"),
            ("FXTC", -4.5, "date"),
        ]
        assert good[0].captured_at == datetime(2026, 12, 2, 18, 30)
        assert good[2].captured_at == datetime(2026, 12, 2)

    def test_unverifiable_rows_rejected_with_reasons(self, tmp_path):
        path = write(
            tmp_path / "gmp.csv",
            f"""
            {OBS_HEADER}
            FXTA,,2026-12-02,date,Fixture GMP,{URL},
            FXTB,10,2026-12-02,datetime,Fixture GMP,{URL},
            FXTC,10,2026-12-02,sometime,Fixture GMP,{URL},
            FXTD,10,2026-12-02,date,,{URL},
            FXTE,10,2026-12-02,date,Fixture GMP,,
            """,
        )
        good, bad = read_observations(path)
        assert good == []
        reasons = {r.symbol: r.reason for r in bad}
        assert "GMP missing" in reasons["FXTA"]
        assert "needs a date and time" in reasons["FXTB"]
        assert "precision must be" in reasons["FXTC"]
        assert "no source name" in reasons["FXTD"]
        assert "no source URL" in reasons["FXTE"]

    def test_placeholder_rows_are_not_yet_recorded(self, tmp_path):
        path = write(
            tmp_path / "gmp.csv",
            f"""
            {OBS_HEADER}
            FXTA,,,,,,cutoff: end of 2026-12-10 IST
            FXTB,,,,,,
            """,
        )
        assert read_observations(path) == ([], [])

    def test_missing_file_means_no_observations(self, tmp_path):
        assert read_observations(tmp_path / "none.csv") == ([], [])

    def test_missing_column_raises(self, tmp_path):
        path = write(tmp_path / "gmp.csv", "symbol,gmp_rupees\nFXTA,1\n")
        with pytest.raises(ValueError, match="missing column"):
            read_observations(path)


class TestAssemble:
    L = date(2026, 12, 10)

    def _run(self):
        selected = [
            official("OK", self.L),
            official("ZERO", self.L),
            official("NOGMP", self.L),
            official("LATE", self.L),
            official("CLASH", self.L),
            official("SAMESRC", self.L),
            official("NOPRICE", self.L, price=None, raw="95 to 100"),
        ]
        opens = [
            DailyOpen(self.L, "OK", "EQ", 115.0, "bhav.csv"),
            DailyOpen(self.L, "ZERO", "BE", 101.0, "bhav.csv"),
            DailyOpen(self.L, "LATE", "SM", 99.0, "bhav.csv"),
            DailyOpen(self.L, "SAMESRC", "EQ", 108.0, "bhav.csv"),
            DailyOpen(self.L, "NOPRICE", "EQ", 100.0, "bhav.csv"),
            DailyOpen(self.L, "NOPRICE", "BE", 100.5, "bhav.csv"),
        ]
        observations = [
            obs("OK", datetime(2026, 12, 8, 18), 20),
            obs("OK", datetime(2026, 12, 9, 18), 25),
            obs("ZERO", datetime(2026, 12, 9), 0, precision="date"),
            obs("LATE", datetime(2026, 12, 10, 9), 30),
            obs("CLASH", datetime(2026, 12, 9, 18), 10, source="Source A"),
            obs("CLASH", datetime(2026, 12, 9, 18), 14, source="Source B"),
            obs("SAMESRC", datetime(2026, 12, 7, 12), 5),
            obs("SAMESRC", datetime(2026, 12, 7, 12), 6),
            obs("SAMESRC", datetime(2026, 12, 9, 12), 8),
            obs("SAMESRC", datetime(2026, 12, 9, 12), 8),
            obs("ELSEWHERE", datetime(2026, 12, 9, 12), 3),
        ]
        rejected = [RejectedRow(line=9, symbol="OK", reason="no source URL")]
        return assemble(selected, opens, observations, rejected)

    def test_statuses(self):
        assembled, _ = self._run()
        status = {a.issue.symbol: a.gmp_status for a in assembled}
        assert status == {
            "OK": "ok",
            "ZERO": "zero",
            "NOGMP": "missing",
            "LATE": "after_cutoff_only",
            "CLASH": "conflict",
            "SAMESRC": "ok",
            "NOPRICE": "missing",
        }
        ref = {a.issue.symbol: a.reference.gmp_rupees for a in assembled if a.reference}
        assert ref == {"OK": 25, "ZERO": 0, "SAMESRC": 8}

    def test_findings(self):
        _, findings = self._run()
        codes = {(f.code, f.symbol) for f in findings}
        assert ("issue_price_missing", "NOPRICE") in codes
        assert ("open_ambiguous", "NOPRICE") in codes
        assert ("open_missing", "NOGMP") in codes
        assert ("open_missing", "LATE") in codes  # only an SME series row
        assert ("gmp_after_cutoff", "LATE") in codes
        assert ("gmp_conflict", "CLASH") in codes
        assert ("gmp_conflict_same_source", "SAMESRC") in codes
        assert ("gmp_duplicate", "SAMESRC") in codes
        assert ("gmp_missing", "NOGMP") in codes
        assert ("gmp_row_rejected", "OK") in codes
        assert ("gmp_out_of_scope", None) in codes

    def test_records_carry_provenance_and_skip_unverifiable_gmp(self):
        assembled, _ = self._run()
        result = to_fetch_result(assembled)
        assert len(result.ipos) == 7  # nobody dropped for missing data
        assert {r.ticker: r.gmp_status for r in result.ipos}["CLASH"] == "conflict"
        assert not [g for g in result.gmp_snapshots if g.ipo_name == "Fixture CLASH Ltd"]
        assert {g.ipo_name for g in result.gmp_snapshots} == {
            "Fixture OK Ltd", "Fixture ZERO Ltd", "Fixture LATE Ltd", "Fixture SAMESRC Ltd",
        }  # fmt: skip
        assert {lst.ipo_name for lst in result.listings} == {
            "Fixture OK Ltd", "Fixture ZERO Ltd", "Fixture SAMESRC Ltd",
        }  # fmt: skip
        assert all(r.issue_source.startswith("nse:past-issues:") for r in result.ipos)
        assert all(g.source_url == URL for g in result.gmp_snapshots)
        sources = [g.source for g in result.gmp_snapshots] + [lst.source for lst in result.listings]
        assert not any(is_synthetic_source(s) for s in sources)


def _raw_files(tmp_path: Path) -> tuple[Path, Path, Path]:
    raw = tmp_path / "raw"
    lines = [past_line(f"FXT{i:02d}", date(2026, 12, i)) for i in range(1, 13)]
    lines.append(past_line("SMEX", date(2026, 12, 12), sec="SME"))
    write(raw / "nse_past_issues.csv", PAST_HEADER + "\n" + "\n".join(lines) + "\n")
    bhav = raw / "nse_bhavcopy"
    bhav.mkdir(parents=True)
    for day in range(3, 8):
        with zipfile.ZipFile(bhav / f"BhavCopy_NSE_CM_202612{day:02d}.csv.zip", "w") as zf:
            zf.writestr(
                "bhav.csv",
                UDIFF_HEADER + f"\n2026-12-{day:02d},2026-12-{day:02d},CM,NSE,STK,INE0,"
                f"FXT{day:02d},EQ,{110 + day},1,1,1\n",
            )
    write(bhav / "cm08DEC2026bhav.csv", LEGACY_HEADER + "\nFXT08,EQ,99,1,1,1,1,0,1,1,08-DEC-2026,1,INE1,\n")
    gmp = write(
        tmp_path / "gmp.csv",
        f"""
        {OBS_HEADER}
        FXT03,10,2026-12-02,date,Fixture GMP,{URL},
        FXT04,0,2026-12-03 18:00,datetime,Fixture GMP,{URL},
        FXT05,12,2026-12-05 08:00,datetime,Fixture GMP,{URL},listing morning: after cutoff
        """,
    )
    return raw, gmp, tmp_path / "real.db"


class TestBuild:
    def test_plan_lists_selection_and_missing_files(self, tmp_path, capsys):
        raw, gmp, db = _raw_files(tmp_path)
        args = ["--scope", "pilot", "--plan", "--raw-dir", str(raw), "--gmp", str(gmp), "--db", str(db)]
        assert build.main(args) == 0
        out = capsys.readouterr().out
        assert "Selected 10 IPO(s) for the pilot" in out
        assert "2026-12-03  have" in out
        assert "2026-12-09  MISSING" in out
        assert "4 still to download" in out
        # FXT03 and FXT04 have a reference GMP and both price files are present.
        assert "only IPOs with a reference GMP matter: 2 IPO(s) on 2 listing date(s), 0 of them" in out
        assert "Projected eligible walk-forward comparisons once those prices are in: 0" in out
        assert not db.exists()  # planning never touches the database

    def test_reads_every_gmp_file_and_names_the_file_in_rejections(self, tmp_path, capsys):
        raw, gmp, db = _raw_files(tmp_path)
        extra = write(
            tmp_path / "gmp_observations_extra.csv",
            f"""
            {OBS_HEADER}
            FXT06,7,2026-12-05,date,Other source,{URL},
            FXT07,,2026-12-06,date,Other source,{URL},
            """,
        )
        args = ["--scope", "pilot", "--raw-dir", str(raw), "--gmp", str(gmp), "--gmp", str(extra), "--db", str(db)]
        assert build.main(args) == 0
        out = capsys.readouterr().out
        assert "gmp_row_rejected FXT07: line 3: gmp_observations_extra.csv: GMP missing" in out
        with open_mode("real", db)() as s:
            assert s.query(IPO).filter_by(ticker="FXT06").one().gmp_status == "ok"

    def test_build_imports_with_provenance_and_keeps_missing_gmp(self, tmp_path, capsys):
        raw, gmp, db = _raw_files(tmp_path)
        args = ["--scope", "pilot", "--raw-dir", str(raw), "--gmp", str(gmp), "--db", str(db)]
        assert build.main(args) == 0
        assert not db.with_name(db.name + ".building").exists()

        with open_mode("real", db)() as s:
            assert s.query(IPO).count() == 10
            status = {i.ticker: i.gmp_status for i in s.query(IPO)}
            assert status["FXT03"] == "ok"
            assert status["FXT04"] == "zero"
            assert status["FXT05"] == "after_cutoff_only"
            assert [t for t, st in status.items() if st == "missing"] == [
                f"FXT{i:02d}" for i in range(6, 13)
            ]
            assert s.query(Listing).count() == 6  # FXT03-FXT08
            assert s.query(GMPSnapshot).count() == 3
            fxt03 = s.query(IPO).filter_by(ticker="FXT03").one()
            assert fxt03.price_exchange == "NSE"
            assert fxt03.listing.source.startswith("nse:bhavcopy:")
            assert fxt03.gmp_snapshots[0].captured_precision == "date"
            c = coverage(load_rows(s))
        assert (c.n, c.listing_open, c.gmp_ok, c.gmp_zero, c.gmp_missing, c.gmp_after_cutoff_only) == (
            10, 6, 1, 1, 7, 1,
        )  # fmt: skip
        assert c.gmp_and_open == 2  # FXT03 and FXT04

        # Rebuilding from the same files replaces the database rather than adding to it.
        assert build.main(args) == 0
        with open_mode("real", db)() as s:
            assert s.query(IPO).count() == 10
            assert s.query(GMPSnapshot).count() == 3

    def test_missing_past_issues_file(self, tmp_path, capsys):
        assert build.main(["--scope", "pilot", "--raw-dir", str(tmp_path)]) == 1
        assert "Download it by hand" in capsys.readouterr().err

    def test_finds_nse_named_file_and_records_its_time(self, tmp_path):
        raw = tmp_path / "raw"
        path = write(raw / "IPO-PastIssue-01-01-2025-to-17-12-2026.csv", PAST_HEADER + "\n" + past_line("FXTA", date(2026, 12, 1)) + "\n")
        assert find_past_issues(raw) == path
        [issue] = read_past_issues(path)
        assert issue.source_file.startswith("IPO-PastIssue-01-01-2025-to-17-12-2026.csv (file time ")
        assert issue.source_file.endswith(" IST)")

    def test_several_past_issues_files_is_an_error(self, tmp_path):
        raw = tmp_path / "raw"
        write(raw / "IPO-PastIssue-a.csv", PAST_HEADER + "\n")
        write(raw / "nse_past_issues.csv", PAST_HEADER + "\n")
        with pytest.raises(ValueError, match="keep exactly one"):
            find_past_issues(raw)


def real_row(i, listing, gmp=20.0, open_=115.0, status="ok", price=100.0) -> RealRow:
    return RealRow(
        row=IPORow(
            id=i,
            name=f"Fixture {i}",
            segment="Mainboard",
            issue_price=price,
            gmp_rupees=gmp,
            listing_open=open_,
            listing_close=open_,
            listing_date=listing,
        ),
        ticker=f"FX{i:03d}",
        gmp_status=status,
    )


class TestEvaluate:
    START = date(2026, 6, 1)

    def _series(self, n):
        return [real_row(i, self.START + timedelta(days=i)) for i in range(n)]

    def test_empty(self):
        assert "No real data imported" in format_report([])

    def test_too_few_eligible_is_reported_not_relaxed(self):
        rows = self._series(12)  # only IPOs 10 and 11 have 10 earlier comparables
        result = evaluate(rows)
        assert result.backtest.n_evaluated == 2
        assert not result.comparable
        report = format_report(rows)
        assert "Too few eligible IPOs" in report
        assert "No rule was relaxed" in report
        assert "mean absolute error" not in report

    def test_compares_on_same_eligible_ipos(self):
        rows = self._series(25)
        rows.append(real_row(99, self.START + timedelta(days=40), gmp=None, status="missing"))
        rows.append(real_row(98, self.START + timedelta(days=41), gmp=0.0, status="zero", open_=100.0))
        result = evaluate(rows)
        assert result.comparable
        bt = result.backtest
        assert bt.n_evaluated == 15
        assert bt.mean_abs_error_raw == pytest.approx(5)
        assert bt.mean_abs_error_adjusted == pytest.approx(0)
        c = result.coverage
        assert (c.n, c.gmp_missing, c.gmp_zero, c.gmp_and_open) == (27, 1, 1, 26)
        report = format_report(rows)
        assert "On the same 15 eligible IPOs" in report
        assert "GMP-only: 5.00 pp" in report

    def test_pilot_is_ten_most_recent(self):
        rows = self._series(25)
        assert [r.ticker for r in pilot_rows(rows)] == [f"FX{i:03d}" for i in range(15, 25)]

    def test_projected_eligible_uses_order_and_gmp_only(self):
        same = [(self.START + timedelta(days=i), 20.0) for i in range(15)]
        assert projected_eligible(same) == 5  # days 10-14 each have 10 earlier matches
        spread = [(self.START + timedelta(days=i), 15.0 * i) for i in range(15)]
        assert projected_eligible(spread) == 0  # nothing within 10 points of GMP %
        same_day = [(self.START, 20.0)] * 15
        assert projected_eligible(same_day) == 0  # same-day listings are not "earlier"


def _feed(entries, issue=100):
    """A fixture feed: entries are (symbol, listing date, open); names match past_line()."""
    return {
        "dataset": "fixture",
        "licence": "CC BY 4.0",
        "generated_at": "2026-12-18T18:00:00+05:30",
        "coverage": "fixture",
        "rows": [
            {"name": f"Fixture {sym} Ltd", "type": "Mainboard", "listed": str(d), "issue": issue,
             "gmp": 5, "gmp_min": 5, "gmp_max": 5, "n": 5, "read_on": str(d - timedelta(days=1)), "open": o}
            for sym, d, o in entries
        ],
    }  # fmt: skip


def _write_feed(tmp_path, entries):
    path = tmp_path / "snap" / "2026-12-18" / "accuracy.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(__import__("json").dumps(_feed(entries)))
    return path


# Official opens written by _raw_files(): FXT03-FXT07 at 110 + day, FXT08 at 99.
OFFICIAL = [(f"FXT{d:02d}", date(2026, 12, d), 110.0 + d) for d in range(3, 8)] + [("FXT08", date(2026, 12, 8), 99.0)]
EXTRA = [(f"FXT{d:02d}", date(2026, 12, d), 120.0 + d) for d in range(9, 13)]


class TestSecondaryOpens:
    def _so(self, sym, d, o):
        return secondary.SecondaryOpen(sym, d, o, "secondary:test", "https://example.test/feed")

    def _nse(self, sym, d, o):
        return DailyOpen(d, sym, "EQ", o, "bhav.csv")

    def test_cross_check_needs_five_agreements_and_no_disagreement(self):
        day = date(2026, 12, 1)
        five = [(f"S{i}", day, 100.0 + i) for i in range(5)]
        nse = [self._nse(s, d, o) for s, d, o in five]
        assert secondary.cross_check([self._so(*t) for t in five], nse).usable
        assert not secondary.cross_check([self._so(*t) for t in five[:4]], nse).usable
        clash = [self._so(*t) for t in five] + [self._so("S9", day, 50.0)]
        check = secondary.cross_check(clash, nse + [self._nse("S9", day, 51.0)])
        assert not check.usable
        assert check.disagreed == [("S9", 50.0, [51.0])]
        assert "disabled" in check.summary()

    def test_issue_price_must_match_nse(self, tmp_path):
        path = tmp_path / "f" / "accuracy.json"
        path.parent.mkdir()
        feed = _feed([("FXTA", date(2026, 12, 1), 110.0), ("FXTB", date(2026, 12, 2), None)])
        feed["rows"][0]["issue"] = 101
        path.write_text(__import__("json").dumps(feed))
        issues = [official("FXTA", date(2026, 12, 1)), official("FXTB", date(2026, 12, 2))]
        opens, notes = secondary.from_gmptoday(path, issues)
        assert opens == []  # FXTA: issue price differs; FXTB: no open in the feed
        assert len(notes) == 1 and "differs from NSE's" in notes[0]

    def test_build_fills_only_missing_opens_after_verification(self, tmp_path, capsys):
        raw, gmp, db = _raw_files(tmp_path)
        feed = _write_feed(tmp_path, OFFICIAL + EXTRA)
        args = ["--scope", "pilot", "--raw-dir", str(raw), "--gmp", str(gmp), "--db", str(db),
                "--secondary-opens", "--secondary-feed", str(feed)]  # fmt: skip
        assert build.main(args) == 0
        assert "agrees with NSE files on 6/6 overlapping IPOs" in capsys.readouterr().out
        with open_mode("real", db)() as s:
            sources = {i.ticker: i.listing.source for i in s.query(IPO) if i.listing}
            rows = load_rows(s)
        assert len(sources) == 10
        assert all(sources[f"FXT{d:02d}"].startswith("nse:bhavcopy:") for d in range(3, 9))  # NSE wins
        assert all(sources[f"FXT{d:02d}"] == "secondary:gmptoday:2026-12-18/accuracy.json" for d in range(9, 13))
        c = coverage(rows)
        assert (c.listing_open, c.open_secondary) == (10, 4)
        report = format_report(rows)
        assert "With NSE files only:" in report
        assert "Including verified secondary opens (rule revision 3):" in report
        assert "(6 from NSE files, 4 verified secondary)" in report

    def test_one_disagreement_disables_the_source(self, tmp_path, capsys):
        raw, gmp, db = _raw_files(tmp_path)
        wrong = [(s, d, o + 1 if s == "FXT05" else o) for s, d, o in OFFICIAL]
        feed = _write_feed(tmp_path, wrong + EXTRA)
        args = ["--scope", "pilot", "--raw-dir", str(raw), "--gmp", str(gmp), "--db", str(db),
                "--secondary-opens", "--secondary-feed", str(feed)]  # fmt: skip
        assert build.main(args) == 0
        out = capsys.readouterr().out
        assert "1 disagreement(s) with NSE files: source disabled" in out
        assert "secondary_open_mismatch FXT05" in out
        with open_mode("real", db)() as s:
            assert s.query(Listing).count() == 6  # NSE files only

    def test_official_only_view_drops_secondary_opens(self):
        rows = [
            replace(real_row(1, date(2026, 6, 1)), open_kind="secondary"),
            replace(real_row(2, date(2026, 6, 2)), open_kind="official"),
        ]
        stripped = official_only(rows)
        assert stripped[0].row.listing_open is None and stripped[0].open_kind is None
        assert stripped[1].row.listing_open == 115.0


FEED = {
    "dataset": "fixture feed",
    "licence": "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)",
    "generated_at": "2026-12-18T18:00:00+05:30",
    "coverage": "fixture",
    "rows": [
        {"name": "Fixture Alpha", "type": "Mainboard", "listed": "2026-12-01", "gmp": 12.5,
         "gmp_min": 10, "gmp_max": 15, "n": 6, "read_on": "2026-11-30"},
        {"name": "Fixture Beta & Sons", "type": "Mainboard", "listed": "2026-12-02", "gmp": 0,
         "gmp_min": 0, "gmp_max": 0, "n": 5, "read_on": "2026-12-01"},
        {"name": "Fixture Gamma", "type": "Mainboard", "listed": "2026-12-03", "gmp": None,
         "gmp_min": None, "gmp_max": None, "n": 0, "read_on": None},
        {"name": "Fixture Sme", "type": "SME", "listed": "2026-12-03", "gmp": 9,
         "gmp_min": 9, "gmp_max": 9, "n": 4, "read_on": "2026-12-02"},
        {"name": "Fixture Delta", "type": "Mainboard", "listed": "2026-12-04", "gmp": 3,
         "gmp_min": 3, "gmp_max": 3, "n": 5, "read_on": "2026-12-03"},
    ],
}  # fmt: skip


class TestGMPToday:
    @staticmethod
    def _issue(company, symbol, listed):
        return OfficialIssue(company, symbol, "Equity", "Fresh Issue", 100.0, "100", listed, None, None, "past.csv", 2)

    def _issues(self):
        return [
            self._issue("Fixture Alpha Limited", "FALPHA", date(2026, 12, 1)),
            self._issue("Fixture Beta and Sons Limited", "FBETA", date(2026, 12, 2)),
            self._issue("Fixture Gamma Limited", "FGAMMA", date(2026, 12, 3)),
            # Longer official name: matched by prefix because it is the only IPO that day.
            self._issue("Fixture Delta Industries Limited", "FDELTA", date(2026, 12, 4)),
        ]

    def test_normalise_name(self):
        assert gmptoday.normalise_name("Tmc Transformers (India)") == gmptoday.normalise_name(
            "TMC Transformers (India) Limited"
        )
        assert gmptoday.normalise_name("A & B Ltd.") == "a and b"

    def test_match_by_name_and_listing_date(self, tmp_path):
        path = tmp_path / "feed.json"
        path.write_text(__import__("json").dumps(FEED))
        rows, meta = gmptoday.read_feed(path)
        assert meta["licence"].startswith("CC BY 4.0")
        matched, unmatched = gmptoday.match(rows, self._issues())
        assert {m.issue.symbol for m in matched} == {"FALPHA", "FBETA", "FGAMMA", "FDELTA"}
        assert [(r.name, why) for r, why in unmatched] == [
            ("Fixture Sme", "no main-board IPO of that name listed that day")
        ]

        out = gmptoday.observation_rows(matched, skip_symbols={"FDELTA"})
        assert [(o["symbol"], o["gmp_rupees"], o["observed_at"], o["precision"]) for o in out] == [
            ("FALPHA", "12.5", "2026-11-30", "date"),
            ("FBETA", "0", "2026-12-01", "date"),  # a genuine zero stays a zero
        ]  # FGAMMA has no GMP; FDELTA is kept from the curated file
        assert all("CC BY 4.0" in o["notes"] and o["source_url"] == gmptoday.FEED_URL for o in out)

    def test_ambiguous_names_are_not_guessed(self):
        row = gmptoday.FeedRow("Fixture", "Mainboard", date(2026, 12, 1), 5, 5, 5, 5, date(2026, 11, 30))
        issues = [official("FA", date(2026, 12, 1)), official("FB", date(2026, 12, 1))]
        matched, unmatched = gmptoday.match([row], issues)
        assert matched == []
        assert unmatched[0][1].startswith("ambiguous")

    def test_fetch_checks_robots_and_caches_per_day(self, tmp_path, monkeypatch):
        import httpx

        monkeypatch.setattr(gmptoday, "DATA_DIR", tmp_path)
        monkeypatch.setattr(gmptoday.time, "sleep", lambda _s: None)
        calls = []

        def handler(request):
            calls.append(str(request.url))
            if request.url.path == "/robots.txt":
                return httpx.Response(200, text="User-agent: *\nAllow: /\n")
            return httpx.Response(200, json=FEED)

        day = date(2026, 12, 18)
        path = gmptoday.fetch_feed(day, transport=httpx.MockTransport(handler))
        assert path == tmp_path / "snapshots" / "gmptoday" / "2026-12-18" / "accuracy.json"
        assert len(calls) == 2
        gmptoday.fetch_feed(day, transport=httpx.MockTransport(handler))
        assert len(calls) == 2  # served from the day's cache

    def test_fetch_refuses_when_robots_disallow(self, tmp_path, monkeypatch):
        import httpx

        monkeypatch.setattr(gmptoday, "DATA_DIR", tmp_path)
        robots = "User-agent: *\nDisallow: /api/\n"
        transport = httpx.MockTransport(lambda req: httpx.Response(200, text=robots))
        with pytest.raises(PermissionError):
            gmptoday.fetch_feed(date(2026, 12, 18), transport=transport)

    def test_main_writes_observations_and_keeps_curated_rows(self, tmp_path, capsys):
        raw = tmp_path / "raw"
        write(
            raw / "nse_past_issues.csv",
            PAST_HEADER + "\n" + "\n".join([
                "Fixture Alpha Limited,Fresh Issue,Equity,100,FALPHA,24-NOV-2026,26-NOV-2026,x,01-DEC-2026",
                "Fixture Beta & Sons Ltd,Fresh Issue,Equity,100,FBETA,25-NOV-2026,27-NOV-2026,x,02-DEC-2026",
            ]) + "\n",
        )  # fmt: skip
        feed = tmp_path / "feed.json"
        feed.write_text(__import__("json").dumps(FEED))
        manual = write(tmp_path / "manual.csv", f"{OBS_HEADER}\nFALPHA,12.5,2026-11-30,date,IPO GMP Today,{URL},\n")
        out = tmp_path / "gmp_observations_gmptoday.csv"
        args = ["--feed", str(feed), "--raw-dir", str(raw), "--manual", str(manual), "--out", str(out)]
        assert gmptoday.main(args) == 0
        written, rejected = read_observations(out)
        assert rejected == []
        assert [(o.symbol, o.gmp_rupees) for o in written] == [("FBETA", 0.0)]
        assert "kept from your curated file instead: 1" in capsys.readouterr().out
