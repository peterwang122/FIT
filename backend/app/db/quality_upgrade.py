"""Replay pilot rules against current stored data. Only --save appends observations."""
import argparse
from datetime import date, timedelta

from sqlalchemy import select, text

from app.db.session import SessionLocal, engine
from app.models.collection_quality_check import CollectionQualityCheck as Check
from app.models.scheduled_task import ScheduledTask as Task
from app.models.scheduled_task_run import ScheduledTaskRun as Run
from app.services import collection_quality as quality
from app.services.market_calendar_service import MarketCalendarService
from app.services.task_service import COLLECTION_DATA_PROBES


def legacy_failures(db, key, day):
    # Equivalent target counts to the old thresholds, without MAX across all history.
    failures = []
    for probe in COLLECTION_DATA_PROBES[key]:
        count = "COUNT(*)" if not probe.distinct_count_column else "COUNT(DISTINCT bar_time)"
        sql = f"SELECT {count} FROM {probe.table_name} WHERE trade_date = :day {probe.where_sql}"
        if db.scalar(text(sql), {**probe.params, "day": day}) < probe.minimum_rows:
            failures.append(probe.label)
    return failures


def replay(db, start, end, *, save=False):
    if end < start or end - start > timedelta(days=30) or end >= quality.now_local().date():
        raise ValueError("请选择已结束的 1 到 31 个自然日")
    sessions = MarketCalendarService().cn_stock_session_dates(start, end)
    tasks = list(db.scalars(select(Task).where(
        Task.task_type == "collection",
        Task.config_json["collector_key"].as_string().in_(quality.PILOTS),
    ).order_by(Task.id)))
    for n in range((end - start).days + 1):
        day = start + timedelta(days=n)
        if day.isoformat() not in sessions:
            print(day, "休市")
            continue
        for task in tasks:
            key = task.config_json["collector_key"]
            failures = legacy_failures(db, key, day)
            if save:
                run = db.scalar(select(Run).where(
                    Run.scheduled_task_id == task.id, Run.target_date == day, Run.finished_at.is_not(None),
                    Run.plan["task"]["config_json"]["collector_key"].as_string() == key,
                    Run.trigger_type == "schedule",
                ).order_by(Run.id.desc()).limit(1))
                if run:
                    entry = quality.capture_run(db, run, replay=True)
                else:
                    # Older runs didn't freeze the target. Do not infer their parameters.
                    entry = quality.record(db, event_key=f"replay:{task.id}:{key}:{day}:{quality.VERSION}",
                                           task_id=task.id, task_name=task.name, owner_user_id=task.owner_user_id,
                                           key=key, day=day, origin="replay")
                status, sources = entry.status, [quality.QualitySource.model_validate(s) for s in entry.sources]
            else:
                status, sources = quality.evaluate(db, key, day)
            print(day, key, "old_failed", len(failures), "now", status, "gaps", sum(len(s.gaps) for s in sources),
                  "unverified", [s.key for s in sources if s.status == "unverified"],
                  {kind: (sum(s.actual for s in sources if s.kind == kind),
                          sum(s.expected or 0 for s in sources if s.kind == kind))
                   for kind in sorted({s.kind for s in sources})}, flush=True)
            db.rollback()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.save:
        Check.__table__.create(engine, checkfirst=True)
    with SessionLocal() as db:
        replay(db, args.start, args.end, save=args.save)
