from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel


class MacroEvidenceResponse(BaseModel):
    as_of_at: datetime
    timezone: Literal["Asia/Shanghai"]
    research_only: Literal[True]
    model_approved: Literal[False]
    macro_evidence: list[dict[str, Any]]
    derived_evidence: list[dict[str, Any]]
    archive_macro_evidence: list[dict[str, Any]]
    missing_macro: list[str]
    stale_macro: list[str]
    macro_complete: bool


class MacroDashboard(BaseModel):
    start_date: str
    end_date: str
    latest: dict[str, Any] | None
    points: list[dict[str, Any]]
    methodology: dict[str, str]


class BankLiquidityDashboard(BaseModel):
    start_date: str
    end_date: str
    latest: dict[str, Any] | None
    daily_points: list[dict[str, Any]]
    monthly_tool_points: list[dict[str, Any]]
    coverage: dict[str, str | None]
    methodology: dict[str, str]
