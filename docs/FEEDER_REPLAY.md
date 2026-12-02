# Shared feeder replay

Open `http://localhost:3000/dashboard/coordinator` and sign in. Choose **Live NESO now** for the current window, **Audited Dec 1 actuals** to reproduce the reference run, or **India Western Grid (IN-WE)** to replay a verified Electricity Maps history window. [Local setup](SETUP.md)

## Workload and baselines

Six 8 kW chargers (`bay-1` through `bay-6`) each require `8 kWh` (`48 kWh` total). The feeder limit is `20 kW`, including a fixed `2 kW` background demand (`18 kW` net charging headroom, allowing at most 2 concurrent 8 kW bays). All policies use the same loads, deadlines, and 30-minute carbon intensity and tariff series.

| Method | Scheduling rule |
| --- | --- |
| Independent carbon-greedy | Each bay plans alone with the optimistic whole-feeder headroom. Combined demand can exceed 20 kW. |
| Centralized ASAP | Places each charge at its earliest feasible time under the feeder limit, ordered by deadline. |
| Pure carbon-aware CP-SAT | Jointly enforces the 20 kW feeder limit per slot and minimizes carbon and participant delay. |
| Minimum-charge guarantee CP-SAT | Reserves one half-hour per bay in the first two hours and one in the remaining four hours. |

The coordinator measures delay from each job’s earliest-feasible start under centralized ASAP. The fairness setting determines how those delays enter the joint objective. `MAX` penalizes the largest participant delay, and `AVG` accounts for delay across participants. Several assignments can tie on the same objective, so an individual bay can move even when the total stays the same.

## Minimum-charge guarantee and early departure

Each bay needs two half-hours at 8 kW. The guarantee puts one half-hour in slots 0–3 and the other in slots 4–11. These windows meet at the hour-two checkpoint. They move with the start of the grid window, so the guarantee also works for an afternoon or evening replay.

Use the **Unplug a bay** controls (`Bay 1`–`Bay 6` buttons and time slider) to inspect cumulative charge, readiness status (`>= 4 kWh`), full-plan CO₂, and full-plan INR cost across Centralized ASAP, Pure carbon-aware CP-SAT, and Minimum-charge guarantee CP-SAT. The audited window illustrates three outcomes at hour two.

- Centralized ASAP leaves `Bay 5` and `Bay 6` at `0 kWh` (`2 / 6` stranded).
- Pure carbon-aware CP-SAT leaves all 6 bays at `0 kWh` (`6 / 6` stranded) while waiting for cleaner slots.
- Minimum-charge guarantee CP-SAT delivers `4 kWh` to every bay (`0 / 6` stranded) at a `0.176 kg CO₂` readiness cost relative to pure carbon-aware scheduling, while still saving `0.216 kg CO₂` and `₹44.80` compared with centralized ASAP.

## Recovery and infeasibility

**Simulate missed start** advances the replay clock 30 minutes from the first planned start and marks one started bay as `MISSED`. The receding-horizon planner accounts for already-delivered or completed allocations and replans the remaining work while preserving frozen commitments, feeder capacity, per-bay `<= 8 kW` bounds, atomic slot contiguity, total energy (`48 kWh`), and deadlines. Under `guarantee=true` on the audited Dec 1 snapshot (`started = slot 0`), recovery returns `OPTIMAL` (`18 kW` peak). On a falling intensity curve where Stage 1 starts at slot 1 (`started = slot 1`), only 4 bay-slots remain before Hour 2 for 5 remaining floors, so `_recover` reports `INFEASIBLE` without relaxing the Hour-2 deadline.

**All bays due in two hours** (`scenario=short-deadline`) requests `48 kWh` inside a 2-hour window with at most `36 kWh` of charging headroom. The solver proves `INFEASIBLE`, then verifies a 1-hour deadline extension (`OPTIMAL` / `FEASIBLE`).

## Live and audited grid data, offline cache, and ToD tariff provenance

