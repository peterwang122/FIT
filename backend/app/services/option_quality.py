"""Read-only target-day comparison against the option-minute collector's universe."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session


SOURCES = (
    "cffex:HO", "cffex:IO", "cffex:MO",
    "sse:510050", "sse:510300", "sse:510500", "sse:588000", "sse:588080",
    "szse:159919", "szse:159922",
)
# Both ends of both sessions are snapshots in akshare_project/collectors/option_minute.py.
MINUTES = frozenset(range(570, 691)) | frozenset(range(780, 901))


def _clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def _ranges(minutes: set[int]) -> list[str]:
    starts = sorted(m for m in minutes if m - 1 not in minutes)
    ends = sorted(m for m in minutes if m + 1 not in minutes)
    return [
        _clock(a) if a == b else f"{_clock(a)}-{_clock(b)}"
        for a, b in zip(starts, ends)
    ]


def _source(exchange: str, product: str) -> str:
    return f"{(exchange or '').lower()}:{product}"


def _third_friday(month: str) -> date:
    first = date(2000 + int(month[:2]), int(month[2:]), 1)
    return first + timedelta(days=14 + (4 - first.weekday()) % 7)


def _rosters(db: Session, day: date, tables: set[str]):
    """Never derive a supposedly complete contract list from observed minute bars."""
    params = {"day": day}
    terms = defaultdict(lambda: defaultdict(set))
    listed = defaultdict(set)
    issues = {}
    if "option_cffex_rtj_daily_data" in tables:
        pairs = defaultdict(set)
        for product, month, code in db.execute(text("""
            SELECT product_prefix, contract_month, contract_code
            FROM option_cffex_rtj_daily_data WHERE trade_date = :day
        """), params):
            key = _source("CFFEX", product)
            match = re.fullmatch(r"(HO|IO|MO)(\d{2}(?:0[1-9]|1[012]))-([CP])-(\d+(?:\.\d+)?)", code or "")
            if not match or (product, str(month)) != match.group(1, 2):
                issues[key] = "中金所当日合约代码或月份异常"
                continue
            listed[key].add(code)
            terms[key][_third_friday(match[2])].add(code)
            pairs[key, month, match[4]].add(match[3])
        for (key, _, _), sides in pairs.items():
            if sides != {"C", "P"}:
                issues[key] = "中金所当日合约名录缺少配对的认购或认沽"

    if "option_exchange_contract_info" in tables:
        for exchange, product, code, trade_code, expiry in db.execute(text("""
            SELECT exchange, underlying_code, contract_code, contract_trade_code,
                   COALESCE(expire_date, last_trade_date)
            FROM option_exchange_contract_info
            WHERE listed_date <= :day
              AND (expire_date >= :day OR (expire_date IS NULL AND last_trade_date >= :day))
              AND (last_trade_date IS NULL OR last_trade_date >= :day)
              AND option_type IN ('CALL', 'PUT') AND strike_price IS NOT NULL
        """), params):
            key = _source(exchange, product)
            listed[key].add(code)
            if not trade_code:
                issues[key] = "合约名录缺少交易代码"
            elif re.search(r"[CP]\d{4}M\d+$", trade_code.strip().upper()):
                try:
                    terms[key][date.fromisoformat(str(expiry)[:10])].add(code)
                except ValueError:
                    issues[key] = "有效名录到期日异常"

    daily = defaultdict(set)
    if "option_exchange_contract_daily_data" in tables:
        for exchange, product, code in db.execute(text("""
            SELECT exchange, underlying_code, contract_code
            FROM option_exchange_contract_daily_data WHERE trade_date = :day
        """), params):
            daily[_source(exchange, product)].add(code)
    if "option_exchange_daily_stats" in tables:
        for exchange, product, count in db.execute(text("""
            SELECT exchange, underlying_code, contract_count
            FROM option_exchange_daily_stats WHERE trade_date = :day
        """), params):
            key = _source(exchange, product)
            if count is not None and count != len(listed[key]):
                issues[key] = "有效名录与交易所公布的当日合约总数不符"

    selected = {}
    for key in SOURCES:
        cffex = key.startswith("cffex:")
        if not cffex and listed[key] != daily[key]:
            issues[key] = "有效名录与同日交易所逐合约行情不符或缺少当日行情"
        # Same 7-day roll and 30-day target as select_required_expiries.
        dates = sorted(d for d in terms[key] if (d - day).days > 7)
        limit = 2 if cffex else 3
        if dates and (dates[0] - day).days >= 30:
            limit = 1
        elif len(dates) < 2:
            issues.setdefault(key, "缺少目标日有效合约或到期月份不足")
        selected[key] = set().union(*(terms[key][d] for d in dates[:limit]))
    return selected, listed, issues


@dataclass
class _Coverage:
    minutes: set[int] = field(default_factory=set)
    updated_at: datetime | None = None

    def add(self, minute: int, updated_at) -> None:
        self.minutes.add(minute)
        if updated_at is None:
            return
        if not isinstance(updated_at, datetime):
            try:
                updated_at = datetime.fromisoformat(str(updated_at))
            except ValueError:
                return
        if self.updated_at is None or updated_at > self.updated_at:
            self.updated_at = updated_at


def _bars(db: Session, day: date, tables: set[str]):
    # One indexed day scan per fact table. Stream only the columns needed for
    # coverage, keeping sets of distinct valid minutes rather than ORM records.
    raw = defaultdict(lambda: defaultdict(_Coverage))
    vix = defaultdict(_Coverage)
    params = {"day": day, "start": f"{day} 09:30:00", "end": f"{day} 15:01:00"}
    if "option_contract_minute_data" in tables:
        query = text("""
            SELECT exchange, underlying_code, contract_code, bar_time, updated_at
            FROM option_contract_minute_data
            WHERE trade_date = :day AND bar_time >= :start AND bar_time < :end
              AND (mid_price > 0 OR close_price > 0)
        """).execution_options(yield_per=4096)
        for exchange, product, code, stamp, updated_at in db.execute(query, params):
            minute = _minute(stamp, day)
            if minute is not None:
                raw[_source(exchange, product)][code].add(minute, updated_at)
    if "option_vix_minute_data" in tables:
        for key, exchange, product, stamp, updated_at in db.execute(text("""
            SELECT source_key, exchange, product_code, bar_time, updated_at
            FROM option_vix_minute_data
            WHERE trade_date = :day AND bar_time >= :start AND bar_time < :end AND vix_value > 0
        """), params):
            minute = _minute(stamp, day)
            if minute is not None and key == _source(exchange, product):
                vix[key].add(minute, updated_at)
    return raw, vix


def _minute(stamp, day: date) -> int | None:
    if not isinstance(stamp, datetime):
        try:
            stamp = datetime.fromisoformat(str(stamp))
        except ValueError:
            return None
    minute = stamp.hour * 60 + stamp.minute
    if stamp.date() == day and not stamp.second and not stamp.microsecond and minute in MINUTES:
        return minute
    return None


def _result(key: str, day: date, contracts: set[str], bars: dict[str, _Coverage], issue: str, kind: str) -> dict:
    raw = kind == "raw"
    gaps = []
    actual = 0
    last = None
    updated_at = None
    for code in sorted(contracts):
        coverage = bars.get(code)
        minutes = coverage.minutes if coverage else set()
        if coverage and coverage.updated_at and (updated_at is None or coverage.updated_at > updated_at):
            updated_at = coverage.updated_at
        if minutes:
            last = max(last or 0, max(minutes))
        actual += len(minutes)
        missing = MINUTES - minutes
        if missing:
            gaps.append({
                "contract": code, "missing": len(missing), "ranges": _ranges(missing),
                "reason": "缺少有效期权报价" if raw else "缺少有效分钟VIX",
            })
    status = "missing" if not actual else "incomplete" if gaps else "complete"
    return {
        "key": f"{kind}:{key}", "label": key + ("原始分钟" if raw else "分钟VIX"), "kind": kind,
        "status": "unverified" if issue else status,
        "actual_date": day.isoformat() if actual else None,
        "available_at": f"{day}T{_clock(last)}" if last is not None else None,
        "updated_at": updated_at.isoformat() if updated_at else None,
        "expected": None if issue else len(contracts) * len(MINUTES), "actual": actual,
        "expected_contracts": len(contracts) if raw and not issue else None,
        "complete_contracts": len(contracts) - len(gaps) if raw and not issue else None,
        "gaps": gaps,
        "note": issue or ("逐合约检查中间价或收盘价大于零，每份合约242分钟" if raw else "按同源同日检查242个正值分钟VIX"),
    }


def check_option_minutes(db: Session, target_date: date) -> list[dict]:
    """Check one requested trading day without flushing, repairing or scanning history."""
    with db.no_autoflush:
        tables = set(inspect(db.connection()).get_table_names())
        selected, listed, issues = _rosters(db, target_date, tables)
        raw, vix = _bars(db, target_date, tables)
    results = []
    for key in SOURCES:
        unknown = raw[key].keys() - listed[key]
        if unknown:
            issues[key] = "当日分钟行情包含有效名录外的合约"
        contracts = selected[key] | unknown
        if "option_contract_minute_data" not in tables:
            issues[key] = "缺少原始分钟表"
            contracts = set()
        results.append(_result(key, target_date, contracts, raw[key], issues.get(key, ""), "raw"))
    for key in SOURCES:
        issue = "" if "option_vix_minute_data" in tables else "缺少分钟VIX表"
        results.append(_result(key, target_date, set() if issue else {"VIX"}, {"VIX": vix[key]}, issue, "vix"))
    return results
