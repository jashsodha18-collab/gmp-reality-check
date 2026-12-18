from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pytest

from gmp_check.analysis import (
    Comparable,
    IPORow,
    _comparable_distance,
    _percentile,
    _ranks,
    accuracy_summary,
    actual_gain_pct,
    backtest,
    breakdown_by,
    describe_bias,
    direction_match,
    error_pts,
    find_comparables,
    implied_gain_pct,
    issue_size_bucket,
    prediction_cutoff,
    reality_adjusted,
    select_reference_snapshot,
    spearman,
    subscription_bucket,
    subscription_is_partial,
    wilson_interval,
)


def row(**kwargs) -> IPORow:
    defaults = dict(
        id=1,
        name="X",
        segment="Mainboard",
        issue_price=100.0,
        issue_size_cr=500.0,
        gmp_rupees=20.0,
        total_subs_x=10.0,
        listing_open=120.0,
        listing_close=118.0,
        listing_date=date(2025, 1, 1),
    )
    defaults.update(kwargs)
    return IPORow(**defaults)


@dataclass
class Snap:
    captured_at: datetime
    gmp_rupees: float
    captured_precision: str = "datetime"


class TestImpliedGain:
    def test_positive(self):
        assert implied_gain_pct(30, 300) == 10.0

    def test_zero_gmp(self):
        assert implied_gain_pct(0, 300) == 0.0

    def test_negative_gmp(self):
        assert implied_gain_pct(-10, 100) == -10.0

    def test_none_gmp(self):
        assert implied_gain_pct(None, 100) is None

    def test_zero_price_returns_none(self):
        assert implied_gain_pct(10, 0) is None


class TestActualGain:
    def test_gain(self):
        assert actual_gain_pct(130, 100) == 30.0

    def test_loss(self):
        assert actual_gain_pct(80, 100) == -20.0

    def test_none_price(self):
        assert actual_gain_pct(None, 100) is None


class TestError:
    def test_positive_surprise(self):
        assert error_pts(30, 10) == 20

    def test_overstated_gmp(self):
        assert error_pts(5, 20) == -15

    def test_none_actual(self):
        assert error_pts(None, 10) is None


class TestDirectionMatch:
    def test_both_positive(self):
        assert direction_match(10, 5) is True

    def test_both_non_positive(self):
        assert direction_match(-5, -2) is True
        assert direction_match(0, 0) is True
        assert direction_match(0, -3) is True

    def test_mismatch(self):
        assert direction_match(10, -5) is False
        assert direction_match(-5, 10) is False

    def test_none(self):
        assert direction_match(None, 5) is None
        assert direction_match(5, None) is None

    def test_zero_gmp_predicts_no_gain(self):
        assert direction_match(5, 0) is False
        assert direction_match(0, 0) is True


class TestSubscriptionBucket:
    @pytest.mark.parametrize(
        "x,expected",
        [
            (0.5, "<5x"),
            (4.999, "<5x"),
            (5, "5-20x"),
            (19.9, "5-20x"),
            (20, "20-50x"),
            (49.9, "20-50x"),
            (50, "50x+"),
            (500, "50x+"),
        ],
    )
    def test_boundaries(self, x, expected):
        assert subscription_bucket(x) == expected

    def test_none(self):
        assert subscription_bucket(None) is None


class TestIssueSizeBucket:
    @pytest.mark.parametrize(
        "sz,expected",
        [
            (50, "<100cr"),
            (99.9, "<100cr"),
            (100, "100-500cr"),
            (499, "100-500cr"),
            (500, "500-2000cr"),
            (1999, "500-2000cr"),
            (2000, "2000cr+"),
        ],
    )
    def test_boundaries(self, sz, expected):
        assert issue_size_bucket(sz) == expected

    def test_none(self):
        assert issue_size_bucket(None) is None


