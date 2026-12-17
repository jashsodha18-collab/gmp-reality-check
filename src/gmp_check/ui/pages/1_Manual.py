"""Manual mode: enter IPO details by hand and see the reality-adjusted estimate."""
from __future__ import annotations

import streamlit as st

from gmp_check.analysis import implied_gain_pct
from gmp_check.ui._shared import (
    demo_banner,
    fmt_pct,
    load_dataframe,
    page_header,
    render_reality_section,
)

st.set_page_config(page_title="Manual — GMP Reality Check", layout="wide")

page_header(
    "Manual mode",
    "Type in issue price, GMP and subscription. Company name is just a label.",
)
demo_banner(load_dataframe())

with st.form("manual"):
    c1, c2 = st.columns([2, 1])
    name = c1.text_input("Company name (optional label)", value="")
    segment = c2.radio("Segment", ["Mainboard", "SME"], horizontal=True)

    p1, p2 = st.columns(2)
    issue_price = p1.number_input(
        "Issue price (₹)", min_value=1.0, value=200.0, step=1.0
    )
    gmp_mode = p2.radio(
        "GMP input", ["Single value", "Range (low–high)"], horizontal=True
    )

    if gmp_mode == "Single value":
        gmp_value = st.number_input("GMP (₹)", value=40.0, step=1.0)
        gmp_low = gmp_high = None
    else:
        g1, g2 = st.columns(2)
        gmp_low = g1.number_input("GMP low (₹)", value=30.0, step=1.0)
        gmp_high = g2.number_input("GMP high (₹)", value=50.0, step=1.0)
        gmp_value = (gmp_low + gmp_high) / 2

    st.markdown("**Subscription** (total is required for comparable matching)")
    s1, s2, s3, s4 = st.columns(4)
    total_subs = s1.number_input("Total (x)", min_value=0.0, value=10.0, step=0.5)
    qib = s2.number_input("QIB (x)", min_value=0.0, value=0.0, step=0.5)
    nii = s3.number_input("NII (x)", min_value=0.0, value=0.0, step=0.5)
    retail = s4.number_input("Retail (x)", min_value=0.0, value=0.0, step=0.5)

    submitted = st.form_submit_button("Analyze")

if not submitted:
    st.info("Fill the fields and press Analyze.")
    st.stop()

implied = implied_gain_pct(gmp_value, issue_price)
implied_low = (
    implied_gain_pct(gmp_low, issue_price) if gmp_low is not None else None
)
implied_high = (
    implied_gain_pct(gmp_high, issue_price) if gmp_high is not None else None
)

st.divider()
header = name.strip() or "This IPO"
st.subheader(header)

if implied_low is not None:
    c1, c2 = st.columns(2)
    c1.metric("Implied gain (midpoint)", fmt_pct(implied))
    c2.metric(
        "Implied range", f"{fmt_pct(implied_low)} to {fmt_pct(implied_high)}"
    )
else:
    st.metric("Implied gain (GMP)", fmt_pct(implied))

df = load_dataframe()
past_df = df[df["listing_open"].notna()]
if past_df.empty:
    st.warning("No past IPOs with listing data — comparables unavailable.")
    st.stop()

render_reality_section(
    implied=float(implied),
    total_subs_x=float(total_subs),
    segment=segment,
    past_df=past_df,
)
