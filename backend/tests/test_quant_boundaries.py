import ast
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.market.dashboard import load_rows
from app.quant.indicators import calc_rsi, calc_wr
from app.quant.rules import sequence_operator_matches


def test_quant_engine_has_no_application_or_storage_imports():
    for path in (Path(__file__).parents[1] / "app/quant").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                if node.level == 1:
                    continue
                names = [node.module]
            else:
                continue
            assert not set(name.split(".")[0] for name in names) & {
                "app", "redis", "celery", "fastapi", "sqlalchemy", "httpx", "requests"
            }, path


def test_indicators_share_frontend_reference_values():
    examples = json.loads(Path(__file__).with_name("fixtures").joinpath("quant_indicators.json").read_text())
    for e in examples:
        prices = [dict(low=v, high=v, close=v) for v in e["close"]]
        assert calc_wr(prices, e["period"]) == pytest.approx(e["wr"])
        assert calc_rsi(e["close"], e["period"]) == pytest.approx(e["rsi"])
    assert sequence_operator_matches(0, "gte", 0)
    assert not sequence_operator_matches(0, "gt", 0)
    assert not sequence_operator_matches(None, "lte", 0)


def test_dashboard_bounds_in_sql_and_unbounded_strategy_warmup():
    cols = [getattr(settings, "quant_index_dashboard_" + key + "_column")
            for key in ("date", "name", "code", "emotion", "main_basis", "month_basis",
                        "breadth_up_count", "breadth_total_count", "breadth_up_pct")]
    table = settings.quant_index_dashboard_table_name
    with Session(create_engine("sqlite://")) as db:
        db.execute(text(f"CREATE TABLE `{table}` (" + ", ".join(f"`{c}`" for c in cols) + ")"))
        for day in (3, 1, 2):
            db.execute(text(f"INSERT INTO `{table}` VALUES (:day, '指数', 'a', 0,1,1,1,2,50)"),
                       {"day": date(2026, 8, day)})
        for by_name, symbol in ((True, "指数"), (False, "a")):
            args = dict(symbol=symbol, by_name=by_name, optional_selects="")
            full = load_rows(db, **args)
            bounded = load_rows(db, **args, start_date=date(2026, 8, 2), end_date=date(2026, 8, 2))
            assert len(full) == 3 and bounded == full[1:2]
            assert bounded[0]["emotion_value"] == 0
