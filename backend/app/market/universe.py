"""Non-adjusted, per-market scan inputs, including pre-window high water marks."""
from collections import defaultdict
from collections.abc import Callable
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.quant.values import to_float as _to_float



def _normalize_stock_scan_row(row: dict) -> dict:
    item = dict(row)
    item["change"] = item.pop("change_value", 0)
    for field in [
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "change",
        "pct_chg",
        "vol",
        "amount",
        "turnover_rate",
        "pe_ttm",
        "pb",
        "total_market_value",
        "circulating_market_value",
    ]:
        if item.get(field) is None:
            item[field] = 0
    return item


def _build_in_filter_sql(column_name: str, value_prefix: str, values: list[str], params: dict[str, object]) -> str:
    normalized_values = [str(value).strip() for value in values if str(value).strip()]
    if not normalized_values:
        return " AND 1 = 0"
    placeholders: list[str] = []
    for index, value in enumerate(sorted(set(normalized_values))):
        param_name = f"{value_prefix}_{index}"
        params[param_name] = value
        placeholders.append(f":{param_name}")
    return f" AND `{column_name}` IN ({', '.join(placeholders)})"


def list_stock_scan_universe(
    db: Session,
    basics_by_code: dict[str, dict],
    get_table_columns: Callable[[], set[str]],
    start_date: date | None = None,
    end_date: date | None = None,
    target_codes: list[str] | None = None,
    history_max_before: date | None = None,
) -> dict[str, dict]:
    if not basics_by_code:
        return {}
    if target_codes is not None:
        allowed_codes = {str(code).strip() for code in target_codes if str(code).strip()}
        basics_by_code = {code: basic for code, basic in basics_by_code.items() if code in allowed_codes}
        if not basics_by_code:
            return {}

    table_columns = get_table_columns()
    turnover_rate_expr = (
        f"COALESCE(`{settings.stock_turnover_rate_column}`, 0)"
        if settings.stock_turnover_rate_column in table_columns
        else "0"
    )
    params: dict[str, object] = {
        "hist_source": settings.stock_hist_source_value,
        "spot_source": settings.stock_spot_source_value,
    }
    date_filter_sql = ""
    if start_date:
        params["start_date"] = start_date
        date_filter_sql += f" AND `{settings.stock_date_column}` >= :start_date"
    if end_date:
        params["end_date"] = end_date
        date_filter_sql += f" AND `{settings.stock_date_column}` <= :end_date"
    if target_codes is not None:
        date_filter_sql += _build_in_filter_sql(settings.stock_code_column, "stock_code", list(basics_by_code.keys()), params)

    history_max_by_code: dict[str, dict[str, float | None]] = {}
    if history_max_before is not None:
        history_params: dict[str, object] = {
            "history_max_before": history_max_before,
            "hist_source": settings.stock_hist_source_value,
        }
        history_filter_sql = ""
        if target_codes is not None:
            history_filter_sql += _build_in_filter_sql(
                settings.stock_code_column,
                "history_stock_code",
                list(basics_by_code.keys()),
                history_params,
            )
        history_sql = text(
            f"SELECT "
            f"`{settings.stock_code_column}` AS stock_code, "
            f"MAX(`{settings.stock_high_column}`) AS history_max_high, "
            f"MAX(`{settings.stock_close_column}`) AS history_max_close "
            f"FROM `{settings.stock_table_name}` "
            f"WHERE `{settings.stock_data_source_column}` = :hist_source "
            f"AND `{settings.stock_date_column}` < :history_max_before"
            f"{history_filter_sql} "
            f"GROUP BY `{settings.stock_code_column}`"
        )
        for row in db.execute(history_sql, history_params).mappings().all():
            stock_code = str(row.get("stock_code", "")).strip()
            if not stock_code or stock_code not in basics_by_code:
                continue
            history_max_by_code[stock_code] = {
                "high": _to_float(row.get("history_max_high")),
                "close": _to_float(row.get("history_max_close")),
            }

    base_select = (
        f"SELECT "
        f"`{settings.stock_code_column}` AS stock_code, "
        f"`{settings.stock_date_column}` AS trade_date, "
        f"`{settings.stock_open_column}` AS open, "
        f"`{settings.stock_high_column}` AS high, "
        f"`{settings.stock_low_column}` AS low, "
        f"`{settings.stock_close_column}` AS close, "
        f"COALESCE(`{settings.stock_pre_close_column}`, 0) AS pre_close, "
        f"COALESCE(`{settings.stock_change_column}`, 0) AS change_value, "
        f"COALESCE(`{settings.stock_pct_chg_column}`, 0) AS pct_chg, "
        f"COALESCE(`{settings.stock_vol_column}`, 0) AS vol, "
        f"COALESCE(`{settings.stock_amount_column}`, 0) AS amount, "
        f"{turnover_rate_expr} AS turnover_rate, "
        f"0 AS pe_ttm, "
        f"0 AS pb, "
        f"0 AS total_market_value, "
        f"0 AS circulating_market_value "
        f"FROM `{settings.stock_table_name}` "
        f"WHERE `{settings.stock_data_source_column}` = :data_source"
        f"{date_filter_sql} "
    )

    hist_rows = db.execute(
        text(base_select),
        {**params, "data_source": settings.stock_hist_source_value},
    ).mappings().all()
    spot_rows = db.execute(
        text(
            (
                f"SELECT "
                f"`{settings.stock_code_column}` AS stock_code, "
                f"`{settings.stock_date_column}` AS trade_date, "
                f"`{settings.stock_open_column}` AS open, "
                f"`{settings.stock_high_column}` AS high, "
                f"`{settings.stock_low_column}` AS low, "
                f"COALESCE(`{settings.stock_latest_price_column}`, `{settings.stock_close_column}`) AS close, "
                f"COALESCE(`{settings.stock_pre_close_column}`, 0) AS pre_close, "
                f"COALESCE(`{settings.stock_change_column}`, 0) AS change_value, "
                f"COALESCE(`{settings.stock_pct_chg_column}`, 0) AS pct_chg, "
                f"COALESCE(`{settings.stock_vol_column}`, 0) AS vol, "
                f"COALESCE(`{settings.stock_amount_column}`, 0) AS amount, "
                f"{turnover_rate_expr} AS turnover_rate, "
                f"0 AS pe_ttm, "
                f"0 AS pb, "
                f"0 AS total_market_value, "
                f"0 AS circulating_market_value "
                f"FROM `{settings.stock_table_name}` "
                f"WHERE `{settings.stock_data_source_column}` = :data_source"
                f"{date_filter_sql} "
            )
        ),
        {**params, "data_source": settings.stock_spot_source_value},
    ).mappings().all()

    rows_by_code: dict[str, dict[date, dict]] = defaultdict(dict)
    for row in hist_rows:
        stock_code = str(row.get("stock_code", "")).strip()
        trade_date = row.get("trade_date")
        if not stock_code or trade_date is None or stock_code not in basics_by_code:
            continue
        rows_by_code[stock_code][trade_date] = _normalize_stock_scan_row(dict(row))
    for row in spot_rows:
        stock_code = str(row.get("stock_code", "")).strip()
        trade_date = row.get("trade_date")
        if not stock_code or trade_date is None or stock_code not in basics_by_code:
            continue
        rows_by_code[stock_code][trade_date] = _normalize_stock_scan_row(dict(row))

    result: dict[str, dict] = {}
    for stock_code, basic in basics_by_code.items():
        rows_by_date = rows_by_code.get(stock_code)
        if not rows_by_date:
            continue
        candles = [rows_by_date[trade_date] for trade_date in sorted(rows_by_date.keys())]
        result[stock_code] = {
            "target_code": stock_code,
            "target_name": str(basic.get("stock_name", "")).strip() or stock_code,
            "board": str(basic.get("board", "")).strip() or None,
            "candles": candles,
            "history_max_high": history_max_by_code.get(stock_code, {}).get("high"),
            "history_max_close": history_max_by_code.get(stock_code, {}).get("close"),
        }
    return result


