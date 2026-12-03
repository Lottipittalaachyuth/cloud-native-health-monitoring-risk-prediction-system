"""Generate a local-only environment file without displaying credentials."""

import os
from secrets import token_hex

def private_file(path, flags):
    return os.open(path, flags, 0o600)


settings = "\n".join(f"{key}={token_hex(24)}" for key in (
    "HEALTH_DB_PASSWORD", "HEALTH_INGEST_KEY", "HEALTH_READ_KEY",
))

with open(".env", "x", encoding="utf-8", opener=private_file) as output:
    output.write(settings + "\n")