class TestReferenceSnapshot:
    LISTING = date(2025, 1, 10)

    def test_cutoff_is_end_of_previous_day_ist(self):
        assert prediction_cutoff(self.LISTING) == datetime(2025, 1, 9, 23, 59, 59, 999999)

    def test_latest_by_end_of_day_before_listing(self):
        snaps = [
            Snap(datetime(2025, 1, 8, 18, 0), 10),
            Snap(datetime(2025, 1, 9, 23, 59), 12),  # last minute of the day before listing
            Snap(datetime(2025, 1, 10, 0, 1), 13),  # listing day, even before the open
            Snap(datetime(2025, 1, 10, 10, 30), 40),  # after listing: leaks the outcome
        ]
        assert select_reference_snapshot(snaps, self.LISTING).gmp_rupees == 12

    def test_date_precision_counts_at_end_of_its_day(self):
        snaps = [
            Snap(datetime(2025, 1, 9, 18, 0), 12),
            Snap(datetime(2025, 1, 9), 14, "date"),  # known by end of 9 Jan
        ]
        assert select_reference_snapshot(snaps, self.LISTING).gmp_rupees == 14

    def test_date_precision_on_listing_day_is_excluded(self):
        snaps = [Snap(datetime(2025, 1, 8), 11, "date"), Snap(datetime(2025, 1, 10), 30, "date")]
        assert select_reference_snapshot(snaps, self.LISTING).gmp_rupees == 11

    def test_conflicting_latest_observations_are_unverifiable(self):
        snaps = [
            Snap(datetime(2025, 1, 8, 12, 0), 10),
            Snap(datetime(2025, 1, 9, 18, 0), 12),
            Snap(datetime(2025, 1, 9, 18, 0), 15),
        ]
        assert select_reference_snapshot(snaps, self.LISTING) is None

    def test_agreeing_ties_are_fine(self):
        snaps = [Snap(datetime(2025, 1, 9, 18, 0), 12), Snap(datetime(2025, 1, 9, 18, 0), 12)]
        assert select_reference_snapshot(snaps, self.LISTING).gmp_rupees == 12

    def test_zero_gmp_is_an_observation_not_missing(self):
        ref = select_reference_snapshot([Snap(datetime(2025, 1, 9, 18, 0), 0.0)], self.LISTING)
        assert ref is not None
        assert ref.gmp_rupees == 0

    def test_only_post_listing_snapshots_gives_none(self):
        snaps = [Snap(datetime(2025, 1, 11, 12, 0), 40)]
        assert select_reference_snapshot(snaps, self.LISTING) is None

    def test_no_listing_date_uses_latest(self):
        snaps = [Snap(datetime(2025, 1, 8), 10), Snap(datetime(2025, 1, 9), 12)]
        assert select_reference_snapshot(snaps, None).gmp_rupees == 12

    def test_empty(self):
        assert select_reference_snapshot([], self.LISTING) is None


class TestSubscriptionIsPartial:
    def test_before_bidding_close(self):
        assert subscription_is_partial(datetime(2025, 1, 5, 12, 0), date(2025, 1, 5)) is True

    def test_after_bidding_close(self):
        assert subscription_is_partial(datetime(2025, 1, 5, 17, 0), date(2025, 1, 5)) is False

    def test_unknown(self):
        assert subscription_is_partial(None, date(2025, 1, 5)) is None
        assert subscription_is_partial(datetime(2025, 1, 5), None) is None


class TestPercentile:
    def test_median_of_odd_sequence(self):
        assert _percentile([1, 2, 3, 4, 5], 0.5) == 3.0

    def test_interpolation(self):
        assert _percentile([1, 2, 3, 4, 5], 0.25) == 2.0

    def test_mid_interpolation(self):
        # p25 of [10, 20, 30, 40]: k = 0.75 -> 10*0.25 + 20*0.75 = 17.5
        assert _percentile([10, 20, 30, 40], 0.25) == 17.5

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            _percentile([], 0.5)


class TestWilson:
    def test_known_value(self):
        lo, hi = wilson_interval(8, 10)
        assert lo == pytest.approx(0.490, abs=1e-3)
        assert hi == pytest.approx(0.943, abs=1e-3)

    def test_bounds_stay_in_unit_interval(self):
        lo, hi = wilson_interval(10, 10)
        assert 0 < lo < hi <= 1
        lo, hi = wilson_interval(0, 10)
        assert 0 <= lo < hi < 1

    def test_narrows_with_more_data(self):
        small = wilson_interval(8, 10)
        large = wilson_interval(800, 1000)
        assert (large[1] - large[0]) < (small[1] - small[0])

    def test_empty(self):
        assert wilson_interval(0, 0) is None


