import logging

from app.db.session import SessionLocal
from app.services.task_service import TaskService
from app.services.scheduler_delivery import publish_due
from app.services.scheduler_reconcile import audit_days, reconcile
from app.workers.celery_app import celery_app


logger = logging.getLogger(__name__)


def publish_run(run_id, message_id, queue):
    execute_scheduled_task_run.apply_async(args=(run_id,), task_id=message_id, queue=queue, retry=False)


@celery_app.task(name="tasks.dispatch_due_scheduled_tasks")
def dispatch_due_scheduled_tasks():
    from app.tasks.wechat_miniapp import dispatch_notifications

    with SessionLocal() as db:
        service = TaskService(db)
        # A bad calendar, collector or downstream channel must not strand committed work.
        for action in (service.enqueue_due_task_runs, lambda: reconcile(service)):
            try:
                action()
            except Exception:
                db.rollback()
                logger.exception("Scheduled task planning/reconciliation failed")
        ids = publish_due(service, publish_run)
        dispatch_notifications(db, service._now())
        audit_days(service)
        return {"queued_count": len(ids), "run_ids": ids}


@celery_app.task(bind=True, name="tasks.execute_scheduled_task_run")
def execute_scheduled_task_run(self, run_id: int):
    with SessionLocal() as db:
        return TaskService(db).execute_run(run_id, message_id=self.request.id)


@celery_app.task(name="tasks.audit_collection_quality", ignore_result=True)
def audit_collection_quality():
    from app.services.collection_quality import catch_up

    with SessionLocal() as db:
        catch_up(db)
