"""Daily candles. Keep historical/spot precedence and HFQ price bases separate."""
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.quant.values import to_float as _to_float


def normalize_rows(
    rows: list,
    numeric_fields: list[str],
    alias_renames: dict[str, str] | None = None,
) -> list[dict]:
    result: list[dict] = []
    for row in rows:
        item = dict(row)
        if alias_renames:
            for source, target in alias_renames.items():
                item[target] = item.pop(source, 0)
        for field in numeric_fields:
            if item.get(field) is None:
                item[field] = 0
        result.append(item)
    return result


def stock(db: Session, stock_code: str, table_columns: set[str],
          start_date: date | None, end_date: date | None) -> list[dict]:
    turnover_rate_expr = (
        f"COALESCE(`{settings.stock_turnover_rate_column}`, 0)"
        if settings.stock_turnover_rate_column in table_columns
        else "0"
    )

    params: dict[str, object] = {
        "stock_code": stock_code,
        "hist_source": settings.stock_hist_source_value,
        "spot_source": settings.stock_spot_source_value,
    }
    if start_date:
        params["start_date"] = start_date
    if end_date:
        params["end_date"] = end_date

    date_filter_sql = ""
    if start_date:
        date_filter_sql += f" AND `{settings.stock_date_column}` >= :start_date"
    if end_date:
        date_filter_sql += f" AND `{settings.stock_date_column}` <= :end_date"

    hist_sql = text(
        f"SELECT "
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
        f"WHERE `{settings.stock_code_column}` = :stock_code "
        f"AND `{settings.stock_data_source_column}` = :hist_source"
        f"{date_filter_sql} "
        f"ORDER BY `{settings.stock_date_column}` ASC"
    )
    hist_rows = [dict(row) for row in db.execute(hist_sql, params).mappings().all()]

    rows_by_date = {row["trade_date"]: row for row in hist_rows if row.get("trade_date") is not None}

    spot_sql = text(
        f"SELECT "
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
        f"WHERE `{settings.stock_code_column}` = :stock_code "
        f"AND `{settings.stock_data_source_column}` = :spot_source"
        f"{date_filter_sql} "
        f"ORDER BY `{settings.stock_date_column}` ASC"
    )
    spot_rows = db.execute(spot_sql, params).mappings().all()
    for spot_row in spot_rows:
        if spot_row.get("trade_date") is not None:
            rows_by_date[spot_row["trade_date"]] = dict(spot_row)

    rows = [rows_by_date[key] for key in sorted(rows_by_date.keys())]
    numeric_fields = [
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
    ]
    return normalize_rows(rows, numeric_fields, {"change_value": "change"})


def stock_hfq(db: Session, stock_code: str,
          start_date: date | None, end_date: date | None) -> list[dict]:
    sql = (
        f"SELECT "
        f"`{settings.stock_hfq_date_column}` AS trade_date, "
        f"`{settings.stock_hfq_open_column}` AS open, "
        f"`{settings.stock_hfq_high_column}` AS high, "
        f"`{settings.stock_hfq_low_column}` AS low, "
        f"`{settings.stock_hfq_close_column}` AS close, "
        f"CASE "
        f"WHEN `{settings.stock_hfq_change_column}` IS NULL THEN 0 "
        f"ELSE COALESCE(`{settings.stock_hfq_close_column}`, 0) - COALESCE(`{settings.stock_hfq_change_column}`, 0) "
        f"END AS pre_close, "
        f"COALESCE(`{settings.stock_hfq_change_column}`, 0) AS change_value, "
        f"COALESCE(`{settings.stock_hfq_pct_chg_column}`, 0) AS pct_chg, "
        f"COALESCE(`{settings.stock_hfq_vol_column}`, 0) AS vol, "
        f"COALESCE(`{settings.stock_hfq_amount_column}`, 0) AS amount, "
        f"COALESCE(`{settings.stock_hfq_turnover_rate_column}`, 0) AS turnover_rate, "
        f"0 AS pe_ttm, "
        f"0 AS pb, "
        f"0 AS total_market_value, "
        f"0 AS circulating_market_value "
        f"FROM `{settings.stock_hfq_table_name}` "
        f"WHERE `{settings.stock_hfq_code_column}` = :stock_code"
    )
    params: dict[str, object] = {"stock_code": stock_code}
    if start_date:
        sql += f" AND `{settings.stock_hfq_date_column}` >= :start_date"
        params["start_date"] = start_date
    if end_date:
        sql += f" AND `{settings.stock_hfq_date_column}` <= :end_date"
        params["end_date"] = end_date
    sql += f" ORDER BY `{settings.stock_hfq_date_column}` ASC"

    rows = db.execute(text(sql), params).mappings().all()
    numeric_fields = [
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
    ]
    return normalize_rows(rows, numeric_fields, {"change_value": "change"})


