"""Snapshot and sequence condition evaluation. No strategy persistence."""

from .values import normalize_threshold, to_float


SEQUENCE_STRATEGY_SERIES_KEYS = [
    "market-breadth-up-pct",
    "market-emotion",
    "market-qvix",
    "market-basis-main",
    "target-up-pct",
    "target-down-pct",
    "target-high-new-high",
    "target-close-new-high",
    "target-ma-bias-1",
    "target-ma-bias-2",
    "target-ma-bias-3",
    "target-ma-bias-4",
]


SEQUENCE_STRATEGY_NEW_HIGH_SERIES_KEYS = {
    "target-high-new-high",
    "target-close-new-high",
}


SEQUENCE_STRATEGY_MA_BIAS_SERIES_KEYS = {
    "target-ma-bias-1",
    "target-ma-bias-2",
    "target-ma-bias-3",
    "target-ma-bias-4",
}


SEQUENCE_STRATEGY_OPERATORS = {"gt", "gte", "lt", "lte"}


SEQUENCE_STRATEGY_MARKET_MACRO_SERIES_KEYS = {
    "market-emotion",
    "market-qvix",
    "market-basis-main",
}


def sequence_operator_matches(value: object, operator: str, threshold: float) -> bool:
    numeric_value = to_float(value)
    if numeric_value is None:
        return False
    if operator == "gt":
        return numeric_value > threshold
    if operator == "gte":
        return numeric_value >= threshold
    if operator == "lt":
        return numeric_value < threshold
    if operator == "lte":
        return numeric_value <= threshold
    return False


def normalize_sequence_groups(raw_groups: object) -> list[dict]:
    if not isinstance(raw_groups, list):
        return []

    normalized_groups: list[dict] = []
    allowed_series_keys = set(SEQUENCE_STRATEGY_SERIES_KEYS)
    for raw_group in raw_groups:
        if not isinstance(raw_group, dict):
            continue
        raw_conditions = raw_group.get("conditions")
        if not isinstance(raw_conditions, list):
            continue

        conditions: list[dict] = []
        for raw_condition in raw_conditions:
            if not isinstance(raw_condition, dict):
                continue
            series_key = str(raw_condition.get("series_key", "")).strip()
            if series_key in SEQUENCE_STRATEGY_NEW_HIGH_SERIES_KEYS:
                conditions.append(
                    {
                        "series_key": series_key,
                        "operator": "gt",
                        "threshold": 0.0,
                        "consecutive_days": 1,
                    }
                )
                continue
            operator = str(raw_condition.get("operator", "")).strip()
            threshold = normalize_threshold(raw_condition.get("threshold"))
            consecutive_days = raw_condition.get("consecutive_days")
            try:
                consecutive_days_value = int(consecutive_days)
            except (TypeError, ValueError):
                consecutive_days_value = 0
            if (
                series_key not in allowed_series_keys
                or operator not in SEQUENCE_STRATEGY_OPERATORS
                or threshold is None
                or consecutive_days_value <= 0
            ):
                continue
            conditions.append(
                {
                    "series_key": series_key,
                    "operator": operator,
                    "threshold": threshold,
                    "consecutive_days": consecutive_days_value,
                }
            )

        if conditions:
            normalized_groups.append({"conditions": conditions})

    return normalized_groups


def get_sequence_groups(strategy: object, side: str) -> list[dict]:
    raw_groups = getattr(strategy, f"{side}_sequence_groups", None)
    return normalize_sequence_groups(raw_groups)


def sequence_group_hit_indexes(snapshots: list[dict], index: int, groups: list[dict]) -> list[int]:
    matches: list[int] = []
    for group_index, group in enumerate(groups):
        if matches_sequence_group_at(snapshots, index, group):
            matches.append(group_index + 1)
    return matches


def max_consecutive_days_in_groups(groups: list[dict]) -> int:
    max_days = 0
    for group in groups:
        for condition in group.get("conditions", []):
            try:
                max_days = max(max_days, int(condition.get("consecutive_days") or 0))
            except (TypeError, ValueError):
                continue
    return max_days


def sequence_groups_require_breadth(groups: list[dict]) -> bool:
    for group in groups:
        for condition in group.get("conditions", []):
            if str(condition.get("series_key", "")).strip() == "market-breadth-up-pct":
                return True
    return False


def sequence_groups_require_market_macro(groups: list[dict]) -> bool:
    for group in groups:
        for condition in group.get("conditions", []):
            if str(condition.get("series_key", "")).strip() in SEQUENCE_STRATEGY_MARKET_MACRO_SERIES_KEYS:
                return True
    return False


def sequence_groups_require_full_price_history(groups: list[dict]) -> bool:
    for group in groups:
        for condition in group.get("conditions", []):
            if str(condition.get("series_key", "")).strip() in SEQUENCE_STRATEGY_NEW_HIGH_SERIES_KEYS:
                return True
    return False


