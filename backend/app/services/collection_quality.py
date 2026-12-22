"""Read-only market probes and append-only observations for the two pilot datasets."""
import logging
import re
from datetime import date, datetime, time, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.collection_quality_check import CollectionQualityCheck as Check
from app.models.scheduled_task_run import ScheduledTaskRun as Run
from app.schemas.quality import QualityCheck, QualityHistory, QualitySource
from app.services.option_quality import check_option_minutes

logger = logging.getLogger(__name__)
VERSION = "pilot-v1"
SHIBOR = "cn_risk_free_rate_daily"
OPTIONS = "option_minute_daily"
PILOTS = (SHIBOR, OPTIONS)
TENORS = ("ON", "1W", "2W", "1M", "3M", "6M", "9M", "1Y")


def now_local() -> datetime:
    return datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)


def check_shibor(db: Session, day: date) -> list[dict]:
    # Never count a different vendor, a duplicate tenor or a stale quote as a match.
    rows = db.execute(text("""
        SELECT tenor_code, updated_at FROM cn_risk_free_rate_daily
        WHERE trade_date = :day AND data_source = 'chinamoney_shibor'
          AND rate_pct IS NOT NULL AND rate_decimal IS NOT NULL
    """), {"day": day}).all()
    valid = {code for code, _ in rows if code in TENORS}
    gaps = [{"contract": code, "missing": 1, "ranges": [], "reason": "目标日缺少有效利率"}
            for code in TENORS if code not in valid]
    actual_date, available = day if valid else None, max(
        (ts for code, ts in rows if code in valid and ts), default=None)
    if not valid:
        # Show the last earlier observation for context, without crediting the target.
        prior = db.execute(text("""
            SELECT trade_date, updated_at FROM cn_risk_free_rate_daily
            WHERE trade_date < :day AND data_source = 'chinamoney_shibor'
              AND tenor_code IN ('ON','1W','2W','1M','3M','6M','9M','1Y')
              AND rate_pct IS NOT NULL AND rate_decimal IS NOT NULL
            ORDER BY trade_date DESC, updated_at DESC LIMIT 1
        """), {"day": day}).first()
        if prior:
            actual_date, available = prior
    return [dict(key="chinamoney_shibor", label="中国货币网 SHIBOR", kind="daily",
                 status="missing" if not valid else "incomplete" if gaps else "complete",
                 actual_date=actual_date, available_at=available, updated_at=available, expected=len(TENORS), actual=len(valid),
                 expected_contracts=None, complete_contracts=None, gaps=gaps,
                 note="按八个期限去重。可用时间取库内最后更新时间，往日利率不计入目标日。")]


def evaluate(db, key, day):
    probe = {SHIBOR: check_shibor, OPTIONS: check_option_minutes}[key]
    sources = [QualitySource.model_validate(item) for item in probe(db, day)]
    if len({s.key for s in sources}) != (1 if key == SHIBOR else 20):
        raise ValueError("核验来源清单不全")
    for s in sources:
        if s.status == "complete" and (s.actual_date != day or not s.expected
                                        or s.actual != s.expected or s.gaps):
            raise ValueError("来源日期或数量与核验结论不符")
    states = {s.status for s in sources}
    if states == {"complete"}:
        status = "complete"
    elif states == {"missing"}:
        status = "missing"
    elif states <= {"complete", "unverified"}:
        status = "unverified"
    else:
        status = "incomplete"
    return status, sources


def record(db, *, event_key, task_id, owner_user_id, task_name, key, day,
           origin, run=None, recheck_of_id=None, upstream_partial=False):
    """Use a dedicated transaction. Repeated deliveries return the existing evidence."""
    if not settings.collection_quality_enabled:
        raise ValueError("数据核验已暂停")
    find = select(Check).where(Check.event_key == event_key)
    existing = db.scalar(find)
    if existing:
        return existing
    status, sources = evaluate(db, key, day)
    item = Check(
        event_key=event_key, owner_user_id=owner_user_id, task_id=task_id, task_name=task_name,
        collector_key=key, target_date=day, origin=origin, rule_version=VERSION,
        run_id=run.id if run else None, run_status=run.status if run else None,
        recovery_of_id=run.recovery_of_id if run else None, recheck_of_id=recheck_of_id,
        checked_at=now_local(), upstream_partial=upstream_partial, status=status,
        source_states={s.key: s.status for s in sources}, gap_count=sum(len(s.gaps) for s in sources),
        sources=[s.model_dump(mode="json", exclude={"resolved_by_id"}) for s in sources],
    )
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        item = db.scalar(find)
        if item is None:
            raise
    return item


def capture_run(db, run, *, partial=False, replay=False):
    task = (run.plan or {}).get("task") or {}
    key = (task.get("config_json") or {}).get("collector_key")
    if (key not in PILOTS or task.get("task_type") != "collection" or not run.target_date
            or not run.finished_at or run.status in {"running", "queued"}):
        return None
    # Older / interrupted workers have no structured hint. Read only the specific
    # nested flag from their persisted summaries. Never parse or expose arbitrary result text.
    if not partial:
        partial = any(re.search(r"""['"]recent_backfill['"]\s*:\s*\{\s*['"]status['"]\s*:\s*['"]PARTIAL['"]""",
                                msg or "") for msg in (run.summary, run.error_message))
    return record(db, event_key=f"run:{run.id}", owner_user_id=task["owner_user_id"],
                  task_id=run.scheduled_task_id, task_name=task["name"], key=key,
                  day=run.target_date, run=run, upstream_partial=partial,
                  origin="replay" if replay else "recovery" if run.recovery_of_id else "run")


