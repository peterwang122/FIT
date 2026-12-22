import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import pytest

from app.reports import store
from app.reports.catalog import ASHARE, FUTURES, REGIME, VIX
from app.services import market_regime_research as market


def snapshot(day, hour=21):
    target = date(2026, 10, day)
    return dict(target_date=target, as_of_at=datetime(2026, 10, day, hour),
                generated_at=datetime(2026, 11, 1, 20), model_approved=False,
                research_only=True, daily_points=[{"date": target}])


def test_late_backfill_and_same_day_revision(tmp_path, monkeypatch):
    path = tmp_path / "lightweight.json"
    report = snapshot(13)
    monkeypatch.setattr(market, "build_snapshot", lambda *_: report)
    assert market.publish_snapshot(None, report["target_date"], path=path) == report
    previous = path.read_bytes()
    for backfill in (snapshot(12), snapshot(13, 19)):
        backfill["generated_at"] = datetime(2026, 12, 2)
        assert not store.publish_report(REGIME, path, backfill)
        assert path.read_bytes() == previous
    revision = {**report, "generated_at": datetime(2026, 11, 1, 21)}
    for _ in range(2):
        assert store.publish_report(REGIME, path, revision)
    assert len(list((tmp_path / "daily").glob("*.json"))) == 4
    assert (tmp_path / "daily/2026-10-13-20261013T210000000000.json").read_bytes() == previous
    assert json.loads(path.read_bytes())["generated_at"] == "2026-11-01 21:00:00"


def test_concurrent_publishers_keep_most_recent(tmp_path):
    path = tmp_path / "report.json"
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda day: store.publish_report(REGIME, path, snapshot(day)), [4, 2, 7, 3, 8, 6, 1]))
    assert store.read_report(REGIME, path)["target_date"] == "2026-10-08"
    assert len(list((tmp_path / "daily").glob("*.json"))) == 7


@pytest.mark.parametrize("changes", [
    {"research_only": False}, {"model_approved": True}, {"live": True},
    {"daily_points": []}, {"target_date": "2026-10-22"}, {"as_of_at": "2026-10-06T23:00:00"},
])
def test_bad_evidence_cannot_replace_current(tmp_path, changes):
    path = tmp_path / "report.json"
    store.publish_report(REGIME, path, snapshot(5))
    previous = path.read_bytes()
    with pytest.raises(RuntimeError, match="格式无效"):
        store.publish_report(REGIME, path, {**snapshot(7), **changes})
    assert path.read_bytes() == previous
    assert len(list((tmp_path / "daily").glob("*.json"))) == 1


def test_archive_existing_report_and_skip_old_exports(tmp_path):
    path = tmp_path / "report.json"
    report = {"data_range": {"end": "2026-08-10"}, "generated_at": "2026-08-11T10:00:00+08:00", "waves": []}
    path.write_text(json.dumps(report))
    older = dict(report, data_range={"end": "2026-08-09"}, generated_at="2026-08-25T13:00:00")
    assert not store.publish_report(FUTURES, path, older, on_current=lambda _: pytest.fail("stale write"))
    assert len(list((tmp_path / ".report-history/futures").glob("*.json"))) == 2
    assert store.read_report(FUTURES, path) == report


def test_failed_replace_preserves_last_good_file(tmp_path, monkeypatch):
    path = tmp_path / "report.json"
    store.publish_report(REGIME, path, snapshot(2))
    replace = store.os.replace

    def fail_latest(source, dest):
        if dest == path:
            raise OSError("interrupted")
        replace(source, dest)

    monkeypatch.setattr(store.os, "replace", fail_latest)
    with pytest.raises(OSError):
        store.publish_report(REGIME, path, snapshot(3))
    assert store.read_report(REGIME, path)["target_date"] == "2026-10-02"
    assert not list(tmp_path.glob(".report.json-*"))


def test_vix_catalog_distinguishes_signal_from_coverage():
    report = {"index_summaries": [{"data_end": "2026-08-01"}, {"data_end": "2026-08-20T00:00:00"}]}
    info = store.describe(VIX, report)
    assert info["data_end_basis"] == "last_signal"
    assert info["data_end"] == date(2026, 8, 20)
    assert info["as_of_at"] is None and info["generated_at"] is None


def test_older_editorial_version_cannot_undo_review(tmp_path):
    path = tmp_path / "report.json"
    latest = store.read_report(ASHARE, ASHARE.path)
    store.publish_report(ASHARE, path, latest)
    assert not store.publish_report(ASHARE, path, dict(latest, version="ashare-outlook-2026-10-04-v1"))
    assert store.read_report(ASHARE, path) == latest
