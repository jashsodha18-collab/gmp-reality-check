"""Shared Streamlit helpers: data loading, formatting, the reality-adjusted section."""
from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd
import streamlit as st

from ..analysis import (
    MIN_COMPARABLES_FOR_ESTIMATE,
    BacktestResult,
    IPORow,
    actual_gain_pct,
    backtest,
    describe_bias,
    find_comparables,
    implied_gain_pct,
    issue_size_bucket,
    reality_adjusted,
    select_reference_snapshot,
    subscription_bucket,
    subscription_is_partial,
)
from ..clock import now_ist
from ..db import Mode, default_db_path, open_mode
from ..models import IPO

DISCLAIMER = (
    "**Educational / analytical tool. Not investment advice.** "
    "GMP (grey market premium) is an unofficial, unregulated price that can change within hours."
)
MODE_LABELS = {"real": "Real data", "demo": "Demo (synthetic)"}


def disclaimer() -> None:
    st.caption(DISCLAIMER)


def _real_db_exists() -> bool:
    return default_db_path("real").exists()


def choose_mode() -> Mode:
    """Sidebar switch shared by every page. Defaults to Real when it holds any IPO.

    The choice is mirrored in the URL (?data=real|demo) so a reload or a shared link
    keeps showing the same data rather than silently switching.
    """
    if "data_mode" not in st.session_state:
        from_url = st.query_params.get("data")
        has_real = not load_dataframe("real").empty
        st.session_state.data_mode = (
            from_url if from_url in MODE_LABELS else "real" if has_real else "demo"
        )
    choice = st.sidebar.radio(
        "Data",
        ["real", "demo"],
        index=["real", "demo"].index(st.session_state.data_mode),
        format_func=MODE_LABELS.get,
        help="Real and Demo data live in separate databases and are never mixed.",
    )
    st.session_state.data_mode = choice
    st.query_params["data"] = choice
    return choice


def mode_banner(mode: Mode, df: pd.DataFrame) -> None:
    """Say which data is on screen. Stops the page when Real mode has nothing imported."""
    if mode == "demo":
        st.warning(
            "**Demo mode: synthetic data only.** Every company and number here is "
            "generated and does not reflect any real IPO. Switch to Real data in "
            "the sidebar for imported records."
        )
        return
    if df.empty:
        st.info(
            "**Real data: nothing imported yet.** Real records come from NSE files "
            "you download by hand and GMP observations you record; see "
            "`docs/REAL_DATA.md`. Switch to Demo in the sidebar to explore the app."
        )
        st.stop()
    secondary = int(df["listing_source"].fillna("").str.startswith("secondary:").sum())
    opens = (
        f" {secondary} listing-day opens come from IPO GMP Today's republication of "
        "NSE's open, used only where no NSE file is held and after it matched NSE's "
        "files on every overlap."
        if secondary
        else ""
    )
    st.info(
        f"**Real data: {len(df)} IPOs.** Issue terms and listing-day opens from NSE "
        f"official files.{opens} GMP from attributed observations, including IPO GMP "
        "Today's CC BY 4.0 feed (data: [gmptoday.in](https://gmptoday.in)). Local "
        "research copy, not for redistribution."
    )


def page_header(title: str, subtitle: str | None = None) -> None:
    st.title(title)
    if subtitle:
        st.markdown(
            f"<p style='color:#8B95A9;margin-top:-0.5rem'>{subtitle}</p>",
            unsafe_allow_html=True,
        )
    disclaimer()


# --------------------------------------------------------------- formatting


def na_to_none(value: Any) -> Any:
    return None if pd.isna(value) else value


def _missing(value: Any) -> bool:
    return value is None or pd.isna(value)


def fmt_pct(value: float | None, digits: int = 1) -> str:
    return "N/A" if _missing(value) else f"{value:+.{digits}f}%"


def fmt_pp(value: float | None, digits: int = 1) -> str:
    return "N/A" if _missing(value) else f"{value:+.{digits}f} pp"


def fmt_abs_pp(value: float | None, digits: int = 1) -> str:
    return "N/A" if _missing(value) else f"{value:.{digits}f} pp"


def fmt_share(value: float | None) -> str:
    return "N/A" if _missing(value) else f"{value:.0%}"