| Grid selection | Readings | When the source is unavailable |
| --- | --- | --- |
| Live NESO now | Twelve half-hours beginning at the current UTC half-hour boundary. Each slot uses the published actual when available and otherwise uses the forecast. | On a handled provider failure, the backend tries the last live snapshot and returns `CACHED` with its original window and capture time. With no usable snapshot it returns `503 provider_unavailable`. |
| Audited Dec 1 actuals | Twelve actual readings in the fixed reference window beginning December 1, 2026 at 00:00 UTC. | Audited mode needs its own CSV and matching digest. Prepare it with `python backend/scripts/fetch_feeder_grid.py --source audited`. |
| India Western Grid (IN-WE) | A six-hour Electricity Maps history window. The fetcher prefers a start at 06:00 IST (05:30 IST for hourly data) and otherwise picks the latest complete window. One hourly reading covers two 30-minute slots. | India mode requires a verified India snapshot and returns `503 provider_unavailable` when it is missing or invalid. |

Live responses can be reused for ten minutes within the same UTC half-hour. The backend writes live readings to `backend/data/feeder-grid-live.csv` and the digest to `feeder-grid-live.meta.json` alongside it. Audited mode reads `feeder-grid.csv` and `feeder-grid.meta.json` from the same directory. Keep each CSV and its sidecar together. During publication, a temporary `.pending.json` journal preserves the previous verified snapshot until the new sidecar commits. An interrupted update can still serve the former snapshot. A missing or modified file fails verification unless it matches the exact recorded state of an interrupted update.

NESO CSVs record whether a slot used a forecast. Older live CSVs without these flags retain their original capture window and time, with `carbon.forecast_status` set to `unknown` and the readings treated as estimated. Run the audited fetch once to replace any older audited CSV that lacks per-slot flags. In cached mode, read the displayed window to see which hours the comparison covers.

Set `ELECTRICITY_MAPS_API_KEY` in your shell and run `python backend/scripts/fetch_feeder_grid.py --source india` from the repository root. This saves `backend/data/feeder-grid-in-we.csv` and `backend/data/feeder-grid-in-we.meta.json`. The sidecar records the window's start date in IST, the UTC bounds, the provider's granularity, whether any selected value is estimated, and the CSV digest. Keep both files together. To open the replay directly, append `?source=india` to the coordinator URL or the replay API URL. [Electricity Maps history](https://app.electricitymaps.com/docs/v3/reference/carbon-intensity/history)

Estimated charging emissions sum each slot’s charging energy (`kWh`) times its grid intensity (`gCO₂/kWh`) divided by `1,000`. Charging-only electricity cost (`₹`) uses the reference `MPERC FY 2026-27 HT` Time-of-Day tariff evaluated in IST (`UTC+5:30`): Night (`22:00–06:00 IST`) at `₹7.00/kWh`, Peak (`06:00–09:00`, `17:00–22:00 IST`) at `₹8.40/kWh` (`+20%`), and Solar (`09:00–17:00 IST`) at `₹5.60/kWh` (`-20%`). The `2 kW` background demand is excluded from both CO₂ and INR totals.

Carbon intensity data is published by NESO and its partners for Great Britain under CC BY 4.0. [NESO Carbon Intensity API](https://carbonintensity.org.uk/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Reference run

Observed on the December 1, 2026 historical snapshot (`fairness=MAX`):

| Strategy | Peak kW | Overload | Min @ Hr 2 | Stranded @ Hr 2 | Est. CO₂ | Readiness cost (CO₂) | Est. Cost (INR) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Independent carbon-greedy | 50 kW | 60 min | 0.0 kWh | 6 / 6 | 3.000 kg | — | ₹268.80 |
| Centralized ASAP | 18 kW | 0 min | 0.0 kWh | 2 / 6 | 3.528 kg | — | ₹392.00 |
| Pure carbon-aware CP-SAT | 18 kW | 0 min | 0.0 kWh | 6 / 6 | 3.136 kg | — | ₹313.60 |
| Minimum-charge guarantee CP-SAT | 18 kW | 0 min | 4.0 kWh | 0 / 6 | 3.312 kg | +0.176 kg | ₹347.20 |

The readiness cost compares the guarantee with a pausable charging schedule that has no early minimum. The API reports this difference when both solves are optimal. The ordinary coordinated strategy uses continuous one-hour charges.

## Reproduce the results

Start the backend and prepare the audited snapshot with `python backend/scripts/fetch_feeder_grid.py --source audited`. The second request below selects the fixed window used in the table.

```sh
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=MAX&source=live'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=MAX&source=audited&guarantee=true&disruption=true'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=short-deadline&fairness=MAX'
```
