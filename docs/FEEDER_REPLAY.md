# Shared feeder replay

With Node 24 and Python 3.11, run `npm ci` and `npm run dev` from the repository root. In a second terminal, run `python -m pip install -e "./backend[dev]"` from the root, then `python -m uvicorn app.main:app --port 8000`. Open `http://localhost:3000/dashboard/coordinator`. The local replay uses the built-in synthetic profile when the historical CSV is absent. It runs without Supabase configuration. See [Setup](SETUP.md) for the household dashboard.

Six 8 kW chargers each need a contiguous hour to deliver 8 kWh. The feeder limit is 20 kW, including a fixed 2 kW background load. Independent carbon-greedy scheduling gives each bay the same optimistic view of capacity. Centralized ASAP places charges at their earliest feasible times under the shared limit, ordered by deadline. Coordinated CP-SAT enforces the limit in every slot and optimizes a combination of carbon and delay. Average delay weights each bay equally. Worst-case delay penalizes the largest mean delay among the bays. Both policies measure delay against centralized ASAP.

**Simulate missed start** advances the replay by one 30-minute slot and runs the receding-horizon planner on the remaining work. The missed charge becomes eligible to move, while allocations inside the commitment window stay fixed. The replay publishes a revised scenario only when commitments, feeder capacity, energy and deadlines hold. The URL records the replay inputs so a reload recomputes the scenario. Live account schedules have a separate authenticated execution lifecycle.

**All bays due in two hours** requests 48 kWh in a window with at most 36 kWh of charging headroom. The solver checks the two-hour deadline, then tests a one-hour extension with the same loads and feeder limit.

## Historical intensity

With the backend installed, run `python backend/scripts/fetch_feeder_grid.py` from the repository root. The command writes the published half-hourly `actual` values for 00:00 to 06:00 UTC on December 1, 2026 to the ignored `backend/data/feeder-grid.csv`. Once present, the replay reads it locally through the strict CSV provider. The application labels the region and date and rejects incomplete snapshots. The normal carbon provider configuration remains independent of this replay.

Data from the [NESO Carbon Intensity API](https://carbonintensity.org.uk/) for Great Britain, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The fetch script selects the `actual` field from the [daily series](https://api.carbonintensity.org.uk/intensity/date/2026-12-01). Estimated emissions use flexible charging energy multiplied by average grid intensity. Feeder demand includes background power. The loads and events are simulated in both modes.

## Reproduce the results

```sh
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=MAX&disruption=true'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=AVG'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=short-deadline&fairness=MAX'
```
