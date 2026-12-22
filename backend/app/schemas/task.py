from datetime import date, datetime

from pydantic import BaseModel, Field


class TaskCreatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    task_type: str = Field(min_length=1, max_length=32)
    market_scope: str = Field(default="cn_stock", min_length=1, max_length=32)
    schedule_time: str = Field(min_length=5, max_length=5)
    enabled: bool = True
    collector_key: str | None = Field(default=None, max_length=64)
    target_type: str | None = Field(default=None, max_length=32)
    target_code: str | None = Field(default=None, max_length=32)
    target_name: str | None = Field(default=None, max_length=128)
    stock_code: str | None = Field(default=None, max_length=32)
    strategy_ids: list[int] = Field(default_factory=list)


class TaskUpdatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    task_type: str = Field(min_length=1, max_length=32)
    market_scope: str = Field(default="cn_stock", min_length=1, max_length=32)
    schedule_time: str = Field(min_length=5, max_length=5)
    enabled: bool = True
    collector_key: str | None = Field(default=None, max_length=64)
    target_type: str | None = Field(default=None, max_length=32)
    target_code: str | None = Field(default=None, max_length=32)
    target_name: str | None = Field(default=None, max_length=128)
    stock_code: str | None = Field(default=None, max_length=32)
    strategy_ids: list[int] = Field(default_factory=list)


class TaskTogglePayload(BaseModel):
    enabled: bool


class DouyinEmotionValues(BaseModel):
    sz50_emotion: float = Field(ge=0, le=100)
    hs300_emotion: float = Field(ge=0, le=100)
    zz500_emotion: float = Field(ge=0, le=100)
    zz1000_emotion: float = Field(ge=0, le=100)


class ManualDouyinEmotionPayload(DouyinEmotionValues):
    emotion_date: date


class ScheduledTaskRunResponse(BaseModel):
    id: int
    scheduled_task_id: int
    trigger_type: str
    status: str
    celery_task_id: str | None = None
    scheduled_for: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    summary: str = ""
    error_message: str = ""
    created_at: datetime | None = None
    target_date: date | None = None
    queue_name: str | None = None
    delivery_state: str | None = None
    attempt_count: int | None = None
    next_attempt_at: datetime | None = None
    recovery_of_id: int | None = None
    mail_state: str | None = None
    wechat_state: str | None = None


class TaskDeliveryAnomaly(BaseModel):
    """创建满 15 分钟仍无投递编号的待执行记录，仅供排查。"""

    count: int = Field(ge=1)
    oldest_run_id: int
    oldest_queued_at: datetime


class ScheduledTaskResponse(BaseModel):
    id: int
    owner_user_id: int
    task_type: str
    market_scope: str
    collector_key: str | None = None
    collection_label: str | None = None
    manual_only: bool = False
    name: str
    enabled: bool
    schedule_time: str
    target_type: str | None = None
    target_code: str | None = None
    target_name: str | None = None
    stock_code: str | None = None
    stock_name: str | None = None
    strategy_ids: list[int] = Field(default_factory=list)
    strategy_names: list[str] = Field(default_factory=list)
    target_email: str | None = None
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_run_status: str = ""
    last_run_summary: str = ""
    last_error_message: str = ""
    delivery_anomaly: TaskDeliveryAnomaly | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RootVisibleStrategyResponse(BaseModel):
    id: int
    name: str
    notes: str = ""
    strategy_type: str
    target_code: str
    target_name: str
    start_date: date | None = None
    updated_at: datetime | None = None
    owner_user_id: int
    owner_username: str
    owner_nickname: str = ""
    owner_role: str


class ManualDouyinEmotionResult(BaseModel):
    emotion_date: date
    values: DouyinEmotionValues
    run: ScheduledTaskRunResponse
    summary: str