def etf(db: Session, etf_code: str,
          start_date: date | None, end_date: date | None) -> list[dict]:
    normalized_code = str(etf_code or "").strip()
    if not normalized_code:
        return []

    params: dict[str, object] = {
        "etf_code": normalized_code,
        "hist_source": settings.etf_daily_hist_source_value,
        "spot_source": settings.etf_daily_spot_source_value,
    }
    if start_date:
        params["start_date"] = start_date
    if end_date:
        params["end_date"] = end_date

    date_filter_sql = ""
    if start_date:
        date_filter_sql += f" AND `{settings.etf_daily_date_column}` >= :start_date"
    if end_date:
        date_filter_sql += f" AND `{settings.etf_daily_date_column}` <= :end_date"

    hist_sql = text(
        f"SELECT "
        f"`{settings.etf_daily_date_column}` AS trade_date, "
        f"`{settings.etf_daily_open_column}` AS open, "
        f"`{settings.etf_daily_high_column}` AS high, "
        f"`{settings.etf_daily_low_column}` AS low, "
        f"`{settings.etf_daily_close_column}` AS close "
        f"FROM `{settings.etf_daily_table_name}` "
        f"WHERE `{settings.etf_daily_code_column}` = :etf_code "
        f"AND `{settings.etf_daily_data_source_column}` = :hist_source"
        f"{date_filter_sql} "
        f"ORDER BY `{settings.etf_daily_date_column}` ASC"
    )
    rows_by_date = {
        row["trade_date"]: dict(row)
        for row in db.execute(hist_sql, params).mappings().all()
        if row.get("trade_date") is not None
    }

    spot_sql = text(
        f"SELECT "
        f"`{settings.etf_daily_date_column}` AS trade_date, "
        f"`{settings.etf_daily_open_column}` AS open, "
        f"`{settings.etf_daily_high_column}` AS high, "
        f"`{settings.etf_daily_low_column}` AS low, "
        f"`{settings.etf_daily_close_column}` AS close "
        f"FROM `{settings.etf_daily_table_name}` "
        f"WHERE `{settings.etf_daily_code_column}` = :etf_code "
        f"AND `{settings.etf_daily_data_source_column}` = :spot_source"
        f"{date_filter_sql} "
        f"ORDER BY `{settings.etf_daily_date_column}` ASC"
    )
    for row in db.execute(spot_sql, params).mappings().all():
        if row.get("trade_date") is not None:
            rows_by_date[row["trade_date"]] = dict(row)

    ordered_rows = [rows_by_date[key] for key in sorted(rows_by_date.keys())]
    result: list[dict] = []
    previous_close: float | None = None
    for row in ordered_rows:
        open_price = _to_float(row.get("open"))
        high_price = _to_float(row.get("high"))
        low_price = _to_float(row.get("low"))
        close_price = _to_float(row.get("close"))
        trade_date = row.get("trade_date")
        if trade_date is None or open_price is None or high_price is None or low_price is None or close_price is None:
            continue
        pre_close = previous_close if previous_close is not None else close_price
        change_value = close_price - pre_close
        pct_chg = (change_value / pre_close * 100) if pre_close else 0.0
        result.append(
            {
                "trade_date": trade_date,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close_price,
                "pre_close": pre_close,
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
        previous_close = close_price

    return result


def index(db: Session, normalized_index_code: str, config: dict[str, str],
          start_date: date | None, end_date: date | None) -> list[dict]:
    sql = (
        f"SELECT "
        f"`{config['daily_date_column']}` AS trade_date, "
        f"`{config['daily_open_column']}` AS open, "
        f"`{config['daily_high_column']}` AS high, "
        f"`{config['daily_low_column']}` AS low, "
        f"`{config['daily_close_column']}` AS close, "
        f"0 AS pre_close, "
        f"`{config['daily_change_column']}` AS change_value, "
        f"`{config['daily_pct_chg_column']}` AS pct_chg, "
        f"`{config['daily_vol_column']}` AS vol, "
        f"`{config['daily_amount_column']}` AS amount, "
        f"0 AS pe_ttm, "
        f"0 AS pb, "
        f"0 AS total_market_value, "
        f"0 AS circulating_market_value "
        f"FROM `{config['daily_table']}` "
        f"WHERE `{config['daily_code_column']}` = :index_code"
    )
    params: dict[str, object] = {"index_code": normalized_index_code}
    if start_date:
        sql += f" AND `{config['daily_date_column']}` >= :start_date"
        params["start_date"] = start_date
    if end_date:
        sql += f" AND `{config['daily_date_column']}` <= :end_date"
        params["end_date"] = end_date
    sql += f" ORDER BY `{config['daily_date_column']}` ASC"

    rows = db.execute(text(sql), params).mappings().all()
    numeric_fields = [
        "open",
        "high",
        "low",
        "close",
        "pre_close",
        "change",
        "pct_chg",
        "vol",
        "amount",
        "pe_ttm",
        "pb",
        "total_market_value",
        "circulating_market_value",
    ]
    return normalize_rows(rows, numeric_fields, {"change_value": "change"})
