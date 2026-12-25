"""Recover only collectors with date-addressable history and keyed upserts."""

from dataclasses import replace
from datetime import date

from app.core.config import settings
from app.models.scheduled_task import ScheduledTask
from app.services import official_daily
from app.services.task_service import (
    COLLECTION_DATA_PROBES,
    CollectionDataProbe,
    TaskRunPollingPending,
    TaskRunTerminalFailure,
    TaskService,
    _quoted_identifier,
)
from app.tasks.collector import run_daily_collection_request


def _probe(
    key: str, condition: str = "", *, distinct: str | None = None, index: int = 0,
) -> CollectionDataProbe:
    """Keep normal validation predicates, but query only the frozen day's index range."""
    base = COLLECTION_DATA_PROBES[key][index]
    where = f"AND {_quoted_identifier(base.date_column)} = :target_trade_date {base.where_sql}"
    return replace(
        base,
        where_sql=f"{where} AND ({condition})" if condition else where,
        distinct_count_column=distinct or base.distinct_count_column,
    )


# Each handler in stock_temp_service returns result.status and result.target_date.
# Do not infer recoverability from endpoint names or from HTTP success alone.
_PROBES = {
    "index_csi_dividend_daily": (
        _probe("index_csi_dividend_daily", f"{_quoted_identifier(settings.index_daily_close_column)} > 0"),
    ),
    "csi_tech_concentration_daily": (
        _probe("csi_tech_concentration_daily", f"{_quoted_identifier(settings.index_daily_amount_column)} > 0"),
    ),
    "exchange_option_stats_daily": (
        _probe(
            "exchange_option_stats_daily",
            "underlying_code IN ('510050','510300','510500','588000','588080') "
            "AND total_volume IS NOT NULL AND open_interest IS NOT NULL",
            distinct="underlying_code",
        ),
        _probe(
            "exchange_option_stats_daily",
            "underlying_code IN ('159901','159915','159919','159922') "
            "AND total_volume IS NOT NULL AND open_interest IS NOT NULL",
            distinct="underlying_code", index=1,
        ),
    ),
    "cn_risk_free_rate_daily": (
        _probe(
            "cn_risk_free_rate_daily",
            "tenor_code IN ('ON','1W','2W','1M','3M','6M','9M','1Y') "
            "AND rate_pct IS NOT NULL AND rate_decimal IS NOT NULL",
            distinct="tenor_code",
        ),
    ),
    "cn_bank_liquidity_daily": (
        _probe(
            "cn_bank_liquidity_daily",
            "fr001_pct IS NOT NULL AND fr007_pct IS NOT NULL "
            "AND fdr001_pct IS NOT NULL AND fdr007_pct IS NOT NULL "
            "AND reverse_repo_7d_policy_rate_pct IS NOT NULL "
            "AND reverse_repo_7d_policy_source_date <= :target_trade_date "
            "AND bank_bond_aaa_1y_yield_pct IS NOT NULL AND cgb_1y_yield_pct IS NOT NULL "
            "AND closing_repo_source_date = :target_trade_date",
        ),
    ),
    "cn_macro_daily": (_probe("cn_macro_daily"),),
    "margin_trading_daily": (
        _probe(
            "margin_trading_daily",
            "exchange IN ('SSE','SZSE','BSE') "
            "AND financing_balance IS NOT NULL AND financing_buy_amount IS NOT NULL",
            distinct="exchange",
        ),
    ),
    "a_share_turnover_concentration_daily": (_probe("a_share_turnover_concentration_daily"),),
    "hk_index_futures_daily": (
        _probe("hk_index_futures_daily", "close_price > 0", distinct="root_symbol"),
    ),
}


def can_backfill(collector_key: str) -> bool:
    return isinstance(collector_key, str) and (collector_key in _PROBES or collector_key == official_daily.KEY)


def _missing(service: TaskService, key: str, target_date: date) -> list[str]:
    missing = []
    for probe in _PROBES[key]:
        count, _ = service._collection_probe_snapshot(probe, target_date)
        if count < probe.minimum_rows:
            missing.append(f"{probe.label} {count}/{probe.minimum_rows}")
    return missing


def execute_backfill(service: TaskService, task: ScheduledTask, target_date: date) -> str:
    """Check committed data, request one historical collection if needed, then verify again."""
    key = (task.config_json or {}).get("collector_key")
    if task.task_type != "collection" or not can_backfill(key):
        raise TaskRunTerminalFailure("该任务未授权按历史日期自动补采，请人工复核。")
    if type(target_date) is not date or target_date > service._now().date():
        raise TaskRunTerminalFailure("缺少有效的原目标日期，取消自动补采。")
    definition = service._get_collection_definition(key)
    day = target_date.isoformat()
    label = f"{definition['label']}（{day}）"
    payload = {"target_date": day}
    if key == official_daily.KEY:
        service.db.rollback()
        audits = official_daily.coverage(service.db, target_date)
        if not all(v.active for v in audits.values()):
            raise TaskRunTerminalFailure(f"{label}缺目标日成交清单，停止自动补采。")
        if all(v.ready for v in audits.values()):
            return f"{label}已逐股复核原目标日数据，未重复采集。"
        payload["repair"] = True
    elif not _missing(service, key, target_date):
        return f"{label}原目标日数据已完整，未重复采集。"

    # execute_run committed its claim. End the read-only MySQL REPEATABLE READ
    # snapshot before waiting for the collector's independent transaction.
    service.db.rollback()
    try:
        response = run_daily_collection_request(
            collector_key=key, endpoint=definition["endpoint"], payload=payload,
            max_attempts=1,
        )
    except Exception as exc:
        raise TaskRunTerminalFailure(f"{label}补采请求失败，请核查上游处理结果。") from exc

    if not isinstance(response, dict):
        raise TaskRunTerminalFailure(f"{label}上游补采回执无效，请人工复核。")
    if response.get("status") == "deduplicated":
        raise TaskRunPollingPending(
            f"{label}已有同类采集正在执行，5 分钟后复核原目标日数据。",
            countdown_seconds=300,
        )
    if key == official_daily.KEY:
        return official_daily.verify(service.db, target_date, response, recovery=True)
    upstream = response.get("upstream_response")
    result = upstream.get("result") if isinstance(upstream, dict) else None
    if (
        response.get("status") != "ok"
        or response.get("collector_key") != key
        or response.get("upstream_status") != "SUCCESS"
        or not isinstance(upstream, dict)
        or upstream.get("status") != "SUCCESS"
        or upstream.get("task_name") != key
        or not isinstance(result, dict)
        or result.get("status") != "SUCCESS"
        or result.get("target_date") != day
    ):
        raise TaskRunTerminalFailure(f"{label}上游未确认原目标日采集成功，请人工复核。")
    missing = _missing(service, key, target_date)
    if missing:
        raise TaskRunTerminalFailure(f"{label}补采后原目标日仍不完整，{'、'.join(missing)}。")
    return f"{label}已按原目标日补采并通过入库复核。"