def list_etf_scan_universe(
    db: Session,
    basics_by_code: dict[str, dict],
    start_date: date | None = None,
    end_date: date | None = None,
    target_codes: list[str] | None = None,
    history_max_before: date | None = None,
) -> dict[str, dict]:
    if not basics_by_code:
        return {}
    if target_codes is not None:
        allowed_codes = {str(code).strip() for code in target_codes if str(code).strip()}
        basics_by_code = {code: basic for code, basic in basics_by_code.items() if code in allowed_codes}
        if not basics_by_code:
            return {}

    params: dict[str, object] = {
        "hist_source": settings.etf_daily_hist_source_value,
        "spot_source": settings.etf_daily_spot_source_value,
    }
    date_filter_sql = ""
    if start_date:
        params["start_date"] = start_date
        date_filter_sql += f" AND `{settings.etf_daily_date_column}` >= :start_date"
    if end_date:
        params["end_date"] = end_date
        date_filter_sql += f" AND `{settings.etf_daily_date_column}` <= :end_date"
    if target_codes is not None:
        date_filter_sql += _build_in_filter_sql(
            settings.etf_daily_code_column,
            "etf_code",
            list(basics_by_code.keys()),
            params,
        )

    history_max_by_code: dict[str, dict[str, float | None]] = {}
    if history_max_before is not None:
        history_params: dict[str, object] = {
            "history_max_before": history_max_before,
            "hist_source": settings.etf_daily_hist_source_value,
            "spot_source": settings.etf_daily_spot_source_value,
        }
        history_filter_sql = ""
        if target_codes is not None:
            history_filter_sql += _build_in_filter_sql(
                settings.etf_daily_code_column,
                "history_etf_code",
                list(basics_by_code.keys()),
                history_params,
            )
        history_sql = text(
            f"SELECT "
            f"`{settings.etf_daily_code_column}` AS etf_code, "
            f"MAX(`{settings.etf_daily_high_column}`) AS history_max_high, "
            f"MAX(`{settings.etf_daily_close_column}`) AS history_max_close "
            f"FROM `{settings.etf_daily_table_name}` "
            f"WHERE `{settings.etf_daily_data_source_column}` IN (:hist_source, :spot_source) "
            f"AND `{settings.etf_daily_date_column}` < :history_max_before"
            f"{history_filter_sql} "
            f"GROUP BY `{settings.etf_daily_code_column}`"
        )
        for row in db.execute(history_sql, history_params).mappings().all():
            etf_code = str(row.get("etf_code", "")).strip()
            if not etf_code or etf_code not in basics_by_code:
                continue
            history_max_by_code[etf_code] = {
                "high": _to_float(row.get("history_max_high")),
                "close": _to_float(row.get("history_max_close")),
            }

    hist_sql = text(
        f"SELECT "
        f"`{settings.etf_daily_code_column}` AS etf_code, "
        f"`{settings.etf_daily_date_column}` AS trade_date, "
        f"`{settings.etf_daily_open_column}` AS open, "
        f"`{settings.etf_daily_high_column}` AS high, "
        f"`{settings.etf_daily_low_column}` AS low, "
        f"`{settings.etf_daily_close_column}` AS close "
        f"FROM `{settings.etf_daily_table_name}` "
        f"WHERE `{settings.etf_daily_data_source_column}` = :hist_source"
        f"{date_filter_sql} "
        f"ORDER BY `{settings.etf_daily_code_column}` ASC, `{settings.etf_daily_date_column}` ASC"
    )
    spot_sql = text(
        f"SELECT "
        f"`{settings.etf_daily_code_column}` AS etf_code, "
        f"`{settings.etf_daily_date_column}` AS trade_date, "
        f"`{settings.etf_daily_open_column}` AS open, "
        f"`{settings.etf_daily_high_column}` AS high, "
        f"`{settings.etf_daily_low_column}` AS low, "
        f"`{settings.etf_daily_close_column}` AS close "
        f"FROM `{settings.etf_daily_table_name}` "
        f"WHERE `{settings.etf_daily_data_source_column}` = :spot_source"
        f"{date_filter_sql} "
        f"ORDER BY `{settings.etf_daily_code_column}` ASC, `{settings.etf_daily_date_column}` ASC"
    )
    rows_by_key: dict[tuple[str, date], dict] = {}
    for row in db.execute(hist_sql, params).mappings().all():
        etf_code = str(row.get("etf_code", "")).strip()
        trade_date = row.get("trade_date")
        if not etf_code or trade_date is None or etf_code not in basics_by_code:
            continue
        rows_by_key[(etf_code, trade_date)] = dict(row)
    for row in db.execute(spot_sql, params).mappings().all():
        etf_code = str(row.get("etf_code", "")).strip()
        trade_date = row.get("trade_date")
        if not etf_code or trade_date is None or etf_code not in basics_by_code:
            continue
        rows_by_key[(etf_code, trade_date)] = dict(row)

    grouped: dict[str, list[dict]] = {}
    for (etf_code, _trade_date), row in sorted(rows_by_key.items(), key=lambda item: (item[0][0], item[0][1])):
        open_price = _to_float(row.get("open"))
        high_price = _to_float(row.get("high"))
        low_price = _to_float(row.get("low"))
        close_price = _to_float(row.get("close"))
        trade_date = row.get("trade_date")
        if trade_date is None or open_price is None or high_price is None or low_price is None or close_price is None:
            continue
        candles = grouped.setdefault(etf_code, [])
        previous_close = candles[-1]["close"] if candles else close_price
        change_value = close_price - previous_close
        pct_chg = (change_value / previous_close * 100) if previous_close else 0.0
        candles.append(
            {
                "trade_date": trade_date,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close_price,
                "pre_close": previous_close,
                "change": change_value,
                "pct_chg": pct_chg,
                "vol": 0.0,
                "amount": 0.0,
                "turnover_rate": 0.0,
                "pe_ttm": 0.0,
                "pb": 0.0,
                "total_market_value": 0.0,
                "circulating_market_value": 0.0,
            }
        )

    result: dict[str, dict] = {}
    for etf_code, basic in basics_by_code.items():
        candles = grouped.get(etf_code)
        if not candles:
            continue
        result[etf_code] = {
            "target_code": etf_code,
            "target_name": str(basic.get("name", "")).strip() or etf_code,
            "board": "ETF",
            "candles": candles,
            "history_max_high": history_max_by_code.get(etf_code, {}).get("high"),
            "history_max_close": history_max_by_code.get(etf_code, {}).get("close"),
        }
    return result
