import json
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base, Sample
from app.risk import FRESHNESS, MIN_REQUESTS, MIN_SAMPLES, RISK_WINDOW, error_rate, estimate_risk, utc
from app.schemas import ServiceHealth, ServiceId, TelemetryBatch

ROOT = Path(__file__).resolve().parent
bearer = HTTPBearer(auto_error=False)
Credential = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


def build_app(database_url: str, ingest_key: str, read_key: str) -> FastAPI:
    sqlite_memory = database_url == "sqlite://"
    options = {"poolclass": StaticPool, "connect_args": {"check_same_thread": False}} if sqlite_memory else {}
    engine = create_engine(database_url, pool_pre_ping=True, **options)
    model = json.loads((ROOT / "baseline_model.json").read_text())

    @asynccontextmanager
    async def lifespan(_app):
        if any(len(key.encode()) < 24 for key in (ingest_key, read_key)) or ingest_key == read_key:
            raise RuntimeError("Configure distinct ingestion and dashboard keys of 24 bytes or more")
        Base.metadata.create_all(engine)
        try:
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="Cloud-Native Health Monitoring & Risk Prediction", lifespan=lifespan)

    def session():
        with Session(engine) as db:
            yield db

    def authorize(credential: HTTPAuthorizationCredentials | None, key: str):
        if credential is None or not compare_digest(credential.credentials.encode(), key.encode()):
            raise HTTPException(401, "Invalid API key", headers={"WWW-Authenticate": "Bearer"})

    def ingestion_key(credential: Credential):
        authorize(credential, ingest_key)

    def dashboard_key(credential: Credential):
        authorize(credential, read_key)

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(db: Annotated[Session, Depends(session)]):
        try:
            db.execute(text("SELECT 1 FROM samples WHERE 1=0"))
        except SQLAlchemyError as exc:
            raise HTTPException(503, "Database unavailable") from exc
        return {"status": "ready"}

    @app.post("/api/telemetry", dependencies=[Depends(ingestion_key)])
    def ingest(batch: TelemetryBatch, db: Annotated[Session, Depends(session)]):
        insert = sqlite_insert if engine.dialect.name == "sqlite" else postgres_insert
        stored = 0
        # Stable lock order limits deadlocks when collectors retry overlapping batches.
        for sample in sorted(batch.samples, key=lambda row: (row.service, row.observed_at)):
            data = sample.model_dump()
            statement = insert(Sample).values(**data).on_conflict_do_nothing(
                index_elements=[Sample.service, Sample.observed_at]
            ).returning(Sample.service)
            if db.scalar(statement) is not None:
                stored += 1
                continue
            existing = db.get(Sample, (sample.service, sample.observed_at))
            if any(getattr(existing, field) != data[field] for field in ("requests", "errors", "p95_ms", "cpu_percent")):
                raise HTTPException(409, "A sample with that service and timestamp already has different values")
        db.commit()
        return {"stored": stored, "duplicates": len(batch.samples) - stored}

    def assess(service: str, latest: Sample, db: Session, now: datetime):
        last_seen = utc(latest.observed_at)
        samples = db.scalars(
            select(Sample).where(
                Sample.service == service,
                Sample.observed_at >= now - RISK_WINDOW,
                Sample.observed_at <= now,
            ).order_by(Sample.observed_at.desc()).limit(300)
        ).all()[::-1]
        if last_seen < now - FRESHNESS:
            status = "stale"
        elif latest.requests == 0:
            status = "idle"
        elif error_rate([latest]) >= 0.05 or latest.p95_ms >= 1000:
            status = "degraded"
        else:
            status = "healthy"
        risk = None
        recent_start = utc(samples[0].observed_at) if samples else now
        if (status not in {"stale", "idle"} and len(samples) >= MIN_SAMPLES
                and sum(sample.requests for sample in samples) >= MIN_REQUESTS
                and last_seen - recent_start >= timedelta(minutes=4)):
            risk = estimate_risk(samples, model)
        return ServiceHealth(service=service, current_status=status, last_observed=last_seen,
                             sample_count=len(samples), risk=risk)

    @app.get("/api/services", dependencies=[Depends(dashboard_key)], response_model=list[ServiceHealth])
    def services(db: Annotated[Session, Depends(session)], offset: Annotated[int, Query(ge=0)] = 0):
        now = datetime.now(timezone.utc)
        latest = select(Sample.service, func.max(Sample.observed_at).label("observed_at")).where(
            Sample.observed_at <= now
        ).group_by(Sample.service).subquery()
        rows = db.scalars(select(Sample).join(latest, (Sample.service == latest.c.service)
            & (Sample.observed_at == latest.c.observed_at))
            .order_by(Sample.service).offset(offset).limit(50)).all()
        return [assess(sample.service, sample, db, now) for sample in rows]

    @app.get("/api/services/{service}/telemetry", dependencies=[Depends(dashboard_key)])
    def telemetry(service: ServiceId, db: Annotated[Session, Depends(session)],
                  minutes: Annotated[int, Query(ge=5, le=1440)] = 60):
        now = datetime.now(timezone.utc)
        rows = db.scalars(select(Sample).where(
            Sample.service == service,
            Sample.observed_at >= now - timedelta(minutes=minutes),
            Sample.observed_at <= now,
        ).order_by(Sample.observed_at.desc()).limit(1440)).all()
        return [{"observed_at": utc(row.observed_at), "requests": row.requests, "errors": row.errors,
                 "p95_ms": row.p95_ms, "cpu_percent": row.cpu_percent} for row in reversed(rows)]

    app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="dashboard")
    return app


def create_app() -> FastAPI:
    return build_app(
        os.getenv("DATABASE_URL", "sqlite:///cloud-health.sqlite3"),
        os.getenv("HEALTH_INGEST_KEY", ""),
        os.getenv("HEALTH_READ_KEY", ""),
    )
