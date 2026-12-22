"""One SQL projection for both named indicator series and index-code dashboards."""
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import settings


def load_rows(db: Session, *, symbol: str, by_name: bool, optional_selects: str,
              start_date: date | None = None, end_date: date | None = None) -> list[dict]:
    """Use inclusive display bounds. Indicator callers can supply a longer warmup window."""
    lookup_column = (settings.quant_index_dashboard_name_column if by_name
                     else settings.quant_index_dashboard_code_column)
    sql = (
        f"SELECT "
        f"`{settings.quant_index_dashboard_date_column}` AS trade_date, "
        f"`{settings.quant_index_dashboard_name_column}` AS index_name, "
        f"`{settings.quant_index_dashboard_emotion_column}` AS emotion_value, "
        f"`{settings.quant_index_dashboard_main_basis_column}` AS main_basis, "
        f"`{settings.quant_index_dashboard_month_basis_column}` AS month_basis, "
        f"`{settings.quant_index_dashboard_breadth_up_count_column}` AS up_count, "
        f"`{settings.quant_index_dashboard_breadth_total_count_column}` AS total_count, "
        f"`{settings.quant_index_dashboard_breadth_up_pct_column}` AS up_ratio_pct"
        f"{optional_selects} "
        f"FROM `{settings.quant_index_dashboard_table_name}` "
        f"WHERE `{lookup_column}` = :symbol"
    )
    params: dict[str, object] = {"symbol": symbol}
    if start_date is not None:
        sql += f" AND `{settings.quant_index_dashboard_date_column}` >= :start_date"
        params["start_date"] = start_date
    if end_date is not None:
        sql += f" AND `{settings.quant_index_dashboard_date_column}` <= :end_date"
        params["end_date"] = end_date
    sql += f" ORDER BY `{settings.quant_index_dashboard_date_column}` ASC"
    return [dict(row) for row in db.execute(text(sql), params).mappings().all()]
