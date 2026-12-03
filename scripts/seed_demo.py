"""Seed three synthetic histories through the authenticated ingestion API."""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from urllib.request import Request, urlopen

origin = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090"
ingest_key = os.environ["HEALTH_INGEST_KEY"]
read_key = os.environ["HEALTH_READ_KEY"]
as_of = datetime.now(timezone.utc).replace(second=0, microsecond=0)
samples = []
for service, error_base, latency, cpu, growth in (
    ("identity-api", 1, 155, 32, 0),
    ("billing-worker", 4, 460, 62, 1),
    ("inventory-api", 1, 230, 44, 0),
):
    request = Request(f"{origin}/api/services/{service}/telemetry",
                      headers={"Authorization": f"Bearer {read_key}"})
    with urlopen(request, timeout=10) as response:
        existing = {datetime.fromisoformat(row["observed_at"]) for row in json.load(response)}
    for step in range(15):
        timestamp = as_of - timedelta(minutes=14 - step)
        if timestamp in existing:
            continue
        samples.append({
            "service": service,
            "observed_at": timestamp.isoformat(),
            "requests": 180,
            "errors": error_base + step * growth,
            "p95_ms": latency + step * growth * 38,
            "cpu_percent": min(100, cpu + step * growth * 2),
        })
if samples:
    data = json.dumps({"samples": samples}).encode()
    headers = {"Authorization": f"Bearer {ingest_key}", "Content-Type": "application/json"}
    with urlopen(Request(f"{origin}/api/telemetry", data, headers), timeout=10) as response:
        print(json.load(response))
else:
    print("Demo telemetry is already current.")
