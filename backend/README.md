# Heliotrope Backend

FastAPI service: scheduling (ASAP/greedy/CP-SAT), carbon signals, forecasting,
load classification and validation, shared-feeder coordination, and account
execution. The public replay runs a fixed charging workload without credentials.
Account schedules use Supabase Auth and PostgreSQL. [Architecture](../docs/ARCHITECTURE.md)

## Run

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"   # from backend/
.venv/Scripts/python -m uvicorn app.main:app --port 8000
```

Docs: `http://localhost:8000/docs`.

## Config

All from environment (`app/core/config.py:1`):

| Variable | Default | Notes |
|---|---|---|
| `SUPABASE_URL` / `SUPABASE_PUBLISHABLE_KEY` | unset | Supabase project URL and publishable key |
| `SUPABASE_SECRET_KEY` / `DATABASE_URL` | unset | Server-only Auth admin key and PostgreSQL connection |
| `HELIOTROPE_ENV` | `development` | `production` disables the loopback dev CORS rule |
| `PORT` | `8000` | non-integer values fail fast at import |
| `LOG_LEVEL` | `info` | |
| `CORS_ALLOW_ORIGINS` | empty | comma-separated, slashes stripped; `"*"` gets credential-less middleware; Vercel hosts auto-trusted |
| `CARBON_PROVIDER` | `synthetic` | `weather` = live PROXY from Open-Meteo solar/wind (keyless; `CARBON_LAT/LON`); `synthetic` is a fixed test curve |
| `CARBON_CSV_PATH` | empty | required for csv provider (regular file, ≤5MB / ≤100k rows, finite values) |
| `CARBON_MAX_RANGE_DAYS` / `CARBON_CACHE_TTL_S` / `CARBON_SYNTHETIC_SEED` | `7` / `300` / `7` | tuning |
| `LOAD_INTELLIGENCE_PROVIDER` | `rule_based` | `jev`/`auto` ask Jev (TypeSafe System One, `app/services/jev_client.py`) when a key is set: two Choice questions classify a load (confidence = the weaker answer's calibrated confidence), one Score question rates importance for `/loads/prioritize`; cached, `JEV_MAX_CALLS_PER_MIN` cap, per-request fallback to the rules |
| `DEFAULT_LOAD_TIMEZONE` | `UTC` | naive datetimes in load normalization map to UTC with a warning |
| `JEV_API_KEY` (or `TYPESAFE_API_KEY`) / `ELECTRICITY_MAPS_API_KEY` / `ELECTRICITY_MAPS_ZONE` | unset / unset / `US-CAL-CISO` | reserved, never sent to the browser; the Jev key goes only to `api.typesafe.ai` |

## Endpoints

Endpoints under `/api/v1` include:

- `GET /health`
- `DELETE /account` (authenticated; 204 on success)
- `GET /schedules/active` (authenticated)
- `GET /carbon`, `POST /carbon/forecast`, `/carbon/forecast/evaluate`, `/carbon/forecast/backtest`
- `POST /loads/classify`, `POST /loads/validate`
- `POST /schedule`, `POST /schedule/compare`
- `POST /coordination/schedule`, `POST /coordination/compare`
- `GET /coordination/replay` (public, stateless comparison, Hour-2 minimum-charge readiness, ToD INR cost, and missed-start replay)
- `POST /schedules/plan`, `POST /schedules/plan-coordinated`,
  `GET /schedules/{id}/state`, `GET /schedules/{id}/history`,
  `POST /schedules/{id}/events`, `POST /schedules/{id}/replan`,
  `POST /schedules/{id}/tick`, `POST /schedules/{id}/telemetry`,
  `POST /schedules/{id}/override`, `POST /simulation/{id}/advance`

Time-driven scheduling: no in-process cron. A client daemon calls
`POST /schedules/{id}/tick {now}` every N minutes; the tick records
`CLOCK_ADVANCED`, marks overdue starts `MISSED`, and auto-replans via the
same replan path with reason `PERIODIC` when the policy is
`PERIODIC`/`HYBRID` and `reoptimization_interval_minutes` has elapsed since
`last_replan_at` (else the current version's `created_at`). `MANUAL` never
auto-replans.

Real telemetry: `POST /schedules/{id}/telemetry {job_id, timestamp?,
energy_kwh? (≥0), power_kw? (≥0)}` ingests validated meter readings
(`app/services/meter_provider.py:1`) alongside the deterministic simulator
(`SIMULATED`). Readings reuse the event path (`JOB_STARTED`/`JOB_COMPLETED`
+ `energy_delivered_kwh`); jobs with measured data report `source:
"MEASURED"` in state, others `"SIMULATED"`. No MQTT/OCPP/Modbus driver is
bundled yet — drivers push through this endpoint.

Execution and account endpoints require a verified Supabase bearer token and scope data to its owner. CORS restricts browser origins and does not provide authentication. Invalid bodies return 422 with `code:
invalid_request` (`app/main.py:56`); all errors carry `{detail, code,
message}`. Naive datetimes are 422; `resolution_minutes` must be one of
5/15/30/60; `coverage` is in (0,1).

Time-varying shared capacity: `SharedResource.capacity_profile_kw` (per-slot
kW, length == horizon slots) overrides the scalar `capacity_kw` per slot; the
scalar remains the default. Enforced as a hard per-slot constraint in the
coordinated CP-SAT model, the validator, and the simulator's capacity check;
a length mismatch is 422 `invalid_request`. The replan body accepts the same
`capacity_profile_kw` (scalar-only replan clears a previous profile).

See the API reference for the request and response fields. [API](../docs/API.md)

## Tests

```bash
.venv/Scripts/python -m pytest tests -q   # from backend/
```

Database-backed account tests and the separate end-to-end suite are documented in the repository test guide. [Test infrastructure](../docs/TEST_INFRA.md)

## Storage

Execution records are stored in PostgreSQL, scoped to the authenticated user. See `../docs/DEPLOYMENT.md` for setup and legacy import.
