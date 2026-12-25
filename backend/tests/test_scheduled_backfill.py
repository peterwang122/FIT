import json
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, create_autospec

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.scheduled_task import ScheduledTask
from app.services import official_daily, scheduled_backfill as backfill
from app.services.task_service import TaskRunPartial, TaskRunPollingPending, TaskRunTerminalFailure, TaskService
from app.tasks import collector


DAY = date(2026, 4, 22)
OTHER = DAY + timedelta(days=1)
DIVIDEND = "index_csi_dividend_daily"


def _task(key):
    return ScheduledTask(task_type="collection", config_json={"collector_key": key})


def _success(key):
    return {
        "status": "ok",
        "collector_key": key,
        "upstream_status": "SUCCESS",
        "upstream_response": {
            "status": "SUCCESS",
            "task_name": key,
            "result": {"status": "SUCCESS", "target_date": DAY.isoformat()},
        },
    }


@pytest.fixture
def service(monkeypatch):
    engine = create_engine("sqlite://")
    with Session(engine) as db:
        instance = TaskService(db)
        monkeypatch.setattr(instance, "_now", lambda: datetime(2026, 4, 24, 9))
        monkeypatch.setattr(backfill, "run_daily_collection_request",
                            create_autospec(collector.run_daily_collection_request))
        yield instance
    engine.dispose()


# Each last row is essential. A newer complete day and extra copies of earlier
# rows must never satisfy the missing product, tenor, index, or exchange.
@pytest.mark.parametrize(("key", "table", "columns", "rows"), [
    (DIVIDEND, "index_daily_data", "index_code, close_price", [("sh000922", 100)]),
    ("csi_tech_concentration_daily", "index_daily_data", "index_code, turnover",
     [("sh000985", 20), ("sh000993", 10)]),
    ("exchange_option_stats_daily", "option_exchange_daily_stats",
     "exchange, underlying_code, total_volume, open_interest",
     [("SSE", code, 10, 20) for code in ("510050", "510300", "510500", "588000", "588080")]
     + [("SZSE", code, 10, 20) for code in ("159901", "159915", "159919", "159922")]),
    ("cn_risk_free_rate_daily", "cn_risk_free_rate_daily", "tenor_code, rate_pct, rate_decimal",
     [(code, 1, 0.01) for code in ("ON", "1W", "2W", "1M", "3M", "6M", "9M", "1Y")]),
    ("cn_bank_liquidity_daily", "cn_bank_liquidity_daily",
     "fr001_pct, fr007_pct, fdr001_pct, fdr007_pct, reverse_repo_7d_policy_rate_pct, "
     "reverse_repo_7d_policy_source_date, bank_bond_aaa_1y_yield_pct, cgb_1y_yield_pct, "
     "dr001_weighted_pct, dr007_weighted_pct, r001_weighted_pct, r007_weighted_pct, "
     "liquidity_tightness_score, closing_repo_source_date",
     [(1, 1, 1, 1, 1, DAY.isoformat(), 1, 1, 1, 1, 1, 1, 80, DAY.isoformat())]),
    ("cn_macro_daily", "cn_macro_indicator_daily",
     "hs300_equity_bond_spread_pp, csi1000_equity_bond_spread_pp, buffett_indicator_pct, "
     "household_deposit_market_cap_ratio_pct", [(1, 2, 3, 4)]),
    ("margin_trading_daily", "margin_trading_daily_data",
     "exchange, financing_balance, financing_buy_amount",
     [(exchange, 10, 20) for exchange in ("SSE", "SZSE", "BSE")]),
    ("a_share_turnover_concentration_daily", "a_share_turnover_concentration_daily",
     "top5_pct, top1_pct", [(5, 1)]),
    ("hk_index_futures_daily", "futures_hk_index_daily_data", "root_symbol, close_price",
     [("HSI", 20000), ("HHI", 6000), ("HTI", 3000)]),
])
def test_repair_frozen_day_then_skip_repeat(service, key, table, columns, rows):
    assert backfill.can_backfill(key)
    db = service.db
    engine = db.get_bind()
    insert = f"INSERT INTO {table} VALUES ({','.join('?' for _ in range(len(rows[0]) + 1))})"
    with engine.begin() as conn:
        conn.exec_driver_sql(f"CREATE TABLE {table} (trade_date, {columns})")
        conn.exec_driver_sql(insert, [(OTHER.isoformat(), *row) for row in rows])
        # Include a null field on the last row to simulate a partial write.
        conn.exec_driver_sql(insert, (DAY.isoformat(), *rows[-1][:-1], None))
        if len(rows) > 1:
            conn.exec_driver_sql(insert, [(DAY.isoformat(), *row) for row in rows[:-1]] * 2)

    def collect(**kwargs):
        # The external writer commits after FIT releases its initial read snapshot.
        assert not db.in_transaction()
        with engine.begin() as conn:
            conn.exec_driver_sql(insert, (DAY.isoformat(), *rows[-1]))
        return _success(key)

    request = backfill.run_daily_collection_request
    request.side_effect = collect
    summary = backfill.execute_backfill(service, _task(key), DAY)
    assert DAY.isoformat() in summary
    assert "通过入库复核" in summary
    assert "未重复采集" in backfill.execute_backfill(service, _task(key), DAY)
    request.assert_called_once_with(
        collector_key=key,
        endpoint=service._get_collection_definition(key)["endpoint"],
        payload={"target_date": DAY.isoformat()},
        max_attempts=1,
    )


