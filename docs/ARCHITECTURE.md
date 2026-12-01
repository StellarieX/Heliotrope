# Architecture

## Shared feeder replay

The Next.js page at `/dashboard/coordinator` calls `GET /api/v1/coordination/replay` through `lib/api/client.ts`. FastAPI builds a fixed workload and a common horizon for each method. The coordinator runs greedy scheduling independently for each bay, runs CP-SAT jointly under the feeder limit, and runs centralized ASAP on the same merged input. A strict local CSV or the built-in synthetic profile supplies the intensity series. [Shared feeder scenarios and methodology](FEEDER_REPLAY.md)

The replay models a missed start with `RecedingHorizon`, the same replanning service used for account schedules. The replay applies stricter commitment handling by rejecting a candidate if the planner lifts the commitment freeze. The URL holds the scenario, fairness mode, and disruption flag. Reloading uses those inputs to reconstruct the result. The endpoint has no account session, database writes, hardware commands, or external grid requests at runtime.

## Account data and execution

The Next.js household dashboard uses the Supabase browser client for sign-in, profiles, and saved jobs. PostgreSQL row-level security isolates those records by owner. A separate `profile_directory` projection exposes the public username, display name, and photo.

FastAPI verifies the Supabase bearer token for account and execution operations. It reads and updates execution schedules through owner-filtered SQL in a private PostgreSQL schema. The runtime `heliotrope_api` role has a broad table policy so the service can also compute load-pool aggregates across active schedules. Owner scoping for execution schedule queries therefore depends on the application. [Security](../SECURITY.md)

Execution state is shared through PostgreSQL across service instances. Use server-only database credentials for FastAPI and a publishable key for the browser. The migration files are in `supabase/migrations`. [Deployment](DEPLOYMENT.md)
