"""Shared Streamlit helpers: data loading, formatting, comparables rendering."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import streamlit as st

from ..analysis import (
    MIN_COMPARABLES_FOR_ESTIMATE,
    IPORow,
    accuracy_summary,
    actual_gain_pct,
    comparables_are_sufficient,
    find_comparables,
    implied_gain_pct,
    issue_size_bucket,
    subscription_bucket,
)
from ..db import get_engine, get_session_factory, init_db
from ..models import IPO

DISCLAIMER = (
    "**Educational / analytical tool. Not investment advice.** "
    "GMP (grey market premium) is an unofficial, unregulated price that can change within hours."
)


def disclaimer() -> None:
    st.caption(DISCLAIMER)


def is_demo_data(df: pd.DataFrame) -> bool:
    """True when every GMP snapshot in the DB came from the seed generator."""
    if df.empty:
        return True
    sources = df["gmp_source"].dropna().astype(str)
    return len(sources) == 0 or all(s.startswith("seed:") for s in sources)


def demo_banner(df: pd.DataFrame) -> None:
    if is_demo_data(df):
        st.warning(
            "**Demo mode — fake data only.** This instance is running on seed "
            "data and does not reflect any real IPO. Import a CSV or wire up a "
            "live source to see real numbers."
        )


def page_header(title: str, subtitle: str | None = None) -> None:
    st.title(title)
    if subtitle:
        st.markdown(
            f"<p style='color:#8B95A9;margin-top:-0.5rem'>{subtitle}</p>",
            unsafe_allow_html=True,
        )
    disclaimer()


def fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    return f"{value:+.{digits}f}%"


def fmt_pp(value: float | None, digits: int = 1) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    return f"{value:+.{digits}f} pp"


def fmt_rupees(value: float | None) -> str:
    if value is None or pd.isna(value):
        return "N/A"
    return f"₹{value:,.2f}"


def fmt_hours_since(dt: Any) -> str:
    if dt is None or pd.isna(dt):
        return "N/A"
    if isinstance(dt, pd.Timestamp):
        dt = dt.to_pydatetime()
    if dt.tzinfo is None:
        now = datetime.utcnow()
    else:
        now = datetime.now(UTC)
    delta = now - dt
    hours = int(delta.total_seconds() // 3600)
    if hours < 1:
        return "less than an hour ago"
    if hours == 1:
        return "1 hour ago"
    if hours < 48:
        return f"{hours} hours ago"
    days = hours // 24
    return f"{days} days ago"


@st.cache_resource
def _engine():
    engine = get_engine()
    init_db(engine)
    # Demo-mode convenience: if the DB is empty (e.g. first boot on Streamlit
    # Cloud), load the fake seed so the UI has something to show. Idempotent
    # after that: the no-rows check only fires once per container restart.
    from ..seed import seed_db

    SF = get_session_factory(engine)
    with SF() as session:
        if session.query(IPO).count() == 0:
            seed_db(session)
    return engine


@st.cache_data(ttl=60, show_spinner=False)
def load_dataframe() -> pd.DataFrame:
    """One row per IPO with its latest GMP snapshot, subscription, and listing (if any)."""
    engine = _engine()
    SF = get_session_factory(engine)
    records = []
    with SF() as session:
        for ipo in session.query(IPO).all():
            snap = (
                max(ipo.gmp_snapshots, key=lambda s: s.captured_at)
                if ipo.gmp_snapshots
                else None
            )
            subs = ipo.subscription
            listing = ipo.listing
            records.append(
                {
                    "id": ipo.id,
                    "name": ipo.name,
                    "segment": ipo.segment,
                    "exchange": ipo.exchange,
                    "issue_price": ipo.issue_price,
                    "issue_size_cr": ipo.issue_size_cr,
                    "open_date": ipo.open_date,
                    "close_date": ipo.close_date,
                    "listing_date": ipo.listing_date,
                    "gmp_rupees": snap.gmp_rupees if snap else None,
                    "gmp_captured_at": snap.captured_at if snap else None,
                    "gmp_source": snap.source if snap else None,
                    "total_subs_x": subs.total_x if subs else None,
                    "qib_x": subs.qib_x if subs else None,
                    "nii_x": subs.nii_x if subs else None,
                    "retail_x": subs.retail_x if subs else None,
                    "listing_open": listing.listing_open if listing else None,
                    "listing_close": listing.listing_close if listing else None,
                }
            )
    df = pd.DataFrame(records)
    if df.empty:
        return df
    df["implied_gain_pct"] = df.apply(
        lambda r: implied_gain_pct(r["gmp_rupees"], r["issue_price"]), axis=1
    )
    df["actual_open_pct"] = df.apply(
        lambda r: actual_gain_pct(r["listing_open"], r["issue_price"]), axis=1
    )
    df["actual_close_pct"] = df.apply(
        lambda r: actual_gain_pct(r["listing_close"], r["issue_price"]), axis=1
    )
    df["error_open_pts"] = df["actual_open_pct"] - df["implied_gain_pct"]
    df["error_close_pts"] = df["actual_close_pct"] - df["implied_gain_pct"]
    df["subs_bucket"] = df["total_subs_x"].apply(subscription_bucket)
    df["size_bucket"] = df["issue_size_cr"].apply(issue_size_bucket)
    return df


def _val(x: Any) -> Any:
    return None if pd.isna(x) else x


def dataframe_to_rows(df: pd.DataFrame) -> list[IPORow]:
    return [
        IPORow(
            id=int(r["id"]),
            name=r["name"],
            segment=r["segment"],
            issue_price=float(r["issue_price"]),
            issue_size_cr=_val(r.get("issue_size_cr")),
            gmp_rupees=_val(r.get("gmp_rupees")),
            total_subs_x=_val(r.get("total_subs_x")),
            listing_open=_val(r.get("listing_open")),
            listing_close=_val(r.get("listing_close")),
        )
        for _, r in df.iterrows()
    ]


def _comp_actual_pct(row: IPORow, which: str) -> float | None:
    price = row.listing_open if which == "open" else row.listing_close
    if price is None:
        return None
    return round((price - row.issue_price) / row.issue_price * 100, 1)


def _comp_error(row: IPORow, implied: float) -> float | None:
    if row.listing_open is None:
        return None
    actual = (row.listing_open - row.issue_price) / row.issue_price * 100
    return round(actual - implied, 1)


def render_reality_section(
    implied: float,
    total_subs_x: float,
    segment: str,
    past_df: pd.DataFrame,
) -> None:
    """Render the reality-adjusted estimate + comparables table.

    `implied` is the target IPO's implied gain percent (from its GMP).
    `past_df` must contain only past IPOs with listing data.
    """
    past_rows = dataframe_to_rows(past_df)
    comps = find_comparables(
        target_gmp_pct=implied,
        target_total_subs_x=total_subs_x,
        universe=past_rows,
        k=20,
        distance_cutoff=2.0,
        same_segment=segment,
    )

    st.subheader("Reality-adjusted estimate")
    st.markdown(
        f"**Based on {len(comps)} similar past IPO{'s' if len(comps) != 1 else ''}** "
        f"(same segment, within distance cutoff of 2.0)."
    )

    if not comparables_are_sufficient(comps):
        st.warning(
            f"Small sample: fewer than {MIN_COMPARABLES_FOR_ESTIMATE} comparable IPOs. "
            "Not showing a point estimate. Treat the table below as examples, not a forecast."
        )
    else:
        summary = accuracy_summary([c.row for c in comps])
        adj_median = implied + summary.median_error
        adj_p25 = implied + summary.p25_error
        adj_p75 = implied + summary.p75_error
        m1, m2, m3 = st.columns(3)
        m1.metric("Implied (from GMP)", fmt_pct(implied))
        m2.metric("Reality-adjusted median", fmt_pct(adj_median))
        m3.metric("Reality-adjusted IQR", f"{fmt_pct(adj_p25)} to {fmt_pct(adj_p75)}")
        st.caption(
            f"Historically, GMP in this range has been off by a median of {fmt_pp(summary.median_error)} "
            f"and had the right direction {summary.hit_rate:.0%} of the time (n={summary.n_with_direction})."
        )

    st.divider()
    st.subheader("Closest comparable past IPOs")
    if not comps:
        st.info("No past IPOs matched the distance cutoff. Try Manual mode with broader inputs.")
        return
    comp_table = pd.DataFrame(
        [
            {
                "Name": c.row.name,
                "Segment": c.row.segment,
                "GMP implied %": round(c.implied_gain_pct, 1),
                "Subs (x)": round(c.total_subs_x, 1),
                "Listing open %": _comp_actual_pct(c.row, "open"),
                "Listing close %": _comp_actual_pct(c.row, "close"),
                "Error (pp, open)": _comp_error(c.row, c.implied_gain_pct),
                "Distance": round(c.distance, 2),
            }
            for c in comps
        ]
    )
    st.dataframe(comp_table, use_container_width=True, hide_index=True)
