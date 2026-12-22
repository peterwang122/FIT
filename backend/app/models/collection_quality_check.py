"""Append-only evidence. No cascade from editable tasks or their runs."""
from datetime import date, datetime

from sqlalchemy import BigInteger, Boolean, Date, DateTime, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class CollectionQualityCheck(Base):
    __tablename__ = "collection_quality_checks"
    __table_args__ = (
        Index("ix_fit_quality_history", "owner_user_id", "target_date", "id"),
        Index("ix_fit_quality_dataset", "task_id", "collector_key", "target_date", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    event_key: Mapped[str] = mapped_column(String(128), unique=True)
    owner_user_id: Mapped[int] = mapped_column(BigInteger, index=True)
    task_id: Mapped[int] = mapped_column(BigInteger)
    task_name: Mapped[str] = mapped_column(String(128))
    collector_key: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    run_status: Mapped[str | None] = mapped_column(String(32))
    recovery_of_id: Mapped[int | None] = mapped_column(BigInteger)
    recheck_of_id: Mapped[int | None] = mapped_column(BigInteger)
    target_date: Mapped[date] = mapped_column(Date)
    checked_at: Mapped[datetime] = mapped_column(DateTime)
    origin: Mapped[str] = mapped_column(String(16))
    rule_version: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16))
    upstream_partial: Mapped[bool] = mapped_column(Boolean)
    # Lightweight index for history / resolution queries. Contract gaps load on demand.
    source_states: Mapped[dict] = mapped_column(JSON)
    gap_count: Mapped[int] = mapped_column(Integer)
    sources: Mapped[list] = mapped_column(JSON, deferred=True)
