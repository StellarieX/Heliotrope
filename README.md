# Heliotrope

Heliotrope is a carbon-aware load scheduling and multi-user shared-feeder coordination system built with Next.js 16 (React 19, TypeScript), FastAPI (Python 3.11, OR-Tools CP-SAT), and Supabase (Auth and PostgreSQL).

When flexible loads such as EV chargers optimize independently against the same low-carbon grid window, they herd into the same slots and overload local distribution feeders. Heliotrope coordinates loads jointly under shared feeder limits while tracking driver readiness, Time-of-Day electricity cost, and receding-horizon recovery when schedules slip.

## Core capabilities

- **Shared feeder coordinator (`/dashboard/coordinator`)**: Evaluates four scheduling policies on real GB grid data (`Live NESO now` via `/fw24h` or `Audited Dec 1 actuals`) — independent carbon-greedy, centralized earliest-feasible (ASAP), pure carbon-aware coordinated CP-SAT, and two-stage minimum-charge guarantee CP-SAT — without requiring login or database setup.
- **Hour-2 minimum-charge guarantee**: Splits each 8 kWh charge into a mandatory `4 kWh` Stage 1 floor (`00:00–02:00 UTC`) and a `4 kWh` Stage 2 remainder (`02:00–06:00 UTC`) with disjoint release/deadline boundaries and a runtime `<= 8 kW` per-bay non-overlap guard. The interactive unplug inspector lets you pick any bay (`Bay 1`–`Bay 6`) and unplug time to measure stranded drivers and the exact carbon cost of readiness.
- **Time-of-Day tariff accounting**: Computes charging-energy cost in INR (`₹`, excluding fixed background demand) alongside CO₂ using a Madhya Pradesh (`MPERC FY 2026-27 HT`) ToD reference profile in IST (`05:30–11:30 IST`: Night `₹7.00/kWh`, Peak `₹8.40/kWh`, Solar `₹5.60/kWh`), keeping grid carbon and tariff provenance strictly separated.
- **Receding-horizon recovery & infeasibility proofs**: Simulates a missed charger start, preserves committed slots and atomic contiguity via `RecedingHorizon`, and proves infeasibility with a verified 1-hour relaxation test when six bays (48 kWh) cannot fit inside a 2-hour window (36 kWh headroom).
- **Household dashboard (`/dashboard`)**: Authenticated appliance load classification and feasibility checks, carbon forecasting (`ACTUAL`, `EXPECTED`, `ROBUST`), anti-herding load pooling, and live schedule overrides backed by Supabase PostgreSQL.

## Reference benchmark

Six simulated 8 kW EV chargers each require 8 kWh (`48 kWh` total) on a `20 kW` feeder carrying `2 kW` of fixed background demand (`18 kW` net charging headroom, max 2 concurrent bays). Results below use published NESO Great Britain half-hourly actuals for December 1, 2026 (`00:00–06:00 UTC`, `05:30–11:30 IST`) and the `MPERC FY 2026-27 HT ToD` reference tariff. Background demand is included in feeder peak/overload and excluded from charging CO₂ and INR totals.

| Strategy | Peak kW | Overload | Min Bay @ Hr 2 | Stranded @ Hr 2 | Est. CO₂ | Readiness cost (CO₂) | Est. Cost (INR) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Independent carbon-greedy | 50 kW | 60 min | 0.0 kWh | 6 / 6 | 3.000 kg | — | ₹268.80 |
| Centralized ASAP | 18 kW | 0 min | 0.0 kWh (Bays 5–6) | 2 / 6 | 3.528 kg | — | ₹392.00 |
| Pure carbon-aware CP-SAT | 18 kW | 0 min | 0.0 kWh (all 6) | 6 / 6 | 3.136 kg | 0.000 kg (ref) | ₹313.60 |
| Minimum-charge guarantee CP-SAT | 18 kW | 0 min | 4.0 kWh | 0 / 6 | 3.312 kg | +0.176 kg | ₹347.20 |

Compared with centralized ASAP on this snapshot, the minimum-charge guarantee eliminates all stranded bays at Hour 2 (`0 / 6` vs. `2 / 6`), saves `0.216 kg` CO₂ (`6.1%`), and saves `₹44.80` (`11.4%`) for a `0.176 kg` carbon cost of readiness relative to pure carbon-aware scheduling. Missed-start recovery (`fairness=MAX&guarantee=true&disruption=true`) returns `OPTIMAL` (`18 kW` peak, `48 kWh` delivered). [Workload, data sources, and reproduction](docs/FEEDER_REPLAY.md)

## Repository structure

- `app/` — Next.js App Router pages, including the public [feeder coordinator](app/dashboard/coordinator/page.tsx), landing page, and household dashboard.
- `lib/` — Typed FastAPI client ([client.ts](lib/api/client.ts), [types.ts](lib/api/types.ts)), Supabase client, and load normalization helpers.
- `backend/app/domain/` — Pydantic contracts and integer scaling units for loads, horizons, coordination, and scheduling.
- `backend/app/services/` — CP-SAT, coordinated CP-SAT, ASAP, and greedy schedulers, carbon accounting, receding-horizon replanning, forecasting, and feeder replay (`feeder_replay.py`, `feeder_readiness.py`).
- `backend/app/api/routes/` — FastAPI HTTP endpoints under `/api/v1`.
- `backend/scripts/` — Historical grid fetcher ([fetch_feeder_grid.py](backend/scripts/fetch_feeder_grid.py)) and legacy migration CLI.
- `supabase/` — PostgreSQL migrations and RLS ownership tests.
- `tests/` — Non-live E2E scenarios and Supabase integration suites (`backend/tests/` holds unit and API tests).

## Run locally

Prerequisites: Node 24 and Python 3.11. Start the frontend and backend from the repository root in separate terminals.

```sh
npm ci
npm run dev
```

```sh
python -m pip install -r backend/requirements.lock -e "./backend[dev]"
python -m uvicorn app.main:app --app-dir backend --port 8000
```

Open `http://localhost:3000/dashboard/coordinator`. By default (`source=live`), it fetches the live next 6 hours from the public NESO Carbon Intensity API (`fw24h`, cached in memory for 10 minutes and persisted with a SHA-256 sidecar at `backend/data/feeder-grid-live.csv` + `.meta.json`), falling back only to the last SHA-256-verified cached snapshot and returning HTTP `503` if neither is available. Switch `Grid data` to **Audited Dec 1 actuals** (`source=audited`) to replay the SHA-256-verified historical Dec 1, 2026 NESO snapshot (`backend/data/feeder-grid.csv` + `.meta.json`). Neither mode fabricates synthetic carbon data, and no Supabase credentials are required for the coordinator.

To warm or refresh the local verified live and audited Dec 1 snapshots from the CLI, run:

```sh
python backend/scripts/fetch_feeder_grid.py --source all
```

For email/password sign-in and persisted household schedules, see [Supabase setup](docs/SETUP.md#enable-the-household-dashboard).

## Verification

```sh
npm run lint
npx tsc --noEmit
npm run build
python -m pytest backend/tests -q
python -m pytest tests/e2e -q -m 'not live'
```

## Documentation

- [Documentation index](docs/INDEX.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Shared feeder replay](docs/FEEDER_REPLAY.md)
- [API reference](docs/API.md)
- [Setup](docs/SETUP.md)
- [Deployment and migration](docs/DEPLOYMENT.md)
- [Test infrastructure](docs/TEST_INFRA.md)
- [Changelog](CHANGELOG.md)
- [Security](SECURITY.md)
- [Contributing](CONTRIBUTING.md)
