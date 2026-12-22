from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Lock
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from kombu.exceptions import EncodeError
from redis.exceptions import RedisError

from app.api import routes_stock
from app.api.deps.auth import get_current_user
from app.main import app
from app.models.user import User
from app.services import task_idempotency_service as service


class FakeRedis:
    def __init__(self):
        self.values = {}
        self.lock = Lock()

    def set(self, key, value, *, nx=False, ex=None):
        assert ex
        with self.lock:
            if nx and key in self.values:
                return None
            self.values[key] = value
            return True

    def get(self, key):
        with self.lock:
            return self.values.get(key)

    def delete(self, key):
        with self.lock:
            self.values.pop(key, None)

    def eval(self, script, count, key, token, *replacement):
        with self.lock:
            if self.values.get(key) != token:
                return 0
            if replacement:
                self.values[key] = replacement[0]
            else:
                self.values.pop(key)
            return 1


class FakeTask:
    def __init__(self, name):
        self.name = name
        self.submissions = []
        self.states = {}
        self.lookups = []
        self.error = None

    def apply_async(self, *, kwargs, task_id, retry):
        assert not retry
        self.submissions.append((task_id, kwargs))
        if self.error:
            raise self.error

    def AsyncResult(self, task_id):
        self.lookups.append(task_id)
        state = self.states.get(task_id, "PENDING")
        return SimpleNamespace(state=state, ready=lambda: state == "SUCCESS", failed=lambda: False, result="ok")


@pytest.fixture
def api(monkeypatch):
    redis = FakeRedis()
    collect, hfq = FakeTask("collect"), FakeTask("hfq")
    monkeypatch.setattr(service, "redis_client", redis)
    monkeypatch.setattr(routes_stock, "collect_stock_data", collect)
    monkeypatch.setattr(routes_stock, "collect_stock_hfq_data", hfq)
    monkeypatch.setattr(app.router, "on_startup", [])
    user = User(id=1, username="root", role="root", nickname="root")
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: user)
    with TestClient(app, base_url="http://testserver/api/v1/stocks/") as client:
        yield SimpleNamespace(client=client, collect=collect, hfq=hfq, user=user, redis=redis)


def post(api, endpoint="collect", key="same-key", code="000001.SZ", **kwargs):
    return api.client.post(
        endpoint,
        json={"ts_code": code, **kwargs},
        headers={"Idempotency-Key": key} if key is not None else {},
    )


def test_same_normalized_parameters_share_task_but_changed_parameters_conflict(api):
    first = post(api, code=" 000001.sz ", start_date="2026-01-02").json()["data"]
    assert first["status"] == "submitted"
    duplicate = post(api, start_date="2026-01-02", end_date=None)
    assert duplicate.json()["data"] == {"task_id": first["task_id"], "status": "deduplicated"}
    assert post(api, start_date="2026-01-03").status_code == 409
    assert post(api, code="002594", start_date="2026-01-02").status_code == 409
    assert api.collect.submissions == [(first["task_id"], {
        "ts_code": "000001.SZ", "start_date": "2026-01-02", "end_date": None,
    })]


def test_operation_and_user_scope_cover_status_reads_and_submissions(api):
    first = post(api).json()["data"]["task_id"]
    hfq = post(api, endpoint="hfq-collect", code="002594").json()["data"]["task_id"]
    assert api.hfq.submissions[0][1]["stock_code"] == "002594"
    assert api.client.get("hfq-collect/" + first).status_code == 404
    assert api.client.get("collect/" + hfq).status_code == 404
    api.user.id = 2
    assert api.client.get("collect/" + first).status_code == 404
    assert api.client.get("hfq-collect/" + hfq).status_code == 404
    assert api.client.get("collect/unknown").status_code == 404
    assert not api.collect.lookups and not api.hfq.lookups
    other = post(api).json()["data"]["task_id"]
    assert len({first, hfq, other}) == 3
    api.collect.states[other] = "SUCCESS"
    assert api.client.get("collect/" + other).json()["data"]["result"] == "ok"


def test_hfq_collect_endpoint_resubmits_when_existing_task_finished(api):
    first = post(api, "hfq-collect").json()["data"]["task_id"]
    api.hfq.states[first] = "FAILURE"
    second = post(api, "hfq-collect").json()["data"]
    assert second["status"] == "submitted"
    assert second["task_id"] != first
    assert len(api.hfq.submissions) == 2


def test_concurrent_resubmissions_cannot_delete_successor(api, monkeypatch):
    first = post(api).json()["data"]["task_id"]
    api.collect.states[first] = "SUCCESS"
    both_read_old = Barrier(2, timeout=3)
    original = api.collect.AsyncResult

    def lookup(task_id):
        if task_id == first:
            both_read_old.wait()
        return original(task_id)

    monkeypatch.setattr(api.collect, "AsyncResult", lookup)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: post(api), range(2)))
    assert len(api.collect.submissions) == 2
    assert sum(r.status_code == 200 and r.json()["data"]["status"] == "submitted" for r in responses) == 1
    assert post(api).json()["data"]["task_id"] == api.collect.submissions[-1][0]


def test_no_key_allows_separate_requests_and_still_protects_status(api):
    a, b = [post(api, key=None).json()["data"]["task_id"] for _ in range(2)]
    assert a != b
    assert api.client.get("collect/" + a).status_code == 200
    api.user.id = 2
    assert api.client.get("collect/" + a).status_code == 404


@pytest.mark.parametrize("state", ["STARTED", "SUCCESS"])
def test_publish_ack_unknown_does_not_resend_or_claim_success(api, state):
    api.collect.error = TimeoutError("private error")
    response = post(api)
    assert response.status_code == 503 and "private error" not in response.text
    api.collect.error = None
    assert post(api).status_code == 503
    task_id = api.collect.submissions[0][0]
    assert response.headers["X-Task-ID"] == task_id
    api.collect.states[task_id] = state
    assert post(api).json()["data"] == {"task_id": task_id, "status": "deduplicated"}
    assert len(api.collect.submissions) == 1


def test_encode_failure_before_publish_releases_request(api):
    api.collect.error = EncodeError("bad encoding")
    assert post(api).status_code == 503
    api.collect.error = None
    assert post(api).json()["data"]["status"] == "submitted"


def test_redis_unavailable_fails_closed(api, monkeypatch):
    def unavailable(*args, **kwargs):
        raise RedisError("private error")

    monkeypatch.setattr(api.redis, "set", unavailable)
    assert post(api).status_code == 503
    assert post(api, key=None).status_code == 503
    assert not api.collect.submissions


def test_invalid_request_never_claims_a_key(api):
    assert post(api, key=" ").status_code == 422
    assert post(api, key="x" * 129).status_code == 422
    assert post(api, code=" ").status_code == 422
    assert post(api, start_date="2026-01-03", end_date="2026-01-02").status_code == 422
    assert not api.redis.values
