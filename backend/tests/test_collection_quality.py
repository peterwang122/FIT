from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from app.api.deps.auth import get_current_user
from app.api.routes_tasks import router
from app.db.quality_upgrade import legacy_failures, replay
from app.db.session import get_db
from app.models.collection_quality_check import CollectionQualityCheck as Check
from app.models.scheduled_task import ScheduledTask as Task
from app.models.scheduled_task_run import ScheduledTaskRun as Run
from app.models.user import User
from app.services import collection_quality as q
from app.services.scheduler_delivery import publish_due
from app.services.task_service import TaskService
from app.workers.celery_app import celery_app


DAY = date(2026, 12, 22)
NOW = datetime(2026, 12, 22, 16, 40)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(q.settings, "collection_quality_enabled", True)
    monkeypatch.setattr(q, "now_local", lambda: NOW)
    engine = create_engine(f"sqlite:///{tmp_path}/quality.db")
    for model in (Check, Run, Task, User):
        model.__table__.create(engine)
    with Session(engine) as s:
        s.execute(text("""CREATE TABLE cn_risk_free_rate_daily (
            trade_date DATE, data_source TEXT, tenor_code TEXT,
            rate_pct REAL, rate_decimal REAL, updated_at DATETIME)"""))
        s.commit()
        yield s
    engine.dispose()


def seed(db, day=DAY, codes=q.TENORS, source="chinamoney_shibor"):
    db.execute(text("INSERT INTO cn_risk_free_rate_daily VALUES (:day,:source,:code,0,0,:updated)"),
               [dict(day=day, code=c, source=source, updated=datetime.combine(day, NOW.time())) for c in codes])
    db.commit()


def observe(db, event="one", day=DAY, **params):
    return q.record(db, event_key=event, task_id=32, owner_user_id=1, task_name="利率",
                    day=day, key=q.SHIBOR, origin="run", **params)


def scheduled(db, key=q.SHIBOR):
    task = Task(id=32, owner_user_id=1, name="一次采集", task_type="collection",
                config_json={"collector_key": key}, schedule_time="16:40")
    db.add(task)
    db.add(User(id=1, role="root", username="u", email="u@example.invalid"))
    db.commit()
    return task


def make_run(db, key, **params):
    task = scheduled(db, key)
    run = Run(scheduled_task_id=task.id, status="success", scheduled_for=NOW, trigger_type="schedule",
              plan={"task": {"owner_user_id": 1, "name": "冻结名称", "task_type": "collection",
                             "config_json": {"collector_key": key}}}, **params)
    db.add(run)
    db.commit()
    return run


def test_old_eight_rows_cannot_hide_wrong_source_duplicate_or_placeholder(db):
    seed(db, codes=q.TENORS[:-1] + ("ON",))
    seed(db, source="other", codes=["1Y"])
    assert not legacy_failures(db, q.SHIBOR, DAY)
    item = observe(db)
    assert item.status == "incomplete"
    source = q.detail(db, 1, item.id).sources[0]
    assert (source.expected, source.actual) == (8, 7)
    assert source.gaps[0].contract == "1Y"
    assert source.available_at == NOW
    seed(db, codes=["1Y"])
    assert observe(db).id == item.id
    latest = q.detail(db, 1, item.id, recheck=True)
    assert latest.status == "complete" and latest.recheck_of_id == item.id
    original = q.detail(db, 1, item.id)
    assert original.resolved_by_id == original.sources[0].resolved_by_id == latest.id
    assert original.status == "incomplete" and original.gap_count == 1


def test_earlier_date_is_not_credit_and_other_dates_never_resolve(db):
    earlier = DAY - timedelta(days=1)
    seed(db, earlier)
    seed(db, DAY + timedelta(days=1))
    missing = observe(db)
    source = q.detail(db, 1, missing.id).sources[0]
    assert source.actual_date == earlier and source.actual == 0 and missing.status == "missing"
    observe(db, "prior", earlier)
    assert q.detail(db, 1, missing.id).resolved_by_id is None
    assert q.history(db, 1, target_date=DAY).items[0].sources is None


def test_reconciliation_catches_orphan_and_preserves_immutable_run(db):
    run = make_run(db, q.SHIBOR, target_date=DAY, finished_at=NOW)
    task = db.get(Task, run.scheduled_task_id)
    task.config_json = {"collector_key": "stock_daily"}
    db.commit()
    assert q.catch_up(db) == 1
    assert q.catch_up(db) == 0
    check = db.scalar(select(Check))
    assert check.task_name == "冻结名称" and check.run_id == run.id
    assert check.status == "missing" and run.status == "success"
    assert celery_app.conf.beat_schedule["review-collection-quality"]["options"]["queue"] == "fit-recovery"


def test_closed_and_inflight_runs_excluded(db):
    run = make_run(db, q.SHIBOR, target_date=None, finished_at=NOW)
    assert q.capture_run(db, run) is None
    run.finished_at, run.target_date = None, DAY
    db.commit()
    assert q.capture_run(db, run) is None
    assert q.catch_up(db) == 0
    replay(db, date(2026, 12, 19), date(2026, 12, 20), save=True)
    assert db.scalar(select(func.count(Check.id))) == 0


