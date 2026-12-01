# Architecture

## Shared feeder replay

The Next.js page at `/dashboard/coordinator` calls `GET /api/v1/coordination/replay` through `lib/api/client.ts`. FastAPI builds a fixed workload and a common 30-minute horizon across independent greedy scheduling, centralized ASAP, pure carbon-aware coordinated CP-SAT, and two-stage minimum-charge guarantee CP-SAT (`floor` in first 2 hours, `flex` in hours 2–6), enforcing `<= 8 kW` per bay in every slot. Two real-data grid modes are supported with zero synthetic fallback: `source=live` fetches live NESO `fw24h` data (cached in memory for 10 minutes and persisted to `feeder-grid-live.csv` + SHA-256 `.meta.json`, falling back only to that verified snapshot), and `source=audited` loads the SHA-256-verified historical Dec 1, 2026 NESO actuals (`feeder-grid.csv` + `.meta.json`); both return HTTP `503` if verified real data is unavailable. An IST-mapped `MPERC FY 2026-27 HT ToD` reference tariff prices charging-only energy in INR. [Shared feeder scenarios and methodology](FEEDER_REPLAY.md)

The replay models a missed start with `RecedingHorizon`, the same replanning service used for account schedules. `_recover` enforces completed-job status handling, atomic contiguity (`_assert_atomic_contiguity`), per-bay `<= 8 kW` limits, and rejects a candidate if the planner lifts the commitment freeze. The URL holds the scenario, grid source, fairness mode, guarantee flag, and disruption flag. Reloading uses those inputs to reconstruct the result. The endpoint has no account session or database writes at runtime.

## Account data and execution

The Next.js household dashboard uses the Supabase browser client for sign-in, profiles, and saved jobs. PostgreSQL row-level security isolates those records by owner. A separate `profile_directory` projection exposes the public username, display name, and photo.

FastAPI verifies the Supabase bearer token for account and execution operations. It reads and updates execution schedules through owner-filtered SQL in a private PostgreSQL schema. The runtime `heliotrope_api` role has a broad table policy so the service can also compute load-pool aggregates across active schedules. Owner scoping for execution schedule queries therefore depends on the application. [Security](../SECURITY.md)

Execution state is shared through PostgreSQL across service instances. Use server-only database credentials for FastAPI and a publishable key for the browser. The migration files are in `supabase/migrations`. [Deployment](DEPLOYMENT.md)
