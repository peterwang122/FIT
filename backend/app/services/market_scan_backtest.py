"""全市场扫描的资金和持仓模拟，只读取调用方提供的行情及交易日。"""

from collections import defaultdict
from math import isfinite
from typing import NamedTuple


ENGINE_VERSION = "market-scan-v2"


class DailyBalance(NamedTuple):
    trade_date: str
    cash: float
    position_value: float


class ScanPriceChanged(ValueError):
    """预览中的成交价与重读行情不一致，必须生成新快照。"""


def _price(candles: dict, code: str, day: str, basis: str) -> float:
    row = candles.get(code, {}).get(day, {})
    try:
        price = float(row.get(basis))
    except (ValueError, TypeError):
        price = 0.0
    if not isfinite(price) or price <= 0:
        label = "开盘价" if basis == "open" else "收盘价"
        raise ValueError(f"{code} 在 {day} 缺少有效{label}，无法完成回测估值，请核对行情。")
    return price


def _check_execution_price(candles: dict, event: dict, day: str, basis: str, side: str) -> None:
    code = event["target_code"]
    price = _price(candles, code, day, basis)
    # 扫描预览把价格保留至小数点后六位。
    if round(price, 6) != event[f"{side}_price"]:
        raise ScanPriceChanged(f"{code} 在 {day} 的行情与扫描预览不一致，请重新扫描。")


def simulate_portfolio(
    events: list[dict],
    trade_config: dict,
    candles_by_target: dict[str, list[dict]],
    session_dates: set[str],
    *,
    cash_tolerance: float,
) -> tuple[dict[str, dict], list[DailyBalance]]:
    """同一时点先卖后买，买单按标的与事件编号排序。返回成交明细及每日收盘余额。"""
    cash = float(trade_config["initial_capital"])
    buy_basis = trade_config["buy_price_basis"]
    buys = defaultdict(list)
    sells = defaultdict(list)
    spans: dict[str, tuple[str, str]] = {}
    for event in events:
        sell_basis = "close" if event.get("sell_reason") == "fallback_end" else trade_config["sell_price_basis"]
        buys[event["buy_date"], buy_basis].append(event)
        sells[event["sell_date"], sell_basis].append(event)
        code = event["target_code"]
        start, end = spans.get(code, (event["buy_date"], event["sell_date"]))
        spans[code] = min(start, event["buy_date"]), max(end, event["sell_date"])
    for group in buys.values():
        group.sort(key=lambda event: (event["target_code"], event["event_id"]))

    # 保留旧版各标的首买至末卖区间内的观测日，包括空仓和现金不足的时段。
    candles = {
        code: {
            row["trade_date"]: row for row in candles_by_target.get(code, [])
            if start <= row["trade_date"] <= end
        }
        for code, (start, end) in spans.items()
    }
    dates = {day for day, _ in buys} | {day for day, _ in sells}
    for rows in candles.values():
        dates.update(rows)

    fills: dict[str, dict] = {}
    positions: dict[str, dict] = {}
    balances = []
    # 即使所有标的在同一交易日都缺行情，也要验证这一天的持仓。
    for day in sorted(dates | session_dates):
        if not positions and day not in dates:
            continue
        for basis in ("open", "close"):
            for event in sells.get((day, basis), []):
                event_id = event["event_id"]
                if positions.pop(event_id, None) is None:
                    continue
                _check_execution_price(candles, event, day, basis, "sell")
                fill = fills[event_id]
                proceeds = fill["actual_quantity"] * event["sell_price"]
                cash += proceeds
                cost = fill["actual_buy_amount"]
                fill.update(
                    executed=True,
                    actual_sell_amount=round(proceeds, 6),
                    pnl_amount=round(proceeds - cost, 6),
                    return_pct=round((proceeds / cost - 1) * 100, 6),
                )

            for event in buys.get((day, basis), []):
                event_id = event["event_id"]
                cost = float(event.get("planned_buy_amount") or 0)
                quantity = int(event.get("planned_quantity") or 0)
                if not isfinite(cost) or cost <= 0 or quantity <= 0:
                    fills[event_id] = {"skip_reason": "invalid_trade_plan"}
                elif cost > cash + cash_tolerance:
                    fills[event_id] = {"skip_reason": "insufficient_cash"}
                else:
                    _check_execution_price(candles, event, day, basis, "buy")
                    cash -= cost
                    positions[event_id] = event
                    fills[event_id] = {"actual_quantity": quantity, "actual_buy_amount": round(cost, 6)}

        value = sum(
            fills[event_id]["actual_quantity"] * _price(candles, event["target_code"], day, "close")
            for event_id, event in positions.items()
        )
        balances.append(DailyBalance(day, cash, value))
    if positions:
        raise ValueError("扫描计划中存在未能平仓的事件，请重新扫描。")
    return fills, balances
