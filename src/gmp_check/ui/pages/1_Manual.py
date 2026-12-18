"""Manual mode: enter IPO details by hand and see the reality-adjusted estimate."""
from __future__ import annotations

import streamlit as st

from gmp_check.analysis import implied_gain_pct
from gmp_check.ui._shared import (
    choose_mode,
    fmt_pct,
    load_dataframe,
    mode_banner,
    page_header,
    render_reality_section,
)

st.set_page_config(page_title="Manual · GMP Reality Check", layout="wide")

page_header(
    "Manual mode",
    "Type in issue price, GMP and (if known) subscription. Company name is just a label.",
)
mode = choose_mode()
df = load_dataframe(mode)
mode_banner(mode, df)

# Outside the form: widgets inside a form don't rerun the page, so the GMP fields
# below could not switch between single and range until submit.
gmp_mode = st.radio("GMP input", ["Single value", "Range (low to high)"], horizontal=True)

with st.form("manual"):
    c1, c2, c3 = st.columns([2, 1, 1])
    name = c1.text_input("Company name (optional label)")
    segment = c2.radio("Segment", ["Mainboard", "SME"], horizontal=True)
    issue_price = c3.number_input("Issue price (₹)", min_value=1.0, value=200.0, step=1.0)

    if gmp_mode == "Single value":
        gmp_value = st.number_input("GMP (₹)", value=40.0, step=1.0)
        gmp_low = gmp_high = None
    else:
        g1, g2 = st.columns(2)
        gmp_low = g1.number_input("GMP low (₹)", value=30.0, step=1.0)
        gmp_high = g2.number_input("GMP high (₹)", value=50.0, step=1.0)
        gmp_value = None

    total_subs = st.number_input(
        "Total subscription (x), optional",
        min_value=0.0,
        value=None,
        step=0.5,
        placeholder="Unknown",
    )
    st.caption(
        "Leave subscription blank to match on GMP alone. Past IPOs are matched on their "
        "final subscription, so a figure taken while bidding is still open will understate it."
    )
    submitted = st.form_submit_button("Analyze")

if not submitted:
    st.info("Fill in the fields and press Analyze.")
    st.stop()

if gmp_low is not None and gmp_high is not None:
    if gmp_low > gmp_high:
        st.error("GMP low is above GMP high.")
        st.stop()
    gmp_value = (gmp_low + gmp_high) / 2

implied = implied_gain_pct(gmp_value, issue_price)

st.divider()
st.subheader(name.strip() or "This IPO")
if gmp_low is not None:
    c1, c2 = st.columns(2)
    c1.metric("Implied gain (midpoint)", fmt_pct(implied))
    c2.metric(
        "Implied range",
        f"{fmt_pct(implied_gain_pct(gmp_low, issue_price))} to "
        f"{fmt_pct(implied_gain_pct(gmp_high, issue_price))}",
    )
else:
    st.metric("Implied gain", fmt_pct(implied))

render_reality_section(
    implied=implied,
    total_subs_x=total_subs,
    segment=segment,
    universe_df=df,
)
