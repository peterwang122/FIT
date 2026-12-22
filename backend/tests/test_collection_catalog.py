import json
from datetime import time

import pytest
from sqlalchemy.orm import Session

from app.models.scheduled_task import ScheduledTask
from app.models.user import User
from app.services.collection_catalog import collection_catalog, validate_collection_write
from app.services.task_service import COLLECTION_TASK_DEFINITIONS, TaskService


LEGACY = "csi_tech_concentration_daily"
ACTIVE = "a_share_turnover_concentration_daily"


def test_catalog_is_a_public_projection_and_new_workers_require_explicit_opt_in(monkeypatch):
    rows = collection_catalog()
    by_key = {row["collector_key"]: row for row in rows}
    assert len(rows) == len(by_key)
    assert by_key.keys() == COLLECTION_TASK_DEFINITIONS.keys()
    assert by_key[ACTIVE]["aliases"] == [LEGACY]
    assert {key for key, row in by_key.items() if not row["creatable"]} == {LEGACY}
    assert {key for key, row in by_key.items() if row["manual_emotions"]} == {"douyin_coze_emotion_daily"}
    assert all(item["group"] and item["description"] for item in rows)
    assert all(item["label"] == COLLECTION_TASK_DEFINITIONS[item["collector_key"]]["label"] for item in rows)

    monkeypatch.setitem(COLLECTION_TASK_DEFINITIONS, "unpublished", {
        **COLLECTION_TASK_DEFINITIONS["stock_daily"],
        "endpoint": "http://internal.example/private", "auth_header": "secret-token",
    })
    rows = collection_catalog()
    assert not next(item for item in rows if item["collector_key"] == "unpublished")["creatable"]
    public = json.dumps(rows)
    for private in ("endpoint", "/collect", "internal.example", "secret-token", "auth_header"):
        assert private not in public
    for invalid_key in (LEGACY, "unpublished", "unknown"):
        with pytest.raises(ValueError, match="unsupported collection collector_key"):
            validate_collection_write({"task_type": "collection", "collector_key": invalid_key})


def test_catalog_round_trips_with_real_task_target_and_schedule_rules():
    root = User(id=1, role="root")
    with Session() as db:  # No DB, Redis, or worker required for editor validation.
        service = TaskService(db)
        for row in collection_catalog():
            key = row["collector_key"]
            payload = dict(task_type="collection", collector_key=key, schedule_time="08:00")
            if row["requires_target"]:
                payload.update(target_code="000001", target_name="示例股票")
            if row["creatable"]:
                validate_collection_write(payload)
            scope, config = service._build_config(payload, root)
            assert config["collector_key"] == key
            assert scope == row["market_scope"]
            assert config["target_type"] == row["target_type"]
            assert config["target_code"] == (payload.get("target_code") or row["fixed_target_code"])
            assert config["target_name"] == (payload.get("target_name") or row["fixed_target_name"])
            assert config["stock_code"] == payload.get("target_code")
            task = ScheduledTask(task_type="collection", market_scope=scope, config_json=config, schedule_time="08:00")
            if service._is_manual_only_collection(key):
                expected = "manual"
            elif service._is_calendar_daily_task(task):
                expected = "calendar"
            elif service._is_weekday_daily_task(task):
                expected = "weekday"
            else:
                expected = "trading_day"
            assert row["schedule_kind"] == expected, key
            window = service._polling_window_for_task(task, include_internal=True)
            assert row["poll_inside_run"] == service._uses_internal_polling(task)
            if window is None:
                assert row["poll_end_time"] is row["poll_interval_minutes"] is None
            else:
                assert window == (time(8), time.fromisoformat(row["poll_end_time"]), row["poll_interval_minutes"])
                with pytest.raises(ValueError, match="执行时间必须早于"):
                    validate_collection_write({**payload, "schedule_time": row["poll_end_time"]})


def test_catalog_does_not_grant_edit_rights_or_change_notification_and_legacy_inference():
    validate_collection_write({"task_type": "notification", "collector_key": LEGACY})
    with Session() as db:
        service = TaskService(db)
        payload = {"task_type": "collection", "stock_code": "000001", "target_name": "示例股票"}
        validate_collection_write(payload)
        _, config = service._build_config(payload, User(id=1, role="root"))
        assert config["collector_key"] == "stock_hfq_single"
        with pytest.raises(PermissionError):
            service._build_config({**payload, "collector_key": "stock_hfq_single"}, User(id=2, role="user"))
