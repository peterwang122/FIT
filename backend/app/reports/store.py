"""Read validated JSON and publish local snapshots under a per-report writer lock."""

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from .catalog import REGIME, VIX, Evidence, Report, evidence
from .validation import validate


def read_report(spec: Report, path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"{spec.title}尚未生成") from exc
    except (OSError, ValueError) as exc:
        raise RuntimeError(f"{spec.title}读取失败") from exc
    validate(spec, payload)
    return payload


def _encode(value):
    if isinstance(value, (date, Decimal)):
        return str(value)
    raise TypeError(f"Unsupported evidence type {type(value)!r}")


def _digest(payload: dict) -> str:
    data = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


def describe(spec: Report, payload: dict) -> dict:
    return {"name": spec.name, "purpose": "research_only", "sha256": _digest(payload),
            "data_end_basis": "last_signal" if spec == VIX else "market_date",
            **asdict(validate(spec, payload))}


@contextmanager
def _writer_lock(path: Path):
    # Keep the lock on a stable inode across atomic replacements of the JSON.
    with path.with_name(f".{path.name}.publish.lock").open("a+b") as handle:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _archive(spec: Report, path: Path, payload: dict, info: Evidence, data: bytes) -> None:
    digest = _digest(payload)
    if spec == REGIME and info.as_of_at:
        stem = f"{info.data_end}-{info.as_of_at:%Y%m%dT%H%M%S%f}"
        archive = path.parent / "daily" / f"{stem}.json"
        if archive.exists():
            if _digest(read_report(spec, archive)) == digest:
                return
            archive = archive.with_name(f"{stem}-{digest}.json")
    else:
        archive = path.parent / ".report-history" / spec.name / f"{info.data_end}-{digest}.json"
    if not archive.exists():
        atomic_write(archive, data)


def publish_report(spec: Report, path: Path, report: dict, *,
                   on_current: Callable[[dict | None], None] | None = None) -> bool:
    """Archive every distinct version. A late backfill may never roll back the latest JSON."""
    data = (json.dumps(report, ensure_ascii=False, separators=(",", ":"), default=_encode,
                       allow_nan=False) + "\n").encode()
    payload = json.loads(data)
    info = validate(spec, payload, publishing=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _writer_lock(path):
        previous = read_report(spec, path) if path.exists() else None
        if previous is not None:
            prior = evidence(spec, previous)
            _archive(spec, path, previous, prior, path.read_bytes())
        _archive(spec, path, payload, info, data)
        if previous is not None and info.order() < prior.order():
            return False
        if on_current:
            on_current(previous)
        atomic_write(path, data)
        return True
