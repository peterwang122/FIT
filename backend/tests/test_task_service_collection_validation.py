from datetime import date, datetime, timedelta

import pytest

from app.models.scheduled_task import ScheduledTask
from app.models.scheduled_task_run import ScheduledTaskRun
import app.services.task_service as task_service_module
from app.services.task_service import TaskRunPollingPending, TaskService


class _FakeExecuteResult:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _FakeSession:
    def __init__(self, *, tasks=None, runs=None, execute_rows=None):
        self.tasks = list(tasks or [])
        self.runs = list(runs or [])
        self.execute_rows = list(execute_rows or [])
        self.executed = []

    def get(self, model, identity):
        if model is ScheduledTask:
            for item in self.tasks:
                if item.id == identity:
                    return item
        if model is ScheduledTaskRun:
            for item in self.runs:
                if item.id == identity:
                    return item
        return None

    def add(self, instance):
        if isinstance(instance, ScheduledTask):
            for index, item in enumerate(self.tasks):
                if item.id == instance.id:
                    self.tasks[index] = instance
                    return
            self.tasks.append(instance)
            return
        if isinstance(instance, ScheduledTaskRun):
            for index, item in enumerate(self.runs):
                if item.id == instance.id:
                    self.runs[index] = instance
                    return
            self.runs.append(instance)

    def commit(self):
        return None

    def refresh(self, _instance):
        return None

    def execute(self, statement, params=None):
        self.executed.append((str(statement), dict(params or {})))
        row = self.execute_rows.pop(0) if self.execute_rows else {"target_count": 0, "latest_date": None}
        return _FakeExecuteResult(row)


class _FixedMarketCalendar:
    def __init__(self, market_date, *, trading=True, previous_date=None):
        self.market_date = market_date
        self.trading = trading
        self.previous_date = previous_date or (market_date - timedelta(days=1))

    def normalize_market_scope(self, market_scope):
        return str(market_scope or "cn_stock")

    def current_market_date(self, _market_scope, _reference_dt):
        return self.market_date

    def is_trading_day(self, _market_scope, _target_date):
        return self.trading

    def previous_trading_day(self, _market_scope, _target_date):
        return self.previous_date


def _make_collection_task(collector_key, *, task_id=1, market_scope="cn_stock"):
    return ScheduledTask(
        id=task_id,
        owner_user_id=1,
        task_type="collection",
        market_scope=market_scope,
        name=f"{collector_key}-task",
        enabled=True,
        schedule_time="09:00",
        config_json={"collector_key": collector_key},
        last_run_status="",
        last_run_summary="",
        last_error_message="",
    )


def _make_run(task_id=1):
    return ScheduledTaskRun(
        id=1,
        scheduled_task_id=task_id,
        trigger_type="schedule",
        status="queued",
        scheduled_for=datetime(2026, 4, 30, 17, 0),
        summary="",
        error_message="",
    )


@pytest.mark.parametrize("protected", [False, True])
def test_douyin_partial_finishes_with_saved_values_and_missing_items(monkeypatch, protected):
    task = _make_collection_task("douyin_coze_emotion_daily")
    task.schedule_time = "19:00"
    run = _make_run(task.id)
    rows = [
        {"emotion_value": 9 if protected else 10, "data_source": "manual_task_center" if protected else "douyin_local_asr", "source_file": "douyin:123"},
        {"emotion_value": 13, "data_source": "douyin_local_asr", "source_file": "douyin:123"},
    ]
    service = TaskService(_FakeSession(tasks=[task], runs=[run], execute_rows=rows))
    service._now = lambda: datetime(2026, 4, 30, 20, 0)
    cleared = []
    monkeypatch.setattr(service.stock_service, "clear_index_emotions_cache", lambda: cleared.append("emotion"))
    monkeypatch.setattr(service.quant_service, "clear_index_dashboard_cache", lambda market: cleared.append(market))
    monkeypatch.setattr(task_service_module, "run_daily_collection_request", lambda **_: {
        "upstream_response": {"result": {"status": "PARTIAL", "target_date": "2026-04-30", "video_id": "123", "values": {"zz500_emotion": 10, "zz1000_emotion": 13}}}
    })
    result = service.execute_run(run.id)
    assert result["status"] == task.last_run_status == "partial"
    assert run.finished_at is not None and not run.error_message
    assert "2/4项" in run.summary and "中证1000=13" in run.summary
    assert "上证50、沪深300" in run.summary and "本轮已结束" in run.summary
    assert cleared == ["emotion", "cn"]
    if protected:
        assert "中证500=9" in run.summary and "保留已有人工/Excel数据：中证500" in run.summary


@pytest.mark.parametrize("row", [None, {"emotion_value": 10, "data_source": "douyin_local_asr", "source_file": "douyin:999"}, {"emotion_value": 11, "data_source": "douyin_local_asr", "source_file": "douyin:123"}])
def test_douyin_partial_rejects_unpersisted_or_mismatched_results(monkeypatch, row):
    task = _make_collection_task("douyin_coze_emotion_daily")
    run = _make_run(task.id)
    service = TaskService(_FakeSession(tasks=[task], runs=[run], execute_rows=[row]))
    monkeypatch.setattr(task_service_module, "run_daily_collection_request", lambda **_: {
        "upstream_response": {"result": {"status": "PARTIAL", "target_date": "2026-04-30", "video_id": "123", "values": {"zz500_emotion": 10}}}
    })
    with pytest.raises(RuntimeError, match="抖音部分结果"):
        service.execute_run(run.id)
    assert run.status == "failed"


