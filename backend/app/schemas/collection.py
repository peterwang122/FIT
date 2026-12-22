from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from typing_extensions import NotRequired, TypedDict


class CollectionOption(BaseModel):
    collector_key: str
    aliases: list[str]
    label: str
    description: str
    group: str
    creatable: bool
    market_scope: Literal["cn_stock", "hk_index", "us_index"]
    target_type: Literal["stock", "index"] | None
    requires_target: bool
    fixed_target_code: str | None
    fixed_target_name: str | None
    schedule_kind: Literal["manual", "calendar", "weekday", "trading_day"]
    poll_end_time: str | None
    poll_interval_minutes: int | None
    poll_inside_run: bool
    manual_emotions: bool


class TaskSubmitResult(BaseModel):
    task_id: str
    status: Literal["submitted", "deduplicated"]


class TaskStatusResult(BaseModel):
    task_id: str
    state: str
    result: Any  # Celery also returns primitive values or serialized exceptions.
    traceback: str | None


class ForexCollectResult(TypedDict):
    __pydantic_config__ = ConfigDict(extra="allow")
    status: str
    requested_at: str
    message: NotRequired[str]
    symbol_code: NotRequired[str]
    symbol_name: NotRequired[str | None]
    refresh_mode: NotRequired[str]
    rows_fetched: NotRequired[int]
    upserted_rows: NotRequired[int]
    earliest_trade_date: NotRequired[str | None]
    latest_trade_date: NotRequired[str | None]
    upstream_response: NotRequired[dict[str, Any]]
