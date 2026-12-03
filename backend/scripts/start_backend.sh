#!/bin/sh

# Replacement containers provision this optional dataset with the runtime
# credential. The fetcher publishes and verifies the CSV and sidecar together.
if [ -n "${ELECTRICITY_MAPS_API_KEY:-}" ]; then
    python -m scripts.fetch_feeder_grid --source india || printf '%s\n' 'India grid snapshot could not be provisioned.' >&2
else
    printf '%s\n' 'India grid snapshot provisioning skipped because the runtime credential is absent.' >&2
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