@pytest.mark.parametrize("key", [
    "option_minute_daily", "exchange_option_daily",
    "douyin_coze_emotion_daily", "forex_daily", "index_cn_daily", "fund_purchase_limit_daily",
    "index_cn_baifenwei_fear_greed_daily", "unknown", "", None,
])
def test_unsupported_source_never_falls_back_to_latest(service, key):
    assert not backfill.can_backfill(key)
    with pytest.raises(TaskRunTerminalFailure):
        backfill.execute_backfill(service, _task(key), DAY)
    backfill.run_daily_collection_request.assert_not_called()


def test_reject_notification_and_missing_or_future_target(service):
    task = _task(DIVIDEND)
    for invalid in (None, DAY.isoformat(), datetime(2026, 4, 22), date(2026, 4, 25)):
        with pytest.raises(TaskRunTerminalFailure):
            backfill.execute_backfill(service, task, invalid)
    task.task_type = "notification"
    with pytest.raises(TaskRunTerminalFailure):
        backfill.execute_backfill(service, task, DAY)
    backfill.run_daily_collection_request.assert_not_called()


@pytest.fixture
def empty_dividend(service):
    service.db.connection().exec_driver_sql(
        "CREATE TABLE index_daily_data (trade_date, index_code, close_price)"
    )
    service.db.commit()
    return service


@pytest.mark.parametrize("status", [400, 500])
def test_retryable_defaults_never_replay_a_recovery_post(empty_dividend, monkeypatch, status):
    monkeypatch.setattr(backfill, "run_daily_collection_request", collector.run_daily_collection_request)
    monkeypatch.setattr(collector.settings, "stock_temp_daily_task_max_retries", 3)
    monkeypatch.setattr(collector, "redis_client", MagicMock())
    monkeypatch.setattr(collector.time, "sleep", MagicMock())
    client = MagicMock()
    post = client.return_value.__enter__.return_value.post
    post.return_value = httpx.Response(status, request=httpx.Request("POST", "https://example.invalid"))
    monkeypatch.setattr(collector.httpx, "Client", client)
    with pytest.raises(TaskRunTerminalFailure, match="补采请求失败"):
        backfill.execute_backfill(empty_dividend, _task(DIVIDEND), DAY)
    post.assert_called_once_with("/collect-index-csi-dividend-daily", json={"target_date": DAY.isoformat()})
    collector.time.sleep.assert_not_called()


def test_busy_collector_defers_and_rechecks_before_another_request(empty_dividend):
    service = empty_dividend
    request = backfill.run_daily_collection_request
    request.return_value = {"status": "deduplicated"}
    with pytest.raises(TaskRunPollingPending) as caught:
        backfill.execute_backfill(service, _task(DIVIDEND), DAY)
    assert caught.value.countdown_seconds == 300
    assert DAY.isoformat() in str(caught.value)
    with service.db.get_bind().begin() as conn:
        conn.exec_driver_sql("INSERT INTO index_daily_data VALUES (?, 'sh000922', 100)", (DAY.isoformat(),))
    assert "未重复采集" in backfill.execute_backfill(service, _task(DIVIDEND), DAY)
    request.assert_called_once()
    assert request.call_args.kwargs["max_attempts"] == 1


