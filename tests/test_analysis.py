from __future__ import annotations

import pytest

from gmp_check.analysis import (
    IPORow,
    MIN_COMPARABLES_FOR_ESTIMATE,
    _comparable_distance,
    _percentile,
    accuracy_summary,
    actual_gain_pct,
    breakdown_by,
    comparables_are_sufficient,
    direction_match,
    error_pts,
    find_comparables,
    implied_gain_pct,
    issue_size_bucket,
    subscription_bucket,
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
    )
    defaults.update(kwargs)
    return IPORow(**defaults)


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


class TestPercentile:
    def test_median_of_odd_sequence(self):
        assert _percentile([1, 2, 3, 4, 5], 0.5) == 3.0

    def test_interpolation(self):
        # 25th percentile of [1,2,3,4,5]: k = 4 * 0.25 = 1 -> exactly index 1 -> 2
        assert _percentile([1, 2, 3, 4, 5], 0.25) == 2.0

    def test_mid_interpolation(self):
        # p25 of [10, 20, 30, 40]: k = 3*0.25 = 0.75 -> 10*0.25 + 20*0.75 = 17.5
        assert _percentile([10, 20, 30, 40], 0.25) == 17.5

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            _percentile([], 0.5)


class TestAccuracySummary:
    def test_all_hits(self):
        rows = [
            row(gmp_rupees=20, listing_open=130),  # implied 20, actual 30
            row(gmp_rupees=10, listing_open=105),  # implied 10, actual 5
        ]
        s = accuracy_summary(rows)
        assert s.n == 2
        assert s.hit_rate == 1.0
        assert s.mean_error == pytest.approx((10 + -5) / 2)

    def test_mixed_direction(self):
        rows = [
            row(gmp_rupees=20, listing_open=90),   # implied +20, actual -10 -> miss
            row(gmp_rupees=10, listing_open=110),  # implied +10, actual +10 -> hit
        ]
        s = accuracy_summary(rows)
        assert s.hit_rate == 0.5

    def test_missing_data_counted_but_skipped_in_stats(self):
        rows = [
            row(gmp_rupees=None, listing_open=120),
            row(gmp_rupees=20, listing_open=None),
            row(gmp_rupees=10, listing_open=105),
        ]
        s = accuracy_summary(rows)
        assert s.n == 3
        assert s.n_with_error == 1
        assert s.n_with_direction == 1

    def test_use_close_vs_open(self):
        rows = [row(gmp_rupees=10, listing_open=115, listing_close=105)]
        s_open = accuracy_summary(rows, use="open")
        s_close = accuracy_summary(rows, use="close")
        assert s_open.mean_error == pytest.approx(5)
        assert s_close.mean_error == pytest.approx(-5)

    def test_empty_rows(self):
        s = accuracy_summary([])
        assert s.n == 0
        assert s.hit_rate is None
        assert s.mean_error is None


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


class TestComparableDistance:
    def test_zero_distance(self):
        assert _comparable_distance(10, 20, 10, 20) == pytest.approx(0)

    def test_symmetric(self):
        a = _comparable_distance(5, 10, 15, 30)
        b = _comparable_distance(15, 30, 5, 10)
        assert a == pytest.approx(b)

    def test_gmp_only_component(self):
        # 5pp gap in GMP with identical subs -> distance 1
        assert _comparable_distance(10, 20, 15, 20) == pytest.approx(1.0)


class TestFindComparables:
    def test_finds_nearest_first(self):
        universe = [
            row(id=1, issue_price=100, gmp_rupees=10, total_subs_x=10),   # implied 10%
            row(id=2, issue_price=100, gmp_rupees=20, total_subs_x=25),   # implied 20%
            row(id=3, issue_price=100, gmp_rupees=50, total_subs_x=100),  # implied 50%
        ]
        comps = find_comparables(target_gmp_pct=12, target_total_subs_x=11, universe=universe, k=3)
        assert comps[0].row.id == 1
        assert comps[0].distance < comps[1].distance

    def test_respects_cutoff(self):
        universe = [
            row(id=1, issue_price=100, gmp_rupees=10, total_subs_x=10),
            row(id=2, issue_price=100, gmp_rupees=200, total_subs_x=500),
        ]
        comps = find_comparables(10, 10, universe, distance_cutoff=0.5)
        assert len(comps) == 1
        assert comps[0].row.id == 1

    def test_k_caps_results(self):
        universe = [
            row(id=i, issue_price=100, gmp_rupees=10 + i * 0.1, total_subs_x=10)
            for i in range(50)
        ]
        comps = find_comparables(10, 10, universe, k=5)
        assert len(comps) == 5

    def test_skips_missing(self):
        universe = [
            row(id=1, gmp_rupees=None, total_subs_x=10),
            row(id=2, issue_price=100, gmp_rupees=10, total_subs_x=None),
            row(id=3, issue_price=100, gmp_rupees=10, total_subs_x=10),
        ]
        comps = find_comparables(10, 10, universe)
        assert len(comps) == 1
        assert comps[0].row.id == 3

    def test_segment_filter(self):
        universe = [
            row(id=1, segment="Mainboard", issue_price=100, gmp_rupees=10, total_subs_x=10),
            row(id=2, segment="SME", issue_price=100, gmp_rupees=10, total_subs_x=10),
        ]
        comps = find_comparables(10, 10, universe, same_segment="SME")
        assert len(comps) == 1
        assert comps[0].row.id == 2

    def test_insufficient_comparables_flag(self):
        assert comparables_are_sufficient([]) is False
        comps = [None] * MIN_COMPARABLES_FOR_ESTIMATE  # type: ignore[list-item]
        assert comparables_are_sufficient(comps) is True  # type: ignore[arg-type]
