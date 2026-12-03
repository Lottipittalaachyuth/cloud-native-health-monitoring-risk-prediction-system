"""The feature and outcome contract shared by training and inference."""

from datetime import datetime, timedelta, timezone
from math import exp
from statistics import mean

FEATURES = ("Error rate", "Latency", "CPU utilization", "Rising errors")
RISK_WINDOW = timedelta(minutes=15)
FRESHNESS = timedelta(minutes=5)
MIN_SAMPLES = 5
MIN_REQUESTS = 50


def utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def error_rate(samples) -> float:
    requests = sum(sample.requests for sample in samples)
    return sum(sample.errors for sample in samples) / requests if requests else 0.0


def features(samples) -> list[float]:
    midpoint = len(samples) // 2
    earlier, recent = samples[:midpoint], samples[midpoint:]
    return [
        min(error_rate(samples) / 0.10, 3.0),
        min(mean(sample.p95_ms for sample in samples) / 1000, 3.0),
        mean(sample.cpu_percent for sample in samples) / 100,
        min(max(error_rate(recent) - error_rate(earlier), 0) / 0.10, 3.0),
    ]


def sigmoid(value: float) -> float:
    return 1 / (1 + exp(-max(-60, min(60, value))))


def estimate_risk(samples, model) -> dict:
    values = features(samples)
    contributions = [value * weight for value, weight in zip(values, model["weights"], strict=True)]
    estimate = round(sigmoid(model["intercept"] + sum(contributions)), 3)
    drivers = sorted(zip(FEATURES, contributions, strict=True), key=lambda item: item[1], reverse=True)
    level = "high" if estimate >= 0.7 else "elevated" if estimate >= 0.35 else "low"
    return {
        "estimate": estimate,
        "level": level,
        "model": model["version"],
        "drivers": [name for name, impact in drivers if impact > 0.25][:3],
    }
