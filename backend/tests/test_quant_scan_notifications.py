from datetime import date
from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.models.quant_strategy_config import QuantStrategyConfig
from app.services.quant_service import QuantService

BASIS = date(2026, 1, 8)


def strategy(**overrides):
    return QuantStrategyConfig(**{
        "id": 7, "owner_user_id": 2, "name": "扫描", "target_name": "全市场",
        "strategy_engine": "sequence", "sequence_mode": "market_scan",
        "strategy_type": "stock", "scan_start_date": date(2026, 1, 5),
        "scan_end_date": date(2026, 1, 12),
        "indicator_params": {"ma": {"periods": [2, 3, 4, 5]}},
        "buy_sequence_groups": [{"conditions": [
            {"series_key": "target-up-pct", "operator": "gt", "threshold": 1, "consecutive_days": 1}
        ]}],
        "scan_trade_config": {"buy_offset_trading_days": 1, "sell_offset_trading_days": 2},
        **overrides,
    })


def target(code, signal_day):
    return {
        "target_name": f"标的{code}", "board": "主板",
        "candles": [
            dict(trade_date=date(2026, 1, day), open=10, high=10, low=10, close=10,
                 pct_chg=2 if day == signal_day else 0)
            for day in (5, 6, 7, 8)
        ],
    }


def service_for(*items):
    db = MagicMock()
    db.query.return_value.filter.return_value.all.return_value = list(items)
    service = QuantService(db)
    service.stock_service = MagicMock()
    return service


@pytest.mark.parametrize("todays_hits", [0, 1, 102])
def test_scan_notification_uses_all_events_but_only_basis_day(todays_hits):
    service = service_for(strategy())
    rows = {str(i): target(i, 5) for i in range(100)}
    rows.update({str(i): target(i, 8) for i in range(100, 100 + todays_hits)})
    service.stock_service.list_stock_scan_universe.return_value = rows
    item, = service.list_strategy_notification_summaries([7], 2, BASIS)
    assert item["signal"] == ("blue" if todays_hits else None)
    assert item["latest_trade_date"] == BASIS.isoformat()
    if todays_hits:
        assert f"当日新命中 {todays_hits} 条" in item["note"]
        assert "标的100" in item["note"]
    else:
        assert item["signal_text"] == "无操作"
    assert service.stock_service.list_stock_scan_universe.call_args.kwargs["end_date"] == BASIS


def test_dynamic_exit_scan_never_reads_post_notification_candles():
    service = service_for(strategy(scan_trade_config={
        "sell_trigger": {"enabled": True, "operator": "gt", "target": "ma-1"},
    }))
    service.stock_service.list_stock_scan_universe.return_value = {"A": target("A", 8)}
    item, = service.list_strategy_notification_summaries([7], 2, BASIS)
    assert item["signal"] == "blue"
    assert service.stock_service.list_stock_scan_universe.call_args.kwargs["end_date"] == BASIS


@pytest.mark.parametrize("exit_mode, expected", [
    ("fixed_pending", None), ("fixed_sold", "blue"),
    ("dynamic_pending", None), ("dynamic_triggered_today", None),
    ("dynamic_sold", "blue"), ("dynamic_real_end", "blue"),
])
def test_notification_cutoff_does_not_create_an_artificial_exit(exit_mode, expected):
    settings = {"buy_offset_trading_days": 1, "sell_offset_trading_days": 2}
    if exit_mode.startswith("dynamic"):
        settings["sell_trigger"] = {"enabled": True, "operator": "gt", "target": "ma-1"}
    service = service_for(strategy(
        scan_trade_config=settings,
        scan_end_date=BASIS if exit_mode == "dynamic_real_end" else date(2026, 1, 12),
    ))
    row = target("A", 7 if exit_mode == "fixed_pending" else 6)
    row["candles"][-1]["pct_chg"] = 2
    if exit_mode == "dynamic_triggered_today":
        row["candles"][-1].update(close=11, high=11)
    if exit_mode == "dynamic_sold":
        row["candles"][-2].update(close=11, high=11)
    service.stock_service.list_stock_scan_universe.return_value = {"A": row}
    item, = service.list_strategy_notification_summaries([7], 2, BASIS)
    assert item["signal"] == expected
    assert item["signal_text"] == ("蓝" if expected else "无操作")
    assert service.stock_service.list_stock_scan_universe.call_args.kwargs["end_date"] == BASIS


@pytest.mark.parametrize("day,label", [(date(2026, 1, 2), "未开始"), (date(2026, 1, 13), "已结束")])
def test_outside_scan_window_does_not_resend_old_signal(day, label):
    service = service_for(strategy())
    item, = service.list_strategy_notification_summaries([7], 2, day)
    assert label in item["note"] and item["signal"] is None
    service.stock_service.list_stock_scan_universe.assert_not_called()


@pytest.mark.parametrize("invalid_date", [None, "invalid"])
def test_invalid_saved_dates_do_not_hide_other_strategies(invalid_date):
    service = service_for(strategy(scan_start_date=invalid_date), strategy(id=8))
    service.stock_service.list_stock_scan_universe.return_value = {"A": target("A", 8)}
    invalid, valid = service.list_strategy_notification_summaries([7, 8], 2, BASIS)
    assert invalid["signal_text"] == "数据不完整"
    assert "日期" in invalid["note"]
    assert valid["signal"] == "blue"


@pytest.mark.parametrize("missing", ["row", "price"])
def test_missing_basis_day_is_not_reported_as_no_match(missing):
    service = service_for(strategy())
    stale = target("A", 7)
    if missing == "row":
        stale["candles"].pop()
    else:
        stale["candles"][-1]["close"] = 0
    service.stock_service.list_stock_scan_universe.return_value = {"A": stale}
    item, = service.list_strategy_notification_summaries([7], 2, BASIS)
    assert item["signal_text"] == "数据不完整" and item["signal"] is None


@pytest.mark.parametrize("key", ["market-breadth-up-pct", "market-qvix", "market-emotion", "market-basis-main"])
def test_only_required_basis_market_indicators_are_checked(key):
    rule = {"series_key": key, "operator": "lt", "threshold": 2, "consecutive_days": 1}
    service = service_for(strategy(buy_sequence_groups=[{"conditions": [rule]}]))
    service.stock_service.list_stock_scan_universe.return_value = {"A": target("A", 8)}
    item, = service.list_strategy_notification_summaries([7], 2, BASIS)
    assert item["signal_text"] == "数据不完整" and key in item["note"]
    if key == "market-breadth-up-pct":
        service._load_sequence_breadth_values_by_date = lambda **kw: {BASIS.isoformat(): 0}
    else:
        value = 1 if key == "market-qvix" else 0
        service._load_sequence_market_macro_values_by_date = lambda *a, **kw: {BASIS.isoformat(): {key: value}}
    valid, = service.list_strategy_notification_summaries([7], 2, BASIS)
    assert valid["signal"] == "blue"


def test_scan_read_error_does_not_leak_details_or_suppress_later_strategies():
    service = service_for(strategy(), strategy(id=8))
    service.stock_service.list_stock_scan_universe.side_effect = [
        SQLAlchemyError("database internal details"), {"A": target("A", 8)},
    ]
    failed, valid = service.list_strategy_notification_summaries([7, 8], 2, BASIS)
    assert failed["signal_text"] == "数据不完整" and "internal details" not in failed["note"]
    assert valid["signal"] == "blue"
    service.db.rollback.assert_not_called()
