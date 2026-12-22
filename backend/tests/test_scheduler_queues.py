import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.workers.celery_app import celery_app
from app.workers.queues import WORKERS, queue_for_task, worker_command


@pytest.mark.parametrize(
    "kind,collector,queue",
    [
        ("notification", "option_minute_daily", "fit-notifications"),
        ("collection", "stock_daily", "fit-collections"),
        ("collection", "stock_hfq_single", "fit-collections"),
        ("collection", None, "fit-collections"),
        ("collection", "option_minute_daily", "fit-long"),
        ("collection", "exchange_option_daily", "fit-long"),
        ("collection", "exchange_option_stats_daily", "fit-collections"),
        ("collection", "stock_exchange_official_daily", "fit-long"),
        (" COLLECTION ", " Douyin_Coze_Emotion_Daily ", "fit-window"),
        ("other", "option_minute_daily", "celery"),
    ],
)
def test_run_queue_is_selected_from_task_definition(kind, collector, queue):
    config = {"collector_key": collector} if collector else None
    task = SimpleNamespace(task_type=kind, config_json=config)
    selected = queue_for_task(task)
    assert selected == queue
    route = celery_app.amqp.router.route({"queue": selected}, "tasks.execute_scheduled_task_run")
    assert route["queue"].name == queue


@pytest.mark.parametrize(
    "queue,names",
    [
        ("celery", ["check_codex_reset_watchdog", "execute_scheduled_task_run"]),
        ("fit-scheduler", ["dispatch_due_scheduled_tasks"]),
        ("fit-collections", [
            "collect_stock_data", "collect_stock_hfq_data", "collect_stock_qfq_data",
            "collect_index_hk_data", "collect_index_us_data",
        ]),
        ("wechat-miniapp", [
            "sync_wechat_miniapp", "sync_wechat_miniapp_data",
            "sync_wechat_miniapp_notification", "process_wechat_manual_notification_sync",
        ]),
    ],
)
def test_direct_and_legacy_task_routes(queue, names):
    assert celery_app.conf.worker_prefetch_multiplier == 1
    for name in names:
        route = celery_app.amqp.router.route({}, f"tasks.{name}")
        assert route["queue"].name == queue


@pytest.fixture
def scripts(monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())

    def load(name):
        path = Path(__file__).resolve().parents[2] / "scripts" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    return load("dev"), load("install_launchd")


def test_dev_and_launchd_workers_listen_to_one_queue_each(scripts, monkeypatch):
    dev, launchd = scripts
    expected = {
        "worker": ("celery", 1),
        "scheduler_worker": ("fit-scheduler", 1),
        "notifications_worker": ("fit-notifications", 1),
        "collections_worker": ("fit-collections", 2),
        "long_worker": ("fit-long", 1),
        "window_worker": ("fit-window", 1),
        "recovery_worker": ("fit-recovery", 1),
        "wechat_worker": ("wechat-miniapp", 1),
    }
    assert WORKERS == expected
    calls = []
    monkeypatch.setattr(dev, "run", lambda args, cwd: calls.append((args, cwd)) or 0)
    for name, (queue, concurrency) in expected.items():
        monkeypatch.setattr(sys, "argv", ["dev.py", name])
        assert dev.main() == 0
        service = launchd.SERVICES[name]
        assert service["label"] == "com.fit." + name.replace("_", "-")
        args = service["args"]
        command = args[args.index("--") + 1:]
        assert [arg for arg in command if arg.startswith("--queues=")] == [f"--queues={queue}"]
        assert f"--hostname={queue}@%h" in command
        assert f"--concurrency={concurrency}" in command
        assert "--prefetch-multiplier=1" in command
        windows = worker_command(str(dev.PYTHON), name, windows=True)
        assert "--concurrency=1" in windows
        assert calls[-1] == (windows if sys.platform.startswith("win") else command, dev.BACKEND_ROOT)
        assert service["cwd"] == dev.BACKEND_ROOT


def test_launchd_selective_install_validates_before_reloading(scripts, monkeypatch):
    _, launchd = scripts
    calls = []
    monkeypatch.setattr(launchd, "install", lambda name, write_only: calls.append((name, write_only)))
    for args in [[], ["worker", "invalid"]]:
        monkeypatch.setattr(sys, "argv", ["install_launchd.py", *args])
        with pytest.raises(SystemExit):
            launchd.main()
    assert not calls
    monkeypatch.setattr(sys, "argv", ["install_launchd.py", "long_worker", "long_worker"])
    assert launchd.main() == 0
    assert calls == [("long_worker", False)]
    calls.clear()
    monkeypatch.setattr(sys, "argv", ["install_launchd.py", "--write-only"])
    assert launchd.main() == 0
    assert calls == [(name, True) for name in launchd.SERVICES]
