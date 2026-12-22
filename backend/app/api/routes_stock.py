from datetime import date, datetime

import httpx
from celery import Task
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps.auth import get_current_user, require_non_guest_user
from app.core.config import settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import ApiResponse, DeletedResult
from app.schemas.collection import ForexCollectResult, TaskStatusResult, TaskSubmitResult
from app.schemas.stock import (
    CollectTaskPayload,
    DbStatusResponse,
    IndexDashboardResponse,
    FuturesBasisPointResponse,
    IndexEmotionPointResponse,
    IndexBreadthPointResponse,
    MarketOptionResponse,
    NetPositionSeriesResponse,
    NetPositionTablesResponse,
    HfqCollectTaskPayload,
    QuantSequenceScanBacktestPayload,
    QuantSequenceScanBacktestResponse,
    QuantSequenceScanEventPageResponse,
    QuantSequenceScanPreviewPayload,
    QuantSequenceScanPreviewResponse,
    QuantSequenceScanTargetHitsResponse,
    QuantEquityCurveResponse,
    QuantOptionTradeResultResponse,
    QuantRiskDashboardResponse,
    QuantRiskEvidenceResponse,
    QuantStrategyConfigResponse,
    QuantStrategyTargetChartResponse,
    QuantStrategySendPayload,
    QuantStrategySavePayload,
    StockCandle,
    StockMetaResponse,
    StockSymbolResponse,
)
from app.services.quant_service import QuantService
from app.services.stock_service import StockService
from app.services.task_idempotency_service import (
    CollectDispatchUnconfirmed,
    CollectRequestConflict,
    TaskIdempotencyService,
)
from app.tasks.collector import collect_stock_data, collect_stock_hfq_data, run_forex_collection_request

router = APIRouter()


