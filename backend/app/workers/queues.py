"""Shared routing and worker settings. Keep this import free of app startup and I/O."""

from typing import NamedTuple, Protocol


DEFAULT_QUEUE = "celery"
SCHEDULER_QUEUE = "fit-scheduler"
NOTIFICATIONS_QUEUE = "fit-notifications"
COLLECTIONS_QUEUE = "fit-collections"
LONG_QUEUE = "fit-long"
WINDOW_QUEUE = "fit-window"
RECOVERY_QUEUE = "fit-recovery"
WECHAT_QUEUE = "wechat-miniapp"

# Do not serialize the 19:00–21:00 polling window behind the 18:30 bulk import.
LONG_COLLECTORS = frozenset({
    "option_minute_daily",
    "exchange_option_daily",
    "stock_exchange_official_daily",
})


class TaskDefinition(Protocol):
    task_type: str
    config_json: dict | None


def queue_for_task(task: TaskDefinition) -> str:
    """Route the frozen task definition at publication time, before sending its run ID."""
    kind = str(task.task_type or "").strip().lower()
    if kind == "notification":
        return NOTIFICATIONS_QUEUE
    if kind == "collection":
        key = str((task.config_json or {}).get("collector_key") or "").strip().lower()
        if key == "douyin_coze_emotion_daily":
            return WINDOW_QUEUE
        return LONG_QUEUE if key in LONG_COLLECTORS else COLLECTIONS_QUEUE
    return DEFAULT_QUEUE


class Worker(NamedTuple):
    queue: str
    concurrency: int


WORKERS = {
    "worker": Worker(DEFAULT_QUEUE, 1),
    "scheduler_worker": Worker(SCHEDULER_QUEUE, 1),
    "notifications_worker": Worker(NOTIFICATIONS_QUEUE, 1),
    "collections_worker": Worker(COLLECTIONS_QUEUE, 2),
    "long_worker": Worker(LONG_QUEUE, 1),
    "window_worker": Worker(WINDOW_QUEUE, 1),
    "recovery_worker": Worker(RECOVERY_QUEUE, 1),
    "wechat_worker": Worker(WECHAT_QUEUE, 1),
}


def worker_command(python: str, name: str, *, windows: bool = False) -> list[str]:
    worker = WORKERS[name]
    return [
        python, "-m", "celery", "-A", "app.workers.celery_app", "worker",
        "--loglevel=info",
        f"--queues={worker.queue}",
        f"--hostname={worker.queue}@%h",
        f"--concurrency={1 if windows else worker.concurrency}",
        "--prefetch-multiplier=1",
    ]
