"""Home page: pick a current or recent IPO and see its reality-adjusted estimate."""
from __future__ import annotations

from datetime import timedelta

import pandas as pd
import streamlit as st

from gmp_check.clock import now_ist
from gmp_check.ui._shared import (
    choose_mode,
    fmt_hours_since,
    fmt_pct,
    fmt_pp,
    fmt_rupees,
    load_dataframe,
    mode_banner,
    na_to_none,
    page_header,
    render_reality_section,
)

st.set_page_config(page_title="GMP Reality Check", layout="wide")

page_header(
    "GMP Reality Check",
    "How accurate has grey-market premium been at predicting listing-day gains?",
)

mode = choose_mode()
df = load_dataframe(mode)
mode_banner(mode, df)

today = now_ist().date()
listing_ts = pd.to_datetime(df["listing_date"])
recent = df[listing_ts.isna() | (listing_ts >= pd.Timestamp(today - timedelta(days=60)))].copy()
recent["_sort"] = pd.to_datetime(recent["listing_date"])
recent = recent.sort_values("_sort", ascending=False, na_position="first")
if recent.empty:
    st.info("No current or recent IPOs. Try the Manual page.")
    st.stop()


def _label(row: pd.Series) -> str:
    listing_date = na_to_none(row["listing_date"])
    if listing_date is None:
        when = "listing date not set"
    elif listing_date > today:
        when = f"lists {listing_date:%d %b %Y}"
    else:
        when = f"listed {listing_date:%d %b %Y}"
    return f"{row['name']}  ·  {row['segment']}  ·  {when}"


options = {_label(r): int(r["id"]) for _, r in recent.iterrows()}
choice = st.selectbox("Pick an IPO", list(options))
ipo = df[df["id"] == options[choice]].iloc[0]
has_listed = pd.notna(ipo["listing_open"])

st.divider()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Issue price", fmt_rupees(ipo["issue_price"]))
c2.metric("Last GMP before listing" if has_listed else "Latest GMP", fmt_rupees(ipo["gmp_rupees"]))
c3.metric("Implied gain", fmt_pct(ipo["implied_gain_pct"]))
c4.metric("GMP last updated", fmt_hours_since(ipo["gmp_captured_at"]))

details = [f"GMP source: {na_to_none(ipo['gmp_source']) or 'N/A'}", f"Exchange: {ipo['exchange']}"]
if na_to_none(ipo["gmp_precision"]) == "date":
    details.append("GMP time known to the day only")
for col, label in (("total_subs_x", "Total"), ("qib_x", "QIB"), ("nii_x", "NII"), ("retail_x", "Retail")):
    if pd.notna(ipo[col]):
        details.append(f"{label} subscription: {ipo[col]:.1f}x")
st.caption("  ·  ".join(details))

if na_to_none(ipo["subs_partial"]):
    st.info(
        "Subscription was captured while bidding was still open, so the final figure may "
        "be higher. Past IPOs are matched on their final subscription."
    )

if has_listed:
    close_part = (
        f", closed {fmt_rupees(ipo['listing_close'])} ({fmt_pct(ipo['actual_close_pct'])})"
        if pd.notna(ipo["listing_close"])
        else ""
    )
    via = (
        " (NSE's open via IPO GMP Today, verified source)"
        if str(na_to_none(ipo["listing_source"]) or "").startswith("secondary:")
        else ""
    )
    st.markdown(
        f"**Listing day:** opened {fmt_rupees(ipo['listing_open'])}{via} "
        f"({fmt_pct(ipo['actual_open_pct'])}){close_part}. "
        f"Error vs GMP at open: {fmt_pp(ipo['error_open_pts'])}."
    )

st.divider()

if pd.isna(ipo["implied_gain_pct"]):
    reasons = {
        "conflict": "Its GMP observations disagree at the latest pre-cutoff moment, so the GMP is unverifiable.",
        "after_cutoff_only": "Every GMP observation is from after the cutoff (end of the day before listing).",
    }
    st.info(
        reasons.get(
            na_to_none(ipo["gmp_status"]),
            "No verifiable GMP is available by the end of the day before listing, "
            "so there is nothing to compare.",
        )
    )
    st.stop()

render_reality_section(
    implied=float(ipo["implied_gain_pct"]),
    total_subs_x=na_to_none(ipo["total_subs_x"]),
    segment=ipo["segment"],
    universe_df=df[df["id"] != ipo["id"]],
    listed_before=na_to_none(ipo["listing_date"]),
)