@pytest.mark.parametrize("outcome", [
    "wrong_task", "wrong_date", "SOURCE_NOT_READY", "PARTIAL",
    "missing_result", "no_commit", "transport_error", "invalid_reply", "wrapper_failed",
])
def test_failure_never_counts_as_recovery(empty_dividend, outcome):
    response = _success(DIVIDEND)
    upstream = response["upstream_response"]
    request = backfill.run_daily_collection_request
    if outcome == "wrong_task":
        upstream["task_name"] = "another_job"
    elif outcome == "wrong_date":
        upstream["result"]["target_date"] = OTHER.isoformat()
    elif outcome in {"SOURCE_NOT_READY", "PARTIAL"}:
        upstream["result"]["status"] = outcome
    elif outcome == "missing_result":
        upstream.pop("result")
    elif outcome == "transport_error":
        request.side_effect = RuntimeError("private upstream response")
    elif outcome == "invalid_reply":
        response = None
    elif outcome == "wrapper_failed":
        response["upstream_status"] = "FAILED"
    request.return_value = response
    with pytest.raises(TaskRunTerminalFailure) as caught:
        backfill.execute_backfill(empty_dividend, _task(DIVIDEND), DAY)
    error = str(caught.value)
    assert DAY.isoformat() in error and "private upstream" not in error
    assert ("仍不完整" in error) == (outcome == "no_commit")
    request.assert_called_once()
    assert request.call_args.kwargs["max_attempts"] == 1


@pytest.fixture
def quotes(service):
    db = service.db
    sql = db.connection().exec_driver_sql
    sql("CREATE TABLE stock_daily_data (trade_date, prefixed_code, turnover_amount, data_source)")
    fields = ", ".join(official_daily.PRICE + official_daily.METRICS)
    sql(f"CREATE TABLE stock_exchange_official_daily_data (trade_date, exchange, stock_code, prefixed_code, "
        f"data_source, {fields}, pe_rate, raw_trading_json, raw_metrics_json)")
    for code, amount in (("sh600000", 10), ("sz000001", 10), ("sz000002", 0), ("bj920001", 10)):
        sql("INSERT INTO stock_daily_data VALUES (?,?,?,'stock_zh_a_spot')", (str(DAY), code, amount))
    sh = {"TX_DATE": "20260422", "DATE_TYPE": "D", "SEC_CODE": "600000", "PE_RATE": "-"}
    sz = {"lastDate": str(DAY), "data": [{k: "1,200.01" for k in official_daily.SZ_FIELDS}]}
    for code, source, bar, raw in [
        ("sh600000", "sse_official_daily", sh, sh),
        ("sz000001", "szse_official_daily", [str(DAY)] + [1] * 8, sz),
    ]:
        sql("INSERT INTO stock_exchange_official_daily_data VALUES (?,?,?,?,?,1,1,1,1,1,1,1,1,1,1,1,NULL,?,?)",
            (str(DAY), code[:2].upper(), code[2:], code, source, json.dumps(bar), json.dumps(raw)))
    db.commit()
    return db


def _receipt():
    receipt = _success(official_daily.KEY)
    for m in ("sh", "sz"):
        receipt["upstream_response"]["result"][m] = {"price_count": 1, "row_count": 1}
    return receipt


def test_official_recovery_and_no_duplicate_requests(service, quotes):
    key = official_daily.KEY
    request = backfill.run_daily_collection_request
    assert backfill.can_backfill(key)
    assert official_daily.coverage(quotes, DAY)["sz"].missing_metrics == ("sz000001",)

    def commit(**kw):
        assert kw["payload"] == {"target_date": str(DAY), "repair": True} and kw["max_attempts"] == 1
        with quotes.get_bind().begin() as conn:
            conn.exec_driver_sql("UPDATE stock_exchange_official_daily_data SET pe_rate=1200.01 WHERE exchange='SZ'")
        return _receipt()

    request.side_effect = commit
    assert "通过入库复核" in backfill.execute_backfill(service, _task(key), DAY)
    assert "未重复采集" in backfill.execute_backfill(service, _task(key), DAY)
    request.assert_called_once()
    with pytest.raises(TaskRunTerminalFailure, match="缺目标日成交清单"):
        backfill.execute_backfill(service, _task(key), OTHER)
    request.assert_called_once()


@pytest.mark.parametrize("bad", ["raw_metrics_json='{}'", "raw_trading_json='[]'", "turnover_rate=NULL",
                                  "prefixed_code='sz000003', stock_code='000003'", "data_source='spot'"])
def test_official_false_success_or_wrong_code(service, quotes, bad):
    quotes.connection().exec_driver_sql(
        f"UPDATE stock_exchange_official_daily_data SET pe_rate=1,{bad} WHERE exchange='SZ'")
    quotes.commit()
    with pytest.raises(TaskRunTerminalFailure, match="未通过"):
        official_daily.verify(quotes, DAY, _receipt())


def test_official_paused_and_wrong_date(service, quotes):
    receipt = _receipt()
    receipt["upstream_response"]["result"]["sz"]["stopped_reason"] = "HTTP 429"
    with pytest.raises(TaskRunPartial, match="暂停自动重试"):
        official_daily.verify(quotes, DAY, receipt)
    with pytest.raises(TaskRunTerminalFailure, match="日期不符"):
        official_daily.verify(quotes, OTHER, receipt)
