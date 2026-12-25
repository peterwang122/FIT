"""Durable local-day cursor, expired-claim reconciliation and bounded historical repair."""
import logging
from datetime import datetime, time, timedelta

from sqlalchemy import or_, select, update

from app.models.scheduled_task import ScheduledTask as Task
from app.models.scheduled_task_run import ScheduledTaskRun as Run
from app.workers.queues import LONG_QUEUE, RECOVERY_QUEUE, queue_for_task
from app.services.scheduler_plan import make_run, scheduled_key, slot_day, version

logger = logging.getLogger(__name__)
DAY = timedelta(days=1)


def offer_repair(run, now):
    from app.services.scheduled_backfill import can_backfill

    if (run.trigger_type in {"schedule", "missed"} and run.plan and run.target_date
            and run.plan["task"]["task_type"] == "collection"
            and can_backfill(run.plan["task"]["config_json"].get("collector_key") or "")):
        # One linked recovery, never overwrite the original failure or replay a notification.
        run.recover_at = now + timedelta(minutes=5)


def close_unfinished(service, run, reason):
    now = service._now()
    was_running = run.delivery_state == "running"
    unsafe = run.mail_state == "sending" or run.trigger_type != "schedule"
    run.status = "review" if unsafe or was_running else "missed"
    run.finished_at = now
    run.lease_until = run.lease_token = run.next_attempt_at = None
    run.delivery_state = "review"
    if run.mail_state == "sending":
        reason += "，邮件发送结果未知，禁止自动重发"
        run.mail_state = "review"
    if not unsafe:
        offer_repair(run, now)
    run.summary = run.error_message = reason + ("，待按原目标日复核" if run.recover_at else "，请人工核查")
    update_last(service.db, run, now)


def update_last(db, run, now):
    # Late completions of older or historical runs must not replace today's status.
    db.execute(update(Task).where(
        Task.id == run.scheduled_task_id,
        ~select(Run.id).where(
            Run.scheduled_task_id == Task.id,
            or_(Run.scheduled_for > run.scheduled_for,
                (Run.scheduled_for == run.scheduled_for) & (Run.id > run.id)),
        ).exists(),
    ).values(last_run_at=now, last_run_status=run.status, last_run_summary=run.summary,
             last_error_message=run.error_message).execution_options(synchronize_session=False))


def _audit_task(service, task, today):
    db = service.db
    digest = version(task)
    start = task.audit_from or today - DAY
    confirmed = task.audit_version == digest
    # No guessing past schedules. A new/changed plan can only produce review items.
    if task.created_at:
        start = max(start, task.created_at.date())
    stop = min(start + DAY * 7, today)
    if not service._can_schedule_task(task):
        stop = today
    elif start < stop:
        existing = set(db.scalars(select(Run.scheduled_for).where(
            Run.scheduled_task_id == task.id,
            Run.trigger_type.in_(("schedule", "missed")),
            Run.scheduled_for >= datetime.combine(start, time.min),
            Run.scheduled_for < datetime.combine(stop, time.min),
        )))
        for i in range((stop - start).days):
            slot = service._scheduled_for_today(task.schedule_time, datetime.combine(start + DAY * i, time.min))
            if slot in existing or (task.created_at and task.created_at > slot):
                continue
            if slot_day(service, task, slot) is None:
                continue
            message = ("跨日核对发现漏调度，未执行原任务" if confirmed
                       else "历史计划版本未确认，可能漏调度，仅供核查")
            missed = make_run(service, task, slot, "missed", scheduled_key(task.id, slot),
                              status="missed" if confirmed else "review", message=message)
            if confirmed:
                offer_repair(missed, service._now())
            db.add(missed)
            db.flush()
            update_last(db, missed, service._now())
    current = confirmed or stop == today
    if not confirmed and stop == today and service._can_schedule_task(task):
        # First seen after its slot (e.g. re-enabled after a polling window):
        # do not later infer that this version was already active at that time.
        now = service._now()
        if service._scheduled_for_today(task.schedule_time, now) < now:
            stop = today + DAY
    db.execute(update(Task).where(Task.id == task.id).values(
        audit_from=stop, audit_version=digest if current else None,
        updated_at=Task.updated_at,
    ).execution_options(synchronize_session=False))


def audit_days(service):
    db, today = service.db, service._now().date()
    # Check changes even for a toggle during the day. Only lock tasks that need updating.
    ids = [t.id for t in db.scalars(select(Task))
           if t.audit_from is None or t.audit_from < today or t.audit_version != version(t)]
    db.commit()
    for task_id in ids:
        try:
            task = db.scalar(select(Task).where(Task.id == task_id).with_for_update(skip_locked=True)
                             .execution_options(populate_existing=True))
            if task:
                _audit_task(service, task, today)
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("Cross-day check failed for task %s", task_id)


def _repair(service, run, now):
    db = service.db
    task = db.get(Task, run.scheduled_task_id)
    if (not task or not task.enabled or version(task) != run.plan["version"]
            or now - run.scheduled_for > DAY * 7):
        run.recover_at = None
        run.summary += "。计划变更、停用或超出七天，待人工复核。"
        return
    if db.scalar(select(Run.id).where(
        Run.scheduled_task_id == task.id,
        Run.delivery_state.is_not(None), Run.status.in_(("queued", "running")),
    ).limit(1)):
        run.recover_at = now + timedelta(minutes=5)
        return
    run.recover_at = None
    # A later success can pass weaker checks than the frozen day's repair probes.
    # execute_backfill verifies committed rows before making any upstream request.
    queue = LONG_QUEUE if queue_for_task(task) == LONG_QUEUE else RECOVERY_QUEUE
    db.add(Run(scheduled_task_id=task.id, trigger_type="recovery", recovery_of_id=run.id,
               run_key=f"r:{run.id}", scheduled_for=run.scheduled_for, target_date=run.target_date,
               plan=run.plan, queue_name=queue, status="queued", delivery_state="pending",
               next_attempt_at=now, publish_count=0, attempt_count=0, deadline_at=now + DAY,
               summary=f"复核原运行 #{run.id}，仅在缺失时补采", error_message=""))


def reconcile(service):
    db, now = service.db, service._now()
    for expired, condition in [
        (True, (Run.delivery_state == "running") & (Run.lease_until <= now)),
        (False, Run.recover_at <= now),
    ]:
        ids = list(db.scalars(select(Run.id).where(condition).order_by(Run.id).limit(32)))
        db.commit()
        for run_id in ids:
            try:
                row = db.scalar(select(Run).where(Run.id == run_id, condition)
                                .with_for_update(skip_locked=True).execution_options(populate_existing=True))
                if row:
                    if expired:
                        close_unfinished(service, row, "执行心跳中断")
                    else:
                        _repair(service, row, now)
                db.commit()
            except Exception:
                db.rollback()
                logger.exception("Reconciliation failed for run %s", run_id)
