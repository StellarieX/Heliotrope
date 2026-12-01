# Shared feeder replay

Sign in and open `http://localhost:3000/dashboard/coordinator` after starting the frontend and backend. Once signed in, the coordinator fetches live 30-minute grid intensity from the public NESO Carbon Intensity API with zero database writes. [Local setup](SETUP.md)

## Workload and baselines

Six 8 kW chargers (`bay-1` through `bay-6`) each require `8 kWh` (`48 kWh` total). The feeder limit is `20 kW`, including a fixed `2 kW` background demand (`18 kW` net charging headroom, allowing at most 2 concurrent 8 kW bays). All policies use the same loads, deadlines, and 30-minute carbon intensity and tariff series.

| Method | Scheduling rule |
| --- | --- |
| Independent carbon-greedy | Each bay plans alone with the optimistic whole-feeder headroom. Combined demand can exceed 20 kW. |
| Centralized ASAP | Places each charge at its earliest feasible time under the feeder limit, ordered by deadline. |
| Pure carbon-aware CP-SAT | Jointly enforces the 20 kW feeder limit per slot and minimizes carbon and participant delay. |
| Minimum-charge guarantee CP-SAT | Splits each bay into a `4 kWh` Stage 1 floor (`00:00–02:00 UTC`) and a `4 kWh` Stage 2 flex job (`02:00–06:00 UTC`). |

Delay is the positive difference from each bay’s centralized ASAP start. `FairnessMode.MAX` bounds the worst-off bay’s delay (minimax), whereas `FairnessMode.AVG` minimizes total delay across bays. On six symmetric bays whose optimal slots all start at or after slot 4, `AVG` is permutation-invariant across optimal assignments, so `Minimum-charge guarantee` vs. `Pure carbon-aware` is the primary readiness comparison.

## Minimum-charge guarantee and early departure

In `Minimum-charge guarantee` mode (`guarantee=true`), each bay is modeled as two disjoint 30-minute (`4 kWh`, `8 kW`) atomic jobs:
- `bay-i-floor`: `release_at = 00:00 UTC`, `deadline_at = 02:00 UTC` (slots `0..3`, 6 bay-slots required out of 8 available).
- `bay-i-flex`: `release_at = 02:00 UTC`, `deadline_at = 06:00 UTC` (slots `4..11`).

Setting `flex.release_at == floor.deadline_at` ensures Stage 1 and Stage 2 cannot occupy the same 30-minute slot, and `assert_per_bay_power_limit` enforces `<= 8 kW` per bay in every slot at runtime.

Use the **Unplug a bay** controls (`Bay 1`–`Bay 6` buttons and time slider) to inspect cumulative charge, readiness status (`>= 4 kWh`), full-plan CO₂, and full-plan INR cost across Centralized ASAP, Pure carbon-aware CP-SAT, and Minimum-charge guarantee CP-SAT. On the December 1, 2026 historical snapshot at Hour 2:
- Centralized ASAP leaves `Bay 5` and `Bay 6` at `0 kWh` (`2 / 6` stranded).
- Pure carbon-aware CP-SAT leaves all 6 bays at `0 kWh` (`6 / 6` stranded) while waiting for cleaner slots.
- Minimum-charge guarantee CP-SAT delivers `4 kWh` to every bay (`0 / 6` stranded) at a `0.176 kg CO₂` readiness cost relative to pure carbon-aware scheduling, while still saving `0.216 kg CO₂` and `₹44.80` compared with centralized ASAP.

## Recovery and infeasibility

**Simulate missed start** advances the replay clock 30 minutes from the first planned start and marks one started bay as `MISSED`. The receding-horizon planner accounts for already-delivered or completed allocations and replans the remaining work while preserving frozen commitments, feeder capacity, per-bay `<= 8 kW` bounds, atomic slot contiguity, total energy (`48 kWh`), and deadlines. Under `guarantee=true` on the audited Dec 1 snapshot (`started = slot 0`), recovery returns `OPTIMAL` (`18 kW` peak). On a falling intensity curve where Stage 1 starts at slot 1 (`started = slot 1`), only 4 bay-slots remain before Hour 2 for 5 remaining floors, so `_recover` reports `INFEASIBLE` without relaxing the Hour-2 deadline.

