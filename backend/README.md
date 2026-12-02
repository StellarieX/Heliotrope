# Heliotrope Backend

FastAPI turns appliance requirements, deadlines and carbon readings into schedules. The shared-feeder replay compares six simulated chargers. Household execution adds persistent plans, meter readings and user overrides. [Architecture](../docs/ARCHITECTURE.md)

## Run locally

From the repository root, activate a Python 3.11 environment and run:

```sh
python -m pip install -r backend/requirements.lock -e "./backend[dev]"
python -m uvicorn app.main:app --app-dir backend --port 8000
```

FastAPI serves interactive endpoint schemas at `http://localhost:8000/docs`. [Setup and sign-in](../docs/SETUP.md)

## Config

The service reads its configuration from process environment variables. [Configuration source](app/core/config.py)

| Variable | Default | Notes |
|---|---|---|
| `SUPABASE_URL` / `SUPABASE_PUBLISHABLE_KEY` | unset | Supabase project URL and publishable key |
| `SUPABASE_SECRET_KEY` / `DATABASE_URL` | unset | Server-only Auth admin key and PostgreSQL connection |
| `HELIOTROPE_ENV` | `development` | `production` disables the loopback dev CORS rule |
| `PORT` | `8000` | Listening port used by the container entry point and health check |
| `LOG_LEVEL` | `info` | |
| `CORS_ALLOW_ORIGINS` | empty | comma-separated, slashes stripped; `"*"` gets credential-less middleware; deployment hosts explicitly supplied by Vercel environment variables are added |
| `CARBON_PROVIDER` | `synthetic` | `weather` = live PROXY from Open-Meteo solar/wind (keyless; `CARBON_LAT/LON`); `synthetic` is a fixed test curve |
| `CARBON_CSV_PATH` | empty | required for csv provider (regular file, ≤5MB / ≤100k rows, finite values) |
| `CARBON_MAX_RANGE_DAYS` / `CARBON_CACHE_TTL_S` / `CARBON_SYNTHETIC_SEED` | `7` / `300` / `7` | tuning |
| `LOAD_INTELLIGENCE_PROVIDER` | `rule_based` | `jev`/`auto` ask Jev (TypeSafe System One, `app/services/jev_client.py`) when a key is set: two Choice questions classify a load (confidence = the weaker answer's calibrated confidence), one Score question rates importance for `/loads/prioritize`; cached, `JEV_MAX_CALLS_PER_MIN` cap, per-request fallback to the rules |
| `DEFAULT_LOAD_TIMEZONE` | `UTC` | naive datetimes in load normalization map to UTC with a warning |
| `JEV_API_KEY` (or `TYPESAFE_API_KEY`) | unset | Server-only key sent to `api.typesafe.ai` |
| `ELECTRICITY_MAPS_API_KEY` | unset | Shell environment variable for fetching the India Western Grid replay snapshot |
| `ELECTRICITY_MAPS_ZONE` | `US-CAL-CISO` | Zone for the generic external carbon provider |

## Execution lifecycle

A client advances a schedule by calling `POST /api/v1/schedules/{id}/tick`. A tick updates overdue jobs. Under the periodic or hybrid policy it can trigger a replan once the configured interval has elapsed. The manual policy leaves the replan decision to the user.

Meter integrations send readings to `POST /api/v1/schedules/{id}/telemetry`. The backend applies delivered energy to the job and records start or completion events. The state response identifies jobs with measured telemetry. The simulation endpoint supplies a separate way to exercise these transitions.

Execution requests carry a Supabase bearer token. PostgreSQL stores schedule versions and history under the verified owner. A plan can use a single capacity limit or one limit per slot. The API rejects capacity profiles whose length differs from the planning horizon. [Requests and responses](../docs/API.md)

## Tests

```bash
python -m pytest backend/tests -q   # from the repository root
```

Database-backed account tests and the separate end-to-end suite are documented in the repository test guide. [Test infrastructure](../docs/TEST_INFRA.md)