def _serialize_task_result(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, BaseException):
        return {
            "type": value.__class__.__name__,
            "message": str(value),
        }
    if isinstance(value, dict):
        return {str(key): _serialize_task_result(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_serialize_task_result(item) for item in value]
    return str(value)


@router.get("/db-status", response_model=ApiResponse[DbStatusResponse])
def get_db_status(db: Session = Depends(get_db)):
    service = StockService(db)
    status = service.connection_status()
    return ApiResponse(data=DbStatusResponse.model_validate(status))


@router.get("/meta", response_model=ApiResponse[StockMetaResponse])
def get_stock_meta(db: Session = Depends(get_db)):
    service = StockService(db)
    return ApiResponse(
        data=StockMetaResponse(table_name=settings.stock_table_name, column_mapping=service.available_mapping())
    )


@router.get("/symbols", response_model=ApiResponse[list[StockSymbolResponse]])
def get_symbols(
    limit: int = Query(default=200, ge=1, le=5000),
    keyword: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    symbols = service.search_symbols(limit=limit, keyword=keyword)
    return ApiResponse(data=[StockSymbolResponse.model_validate(item) for item in symbols])


@router.get("/index-emotions", response_model=ApiResponse[list[IndexEmotionPointResponse]])
def get_index_emotions(
    start_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    items = service.list_excel_index_emotions(start_date=start_date)
    return ApiResponse(data=[IndexEmotionPointResponse.model_validate(item) for item in items])


@router.get("/index-futures-basis", response_model=ApiResponse[list[FuturesBasisPointResponse]])
def get_index_futures_basis(db: Session = Depends(get_db)):
    service = StockService(db)
    items = service.list_index_futures_basis()
    return ApiResponse(data=[FuturesBasisPointResponse.model_validate(item) for item in items])


@router.get("/quant/index-breadth", response_model=ApiResponse[list[IndexBreadthPointResponse]])
def get_index_breadth(db: Session = Depends(get_db)):
    service = QuantService(db)
    items = service.list_index_breadth()
    return ApiResponse(data=[IndexBreadthPointResponse.model_validate(item) for item in items])


@router.get("/quant/index-dashboard", response_model=ApiResponse[IndexDashboardResponse])
def get_index_dashboard(
    index_code: str = Query(..., min_length=1),
    mode: str = Query(default="recent"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    market: str = Query(default="cn", min_length=2, max_length=8),
    db: Session = Depends(get_db),
):
    service = QuantService(db)
    try:
        item = service.get_index_dashboard(
            index_code=index_code,
            mode=mode,
            start_date=start_date,
            end_date=end_date,
            market=market,
        )
    except ValueError as exc:
        detail = str(exc)
        status_code = 400 if "mode" in detail else 404
        raise HTTPException(status_code=status_code, detail=detail) from exc
    except (SQLAlchemyError, RedisError) as exc:
        raise HTTPException(status_code=503, detail="指数看板暂时无法读取，请稍后重试") from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return ApiResponse(data=IndexDashboardResponse.model_validate(item))


@router.get("/quant/risk-dashboard", response_model=ApiResponse[QuantRiskDashboardResponse])
def get_quant_risk_dashboard(
    index_code: str = Query(default="sh000852", min_length=6, max_length=16),
    mode: str = Query(default="default"),
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
    _current_user: User = Depends(require_non_guest_user),
):
    service = QuantService(db)
    try:
        item = service.get_risk_dashboard(
            index_code=index_code,
            mode=mode,
            start_date=start_date,
            end_date=end_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return ApiResponse(data=QuantRiskDashboardResponse.model_validate(item))


@router.get(
    "/quant/risk-dashboard/evidence",
    response_model=ApiResponse[QuantRiskEvidenceResponse],
)
def get_quant_risk_dashboard_evidence(
    index_code: str = Query(default="sh000852", min_length=6, max_length=16),
    start_date: date = Query(...),
    end_date: date = Query(...),
    db: Session = Depends(get_db),
    _current_user: User = Depends(require_non_guest_user),
):
    service = QuantService(db)
    try:
        item = service.get_risk_dashboard_evidence(
            start_date,
            end_date,
            index_code=index_code,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=QuantRiskEvidenceResponse.model_validate(item))


@router.get("/quant/targets", response_model=ApiResponse[list[MarketOptionResponse]])
def get_quant_targets(
    target_type: str = Query(..., min_length=1, max_length=32),
    keyword: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    market: str = Query(default="cn", min_length=2, max_length=8),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    normalized_target_type = target_type.strip().lower()
    if normalized_target_type == "index":
        items = service.list_index_options(market=market)
        if keyword:
            key = keyword.strip().lower()
            items = [
                item
                for item in items
                if key in str(item.get("code", "")).lower() or key in str(item.get("name", "")).lower()
            ]
        items = items[:limit]
    elif normalized_target_type == "stock":
        items = [
            {"code": item["ts_code"], "name": item["stock_name"]}
            for item in service.search_symbols(limit=limit, keyword=keyword)
        ]
    elif normalized_target_type == "etf":
        items = service.search_etf_options(limit=limit, keyword=keyword)
    else:
        raise HTTPException(status_code=400, detail="unsupported target type")

    return ApiResponse(data=[MarketOptionResponse.model_validate(item) for item in items])


@router.get("/quant/strategies", response_model=ApiResponse[list[QuantStrategyConfigResponse]])
def get_quant_strategies(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    service = QuantService(db)
    items = service.list_strategies(current_user.id)
    return ApiResponse(data=[QuantStrategyConfigResponse.model_validate(item) for item in items])


@router.get("/quant/strategies/{strategy_id}", response_model=ApiResponse[QuantStrategyConfigResponse])
def get_quant_strategy(
    strategy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.get_strategy(strategy_id, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(data=QuantStrategyConfigResponse.model_validate(item))


@router.post("/quant/strategies", response_model=ApiResponse[QuantStrategyConfigResponse])
def create_quant_strategy(
    payload: QuantStrategySavePayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.create_strategy(payload.model_dump(), current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=QuantStrategyConfigResponse.model_validate(item))


@router.put("/quant/strategies/{strategy_id}", response_model=ApiResponse[QuantStrategyConfigResponse])
def update_quant_strategy(
    strategy_id: int,
    payload: QuantStrategySavePayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    payload_data = payload.model_dump()
    if "research_option_template" not in payload.model_fields_set:
        payload_data.pop("research_option_template", None)
    try:
        item = service.update_strategy(strategy_id, payload_data, current_user.id)
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if detail == "strategy not found" else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return ApiResponse(data=QuantStrategyConfigResponse.model_validate(item))


@router.delete("/quant/strategies/{strategy_id}", response_model=ApiResponse[DeletedResult])
def delete_quant_strategy(
    strategy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        service.delete_strategy(strategy_id, current_user.id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(data={"id": strategy_id, "status": "deleted"})


@router.post("/quant/strategies/{strategy_id}/send", response_model=ApiResponse[QuantStrategyConfigResponse])
def send_quant_strategy(
    strategy_id: int,
    payload: QuantStrategySendPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "root":
        raise HTTPException(status_code=403, detail="only root can send strategies")
    service = QuantService(db)
    try:
        item = service.send_strategy(strategy_id, current_user.id, payload.target_username)
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if detail == "strategy not found" else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return ApiResponse(data=QuantStrategyConfigResponse.model_validate(item))


@router.get("/quant/strategies/{strategy_id}/equity-curve", response_model=ApiResponse[QuantEquityCurveResponse])
def get_quant_strategy_equity_curve(
    strategy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.calculate_equity_curve(strategy_id, current_user.id)
    except (RuntimeError, SQLAlchemyError, RedisError) as exc:
        raise HTTPException(status_code=503, detail="回测数据暂时无法读取，请稍后重试") from exc
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if detail == "strategy not found" else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return ApiResponse(data=QuantEquityCurveResponse.model_validate(item))


@router.get(
    "/quant/strategies/{strategy_id}/target-chart",
    response_model=ApiResponse[QuantStrategyTargetChartResponse],
)
def get_quant_strategy_target_chart(
    strategy_id: int,
    scan_result_id: str | None = Query(default=None),
    target_code: str | None = Query(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.get_strategy_target_chart(
            strategy_id,
            current_user.id,
            scan_result_id=scan_result_id,
            target_code=target_code,
        )
    except (RuntimeError, SQLAlchemyError, RedisError) as exc:
        raise HTTPException(status_code=503, detail="标的行情暂时无法读取，请稍后重试") from exc
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if detail in {"strategy not found", "scan result not found", "scan target not found"} else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return ApiResponse(data=QuantStrategyTargetChartResponse.model_validate(item))


@router.get(
    "/quant/strategies/{strategy_id}/option-trades",
    response_model=ApiResponse[QuantOptionTradeResultResponse],
)
def get_quant_strategy_option_trades(
    strategy_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.calculate_research_option_trades(strategy_id, current_user.id)
    except (RuntimeError, SQLAlchemyError) as exc:
        raise HTTPException(status_code=503, detail="回测数据暂时无法读取，请稍后重试") from exc
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if detail in {"strategy not found", "option trade template not configured"} else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return ApiResponse(data=QuantOptionTradeResultResponse.model_validate(item))


@router.post("/quant/sequence/scan-preview", response_model=ApiResponse[QuantSequenceScanPreviewResponse])
def preview_quant_sequence_scan(
    payload: QuantSequenceScanPreviewPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.preview_market_scan(payload.model_dump(), current_user.id)
    except (SQLAlchemyError, RedisError) as exc:
        raise HTTPException(status_code=503, detail="扫描数据暂时无法读取，请稍后重试") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ApiResponse(data=QuantSequenceScanPreviewResponse.model_validate(item))


@router.get("/quant/sequence/scan-results/{scan_result_id}/events", response_model=ApiResponse[QuantSequenceScanEventPageResponse])
def get_quant_sequence_scan_events(
    scan_result_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.get_market_scan_events(scan_result_id, current_user.id, page=page, page_size=page_size)
    except (SQLAlchemyError, RedisError) as exc:
        raise HTTPException(status_code=503, detail="扫描结果暂时无法读取，请稍后重试") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(data=QuantSequenceScanEventPageResponse.model_validate(item))


@router.get(
    "/quant/sequence/scan-results/{scan_result_id}/targets/{target_code}",
    response_model=ApiResponse[QuantSequenceScanTargetHitsResponse],
)
def get_quant_sequence_scan_target_hits(
    scan_result_id: str,
    target_code: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        item = service.get_market_scan_target_hits(scan_result_id, target_code, current_user.id)
    except (SQLAlchemyError, RedisError) as exc:
        raise HTTPException(status_code=503, detail="扫描结果暂时无法读取，请稍后重试") from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(data=QuantSequenceScanTargetHitsResponse.model_validate(item))


@router.post("/quant/sequence/scan-backtest", response_model=ApiResponse[QuantSequenceScanBacktestResponse])
def backtest_quant_sequence_scan(
    payload: QuantSequenceScanBacktestPayload,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    service = QuantService(db)
    try:
        # Omitted trade settings must inherit the preview, not the schema defaults.
        item = service.backtest_market_scan(payload.model_dump(exclude_unset=True), current_user.id)
    except (SQLAlchemyError, RedisError) as exc:
        raise HTTPException(status_code=503, detail="回测数据暂时无法读取，请稍后重试") from exc
    except ValueError as exc:
        detail = str(exc)
        status_code = 404 if detail == "scan result not found" else 400
        raise HTTPException(status_code=status_code, detail=detail) from exc
    return ApiResponse(data=QuantSequenceScanBacktestResponse.model_validate(item))


@router.get("/cffex/net-positions", response_model=ApiResponse[NetPositionTablesResponse])
def get_cffex_net_positions(
    trade_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    try:
        items = service.get_cffex_net_position_tables(trade_date=trade_date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return ApiResponse(data=NetPositionTablesResponse.model_validate(items))


@router.get("/cffex/net-position-series", response_model=ApiResponse[NetPositionSeriesResponse])
def get_cffex_net_position_series(
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    items = service.get_cffex_net_position_series(start_date=start_date, end_date=end_date)
    return ApiResponse(data=NetPositionSeriesResponse.model_validate(items))


@router.get("/indexes/options", response_model=ApiResponse[list[MarketOptionResponse]])
def get_index_options(
    market: str = Query(default="cn", min_length=2, max_length=8),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    items = service.list_index_options(market=market)
    return ApiResponse(data=[MarketOptionResponse.model_validate(item) for item in items])


@router.get("/indexes/{index_code}/kline", response_model=ApiResponse[list[StockCandle]])
def get_index_kline(
    index_code: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    market: str = Query(default="cn", min_length=2, max_length=8),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    rows = service.list_index_daily_kline(index_code=index_code, market=market, start_date=start_date, end_date=end_date)
    return ApiResponse(data=[StockCandle.model_validate(row) for row in rows])


@router.get("/etfs/{etf_code}/kline", response_model=ApiResponse[list[StockCandle]])
def get_etf_kline(
    etf_code: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    rows = service.list_etf_daily_kline(etf_code=etf_code, start_date=start_date, end_date=end_date)
    return ApiResponse(data=[StockCandle.model_validate(row) for row in rows])


@router.get("/forex/options", response_model=ApiResponse[list[MarketOptionResponse]])
def get_forex_options(db: Session = Depends(get_db)):
    service = StockService(db)
    items = service.list_forex_options()
    return ApiResponse(data=[MarketOptionResponse.model_validate(item) for item in items])


@router.get("/forex/{symbol_code}/kline", response_model=ApiResponse[list[StockCandle]])
def get_forex_kline(
    symbol_code: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    rows = service.list_forex_daily_kline(symbol_code=symbol_code, start_date=start_date, end_date=end_date)
    return ApiResponse(data=[StockCandle.model_validate(row) for row in rows])


@router.post("/forex/{symbol_code}/collect", response_model=ApiResponse[ForexCollectResult])
def collect_forex_symbol(symbol_code: str, db: Session = Depends(get_db)):
    service = StockService(db)
    try:
        result = run_forex_collection_request(symbol_code=symbol_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (httpx.HTTPError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if result.get("status") != "ok":
        return ApiResponse(data=result)

    normalized_code = str(result.get("symbol_code") or symbol_code).strip().upper()
    service.clear_forex_cache(normalized_code)
    upstream_response = result.get("upstream_response")
    if isinstance(upstream_response, dict):
        return ApiResponse(data={**upstream_response, "requested_at": result.get("requested_at")})
    return ApiResponse(data=result)


@router.get("/{ts_code}/hfq-kline", response_model=ApiResponse[list[StockCandle]])
def get_hfq_kline(
    ts_code: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    rows = service.list_hfq_daily_kline(ts_code=ts_code, start_date=start_date, end_date=end_date)
    return ApiResponse(data=[StockCandle.model_validate(row) for row in rows])


@router.get("/{ts_code}/kline", response_model=ApiResponse[list[StockCandle]])
def get_kline(
    ts_code: str,
    start_date: date | None = Query(default=None),
    end_date: date | None = Query(default=None),
    db: Session = Depends(get_db),
):
    service = StockService(db)
    rows = service.list_daily_kline(ts_code=ts_code, start_date=start_date, end_date=end_date)
    return ApiResponse(data=[StockCandle.model_validate(row) for row in rows])


def _submit_collect_task(
    task: Task,
    user_id: int,
    payload: CollectTaskPayload | HfqCollectTaskPayload,
    idempotency_key: str | None,
):
    if idempotency_key is not None and not idempotency_key.strip():
        raise HTTPException(status_code=422, detail="Idempotency-Key 不能为空")
    code = payload.ts_code.strip().upper()
    if not code:
        raise HTTPException(status_code=422, detail="股票代码不能为空")
    if payload.start_date and payload.end_date and payload.start_date > payload.end_date:
        raise HTTPException(status_code=422, detail="开始日期不能晚于结束日期")
    code_field = "stock_code" if task is collect_stock_hfq_data else "ts_code"
    kwargs = {
        code_field: code,
        "start_date": payload.start_date.isoformat() if payload.start_date else None,
        "end_date": payload.end_date.isoformat() if payload.end_date else None,
    }
    try:
        return ApiResponse(data=TaskIdempotencyService(user_id, task).submit(idempotency_key, kwargs))
    except CollectRequestConflict as exc:
        raise HTTPException(status_code=409, detail="同一请求键对应的采集参数不同") from exc
    except (RedisError, CollectDispatchUnconfirmed) as exc:
        task_id = exc.task_id if isinstance(exc, CollectDispatchUnconfirmed) else None
        detail = "暂时无法确认采集任务投递状态"
        if idempotency_key:
            detail += "，请稍后使用原请求键重试"
        raise HTTPException(
            status_code=503, detail=detail, headers={"X-Task-ID": task_id} if task_id else None,
        ) from exc


@router.post("/collect", response_model=ApiResponse[TaskSubmitResult])
def submit_collect_task(
    payload: CollectTaskPayload,
    idempotency_key: str | None = Header(default=None, max_length=128),
    current_user: User = Depends(get_current_user),
):
    return _submit_collect_task(collect_stock_data, current_user.id, payload, idempotency_key)


@router.post("/hfq-collect", response_model=ApiResponse[TaskSubmitResult])
def submit_hfq_collect_task(
    payload: HfqCollectTaskPayload,
    idempotency_key: str | None = Header(default=None, max_length=128),
    current_user: User = Depends(get_current_user),
):
    return _submit_collect_task(collect_stock_hfq_data, current_user.id, payload, idempotency_key)


def _collect_task_status(task: Task, user_id: int, task_id: str):
    try:
        if not TaskIdempotencyService(user_id, task).owns(task_id):
            raise HTTPException(status_code=404, detail="采集任务不存在或已过期")
        result = task.AsyncResult(task_id)
        return ApiResponse(
            data={
                "task_id": task_id,
                "state": result.state,
                "result": _serialize_task_result(result.result) if result.ready() else None,
                "traceback": result.traceback if result.failed() else None,
            }
        )
    except RedisError as exc:
        raise HTTPException(status_code=503, detail="暂时无法读取采集状态") from exc


@router.get("/collect/{task_id}", response_model=ApiResponse[TaskStatusResult])
def collect_task_status(task_id: str, current_user: User = Depends(get_current_user)):
    return _collect_task_status(collect_stock_data, current_user.id, task_id)


@router.get("/hfq-collect/{task_id}", response_model=ApiResponse[TaskStatusResult])
def hfq_collect_task_status(task_id: str, current_user: User = Depends(get_current_user)):
    return _collect_task_status(collect_stock_hfq_data, current_user.id, task_id)
