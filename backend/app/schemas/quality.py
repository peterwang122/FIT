from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel

QualityStatus = Literal["complete", "incomplete", "missing", "unverified"]


class QualityGap(BaseModel):
    contract: str
    missing: int | None
    ranges: list[str]
    reason: str


class QualitySource(BaseModel):
    key: str
    label: str
    kind: Literal["raw", "vix", "daily"]
    status: QualityStatus
    actual_date: date | None
    available_at: datetime | None = None
    updated_at: datetime | None = None
    expected: int | None
    actual: int
    expected_contracts: int | None
    complete_contracts: int | None
    gaps: list[QualityGap]
    note: str
    resolved_by_id: int | None = None


class QualityCheck(BaseModel):
    id: int
    task_id: int
    task_name: str
    collector_key: str
    run_id: int | None
    run_status: str | None
    recovery_of_id: int | None
    recheck_of_id: int | None
    target_date: date
    checked_at: datetime
    origin: Literal["run", "recovery", "recheck", "replay", "close"]
    rule_version: str
    status: QualityStatus
    upstream_partial: bool
    source_count: int
    complete_sources: int
    gap_count: int
    resolved_by_id: int | None
    sources: list[QualitySource] | None = None


class QualityHistory(BaseModel):
    items: list[QualityCheck]
    has_more: bool
