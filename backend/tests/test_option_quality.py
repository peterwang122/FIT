from datetime import date

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.services.option_quality import check_option_minutes


DAY = date(2026, 12, 22)
TIMES = [f"{m // 60:02d}:{m % 60:02d}:00" for m in (*range(570, 691), *range(780, 901))]


@pytest.fixture
def db():
    with Session(create_engine("sqlite://")) as session:
        for table, columns in {
            "option_contract_minute_data": "exchange, underlying_code, contract_code, trade_date, bar_time, mid_price, close_price, updated_at",
            "option_vix_minute_data": "source_key, exchange, product_code, trade_date, bar_time, vix_value, updated_at",
            "option_cffex_rtj_daily_data": "product_prefix, contract_month, contract_code, trade_date",
            "option_exchange_contract_info": """exchange, underlying_code, contract_code, contract_trade_code,
                listed_date, last_trade_date, expire_date, option_type, strike_price""",
            "option_exchange_contract_daily_data": "exchange, underlying_code, contract_code, trade_date",
            "option_exchange_daily_stats": "exchange, underlying_code, contract_count, trade_date",
        }.items():
            session.execute(text(f"CREATE TABLE {table} ({columns})"))
        yield session


def _check(db):
    db.execute(text("PRAGMA query_only = ON"))
    try:
        rows = check_option_minutes(db, DAY)
    finally:
        db.execute(text("PRAGMA query_only = OFF"))
    result = {row["key"]: row for row in rows}
    assert len(rows) == len(result) == 20
    return result


def _etf(db, code, expiry="2027-01-27", trade_code="510050C2701M003000", listed="2026-01-01", daily=True):
    db.execute(text("""
        INSERT INTO option_exchange_contract_info
        VALUES ('SSE', '510050', :code, :name, :listed, :expiry, NULL, 'CALL', 3)
    """), {"code": code, "name": trade_code, "expiry": expiry, "listed": listed})
    if daily:
        db.execute(text("""
            INSERT INTO option_exchange_contract_daily_data VALUES ('SSE', '510050', :code, :day)
        """), {"code": code, "day": DAY})


def _raw(db, code, times=TIMES, day=DAY, close=1, mid=None, updated=None):
    db.execute(text("""
        INSERT INTO option_contract_minute_data
        VALUES ('SSE', '510050', :code, :day, :stamp, :mid, :close, :updated)
    """), [{"code": code, "day": day, "stamp": f"{day} {t}", "mid": mid, "close": close, "updated": updated}
           for t in times])


def _vix(db, times=TIMES, day=DAY, product="510050", value=10, updated=None):
    db.execute(text("""
        INSERT INTO option_vix_minute_data
        VALUES ('sse:510050', 'SSE', :product, :day, :stamp, :value, :updated)
    """), [{"product": product, "day": day, "stamp": f"{day} {t}", "value": value, "updated": updated}
           for t in times])


def test_full_aggregate_and_vix_cannot_conceal_a_missing_contract(db):
    for code in ["a", "b", "c"]:
        _etf(db, code)
    _raw(db, "a")
    _raw(db, "b", [t for t in TIMES if t not in {"11:29:00", "11:30:00", "13:00:00", "13:01:00"}])
    _vix(db)
    rows = _check(db)
    raw = rows["raw:sse:510050"]
    assert raw["status"] == "incomplete"
    assert raw["expected_contracts"] == 3 and raw["complete_contracts"] == 1
    assert raw["actual"] == 480 and raw["expected"] == 726
    assert [(g["contract"], g["missing"], g["ranges"]) for g in raw["gaps"]] == [
        ("b", 4, ["11:29-11:30", "13:00-13:01"]),
        ("c", 242, ["09:30-11:30", "13:00-15:00"]),
    ]
    assert rows["vix:sse:510050"]["status"] == "complete"
    assert not rows["vix:sse:510050"]["gaps"]


def test_valid_same_day_minute_and_positive_price_required(db):
    _etf(db, "a")
    _raw(db, "a", day=date(2026, 12, 21))
    _raw(db, "a", ["09:30:00", "09:30:00", "11:31:00", "13:00:31", "15:01:00"], close=None, mid=1)
    _raw(db, "a", ["14:41:00"], close=0)
    _vix(db, day=date(2026, 12, 23))
    _vix(db, ["09:30:00"], value=0)
    _vix(db, ["11:30:00"], product="510300")
    _vix(db, ["11:30:00", "11:30:00", "12:00:00", "13:00:01"])
    db.execute(text("""
        INSERT INTO option_contract_minute_data VALUES ('SSE', '510050', 'a', :day, '2026-12-23 15:00:00', 1, 1, NULL)
    """), {"day": DAY})
    rows = _check(db)
    raw = rows["raw:sse:510050"]
    assert raw["actual_date"] == "2026-12-22"
    assert raw["actual"] == 1 and raw["available_at"] == "2026-12-22T09:30"
    vix = rows["vix:sse:510050"]
    assert vix["actual"] == 1 and vix["available_at"] == "2026-12-22T11:30"
    assert vix["gaps"][0]["missing"] == 241
    assert raw["updated_at"] is vix["updated_at"] is None


