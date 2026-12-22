"""Technical indicators and deterministic snapshots in trading-day order."""

from math import sqrt
from .values import date_text, sort_candles, to_float


def calc_sma(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    rolling_sum = 0.0
    for index, value in enumerate(values):
        rolling_sum += value
        if index >= period:
            rolling_sum -= values[index - period]
        if index >= period - 1:
            result[index] = rolling_sum / period
    return result


def calc_sma_nullable(values: list[object], period: int) -> list[float | None]:
    if period <= 0:
        return [None] * len(values)
    result: list[float | None] = [None] * len(values)
    rolling_sum = 0.0
    valid_count = 0
    numeric_values = [to_float(value) for value in values]
    for index, value in enumerate(numeric_values):
        if value is not None:
            rolling_sum += value
            valid_count += 1
        if index >= period:
            dropped = numeric_values[index - period]
            if dropped is not None:
                rolling_sum -= dropped
                valid_count -= 1
        if index >= period - 1 and valid_count == period:
            result[index] = rolling_sum / period
    return result


def normalize_ma_periods(params: dict | None) -> list[int]:
    defaults = [5, 10, 20, 60]
    raw_periods = params.get("ma", {}).get("periods", defaults) if isinstance(params, dict) else defaults
    period_values = raw_periods if isinstance(raw_periods, list) else defaults
    normalized: list[int] = []
    for index, fallback in enumerate(defaults):
        try:
            value = int(period_values[index])
        except (IndexError, TypeError, ValueError):
            value = fallback
        normalized.append(value if value > 0 else fallback)
    return normalized


def calc_ma_bias(close_price: object, ma_value: object) -> float | None:
    close_value = to_float(close_price)
    ma_number = to_float(ma_value)
    if close_value is None or ma_number is None or ma_number <= 0:
        return None
    return (close_value - ma_number) / ma_number * 100


def calc_std(values: list[float], period: int, means: list[float | None]) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    for index in range(period - 1, len(values)):
        mean = means[index]
        if mean is None:
            continue
        variance_sum = 0.0
        for offset in range(index - period + 1, index + 1):
            diff = values[offset] - mean
            variance_sum += diff * diff
        result[index] = sqrt(variance_sum / period)
    return result


def calc_ema(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    multiplier = 2 / (period + 1)
    result = [values[0]]
    for value in values[1:]:
        result.append(value * multiplier + result[-1] * (1 - multiplier))
    return result


def calc_macd(values: list[float], fast: int, slow: int, signal: int) -> tuple[list[float | None], list[float | None], list[float | None]]:
    ema_fast = calc_ema(values, fast)
    ema_slow = calc_ema(values, slow)
    dif: list[float | None] = [None] * len(values)
    for index in range(len(values)):
        if index >= slow - 1:
            dif[index] = ema_fast[index] - ema_slow[index]

    dea: list[float | None] = [None] * len(values)
    seed_index = -1
    for index in range(slow - 1, len(dif)):
        slice_values = dif[index - signal + 1 : index + 1]
        if len(slice_values) == signal and all(value is not None for value in slice_values):
            dea[index] = sum(slice_values) / signal
            seed_index = index
            break

    if seed_index >= 0:
        multiplier = 2 / (signal + 1)
        for index in range(seed_index + 1, len(dif)):
            current_dif = dif[index]
            previous_dea = dea[index - 1]
            if current_dif is None or previous_dea is None:
                continue
            dea[index] = current_dif * multiplier + previous_dea * (1 - multiplier)

    histogram: list[float | None] = [None] * len(values)
    for index in range(len(values)):
        if dif[index] is None or dea[index] is None:
            continue
        histogram[index] = 2 * (dif[index] - dea[index])

    return dif, dea, histogram


def calc_kdj(
    candles: list[dict],
    period: int,
    k_smoothing: int,
    d_smoothing: int,
) -> tuple[list[float | None], list[float | None], list[float | None]]:
    k_values: list[float | None] = [None] * len(candles)
    d_values: list[float | None] = [None] * len(candles)
    j_values: list[float | None] = [None] * len(candles)
    previous_k = 50.0
    previous_d = 50.0

    for index in range(period - 1, len(candles)):
        window = candles[index - period + 1 : index + 1]
        highest_high = max(item["high"] for item in window)
        lowest_low = min(item["low"] for item in window)
        denominator = highest_high - lowest_low
        rsv = 50.0 if denominator == 0 else ((candles[index]["close"] - lowest_low) / denominator) * 100
        current_k = ((k_smoothing - 1) * previous_k + rsv) / k_smoothing
        current_d = ((d_smoothing - 1) * previous_d + current_k) / d_smoothing
        current_j = 3 * current_k - 2 * current_d
        k_values[index] = current_k
        d_values[index] = current_d
        j_values[index] = current_j
        previous_k = current_k
        previous_d = current_d

    return k_values, d_values, j_values


def calc_wr(candles: list[dict], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(candles)
    for index in range(period - 1, len(candles)):
        window = candles[index - period + 1 : index + 1]
        highest_high = max(item["high"] for item in window)
        lowest_low = min(item["low"] for item in window)
        denominator = highest_high - lowest_low
        result[index] = 0.0 if denominator == 0 else ((highest_high - candles[index]["close"]) / denominator) * 100
    return result


def calc_rsi(values: list[float], period: int) -> list[float | None]:
    result: list[float | None] = [None] * len(values)
    if len(values) <= period:
        return result

    gain_sum = 0.0
    loss_sum = 0.0
    for index in range(1, period + 1):
        change = values[index] - values[index - 1]
        if change >= 0:
            gain_sum += change
        else:
            loss_sum += abs(change)

    average_gain = gain_sum / period
    average_loss = loss_sum / period
    result[period] = 100.0 if average_loss == 0 else 100 - 100 / (1 + average_gain / average_loss)

    for index in range(period + 1, len(values)):
        change = values[index] - values[index - 1]
        gain = change if change > 0 else 0.0
        loss = abs(change) if change < 0 else 0.0
        average_gain = (average_gain * (period - 1) + gain) / period
        average_loss = (average_loss * (period - 1) + loss) / period
        result[index] = 100.0 if average_loss == 0 else 100 - 100 / (1 + average_gain / average_loss)

    return result


def build_stock_snapshots(params: dict, candles: list[dict]) -> list[dict]:
    sorted_candles = sort_candles(candles)
    if not sorted_candles:
        return []

    times = [item["trade_date"] for item in sorted_candles]
    closes = [item["close"] for item in sorted_candles]
    ma_periods = normalize_ma_periods(params)
    macd_params = params.get("macd", {})
    kdj_params = params.get("kdj", {})
    wr_params = params.get("wr", {})
    rsi_params = params.get("rsi", {})
    boll_params = params.get("boll", {})
    boll_period = int(boll_params.get("period", 20))
    boll_multiplier = float(boll_params.get("multiplier", 2))

    ma_values = [calc_sma(closes, period) for period in ma_periods]
    boll_middle = calc_sma(closes, boll_period)
    boll_std = calc_std(closes, boll_period, boll_middle)
    boll_upper = [
        middle + boll_multiplier * std if middle is not None and std is not None else None
        for middle, std in zip(boll_middle, boll_std)
    ]
    boll_lower = [
        middle - boll_multiplier * std if middle is not None and std is not None else None
        for middle, std in zip(boll_middle, boll_std)
    ]
    macd_dif, macd_dea, macd_hist = calc_macd(
        closes,
        int(macd_params.get("fast", 12)),
        int(macd_params.get("slow", 26)),
        int(macd_params.get("signal", 9)),
    )
    kdj_k, kdj_d, kdj_j = calc_kdj(
        sorted_candles,
        int(kdj_params.get("period", 9)),
        int(kdj_params.get("kSmoothing", 3)),
        int(kdj_params.get("dSmoothing", 3)),
    )
    wr_values = calc_wr(sorted_candles, int(wr_params.get("period", 14)))
    rsi_values = calc_rsi(closes, int(rsi_params.get("period", 14)))

    snapshots: list[dict] = []
    for index, trade_date in enumerate(times):
        snapshots.append(
            {
                "trade_date": trade_date,
                "close": closes[index],
                "high": sorted_candles[index]["high"],
                "low": sorted_candles[index]["low"],
                "values": {
                    "pct-chg": sorted_candles[index]["pct_chg"],
                    "turnover-rate": (
                        sorted_candles[index]["turnover_rate"] * 100
                        if sorted_candles[index].get("turnover_rate") is not None
                        else None
                    ),
                    "rsi": rsi_values[index],
                    "wr": wr_values[index],
                    "macd-dif": macd_dif[index],
                    "macd-dea": macd_dea[index],
                    "macd-histogram": macd_hist[index],
                    "kdj-k": kdj_k[index],
                    "kdj-d": kdj_d[index],
                    "kdj-j": kdj_j[index],
                    "ma-1": ma_values[0][index] if len(ma_values) > 0 else None,
                    "ma-2": ma_values[1][index] if len(ma_values) > 1 else None,
                    "ma-3": ma_values[2][index] if len(ma_values) > 2 else None,
                    "ma-4": ma_values[3][index] if len(ma_values) > 3 else None,
                    "target-ma-bias-1": calc_ma_bias(closes[index], ma_values[0][index] if len(ma_values) > 0 else None),
                    "target-ma-bias-2": calc_ma_bias(closes[index], ma_values[1][index] if len(ma_values) > 1 else None),
                    "target-ma-bias-3": calc_ma_bias(closes[index], ma_values[2][index] if len(ma_values) > 2 else None),
                    "target-ma-bias-4": calc_ma_bias(closes[index], ma_values[3][index] if len(ma_values) > 3 else None),
                    "boll-upper": boll_upper[index],
                    "boll-middle": boll_middle[index],
                    "boll-lower": boll_lower[index],
                },
            }
        )
    return snapshots


def build_sequence_snapshots(
    sorted_candles: list[dict], strategy_type: str, indicator_params: dict,
    breadth_by_date: dict, macro_by_date: dict,
) -> list[dict]:
    ma_values: list[list[float | None]] = []
    if strategy_type in {"stock", "etf"}:
        closes = [item["close"] for item in sorted_candles]
        ma_values = [calc_sma(closes, period) for period in normalize_ma_periods(indicator_params)]

    snapshots: list[dict] = []
    prior_max_high: float | None = None
    prior_max_close: float | None = None
    for index, candle in enumerate(sorted_candles):
        trade_date = candle["trade_date"]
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
                    "target-up-pct": candle.get("pct_chg") if to_float(candle.get("pct_chg")) and to_float(candle.get("pct_chg")) > 0 else None,
                    "target-down-pct": abs(to_float(candle.get("pct_chg"))) if to_float(candle.get("pct_chg")) and to_float(candle.get("pct_chg")) < 0 else None,
                    "market-breadth-up-pct": breadth_by_date.get(trade_date),
                    **(macro_by_date.get(date_text(trade_date), {})),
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
