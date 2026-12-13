from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.api import routes_tasks
from app.models.scheduled_task import ScheduledTask
from app.models.scheduled_task_run import ScheduledTaskRun
from app.models.user import User
from app.services.task_service import TaskService


NOW = datetime(2026, 12, 13, 0, 5)


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(TaskService, "_now", lambda self: NOW)
    engine = create_engine("sqlite:///:memory:")
    ScheduledTask.__table__.create(engine)
    ScheduledTaskRun.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _task(task_id, owner=1, collector="stock_daily"):
    return ScheduledTask(
        id=task_id,
        owner_user_id=owner,
        task_type="collection",
        name=f"task-{task_id}",
        enabled=False,
        schedule_time="17:00",
        config_json={"collector_key": collector},
    )


def _run(run_id, task_id=1, minutes=30, **overrides):
    values = {
        "id": run_id,
        "scheduled_task_id": task_id,
        "status": "queued",
        "trigger_type": "schedule",
        "created_at": NOW - timedelta(minutes=minutes),
        "scheduled_for": NOW - timedelta(days=1),
    }
    return ScheduledTaskRun(**{**values, **overrides})


def test_delivery_anomaly_is_scoped_and_aggregated_in_one_read(db):
    db.add_all([
        _task(1), _task(2), _task(3, owner=2), _task(4),
        _run(1, minutes=15, trigger_type="manual"),
        _run(3, minutes=45, celery_task_id="  "),
        _run(4, minutes=45),
        _run(5, task_id=3),
        _run(6, task_id=4, minutes=15),
    ])
    db.commit()
    statements = []
    event.listen(db.get_bind(), "before_cursor_execute", lambda c, cur, sql, *args: statements.append(sql))

    owner = User(id=1)
    tasks = {task.id: task for task in routes_tasks.list_tasks(db, owner).data}
    assert set(tasks) == {1, 2, 4}
    assert len(statements) == 2  # Owned tasks and one batch lookup for all delivery warnings.
    assert all(sql.startswith("SELECT") for sql in statements)
    assert tasks[1].delivery_anomaly.model_dump(mode="json") == {
        "count": 3, "oldest_run_id": 3, "oldest_queued_at": "2026-12-12T23:20:00",
    }
    assert tasks[2].delivery_anomaly is None
    assert tasks[4].delivery_anomaly.count == 1
    assert routes_tasks.get_task(1, db, owner).data.delivery_anomaly == tasks[1].delivery_anomaly
    with pytest.raises(HTTPException) as exc:
        routes_tasks.get_task(3, db, owner)
    assert exc.value.status_code == 404
    assert routes_tasks.list_tasks(db, User(id=99)).data == []
    assert not db.new and not db.dirty and not db.deleted


def test_skip_recent_bound_active_and_non_dispatch_runs(db):
    db.add_all([
        _task(1),
        _run(1, created_at=NOW - timedelta(minutes=15) + timedelta(seconds=1)),
        _run(2, celery_task_id="bound"),
        _run(3, status="running"),
        _run(4, status="skipped"),
        _run(5, started_at=NOW),
        _run(6, finished_at=NOW),
        _run(7, scheduled_for=NOW + timedelta(hours=1)),
        _run(8, trigger_type="other"),
        _task(2, collector="douyin_coze_emotion_daily"),
        _run(9, task_id=2, trigger_type="manual"),
        _run(10, task_id=2, status="running", started_at=NOW - timedelta(minutes=29)),
        _run(11, task_id=2, minutes=15),
    ])
    db.commit()

    tasks = {task["id"]: task for task in TaskService(db).list_tasks(1)}
    assert tasks[1]["delivery_anomaly"] is None
    assert tasks[2]["delivery_anomaly"] == {
        "count": 1,
        "oldest_run_id": 11,
        "oldest_queued_at": NOW - timedelta(minutes=15),
    }
    db.get(ScheduledTaskRun, 11).celery_task_id = "late-binding"
    db.commit()
    assert TaskService(db).get_task(2, 1)["delivery_anomaly"] is None


@pytest.mark.parametrize("target", [
    {},
    {"target_code": "000001", "target_type": "stock"},
    {"target_code": "000001", "target_name": "美股 VIX", "target_type": "index"},
])
def test_unknown_stored_collector_is_visible_and_cannot_be_reinterpreted(db, target):
    unknown = _task(1, collector="Future_Key")
    unknown.config_json = {**unknown.config_json, **target}
    unknown.enabled = True
    unknown.schedule_time = "00:01"
    original = dict(unknown.config_json)
    db.add_all([unknown, _task(2)])
    db.commit()
    owner = User(id=1, role="root")
    tasks = {task.id: task for task in routes_tasks.list_tasks(db, owner).data}
    assert tasks[2].collector_key == "stock_daily"
    assert tasks[1] == routes_tasks.get_task(1, db, owner).data
    assert tasks[1].collector_key == "Future_Key"
    assert tasks[1].target_name == target.get("target_name")
    assert tasks[1].target_code == target.get("target_code")
    assert tasks[1].enabled and tasks[1].next_run_at is None
    service = TaskService(db)
    assert service.enqueue_due_task_runs() == []
    with pytest.raises(ValueError, match="collector_key"):
        service.create_manual_run(1, owner.id)
    with pytest.raises(ValueError, match="collector_key"):
        service.update_task(1, {"collector_key": "stock_daily", "name": "changed"}, owner)
    with pytest.raises(ValueError, match="collector_key"):
        service.toggle_task(1, False, owner)
    assert not db.dirty
    assert unknown.config_json == original and unknown.name == "task-1"
    assert db.query(ScheduledTaskRun).count() == 0


def test_legacy_inference_only_applies_when_collector_key_is_missing(db):
    service = TaskService(db)
    legacy = _task(1)
    legacy.config_json = {"stock_code": "000001", "target_name": "旧标的"}
    db.add(legacy)
    db.commit()
    assert service.get_task(1, 1)["collector_key"] == "stock_hfq_single"
    with pytest.raises(ValueError, match="collector_key"):
        service.create_task({
            "name": "股票日更", "task_type": "collection", "collector_key": "unknown",
            "stock_code": "000001", "schedule_time": "17:00",
        }, User(id=1, role="root"))
    assert db.query(ScheduledTask).count() == 1
