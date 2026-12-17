"""Home page: pick a current or recent IPO and see its reality-adjusted estimate."""
from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

from gmp_check.ui._shared import (
    dataframe_to_rows,
    demo_banner,
    fmt_hours_since,
    fmt_pct,
    fmt_rupees,
    load_dataframe,
    page_header,
    render_reality_section,
)

st.set_page_config(page_title="GMP Reality Check", layout="wide")

page_header(
    "GMP Reality Check",
    "How accurate has grey-market premium been at predicting listing-day gains?",
)

df = load_dataframe()
if df.empty:
    st.warning("No IPOs in the database. Run `python -m gmp_check.seed` to load fake data.")
    st.stop()
demo_banner(df)

today = pd.Timestamp(date.today())
listing_date = pd.to_datetime(df["listing_date"])
recent_mask = listing_date.isna() | (listing_date >= today - pd.Timedelta(days=60))
recent_df = df[recent_mask].copy()
recent_df["_sort"] = pd.to_datetime(recent_df["listing_date"])
recent_df = recent_df.sort_values("_sort", ascending=False, na_position="first")

if recent_df.empty:
    st.info("No current or recent IPOs. Try the Manual page.")
    st.stop()


def _label(row: pd.Series) -> str:
    when = (
        f"lists {row['listing_date']}"
        if pd.notna(row["listing_date"])
        else "upcoming"
    )
    return f"{row['name']}  —  {row['segment']}  ·  {when}"


options = {_label(r): int(r["id"]) for _, r in recent_df.iterrows()}
label = st.selectbox("Pick an IPO", list(options.keys()))
ipo = df[df["id"] == options[label]].iloc[0]

st.divider()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Issue price", fmt_rupees(ipo["issue_price"]))
c2.metric("Latest GMP", fmt_rupees(ipo["gmp_rupees"]))
c3.metric("Implied gain", fmt_pct(ipo["implied_gain_pct"]))
c4.metric("GMP captured", fmt_hours_since(ipo["gmp_captured_at"]))

sub_bits = []
if pd.notna(ipo["total_subs_x"]):
    sub_bits.append(f"Total subscription: {ipo['total_subs_x']:.1f}x")
if pd.notna(ipo["qib_x"]):
    sub_bits.append(f"QIB: {ipo['qib_x']:.1f}x")
if pd.notna(ipo["nii_x"]):
    sub_bits.append(f"NII: {ipo['nii_x']:.1f}x")
if pd.notna(ipo["retail_x"]):
    sub_bits.append(f"Retail: {ipo['retail_x']:.1f}x")
subs_line = "  ·  ".join(sub_bits) if sub_bits else "No subscription data"
st.caption(
    f"Source: {ipo['gmp_source']}  ·  Exchange: {ipo['exchange']}  ·  Segment: {ipo['segment']}"
    + (f"  ·  {subs_line}" if sub_bits else "")
)

st.divider()

if pd.isna(ipo["implied_gain_pct"]) or pd.isna(ipo["total_subs_x"]):
    st.info(
        "Not enough data to compute comparables for this IPO "
        "(GMP or total subscription is missing)."
    )
    st.stop()

past_df = df[(df["id"] != ipo["id"]) & df["listing_open"].notna()]
render_reality_section(
    implied=float(ipo["implied_gain_pct"]),
    total_subs_x=float(ipo["total_subs_x"]),
    segment=ipo["segment"],
    past_df=past_df,
)
