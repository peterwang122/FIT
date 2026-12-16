"""Additive MySQL rollout. Run from backend before switching workers or API."""
import argparse

from sqlalchemy import inspect
from sqlalchemy.schema import CreateColumn, CreateIndex

from app.models.scheduled_task import ScheduledTask
from app.models.scheduled_task_run import ScheduledTaskRun


def statements(connection) -> list[str]:
    inspector = inspect(connection)
    changes = []
    for table, names in [
        (ScheduledTask.__table__, "audit_from audit_version"),
        (ScheduledTaskRun.__table__, "run_key plan target_date deadline_at queue_name delivery_state "
         "next_attempt_at publish_count attempt_count lease_token lease_until recovery_of_id "
         "recover_at mail_state wechat_state wechat_due_at wechat_attempts"),
    ]:
        if not inspector.has_table(table.name):
            raise RuntimeError(f"Missing base table {table.name}. Initialize the FIT schema first.")
        existing = {c["name"]: c for c in inspector.get_columns(table.name)}
        additions = []
        for name in names.split():
            col = table.c[name]
            if col.name in existing:
                actual = existing[col.name]
                if (not actual["nullable"] or actual["type"]._type_affinity != col.type._type_affinity
                        or getattr(actual["type"], "length", None) != getattr(col.type, "length", None)):
                    raise RuntimeError(f"Incompatible scheduler column {col}")
                continue
            assert col.nullable
            additions.append("ADD COLUMN " + str(CreateColumn(col).compile(dialect=connection.dialect)))
        if additions:
            changes.append(f"ALTER TABLE {table.name} " + ", ".join(additions) + ", ALGORITHM=INSTANT")
        indexes = {idx["name"]: idx for idx in inspector.get_indexes(table.name)}
        for idx in sorted(table.indexes, key=lambda x: x.name):
            if not idx.name.startswith(("uq_fit_", "ix_fit_")):
                continue
            if idx.name in indexes:
                found = indexes[idx.name]
                if found["column_names"] != list(idx.columns.keys()) or bool(found["unique"]) != bool(idx.unique):
                    raise RuntimeError(f"Incompatible scheduler index {idx.name}")
                continue
            changes.append(str(CreateIndex(idx).compile(dialect=connection.dialect)) + " ALGORITHM=INPLACE LOCK=NONE")
    return changes


def main():
    from app.db.session import engine
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="Add nullable columns and indexes without rewriting history")
    args = parser.parse_args()
    with engine.begin() as connection:
        changes = statements(connection)
        print(f"Scheduler schema: {len(changes)} changes")
        for sql in changes:
            print(sql)
        if args.apply and changes:
            connection.exec_driver_sql("SET SESSION lock_wait_timeout = 5")
            for sql in changes:
                connection.exec_driver_sql(sql)
            if statements(connection):
                raise RuntimeError("Incomplete scheduler migration")
            print("Verified scheduler columns and indexes.")


if __name__ == "__main__":
    main()
