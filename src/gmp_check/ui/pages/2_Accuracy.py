"""Accuracy page: how GMP compared with listing outcomes, and whether the adjustment helps."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from gmp_check.analysis import (
    MIN_COMPARABLES_FOR_ESTIMATE,
    AccuracySummary,
    accuracy_summary,
    breakdown_by,
    describe_bias,
)
from gmp_check.ui._shared import (
    choose_mode,
    dataframe_to_rows,
    fmt_abs_pp,
    fmt_ci,
    fmt_pp,
    fmt_share,
    load_dataframe,
    mode_banner,
    page_header,
    run_backtest,
)

MAINBOARD_BLUE = "#4A9EFF"
SME_AMBER = "#F5B942"
POSITIVE = "#4AD395"
NEGATIVE = "#FF6B6B"
MUTED = "#8B95A9"

st.set_page_config(page_title="Accuracy · GMP Reality Check", layout="wide")

page_header(
    "GMP accuracy, historically",
    "How grey-market premium compared with what IPOs actually did on listing day.",
)

mode = choose_mode()
df = load_dataframe(mode)
mode_banner(mode, df)

statuses = df["gmp_status"].dropna()
if not statuses.empty:
    counts = statuses.value_counts()
    st.caption(
        f"GMP coverage across all {len(df)} IPOs: "
        f"{counts.get('ok', 0) + counts.get('zero', 0)} with a reference GMP "
        f"(of which {counts.get('zero', 0)} zero, kept as a 0% prediction); "
        f"{counts.get('missing', 0)} missing; {counts.get('after_cutoff_only', 0)} "
        f"only after the cutoff; {counts.get('conflict', 0)} unverifiable. "
        f"{int(df['listing_open'].isna().sum())} without a listing-day open."
    )

listed = df[df["listing_open"].notna()]
if listed.empty:
    st.warning("No IPOs with a listing-day price yet.")
    st.stop()

c1, c2 = st.columns([2, 1])
all_segments = sorted(listed["segment"].unique())
segments = c1.multiselect("Segment", all_segments, default=all_segments)
measured_at = c2.radio("Measured at", ["Listing open", "Listing close"], horizontal=True)
use = "open" if measured_at == "Listing open" else "close"
actual_col = f"actual_{use}_pct"
error_col = f"error_{use}_pts"

filtered = listed[listed["segment"].isin(segments)]
rows = dataframe_to_rows(filtered)
s = accuracy_summary(rows, use=use)
if s.n_with_data == 0:
    st.info("No IPOs in this selection have both a pre-listing GMP and a listing price.")
    st.stop()

st.caption(
    f"{s.n_with_data} of {s.n} listed IPOs in this selection have both a pre-listing GMP "
    f"and a listing-{use} price. The rest are left out rather than filled in."
)
if s.n_with_data < MIN_COMPARABLES_FOR_ESTIMATE:
    st.warning(
        f"Small sample: only {s.n_with_data} IPOs have both values, fewer than "
        f"{MIN_COMPARABLES_FOR_ESTIMATE}. The figures below are shown for transparency; "
        "read them as anecdotes, not a pattern."
    )

m1, m2, m3, m4 = st.columns(4)
m1.metric(
    "Direction hit rate",
    fmt_share(s.hit_rate),
    help=f"95% confidence interval: {fmt_ci(s.hit_rate_ci)} (Wilson).",
)
m2.metric(
    "Median error",
    fmt_pp(s.median_error),
    help="Actual minus implied gain. Negative means GMP overstated the listing gain.",
)
m3.metric(
    "Typical miss",
    fmt_abs_pp(s.median_abs_error),
    help="Median absolute error: how far off GMP was, whichever direction.",
)
m4.metric(
    "Rank correlation",
    "N/A" if s.rank_correlation is None else f"{s.rank_correlation:.2f}",
    help="Spearman correlation of implied vs actual gain. 1.00 would mean a higher GMP "
    "always came with a higher listing gain.",
)
st.markdown(
    f"{describe_bias(s.median_error)} GMP pointed the right direction "
    f"{fmt_share(s.hit_rate)} of the time (95% CI {fmt_ci(s.hit_rate_ci)}). "
    f"For context, {fmt_share(s.share_listed_positive)} of these IPOs listed above their "
    "issue price, so assuming every IPO would gain would have been right that often too."
)

st.divider()
st.subheader("Implied vs actual")
pairs = filtered.dropna(subset=["implied_gain_pct", actual_col]).assign(
    listed=lambda d: d["listing_date"].astype(str)
)
lo = float(min(pairs["implied_gain_pct"].min(), pairs[actual_col].min()))
hi = float(max(pairs["implied_gain_pct"].max(), pairs[actual_col].max()))
points = (
    alt.Chart(pairs)
    .mark_circle(size=70, opacity=0.85)
    .encode(
        x=alt.X("implied_gain_pct:Q", title="Implied by GMP (%)"),
        y=alt.Y(f"{actual_col}:Q", title=f"Actual at listing {use} (%)"),
        color=alt.Color(
            "segment:N",
            scale=alt.Scale(domain=["Mainboard", "SME"], range=[MAINBOARD_BLUE, SME_AMBER]),
            legend=alt.Legend(title=None, orient="top"),
        ),
        tooltip=[
            alt.Tooltip("name:N", title="IPO"),
            alt.Tooltip("segment:N", title="Segment"),
            alt.Tooltip("listed:N", title="Listed"),
            alt.Tooltip("implied_gain_pct:Q", title="Implied %", format="+.1f"),
            alt.Tooltip(f"{actual_col}:Q", title="Actual %", format="+.1f"),
        ],
    )
)
diagonal = (
    alt.Chart(pd.DataFrame({"x": [lo, hi], "y": [lo, hi]}))
    .mark_line(strokeDash=[4, 4], color=MUTED)
    .encode(x="x:Q", y="y:Q")
)
st.altair_chart((diagonal + points).properties(height=380), width="stretch")
st.caption(
    "Dashed line: actual equal to implied. Points below it listed lower than GMP implied; "
    "points above it listed higher."
)


def _bucket_table(summaries: dict[str, AccuracySummary], order: list[str], label: str) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                label: key,
                "IPOs": summaries[key].n_with_data,
                "Hit rate": fmt_share(summaries[key].hit_rate),
                "95% CI": fmt_ci(summaries[key].hit_rate_ci),
                "Median error": fmt_pp(summaries[key].median_error),
                "Typical miss": fmt_abs_pp(summaries[key].median_abs_error),
            }
            for key in order
            if key in summaries and summaries[key].n_with_data > 0
        ]
    )


st.divider()
st.subheader("By subscription bucket")
subs_order = ["<5x", "5-20x", "20-50x", "50x+"]
by_subs = breakdown_by(rows, "subs", use=use)
chart_df = pd.DataFrame(
    [
        {
            "bucket": key,
            "ipos": by_subs[key].n_with_data,
            "hit_rate": by_subs[key].hit_rate,
            "median_error": by_subs[key].median_error,
            "small": by_subs[key].n_with_data < MIN_COMPARABLES_FOR_ESTIMATE,
        }
        for key in subs_order
        if key in by_subs and by_subs[key].n_with_data > 0
    ]
)
if chart_df.empty:
    st.info("No subscription data in this selection.")
else:
    faded = alt.condition(alt.datum.small, alt.value(0.35), alt.value(1.0))
    tooltip = [
        alt.Tooltip("bucket:N", title="Subscription"),
        alt.Tooltip("ipos:Q", title="IPOs"),
        alt.Tooltip("hit_rate:Q", title="Hit rate", format=".0%"),
        alt.Tooltip("median_error:Q", title="Median error (pp)", format="+.1f"),
    ]
    col_a, col_b = st.columns(2)
    with col_a:
        hit_chart = (
            alt.Chart(chart_df)
            .mark_bar(color=MAINBOARD_BLUE)
            .encode(
                x=alt.X("bucket:N", sort=subs_order, title="Total subscription"),
                y=alt.Y(
                    "hit_rate:Q",
                    title="Direction hit rate",
                    axis=alt.Axis(format="%"),
                    scale=alt.Scale(domain=[0, 1]),
                ),
                opacity=faded,
                tooltip=tooltip,
            )
            .properties(height=300, title="Hit rate")
        )
        st.altair_chart(hit_chart, width="stretch")
    with col_b:
        err_chart = (
            alt.Chart(chart_df)
            .mark_bar()
            .encode(
                x=alt.X("bucket:N", sort=subs_order, title="Total subscription"),
                y=alt.Y("median_error:Q", title="Median error (pp)"),
                color=alt.condition(
                    alt.datum.median_error > 0, alt.value(POSITIVE), alt.value(NEGATIVE)
                ),
                opacity=faded,
                tooltip=tooltip,
            )
            .properties(height=300, title="Median error")
        )
        st.altair_chart(err_chart, width="stretch")
    st.dataframe(_bucket_table(by_subs, subs_order, "Subscription"), width="stretch", hide_index=True)
    if chart_df["small"].any():
        st.caption(
            f"Faded bars cover fewer than {MIN_COMPARABLES_FOR_ESTIMATE} IPOs; read them as "
            "anecdotes rather than patterns."
        )

st.divider()
st.subheader("By segment")
by_segment = breakdown_by(rows, "segment", use=use)
st.dataframe(
    _bucket_table(by_segment, ["Mainboard", "SME"], "Segment"), width="stretch", hide_index=True
)

st.divider()
st.subheader("Does the reality adjustment help?")
st.caption(
    "Walk-forward test: each past IPO's reality-adjusted estimate is rebuilt using only "
    "IPOs that listed before it, then compared with what actually happened."
)
bt = run_backtest(filtered, use)
if bt.n_evaluated < MIN_COMPARABLES_FOR_ESTIMATE:
    st.info(
        f"Only {bt.n_evaluated} IPOs had {MIN_COMPARABLES_FOR_ESTIMATE} or more earlier "
        "comparables, too few to judge the adjustment."
    )
else:
    b1, b2, b3 = st.columns(3)
    b1.metric("Typical miss, raw GMP", fmt_abs_pp(bt.median_abs_error_raw))
    b2.metric(
        "Typical miss, reality-adjusted",
        fmt_abs_pp(bt.median_abs_error_adjusted),
        delta=f"{bt.median_abs_error_adjusted - bt.median_abs_error_raw:+.1f} pp",
        delta_color="inverse",
    )
    b3.metric(
        "Actual inside the middle-50% range",
        fmt_share(bt.iqr_coverage),
        help="A well-calibrated middle-50% range contains the actual outcome about half the time.",
    )
    st.caption(
        f"{bt.n_evaluated} IPOs evaluated; {bt.n_skipped} skipped for having fewer than "
        f"{MIN_COMPARABLES_FOR_ESTIMATE} earlier comparables. Typical miss is the median "
        "absolute difference between the estimate and the actual gain."
    )

st.divider()
st.subheader("Past IPOs: GMP implied vs actual")
table = (
    filtered[
        [
            "name",
            "segment",
            "listing_date",
            "issue_price",
            "gmp_rupees",
            "implied_gain_pct",
            "total_subs_x",
            actual_col,
            error_col,
        ]
    ]
    .sort_values("listing_date", ascending=False)
    .rename(
        columns={
            "name": "Name",
            "segment": "Segment",
            "listing_date": "Listed",
            "issue_price": "Price (₹)",
            "gmp_rupees": "GMP (₹)",
            "implied_gain_pct": "Implied %",
            "total_subs_x": "Subs (x)",
            actual_col: f"Actual {use} %",
            error_col: f"Error at {use} (pp)",
        }
    )
)
st.dataframe(table.round(1), width="stretch", hide_index=True)