def sequence_groups_require_ma_bias(groups: list[dict]) -> bool:
    for group in groups:
        for condition in group.get("conditions", []):
            if str(condition.get("series_key", "")).strip() in SEQUENCE_STRATEGY_MA_BIAS_SERIES_KEYS:
                return True
    return False


def matches_sequence_condition_at(snapshots: list[dict], index: int, condition: dict) -> bool:
    consecutive_days = int(condition.get("consecutive_days") or 0)
    if consecutive_days <= 0 or index - consecutive_days + 1 < 0:
        return False

    series_key = str(condition.get("series_key", "")).strip()
    operator = str(condition.get("operator", "")).strip()
    threshold = normalize_threshold(condition.get("threshold"))
    if series_key not in SEQUENCE_STRATEGY_SERIES_KEYS or operator not in SEQUENCE_STRATEGY_OPERATORS or threshold is None:
        return False

    start_index = index - consecutive_days + 1
    for cursor in range(start_index, index + 1):
        value = snapshots[cursor].get("values", {}).get(series_key)
        if not sequence_operator_matches(value, operator, threshold):
            return False
    return True


def matches_sequence_group_at(snapshots: list[dict], index: int, group: dict) -> bool:
    conditions = group.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        return False
    return all(matches_sequence_condition_at(snapshots, index, condition) for condition in conditions)


def build_sequence_signal_map(strategy: object, snapshots: list[dict]) -> dict[str, str]:
    buy_groups = get_sequence_groups(strategy, "buy")
    sell_groups = get_sequence_groups(strategy, "sell")
    signal_map: dict[str, str] = {}
    for index, snapshot in enumerate(snapshots):
        is_buy = any(matches_sequence_group_at(snapshots, index, group) for group in buy_groups)
        is_sell = any(matches_sequence_group_at(snapshots, index, group) for group in sell_groups)
        if is_buy and is_sell:
            signal_map[snapshot["trade_date"]] = "purple"
        elif is_buy:
            signal_map[snapshot["trade_date"]] = "blue"
        elif is_sell:
            signal_map[snapshot["trade_date"]] = "red"
    return signal_map


def normalize_rule_groups(raw_groups: object, allowed_keys: list[str]) -> list[dict]:
    if not isinstance(raw_groups, list):
        return []

    allowed_key_set = set(allowed_keys)
    allowed_tracks = {"boll-upper", "boll-middle", "boll-lower"}
    normalized_groups: list[dict] = []

    for raw_group in raw_groups:
        if not isinstance(raw_group, dict):
            continue
        raw_conditions = raw_group.get("conditions")
        if not isinstance(raw_conditions, list):
            continue

        conditions: list[dict] = []
        for raw_condition in raw_conditions:
            if not isinstance(raw_condition, dict):
                continue
            condition_type = str(raw_condition.get("type", "")).strip()
            operator = str(raw_condition.get("operator", "")).strip()
            if operator not in {"gt", "gte", "lt", "lte", "episode_start"}:
                continue

            if condition_type == "numeric":
                field = str(raw_condition.get("field", "")).strip()
                value = normalize_threshold(raw_condition.get("value"))
                if field not in allowed_key_set or value is None:
                    continue
                conditions.append(
                    {
                        "type": "numeric",
                        "field": field,
                        "operator": operator,
                        "value": value,
                    }
                )
                continue

            if condition_type == "boll":
                if operator == "episode_start":
                    continue
                mode = str(raw_condition.get("mode", "")).strip()
                track = str(raw_condition.get("track", "")).strip()
                if mode not in {"close", "intraday"} or track not in allowed_tracks:
                    continue
                conditions.append(
                    {
                        "type": "boll",
                        "mode": mode,
                        "operator": operator,
                        "track": track,
                    }
                )

        if conditions:
            normalized_groups.append({"conditions": conditions})

    return normalized_groups


def legacy_filters_to_rule_groups(filters: object, boll_filter: object, allowed_keys: list[str]) -> list[dict]:
    if not isinstance(filters, dict):
        filters = {}
    if not isinstance(boll_filter, dict):
        boll_filter = {}

    allowed_key_set = set(allowed_keys)
    allowed_tracks = {"boll-upper", "boll-middle", "boll-lower"}
    conditions: list[dict] = []

    for key, threshold in filters.items():
        if key not in allowed_key_set or not isinstance(threshold, dict):
            continue
        gt_value = normalize_threshold(threshold.get("gt"))
        lt_value = normalize_threshold(threshold.get("lt"))
        if gt_value is not None:
            conditions.append({"type": "numeric", "field": key, "operator": "gt", "value": gt_value})
        if lt_value is not None:
            conditions.append({"type": "numeric", "field": key, "operator": "lt", "value": lt_value})

    for operator, key_name in (("gt", "gt"), ("lt", "lt")):
        track = boll_filter.get(key_name)
        if track in allowed_tracks:
            conditions.append({"type": "boll", "mode": "close", "operator": operator, "track": track})

    for operator, key_name in (("gt", "intraday_gt"), ("lt", "intraday_lt")):
        track = boll_filter.get(key_name)
        if track in allowed_tracks:
            conditions.append({"type": "boll", "mode": "intraday", "operator": operator, "track": track})

    return [{"conditions": conditions}] if conditions else []