class TestSpearman:
    def test_ranks_with_ties(self):
        assert _ranks([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]

    def test_perfect_monotonic(self):
        assert spearman([1, 2, 3, 4], [10, 100, 1000, 10000]) == pytest.approx(1.0)

    def test_reversed(self):
        assert spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)

    def test_too_few_or_constant(self):
        assert spearman([1, 2], [1, 2]) is None
        assert spearman([1, 2, 3], [5, 5, 5]) is None


class TestAccuracySummary:
    def test_all_hits(self):
        rows = [
            row(gmp_rupees=20, listing_open=130),  # implied 20, actual 30
            row(gmp_rupees=10, listing_open=105),  # implied 10, actual 5
        ]
        s = accuracy_summary(rows)
        assert s.n == 2
        assert s.n_hits == 2
        assert s.hit_rate == 1.0
        assert s.mean_error == pytest.approx((10 + -5) / 2)

    def test_abs_error_does_not_cancel(self):
        rows = [
            row(gmp_rupees=20, listing_open=140),  # error +20
            row(gmp_rupees=20, listing_open=100),  # error -20
        ]
        s = accuracy_summary(rows)
        assert s.mean_error == pytest.approx(0)
        assert s.mean_abs_error == pytest.approx(20)
        assert s.median_abs_error == pytest.approx(20)

    def test_mixed_direction_and_baseline(self):
        rows = [
            row(gmp_rupees=20, listing_open=90),  # implied +20, actual -10: miss
            row(gmp_rupees=10, listing_open=110),  # implied +10, actual +10: hit
            row(gmp_rupees=-5, listing_open=95),  # implied -5, actual -5: hit
        ]
        s = accuracy_summary(rows)
        assert s.hit_rate == pytest.approx(2 / 3)
        assert s.share_listed_positive == pytest.approx(1 / 3)
        assert s.hit_rate_ci == wilson_interval(2, 3)

    def test_zero_gmp_is_used_missing_gmp_is_not(self):
        rows = [
            row(gmp_rupees=0, listing_open=110),  # predicts 0%, actual +10%: kept
            row(gmp_rupees=None, listing_open=110),  # no GMP: left out
        ]
        s = accuracy_summary(rows)
        assert s.n_with_data == 1
        assert s.median_error == pytest.approx(10)

    def test_missing_issue_price_is_left_out(self):
        s = accuracy_summary([row(issue_price=None)])
        assert s.n_with_data == 0

    def test_missing_data_counted_but_skipped_in_stats(self):
        rows = [
            row(gmp_rupees=None, listing_open=120),
            row(gmp_rupees=20, listing_open=None),
            row(gmp_rupees=10, listing_open=105),
        ]
        s = accuracy_summary(rows)
        assert s.n == 3
        assert s.n_with_data == 1

    def test_use_close_vs_open(self):
        rows = [row(gmp_rupees=10, listing_open=115, listing_close=105)]
        assert accuracy_summary(rows, use="open").mean_error == pytest.approx(5)
        assert accuracy_summary(rows, use="close").mean_error == pytest.approx(-5)

    def test_rank_correlation(self):
        rows = [row(id=i, gmp_rupees=10 * i, listing_open=100 + 8 * i) for i in range(1, 6)]
        assert accuracy_summary(rows).rank_correlation == pytest.approx(1.0)

    def test_empty_rows(self):
        s = accuracy_summary([])
        assert s.n == 0
        assert s.hit_rate is None
        assert s.mean_error is None
        assert s.hit_rate_ci is None


