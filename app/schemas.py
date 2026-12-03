from datetime import datetime, timedelta, timezone
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

ServiceId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,64}$")]
Count = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]


class Telemetry(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    service: ServiceId
    observed_at: AwareDatetime
    requests: Count
    errors: Count
    p95_ms: Annotated[float, Field(ge=0, le=600_000)]
    cpu_percent: Annotated[float, Field(ge=0, le=100)]

    @model_validator(mode="after")
    def verify_window(self):
        if self.errors > self.requests:
            raise ValueError("Error count cannot exceed request count")
        if self.observed_at > datetime.now(timezone.utc) + timedelta(minutes=2):
            raise ValueError("Telemetry timestamp is too far in the future")
        self.observed_at = self.observed_at.astimezone(timezone.utc)
        return self


class TelemetryBatch(BaseModel):
    samples: Annotated[list[Telemetry], Field(min_length=1, max_length=100)]


class Risk(BaseModel):
    estimate: float
    level: str
    drivers: list[str]
    model: str
    horizon_minutes: int = 30


class ServiceHealth(BaseModel):
    service: str
    current_status: str
    last_observed: datetime
    sample_count: int
    risk: Risk | None
