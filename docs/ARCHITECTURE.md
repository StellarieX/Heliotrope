# Architecture

## From a dashboard control to a charging plan

The coordinator page reads its initial settings from the URL. After Supabase resolves the browser session, the page sends the scenario, grid source, fairness setting, guarantee and disruption flags to FastAPI through `lib/api/client.ts`. The replay endpoint is public. Its workload contains six simulated charging bays and uses no account records.

1. **Choose a window.** `feeder_replay.py` loads twelve half-hour readings from NESO or a disk snapshot. The response includes the source, capture time and window bounds. A live request can return a previously captured window during an outage.
2. **Build the comparison.** Each method receives the same demands, deadlines and carbon series. Independent scheduling plans each bay in isolation. Centralized ASAP and coordinated CP-SAT see the shared capacity. The guarantee gives each bay an early charging stage and a later stage.
3. **Account for the result.** Feeder demand includes the background load. Charging emissions and rupee costs count only energy delivered to the bays. Carbon intensity follows the GB grid window. Tariff bands follow the clock in India.
4. **Replay a disruption.** The receding-horizon service takes completed work and committed allocations into account before proposing a replacement plan. If a missed start makes the deadline impossible, the replay returns that outcome to the dashboard.

The same URL restores the controls. Select the audited source to compare results against a fixed window. [Replay methodology](FEEDER_REPLAY.md)

## Household schedules and ownership

The browser writes profiles and saved loads through the Supabase client. PostgreSQL row-level security restricts those records to their owner. A separate `profile_directory` projection supplies the public profile view.

For execution operations, the browser sends a Supabase bearer token to FastAPI. The backend verifies the user and scopes schedule reads and updates by owner in a private PostgreSQL schema. The service role also reads active plans across owners to compute aggregate load-pool statistics. Individual schedules and job names stay out of the pool response. [Security](../SECURITY.md)

Execution state survives backend restarts in PostgreSQL. Runtime feeder snapshots use the backend filesystem and have a separate lifetime. [Deployment and migration](DEPLOYMENT.md)