class TestBreakdown:
    def test_by_subs(self):
        rows = [
            row(total_subs_x=2),
            row(total_subs_x=10),
            row(total_subs_x=12),
            row(total_subs_x=100),
        ]
        bd = breakdown_by(rows, "subs")
        assert bd["<5x"].n == 1
        assert bd["5-20x"].n == 2
        assert bd["50x+"].n == 1

    def test_by_segment(self):
        rows = [row(segment="Mainboard"), row(segment="SME"), row(segment="Mainboard")]
        bd = breakdown_by(rows, "segment")
        assert bd["Mainboard"].n == 2
        assert bd["SME"].n == 1

    def test_by_size(self):
        rows = [row(issue_size_cr=50), row(issue_size_cr=1500), row(issue_size_cr=3000)]
        bd = breakdown_by(rows, "size")
        assert bd["<100cr"].n == 1
        assert bd["500-2000cr"].n == 1
        assert bd["2000cr+"].n == 1

    def test_unknown_dim_raises(self):
        with pytest.raises(ValueError):
            breakdown_by([row()], "nonsense")  # type: ignore[arg-type]

    def test_missing_dim_values_are_skipped(self):
        rows = [row(total_subs_x=None), row(total_subs_x=10)]
        bd = breakdown_by(rows, "subs")
        assert sum(s.n for s in bd.values()) == 1


class TestDescribeBias:
    def test_overstated(self):
        assert describe_bias(-6.6) == (
            "Historically, GMP overstated listing gains by a median of 6.6 points."
        )

    def test_understated(self):
        assert "understated listing gains by a median of 4.0 points" in describe_bias(4.0)

    def test_close(self):
        assert "close to listing gains" in describe_bias(0.4)

    def test_none(self):
        assert "Not enough data" in describe_bias(None)

    def test_never_recommends(self):
        for value in (-30.0, -1.5, 0.0, 2.0, 45.0, None):
            text = describe_bias(value).lower()
            for word in ("buy", "sell", "avoid", "invest", "should"):
                assert word not in text


class TestComparableDistance:
    def test_zero_distance(self):
        assert _comparable_distance(10, 20, 10, 20) == pytest.approx(0)

    def test_symmetric(self):
        assert _comparable_distance(5, 10, 15, 30) == pytest.approx(
            _comparable_distance(15, 30, 5, 10)
        )

    def test_gmp_only_component(self):
        # 5pp gap with identical subscription -> distance 1
        assert _comparable_distance(10, 20, 15, 20) == pytest.approx(1.0)

    def test_unknown_subscription_uses_gmp_only(self):
        assert _comparable_distance(10, None, 20, 500) == pytest.approx(2.0)


class TestFindComparables:
    def test_finds_nearest_first(self):
        universe = [
            row(id=1, gmp_rupees=10, total_subs_x=10),  # implied 10%
            row(id=2, gmp_rupees=20, total_subs_x=25),  # implied 20%
            row(id=3, gmp_rupees=50, total_subs_x=100),  # implied 50%
        ]
        comps = find_comparables(12, 11, universe, k=3)
        assert comps[0].row.id == 1
        assert comps[0].distance < comps[1].distance

    def test_respects_cutoff(self):
        universe = [
            row(id=1, gmp_rupees=10, total_subs_x=10),
            row(id=2, gmp_rupees=200, total_subs_x=500),
        ]
        comps = find_comparables(10, 10, universe, distance_cutoff=0.5)
        assert [c.row.id for c in comps] == [1]

    def test_k_caps_results(self):
        universe = [row(id=i, gmp_rupees=10 + i * 0.1, total_subs_x=10) for i in range(50)]
        assert len(find_comparables(10, 10, universe, k=5)) == 5

    def test_skips_missing_gmp_or_subscription(self):
        universe = [
            row(id=1, gmp_rupees=None, total_subs_x=10),
            row(id=2, gmp_rupees=10, total_subs_x=None),
            row(id=3, gmp_rupees=10, total_subs_x=10),
        ]
        assert [c.row.id for c in find_comparables(10, 10, universe)] == [3]

    def test_skips_unlisted(self):
        universe = [row(id=1, listing_open=None), row(id=2)]
        assert [c.row.id for c in find_comparables(20, 10, universe)] == [2]

    def test_unknown_target_subscription_matches_gmp_only(self):
        universe = [
            row(id=1, gmp_rupees=10, total_subs_x=None),
            row(id=2, gmp_rupees=11, total_subs_x=300),
        ]
        comps = find_comparables(10, None, universe)
        assert [c.row.id for c in comps] == [1, 2]

    def test_segment_filter(self):
        universe = [
            row(id=1, segment="Mainboard", gmp_rupees=10, total_subs_x=10),
            row(id=2, segment="SME", gmp_rupees=10, total_subs_x=10),
        ]
        comps = find_comparables(10, 10, universe, same_segment="SME")
        assert [c.row.id for c in comps] == [2]

    def test_listed_before_excludes_same_day_later_and_undated(self):
        universe = [
            row(id=1, listing_date=date(2025, 1, 1)),
            row(id=2, listing_date=date(2025, 2, 1)),  # same day as target
            row(id=3, listing_date=date(2025, 3, 1)),  # after target
            row(id=4, listing_date=None),
        ]
        comps = find_comparables(20, 10, universe, listed_before=date(2025, 2, 1))
        assert [c.row.id for c in comps] == [1]


