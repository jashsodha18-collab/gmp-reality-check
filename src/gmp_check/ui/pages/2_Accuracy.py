"""Accuracy page: hit rate and error distribution across past IPOs."""
from __future__ import annotations

import altair as alt
import pandas as pd
import streamlit as st

from gmp_check.analysis import accuracy_summary, breakdown_by
from gmp_check.ui._shared import (
    dataframe_to_rows,
    demo_banner,
    fmt_pp,
    load_dataframe,
    page_header,
)

st.set_page_config(page_title="Accuracy — GMP Reality Check", layout="wide")

page_header(
    "GMP accuracy, historically",
    "Hit rate and error distribution across past IPOs with recorded listing prices.",
)

df = load_dataframe()
demo_banner(df)
hist = df[df["listing_open"].notna()].copy()
if hist.empty:
    st.warning("No past IPOs with listing data yet.")
    st.stop()

c1, c2 = st.columns([1, 2])
segments = c1.multiselect(
    "Segment",
    sorted(hist["segment"].unique()),
    default=list(sorted(hist["segment"].unique())),
)
filtered = hist[hist["segment"].isin(segments)]

rows = dataframe_to_rows(filtered)
summary_open = accuracy_summary(rows, use="open")
summary_close = accuracy_summary(rows, use="close")

m1, m2, m3, m4 = st.columns(4)
m1.metric("IPOs analyzed", summary_open.n)
m2.metric(
    "Direction hit rate",
    f"{summary_open.hit_rate:.0%}" if summary_open.hit_rate is not None else "N/A",
)
m3.metric("Median error (open)", fmt_pp(summary_open.median_error))
m4.metric("Median error (close)", fmt_pp(summary_close.median_error))

st.caption(
    f"Mean error (open): {fmt_pp(summary_open.mean_error)}  ·  "
    f"IQR (open): {fmt_pp(summary_open.p25_error)} to {fmt_pp(summary_open.p75_error)}"
)

st.divider()
st.subheader("By subscription bucket")

bd_subs = breakdown_by(rows, "subs", use="open")
order = ["<5x", "5-20x", "20-50x", "50x+"]
bd_df = pd.DataFrame(
    [
        {
            "Bucket": k,
            "n": bd_subs[k].n,
            "Hit rate": bd_subs[k].hit_rate,
            "Median error (pp)": bd_subs[k].median_error,
        }
        for k in order
        if k in bd_subs
    ]
)

if bd_df.empty:
    st.info("No subscription data to break down.")
else:
    col_a, col_b = st.columns(2)
    with col_a:
        hit_chart = (
            alt.Chart(bd_df)
            .mark_bar(color="#4A9EFF")
            .encode(
                x=alt.X("Bucket:N", sort=order, title="Subscription bucket"),
                y=alt.Y(
                    "Hit rate:Q",
                    axis=alt.Axis(format="%"),
                    title="Direction hit rate",
                    scale=alt.Scale(domain=[0, 1]),
                ),
                tooltip=[
                    "Bucket",
                    "n",
                    alt.Tooltip("Hit rate:Q", format=".0%"),
                ],
            )
            .properties(height=320, title="Hit rate by subscription bucket")
        )
        st.altair_chart(hit_chart, use_container_width=True)
    with col_b:
        err_chart = (
            alt.Chart(bd_df)
            .mark_bar()
            .encode(
                x=alt.X("Bucket:N", sort=order, title="Subscription bucket"),
                y=alt.Y(
                    "Median error (pp):Q",
                    title="Median error (percentage points)",
                ),
                color=alt.condition(
                    alt.datum["Median error (pp)"] > 0,
                    alt.value("#4AD395"),
                    alt.value("#FF6B6B"),
                ),
                tooltip=[
                    "Bucket",
                    "n",
                    alt.Tooltip("Median error (pp):Q", format="+.1f"),
                ],
            )
            .properties(height=320, title="Median error by subscription bucket")
        )
        st.altair_chart(err_chart, use_container_width=True)

st.divider()
st.subheader("By segment")
bd_seg = breakdown_by(rows, "segment", use="open")
seg_df = pd.DataFrame(
    [
        {
            "Segment": k,
            "n": v.n,
            "Hit rate": f"{v.hit_rate:.0%}" if v.hit_rate is not None else "N/A",
            "Median error (pp)": fmt_pp(v.median_error),
            "Mean error (pp)": fmt_pp(v.mean_error),
        }
        for k, v in bd_seg.items()
    ]
)
st.dataframe(seg_df, use_container_width=True, hide_index=True)

st.divider()
st.subheader("Past IPOs: GMP implied vs actual")
table_cols = [
    "name",
    "segment",
    "listing_date",
    "issue_price",
    "gmp_rupees",
    "implied_gain_pct",
    "total_subs_x",
    "actual_open_pct",
    "actual_close_pct",
    "error_open_pts",
]
tbl = (
    filtered[table_cols]
    .sort_values("listing_date", ascending=False)
    .rename(
        columns={
            "name": "Name",
            "segment": "Segment",
            "listing_date": "Listing date",
            "issue_price": "Price (₹)",
            "gmp_rupees": "GMP (₹)",
            "implied_gain_pct": "Implied %",
            "total_subs_x": "Subs (x)",
            "actual_open_pct": "Actual open %",
            "actual_close_pct": "Actual close %",
            "error_open_pts": "Error (pp, open)",
        }
    )
)
st.dataframe(tbl, use_container_width=True, hide_index=True)
