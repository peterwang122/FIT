"""Verify committed exchange quotes, independently of the collector's counters."""

import json
import math
import re
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text

from app.core.config import settings
from app.services.task_service import TaskRunPartial, TaskRunTerminalFailure, _quoted_identifier

KEY = "stock_exchange_official_daily"
MARKETS = {"sh": "沪市", "sz": "深市"}
A_SHARE = re.compile(r"(?:sh(?:60|68)|sz(?:00|30))[0-9]{4}")
PRICE = ("open_price", "high_price", "low_price", "close_price", "volume", "turnover_amount")
METRICS = ("total_market_value", "circulating_market_value", "total_share_capital",
           "circulating_share_capital", "turnover_rate")
SZ_FIELDS = ("now_sjzz", "now_ltsz", "now_zgb", "now_ltgb", "now_hsl", "now_syl")


@dataclass(frozen=True)
class Counts:
    active: int
    prices: int
    complete: int
    missing_prices: tuple[str, ...]
    missing_metrics: tuple[str, ...]

    @property
    def ready(self):
        return self.active > 0 and not self.missing_prices and not self.missing_metrics


def _decode(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _numeric(value):
    try:
        return math.isfinite(float(str(value).replace(",", "")))
    except ValueError:
        return False


def _check(row, day):
    bar = _decode(row["raw_trading_json"])
    raw = _decode(row["raw_metrics_json"])
    code = row["stock_code"]
    sh = row["exchange"] == "SH"
    compact = day.replace("-", "")
    if (row["prefixed_code"].lower() != row["exchange"].lower() + code
            or not all(_numeric(row[k]) for k in PRICE) or float(row["close_price"]) <= 0):
        return False, False
    if sh:
        price = (isinstance(bar, dict) and bar.get("TX_DATE") == compact
                 and bar.get("SEC_CODE") == code and bar.get("DATE_TYPE") == "D")
        verified = (isinstance(raw, dict) and row["data_source"] == "sse_official_daily"
                    and raw.get("TX_DATE") == compact and raw.get("SEC_CODE") == code
                    and (_numeric(row["pe_rate"]) or raw.get("PE_RATE") == "-"))
    else:
        price = (isinstance(bar, list) and len(bar) >= 9 and bar[0] == day
                 and all(_numeric(bar[i]) for i in (1, 2, 3, 4, 7, 8)))
        raw = raw if isinstance(raw, dict) else {}
        blocks = raw.get("data")
        values = {}
        if isinstance(blocks, list):
            for block in blocks:
                if isinstance(block, dict):
                    values.update(block)
        verified = (row["data_source"] == "szse_official_daily" and _numeric(row["pe_rate"])
                    and str(raw.get("lastDate")).split(" ")[0].split("T")[0] == day
                    and all(_numeric(values.get(k)) for k in SZ_FIELDS))
    return price, price and verified and all(_numeric(row[k]) for k in METRICS)


def coverage(db, target: date) -> dict[str, Counts]:
    # The spot table determines expected codes only. It cannot supply official values.
    day = target.isoformat()
    params = {"day": day}
    active = {code.lower() for code in db.execute(text(f"""
        SELECT prefixed_code FROM {_quoted_identifier(settings.stock_table_name)}
        WHERE trade_date=:day AND data_source='stock_zh_a_spot' AND turnover_amount>0
    """), params).scalars() if code and A_SHARE.fullmatch(code.lower())}
    rows = db.execute(text(f"""
        SELECT exchange, stock_code, prefixed_code, data_source, {", ".join(PRICE + METRICS)},
               pe_rate, raw_trading_json, raw_metrics_json
        FROM {_quoted_identifier(settings.stock_exchange_official_daily_table_name)}
        WHERE trade_date=:day AND exchange IN ('SH','SZ')
    """), params).mappings()
    expected, prices, done = active.copy(), set(), set()
    for row in rows:
        code = row["prefixed_code"].lower()
        if not code.startswith(row["exchange"].lower()):
            raise TaskRunTerminalFailure(f"{day} 官网记录交易所与代码不符 {code}")
        expected.add(code)
        has_price, complete = _check(row, day)
        if has_price:
            prices.add(code)
        if complete:
            done.add(code)

    def market(m, codes):
        return tuple(sorted(k for k in codes if k.startswith(m)))

    return {m: Counts(len(market(m, active)), len(market(m, prices)), len(market(m, done)),
                      market(m, expected - prices), market(m, prices - done)) for m in MARKETS}


def verify(db, target: date, response, *, recovery=False) -> str:
    day = target.isoformat()
    upstream = response.get("upstream_response") if isinstance(response, dict) else None
    result = upstream.get("result") if isinstance(upstream, dict) else None
    if not (isinstance(result, dict) and response.get("collector_key") == KEY
            and response.get("status") == "ok" and response.get("upstream_status") == "SUCCESS"
            and upstream.get("task_name") == KEY and upstream.get("status") == "SUCCESS"
            and result.get("target_date") == day and result.get("status") in ("SUCCESS", "PARTIAL")
            and all(isinstance(result.get(m), dict) for m in MARKETS)):
        raise TaskRunTerminalFailure(f"{day} 沪深官网采集回执无效或目标日期不符。")

    # Release the pre-request REPEATABLE READ snapshot before auditing committed writes.
    db.rollback()
    audits = coverage(db, target)
    messages = [f"{day} 沪深官网{'补采' if recovery else '采集'}"]
    failed = result["status"] != "SUCCESS"
    paused = False
    for market, label in MARKETS.items():
        counts = audits[market]
        report = result[market]
        detail = f"{label}价格 {counts.prices}，指标完整 {counts.complete}"
        pacing = report.get("pacing")
        if isinstance(pacing, dict) and pacing.get("rps_cap") is not None:
            detail += (f"，每秒上限 {pacing['rps_cap']}，峰值 {pacing.get('peak_1s', '-')}"
                       f"，降速 {pacing.get('slowdowns', 0)} 次，耗时 {pacing.get('elapsed_s', '-')} 秒")
        if not counts.active:
            detail += "，缺目标日成交清单"
        for name, missing in (("缺价格", counts.missing_prices), ("缺指标", counts.missing_metrics)):
            if missing:
                detail += f"，{name} {len(missing)}（{'、'.join(missing[:4])}）"
        if report.get("row_count") != counts.complete or report.get("price_count") != counts.prices:
            detail += "，回执与入库数量不一致"
            failed = True
        for name, key in (("未见成交待核实", "unverified_count"), ("复用价格", "price_reused"),
                          ("原始回包修复", "local_repairs"), ("采集异常", "failed_count")):
            if report.get(key):
                detail += f"，{name} {report[key]}"
        if report.get("stopped_reason"):
            detail += f"，请求已暂停 {report['stopped_reason']}"
            paused = True
        failed |= not counts.ready or bool(report.get("failed_count") or report.get("unresolved_count"))
        messages.append(detail)
    summary = "。".join(messages) + "。"
    if paused:
        raise TaskRunPartial(summary + "为避免重复请求，暂停自动重试。")
    if failed:
        raise TaskRunTerminalFailure(summary + "未通过完整性复核。")
    return summary + "已通过入库复核。"
