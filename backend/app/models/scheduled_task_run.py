from sqlalchemy import BigInteger, Date, DateTime, Index, Integer, JSON, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ScheduledTaskRun(Base):
    __tablename__ = "scheduled_task_runs"
    __table_args__ = (
        Index("uq_fit_run_key", "run_key", unique=True),
        Index("ix_fit_dispatch", "delivery_state", "next_attempt_at"),
        Index("ix_fit_task_slot", "scheduled_task_id", "scheduled_for"),
        Index("ix_fit_recovery_due", "recover_at"),
        Index("ix_fit_wechat_due", "wechat_due_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    scheduled_task_id: Mapped[int] = mapped_column(BigInteger, index=True)
    trigger_type: Mapped[str] = mapped_column(String(32), index=True)
    status: Mapped[str] = mapped_column(String(32), index=True, default="queued")
    celery_task_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scheduled_for: Mapped[DateTime] = mapped_column(DateTime)
    started_at: Mapped[DateTime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[DateTime | None] = mapped_column(DateTime, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[DateTime] = mapped_column(DateTime, server_default=func.now())

    # NULL keeps pre-upgrade history and synchronous form submissions out of dispatch.
    run_key: Mapped[str | None] = mapped_column(String(128))
    plan: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    target_date: Mapped[Date | None] = mapped_column(Date)
    deadline_at: Mapped[DateTime | None] = mapped_column(DateTime)
    queue_name: Mapped[str | None] = mapped_column(String(64))
    delivery_state: Mapped[str | None] = mapped_column(String(20))
    next_attempt_at: Mapped[DateTime | None] = mapped_column(DateTime)
    publish_count: Mapped[int | None] = mapped_column(Integer)
    attempt_count: Mapped[int | None] = mapped_column(Integer)
    lease_token: Mapped[str | None] = mapped_column(String(32))
    lease_until: Mapped[DateTime | None] = mapped_column(DateTime)
    recovery_of_id: Mapped[int | None] = mapped_column(BigInteger)
    recover_at: Mapped[DateTime | None] = mapped_column(DateTime)
    mail_state: Mapped[str | None] = mapped_column(String(20))
    wechat_state: Mapped[str | None] = mapped_column(String(20))
    wechat_due_at: Mapped[DateTime | None] = mapped_column(DateTime)
    wechat_attempts: Mapped[int | None] = mapped_column(Integer)