def test_update_time_tracks_last_valid_database_write_even_after_market_close(db):
    _etf(db, "a")
    _etf(db, "b")
    _etf(db, "excluded", expiry="2026-12-29")
    _raw(db, "a", ["15:00:00"], updated="2026-12-22 15:00:14")
    _raw(db, "b", ["09:30:00"], updated="2026-12-23 08:12:34")
    later = "2026-12-24 17:00:00"
    _raw(db, "excluded", ["14:00:00"], updated=later)
    _raw(db, "a", ["12:00:00"], updated=later)
    _raw(db, "a", ["13:00:00"], close=0, updated=later)
    _vix(db, ["14:43:00"], updated="2026-12-22 14:43:12")
    _vix(db, ["10:03:00"], updated="2026-12-23 08:14:21")
    _vix(db, ["14:50:00"], value=0, updated=later)
    _vix(db, ["15:00:00"], product="510300", updated=later)
    rows = _check(db)
    raw, vix = rows["raw:sse:510050"], rows["vix:sse:510050"]
    assert raw["available_at"] == "2026-12-22T15:00"
    assert raw["updated_at"] == "2026-12-23T08:12:34"
    assert vix["available_at"] == "2026-12-22T14:43"
    assert vix["updated_at"] == "2026-12-23T08:14:21"
    assert rows["raw:cffex:HO"]["updated_at"] is None


def test_etf_collector_roll_and_inactive_contract_filters(db):
    _etf(db, "eligible")
    _etf(db, "roll", expiry="2026-12-29")
    _etf(db, "adjusted", trade_code="510050C2701A003000")
    _etf(db, "later", expiry="2027-03-24")
    _etf(db, "not-listed", listed="2026-12-23", daily=False)
    _etf(db, "expired", expiry="2026-12-21", daily=False)
    _raw(db, "eligible")
    rows = _check(db)
    raw = rows["raw:sse:510050"]
    assert raw["status"] == "complete"
    assert raw["expected_contracts"] == 1 and raw["actual"] == 242
    vix = rows["vix:sse:510050"]
    assert vix["status"] == "missing" and vix["expected"] == 242
    assert vix["actual_date"] is None and vix["available_at"] is None


def test_near_expiry_uses_three_etf_terms_and_two_cffex_terms(db):
    for expiry in ["2026-12-30", "2027-01-27", "2027-03-24", "2027-06-23"]:
        _etf(db, expiry, expiry=expiry)
    for month in ["2612", "2701", "2702", "2703"]:
        for side in ["C", "P"]:
            db.execute(text("""
                INSERT INTO option_cffex_rtj_daily_data VALUES ('HO', :month, :code, :day)
            """), {"month": month, "code": f"HO{month}-{side}-3000", "day": DAY})
    rows = _check(db)
    assert rows["raw:sse:510050"]["expected_contracts"] == 3
    ho = rows["raw:cffex:HO"]
    assert ho["status"] == "missing"
    assert ho["expected_contracts"] == 4
    assert {g["contract"] for g in ho["gaps"]} == {
        "HO2701-C-3000", "HO2701-P-3000", "HO2702-C-3000", "HO2702-P-3000",
    }
    db.execute(text("DELETE FROM option_cffex_rtj_daily_data WHERE contract_code='HO2701-C-3000'"))
    assert _check(db)["raw:cffex:HO"]["status"] == "unverified"


def test_missing_or_disputed_roster_cannot_be_verified_from_observations(db):
    _raw(db, "a")
    _vix(db)
    rows = _check(db)
    assert rows["vix:sse:510050"]["status"] == "complete"
    raw = rows["raw:sse:510050"]
    assert raw["status"] == "unverified" and raw["actual"] == 242
    assert raw["expected"] is raw["complete_contracts"] is raw["expected_contracts"] is None
    _etf(db, "a", daily=False)
    assert _check(db)["raw:sse:510050"]["status"] == "unverified"
    db.execute(text("INSERT INTO option_exchange_contract_daily_data VALUES ('SSE','510050','a',:day)"), {"day": DAY})
    db.execute(text("INSERT INTO option_exchange_daily_stats VALUES ('SSE','510050',2,:day)"), {"day": DAY})
    assert _check(db)["raw:sse:510050"]["status"] == "unverified"


def test_unavailable_minute_tables_do_not_create_speculative_gaps(db):
    _etf(db, "a")
    db.execute(text("DROP TABLE option_contract_minute_data"))
    db.execute(text("DROP TABLE option_vix_minute_data"))
    rows = _check(db)
    assert all(r["status"] == "unverified" for r in rows.values())
    assert all(not r["gaps"] and r["available_at"] is None for r in rows.values())