def observe_terminal(bind, run_id, partial):
    """A broken quality probe must never roll back or replay a real collection."""
    if settings.collection_quality_enabled:
        try:
            with Session(bind) as db:
                capture_run(db, db.get(Run, run_id), partial=partial)
        except Exception:
            logger.exception("Quality observation deferred for run %s", run_id)


def catch_up(db):
    """Recover missed observations, including worker loss before the post-commit hook."""
    if not settings.collection_quality_enabled:
        return 0
    ids = list(db.scalars(select(Run.id).where(
        Run.finished_at >= now_local() - timedelta(days=8), Run.target_date.is_not(None),
        Run.plan["task"]["config_json"]["collector_key"].as_string().in_(PILOTS),
        ~select(Check.id).where(Check.run_id == Run.id).exists(),
    ).order_by(Run.id.desc()).limit(12)))
    db.commit()
    recorded = 0
    for rid in ids:
        try:
            if capture_run(db, db.get(Run, rid), replay=True):
                recorded += 1
        except Exception:
            db.rollback()
            logger.exception("Could not verify data for run %s", rid)
    return recorded + _revisit_rosters(db)


def _revisit_rosters(db):
    # The daily option roster and statistics arrive after the minute job.
    # Revisit earlier observations once after 22:00, including after a Beat outage.
    now = now_local()
    last_day = now.date() if now.hour >= 22 else now.date() - timedelta(days=1)
    items = list(db.scalars(select(Check).where(
        Check.collector_key == OPTIONS, Check.target_date.between(now.date() - timedelta(days=7), last_day),
        Check.origin.in_(("run", "replay")), Check.status != "complete",
    ).order_by(Check.id.desc()).limit(32)))
    count = 0
    for item in items:
        if item.checked_at >= datetime.combine(item.target_date, time(22)):
            continue
        key = f"close:{item.task_id}:{item.target_date}:{VERSION}"
        if db.scalar(select(Check.id).where(Check.event_key == key)):
            continue
        try:
            record(db, event_key=key, owner_user_id=item.owner_user_id, task_id=item.task_id,
                   task_name=item.task_name, key=OPTIONS, day=item.target_date, origin="close",
                   recheck_of_id=item.id)
            count += 1
        except Exception:
            db.rollback()
            logger.exception("Option roster review failed for %s", key)
    return count


def owned(db, owner_id, check_id):
    item = db.scalar(select(Check).where(Check.id == check_id, Check.owner_user_id == owner_id))
    if not item:
        raise LookupError("未找到核验记录")
    return item


def _scope(item):
    return item.task_id, item.collector_key, item.target_date, item.rule_version


def _render(db, items, *, detail=False):
    if not items:
        return []
    # Resolve only against a later matching source, day, task and rule. Do not edit history.
    scopes = {_scope(i) for i in items if i.status != "complete"}
    later = []
    if scopes:
        later = list(db.scalars(select(Check).where(
            Check.owner_user_id == items[0].owner_user_id, Check.id > min(i.id for i in items),
            tuple_(Check.task_id, Check.collector_key, Check.target_date, Check.rule_version).in_(scopes),
        ).order_by(Check.id)))
    result = []
    for item in items:
        candidates = [c for c in later if c.id > item.id and _scope(c) == _scope(item)
                      and c.checked_at >= item.checked_at]
        resolved = next((c.id for c in candidates if c.status == "complete"
                         and c.source_states.keys() == item.source_states.keys()), None)
        sources = None
        if detail:
            sources = [QualitySource.model_validate(s) for s in item.sources]
            for s in sources:
                if s.status != "complete":
                    s.resolved_by_id = next((c.id for c in candidates
                                             if c.source_states.get(s.key) == "complete"), None)
        result.append(QualityCheck(
            id=item.id, task_id=item.task_id, task_name=item.task_name, collector_key=item.collector_key,
            run_id=item.run_id, run_status=item.run_status, recovery_of_id=item.recovery_of_id,
            recheck_of_id=item.recheck_of_id, target_date=item.target_date, origin=item.origin,
            checked_at=item.checked_at, rule_version=item.rule_version, status=item.status,
            upstream_partial=item.upstream_partial, source_count=len(item.source_states),
            complete_sources=list(item.source_states.values()).count("complete"), gap_count=item.gap_count,
            resolved_by_id=resolved if item.status != "complete" else None, sources=sources,
        ))
    return result


def history(db, owner_id, *, limit=20, before_id=None, target_date=None):
    query = select(Check).where(Check.owner_user_id == owner_id)
    if before_id is not None:
        query = query.where(Check.id < before_id)
    if target_date is not None:
        query = query.where(Check.target_date == target_date)
    items = list(db.scalars(query.order_by(Check.id.desc()).limit(limit + 1)))
    return QualityHistory(items=_render(db, items[:limit]), has_more=len(items) > limit)


def detail(db, owner_id, check_id, *, recheck=False):
    item = owned(db, owner_id, check_id)
    if recheck:
        item = record(db, event_key=f"manual:{uuid4().hex}", owner_user_id=owner_id,
                      task_id=item.task_id, task_name=item.task_name, key=item.collector_key,
                      day=item.target_date, origin="recheck", recheck_of_id=item.id)
    return _render(db, [item], detail=True)[0]