def test_douyin_note_partial_validates_fresh_snapshot_and_preserves_missing_reason():
    class SnapshotSession(_FakeSession):
        refreshed = False

        def in_transaction(self):
            return not self.refreshed

        def rollback(self):
            self.refreshed = True

        def execute(self, statement, params=None):
            if not self.refreshed:
                return _FakeExecuteResult(None)
            return super().execute(statement, params)

    db = SnapshotSession(execute_rows=[
        {"emotion_value": 34, "data_source": "douyin_coze", "source_file": "douyin:123"},
        {"emotion_value": 5, "data_source": "douyin_coze", "source_file": "douyin:123"},
        {"emotion_value": 10, "data_source": "douyin_coze", "source_file": "douyin:123"},
    ])
    summary = TaskService(db)._douyin_partial_summary({
        "target_date": "2026-10-13", "video_id": "123",
        "values": {"sz50_emotion": 34, "zz500_emotion": 5, "zz1000_emotion": 10},
        "missing_reason": "图文 OCR 未识别到可核验数值",
    }, date(2026, 10, 13))
    assert db.refreshed
    assert "3/4项" in summary and "上证50=34" in summary
    assert "图文 OCR 未识别到可核验数值：沪深300" in summary
    assert len(db.executed) == 3


def test_collection_validation_fails_when_target_trade_date_is_missing():
    service = TaskService(
        _FakeSession(execute_rows=[{"target_count": 0, "latest_date": date(2026, 4, 29)}])
    )
    service.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))

    with pytest.raises(RuntimeError) as exc_info:
        service._validate_collection_result(
            "index_qvix_daily",
            "QVIX 日更",
            {"upstream_response": {"result": 5}},
            datetime(2026, 4, 30, 17, 0),
        )

    message = str(exc_info.value)
    assert "目标交易日 2026-04-30 数据未完整入库" in message
    assert "当前最新2026-04-29" in message
    assert "上游返回：5" in message


def test_execute_run_marks_failed_when_upstream_success_has_no_target_rows(monkeypatch):
    task = _make_collection_task("index_qvix_daily")
    run = _make_run(task.id)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[{"target_count": 0, "latest_date": date(2026, 4, 29)}],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {"task_name": "index_qvix_daily", "result": 5},
        },
    )

    with pytest.raises(RuntimeError):
        service.execute_run(run.id)

    assert run.status == "failed"
    assert task.last_run_status == "failed"
    assert "目标交易日 2026-04-30 数据未完整入库" in run.error_message


def test_douyin_no_update_marks_run_skipped(monkeypatch):
    task = _make_collection_task("douyin_coze_emotion_daily")
    task.schedule_time = "19:00"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 6, 28, 21, 0)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service._now = lambda: datetime(2026, 6, 28, 21, 0)

    requests = []

    def fake_run_daily_collection_request(**kwargs):
        requests.append(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "douyin_coze_emotion_daily",
                "result": {
                    "status": "NO_UPDATE",
                    "target_date": "2026-06-28",
                    "latest_video_date": "2026-06-27",
                    "minimum_publish_time": "15:00",
                },
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert result["status"] == "skipped"
    assert task.last_run_status == "skipped"
    assert "截至 21:00 仍未发现 15:00 后发布的新作品" in result["summary"]
    assert "今日轮询已结束" in result["summary"]
    assert requests[0]["payload"] == {
        "target_date": "2026-06-28",
        "keep_browser_open": False,
        "browser_close_at": "2026-06-28T21:00:00",
    }


def test_douyin_no_update_before_deadline_reports_next_check(monkeypatch):
    task = _make_collection_task("douyin_coze_emotion_daily")
    task.schedule_time = "19:00"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 6, 28, 20, 15)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service._now = lambda: datetime(2026, 6, 28, 20, 15, 20)

    requests = []

    def fake_run_daily_collection_request(**kwargs):
        requests.append(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "douyin_coze_emotion_daily",
                "result": {
                    "status": "NO_UPDATE",
                    "target_date": "2026-06-28",
                    "latest_video_date": "2026-06-27",
                    "minimum_publish_time": "15:00",
                },
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        fake_run_daily_collection_request,
    )

    with pytest.raises(TaskRunPollingPending, match="20:16"):
        service.execute_run(run.id)

    assert run.status == "running"
    assert "同一条运行记录" in run.summary
    assert requests[0]["payload"] == {
        "target_date": "2026-06-28",
        "keep_browser_open": True,
        "browser_close_at": "2026-06-28T21:00:00",
    }


@pytest.mark.parametrize(
    "error_message",
    [
        "文案日期 2026-06-27 与作品发布日期 2026-06-28 不一致",
        "本次转写指标不完整：已确认 2/4 项（中证500=10、中证1000=13）；尚无可核验数值：上证50、沪深300",
    ],
)
def test_douyin_detected_content_processing_failure_stops_daily_polling(monkeypatch, error_message):
    task = _make_collection_task("douyin_coze_emotion_daily")
    task.schedule_time = "19:00"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 6, 28, 19, 8)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service._now = lambda: datetime(2026, 6, 28, 19, 8, 20)

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "douyin_coze_emotion_daily",
                "result": {
                    "status": "UPDATE_FOUND_FAILED",
                    "target_date": "2026-06-28",
                    "video_id": "123",
                    "error": error_message,
                },
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "failed"
    assert result["summary"].startswith("已发现当天新作品")
    assert "今日轮询已停止" in result["summary"]
    assert error_message in result["summary"]
    assert task.last_run_status == "failed"


def test_douyin_incomplete_extraction_is_terminal_without_a_verified_subset(monkeypatch):
    task = _make_collection_task("douyin_coze_emotion_daily")
    task.schedule_time = "19:00"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 6, 28, 19, 8)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service._now = lambda: datetime(2026, 6, 28, 19, 18, 20)

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "douyin_coze_emotion_daily",
                "result": {
                    "status": "UPDATE_FOUND_FAILED",
                    "target_date": "2026-06-28",
                    "video_id": "123",
                    "error": "文案缺少上证50情绪指标",
                },
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "failed"
    assert "今日轮询已停止" in run.summary
    assert "文案缺少上证50情绪指标" in run.summary


@pytest.mark.parametrize(
    "error_message",
    ["等待 Coze 视频文案超时", "本地 ASR 子进程转写超时"],
)
def test_douyin_transient_processing_failure_continues_daily_polling(monkeypatch, error_message):
    task = _make_collection_task("douyin_coze_emotion_daily")
    task.schedule_time = "19:00"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 6, 28, 19, 8)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service._now = lambda: datetime(2026, 6, 28, 19, 18, 20)

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "douyin_coze_emotion_daily",
                "result": {
                    "status": "UPDATE_FOUND_RETRYABLE",
                    "target_date": "2026-06-28",
                    "video_id": "123",
                    "error": error_message,
                },
            },
        },
    )

    with pytest.raises(TaskRunPollingPending, match="同一条运行记录"):
        service.execute_run(run.id)

    assert run.status == "running"
    assert error_message in run.summary


