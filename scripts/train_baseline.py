"""Train a repeatable reference model on simulated service degradation."""

import json
import random
from dataclasses import dataclass
from pathlib import Path

from app.risk import FEATURES, features, sigmoid


@dataclass(frozen=True)
class Window:
    requests: int
    errors: int
    p95_ms: float
    cpu_percent: float


def window(rng, pressure):
    requests = rng.randint(130, 210)
    error_probability = min(0.7, max(0.001, (pressure - 0.24) ** 2 * 0.075 if pressure > 0.24 else 0.001))
    errors = sum(rng.random() < error_probability for _ in range(requests))
    latency = max(50, 100 + 390 * pressure**2 + rng.gauss(0, 40))
    cpu = min(100, max(0, 20 + pressure * 47 + rng.gauss(0, 4)))
    return Window(requests, errors, latency, cpu)


def scenarios(seed, count):
    rng = random.Random(seed)
    for _ in range(count):
        base = rng.uniform(0.05, 1.35)
        trend = rng.uniform(-0.035, 0.045)
        observations = [window(rng, max(0, base + trend * minute)) for minute in range(-14, 1)]
        shock = rng.gauss(0, 0.22)
        unhealthy = 0
        incident = False
        for minute in range(1, 31):
            snapshot = window(rng, max(0, base + trend * minute + shock))
            unhealthy = unhealthy + 1 if snapshot.errors / snapshot.requests >= 0.05 else 0
            incident |= unhealthy >= 3
        yield features(observations), int(incident)


def train(train_examples, iterations=800):
    weights = [0.0] * len(FEATURES)
    intercept = 0.0
    for _ in range(iterations):
        intercept_gradient = 0.0
        gradients = [0.0] * len(weights)
        for inputs, target in train_examples:
            error = sigmoid(intercept + sum(x * w for x, w in zip(inputs, weights, strict=True))) - target
            intercept_gradient += error
            for index, value in enumerate(inputs):
                gradients[index] += error * value
        scale = 0.18 / len(train_examples)
        intercept -= scale * intercept_gradient
        weights = [
            weight * 0.9999 - scale * gradient
            for weight, gradient in zip(weights, gradients, strict=True)
        ]
    return {
        "version": "simulation-logistic-v1",
        "intercept": round(intercept, 10),
        "weights": [round(weight, 10) for weight in weights],
    }


def evaluate(model, examples):
    predictions = [
        (sigmoid(model["intercept"] + sum(x * w for x, w in zip(inputs, model["weights"], strict=True))), target)
        for inputs, target in examples
    ]
    brier = sum((prediction - target)**2 for prediction, target in predictions) / len(predictions)
    base_rate = sum(target for _, target in predictions) / len(predictions)
    return {
        "synthetic_holdout_samples": len(predictions),
        "synthetic_holdout_incidents": sum(target for _, target in predictions),
        "brier_score": round(brier, 4),
        "holdout_prevalence_baseline_brier": round(base_rate * (1 - base_rate), 4),
    }


if __name__ == "__main__":
    development = list(scenarios(seed=179, count=600))
    holdout = list(scenarios(seed=684, count=200))
    model = train(development)
    destination = Path(__file__).resolve().parents[1] / "app" / "baseline_model.json"
    destination.write_text(json.dumps(model, indent=2) + "\n")
    print(json.dumps(evaluate(model, holdout), indent=2))