def get_rule_groups(strategy: object, color: str, allowed_keys: list[str]) -> list[dict]:
    raw_groups = getattr(strategy, f"{color}_filter_groups", None)
    if isinstance(raw_groups, list) and raw_groups:
        return normalize_rule_groups(raw_groups, allowed_keys)
    filters = getattr(strategy, f"{color}_filters", None)
    boll_filter = getattr(strategy, f"{color}_boll_filter", None)
    return legacy_filters_to_rule_groups(filters, boll_filter, allowed_keys)


def matches_rule_condition(
    snapshot: dict,
    condition: dict,
    allowed_keys: list[str],
    previous_snapshots: list[dict] | None = None,
) -> bool:
    condition_type = str(condition.get("type", "")).strip()
    operator = str(condition.get("operator", "")).strip()

    if condition_type == "numeric":
        field = str(condition.get("field", "")).strip()
        if field not in allowed_keys:
            return False
        value = snapshot["values"].get(field)
        threshold = normalize_threshold(condition.get("value"))
        if value is None or threshold is None:
            return False
        if operator == "episode_start":
            previous_values = [
                item.get("values", {}).get(field)
                for item in (previous_snapshots or [])[-3:]
            ]
            return (
                value >= threshold
                and len(previous_values) == 3
                and all(item is not None and item < threshold for item in previous_values)
            )
        if operator == "gt":
            return value > threshold
        if operator == "gte":
            return value >= threshold
        if operator == "lte":
            return value <= threshold
        return value < threshold

    if condition_type == "boll":
        track = str(condition.get("track", "")).strip()
        mode = str(condition.get("mode", "")).strip()
        reference_value = snapshot["values"].get(track)
        if reference_value is None:
            return False
        if mode == "close":
            close_value = snapshot.get("close")
            if close_value is None:
                return False
            if operator == "gt":
                return close_value > reference_value
            if operator == "gte":
                return close_value >= reference_value
            if operator == "lte":
                return close_value <= reference_value
            return close_value < reference_value
        if mode == "intraday":
            if operator in {"gt", "gte"}:
                high_value = snapshot.get("high")
                if high_value is None:
                    return False
                return high_value >= reference_value if operator == "gte" else high_value > reference_value
            low_value = snapshot.get("low")
            if low_value is None:
                return False
            return low_value <= reference_value if operator == "lte" else low_value < reference_value

    return False


def matches_rule_group(
    snapshot: dict,
    group: dict,
    allowed_keys: list[str],
    previous_snapshots: list[dict] | None = None,
) -> bool:
    conditions = group.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        return False
    return all(
        matches_rule_condition(snapshot, condition, allowed_keys, previous_snapshots)
        for condition in conditions
    )


def matches_rule_groups(
    snapshot: dict,
    groups: list[dict],
    allowed_keys: list[str],
    previous_snapshots: list[dict] | None = None,
) -> bool:
    if not groups:
        return False
    return any(
        matches_rule_group(snapshot, group, allowed_keys, previous_snapshots)
        for group in groups
    )


def rule_group_hit_indexes(
    snapshot: dict,
    groups: list[dict],
    allowed_keys: list[str],
    previous_snapshots: list[dict] | None = None,
) -> list[int]:
    return [
        group_index + 1
        for group_index, group in enumerate(groups)
        if matches_rule_group(snapshot, group, allowed_keys, previous_snapshots)
    ]


def snapshot_signals(snapshots: list[dict], blue_groups: list[dict], red_groups: list[dict],
                     allowed_keys: list[str]) -> dict[str, str]:
    signal_map: dict[str, str] = {}
    for index, snapshot in enumerate(snapshots):
        previous_snapshots = snapshots[max(0, index - 3):index]
        is_blue = matches_rule_groups(snapshot, blue_groups, allowed_keys, previous_snapshots)
        is_red = matches_rule_groups(snapshot, red_groups, allowed_keys, previous_snapshots)

        if is_blue and is_red:
            signal_map[snapshot["trade_date"]] = "purple"
        elif is_blue:
            signal_map[snapshot["trade_date"]] = "blue"
        elif is_red:
            signal_map[snapshot["trade_date"]] = "red"
    return signal_map
