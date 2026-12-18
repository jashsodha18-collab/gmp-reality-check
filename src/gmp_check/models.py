from __future__ import annotations

from datetime import UTC, date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Meta(Base):
    """Key/value facts about the database itself, e.g. which data mode it holds."""

    __tablename__ = "meta"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(String, nullable=False)


class IPO(Base):
    __tablename__ = "ipos"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    ticker: Mapped[str | None] = mapped_column(String)
    segment: Mapped[str] = mapped_column(String, nullable=False)
    exchange: Mapped[str] = mapped_column(String, nullable=False)
    price_exchange: Mapped[str | None] = mapped_column(String)
    # Nullable: a real IPO whose official issue price can't be read stays in the
    # cohort as missing rather than being dropped.
    issue_price: Mapped[float | None] = mapped_column(Float)
    issue_price_low: Mapped[float | None] = mapped_column(Float)
    issue_price_high: Mapped[float | None] = mapped_column(Float)
    issue_size_cr: Mapped[float | None] = mapped_column(Float)
    open_date: Mapped[date | None] = mapped_column(Date)
    close_date: Mapped[date | None] = mapped_column(Date)
    listing_date: Mapped[date | None] = mapped_column(Date)
    issue_source: Mapped[str | None] = mapped_column(String)
    issue_source_url: Mapped[str | None] = mapped_column(String)
    # Real data only: ok | zero | missing | after_cutoff_only | conflict.
    gmp_status: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC)
    )

    gmp_snapshots: Mapped[list["GMPSnapshot"]] = relationship(
        back_populates="ipo", cascade="all, delete-orphan"
    )
    subscription: Mapped["Subscription | None"] = relationship(
        back_populates="ipo", uselist=False, cascade="all, delete-orphan"
    )
    listing: Mapped["Listing | None"] = relationship(
        back_populates="ipo", uselist=False, cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint("segment IN ('Mainboard', 'SME')", name="ck_ipos_segment"),
        UniqueConstraint("name", "listing_date", name="uix_ipos_name_listing"),
    )


class GMPSnapshot(Base):
    __tablename__ = "gmp_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id"), nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # "datetime": captured_at is exact. "date": only the day is known (time is 00:00).
    captured_precision: Mapped[str] = mapped_column(
        String, nullable=False, default="datetime"
    )
    gmp_rupees: Mapped[float] = mapped_column(Float, nullable=False)
    gmp_low: Mapped[float | None] = mapped_column(Float)
    gmp_high: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str] = mapped_column(String, nullable=False)
    source_url: Mapped[str | None] = mapped_column(String)
    raw_html_path: Mapped[str | None] = mapped_column(String)

    ipo: Mapped[IPO] = relationship(back_populates="gmp_snapshots")

    __table_args__ = (
        CheckConstraint(
            "captured_precision IN ('date', 'datetime')", name="ck_gmp_precision"
        ),
        UniqueConstraint(
            "ipo_id", "captured_at", "source", name="uix_gmp_ipo_captured_source"
        ),
    )


class Subscription(Base):
    __tablename__ = "subscription"

    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id"), primary_key=True)
    qib_x: Mapped[float | None] = mapped_column(Float)
    nii_x: Mapped[float | None] = mapped_column(Float)
    retail_x: Mapped[float | None] = mapped_column(Float)
    total_x: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime)

    ipo: Mapped[IPO] = relationship(back_populates="subscription")


class Listing(Base):
    __tablename__ = "listings"

    ipo_id: Mapped[int] = mapped_column(ForeignKey("ipos.id"), primary_key=True)
    listing_open: Mapped[float] = mapped_column(Float, nullable=False)
    listing_close: Mapped[float | None] = mapped_column(Float)
    listing_high: Mapped[float | None] = mapped_column(Float)
    listing_low: Mapped[float | None] = mapped_column(Float)
    source: Mapped[str | None] = mapped_column(String)
    source_url: Mapped[str | None] = mapped_column(String)
    captured_at: Mapped[datetime | None] = mapped_column(DateTime)

    ipo: Mapped[IPO] = relationship(back_populates="listing")
