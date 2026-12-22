"""Scan lookbacks, executable lots, event selection and valuation."""

from collections.abc import Callable
from datetime import date, timedelta
from math import ceil, isfinite
from .equity import OPTIMIZATION_TOLERANCE
from .indicators import build_stock_snapshots, calc_ma_bias, calc_sma_nullable, normalize_ma_periods
from .portfolio import simulate_portfolio
from .rules import (
    SEQUENCE_STRATEGY_MARKET_MACRO_SERIES_KEYS,
    SEQUENCE_STRATEGY_MA_BIAS_SERIES_KEYS,
    SEQUENCE_STRATEGY_OPERATORS,
    SEQUENCE_STRATEGY_SERIES_KEYS,
    max_consecutive_days_in_groups,
    sequence_groups_require_ma_bias,
    sequence_operator_matches,
)
from .values import date_text, finite_float, normalize_threshold, position_bucket, round_metric, to_float


def resolve_scan_sell_trigger_lookback_days(indicator_params: dict, trade_config: dict) -> int:
    sell_trigger = trade_config.get("sell_trigger")
    if not isinstance(sell_trigger, dict) or not sell_trigger.get("enabled"):
        return 0
    target = str(sell_trigger.get("target") or "")
    if target.startswith("ma-"):
        try:
            period_index = int(target.split("-", 1)[1]) - 1
        except (IndexError, TypeError, ValueError):
            period_index = 0
        raw_periods = indicator_params.get("ma", {}).get("periods", [5, 10, 20, 60])
        period_values = raw_periods if isinstance(raw_periods, list) else [5, 10, 20, 60]
        try:
            period = int(period_values[period_index])
        except (IndexError, TypeError, ValueError):
            period = 60
    else:
        try:
            period = int(indicator_params.get("boll", {}).get("period", 20))
        except (TypeError, ValueError):
            period = 20
    return max(60, period * 4)


def resolve_sequence_ma_bias_lookback_days(groups: list[dict], indicator_params: dict) -> int:
    period_indexes: set[int] = set()
    for group in groups:
        for condition in group.get("conditions", []):
            series_key = str(condition.get("series_key", "")).strip()
            if series_key not in SEQUENCE_STRATEGY_MA_BIAS_SERIES_KEYS:
                continue
            try:
                period_indexes.add(int(series_key.rsplit("-", 1)[1]) - 1)
            except (IndexError, TypeError, ValueError):
                continue
    if not period_indexes:
        return 0
    ma_periods = normalize_ma_periods(indicator_params)
    selected_periods = [ma_periods[index] for index in period_indexes if 0 <= index < len(ma_periods)]
    if not selected_periods:
        return 0
    max_period = max(selected_periods)
    return max(60, max_period * 4)


def resolve_scan_query_start_date(
    start_date: date,
    buy_groups: list[dict],
    indicator_params: dict | None = None,
    trade_config: dict | None = None,
) -> date:
    max_days = max_consecutive_days_in_groups(buy_groups)
    sell_trigger_lookback = resolve_scan_sell_trigger_lookback_days(
        indicator_params or {},
        trade_config or {},
    )
    ma_bias_lookback = resolve_sequence_ma_bias_lookback_days(buy_groups, indicator_params or {})
    lookback_days = max(60, max_days * 5, sell_trigger_lookback, ma_bias_lookback)
    return start_date - timedelta(days=lookback_days)


def resolve_scan_lot_rule(strategy_type: str, board: str | None) -> dict | None:
    if strategy_type == "etf":
        return {"min_qty": 100, "step": 100, "mode": "multiple", "label": "ETF 100份起，100份递增"}
    normalized_board = str(board or "").strip()
    if not normalized_board:
        return None
    if "科创板" in normalized_board:
        return {"min_qty": 200, "step": 1, "mode": "after_minimum", "label": "科创板 200股起，200股以上每次 1 股"}
    if "北交所" in normalized_board or "北证" in normalized_board:
        return {"min_qty": 100, "step": 1, "mode": "after_minimum", "label": "北交所 100股起，100股以上每次 1 股"}
    if "主板" in normalized_board:
        return {"min_qty": 100, "step": 100, "mode": "multiple", "label": "主板 100股起，100股递增"}
    if "创业板" in normalized_board:
        return {"min_qty": 100, "step": 100, "mode": "multiple", "label": "创业板 100股起，100股递增"}
    return None