@pytest.mark.parametrize(
    ("processing_status", "extraction_method"),
    [
        ("SUCCESS", "coze_transcript+local_parser"),
        ("SUCCESS", "local_turbo_asr+local_parser"),
        ("RECOVERED", "local_turbo_asr+local_parser"),
        ("ALREADY_PROCESSED", "local_turbo_asr+local_parser"),
    ],
)
def test_douyin_success_requires_four_rows_and_clears_caches(
    monkeypatch, processing_status, extraction_method
):
    task = _make_collection_task("douyin_coze_emotion_daily")
    task.enabled = False
    run = _make_run(task.id)
    run.trigger_type = "manual"
    run.scheduled_for = datetime(2026, 6, 28, 20, 55)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[{"target_count": 4, "latest_date": date(2026, 6, 28)}],
    )
    service = TaskService(db)
    cleared = []
    monkeypatch.setattr(service.stock_service, "clear_index_emotions_cache", lambda: cleared.append("emotion"))
    monkeypatch.setattr(
        service.quant_service,
        "clear_index_dashboard_cache",
        lambda market: cleared.append(f"dashboard:{market}"),
    )
    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "douyin_coze_emotion_daily",
                "result": {
                    "status": processing_status,
                    "target_date": "2026-06-28",
                    "video_id": "123",
                    "extraction_method": extraction_method,
                    "values": {
                        "sz50_emotion": 51,
                        "hs300_emotion": 52,
                        "zz500_emotion": 53,
                        "zz1000_emotion": 54,
                    },
                },
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert task.enabled is False
    assert task.schedule_time == "09:00"
    assert cleared == ["emotion", "dashboard:cn"]
    assert "上证50=51" in result["summary"]


def test_douyin_local_asr_success_with_incomplete_persistence_fails_without_clearing_caches(
    monkeypatch,
):
    task = _make_collection_task("douyin_coze_emotion_daily")
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 10, 8, 20, 55)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[{"target_count": 3, "latest_date": date(2026, 10, 8)}],
    )
    service = TaskService(db)
    cleared = []
    monkeypatch.setattr(service.stock_service, "clear_index_emotions_cache", lambda: cleared.append("emotion"))
    monkeypatch.setattr(
        service.quant_service,
        "clear_index_dashboard_cache",
        lambda market: cleared.append(f"dashboard:{market}"),
    )
    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "douyin_coze_emotion_daily",
                "result": {
                    "status": "SUCCESS",
                    "target_date": "2026-10-08",
                    "video_id": "7694264298039014619",
                    "extraction_method": "local_turbo_asr+local_parser",
                    "values": {
                        "sz50_emotion": 23,
                        "hs300_emotion": 13,
                        "zz500_emotion": 8,
                        "zz1000_emotion": 9,
                    },
                },
            },
        },
    )

    with pytest.raises(RuntimeError, match="目标交易日 2026-10-08 数据未完整入库"):
        service.execute_run(run.id)

    assert run.status == "failed"
    assert task.last_run_status == "failed"
    assert cleared == []


def test_execute_run_succeeds_when_target_rows_exist(monkeypatch):
    task = _make_collection_task("index_qvix_daily")
    run = _make_run(task.id)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 5, "latest_date": date(2026, 4, 30)},
            {"missing_date_count": 0, "missing_summary": None},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {"task_name": "index_qvix_daily", "result": 5},
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert task.last_run_status == "success"
    assert "已确认 2026-04-30 数据入库：QVIX5行" in result["summary"]


def test_qvix_validation_fails_when_recent_backfill_has_gaps():
    service = TaskService(
        _FakeSession(
            execute_rows=[
                {"target_count": 5, "latest_date": date(2026, 7, 8)},
                {
                    "missing_date_count": 2,
                    "missing_summary": "2026-07-01:50ETF_QVIX,300ETF_QVIX；2026-07-02:50ETF_QVIX",
                },
            ]
        )
    )
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 8))

    with pytest.raises(RuntimeError) as exc_info:
        service._validate_collection_result(
            "index_qvix_daily",
            "QVIX 日更",
            {"upstream_response": {"result": {"latest_source_trade_date": "2026-07-08"}}},
            datetime(2026, 7, 8, 20, 30),
        )

    message = str(exc_info.value)
    assert "近30个A股交易日QVIX仍有缺口" in message
    assert "2026-07-01:50ETF_QVIX,300ETF_QVIX" in message


