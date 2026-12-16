from datetime import datetime, timedelta
import logging
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from app.models.scheduled_task_run import ScheduledTaskRun as Run

from app.core.redis_client import redis_client, release_lock
from app.db.session import SessionLocal
from app.services.wechat_miniapp_sync_service import WechatMiniappSyncService
from app.workers.celery_app import celery_app


logger = logging.getLogger(__name__)
LOCK_KEY = "system:lock:wechat-miniapp-sync"
LOCK_TTL_SECONDS = 9 * 60


def _run_with_lock(operation):
    owner_token = str(uuid4())
    lock_acquired = redis_client.set(
        LOCK_KEY,
        owner_token,
        nx=True,
        ex=LOCK_TTL_SECONDS,
    )
    if not lock_acquired:
        return {"status": "deduplicated"}

    try:
        with SessionLocal() as db:
            return operation(WechatMiniappSyncService(db))
    finally:
        release_lock(redis_client, LOCK_KEY, owner_token)


@celery_app.task(name="tasks.sync_wechat_miniapp")
def sync_wechat_miniapp():
    # Scheduled/manual dashboard refreshes must never upload a notification
    # event. Only the post-email task below is allowed to do that.
    return _run_with_lock(lambda service: service.sync(full=False, include_notification=False))


@celery_app.task(name="tasks.sync_wechat_miniapp_data")
def sync_wechat_miniapp_data():
    return _run_with_lock(lambda service: service.sync(full=False, include_notification=False))


@celery_app.task(name="tasks.process_wechat_manual_notification_sync", expires=55)
def process_wechat_manual_notification_sync():
    return _run_with_lock(lambda service: service.process_manual_notification_sync())


def dispatch_notifications(db, now):
    """Durable, per-run handoff. Only retry before the outbound call."""
    db.execute(update(Run).where(Run.wechat_state == "sending", Run.wechat_due_at <= now)
               .values(wechat_state="review", wechat_due_at=None))
    ids = list(db.scalars(select(Run.id).where(
        Run.wechat_state == "pending", Run.wechat_due_at <= now, Run.wechat_attempts < 6,
    ).order_by(Run.wechat_due_at).limit(20)))
    db.commit()
    for run_id in ids:
        won = db.execute(update(Run).where(
            Run.id == run_id, Run.wechat_state == "pending", Run.wechat_due_at <= now,
        ).values(wechat_due_at=now + timedelta(minutes=2),
                 wechat_attempts=Run.wechat_attempts + 1)).rowcount
        db.commit()
        if won:
            try:
                sync_wechat_miniapp_notification.apply_async(args=(run_id,), queue="wechat-miniapp", retry=False)
            except Exception:
                logger.exception("Could not publish WeChat run %s", run_id)
    db.execute(update(Run).where(Run.wechat_state == "pending", Run.wechat_attempts >= 6,
                                 Run.wechat_due_at <= now)
               .values(wechat_state="review", wechat_due_at=None))
    db.commit()


@celery_app.task(name="tasks.sync_wechat_miniapp_notification")
def sync_wechat_miniapp_notification(run_id: int):
    def send(service):
        db = service.db
        now = datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
        won = db.execute(update(Run).where(
            Run.id == run_id, Run.wechat_state == "pending", Run.mail_state == "sent",
        ).values(wechat_state="sending", wechat_due_at=now + timedelta(minutes=10))).rowcount
        db.commit()
        if not won:
            return {"status": "duplicate"}
        state = "review"
        try:
            result = service.sync_notification(run_id=run_id)
            if result["status"] == "success":
                state = "sent"
            elif result["status"] == "disabled":
                state = "disabled"
            return result
        finally:
            db.rollback()
            db.execute(update(Run).where(Run.id == run_id, Run.wechat_state == "sending")
                       .values(wechat_state=state, wechat_due_at=None))
            db.commit()

    return _run_with_lock(send)