def round_up_lot_quantity(raw_quantity: float, lot_rule: dict) -> int | None:
    if raw_quantity <= 0:
        return None
    min_qty = int(lot_rule.get("min_qty") or 0)
    step = int(lot_rule.get("step") or 1)
    mode = str(lot_rule.get("mode") or "multiple")
    if mode == "after_minimum":
        return max(min_qty, int(ceil(raw_quantity)))
    return max(min_qty, int(ceil(raw_quantity / step) * step))


def is_valid_scan_lot_quantity(quantity: int | None, lot_rule: dict | None) -> bool:
    if quantity is None or lot_rule is None:
        return False
    min_qty = int(lot_rule.get("min_qty") or 0)
    step = int(lot_rule.get("step") or 1)
    mode = str(lot_rule.get("mode") or "multiple")
    if quantity < min_qty or step <= 0:
        return False
    if mode == "after_minimum":
        return (quantity - min_qty) % step == 0
    return quantity % step == 0


def resolve_scan_board_filter_key(board: object) -> str | None:
    normalized_board = str(board or "").strip()
    if not normalized_board:
        return None
    if "科创板" in normalized_board:
        return "star"
    if "北交所" in normalized_board or "北证" in normalized_board:
        return "bse"
    if "创业板" in normalized_board:
        return "chinext"
    if "主板" in normalized_board:
        return "main"
    return None


def scan_board_is_allowed(board: object, board_filters: list[str]) -> bool:
    if not board_filters:
        return True
    board_key = resolve_scan_board_filter_key(board)
    return board_key in set(board_filters)


def build_scan_snapshots(
    candles: list[dict],
    breadth_by_date: dict[str, float | None],
    *,
    initial_max_high: object = None,
    initial_max_close: object = None,
    macro_by_date: dict[str, dict[str, float]] | None = None,
    indicator_params: dict | None = None,
) -> list[dict]:
    snapshots: list[dict] = []
    prior_max_high = to_float(initial_max_high)
    prior_max_close = to_float(initial_max_close)
    macro_by_date = macro_by_date or {}
    ma_values: list[list[float | None]] = []
    if indicator_params is not None:
        closes = [candle.get("close") for candle in candles]
        ma_values = [calc_sma_nullable(closes, period) for period in normalize_ma_periods(indicator_params)]
    for index, candle in enumerate(candles):
        trade_date = date_text(candle.get("trade_date"))
        pct_chg = to_float(candle.get("pct_chg"))
        high_price = to_float(candle.get("high"))
        close_price = to_float(candle.get("close"))
        high_is_new_high = (
            high_price is not None and prior_max_high is not None and high_price > prior_max_high
        )
        close_is_new_high = (
            close_price is not None and prior_max_close is not None and close_price > prior_max_close
        )
        snapshots.append(
            {
                "trade_date": trade_date,
                "values": {
                    "target-up-pct": pct_chg if pct_chg is not None and pct_chg > 0 else None,
                    "target-down-pct": abs(pct_chg) if pct_chg is not None and pct_chg < 0 else None,
                    "market-breadth-up-pct": breadth_by_date.get(trade_date),
                    **macro_by_date.get(trade_date, {}),
                    "target-high-new-high": 1.0 if high_is_new_high else 0.0,
                    "target-close-new-high": 1.0 if close_is_new_high else 0.0,
                    "target-ma-bias-1": calc_ma_bias(close_price, ma_values[0][index] if len(ma_values) > 0 else None),
                    "target-ma-bias-2": calc_ma_bias(close_price, ma_values[1][index] if len(ma_values) > 1 else None),
                    "target-ma-bias-3": calc_ma_bias(close_price, ma_values[2][index] if len(ma_values) > 2 else None),
                    "target-ma-bias-4": calc_ma_bias(close_price, ma_values[3][index] if len(ma_values) > 3 else None),
                },
            }
        )
        if high_price is not None:
            prior_max_high = high_price if prior_max_high is None else max(prior_max_high, high_price)
        if close_price is not None:
            prior_max_close = close_price if prior_max_close is None else max(prior_max_close, close_price)
    return snapshots