def test_exchange_option_daily_validates_both_exchanges_contract_rows(monkeypatch):
    task = _make_collection_task("exchange_option_daily")
    run = _make_run(task.id)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 600, "latest_date": date(2026, 4, 30)},
            {"target_count": 300, "latest_date": date(2026, 4, 30)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))
    requests = []

    def fake_run_daily_collection_request(**kwargs):
        requests.append(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "exchange_option_daily",
                "result": {"status": "SUCCESS", "target_date": "2026-04-30"},
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert requests[0]["collector_key"] == "exchange_option_daily"
    assert requests[0]["endpoint"] == "/collect-exchange-option-daily"
    assert requests[0]["payload"] == {"target_date": "2026-04-30"}
    assert "上交所期权合约官方量额600行" in result["summary"]
    assert "深交所期权合约官方量额300行" in result["summary"]


def test_exchange_option_stats_daily_requires_all_nine_products(monkeypatch):
    task = _make_collection_task("exchange_option_stats_daily")
    run = _make_run(task.id)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 5, "latest_date": date(2026, 4, 30)},
            {"target_count": 4, "latest_date": date(2026, 4, 30)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))
    requests = []

    def fake_run_daily_collection_request(**kwargs):
        requests.append(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "exchange_option_stats_daily",
                "result": {"status": "SUCCESS", "target_date": "2026-04-30"},
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert requests[0]["collector_key"] == "exchange_option_stats_daily"
    assert requests[0]["endpoint"] == "/collect-exchange-option-stats-daily"
    assert requests[0]["payload"] == {"target_date": "2026-04-30"}
    assert "上交所期权产品5行" in result["summary"]
    assert "深交所期权产品4行" in result["summary"]


def test_option_minute_daily_requires_all_ten_raw_and_vix_sources(monkeypatch):
    task = _make_collection_task("option_minute_daily")
    run = _make_run(task.id)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 242, "latest_date": date(2026, 7, 13)}
            for _ in range(20)
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 13))
    requests = []

    def fake_run_daily_collection_request(**kwargs):
        requests.append(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "option_minute_daily",
                "result": {"status": "SUCCESS", "target_date": "2026-07-13"},
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert requests[0]["endpoint"] == "/collect-option-minute-daily"
    assert requests[0]["payload"] == {"target_date": "2026-07-13"}
    assert "cffex:HO原始分钟242分钟" in result["summary"]
    assert "cffex:HO分钟VIX242行" in result["summary"]
    assert "szse:159922分钟VIX242行" in result["summary"]


def test_option_minute_daily_warns_for_partial_vix_when_raw_minutes_are_complete(monkeypatch):
    task = _make_collection_task("option_minute_daily")
    run = _make_run(task.id)
    vix_counts = [242, 242, 242, 242, 241, 241, 147, 224, 241, 126]
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            *[
                {"target_count": 242, "latest_date": date(2026, 7, 17)}
                for _ in range(10)
            ],
            *[
                {"target_count": count, "latest_date": date(2026, 7, 17)}
                for count in vix_counts
            ],
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 17))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "option_minute_daily",
                "result": {"status": "SUCCESS", "target_date": "2026-07-17"},
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert "sse:588000分钟VIX147行（质量告警" in result["summary"]
    assert "szse:159922分钟VIX126行（质量告警" in result["summary"]


def test_us_futures_validation_accepts_immediately_previous_upstream_trade_date(monkeypatch):
    task = _make_collection_task("us_index_futures_daily", market_scope="us_index")
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 5, 2, 9, 0)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 0, "latest_date": date(2026, 4, 30)},
            {"target_count": 2, "latest_date": date(2026, 4, 30)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 5, 1))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "us_index_futures_daily",
                "result": {"trade_date": "2026-04-30", "collection": 2},
            },
        },
    )

    result = service.execute_run(run.id)

    assert db.executed[0][1]["target_trade_date"] == date(2026, 5, 1)
    assert db.executed[1][1]["target_trade_date"] == date(2026, 4, 30)
    assert result["status"] == "success"
    assert "实际更新并确认的是前一美股交易日 2026-04-30" in result["summary"]


def test_us_futures_validation_rejects_data_older_than_previous_trade_date(monkeypatch):
    task = _make_collection_task("us_index_futures_daily", market_scope="us_index")
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 5, 2, 9, 0)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 0, "latest_date": date(2026, 4, 29)},
            {"target_count": 0, "latest_date": date(2026, 4, 29)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 5, 1))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "us_index_futures_daily",
                "result": {"trade_date": "2026-04-29", "collection": 2},
            },
        },
    )

    with pytest.raises(RuntimeError) as exc_info:
        service.execute_run(run.id)

    assert "目标交易日 2026-05-01 数据未完整入库" in str(exc_info.value)
    assert "2026-04-29" in str(exc_info.value)


@pytest.mark.parametrize(
    ("collector_key", "previous_count", "expected_label"),
    [
        ("forex_daily", 7, "汇率日线7个货币对"),
        ("usd_index_daily", 1, "美元指数日线1行"),
    ],
)
def test_forex_collectors_accept_only_the_immediately_previous_us_trade_date(
    monkeypatch,
    collector_key,
    previous_count,
    expected_label,
):
    task = _make_collection_task(collector_key, market_scope="us_index")
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 5, 2, 9, 15)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 0, "latest_date": date(2026, 4, 30)},
            {"target_count": previous_count, "latest_date": date(2026, 4, 30)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 5, 1))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": collector_key,
                "result": previous_count,
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert "实际更新并确认的是前一美股交易日 2026-04-30" in result["summary"]
    assert expected_label in result["summary"]


def test_us_option_price_pc_accepts_only_complete_previous_us_trade_date(monkeypatch):
    task = _make_collection_task(
        "index_us_option_price_pc_daily",
        market_scope="us_index",
    )
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 5, 2, 10, 10)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 0, "latest_date": date(2026, 4, 30)},
            {"target_count": 0, "latest_date": date(2026, 4, 30)},
            {"target_count": 8, "latest_date": date(2026, 4, 30)},
            {"target_count": 8, "latest_date": date(2026, 4, 30)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 5, 1))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "index_us_option_price_pc_daily",
                "result": {
                    "trade_date": "2026-04-30",
                    "row_count": 16,
                    "products": {"SPY": {}, "QQQ": {}},
                },
            },
        },
    )

    result = service.execute_run(run.id)

    probes = task_service_module.COLLECTION_DATA_PROBES[
        "index_us_option_price_pc_daily"
    ]
    assert [probe.minimum_rows for probe in probes] == [8, 8]
    assert {probe.params["underlying_code"] for probe in probes} == {"SPY", "QQQ"}
    assert result["status"] == "success"
    assert "实际更新并确认的是前一美股交易日 2026-04-30" in result["summary"]
    assert "SPY ETF期权价格P/C原始合约8行" in result["summary"]
    assert "QQQ ETF期权价格P/C原始合约8行" in result["summary"]


def test_forex_probe_requires_all_seven_configured_pairs():
    probe = task_service_module.COLLECTION_DATA_PROBES["forex_daily"][0]

    assert probe.minimum_rows == 7
    assert probe.distinct_count_column == task_service_module.settings.forex_daily_code_column
    assert set(probe.params.values()) == {
        "USDCNH",
        "CNHJPY",
        "CNHEUR",
        "CNHHKD",
        "USDHKD",
        "USDJPY",
        "USDEUR",
    }


