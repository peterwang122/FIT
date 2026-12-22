"""Exercise scheduled recovery against SQLite with a fake collector lock and HTTP client."""
from datetime import datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models.scheduled_task import ScheduledTask as Task
from app.models.scheduled_task_run import ScheduledTaskRun as Run
from app.models.user import User
from app.services.scheduler_reconcile import reconcile
from app.services.task_service import TaskService
from app.tasks import collector


START = datetime(2026, 12, 14, 17)
DAY = START.date().isoformat()
KEY = "exchange_option_stats_daily"


@pytest.fixture
def service(monkeypatch):
    engine = create_engine("sqlite://")
    for table in (User, Task, Run):
        table.__table__.create(engine)
    monkeypatch.setattr(TaskService, "_now", lambda self: START)
    monkeypatch.setattr(collector, "redis_client", MagicMock())
    collector.redis_client.set.return_value = False
    monkeypatch.setattr(collector.httpx, "Client", MagicMock())
    with Session(engine, autoflush=False) as db:
        db.add(User(id=1, role="root", username="owner", email="root@example.invalid"))
        db.add(Task(id=1, owner_user_id=1, name="采集", task_type="collection", enabled=True,
                    schedule_time="17:00", created_at=START, market_scope="cn_stock",
                    config_json={"collector_key": KEY}))
        db.connection().exec_driver_sql(
            "CREATE TABLE option_exchange_daily_stats "
            "(trade_date, exchange, underlying_code, total_volume, open_interest)"
        )
        db.commit()
        yield TaskService(db)
    engine.dispose()


def write_stats(db, *, complete):
    rows = [(DAY, "SSE", code, 10, 20) for code in ("510050", "510300", "510500", "588000", "588080")]
    rows += [(DAY, "SZSE", code, 10, 20) for code in ("159901", "159915", "159919", "159922")]
    if not complete:
        rows[-1] = (*rows[-1][:-1], None)
    db.connection().exec_driver_sql("INSERT INTO option_exchange_daily_stats VALUES (?, ?, ?, ?, ?)", rows)
    db.commit()


def advance_to_check(service):
    now = service._now() + timedelta(minutes=5)
    service._now = lambda: now
    reconcile(service)


def test_busy_schedule_waits_for_original_writer_and_rechecks_without_post(service):
    db = service.db
    [rid] = service.enqueue_due_task_runs()
    assert service.execute_run(rid)["status"] == "skipped"
    assert db.get(Run, rid).recover_at == START + timedelta(minutes=5)
    advance_to_check(service)
    repair = db.scalars(select(Run).where(Run.recovery_of_id == rid)).one()
    assert service.execute_run(repair.id)["status"] == "running"
    assert repair.delivery_state == "waiting"
    write_stats(db, complete=True)
    advance_to_check(service)
    assert service.execute_run(repair.id)["status"] == "success"
    assert db.get(Run, rid).status == "skipped"
    assert collector.redis_client.set.call_count == 2
    collector.httpx.Client.assert_not_called()


@pytest.mark.parametrize("manual", [True, False])
def test_busy_manual_or_unsupported_schedule_never_replays(service, manual):
    db = service.db
    if manual:
        rid = service.create_manual_run(1, 1)["id"]
    else:
        db.get(Task, 1).config_json = {"collector_key": "option_minute_daily"}
        db.commit()
        [rid] = service.enqueue_due_task_runs()
    assert service.execute_run(rid)["status"] == "skipped"
    assert db.get(Run, rid).recover_at is None
    collector.httpx.Client.assert_not_called()


@pytest.mark.parametrize("complete", [True, False])
def test_later_success_does_not_replace_strict_frozen_day_check(service, complete):
    db = service.db
    [rid] = service.enqueue_due_task_runs()
    collector.redis_client.set.return_value = True
    post = collector.httpx.Client.return_value.__enter__.return_value.post
    post.return_value.is_error = False
    post.return_value.json.return_value = {
        "status": "SUCCESS", "task_name": KEY, "result": {"status": "SUCCESS", "target_date": DAY},
    }
    with pytest.raises(RuntimeError, match="入库校验失败"):
        service.execute_run(rid)
    manual = service.create_manual_run(1, 1)["id"]
    advance_to_check(service)
    assert db.get(Run, rid).recover_at == START + timedelta(minutes=10)
    write_stats(db, complete=complete)
    # A successful ordinary run only requires five SSE and four SZSE rows.
    assert service.execute_run(manual)["status"] == "success"
    post.reset_mock()
    advance_to_check(service)
    repair = db.scalars(select(Run).where(Run.recovery_of_id == rid)).one()

    def fill_missing(*args, **kwargs):
        with db.get_bind().begin() as conn:
            conn.exec_driver_sql("UPDATE option_exchange_daily_stats SET open_interest = 20 "
                                 "WHERE open_interest IS NULL")
        return post.return_value

    post.side_effect = fill_missing
    assert service.execute_run(repair.id)["status"] == "success"
    assert db.get(Run, rid).status == "failed"
    if complete:
        post.assert_not_called()
    else:
        post.assert_called_once_with("/collect-exchange-option-stats-daily", json={"target_date": DAY})
