"""Position sizing, equity curves and ratio search."""

from .values import date_text, position_bucket, round_metric


BUY_POSITION_SEARCH_RATIOS = [step / 100 for step in range(20, 101, 5)]


SELL_POSITION_SEARCH_RATIOS = [step / 100 for step in range(5, 101, 5)]


OPTIMIZATION_TOLERANCE = 1e-9


def simulate_equity_curve(
    *,
    filtered_prices: list[dict],
    signal_map: dict[str, str],
    pending_actions: dict[str, str],
    initial_close: float,
    buy_ratio: float,
    sell_ratio: float,
    execution_price_mode: str,
    include_signals: bool,
) -> dict:
    if not filtered_prices:
        return {
            "cumulative_return_pct": 0.0,
            "annualized_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "points": [],
        }

    cash = 1.0
    shares = 0.0
    points: list[dict] = []

    for row in filtered_prices:
        trade_date = date_text(row["trade_date"])
        action = pending_actions.get(trade_date)
        if execution_price_mode == "next_open":
            exec_price = float(row["open"])
        elif execution_price_mode == "next_close":
            exec_price = float(row["close"])
        elif execution_price_mode == "next_best":
            exec_price = float(row["low"] if action == "buy" else row["high"])
        else:
            exec_price = float(row["open"])

        if action == "buy" and exec_price > 0:
            nav_before_trade = cash + shares * exec_price
            current_position_ratio = (shares * exec_price / nav_before_trade) if nav_before_trade > 0 else 0.0
            delta_ratio = max(min(1.0 - current_position_ratio, buy_ratio), 0.0)
            invest_cash = min(cash, nav_before_trade * delta_ratio)
            if invest_cash > 0:
                shares += invest_cash / exec_price
                cash -= invest_cash
        elif action == "sell" and exec_price > 0:
            nav_before_trade = cash + shares * exec_price
            current_position_ratio = (shares * exec_price / nav_before_trade) if nav_before_trade > 0 else 0.0
            delta_ratio = max(min(current_position_ratio, sell_ratio), 0.0)
            sell_value = nav_before_trade * delta_ratio
            sell_shares = min(shares, sell_value / exec_price) if exec_price > 0 else 0.0
            if sell_shares > 0:
                shares -= sell_shares
                cash += sell_shares * exec_price

        close_price = float(row["close"])
        position_value = shares * close_price
        nav = cash + position_value
        benchmark_nav = close_price / initial_close if initial_close else None
        position_pct = max(min((position_value / nav) if nav > 0 else 0.0, 1.0), 0.0)
        points.append(
            {
                "trade_date": row["trade_date"],
                "nav": nav,
                "benchmark_nav": benchmark_nav,
                "signal": signal_map.get(trade_date) if include_signals else None,
                "close_price": close_price,
                "position_value": position_value,
                "position_pct": position_pct,
                "position_bucket": position_bucket(position_pct),
            }
        )

    cumulative_return_pct = (points[-1]["nav"] - 1) * 100 if points else 0.0
    peak_nav = 0.0
    max_drawdown_pct = 0.0
    for point in points:
        nav = float(point["nav"])
        peak_nav = max(peak_nav, nav)
        if peak_nav > 0:
            drawdown_pct = (peak_nav - nav) / peak_nav * 100
            max_drawdown_pct = max(max_drawdown_pct, drawdown_pct)

    start_dt = filtered_prices[0]["trade_date"]
    end_dt = filtered_prices[-1]["trade_date"]
    days_span = max((end_dt - start_dt).days, 0)
    if points and days_span > 0 and points[-1]["nav"] > 0:
        annualized_return_pct = ((points[-1]["nav"] ** (365 / days_span)) - 1) * 100
    else:
        annualized_return_pct = cumulative_return_pct if points else 0.0

    return {
        "cumulative_return_pct": cumulative_return_pct,
        "annualized_return_pct": annualized_return_pct,
        "max_drawdown_pct": max_drawdown_pct,
        "points": points,
    }


def optimize_position_pairs(
    *,
    filtered_prices: list[dict],
    signal_map: dict[str, str],
    pending_actions: dict[str, str],
    initial_close: float,
    execution_price_mode: str,
) -> dict:
    max_total_return_value: float | None = None
    min_drawdown_value: float | None = None
    max_total_return_pairs: list[dict] = []
    min_drawdown_pairs: list[dict] = []

    for buy_ratio in BUY_POSITION_SEARCH_RATIOS:
        for sell_ratio in SELL_POSITION_SEARCH_RATIOS:
            result = simulate_equity_curve(
                filtered_prices=filtered_prices,
                signal_map=signal_map,
                pending_actions=pending_actions,
                initial_close=initial_close,
                buy_ratio=buy_ratio,
                sell_ratio=sell_ratio,
                execution_price_mode=execution_price_mode,
                include_signals=False,
            )
            if not result["points"]:
                continue

            pair = {
                "buy_position_pct": round_metric(buy_ratio),
                "sell_position_pct": round_metric(sell_ratio),
                "cumulative_return_pct": round_metric(result["cumulative_return_pct"]),
            }
            total_return = float(result["cumulative_return_pct"])
            drawdown = float(result["max_drawdown_pct"])

            if max_total_return_value is None or total_return > max_total_return_value + OPTIMIZATION_TOLERANCE:
                max_total_return_value = total_return
                max_total_return_pairs = [pair]
            elif abs(total_return - max_total_return_value) <= OPTIMIZATION_TOLERANCE:
                max_total_return_pairs.append(pair)

            if min_drawdown_value is None or drawdown < min_drawdown_value - OPTIMIZATION_TOLERANCE:
                min_drawdown_value = drawdown
                min_drawdown_pairs = [pair]
            elif abs(drawdown - min_drawdown_value) <= OPTIMIZATION_TOLERANCE:
                min_drawdown_pairs.append(pair)

    return {
        "max_total_return": {
            "value_pct": round_metric(max_total_return_value or 0.0),
            "combinations": max_total_return_pairs,
        },
        "min_drawdown": {
            "value_pct": round_metric(min_drawdown_value or 0.0),
            "combinations": min_drawdown_pairs,
        },
    }
