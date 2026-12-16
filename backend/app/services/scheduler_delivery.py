"""Run rows are the transactional outbox. Redis delivery is at-least-once."""
import logging
from contextlib import contextmanager
from datetime import timedelta
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models.scheduled_task_run import ScheduledTaskRun as Run


logger = logging.getLogger(__name__)
LEASE = timedelta(minutes=5)
PUBLISHABLE = ("pending", "publishing", "published", "waiting")
MAX_PUBLICATIONS = 12


class LostClaim(RuntimeError):
    pass


def _change(db, criteria, **values):
    stmt = update(Run).where(*criteria).values(**values).execution_options(synchronize_session=False)
    return db.execute(stmt).rowcount == 1


def active(run_id, token, now):
    return (Run.id == run_id, Run.delivery_state == "running", Run.status == "running",
            Run.lease_token == token, Run.lease_until > now)


def claim(service, run_id, message_id):
    db, now = service.db, service._now()
    token = uuid4().hex
    criteria = [Run.id == run_id, Run.delivery_state.in_(PUBLISHABLE),
                Run.status.in_(("queued", "running")), Run.deadline_at > now]
    if message_id:
        # A poll uses a new message ID. Redelivery of an earlier poll cannot advance it.
        criteria += [Run.celery_task_id == message_id, Run.delivery_state != "waiting"]
    else:
        criteria += [Run.next_attempt_at <= now, Run.delivery_state.in_(("pending", "waiting"))]
    ok = _change(db, criteria, status="running", delivery_state="running", lease_token=token,
                 lease_until=now + LEASE, next_attempt_at=None, attempt_count=Run.attempt_count + 1,
                 started_at=func.coalesce(Run.started_at, now), error_message="")
    if not ok:
        db.rollback()
        return None
    db.expire_all()
    return token


def fence(service, run_id, token, **values):
    if not _change(service.db, active(run_id, token, service._now()), **values):
        service.db.rollback()
        raise LostClaim(f"Run {run_id} is no longer owned by this worker")


@contextmanager
def heartbeat(service, run_id, token):
    # Session and connection must not be shared with the HTTP/collector work.
    bind = service.db.get_bind()
    stop = Event()

    def renew():
        while not stop.wait(45):
            try:
                now = service._now()
                with Session(bind) as db:
                    if not _change(db, active(run_id, token, now), lease_until=now + LEASE):
                        return
                    db.commit()
            except Exception:
                logger.exception("Lease renewal failed for run %s", run_id)

    thread = Thread(target=renew, daemon=True, name=f"run-{run_id}-lease")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)


def _publish_one(service, publish, run_id):
    db, now = service.db, service._now()
    run = db.scalar(select(Run).where(
        Run.id == run_id, Run.delivery_state.in_(PUBLISHABLE), Run.next_attempt_at <= now,
        Run.status.in_(("queued", "running")),
    ).with_for_update(skip_locked=True).execution_options(populate_existing=True))
    if not run:
        db.rollback()
        return False
    if now >= run.deadline_at or run.publish_count >= MAX_PUBLICATIONS:
        from app.services.scheduler_reconcile import close_unfinished
        reason = "已超过冻结执行窗口" if now >= run.deadline_at else "投递或领取超出重试上限"
        close_unfinished(service, run, reason)
        db.commit()
        return False
    run.publish_count += 1
    attempt = run.publish_count
    # Same logical delivery across broker errors, including commit/ack uncertainty.
    run.celery_task_id = message_id = run.celery_task_id or uuid4().hex
    run.delivery_state = "publishing"
    run.next_attempt_at = min(run.deadline_at, now + timedelta(minutes=2))
    queue = run.queue_name
    deadline = run.deadline_at
    db.commit()
    try:
        publish(run_id, message_id, queue)
    except Exception as exc:
        logger.exception("Broker did not confirm scheduled run %s", run_id)
        state = "pending"
        delay = min(60 * 2 ** (attempt - 1), 1800)
        error = f"投递未确认，系统将重试 ({type(exc).__name__})"
    else:
        state = "published"
        delay = min(900 * attempt, 3600)
        error = ""
    # A fast worker may already have acquired or even finished the run.
    _change(db, [Run.id == run_id, Run.delivery_state == "publishing",
                 Run.celery_task_id == message_id, Run.publish_count == attempt],
            delivery_state=state, error_message=error,
            next_attempt_at=min(deadline, service._now() + timedelta(seconds=delay)))
    db.commit()
    return state == "published"


def publish_due(service, publish, *, only=None, limit=64):
    db = service.db
    query = select(Run.id).where(Run.delivery_state.in_(PUBLISHABLE),
                                 Run.next_attempt_at <= service._now())
    if only is not None:
        query = query.where(Run.id == only)
    ids = list(db.scalars(query.order_by(Run.next_attempt_at, Run.id).limit(limit)))
    db.commit()
    sent = []
    for run_id in ids:
        try:
            if _publish_one(service, publish, run_id):
                sent.append(run_id)
        except Exception:
            db.rollback()
            logger.exception("Outbox dispatch failed for run %s", run_id)
    return sent
