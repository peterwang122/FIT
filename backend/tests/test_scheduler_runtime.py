"""Real SQL sessions. Neither broker, mail, miniapp nor downstream collectors are contacted."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.scheduled_task import ScheduledTask as Task
from app.models.scheduled_task_run import ScheduledTaskRun as Run
from app.models.user import User
from app.services.scheduler_delivery import claim, fence, LostClaim, publish_due
from app.services.scheduler_reconcile import audit_days, reconcile
from app.services.task_service import TaskRunPollingPending, TaskService
from app.tasks import wechat_miniapp


START = datetime(2026, 12, 14, 17)


@pytest.fixture
def service(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/fit.db")
    for model in (Task, Run, User):
        model.__table__.create(engine)
    monkeypatch.setattr(TaskService, "_now", lambda self: START)
    with Session(engine, autoflush=False) as db:
        db.add(User(id=1, role="root", username="owner", email="root@example.invalid"))
        db.add(Task(id=1, owner_user_id=1, name="采集", task_type="collection", enabled=True,
                    schedule_time="17:00", created_at=START, market_scope="cn_stock",
                    config_json={"collector_key": "exchange_option_stats_daily"}))
        db.commit()
        yield TaskService(db)
    engine.dispose()


def advance(service, **kwargs):
    now = service._now() + timedelta(**kwargs)
    service._now = lambda: now


def published(service):
    messages = []
    publish_due(service, lambda *args: messages.append(args))
    return messages


def test_crash_before_publish_and_frozen_plan(service, monkeypatch):
    db = service.db
    [rid] = service.enqueue_due_task_runs()
    # The marker, schedule and pending work must be visible before accessing Redis.
    with Session(db.get_bind()) as other:
        assert other.get(Task, 1).last_scheduled_date == START.date()
        assert other.get(Run, rid).delivery_state == "pending"
        assert TaskService(other).enqueue_due_task_runs() == []
    task = db.get(Task, 1)
    task.schedule_time = "18:00"
    task.config_json = {"collector_key": "stock_exchange_official_daily"}
    db.commit()
    [(sent, mid, queue)] = published(service)
    assert sent == rid and queue == "fit-collections"
    assert not published(service)
    calls = []
    monkeypatch.setattr("app.services.task_service.run_daily_collection_request",
                        lambda **kw: calls.append(kw) or {"status": "ok"})
    monkeypatch.setattr(service, "_validate_collection_result",
                        lambda *args, **kw: str(kw["target_trade_date"]))
    service.execute_run(rid, message_id="wrong")
    assert not calls
    first = service.execute_run(rid, message_id=mid)
    assert first["status"] == "success" and first["attempt_count"] == 1
    assert calls[0]["collector_key"] == "exchange_option_stats_daily"
    assert calls[0]["payload"] == {"target_date": "2026-12-14"}
    assert service.execute_run(rid, message_id=mid)["status"] == "success"
    assert len(calls) == 1 and db.get(Task, 1).schedule_time == "18:00"


def test_idempotent_manual_retry_broker_and_lost_ack(service):
    db = service.db
    rid = service.create_manual_run(1, 1, "one")["id"]
    assert rid == service.create_manual_run(1, 1, "one")["id"]
    calls = []

    def unavailable(*args):
        calls.append(args)
        raise ConnectionError("Redis down")

    assert not publish_due(service, unavailable)
    assert db.get(Run, rid).delivery_state == "pending"
    assert not published(service)
    advance(service, minutes=2)
    assert published(service) == calls
    advance(service, minutes=31)
    assert published(service) == calls
    assert service.create_manual_run(1, 1, "two")["id"] != rid
    assert service.create_manual_run(1, 1)["id"] != service.create_manual_run(1, 1)["id"]


def test_early_worker_and_poll_generation(service, monkeypatch):
    [rid] = service.enqueue_due_task_runs()
    calls = []

    def collect(*args, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise TaskRunPollingPending("waiting", 60)
        return "verified"

    monkeypatch.setattr(service, "_execute_collection_task", collect)
    ids = []

    def fast_worker(run_id, mid, queue):
        ids.append(mid)
        service.execute_run(run_id, message_id=mid)

    assert publish_due(service, fast_worker) == [rid]
    run = service.db.get(Run, rid)
    assert run.delivery_state == "waiting" and run.status == "running"
    assert not published(service)
    service.execute_run(rid, message_id=ids[0])
    advance(service, minutes=1)
    [(_, mid, _)] = published(service)
    assert mid != ids[0]
    service.execute_run(rid, message_id=ids[0])
    assert len(calls) == 1
    assert service.execute_run(rid, message_id=mid)["attempt_count"] == 2
    assert run.status == "success" and len(calls) == 2


def test_concurrent_claim_and_stale_completion_cannot_overwrite(service):
    db = service.db
    [rid] = service.enqueue_due_task_runs()
    [(_, mid, _)] = published(service)
    token = claim(service, rid, mid)
    db.commit()
    with Session(db.get_bind()) as other:
        assert claim(TaskService(other), rid, mid) is None
    advance(service, minutes=6)
    reconcile(service)
    assert db.get(Run, rid).status == "review"
    with pytest.raises(LostClaim):
        fence(service, rid, token, status="success")
    assert db.get(Run, rid).status == "review"


def test_recovery_of_missed_slot_once_and_never_rewrites_day(service, monkeypatch):
    db = service.db
    audit_days(service)
    advance(service, days=2)
    audit_days(service)
    audit_days(service)
    missed = list(db.scalars(select(Run).order_by(Run.id)))
    assert [item.target_date for item in missed] == [START.date(), date(2026, 12, 15)]
    assert all(item.status == "missed" and item.recover_at for item in missed)
    advance(service, minutes=6)
    reconcile(service)
    reconcile(service)
    [(rid, mid, queue)] = published(service)
    assert queue == "fit-recovery"
    calls = []
    monkeypatch.setattr("app.services.scheduled_backfill.execute_backfill",
                        lambda svc, task, target: calls.append(target) or "verified")
    result = service.execute_run(rid, message_id=mid)
    assert result["status"] == "success" and result["recovery_of_id"] == missed[0].id
    assert calls == [START.date()] and missed[0].status == "missed"
    assert db.get(Task, 1).last_run_status == "missed"
    assert not published(service)


def test_changed_plan_or_uncertain_history_never_replays(service):
    db = service.db
    audit_days(service)
    advance(service, days=1)
    db.get(Task, 1).schedule_time = "17:30"
    db.commit()
    audit_days(service)
    row = db.scalar(select(Run))
    assert row.status == "review" and not row.recover_at
    advance(service, minutes=60)
    reconcile(service)
    assert not published(service)


def test_weekend_skip_and_no_legacy_replay(service):
    db = service.db
    advance(service, days=5)
    task = db.get(Task, 1)
    task.audit_from = service._now().date()
    db.add(Run(scheduled_task_id=1, status="running", trigger_type="schedule", scheduled_for=START))
    db.commit()
    assert service.enqueue_due_task_runs() == []
    reconcile(service)
    assert not published(service)
    assert sorted(db.scalars(select(Run.status))) == ["running", "skipped"]


@pytest.mark.parametrize("accepted", [True, False])
def test_notification_ambiguous_result_and_wechat_handoff(service, monkeypatch, accepted):
    db = service.db
    task = db.get(Task, 1)
    task.task_type = "notification"
    task.name = "notify"
    task.config_json = {"strategy_ids": [8]}
    monkeypatch.setattr("app.services.scheduler_plan.settings.wechat_miniapp_notification_task_name", task.name)
    db.commit()
    [rid] = service.enqueue_due_task_runs()
    [(_, mid, queue)] = published(service)
    assert queue == "fit-notifications"
    calls = []
    monkeypatch.setattr(service, "_build_notification_email", lambda *a: ("title", "body"))

    def send(*args):
        calls.append(args)
        if not accepted:
            raise TimeoutError("unknown delivery")

    monkeypatch.setattr(service, "_send_email", send)
    if not accepted:
        with pytest.raises(TimeoutError):
            service.execute_run(rid, message_id=mid)
    result = service.execute_run(rid, message_id=mid)
    assert len(calls) == 1
    assert result["mail_state"] == ("sent" if accepted else "review")
    out = []
    monkeypatch.setattr(wechat_miniapp.sync_wechat_miniapp_notification, "apply_async",
                        lambda **kw: out.append(kw))
    wechat_miniapp.dispatch_notifications(db, START)
    wechat_miniapp.dispatch_notifications(db, START)
    assert len(out) == int(accepted)
    if accepted:
        assert out[0]["args"] == (rid,)
        sent = []
        from types import SimpleNamespace
        fake = SimpleNamespace(db=db, sync_notification=lambda run_id: sent.append(run_id) or {"status": "success"})
        monkeypatch.setattr(wechat_miniapp, "_run_with_lock", lambda op: op(fake))
        wechat_miniapp.sync_wechat_miniapp_notification.run(rid)
        wechat_miniapp.sync_wechat_miniapp_notification.run(rid)
        assert sent == [rid] and db.get(Run, rid).wechat_state == "sent"


def test_reenabled_after_poll_window_is_not_a_missed_slot(service):
    db = service.db
    task = db.get(Task, 1)
    task.config_json = {"collector_key": "margin_trading_daily"}
    task.schedule_time = "09:20"
    task.created_at = START - timedelta(hours=9)
    task.enabled = False
    db.commit()
    service._now = lambda: START.replace(hour=9, minute=15)
    audit_days(service)
    advance(service, minutes=45)
    task.enabled = True
    db.commit()
    audit_days(service)
    advance(service, hours=15)
    audit_days(service)
    assert not list(db.scalars(select(Run)))


def test_final_minute_poll_and_source_pending_recheck(service, monkeypatch):
    db = service.db
    task = db.get(Task, 1)
    task.config_json = {"collector_key": "margin_trading_daily"}
    task.schedule_time = "09:20"
    task.created_at = START - timedelta(hours=9)
    db.commit()
    service._now = lambda: START.replace(hour=9, minute=34, second=5)
    [rid] = service.enqueue_due_task_runs()
    [(_, mid, _)] = published(service)
    monkeypatch.setattr("app.services.task_service.run_daily_collection_request", lambda **kw: {
        "status": "ok", "upstream_response": {"result": {"status": "SOURCE_NOT_READY"}},
    })
    first = service.execute_run(rid, message_id=mid)
    assert first["next_attempt_at"] == START.replace(hour=9, minute=35)
    advance(service, seconds=55)
    [(_, next_mid, _)] = published(service)
    result = service.execute_run(rid, message_id=next_mid)
    assert result["status"] == "skipped" and db.get(Run, rid).recover_at
    advance(service, minutes=5)
    reconcile(service)
    assert db.scalar(select(Run).where(Run.recovery_of_id == rid)).target_date == date(2026, 12, 11)


def test_no_notification_dependency_removal_while_pending(service, monkeypatch):
    task = service.db.get(Task, 1)
    task.task_type = "notification"
    service.db.commit()
    [rid] = service.enqueue_due_task_runs()
    monkeypatch.setattr(service.notification_service, "remove_notification_task_requirements",
                        lambda *args: pytest.fail("in-flight work must retain dependencies"))
    with pytest.raises(ValueError):
        service.delete_task(1, 1)
    run = service.db.get(Run, rid)
    run.status, run.delivery_state, run.wechat_state = "success", "finished", "pending"
    service.db.commit()
    with pytest.raises(ValueError):
        service.delete_task(1, 1)


def test_duplicate_beat_insert_loses_on_unique_key(service, monkeypatch):
    [rid] = service.enqueue_due_task_runs()
    # Simulate a second Beat which had observed no slot before the first committed.
    monkeypatch.setattr(service, "_scheduled_run_exists", lambda *_: False)
    assert not service.enqueue_due_task_runs()
    assert list(service.db.scalars(select(Run.id))) == [rid]


def test_cross_day_no_stale_execution_and_recovery_is_bounded(service):
    [rid] = service.enqueue_due_task_runs()
    advance(service, days=1)
    assert not published(service)
    assert service.db.get(Run, rid).status == "missed"
    advance(service, minutes=6)
    reconcile(service)
    [(child, mid, _)] = published(service)
    assert claim(service, child, mid)
    service.db.commit()
    advance(service, minutes=6)
    reconcile(service)
    row = service.db.get(Run, child)
    assert row.status == "review" and not row.recover_at
    assert service.db.get(Run, rid).status == "missed"


def test_abandoned_exchange_run_gets_one_long_repair(service):
    db = service.db
    db.get(Task, 1).config_json = {"collector_key": "stock_exchange_official_daily"}
    db.commit()
    [rid] = service.enqueue_due_task_runs()
    [(_, mid, queue)] = published(service)
    assert queue == "fit-long"
    assert claim(service, rid, mid)
    db.commit()
    advance(service, minutes=6)
    reconcile(service)
    advance(service, minutes=6)
    reconcile(service)
    reconcile(service)
    [(repair, _, queue)] = published(service)
    original = db.get(Run, rid)
    child = db.get(Run, repair)
    assert original.status == "review" and child.recovery_of_id == original.id
    assert child.target_date == original.target_date == START.date()
    assert queue == "fit-long" and not published(service)