**All bays due in two hours** (`scenario=short-deadline`) requests `48 kWh` inside a 2-hour window with at most `36 kWh` of charging headroom. The solver proves `INFEASIBLE`, then verifies a 1-hour deadline extension (`OPTIMAL` / `FEASIBLE`).

## Live and audited grid data, offline cache, and ToD tariff provenance

Two 100% real-data modes are selectable via `source`:

- **`source=live` (default)**: Fetches the next 6 hours (12 half-hourly slots starting at the current 30-minute UTC boundary) from `https://api.carbonintensity.org.uk/intensity/{start_iso}/fw24h`, reading `intensity.actual` when available and `intensity.forecast` for upcoming half-hours (`type: "LIVE"`, labeled `"NESO Carbon Intensity API, Great Britain (Live)"`). Responses are cached in memory for 10 minutes and atomically persisted with a SHA-256 sidecar to `backend/data/feeder-grid-live.csv` and `backend/data/feeder-grid-live.meta.json`. If the live NESO request fails, the backend falls back only to that last SHA-256-verified snapshot on disk (`type: "CACHED"`, labeled `"NESO Carbon Intensity API (Cached real snapshot)"` with its capture timestamp), returning HTTP `503` if neither is available.
- **`source=audited`**: Loads the SHA-256-verified historical December 1, 2026 NESO actuals from `backend/data/feeder-grid.csv` and `backend/data/feeder-grid.meta.json` (`type: "AUDITED"`), returning HTTP `503` if missing or unverified. Run `python backend/scripts/fetch_feeder_grid.py --source all` to refresh both verified snapshots from the CLI. Neither mode ever fabricates synthetic carbon data.

Estimated charging emissions sum each slot’s charging energy (`kWh`) times its grid intensity (`gCO₂/kWh`) divided by `1,000`. Charging-only electricity cost (`₹`) uses the reference `MPERC FY 2026-27 HT` Time-of-Day tariff evaluated in IST (`UTC+5:30`): Night (`22:00–06:00 IST`) at `₹7.00/kWh`, Peak (`06:00–09:00`, `17:00–22:00 IST`) at `₹8.40/kWh` (`+20%`), and Solar (`09:00–17:00 IST`) at `₹5.60/kWh` (`-20%`). The `2 kW` background demand is excluded from both CO₂ and INR totals.

Carbon intensity data is published by NESO and its partners for Great Britain under CC BY 4.0. [NESO Carbon Intensity API](https://carbonintensity.org.uk/) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Reference run

Observed on the December 1, 2026 historical snapshot (`fairness=MAX`):

| Strategy | Peak kW | Overload | Min @ Hr 2 | Stranded @ Hr 2 | Est. CO₂ | Readiness cost (CO₂) | Est. Cost (INR) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Independent carbon-greedy | 50 kW | 60 min | 0.0 kWh | 6 / 6 | 3.000 kg | — | ₹268.80 |
| Centralized ASAP | 18 kW | 0 min | 0.0 kWh | 2 / 6 | 3.528 kg | — | ₹392.00 |
| Pure carbon-aware CP-SAT | 18 kW | 0 min | 0.0 kWh | 6 / 6 | 3.136 kg | 0.000 kg (ref) | ₹313.60 |
| Minimum-charge guarantee CP-SAT | 18 kW | 0 min | 4.0 kWh | 0 / 6 | 3.312 kg | +0.176 kg | ₹347.20 |

## Reproduce the results

```sh
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=MAX&source=live'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=shared-feeder&fairness=MAX&source=audited&guarantee=true&disruption=true'
curl 'http://localhost:8000/api/v1/coordination/replay?scenario=short-deadline&fairness=MAX'
```
