"""Price, date and numeric normalization shared by the quant engine."""

from math import isfinite


def date_text(value: object) -> str:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def to_float(value: object) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def positive_reciprocal(value: object) -> float | None:
    numeric_value = to_float(value)
    if numeric_value is None or not isfinite(numeric_value) or numeric_value <= 0:
        return None
    return 1 / numeric_value


def finite_float(value: object) -> float | None:
    numeric_value = to_float(value)
    if numeric_value is None or not isfinite(numeric_value):
        return None
    return numeric_value


def optional_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def sort_candles(candles: list[dict]) -> list[dict]:
    normalized: list[dict] = []
    for item in candles:
        open_price = to_float(item.get("open"))
        high_price = to_float(item.get("high"))
        low_price = to_float(item.get("low"))
        close_price = to_float(item.get("close"))
        if open_price is None or high_price is None or low_price is None or close_price is None:
            continue
        normalized.append(
            {
                "trade_date": date_text(item.get("trade_date")),
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close_price,
                "pct_chg": to_float(item.get("pct_chg")) or 0.0,
                "turnover_rate": to_float(item.get("turnover_rate")),
            }
        )
    return sorted(normalized, key=lambda item: item["trade_date"])


def normalize_threshold(value: object) -> float | None:
    return to_float(value)


def normalize_ratio(value: object) -> float:
    parsed = to_float(value)
    if parsed is None:
        return 1.0
    if parsed > 1:
        return max(min(parsed / 100, 1.0), 0.0)
    return max(min(parsed, 1.0), 0.0)


def position_bucket(position_pct: float) -> str:
    if position_pct <= 0:
        return "flat"
    if position_pct <= 0.25:
        return "light"
    if position_pct <= 0.5:
        return "medium"
    if position_pct <= 0.75:
        return "heavy"
    return "full"


def round_metric(value: float) -> float:
    return round(float(value), 6)