def sequence_condition_cache_key(condition: dict) -> tuple[str, str, float, int] | None:
    series_key = str(condition.get("series_key", "")).strip()
    operator = str(condition.get("operator", "")).strip()
    threshold = normalize_threshold(condition.get("threshold"))
    consecutive_days = int(condition.get("consecutive_days") or 0)
    if (
        series_key not in SEQUENCE_STRATEGY_SERIES_KEYS
        or operator not in SEQUENCE_STRATEGY_OPERATORS
        or threshold is None
        or consecutive_days <= 0
    ):
        return None
    return (series_key, operator, float(threshold), consecutive_days)


def build_scan_group_hits(snapshots: list[dict], groups: list[dict]) -> list[list[int]]:
    if not snapshots or not groups:
        return [[] for _ in snapshots]

    condition_keys: dict[tuple[str, str, float, int], tuple[str, str, float, int]] = {}
    group_condition_keys: list[list[tuple[str, str, float, int]]] = []
    for group in groups:
        normalized_keys: list[tuple[str, str, float, int]] = []
        for condition in group.get("conditions", []):
            condition_key = sequence_condition_cache_key(condition)
            if condition_key is None:
                continue
            condition_keys[condition_key] = condition_key
            normalized_keys.append(condition_key)
        group_condition_keys.append(normalized_keys)

    if not condition_keys:
        return [[] for _ in snapshots]

    condition_matches: dict[tuple[str, str, float, int], list[bool]] = {}
    for condition_key in condition_keys:
        series_key, operator, threshold, consecutive_days = condition_key
        streak = 0
        matches = [False] * len(snapshots)
        for index, snapshot in enumerate(snapshots):
            value = snapshot.get("values", {}).get(series_key)
            is_match = sequence_operator_matches(value, operator, threshold)
            streak = streak + 1 if is_match else 0
            matches[index] = streak >= consecutive_days
        condition_matches[condition_key] = matches

    hit_indexes_by_snapshot: list[list[int]] = [[] for _ in snapshots]
    for group_index, normalized_keys in enumerate(group_condition_keys):
        if not normalized_keys:
            continue
        for index in range(len(snapshots)):
            if all(condition_matches[condition_key][index] for condition_key in normalized_keys):
                hit_indexes_by_snapshot[index].append(group_index + 1)
    return hit_indexes_by_snapshot


def matches_scan_sell_trigger_at(snapshot: dict | None, sell_trigger: dict | None) -> bool:
    if not snapshot or not isinstance(sell_trigger, dict) or not sell_trigger.get("enabled"):
        return False
    close_price = to_float(snapshot.get("close"))
    target_value = to_float(snapshot.get("values", {}).get(str(sell_trigger.get("target") or "")))
    operator = str(sell_trigger.get("operator") or "")
    if close_price is None or target_value is None:
        return False
    if operator == "gt":
        return close_price > target_value
    if operator == "lt":
        return close_price < target_value
    return False


def last_candle_index_on_or_before(candles: list[dict], end_date_text: str) -> int | None:
    last_index: int | None = None
    for index, candle in enumerate(candles):
        if date_text(candle.get("trade_date")) <= end_date_text:
            last_index = index
        else:
            break
    return last_index


def scan_execution_order(basis: object) -> int:
    return 0 if str(basis or "open").strip().lower() == "open" else 1


def scan_event_is_during_open_position(
    *,
    signal_rank: tuple[object, int],
    buy_rank: tuple[object, int],
    active_sell_rank: tuple[object, int] | None,
) -> bool:
    if active_sell_rank is None:
        return False
    if buy_rank <= active_sell_rank:
        return True
    return signal_rank < active_sell_rank


