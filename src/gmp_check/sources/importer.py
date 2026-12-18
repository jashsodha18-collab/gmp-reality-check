"""Apply a source's FetchResult to the database idempotently.

Rules:
    - IPOs are matched by (name, listing_date). Missing IPO is INSERTed; existing
      IPO is UPDATEd field-by-field, never nulling existing values.
    - GMP snapshots are matched by (ipo_id, captured_at, source). Duplicates are
      skipped silently (history is preserved; to correct a snapshot, delete first).
    - Subscription and Listing are 1:1 with IPO. INSERT if missing; UPDATE
      field-by-field otherwise, never nulling existing values.
    - Records whose IPO cannot be located are counted as ``skipped_orphans``.
    - A Real database refuses any record tagged as synthetic, before writing anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import ModeMismatchError, db_mode, is_synthetic_source
from ..models import GMPSnapshot, IPO, Listing, Subscription
from .base import FetchResult


@dataclass
class ImportStats:
    ipos_added: int = 0
    ipos_updated: int = 0
    gmp_snapshots_added: int = 0
    gmp_snapshots_skipped: int = 0
    subs_added: int = 0
    subs_updated: int = 0
    listings_added: int = 0
    listings_updated: int = 0
    skipped_orphans: int = 0

    def as_dict(self) -> dict[str, int]:
        return self.__dict__.copy()


def _find_ipo(session: Session, name: str, listing_date: date | None) -> IPO | None:
    return session.execute(
        select(IPO).where(IPO.name == name, IPO.listing_date == listing_date)
    ).scalar_one_or_none()


def _update_nonnull(target, source_obj, field_names) -> bool:
    changed = False
    for field_name in field_names:
        new_val = getattr(source_obj, field_name)
        if new_val is not None and getattr(target, field_name) != new_val:
            setattr(target, field_name, new_val)
            changed = True
    return changed


_IPO_UPDATABLE = (
    "segment",
    "exchange",
    "issue_price",
    "issue_price_low",
    "issue_price_high",
    "issue_size_cr",
    "open_date",
    "close_date",
    "ticker",
    "price_exchange",
    "issue_source",
    "issue_source_url",
    "gmp_status",
)
_SUBS_UPDATABLE = ("total_x", "qib_x", "nii_x", "retail_x")
_LISTING_UPDATABLE = (
    "listing_open",
    "listing_close",
    "listing_high",
    "listing_low",
    "source_url",
)


def _refuse_synthetic(session: Session, result: FetchResult) -> None:
    if db_mode(session) != "real":
        return
    tagged = [
        rec.source
        for rec in (*result.gmp_snapshots, *result.subscriptions, *result.listings)
        if is_synthetic_source(rec.source)
    ] + [rec.issue_source for rec in result.ipos if is_synthetic_source(rec.issue_source)]
    if tagged:
        raise ModeMismatchError(
            f"refusing {len(tagged)} synthetic record(s) (e.g. {tagged[0]!r}) "
            "in the Real database"
        )


def apply_fetch(session: Session, result: FetchResult) -> ImportStats:
    _refuse_synthetic(session, result)
    stats = ImportStats()

    for rec in result.ipos:
        existing = _find_ipo(session, rec.name, rec.listing_date)
        if existing is None:
            session.add(
                IPO(
                    name=rec.name,
                    segment=rec.segment,
                    exchange=rec.exchange,
                    issue_price=rec.issue_price,
                    issue_price_low=rec.issue_price_low,
                    issue_price_high=rec.issue_price_high,
                    issue_size_cr=rec.issue_size_cr,
                    open_date=rec.open_date,
                    close_date=rec.close_date,
                    listing_date=rec.listing_date,
                    ticker=rec.ticker,
                    price_exchange=rec.price_exchange,
                    issue_source=rec.issue_source,
                    issue_source_url=rec.issue_source_url,
                    gmp_status=rec.gmp_status,
                )
            )
            stats.ipos_added += 1
        else:
            if _update_nonnull(existing, rec, _IPO_UPDATABLE):
                stats.ipos_updated += 1
    session.flush()

    for rec in result.gmp_snapshots:
        ipo = _find_ipo(session, rec.ipo_name, rec.listing_date)
        if ipo is None:
            stats.skipped_orphans += 1
            continue
        existing = session.execute(
            select(GMPSnapshot).where(
                GMPSnapshot.ipo_id == ipo.id,
                GMPSnapshot.captured_at == rec.captured_at,
                GMPSnapshot.source == rec.source,
            )
        ).scalar_one_or_none()
        if existing is not None:
            stats.gmp_snapshots_skipped += 1
            continue
        session.add(
            GMPSnapshot(
                ipo_id=ipo.id,
                captured_at=rec.captured_at,
                captured_precision=rec.captured_precision,
                gmp_rupees=rec.gmp_rupees,
                gmp_low=rec.gmp_low,
                gmp_high=rec.gmp_high,
                source=rec.source,
                source_url=rec.source_url,
                raw_html_path=rec.raw_html_path,
            )
        )
        stats.gmp_snapshots_added += 1

    for rec in result.subscriptions:
        ipo = _find_ipo(session, rec.ipo_name, rec.listing_date)
        if ipo is None:
            stats.skipped_orphans += 1
            continue
        existing = session.execute(
            select(Subscription).where(Subscription.ipo_id == ipo.id)
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                Subscription(
                    ipo_id=ipo.id,
                    total_x=rec.total_x,
                    qib_x=rec.qib_x,
                    nii_x=rec.nii_x,
                    retail_x=rec.retail_x,
                    source=rec.source,
                    captured_at=rec.captured_at,
                )
            )
            stats.subs_added += 1
        else:
            changed = _update_nonnull(existing, rec, _SUBS_UPDATABLE)
            if rec.source and existing.source != rec.source:
                existing.source = rec.source
                changed = True
            if rec.captured_at and existing.captured_at != rec.captured_at:
                existing.captured_at = rec.captured_at
                changed = True
            if changed:
                stats.subs_updated += 1

    for rec in result.listings:
        ipo = _find_ipo(session, rec.ipo_name, rec.listing_date)
        if ipo is None:
            stats.skipped_orphans += 1
            continue
        existing = session.execute(
            select(Listing).where(Listing.ipo_id == ipo.id)
        ).scalar_one_or_none()
        if existing is None:
            session.add(
                Listing(
                    ipo_id=ipo.id,
                    listing_open=rec.listing_open,
                    listing_close=rec.listing_close,
                    listing_high=rec.listing_high,
                    listing_low=rec.listing_low,
                    source=rec.source,
                    source_url=rec.source_url,
                    captured_at=rec.captured_at,
                )
            )
            stats.listings_added += 1
        else:
            changed = _update_nonnull(existing, rec, _LISTING_UPDATABLE)
            if rec.source and existing.source != rec.source:
                existing.source = rec.source
                changed = True
            if rec.captured_at and existing.captured_at != rec.captured_at:
                existing.captured_at = rec.captured_at
                changed = True
            if changed:
                stats.listings_updated += 1

    session.commit()
    return stats