def fmt_ci(ci: tuple[float, float] | None) -> str:
    return "N/A" if ci is None else f"{ci[0]:.0%} to {ci[1]:.0%}"


def fmt_rupees(value: float | None) -> str:
    return "N/A" if _missing(value) else f"₹{value:,.2f}"


def fmt_hours_since(dt: Any) -> str:
    """Age of a stored (naive IST) timestamp."""
    if _missing(dt):
        return "N/A"
    if isinstance(dt, pd.Timestamp):
        dt = dt.to_pydatetime()
    hours = int((now_ist() - dt).total_seconds() // 3600)
    if hours < 1:
        return "less than an hour ago"
    if hours == 1:
        return "1 hour ago"
    if hours < 48:
        return f"{hours} hours ago"
    return f"{hours // 24} days ago"


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


# --------------------------------------------------------------------- data


def _db_stamp(mode: Mode) -> int:
    path = default_db_path(mode)
    return path.stat().st_mtime_ns if path.exists() else 0


@st.cache_resource
def _session_factory(mode: Mode, stamp: int):
    """One factory per database file version, so a rebuilt Real database is picked up."""
    factory = open_mode(mode)
    if mode == "demo":
        # Only the Demo database is ever seeded, e.g. on first boot on Streamlit Cloud.
        from ..seed import seed_db

        with factory() as session:
            if session.query(IPO).count() == 0:
                seed_db(session)
    return factory


def load_dataframe(mode: Mode) -> pd.DataFrame:
    if mode == "real" and not _real_db_exists():
        return pd.DataFrame()
    return _load_dataframe(mode, _db_stamp(mode))


@st.cache_data(ttl=60, show_spinner=False)
def _load_dataframe(mode: Mode, stamp: int) -> pd.DataFrame:
    """One row per IPO with its reference (pre-listing) GMP, subscription and listing."""
    SF = _session_factory(mode, stamp)
    records = []
    with SF() as session:
        for ipo in session.query(IPO).all():
            snap = None
            if ipo.gmp_status != "conflict":
                snap = select_reference_snapshot(ipo.gmp_snapshots, ipo.listing_date)
            subs = ipo.subscription
            listing = ipo.listing
            subs_captured = subs.captured_at if subs else None
            records.append(
                {
                    "id": ipo.id,
                    "name": ipo.name,
                    "ticker": ipo.ticker,
                    "gmp_status": ipo.gmp_status,
                    "segment": ipo.segment,
                    "exchange": ipo.exchange,
                    "issue_price": ipo.issue_price,
                    "issue_size_cr": ipo.issue_size_cr,
                    "open_date": ipo.open_date,
                    "close_date": ipo.close_date,
                    "listing_date": ipo.listing_date,
                    "gmp_rupees": snap.gmp_rupees if snap else None,
                    "gmp_captured_at": snap.captured_at if snap else None,
                    "gmp_precision": snap.captured_precision if snap else None,
                    "gmp_source": snap.source if snap else None,
                    "gmp_source_url": snap.source_url if snap else None,
                    "total_subs_x": subs.total_x if subs else None,
                    "qib_x": subs.qib_x if subs else None,
                    "nii_x": subs.nii_x if subs else None,
                    "retail_x": subs.retail_x if subs else None,
                    "subs_partial": subscription_is_partial(subs_captured, ipo.close_date),
                    "listing_open": listing.listing_open if listing else None,
                    "listing_close": listing.listing_close if listing else None,
                    "listing_source": listing.source if listing else None,
                }
            )
    df = pd.DataFrame(records)
    if df.empty:
        return df
    df["implied_gain_pct"] = df.apply(
        lambda r: implied_gain_pct(na_to_none(r["gmp_rupees"]), na_to_none(r["issue_price"])),
        axis=1,
    )
    df["actual_open_pct"] = df.apply(
        lambda r: actual_gain_pct(na_to_none(r["listing_open"]), na_to_none(r["issue_price"])),
        axis=1,
    )
    df["actual_close_pct"] = df.apply(
        lambda r: actual_gain_pct(na_to_none(r["listing_close"]), na_to_none(r["issue_price"])),
        axis=1,
    )
    for col in ("implied_gain_pct", "actual_open_pct", "actual_close_pct"):
        df[col] = pd.to_numeric(df[col])
    df["error_open_pts"] = df["actual_open_pct"] - df["implied_gain_pct"]
    df["error_close_pts"] = df["actual_close_pct"] - df["implied_gain_pct"]
    df["subs_bucket"] = df["total_subs_x"].apply(lambda x: subscription_bucket(na_to_none(x)))
    df["size_bucket"] = df["issue_size_cr"].apply(lambda x: issue_size_bucket(na_to_none(x)))
    return df


def dataframe_to_rows(df: pd.DataFrame) -> list[IPORow]:
    return [
        IPORow(
            id=int(r["id"]),
            name=r["name"],
            segment=r["segment"],
            issue_price=na_to_none(r["issue_price"]),
            issue_size_cr=na_to_none(r["issue_size_cr"]),
            gmp_rupees=na_to_none(r["gmp_rupees"]),
            total_subs_x=na_to_none(r["total_subs_x"]),
            listing_open=na_to_none(r["listing_open"]),
            listing_close=na_to_none(r["listing_close"]),
            listing_date=na_to_none(r["listing_date"]),
        )
        for _, r in df.iterrows()
    ]


@st.cache_data(ttl=300, show_spinner="Running the walk-forward backtest…")
def run_backtest(df: pd.DataFrame, use: str) -> BacktestResult:
    return backtest(dataframe_to_rows(df), use=use)


# ---------------------------------------------------- reality-adjusted view


def render_reality_section(
    implied: float,
    total_subs_x: float | None,
    segment: str,
    universe_df: pd.DataFrame,
    listed_before: date | None = None,
) -> None:
    """Reality-adjusted estimate plus the comparables table.

    ``universe_df`` must not contain the target IPO itself. ``listed_before`` limits
    comparables to IPOs whose outcome was known by then.
    """
    comps = find_comparables(
        implied,
        total_subs_x,
        dataframe_to_rows(universe_df),
        same_segment=segment,
        listed_before=listed_before,
    )
    plural = "" if len(comps) == 1 else "s"
    basis = (
        "GMP % and total subscription"
        if total_subs_x is not None
        else "GMP % only, because subscription is unknown"
    )

    st.subheader("Reality-adjusted estimate")
    st.markdown(f"**Based on {len(comps)} similar past {segment} IPO{plural}**, matched on {basis}.")

    est = reality_adjusted(implied, comps)
    if est is None:
        st.warning(
            f"Small sample: {len(comps)} comparable IPO{plural}, fewer than "
            f"{MIN_COMPARABLES_FOR_ESTIMATE}. No reality-adjusted range is shown. "
            "Treat the table below as examples, not a forecast."
        )
    else:
        s = est.summary
        m1, m2 = st.columns(2)
        m1.metric("Implied by GMP", fmt_pct(implied))
        m2.metric(
            "Reality-adjusted median",
            fmt_pct(est.median),
            delta=f"{est.median - implied:+.1f} pp vs GMP",
            delta_color="off",
        )
        # A range is too long for a metric tile, which truncates it on narrow screens.
        st.markdown(f"**Middle 50% of comparables:** {fmt_pct(est.p25)} to {fmt_pct(est.p75)}")
        st.caption(
            f"Among these {s.n_with_data} IPOs: {describe_bias(s.median_error)} "
            f"GMP pointed the right direction {fmt_share(s.hit_rate)} of the time "
            f"(95% CI {fmt_ci(s.hit_rate_ci)}). Measured at listing-day open."
        )

    st.divider()
    st.subheader("Closest comparable past IPOs")
    if not comps:
        st.info("No past IPOs fell within the matching distance.")
        return
    table = pd.DataFrame(
        [
            {
                "Name": c.row.name,
                "Listed": c.row.listing_date,
                "Implied %": round(c.implied_gain_pct, 1),
                "Subs (x)": c.row.total_subs_x,
                "Open %": _round(actual_gain_pct(c.row.listing_open, c.row.issue_price)),
                "Close %": _round(actual_gain_pct(c.row.listing_close, c.row.issue_price)),
                "Error at open (pp)": round(
                    actual_gain_pct(c.row.listing_open, c.row.issue_price) - c.implied_gain_pct,
                    1,
                ),
                "Distance": round(c.distance, 2),
            }
            for c in comps
        ]
    )
    st.dataframe(table, width="stretch", hide_index=True)