def _comps_with_errors(errors: list[float]) -> list[Comparable]:
    # Each comparable: implied 20% on a 100 issue, actual = 20 + error.
    return [
        Comparable(
            row=row(id=i, gmp_rupees=20, listing_open=120 + e),
            distance=0.1,
            implied_gain_pct=20.0,
        )
        for i, e in enumerate(errors)
    ]


class TestRealityAdjusted:
    def test_shifts_implied_by_comparable_errors(self):
        comps = _comps_with_errors([-10, -5, -5, -5, -5, -5, -5, 0, 5, 10])
        est = reality_adjusted(30, comps)
        assert est.median == pytest.approx(25)
        assert est.p25 == pytest.approx(25)
        assert est.p75 == pytest.approx(30 - 1.25)  # p75 of errors = -1.25
        assert est.summary.n_with_data == 10

    def test_refuses_small_sample(self):
        assert reality_adjusted(30, _comps_with_errors([-5] * 9)) is None

    def test_counts_only_comparables_with_the_chosen_price(self):
        comps = _comps_with_errors([-5] * 10)
        no_close = [Comparable(row=row(listing_close=None), distance=0.1, implied_gain_pct=20.0)]
        assert reality_adjusted(30, comps[:9] + no_close, use="close") is None


class TestBacktest:
    @staticmethod
    def _series(n: int, listing_open: float = 115.0) -> list[IPORow]:
        # Identical IPOs on consecutive days: implied 20%, actual 15% (5 points overstated).
        return [
            row(
                id=i,
                gmp_rupees=20,
                total_subs_x=10,
                listing_open=listing_open,
                listing_close=listing_open,
                listing_date=date(2025, 1, 1) + timedelta(days=i),
            )
            for i in range(n)
        ]

    def test_walk_forward_learns_constant_bias(self):
        bt = backtest(self._series(15))
        assert bt.n_evaluated == 5  # IPOs 10-14 each have at least 10 earlier ones
        assert bt.n_skipped == 10
        assert bt.median_abs_error_raw == pytest.approx(5)
        assert bt.median_abs_error_adjusted == pytest.approx(0)
        assert bt.iqr_coverage == 1.0
        # Paired on the same eligible IPOs.
        assert (bt.n_model_closer, bt.n_gmp_closer, bt.n_tied) == (5, 0, 0)

    def test_uses_only_earlier_listings(self):
        early = self._series(10)
        target = row(
            id=100,
            gmp_rupees=20,
            total_subs_x=10,
            listing_open=115,
            listing_date=date(2025, 6, 1),
        )
        # Later IPOs with a wildly different outcome must not leak into the target's estimate.
        later = [
            row(id=200 + i, gmp_rupees=20, total_subs_x=10, listing_open=190,
                listing_date=date(2025, 9, 1) + timedelta(days=i))
            for i in range(10)
        ]  # fmt: skip
        bt = backtest(early + [target] + later, min_n=10)
        # Evaluated: the target (10 earlier) and every later IPO. The target is exact
        # (estimate 15%, actual 15%); each later IPO lists at +90% while the earlier
        # majority says 15%, a 75-point miss. If later IPOs leaked into the target's
        # comparables, its miss would not be 0 and the mean would differ.
        assert bt.n_evaluated == 11
        assert bt.median_abs_error_adjusted == pytest.approx(75)
        assert bt.mean_abs_error_adjusted == pytest.approx((0 + 75 * 10) / 11)

    def test_nothing_to_evaluate(self):
        bt = backtest(self._series(5))
        assert bt.n_evaluated == 0
        assert bt.median_abs_error_adjusted is None
        assert bt.iqr_coverage is None
