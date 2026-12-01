# Shared feeder replay

Open `http://localhost:3000/dashboard/coordinator` after starting the frontend and backend. The built-in synthetic profile runs without Supabase configuration. [Local setup](SETUP.md)

## Workload and baselines

Six 8 kW chargers each need a contiguous hour to deliver 8 kWh. The feeder limit is 20 kW, including a fixed 2 kW background load. All three methods use the same loads, deadlines, and 30-minute intensity series.

| Method | Scheduling rule |
| --- | --- |
| Independent carbon-greedy | Each bay plans alone as if it had access to the full shared headroom. The combined load can exceed the feeder limit. |
| Centralized ASAP | Places each charge at its earliest feasible time under the feeder limit, processing deadlines in order. |
| Coordinated CP-SAT | Enforces capacity per slot and optimizes a weighted combination of carbon and participant delay. |

Delay is the positive difference from each bay’s centralized ASAP start. The average-delay objective weights each bay equally. The worst-case objective penalizes the largest mean delay across bays. Both objectives also include carbon, and different optimal schedules can tie on a given objective.

## Early departure

Pick a bay and unplug time to compare how much charge the car would have under centralized ASAP, the carbon-and-delay plan, and the early-charge guarantee. Each bay in the guarantee plan gets at least 4 kWh by hour two and exactly 8 kWh by hour six. That plan can pause between half-hour blocks at 8 kW. The comparison reads each original plan at the selected time. Full-plan emissions refer to the six-hour schedules.

With the historical snapshot, the guarantee delivered 4 kWh to every bay by hour two. At the same point, the worst-case-delay plan had delivered zero charge to all six bays, and ASAP had fully charged four. The guarantee cost 0.176 kg of estimated CO₂ compared with the optimal pausable schedule without the checkpoint. Both pausable solves used the same capacity and final energy targets.

## Recovery and infeasibility

**Simulate missed start** advances the replay clock 30 minutes from the first planned start and treats one of the first charges as missed. The receding-horizon planner accounts for simulated charging already delivered and replans the remaining work. The missed charge can move. The replay accepts a revised plan only if it preserves committed allocations, the feeder limit, required energy, and deadlines. Reloading reconstructs the replay from the URL parameters. Account schedules use separate authenticated execution endpoints and PostgreSQL storage.

**All bays due in two hours** requests 48 kWh in a window with at most 36 kWh of charging headroom. The solver checks the two-hour deadline, then tests a one-hour extension with the same loads and feeder limit.

## Historical intensity

With the backend installed, run `python backend/scripts/fetch_feeder_grid.py` from the repository root. This one-time fetch writes 12 published half-hourly `actual` values for 00:00 to 06:00 UTC on December 1, 2026 to the Git-ignored `backend/data/feeder-grid.csv`. The replay reads that file locally through the strict CSV provider, shows the region and date, and reports an error for incomplete coverage. With no snapshot file, it uses the labeled synthetic profile. The household carbon provider is configured separately.

Estimated charging emissions sum each slot’s charging energy in kWh times its grid intensity in gCO₂/kWh, then divide by 1,000 to report kgCO₂. Background electricity is included in feeder demand and excluded from all three charging-emissions totals. The loads and events are simulated in both modes.

Historical average intensity is published by NESO and its partners for Great Britain under CC BY 4.0. [NESO Carbon Intensity API](https://carbonintensity.org.uk/) · [Daily series](https://api.carbonintensity.org.uk/intensity/date/2026-12-01) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Reference run

Observed locally using the historical snapshot and six-hour deadline. These values describe this workload and solver run.

| Metric | Observed result |
| --- | --- |
| Independent charging | 50 kW peak, with 60 minutes above the 20 kW feeder limit |
| Coordinated charging | 18 kW peak, with zero minutes above the limit |
| Longest bay delay | 210 minutes with average delay and 150 minutes with worst-case delay |
| Estimated charging emissions | 3.528 kgCO₂ for centralized ASAP and 3.136 kgCO₂ for both coordinated plans |
| Missed-start recovery under worst-case delay | 18 kW peak, 48 kWh scheduled by the deadline, and one committed allocation preserved |
| Two-hour deadline | `INFEASIBLE`. The one-hour extension returned a feasible plan. |

## Reproduce the results

```sh
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=MAX&disruption=true'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=AVG'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=short-deadline&fairness=MAX'
```
