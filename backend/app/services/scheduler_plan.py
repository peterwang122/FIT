"""Persist exactly what was scheduled, independently of subsequent task edits."""
from copy import deepcopy
from datetime import datetime, time, timedelta
from hashlib import sha256
import json
from uuid import uuid4

from app.core.config import settings
from app.models.scheduled_task import ScheduledTask
from app.models.scheduled_task_run import ScheduledTaskRun
from app.models.user import User
from app.workers.queues import queue_for_task


def should_sync_wechat_notification(result: dict, task: ScheduledTask, owner: User | None) -> bool:
    return bool(
        result.get("status") == "success"
        and result.get("trigger_type") in {"schedule", "manual"}
        and task.task_type == "notification"
        and task.name == settings.wechat_miniapp_notification_task_name
        and owner is not None
        and owner.role == "root"
    )


def task_params(task):
    return {key: deepcopy(getattr(task, key)) for key in
            ("id", "owner_user_id", "task_type", "name", "schedule_time", "market_scope", "config_json")}


def version(task):
    params = {**task_params(task), "enabled": task.enabled}
    return sha256(json.dumps(params, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def scheduled_key(task_id, slot):
    return f"s:{task_id}:{slot.isoformat(timespec='seconds')}"


def manual_key(owner_id, task_id, request_id):
    if request_id is None:
        return "m:" + uuid4().hex
    if not request_id.strip() or len(request_id) > 128:
        raise ValueError("invalid Idempotency-Key")
    digest = sha256(request_id.encode()).hexdigest()
    return f"m:{owner_id}:{task_id}:{digest}"


def make_run(service, task, slot, trigger, key, *, status="queued", message=""):
    params = task_params(task)
    params["config_json"] = params["config_json"] or {}
    plan = {"task": params, "version": version(task)}
    deadline = datetime.combine(slot.date() + timedelta(days=1), time.min)
    target = None
    if status != "skipped":
        if task.task_type == "collection":
            collector = service._task_collector_key(task)
            params["config_json"]["collector_key"] = collector
            target = service._collection_target_trade_date_for_task(collector, task, slot)
            if trigger == "schedule":
                window = service._polling_window_for_task(task, include_internal=True)
                if window:
                    # Allow the final poll through the last minute of the window.
                    deadline = datetime.combine(slot.date(), window[1]) + timedelta(minutes=1)
        else:
            target = service._notification_basis_trade_date(task.market_scope, slot)
            if status == "queued":
                owner = service.db.get(User, task.owner_user_id)
                email = (owner.email if owner else None) or params["config_json"].get("target_email") or ""
                params["config_json"]["target_email"] = email.strip()
    now = service._now()
    return ScheduledTaskRun(
        scheduled_task_id=task.id, scheduled_for=slot, trigger_type=trigger, run_key=key,
        status=status, plan=plan, target_date=target, deadline_at=deadline,
        queue_name=queue_for_task(ScheduledTask(**params)) if status == "queued" else None,
        delivery_state="pending" if status == "queued" else ("review" if status == "review" else "finished"),
        next_attempt_at=now if status == "queued" else None, publish_count=0, attempt_count=0,
        summary=message, error_message="", finished_at=None if status == "queued" else now,
    )


def slot_day(service, task, slot):
    """None means no market session. Use the planned instant even when Beat is late."""
    if service._is_calendar_daily_task(task):
        return slot.date()
    if service._is_weekday_daily_task(task):
        return slot.date() if slot.weekday() < 5 else None
    scope = service._effective_task_market_scope(task)
    day = service.market_calendar.current_market_date(scope, slot)
    return day if service.market_calendar.is_trading_day(scope, day) else None
