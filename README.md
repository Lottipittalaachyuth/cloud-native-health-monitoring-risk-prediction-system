# Cloud-Native Health Monitoring & Risk Prediction System

An internal service-health dashboard. It ingests timestamped request count, error count, P95 latency, and CPU utilization. Operators can inspect health state, recent telemetry, and a 30-minute incident-risk estimate. Ingestion and dashboard access use separate bearer keys.

![Risk dashboard with synthetic telemetry](docs/dashboard.jpg)

## Run the local stack

Python 3 and Docker Compose are required.

```sh
python3 scripts/configure_dev.py
docker compose up --build -d --wait
set -a
. ./.env
set +a
python3 scripts/seed_demo.py
```

Open [the dashboard](http://127.0.0.1:8090), enter the local `HEALTH_READ_KEY`, and select **View telemetry** for a service. The generated `.env` stays local. Re-run the seeder when you want fresh demo observations. The seeder leaves existing timestamps intact. The image runs as an unprivileged user. Compose stores telemetry in a PostgreSQL volume.

For a quick local run without Docker, install `requirements-dev.txt`, export the two generated keys, and run `python -m uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8090`. SQLite is used only when no `DATABASE_URL` is set.

## Telemetry API

Send one sample per minute per service to `POST /api/telemetry` with the ingestion key. Each request accepts 1 to 100 samples.

```json
{
  "samples": [
    {
      "service": "inventory-api",
      "observed_at": "2026-12-02T17:00:00Z",
      "requests": 180,
      "errors": 3,
      "p95_ms": 220,
      "cpu_percent": 41
    }
  ]
}
```

Use a current timestamp to see the sample in the current risk window. Timestamps require an explicit timezone. A service and timestamp identify one sample. Identical retries are accepted as duplicates. A conflicting retry rejects the entire batch with HTTP 409. The reader key can call `GET /api/services` and `GET /api/services/{service}/telemetry`. `/health/live` checks the process. `/health/ready` checks that the database and schema are accessible.

## Risk model

The supplied logistic regression is trained exclusively on simulated workloads. The positive label is at least three consecutive one-minute intervals at or above a 5% error rate in the following 30 minutes. Inference uses up to 15 minutes of observations and the same four features as training. A service with stale, idle, or insufficient data has no score. The dashboard shows feature contributions as drivers and identifies the estimate as simulation-trained.

Reproduce the model and its independent-seed synthetic holdout evaluation with `python3 -m scripts.train_baseline`. Synthetic evaluation checks the simulation and implementation. Operational use needs representative labeled incidents, stable collector cadence, service-specific thresholds, calibration, and a temporally held-out evaluation.

## Architecture and verification

```mermaid
flowchart LR
  Collector -->|Scoped ingestion key| API["FastAPI"]
  API --> PG["PostgreSQL"]
  Browser -->|Scoped dashboard key| API
  API --> Model["Versioned logistic baseline"]
  Probes --> API
```

`python -m pytest -q` exercises the API against SQLite. Supply `HEALTH_TEST_DATABASE_URL` for a disposable PostgreSQL database whose name ends in `_test`; test schemas are isolated and removed after each test. The GitHub Actions definition runs both database modes, reproduces the model, and builds the container image.

The deployment profile is a local single-tenant pilot. Before external hosting, configure HTTPS, network-level access controls, secret rotation, backups, telemetry retention, and a migration step that runs independently of app startup. This repository has no live AWS deployment or production telemetry.