def build_market_scan_events(
    normalized_payload: dict, scan_universe: dict, breadth_by_date: dict, macro_by_date: dict,
    *, notification_date: date | None = None,
    size_order: Callable[[float, dict], int | None] = round_up_lot_quantity,
) -> tuple[dict, list[dict]]:
    for_notification = notification_date is not None
    cutoff = notification_date or normalized_payload["scan_end_date"]
    requires_ma_bias = sequence_groups_require_ma_bias(normalized_payload["buy_sequence_groups"])
    strategy_type = normalized_payload["strategy_type"]
    trade_config = normalized_payload["scan_trade_config"]
    board_filters = trade_config.get("board_filters") or []
    sell_trigger = trade_config.get("sell_trigger")
    uses_dynamic_sell = isinstance(sell_trigger, dict) and bool(sell_trigger.get("enabled"))
    buy_offset = int(trade_config["buy_offset_trading_days"])
    sell_offset = int(trade_config["sell_offset_trading_days"])
    buy_basis = str(trade_config["buy_price_basis"])
    sell_basis = str(trade_config["sell_price_basis"])
    scan_start_date_text = normalized_payload["scan_start_date"].isoformat()
    scan_end_date_text = cutoff.isoformat()

    if for_notification:
        market_values = {
            "market-breadth-up-pct": breadth_by_date.get(scan_end_date_text),
            **macro_by_date.get(scan_end_date_text, {}),
        }
        for group in normalized_payload["buy_sequence_groups"]:
            for condition in group["conditions"]:
                key = condition["series_key"]
                if key == "market-breadth-up-pct" or key in SEQUENCE_STRATEGY_MARKET_MACRO_SERIES_KEYS:
                    value = market_values.get(key)
                    if value is None or not isfinite(value):
                        raise ValueError(f"通知基准日缺少策略所需的市场指标（{key}）")

    matched_events: list[dict] = []
    has_basis_quotes = False

    for target_code, target_payload in sorted(scan_universe.items()):
        if strategy_type == "stock" and not scan_board_is_allowed(target_payload.get("board"), board_filters):
            continue
        target_candles = target_payload.get("candles") or []
        if not target_candles:
            continue
        if for_notification:
            if date_text(target_candles[-1]["trade_date"]) > scan_end_date_text:
                target_candles = [
                    row for row in target_candles if date_text(row["trade_date"]) <= scan_end_date_text
                ]
            if not target_candles or date_text(target_candles[-1]["trade_date"]) != scan_end_date_text:
                continue
            if (finite_float(target_candles[-1].get("close")) or 0) <= 0:
                continue
            has_basis_quotes = True
        snapshots = build_scan_snapshots(
            target_candles,
            breadth_by_date,
            initial_max_high=target_payload.get("history_max_high"),
            initial_max_close=target_payload.get("history_max_close"),
            macro_by_date=macro_by_date,
            indicator_params=normalized_payload["indicator_params"] if requires_ma_bias else None,
        )
        if not snapshots:
            continue
        hit_buy_groups_by_index = build_scan_group_hits(snapshots, normalized_payload["buy_sequence_groups"])
        indicator_snapshots_by_date = (
            {
                date_text(item.get("trade_date")): item
                for item in build_stock_snapshots(normalized_payload["indicator_params"], target_candles)
            }
            if uses_dynamic_sell
            else {}
        )
        fallback_sell_index = last_candle_index_on_or_before(target_candles, scan_end_date_text)
        board = target_payload.get("board")
        lot_rule = resolve_scan_lot_rule(strategy_type, board)
        active_sell_rank: tuple[int, int] | None = None
        for index, (snapshot, hit_buy_groups) in enumerate(zip(snapshots, hit_buy_groups_by_index, strict=False)):
            signal_date = date_text(snapshot["trade_date"])
            if signal_date < scan_start_date_text or signal_date > scan_end_date_text:
                continue
            if not hit_buy_groups:
                continue

            buy_index = index + buy_offset
            sell_index = index + sell_offset
            disabled_reason: str | None = None
            buy_date: str | None = None
            sell_date: str | None = None
            sell_trigger_date: str | None = None
            sell_reason: str | None = "trigger" if uses_dynamic_sell else "offset"
            buy_price: float | None = None
            sell_price: float | None = None
            planned_quantity: int | None = None
            planned_buy_amount: float | None = None
            tradable = True
            buy_rank: tuple[int, int] | None = None
            sell_rank: tuple[int, int] | None = None

            if buy_index >= len(target_candles):
                tradable = False
                disabled_reason = "买入日期不足"
            else:
                buy_candle = target_candles[buy_index]
                buy_date = date_text(buy_candle["trade_date"])
                buy_price = finite_float(buy_candle.get(buy_basis))
                buy_rank = (buy_index, scan_execution_order(buy_basis))

            if buy_rank is not None and scan_event_is_during_open_position(
                signal_rank=(index, 1),
                buy_rank=buy_rank,
                active_sell_rank=active_sell_rank,
            ):
                continue

            if tradable and uses_dynamic_sell:
                if fallback_sell_index is None:
                    tradable = False
                    disabled_reason = "扫描结束日前无可用卖出价格"
                elif buy_index > fallback_sell_index:
                    tradable = False
                    disabled_reason = "买入执行日超过扫描结束日"
                else:
                    trigger_start_index = buy_index if buy_basis == "open" else buy_index + 1
                    trigger_index: int | None = None
                    for cursor in range(trigger_start_index, fallback_sell_index + 1):
                        cursor_date = date_text(target_candles[cursor].get("trade_date"))
                        if matches_scan_sell_trigger_at(
                            indicator_snapshots_by_date.get(cursor_date),
                            sell_trigger,
                        ):
                            trigger_index = cursor
                            break

                    if trigger_index is not None:
                        sell_trigger_date = date_text(target_candles[trigger_index].get("trade_date"))
                        sell_reason = "trigger"
                        execution_index = trigger_index + 1
                        if execution_index >= len(target_candles):
                            tradable = False
                            disabled_reason = "缺少次日卖出执行价"
                        else:
                            sell_candle = target_candles[execution_index]
                            sell_date = date_text(sell_candle.get("trade_date"))
                            sell_price = finite_float(sell_candle.get(sell_basis))
                    else:
                        sell_reason = "fallback_end"
                        sell_candle = target_candles[fallback_sell_index]
                        sell_date = date_text(sell_candle.get("trade_date"))
                        sell_price = finite_float(sell_candle.get("close"))
            elif tradable and sell_index >= len(target_candles):
                tradable = False
                disabled_reason = "卖出日期不足"
            elif tradable:
                sell_candle = target_candles[sell_index]
                sell_date = date_text(sell_candle.get("trade_date"))
                sell_price = finite_float(sell_candle.get(sell_basis))

            if for_notification and buy_rank is not None and lot_rule and (buy_price or 0) > 0:
                # The observation cutoff is not the strategy's liquidation date.
                # A prior entry with no exit yet suppresses subsequent signals
                # for this target through the close of the notification day.
                if sell_date is None or (
                    sell_reason == "fallback_end" and cutoff < normalized_payload["scan_end_date"]
                ):
                    break

            if tradable and buy_date and sell_date:
                if uses_dynamic_sell and sell_reason == "fallback_end":
                    sell_rank = (fallback_sell_index if fallback_sell_index is not None else -1, 1)
                elif uses_dynamic_sell:
                    sell_rank = (
                        next(
                            (
                                cursor
                                for cursor, candle in enumerate(target_candles)
                                if date_text(candle.get("trade_date")) == sell_date
                            ),
                            -1,
                        ),
                        scan_execution_order(sell_basis),
                    )
                else:
                    sell_rank = (sell_index, scan_execution_order(sell_basis))
                if buy_rank is not None and sell_rank <= buy_rank:
                    tradable = False
                    disabled_reason = "卖出执行时点必须晚于买入"

            if tradable and ((buy_price or 0) <= 0 or (sell_price or 0) <= 0):
                tradable = False
                disabled_reason = "买卖价格不可用"

            if tradable and lot_rule is None:
                tradable = False
                disabled_reason = "无法根据 board 判断最小交易单位"

            if tradable and buy_price and lot_rule is not None:
                raw_quantity = float(trade_config["buy_amount_per_event"]) / buy_price
                planned_quantity = size_order(raw_quantity, lot_rule)
                if planned_quantity is None:
                    tradable = False
                    disabled_reason = "无法计算合法买入数量"
                elif not is_valid_scan_lot_quantity(planned_quantity, lot_rule):
                    tradable = False
                    disabled_reason = f"买入数量不符合交易单位：{lot_rule['label']}"
                else:
                    planned_buy_amount = round_metric(planned_quantity * buy_price)

            matched_events.append(
                {
                    "event_id": f"{strategy_type}:{target_code}:{signal_date}",
                    "target_type": strategy_type,
                    "target_code": target_code,
                    "target_name": target_payload.get("target_name") or target_code,
                    "signal_date": signal_date,
                    "buy_date": buy_date,
                    "sell_date": sell_date,
                    "sell_trigger_date": sell_trigger_date,
                    "sell_reason": sell_reason,
                    "hit_buy_groups": hit_buy_groups,
                    "tradable": tradable,
                    "disabled_reason": disabled_reason,
                    "board": board,
                    "lot_rule": lot_rule["label"] if lot_rule else None,
                    "buy_price": round_metric(buy_price) if buy_price is not None else None,
                    "sell_price": round_metric(sell_price) if sell_price is not None else None,
                    "planned_quantity": planned_quantity,
                    "planned_buy_amount": planned_buy_amount,
                }
            )
            if tradable and sell_rank is not None:
                active_sell_rank = sell_rank

    if for_notification and not has_basis_quotes:
        raise ValueError("通知基准日缺少扫描范围内的行情")
    matched_events.sort(key=lambda item: (item["signal_date"], item["target_code"], item["event_id"]))
    return normalized_payload, matched_events