@pytest.mark.parametrize(
    "collector_key",
    ["forex_daily", "forex_intraday", "usd_index_daily", "usd_index_intraday"],
)
def test_forex_collectors_use_beijing_weekday_scheduling(collector_key):
    assert task_service_module.COLLECTION_TASK_DEFINITIONS[collector_key]["weekday_daily"] is True


@pytest.mark.parametrize("collector_key", ["forex_intraday", "usd_index_intraday"])
def test_intraday_forex_validation_uses_current_beijing_date_on_us_holiday(collector_key):
    task = _make_collection_task(collector_key, market_scope="us_index")
    task.schedule_time = "18:00"
    service = TaskService(_FakeSession())
    service.market_calendar = _FixedMarketCalendar(
        date(2026, 9, 7),
        trading=False,
        previous_date=date(2026, 9, 4),
    )

    target = service._collection_target_trade_date_for_task(
        collector_key,
        task,
        datetime(2026, 9, 7, 18, 0),
    )

    assert target == date(2026, 9, 7)


@pytest.mark.parametrize("collector_key", ["forex_daily", "usd_index_daily"])
def test_morning_forex_validation_keeps_latest_completed_us_trade_date(collector_key):
    task = _make_collection_task(collector_key, market_scope="us_index")
    task.schedule_time = "09:10"
    service = TaskService(_FakeSession())
    service.market_calendar = _FixedMarketCalendar(
        date(2026, 9, 6),
        trading=False,
        previous_date=date(2026, 9, 4),
    )

    target = service._collection_target_trade_date_for_task(
        collector_key,
        task,
        datetime(2026, 9, 7, 9, 10),
    )

    assert target == date(2026, 9, 4)


@pytest.mark.parametrize(
    ("collector_key", "expected_endpoint", "target_count", "expected_label"),
    [
        (
            "forex_intraday",
            "/collect-forex-intraday",
            7,
            "汇率盘中日线7个货币对",
        ),
        (
            "usd_index_intraday",
            "/collect-usd-index-intraday",
            1,
            "美元指数盘中日线1行",
        ),
    ],
)
def test_intraday_forex_collectors_require_the_current_us_trade_date(
    monkeypatch,
    collector_key,
    expected_endpoint,
    target_count,
    expected_label,
):
    definition = task_service_module.COLLECTION_TASK_DEFINITIONS[collector_key]
    assert definition["endpoint"] == expected_endpoint
    assert definition.get("accept_previous_trading_day") is not True

    task = _make_collection_task(collector_key, market_scope="us_index")
    task.schedule_time = "18:00"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 5, 1, 18, 0)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": target_count, "latest_date": date(2026, 5, 1)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 5, 1))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": collector_key,
                "result": target_count,
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert "已确认 2026-05-01 数据入库" in result["summary"]
    assert expected_label in result["summary"]


@pytest.mark.parametrize("collector_key", ["forex_intraday", "usd_index_intraday"])
def test_intraday_forex_collectors_do_not_accept_only_previous_day_rows(
    collector_key,
):
    service = TaskService(
        _FakeSession(
            execute_rows=[
                {"target_count": 0, "latest_date": date(2026, 4, 30)},
            ]
        )
    )
    service.market_calendar = _FixedMarketCalendar(
        date(2026, 5, 1),
        previous_date=date(2026, 4, 30),
    )

    with pytest.raises(RuntimeError) as exc_info:
        service._validate_collection_result(
            collector_key,
            task_service_module.COLLECTION_TASK_DEFINITIONS[collector_key]["label"],
            {"upstream_response": {"result": 1}},
            datetime(2026, 5, 1, 18, 0),
        )

    assert "目标交易日 2026-05-01 数据未完整入库" in str(exc_info.value)


def test_cme_network_block_is_skipped_with_latest_official_date(monkeypatch):
    task = _make_collection_task("us_index_futures_official_daily", market_scope="us_index")
    run = _make_run(task.id)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[{"target_count": 0, "latest_date": date(2026, 7, 17)}],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 20), previous_date=date(2026, 7, 17))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: (_ for _ in ()).throw(
            RuntimeError(
                'upstream returned 500, body={"error":"CME settlements official API blocked the request (HTTP 403)"}'
            )
        ),
    )

    result = service.execute_run(run.id)

    assert result["status"] == "skipped"
    assert "CME 官方结算接口拒绝当前网络请求" in result["summary"]
    assert "2026-07-17" in result["summary"]


def test_duplicate_daily_collection_is_skipped_before_validation(monkeypatch):
    task = _make_collection_task("index_us_vix_daily", market_scope="us_index")
    run = _make_run(task.id)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "requested_at": "2026-07-29",
            "status": "deduplicated",
            "message": "same daily collection is already running",
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "skipped"
    assert "已有同类型采集正在运行" in result["summary"]
    assert db.executed == []


def test_collection_validation_uses_previous_trade_date_when_reference_market_is_closed():
    db = _FakeSession(execute_rows=[{"target_count": 1, "latest_date": date(2026, 5, 1)}])
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(
        date(2026, 5, 2),
        trading=False,
        previous_date=date(2026, 5, 1),
    )

    summary = service._validate_collection_result(
        "index_us_vix_daily",
        "美股 VIX 日更",
        {"upstream_response": {"result": 1}},
        datetime(2026, 5, 2, 14, 0),
    )

    assert db.executed[0][1]["target_trade_date"] == date(2026, 5, 1)
    assert "已确认 2026-05-01 数据入库" in summary


@pytest.mark.parametrize(
    "collector_key,label,target_count",
    [
        ("index_us_treasury_yield_daily", "美债收益率日更", 1),
        ("index_us_credit_spread_daily", "美股高收益债利差日更", 1),
        ("us_index_futures_official_daily", "美股股指期货官方合约日更", 2),
    ],
)
def test_lagged_us_releases_validate_previous_us_trading_day(collector_key, label, target_count):
    db = _FakeSession(execute_rows=[{"target_count": target_count, "latest_date": date(2026, 7, 17)}])
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(
        date(2026, 7, 20),
        previous_date=date(2026, 7, 17),
    )

    summary = service._validate_collection_result(
        collector_key,
        label,
        {"upstream_response": {"result": 1}},
        datetime(2026, 7, 21, 5, 30),
    )

    assert db.executed[0][1]["target_trade_date"] == date(2026, 7, 17)
    assert "已确认 2026-07-17 数据入库" in summary


