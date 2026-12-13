"""离线回放扫描预览与回测。真实请求模型和服务，内存快照与合成日线。"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from app.api import routes_stock as routes
from app.schemas.stock import QuantStrategySavePayload
from app.services import quant_service as quant
from app.services.market_calendar_service import MarketCalendarService


DAYS = [f"2026-01-0{d}" for d in range(5, 10)]


def quotes(signal=0):
    return [
        dict(trade_date=day, open=10, close=10, high=10, low=10, pct_chg=2 if i == signal else 0)
        for i, day in enumerate(DAYS)
    ]


@pytest.fixture
def scan(monkeypatch):
    cache = {}
    monkeypatch.setattr(quant, "redis_client", SimpleNamespace(
        get=cache.get, set=lambda key, value, **kwargs: cache.update({key: value}),
        expire=lambda *args: True, delete=cache.pop,
    ))
    rows = {"A": quotes()}

    def universe(self, *, target_codes=None, **kwargs):
        return {
            code: dict(target_code=code, target_name=code, board="沪市主板", candles=candles)
            for code, candles in rows.items() if target_codes is None or code in target_codes
        }

    monkeypatch.setattr(quant.StockService, "list_stock_scan_universe", universe)
    monkeypatch.setattr(quant.StockService, "list_etf_scan_universe", universe)
    monkeypatch.setattr(MarketCalendarService, "cn_stock_session_dates", lambda *args: set(DAYS))
    app = FastAPI()
    app.include_router(routes.router)
    user = SimpleNamespace(id=1)
    app.dependency_overrides[routes.get_current_user] = lambda: user
    app.dependency_overrides[routes.get_db] = lambda: None
    client = TestClient(app)

    def preview(strategy_type="stock", **config):
        response = client.post("/quant/sequence/scan-preview", json={
            "strategy_type": strategy_type, "scan_start_date": DAYS[0], "scan_end_date": DAYS[-1],
            "buy_sequence_groups": [{"conditions": [{
                "series_key": "target-up-pct", "operator": "gt", "threshold": 1, "consecutive_days": 1,
            }]}],
            "scan_trade_config": {
                "initial_capital": 10_000, "buy_amount_per_event": 10_000,
                "buy_offset_trading_days": 1, "buy_price_basis": "open",
                "sell_offset_trading_days": 2, "sell_price_basis": "close", **config,
            },
        })
        assert response.status_code == 200, response.text
        return response.json()["data"]

    def backtest(preview, *, status=200, **options):
        response = client.post("/quant/sequence/scan-backtest", json={
            "scan_result_id": preview["scan_result_id"], **options,
        })
        assert response.status_code == status, response.text
        return response.json()["data" if status == 200 else "detail"]

    return SimpleNamespace(rows=rows, preview=preview, backtest=backtest, user=user, client=client)


@pytest.mark.parametrize("failure", [SQLAlchemyError, RedisError])
@pytest.mark.parametrize("method,path,body", [
    ("preview_market_scan", "/sequence/scan-preview", {
        "strategy_type": "stock", "scan_start_date": DAYS[0], "scan_end_date": DAYS[-1],
    }),
    ("backtest_market_scan", "/sequence/scan-backtest", {"scan_result_id": "test"}),
    ("get_market_scan_events", "/sequence/scan-results/test/events", None),
    ("get_market_scan_target_hits", "/sequence/scan-results/test/targets/A", None),
    ("get_strategy_target_chart", "/strategies/1/target-chart?scan_result_id=test&target_code=A", None),
    ("calculate_equity_curve", "/strategies/1/equity-curve", None),
])
def test_scan_dependency_failures_are_sanitized(scan, monkeypatch, failure, method, path, body):
    monkeypatch.setattr(quant.QuantService, method, Mock(side_effect=failure("private-diagnostics")))
    response = scan.client.request("POST" if body else "GET", "/quant" + path, json=body)
    assert response.status_code == 503
    assert "稍后重试" in response.json()["detail"]
    assert "private-diagnostics" not in response.text


def test_saved_scan_equity_curve_uses_same_version_and_points_as_direct_backtest(scan, monkeypatch):
    # 日线查询可返回 date 和 Decimal，预览快照经 JSON 转换后重新装载。
    for row in scan.rows["A"]:
        row["trade_date"] = date.fromisoformat(row["trade_date"])
        for field in ("open", "close", "high", "low", "pct_chg"):
            row[field] = Decimal(row[field])
    strategy = QuantStrategySavePayload(
        name="扫描测试", strategy_engine="sequence", sequence_mode="market_scan",
        strategy_type="stock", target_code="", target_name="全市场", indicator_params={},
        scan_start_date=DAYS[0], scan_end_date=DAYS[-1],
        buy_sequence_groups=[{"conditions": [{
            "series_key": "target-up-pct", "operator": "gt", "threshold": 1, "consecutive_days": 1,
        }]}],
        scan_trade_config={"initial_capital": 10_000, "sell_price_basis": "close"},
    )
    saved = SimpleNamespace(id=1, created_at=None, updated_at=None, **strategy.model_dump())
    monkeypatch.setattr(quant.QuantService, "_get_owned_strategy", lambda *args: saved)
    response = scan.client.get("/quant/strategies/1/equity-curve")
    assert response.status_code == 200, response.text
    curve = response.json()["data"]
    direct = scan.backtest(scan.preview())
    assert curve["engine_version"] == direct["engine_version"] == "market-scan-v2"
    assert curve["points"] == direct["points"]
    assert [point["trade_date"] for point in curve["points"]] == DAYS[1:3]


@pytest.mark.parametrize("strategy_type", ["stock", "etf"])
def test_allowed_same_day_order_closes_and_counts_first_day_loss(scan, strategy_type):
    scan.rows["A"][1].update(close=9, low=9)
    preview = scan.preview(strategy_type, sell_offset_trading_days=1)
    assert preview["tradable_event_count"] == 1
    result = scan.backtest(preview)
    assert result["engine_version"] == "market-scan-v2"
    assert result["summary"]["executed_event_count"] == 1
    event, = result["matched_events"]
    assert event["buy_date"] == event["sell_date"] == DAYS[1]
    assert event["actual_buy_amount"] == 10_000
    assert event["actual_sell_amount"] == 9_000
    assert event["pnl_amount"] == -1_000
    assert result["max_drawdown_pct"] == pytest.approx(10)
    point, = result["points"]
    assert point["nav"] == 0.9 and point["position_value"] == 0


@pytest.mark.parametrize("buy,sell,executed", [
    ("open", "close", False), ("open", "open", True),
    ("close", "open", True), ("close", "close", True),
])
def test_only_cash_from_same_or_earlier_phase_is_available(scan, buy, sell, executed):
    scan.rows["B"] = quotes(signal=1)
    result = scan.backtest(scan.preview(buy_price_basis=buy, sell_price_basis=sell))
    first, second = result["matched_events"]
    assert first["executed"] and first["sell_date"] == second["buy_date"]
    assert second["executed"] is executed
    assert second["skip_reason"] == (None if executed else "insufficient_cash")
    assert [point["trade_date"] for point in result["points"]] == DAYS[1:4]
    assert result["points"][-1]["position_value"] == 0


def test_dynamic_exit_uses_end_of_scan_close_even_when_trigger_basis_is_open(scan):
    scan.rows["A"][-1].update(close=11, high=11)
    preview = scan.preview(
        sell_price_basis="open", sell_trigger={"enabled": True, "operator": "lt", "target": "ma-1"},
    )
    assert preview["matched_events"][0]["sell_reason"] == "fallback_end"
    result = scan.backtest(preview)
    assert result["matched_events"][0]["actual_sell_amount"] == 11_000
    assert result["points"][-1]["nav"] == pytest.approx(1.1)


@pytest.mark.parametrize("also_missing_b", [False, True])
def test_missing_valuation_on_exchange_day_stops_backtest_even_if_all_rows_absent(scan, also_missing_b):
    scan.rows["B"] = quotes()
    scan.rows["A"].pop(2)
    if also_missing_b:
        scan.rows["B"].pop(2)
    preview = scan.preview(initial_capital=20_000, sell_offset_trading_days=3)
    detail = scan.backtest(preview, status=400)
    assert "A" in detail and DAYS[2] in detail and "估值" in detail


@pytest.mark.parametrize("day,basis", [(1, "open"), (1, "close"), (2, "close")])
def test_missing_or_nonpositive_execution_and_valuation_quotes(scan, day, basis):
    preview = scan.preview()
    scan.rows["A"][day][basis] = 0
    detail = scan.backtest(preview, status=400)
    assert DAYS[day] in detail and "A" in detail


@pytest.mark.parametrize("day,basis,value", [(1, "open", None), (2, "close", float("nan"))])
def test_preview_does_not_offer_trades_with_invalid_execution_prices(scan, day, basis, value):
    scan.rows["A"][day][basis] = value
    preview = scan.preview()
    event, = preview["matched_events"]
    assert not event["tradable"] and event["disabled_reason"] == "买卖价格不可用"
    assert preview["tradable_event_count"] == 0


def test_missing_all_quotes_stops_selected_trade_but_not_excluded_trade(scan):
    preview = scan.preview()
    scan.rows.clear()
    assert DAYS[1] in scan.backtest(preview, status=400)
    result = scan.backtest(preview, excluded_event_ids=[preview["matched_events"][0]["event_id"]])
    assert result["summary"]["selected_event_count"] == 0
    assert result["points"] == []


def test_price_revision_expires_stale_snapshot_so_rescanning_picks_up_change(scan, monkeypatch):
    preview = scan.preview()
    result_id = preview["scan_result_id"]
    snapshot = quant.QuantService(None)._load_scan_result(result_id, 1)
    strategy = SimpleNamespace(
        strategy_engine="sequence", sequence_mode="market_scan", target_code="",
        updated_at=DAYS[0], **snapshot["normalized_payload"],
    )
    monkeypatch.setattr(quant.QuantService, "_get_owned_strategy", lambda *args: strategy)
    monkeypatch.setattr(quant.StockService, "list_daily_kline", lambda self, code: scan.rows[code])
    chart = f"/quant/strategies/1/target-chart?scan_result_id={result_id}&target_code=A"
    assert scan.client.get(chart).json()["data"]["candles"][2]["close"] == 10
    scan.rows["A"][2].update(close=11, high=11)
    assert "重新扫描" in scan.backtest(preview, status=400)
    scan.backtest(preview, status=404)
    assert scan.client.get(chart).status_code == 404
    refreshed = scan.preview()
    assert refreshed["scan_result_id"] == result_id
    assert scan.backtest(refreshed)["matched_events"][0]["actual_sell_amount"] == 11_000
    assert scan.client.get(chart).json()["data"]["candles"][2]["close"] == 11


@pytest.mark.parametrize("changes", [
    {"buy_amount_per_event": 12_000}, {"sell_offset_trading_days": 3},
    {"buy_offset_trading_days": 2}, {"buy_price_basis": "close"}, {"sell_price_basis": "open"},
    {"sell_trigger": {"enabled": True, "operator": "gt", "target": "ma-1"}}, {"board_filters": ["star"]},
])
def test_changed_event_parameters_require_new_scan(scan, changes):
    preview = scan.preview()
    assert "重新扫描" in scan.backtest(preview, status=400, scan_trade_config=changes)
    assert scan.backtest(preview)["summary"]["executed_event_count"] == 1


def test_capital_selection_pagination_and_ownership_are_independent_from_price_plan(scan):
    scan.rows["B"] = quotes()
    preview = scan.preview()
    result = scan.backtest(preview, scan_trade_config={"initial_capital": 20_000}, page=2, page_size=1)
    assert result["summary"]["executed_event_count"] == 2
    assert result["matched_events"][0]["target_code"] == "B"
    chosen = preview["matched_events"][1]["event_id"]
    result = scan.backtest(preview, use_all_events=False, selected_event_ids=[chosen])
    assert [e["executed"] for e in result["matched_events"]] == [False, True]
    scan.user.id = 2
    scan.backtest(preview, status=404)


def test_calendar_uses_full_covered_year_without_guessing_uncovered_years(monkeypatch):
    calendar = Mock(adhoc_holidays=[date(2026, 10, 7)])
    calendar.schedule.return_value.index = [SimpleNamespace(date=lambda: date(2026, 12, 31))]
    service = MarketCalendarService()
    monkeypatch.setattr(service, "_load_calendar", lambda name: calendar)
    assert service.cn_stock_session_dates(date(2026, 12, 30), date(2026, 12, 31)) == {"2026-12-31"}
    with pytest.raises(ValueError, match="未覆盖 2027"):
        service.cn_stock_session_dates(date(2026, 12, 31), date(2027, 1, 5))
    calendar.schedule.assert_called_once()
    monkeypatch.setattr(service, "_load_calendar", lambda name: None)
    with pytest.raises(ValueError, match="不可用"):
        service.cn_stock_session_dates(date(2026, 1, 5), date(2026, 1, 9))