def simulate_market_scan_backtest(
    *,
    session_dates: Callable[[date, date], set[str]],
    normalized_payload: dict,
    matched_events: list[dict],
    use_all_events: bool,
    excluded_event_ids: list[str] | None,
    selected_event_ids: list[str] | None,
    candles_by_target: dict[str, list[dict]],
) -> dict:
    excluded_id_set = {str(item).strip() for item in (excluded_event_ids or []) if str(item).strip()}
    explicit_selected_id_set = (
        {str(item).strip() for item in (selected_event_ids or []) if str(item).strip()}
        if not use_all_events
        else None
    )
    candidate_execution_events: list[dict] = []
    execution_events: list[dict] = []
    output_events: list[dict] = []
    trade_config = normalized_payload["scan_trade_config"]
    initial_capital = float(trade_config["initial_capital"])

    for event in matched_events:
        event_copy = dict(event)
        default_selected = bool(event_copy.get("tradable")) and event_copy["event_id"] not in excluded_id_set
        is_selected = default_selected if use_all_events else event_copy["event_id"] in (explicit_selected_id_set or set())
        event_copy["selected"] = is_selected
        event_copy["executed"] = False
        event_copy["skip_reason"] = None
        event_copy["actual_quantity"] = None
        event_copy["actual_buy_amount"] = None
        event_copy["actual_sell_amount"] = None
        event_copy["pnl_amount"] = None
        event_copy["return_pct"] = None
        output_events.append(event_copy)
        if is_selected and event_copy.get("tradable"):
            candidate_execution_events.append(event_copy)

    candidate_execution_events.sort(
        key=lambda item: (
            item["buy_date"],
            scan_execution_order(normalized_payload["scan_trade_config"]["buy_price_basis"]),
            item["target_code"],
            item["event_id"],
        )
    )
    active_sell_rank_by_target: dict[str, tuple[str, int]] = {}
    for event in candidate_execution_events:
        target_code = str(event.get("target_code") or "")
        buy_date = str(event.get("buy_date") or "")
        sell_date = str(event.get("sell_date") or "")
        if not target_code or not buy_date or not sell_date:
            event["skip_reason"] = "invalid_trade_plan"
            continue
        buy_rank = (buy_date, scan_execution_order(normalized_payload["scan_trade_config"]["buy_price_basis"]))
        signal_rank = (str(event.get("signal_date") or buy_date), 1)
        sell_basis = (
            "close"
            if str(event.get("sell_reason") or "") == "fallback_end"
            else str(normalized_payload["scan_trade_config"]["sell_price_basis"])
        )
        sell_rank = (sell_date, scan_execution_order(sell_basis))
        if sell_rank <= buy_rank:
            event["skip_reason"] = "invalid_trade_plan"
            continue
        if scan_event_is_during_open_position(
            signal_rank=signal_rank,
            buy_rank=buy_rank,
            active_sell_rank=active_sell_rank_by_target.get(target_code),
        ):
            event["skip_reason"] = "duplicate_open_position"
            continue
        execution_events.append(event)
        active_sell_rank_by_target[target_code] = sell_rank

    # 扫描仅支持境内股票与 ETF。盘中已清仓的事件无需检查跨日行情。
    overnight = [event for event in execution_events if event["buy_date"] < event["sell_date"]]
    sessions = set()
    if overnight:
        sessions = session_dates(
            date.fromisoformat(min(event["buy_date"] for event in overnight)),
            date.fromisoformat(max(event["sell_date"] for event in overnight)),
        )
    fills, balances = simulate_portfolio(
        execution_events,
        trade_config,
        candles_by_target,
        sessions,
        cash_tolerance=OPTIMIZATION_TOLERANCE,
    )
    for event in execution_events:
        event.update(fills[event["event_id"]])

    points: list[dict] = []
    peak_nav = initial_capital
    max_drawdown_pct = 0.0
    for trade_date, cash, position_value in balances:
        nav = cash + position_value
        position_pct = max(min((position_value / nav) if nav > 0 else 0.0, 1.0), 0.0)
        points.append(
            {
                "trade_date": trade_date,
                "nav": nav / initial_capital if initial_capital > 0 else 0.0,
                "benchmark_nav": None,
                "signal": None,
                "close_price": None,
                "position_value": round_metric(position_value),
                "position_pct": position_pct,
                "position_bucket": position_bucket(position_pct),
            }
        )
        peak_nav = max(peak_nav, nav)
        if peak_nav > 0:
            max_drawdown_pct = max(max_drawdown_pct, (peak_nav - nav) / peak_nav * 100)

    normalized_last_nav = points[-1]["nav"] if points else 1.0
    cumulative_return_pct = (normalized_last_nav - 1) * 100 if points else 0.0
    if len(points) >= 2:
        start_dt = date.fromisoformat(points[0]["trade_date"])
        end_dt = date.fromisoformat(points[-1]["trade_date"])
        days_span = max((end_dt - start_dt).days, 0)
        if days_span > 0 and normalized_last_nav > 0:
            annualized_return_pct = ((normalized_last_nav ** (365 / days_span)) - 1) * 100
        else:
            annualized_return_pct = cumulative_return_pct
    else:
        annualized_return_pct = cumulative_return_pct if points else 0.0

    executed_event_count = sum(1 for event in output_events if event.get("executed"))
    skipped_event_count = sum(
        1
        for event in output_events
        if event.get("selected") and event.get("tradable") and not event.get("executed")
    )

    return {
        "matched_events": output_events,
        "cumulative_return_pct": cumulative_return_pct,
        "annualized_return_pct": annualized_return_pct,
        "max_drawdown_pct": max_drawdown_pct,
        "points": points,
        "summary": {
            "matched_event_count": len(matched_events),
            "tradable_event_count": sum(1 for event in matched_events if event.get("tradable")),
            "selected_event_count": sum(1 for event in output_events if event.get("selected")),
            "executed_event_count": executed_event_count,
            "skipped_event_count": skipped_event_count,
        },
    }