def test_monthly_us_hedge_proxy_validates_latest_release_instead_of_daily_target():
    db = _FakeSession(
        execute_rows=[
            {"target_count": 0, "latest_date": date(2026, 6, 19)},
            {"target_count": 2, "latest_date": date(2026, 6, 19)},
        ]
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 20))

    summary = service._validate_collection_result(
        "index_us_hedge_proxy_daily",
        "OFR 美股持仓代理月更",
        {"upstream_response": {"result": 0}},
        datetime(2026, 7, 21, 9, 30),
    )

    assert db.executed[1][1]["target_trade_date"] == date(2026, 6, 19)
    assert "最新月度发布2026-06-19共2行" in summary


def test_monthly_us_hedge_proxy_rejects_stale_release():
    db = _FakeSession(
        execute_rows=[
            {"target_count": 0, "latest_date": date(2026, 5, 1)},
            {"target_count": 2, "latest_date": date(2026, 5, 1)},
        ]
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 20))

    with pytest.raises(RuntimeError) as exc_info:
        service._validate_collection_result(
            "index_us_hedge_proxy_daily",
            "OFR 美股持仓代理月更",
            {"upstream_response": {"result": 0}},
            datetime(2026, 7, 21, 9, 30),
        )

    assert "已超过45天未更新" in str(exc_info.value)


def test_stock_exchange_official_validation_requires_both_sh_and_sz():
    db = _FakeSession(
        execute_rows=[
            {"target_count": 1200, "latest_date": date(2026, 4, 30)},
            {"target_count": 1600, "latest_date": date(2026, 4, 30)},
        ]
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))

    summary = service._validate_collection_result(
        "stock_exchange_official_daily",
        "沪深官网股票日更",
        {"upserted": 2800},
        datetime(2026, 4, 30, 18, 30),
    )

    assert db.executed[0][1]["exchange"] == "SH"
    assert db.executed[1][1]["exchange"] == "SZ"
    assert "上交所官网股票日线1200行" in summary
    assert "深交所官网股票日线1600行" in summary


def test_stock_exchange_official_validation_fails_when_one_exchange_missing():
    db = _FakeSession(
        execute_rows=[
            {"target_count": 1200, "latest_date": date(2026, 4, 30)},
            {"target_count": 0, "latest_date": date(2026, 4, 29)},
        ]
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 4, 30))

    with pytest.raises(RuntimeError) as exc_info:
        service._validate_collection_result(
            "stock_exchange_official_daily",
            "沪深官网股票日更",
            {"upserted": 1200, "sz": {"row_count": 0}},
            datetime(2026, 4, 30, 18, 30),
        )

    message = str(exc_info.value)
    assert "深交所官网股票日线目标日2026-04-30仅0行" in message
    assert "上交所官网股票日线" not in message.split("；上游返回：", 1)[0]


def test_stock_exchange_official_manual_run_passes_previous_trade_date_before_schedule(monkeypatch):
    task = _make_collection_task("stock_exchange_official_daily")
    task.schedule_time = "18:30"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 5, 11, 0, 45)
    from app.services import official_daily

    db = _FakeSession(tasks=[task], runs=[run])
    db.rollback = lambda: None
    checks = []

    def audit(session, day):
        checks.append((session, day))
        return {m: official_daily.Counts(n, n, n, (), ()) for m, n in (("sh", 1200), ("sz", 1600))}

    monkeypatch.setattr(official_daily, "coverage", audit)
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(
        date(2026, 5, 11),
        trading=True,
        previous_date=date(2026, 5, 8),
    )
    captured_kwargs = {}

    def _fake_run_daily_collection_request(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "collector_key": official_daily.KEY,
            "upstream_response": {
                "task_name": official_daily.KEY, "status": "SUCCESS",
                "result": {"status": "SUCCESS", "target_date": "2026-05-08",
                           "sh": {"price_count": 1200, "row_count": 1200},
                           "sz": {"price_count": 1600, "row_count": 1600}},
            },
        }

    monkeypatch.setattr(task_service_module, "run_daily_collection_request", _fake_run_daily_collection_request)

    result = service.execute_run(run.id)

    assert captured_kwargs["payload"] == {"target_date": "2026-05-08"}
    assert captured_kwargs["max_attempts"] == 1
    assert checks == [(db, date(2026, 5, 8))]
    assert result["status"] == "success"


def test_official_scheduled_mode_and_measured_rate(monkeypatch):
    from app.services import official_daily

    task = _make_collection_task(official_daily.KEY)
    task.schedule_time = "18:30"
    db = _FakeSession(tasks=[task])
    db.rollback = lambda: None
    service = TaskService(db)
    day = date(2026, 12, 28)
    monkeypatch.setattr(official_daily, "coverage", lambda session, target: {
        m: official_daily.Counts(1, 1, 1, (), ()) for m in ("sh", "sz")
    })

    def collect(**kwargs):
        assert kwargs["payload"] == {"target_date": day.isoformat(), "scheduled": True}
        assert kwargs["max_attempts"] == 1
        rows = {"price_count": 1, "row_count": 1}
        return {
            "status": "ok", "collector_key": official_daily.KEY, "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": official_daily.KEY, "status": "SUCCESS",
                "result": {"target_date": day.isoformat(), "status": "SUCCESS", "sh": rows,
                           "sz": {**rows, "pacing": {"rps_cap": 14, "peak_1s": 12, "slowdowns": 1}}},
            },
        }

    monkeypatch.setattr(task_service_module, "run_daily_collection_request", collect)
    summary = service._execute_collection_task(task, reference_dt=datetime(2026, 12, 28, 18, 30),
                                               trigger_type="schedule", frozen_target=day)
    assert "每秒上限 14，峰值 12，降速 1 次" in summary
    assert "已通过入库复核" in summary


