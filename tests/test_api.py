import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from app.main import build_app

INGEST = {"Authorization": "Bearer integration-ingest-key-only"}
READ = {"Authorization": "Bearer integration-reader-key-only"}


@pytest.fixture
def database_url():
    if "HEALTH_TEST_DATABASE_URL" not in os.environ:
        yield "sqlite://"
        return
    base_url = make_url(os.environ["HEALTH_TEST_DATABASE_URL"])
    assert (base_url.database or "").endswith("_test")
    engine = create_engine(base_url)
    schema = f"test_{uuid4().hex}"
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        try:
            yield base_url.update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string(
                hide_password=False
            )
        finally:
            with engine.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
    finally:
        engine.dispose()


@pytest.fixture
def client(database_url):
    app = build_app(database_url, INGEST["Authorization"][7:], READ["Authorization"][7:])
    with TestClient(app) as http:
        yield http


def sample(service="inventory-api", *, minutes=1, errors=1, cpu=45, requests=180, latency=180):
    return {
        "service": service, "observed_at": (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(),
        "requests": requests, "errors": errors, "p95_ms": latency, "cpu_percent": cpu,
    }


def send(client, rows):
    return client.post("/api/telemetry", headers=INGEST, json={"samples": rows})


def test_probes_and_dashboard(client):
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").json() == {"status": "ready"}
    assert "Cloud Service Health" in client.get("/").text


def test_scoped_api_keys(client):
    assert client.get("/api/services").status_code == 401
    assert client.get("/api/services", headers=INGEST).status_code == 401
    response = client.post("/api/telemetry", headers=READ, json={"samples": [sample()]})
    assert response.status_code == 401
    assert client.get("/api/services", headers=READ).json() == []


def test_duplicate_retry_and_atomic_conflict(client):
    existing = sample()
    assert send(client, [existing]).json() == {"stored": 1, "duplicates": 0}
    assert send(client, [existing]).json() == {"stored": 0, "duplicates": 1}
    rejected = send(client, [sample("abc"), {**existing, "errors": 5}])
    assert rejected.status_code == 409
    assert [record["service"] for record in client.get("/api/services", headers=READ).json()] == ["inventory-api"]


def test_rejects_bad_data(client):
    assert send(client, [sample(errors=181)]).status_code == 422
    assert send(client, [sample(minutes=-15)]).status_code == 422
    assert send(client, [sample(cpu=104)]).status_code == 422
    assert send(client, [{**sample(), "observed_at": "2026-01-01T12:00:00"}]).status_code == 422


def test_risk_tracks_degradation(client):
    rows = [
        sample("stable-api", minutes=offset, errors=1, cpu=30, latency=110) for offset in range(1, 13)
    ] + [
        sample("strained-api", minutes=offset, errors=27 - offset, cpu=86, latency=900)
        for offset in range(1, 13)
    ]
    assert send(client, rows).json()["stored"] == 24
    stable, strained = client.get("/api/services", headers=READ).json()
    assert stable["current_status"] == "healthy"
    assert strained["current_status"] == "degraded"
    assert strained["risk"]["estimate"] > stable["risk"]["estimate"]
    assert strained["risk"]["horizon_minutes"] == 30
    assert strained["risk"]["drivers"]


def test_no_prediction_for_sparse_idle_or_stale_telemetry(client):
    assert send(client, [sample("sparse"), sample("stale", minutes=30), sample("idle", requests=0, errors=0)]).status_code == 200
    rows = {row["service"]: row for row in client.get("/api/services", headers=READ).json()}
    assert rows["idle"]["current_status"] == "idle"
    assert rows["stale"]["current_status"] == "stale"
    assert all(row["risk"] is None for row in rows.values())


def test_history_orders_by_observation(client):
    assert send(client, [sample(minutes=1), sample(minutes=21), sample(minutes=3)]).status_code == 200
    rows = client.get("/api/services/inventory-api/telemetry?minutes=15", headers=READ).json()
    assert len(rows) == 2
    assert rows[0]["observed_at"] < rows[1]["observed_at"]
