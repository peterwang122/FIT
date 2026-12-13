from datetime import date
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import SQLAlchemyError

from app.api.routes_stock import router
from app.db.session import get_db
from app.services import quant_service as quant

DAYS = [date(2026, 1, d) for d in (5, 6, 7, 8)]


@pytest.fixture
def dashboard(monkeypatch):
    db = MagicMock()
    service = quant.QuantService(db)
    service._resolve_index_option = lambda *_: {"code": "sh000300", "name": "沪深300"}
    service._resolve_recent_index_start_date = lambda *_: DAYS[2]
    service._ensure_index_dashboard_table_ready = lambda: None
    service._index_dashboard_column_names = lambda: set()
    service._load_basis_contract_roll_markers = lambda *a, **kw: {}
    service._load_cn_market_fear_greed_rows = lambda **kw: []
    service._load_cn_baifenwei_fear_greed_rows = lambda **kw: []
    service.stock_service = MagicMock()
    service.stock_service.list_index_qvix_daily_data.return_value = []
    db.execute.return_value.mappings.return_value.all.return_value = [
        dict(trade_date=day, emotion_value=value, main_basis=0, month_basis=0,
             up_count=2, total_count=4, up_ratio_pct=50)
        for day, value in zip(DAYS, (0, None, 50, 8))
    ]

    def candles(*, start_date=None, end_date=None, **kwargs):
        return [dict(trade_date=d, open=10, close=10, high=10, low=10)
                for d in DAYS if (start_date or date.min) <= d <= (end_date or date.max)]

    service.stock_service.list_index_daily_kline.side_effect = candles
    cache = {}
    monkeypatch.setattr(quant.redis_client, "get", cache.get)
    monkeypatch.setattr(quant.redis_client, "set", lambda k, v, **kw: cache.update({k: v}))
    return service, cache


@pytest.mark.parametrize("first,second", [("recent", "full"), ("full", "recent")])
def test_end_only_cache_is_independent_of_request_order(dashboard, first, second):
    service, cache = dashboard
    for mode in (first, second, first, second):
        result = service.get_index_dashboard("sh000300", mode=mode, end_date=DAYS[-1])
        assert result["range_mode"] == "window"
        assert len(result["candles"]) == (2 if mode == "recent" else 4)
    assert len(cache) == 2
    assert service.stock_service.list_index_daily_kline.call_count == 2
    service._resolve_recent_index_start_date = lambda *_: DAYS[1]
    assert len(service.get_index_dashboard("sh000300", mode="recent", end_date=DAYS[-1])["candles"]) == 3


def test_zero_and_missing_emotion_remain_distinct_on_dashboard_and_strategy(dashboard):
    service, _ = dashboard
    result = service.get_index_dashboard("sh000300", mode="full")
    values = {p["trade_date"]: p["value"] for p in result["emotion_points"]}
    assert values == {DAYS[0]: 0, DAYS[2]: 50, DAYS[3]: 8}
    snapshots = service._build_index_snapshots(
        "sh000300", "沪深300", {}, result["candles"], required_filter_keys={"emotion"}
    )
    assert [row["values"]["emotion"] for row in snapshots] == [0, None, 50, 8]


@pytest.mark.parametrize("mode", ["recent", "full"])
def test_dashboard_read_failure_is_not_cached_as_empty(dashboard, monkeypatch, mode):
    service, cache = dashboard
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: service.db
    monkeypatch.setattr("app.api.routes_stock.QuantService", lambda _db: service)
    if mode == "recent":
        del service._resolve_recent_index_start_date
    service.db.execute.side_effect = SQLAlchemyError("database internal details")
    with TestClient(app) as client:
        path = f"/quant/index-dashboard?index_code=sh000300&mode={mode}"
        failure = client.get(path)
        assert failure.status_code == 503
        assert "database internal details" not in failure.text
        assert not cache
        service.db.execute.side_effect = None
        service._resolve_recent_index_start_date = lambda *_: DAYS[0]
        recovered = client.get(path)
        assert recovered.status_code == 200
        assert recovered.json()["data"]["emotion_points"][0]["value"] == 0
        assert len(cache) == 1


def test_empty_precomputed_result_is_not_a_storage_failure(dashboard):
    service, _ = dashboard
    service.db.execute.return_value.mappings.return_value.all.return_value = []
    assert service.get_index_dashboard("sh000300", mode="full")["emotion_points"] == []
