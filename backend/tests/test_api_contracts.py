from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import TypeAdapter

from app.api.deps.auth import get_current_user
from app.api.router import api_router
from app.main import app
from app.schemas.collection import ForexCollectResult, TaskStatusResult
from app.schemas.generate_types import OUTPUT, generate
from app.services.collection_catalog import collection_catalog
from app.services.research_service import ResearchService


@pytest.fixture
def client():
    # Use real router dependencies and response serialization without production startup hooks.
    application = FastAPI()
    application.include_router(api_router)
    user = SimpleNamespace(id=10, role="user")
    application.dependency_overrides[get_current_user] = lambda: user
    with TestClient(application) as session:
        yield session, user


def test_checked_in_client_types_match_openapi():
    document = app.openapi()
    assert generate(document) == OUTPUT.read_text(encoding="utf-8")
    assert "ApiResponse_dict_" not in document["components"]["schemas"]


def test_catalog_and_ashare_response_keep_all_fields(client):
    session, user = client
    assert session.get("/tasks/catalog").json()["data"] == collection_catalog()
    assert session.get("/research/ashare-outlook").json()["data"] == ResearchService().get_ashare_outlook()
    user.role = "guest"
    assert session.get("/research/ashare-outlook").status_code == 403
    assert session.post("/tasks/1/manual-emotions", json={}).status_code == 403


@pytest.mark.parametrize("endpoint,method,payload", [
    ("vix-option-analysis", "get_vix_option_analysis", {"index_summaries": [], "new_section": [None]}),
    ("csi1000-futures-analysis", "get_csi1000_futures_analysis", {"waves": [], "title": "历史", "custom": 2}),
])
def test_legacy_reports_do_not_lose_extra_fields_or_gain_nulls(client, monkeypatch, endpoint, method, payload):
    session, user = client
    monkeypatch.setattr(ResearchService, method, lambda self: payload)
    response = session.get("/research/" + endpoint)
    assert response.json()["data"] == payload
    user.role = "guest"
    assert session.get("/research/" + endpoint).status_code == 403


def test_upstream_and_celery_variants_are_lossless():
    adapter = TypeAdapter(ForexCollectResult)
    for fields in ({"status": "deduplicated", "message": "running"},
                   {"status": "SUCCESS", "upserted_rows": 7, "extra": "retained"}):
        payload = {**fields, "requested_at": "2026-12-21"}
        assert adapter.validate_python(payload) == payload
    for result in (None, {"type": "RuntimeError", "message": "failed"}, "done", 42):
        data = dict(task_id="id", state="SUCCESS", result=result, traceback=None)
        assert TaskStatusResult.model_validate(data).model_dump() == data