def test_late_roster_rechecked_once_and_partial_is_not_a_missing_contract(db, monkeypatch):
    run = make_run(db, q.OPTIONS, target_date=DAY, finished_at=NOW,
                   summary="{'recent_backfill': {'status': 'PARTIAL', 'failed_contracts': 17}}")
    initial = q.capture_run(db, run)
    assert initial.status == "unverified" and initial.upstream_partial
    assert initial.gap_count == 0
    assert q.catch_up(db) == 0
    monkeypatch.setattr(q, "now_local", lambda: NOW.replace(hour=22))
    assert q.catch_up(db) == 1 and q.catch_up(db) == 0
    latest = q.history(db, 1).items[0]
    assert latest.recheck_of_id == initial.id and latest.origin == "close"
    assert q.detail(db, 1, initial.id).resolved_by_id is None


def test_quality_failure_never_repeats_collection_and_sweep_can_retry(db, monkeypatch):
    scheduled(db)
    seed(db)
    svc = TaskService(db)
    monkeypatch.setattr(svc, "_now", lambda: NOW)
    called = []
    monkeypatch.setattr(svc, "_execute_collection_task", lambda *a, **kw: called.append(1) or "采集成功")
    broken = q.check_shibor
    monkeypatch.setattr(q, "check_shibor", lambda *a: 1 / 0)
    rid = svc.create_manual_run(32, 1, "unique")["id"]
    sent = []
    publish_due(svc, lambda *args: sent.append(args))
    result = svc.execute_run(rid, message_id=sent[0][1])
    assert result["status"] == "success" and called == [1]
    assert db.scalar(select(Check)) is None
    monkeypatch.setattr(q, "check_shibor", broken)
    assert q.catch_up(db) == 1 and called == [1]
    assert db.scalar(select(Check)).status == "complete"


def test_quality_routes_guard_ownership_avoid_loading_gaps_on_list_and_keep_history(db, monkeypatch):
    first = observe(db)
    second = observe(db, "two")
    app = FastAPI()
    app.include_router(router, prefix="/tasks")
    actor = SimpleNamespace(id=2, role="guest")
    app.dependency_overrides[get_current_user] = lambda: actor
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    path = f"/tasks/quality/{first.id}"
    assert client.get("/tasks/quality").status_code == 403
    assert len(client.get("/tasks/catalog").json()["data"]) == 47
    actor.role = "root"
    assert client.get(path).status_code == 404
    assert client.post(path + "/recheck").status_code == 404
    assert client.get("/tasks/quality").json()["data"]["items"] == []
    actor.id = 1
    head = client.get("/tasks/quality?limit=1").json()["data"]
    assert head["has_more"] and head["items"][0]["id"] == second.id
    assert head["items"][0]["sources"] is None
    assert client.get("/tasks/quality?limit=9999").status_code == 422
    assert client.get(f"/tasks/quality?before_id={second.id}").json()["data"]["items"][0]["id"] == first.id
    assert len(client.get(path).json()["data"]["sources"][0]["gaps"]) == 8
    seed(db)
    assert client.post(path + "/recheck").json()["data"]["status"] == "complete"
    monkeypatch.setattr(q.settings, "collection_quality_enabled", False)
    assert client.post(path + "/recheck").status_code == 400
    assert client.get(path).json()["data"]["status"] == "missing"
    assert q.catch_up(db) == 0


def test_readonly_alias_and_lost_privilege_prevent_mutations(db):
    task = scheduled(db, "csi_tech_concentration_daily")
    actor = SimpleNamespace(id=1, role="root")
    app = FastAPI()
    app.include_router(router, prefix="/tasks")
    app.dependency_overrides[get_current_user] = lambda: actor
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    data = {"name": "更名", "task_type": "collection", "collector_key": "stock_daily",
            "schedule_time": "16:01"}
    for expected in (400, 403):
        assert client.put("/tasks/32", json=data).status_code == expected
        assert client.post("/tasks/32/toggle", json={"enabled": False}).status_code == expected
        assert client.post("/tasks/32/run").status_code == expected
        assert client.delete("/tasks/32").status_code == expected
        assert db.scalar(select(Run)) is None
        task.config_json = {"collector_key": q.SHIBOR}
        db.commit()
        actor.role = "guest"


def test_keyless_legacy_inference_checks_polling_before_commit(db):
    user = User(id=1, role="root")
    with pytest.raises(ValueError, match="必须早于"):
        TaskService(db).create_task({"name": "抖音情绪", "task_type": "collection",
                                     "schedule_time": "21:00"}, user)
    assert db.scalar(select(Task)) is None


def test_nested_partial_warning_is_independent_of_execution_and_missing_rows(db, monkeypatch):
    scheduled(db, q.OPTIONS)
    svc = TaskService(db)
    monkeypatch.setattr(svc, "_now", lambda: NOW)
    monkeypatch.setattr(svc, "_validate_collection_result", lambda *a, **kw: "旧判定通过")
    monkeypatch.setattr("app.services.task_service.run_daily_collection_request", lambda **kw: {
        "status": "ok", "upstream_response": {"task_name": q.OPTIONS, "result": {
            "status": "SUCCESS", "target_date": DAY.isoformat(),
            "recent_backfill": {"failed_contracts": 17, "status": "PARTIAL"}}}})
    rid = svc.create_manual_run(32, 1, "nested")["id"]
    sent = []
    publish_due(svc, lambda *args: sent.append(args))
    result = svc.execute_run(rid, message_id=sent[0][1])
    assert result["status"] == "success"
    item = db.scalar(select(Check))
    assert item.upstream_partial and item.status == "unverified" and item.gap_count == 0
    assert item.run_status == "success" and item.target_date == DAY