def test_hk_index_futures_scheduled_run_passes_current_trade_date(monkeypatch):
    task = _make_collection_task("hk_index_futures_daily", market_scope="hk_index")
    task.schedule_time = "22:45"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 7, 23, 22, 45)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 36, "latest_date": date(2026, 7, 23)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 23), trading=True)
    captured_kwargs = {}

    def _fake_run_daily_collection_request(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "hk_index_futures_daily",
                "result": {
                    "status": "SUCCESS",
                    "target_date": "2026-07-23",
                    "collection": 36,
                },
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        _fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert captured_kwargs["payload"] == {"target_date": "2026-07-23"}
    assert db.executed[0][1]["target_trade_date"] == date(2026, 7, 23)
    assert result["status"] == "success"


def test_hk_index_futures_waits_in_same_run_when_report_is_not_ready(monkeypatch):
    task = _make_collection_task("hk_index_futures_daily", market_scope="hk_index")
    task.schedule_time = "22:45"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 7, 23, 22, 45)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 23), trading=True)
    service._now = lambda: datetime(2026, 7, 23, 22, 50)

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "hk_index_futures_daily",
                "result": {
                    "status": "SOURCE_NOT_READY",
                    "target_date": "2026-07-23",
                    "available_products": ["HSI"],
                    "expected_products": ["HSI", "HHI", "HTI"],
                },
            },
        },
    )

    with pytest.raises(TaskRunPollingPending) as exc_info:
        service.execute_run(run.id)

    assert exc_info.value.countdown_seconds == 300
    assert "同一条运行记录内继续检查" in str(exc_info.value)
    assert run.status == "running"


def test_csi_dividend_waits_in_same_run_until_official_close_is_published(monkeypatch):
    task = _make_collection_task("index_csi_dividend_daily")
    task.schedule_time = "17:10"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 8, 10, 17, 10)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 8, 10), trading=True)
    service._now = lambda: datetime(2026, 8, 10, 17, 20)
    captured_kwargs = {}

    def _fake_run_daily_collection_request(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "index_csi_dividend_daily",
                "result": {
                    "status": "SOURCE_NOT_READY",
                    "target_date": "2026-08-10",
                    "latest_trade_date": "2026-08-07",
                },
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        _fake_run_daily_collection_request,
    )

    with pytest.raises(TaskRunPollingPending) as exc_info:
        service.execute_run(run.id)

    assert exc_info.value.countdown_seconds == 300
    assert "官网当前最新 2026-08-07" in str(exc_info.value)
    assert captured_kwargs["payload"] == {"target_date": "2026-08-10"}
    assert run.status == "running"


def test_csi_dividend_success_validates_only_its_official_row(monkeypatch):
    task = _make_collection_task("index_csi_dividend_daily")
    task.schedule_time = "17:10"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 8, 10, 17, 10)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[{"target_count": 1, "latest_date": date(2026, 8, 10)}],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 8, 10), trading=True)

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "index_csi_dividend_daily",
                "result": {
                    "status": "SUCCESS",
                    "target_date": "2026-08-10",
                    "latest_trade_date": "2026-08-10",
                    "daily_upserted": 10,
                },
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert "官网最新 2026-08-10" in result["summary"]
    assert "中证红利指数日线1行" in result["summary"]
    assert db.executed[0][1]["csi_dividend_code"] == "sh000922"


def test_cn_index_validation_no_longer_depends_on_csi_dividend():
    cn_probes = task_service_module.COLLECTION_DATA_PROBES["index_cn_daily"]
    dividend_probes = task_service_module.COLLECTION_DATA_PROBES["index_csi_dividend_daily"]

    assert [probe.label for probe in cn_probes] == ["A股指数日线"]
    assert [probe.label for probe in dividend_probes] == ["中证红利指数日线"]
    assert cn_probes[0].params["csi_dividend_code"] == "sh000922"


def test_quant_index_manual_run_uses_previous_trade_date_before_schedule(monkeypatch):
    task = _make_collection_task("quant_index_daily")
    task.schedule_time = "17:30"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 7, 6, 8, 30)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 9, "latest_date": date(2026, 7, 3)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(
        date(2026, 7, 6),
        trading=True,
        previous_date=date(2026, 7, 3),
    )
    captured_kwargs = {}

    def _fake_run_daily_collection_request(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "quant_index_daily",
                "result": 9,
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        _fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert captured_kwargs["payload"] is None
    assert db.executed[0][1]["target_trade_date"] == date(2026, 7, 3)
    assert result["status"] == "success"


def test_cn_macro_manual_run_passes_trade_date_and_requires_complete_indicator(monkeypatch):
    task = _make_collection_task("cn_macro_daily")
    task.schedule_time = "18:10"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 7, 10, 19, 0)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[
            {"target_count": 1, "latest_date": date(2026, 7, 10)},
        ],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 7, 10), trading=True)
    captured_kwargs = {}

    def _fake_run_daily_collection_request(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "cn_macro_daily",
                "result": {"indicator_rows": {"rows": 1}},
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        _fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert captured_kwargs["endpoint"] == "/collect-cn-macro-daily"
    assert captured_kwargs["payload"] == {"target_date": "2026-07-10"}
    assert db.executed[0][1]["target_trade_date"] == date(2026, 7, 10)
    assert result["status"] == "success"


def test_csi_tech_concentration_manual_run_passes_target_trade_date(monkeypatch):
    task = _make_collection_task("csi_tech_concentration_daily")
    task.schedule_time = "17:20"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 8, 10, 17, 20)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[{"target_count": 2, "latest_date": date(2026, 8, 10)}],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 8, 10), trading=True)
    captured_kwargs = {}

    def _fake_run_daily_collection_request(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "csi_tech_concentration_daily",
                "result": {"status": "SUCCESS"},
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        _fake_run_daily_collection_request,
    )

    result = service.execute_run(run.id)

    assert captured_kwargs["endpoint"] == "/collect-csi-tech-concentration-daily"
    assert captured_kwargs["payload"] == {"target_date": "2026-08-10"}
    assert result["status"] == "success"


def test_cffex_validation_requires_each_product():
    db = _FakeSession(
        execute_rows=[
            {"target_count": 80, "latest_date": date(2026, 5, 8)},
            {"target_count": 60, "latest_date": date(2026, 5, 8)},
            {"target_count": 80, "latest_date": date(2026, 5, 8)},
            {"target_count": 80, "latest_date": date(2026, 5, 8)},
            {"target_count": 20, "latest_date": date(2026, 5, 8)},
            {"target_count": 40, "latest_date": date(2026, 5, 8)},
            {"target_count": 40, "latest_date": date(2026, 5, 8)},
            {"target_count": 40, "latest_date": date(2026, 5, 8)},
        ]
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 5, 8))

    summary = service._validate_collection_result(
        "cffex_daily",
        "中金所会员持仓日更",
        {"result": 440},
        datetime(2026, 5, 8, 18, 0),
    )

    assert [params["target_trade_date"] for _statement, params in db.executed] == [date(2026, 5, 8)] * 8
    assert db.executed[0][1]["cffex_product_if"] == "IF"
    assert db.executed[-1][1]["cffex_product_tl"] == "TL"
    assert "中金所会员持仓-IF80行" in summary
    assert "中金所会员持仓-TL40行" in summary


def test_cffex_validation_fails_when_if_is_missing():
    db = _FakeSession(
        execute_rows=[
            {"target_count": 0, "latest_date": date(2026, 5, 7)},
            {"target_count": 60, "latest_date": date(2026, 5, 8)},
            {"target_count": 80, "latest_date": date(2026, 5, 8)},
            {"target_count": 80, "latest_date": date(2026, 5, 8)},
            {"target_count": 20, "latest_date": date(2026, 5, 8)},
            {"target_count": 40, "latest_date": date(2026, 5, 8)},
            {"target_count": 40, "latest_date": date(2026, 5, 8)},
            {"target_count": 40, "latest_date": date(2026, 5, 8)},
        ]
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 5, 8))

    with pytest.raises(RuntimeError) as exc_info:
        service._validate_collection_result(
            "cffex_daily",
            "中金所会员持仓日更",
            {"result": 360},
            datetime(2026, 5, 8, 18, 0),
        )

    message = str(exc_info.value)
    assert "中金所会员持仓-IF目标日2026-05-08仅0行" in message
    assert "中金所会员持仓-IH" not in message.split("；上游返回：", 1)[0]


def test_bank_liquidity_polls_inside_one_run_before_2225(monkeypatch):
    task = _make_collection_task("cn_bank_liquidity_daily")
    task.schedule_time = "22:10"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 8, 28, 22, 10)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 8, 28))
    service._now = lambda: datetime(2026, 8, 28, 22, 20)
    captured = {}

    def fake_collection_request(**kwargs):
        captured.update(kwargs)
        return {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "cn_bank_liquidity_daily",
                "result": {
                    "status": "SOURCE_NOT_READY",
                    "target_date": "2026-08-28",
                    "missing": ["R007日终加权利率"],
                    "closing_repo_source_date": "2026-08-27",
                    "latest_complete_date": "2026-08-27",
                },
            },
        }

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        fake_collection_request,
    )

    with pytest.raises(TaskRunPollingPending) as exc_info:
        service.execute_run(run.id)

    assert exc_info.value.countdown_seconds == 180
    assert captured["endpoint"] == "/collect-cn-bank-liquidity-daily"
    assert captured["payload"] == {"target_date": "2026-08-28"}
    assert run.status == "running"
    assert "同一条运行记录" in run.summary


def test_bank_liquidity_fails_explicitly_after_2225(monkeypatch):
    task = _make_collection_task("cn_bank_liquidity_daily")
    task.schedule_time = "22:10"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 8, 28, 22, 10)
    db = _FakeSession(tasks=[task], runs=[run])
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 8, 28))
    service._now = lambda: datetime(2026, 8, 28, 22, 26)

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "cn_bank_liquidity_daily",
                "result": {
                    "status": "SOURCE_NOT_READY",
                    "target_date": "2026-08-28",
                    "missing": ["DR007日终加权利率"],
                    "closing_repo_source_date": "2026-08-27",
                    "latest_complete_date": "2026-08-27",
                },
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "failed"
    assert "截至22:25" in result["error_message"]
    assert "最近完整日期 2026-08-27" in result["error_message"]


def test_bank_liquidity_success_summary_lists_score_and_source_dates(monkeypatch):
    task = _make_collection_task("cn_bank_liquidity_daily")
    task.schedule_time = "22:10"
    run = _make_run(task.id)
    run.scheduled_for = datetime(2026, 8, 28, 22, 10)
    db = _FakeSession(
        tasks=[task],
        runs=[run],
        execute_rows=[{"target_count": 1, "latest_date": date(2026, 8, 28)}],
    )
    service = TaskService(db)
    service.market_calendar = _FixedMarketCalendar(date(2026, 8, 28))

    monkeypatch.setattr(
        task_service_module,
        "run_daily_collection_request",
        lambda **_kwargs: {
            "status": "ok",
            "upstream_status": "SUCCESS",
            "upstream_response": {
                "task_name": "cn_bank_liquidity_daily",
                "result": {
                    "status": "SUCCESS",
                    "target_date": "2026-08-28",
                    "score": 42.125,
                    "state": "平衡",
                    "trend": "转松",
                    "source_dates": {
                        "frr": "2026-08-28",
                        "closing_repo": "2026-08-28",
                        "chinabond": "2026-08-28",
                        "pbc": "2026-08-28",
                        "policy_rate": "2026-08-27",
                    },
                },
            },
        },
    )

    result = service.execute_run(run.id)

    assert result["status"] == "success"
    assert "紧张度 42.12" in result["summary"]
    assert "日终回购来源日 2026-08-28" in result["summary"]
    assert "政策利率来源日 2026-08-27" in result["summary"]
    assert "央行公告来源日 2026-08-28" in result["summary"]
