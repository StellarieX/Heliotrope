# Heliotrope

Heliotrope schedules flexible electrical loads under a shared feeder limit. When chargers independently pick the same low-carbon hours, their combined demand can exceed that limit. The feeder coordinator compares independent scheduling, centralized earliest-feasible scheduling (ASAP), and joint scheduling with OR-Tools CP-SAT.

Use the coordinator to compare fairness objectives, replay a missed start, and see how much charge a driver would have if they unplugged early. The household dashboard lets signed-in users save appliance loads and track schedule execution. [Architecture](docs/ARCHITECTURE.md)

## Reference run

Six simulated 8 kW chargers each need 8 kWh. They share a 20 kW feeder with 2 kW of background demand. The run below uses published Great Britain grid intensity from December 1, 2026.

| Schedule | Peak demand | Time above 20 kW | Estimated charging CO₂ |
| --- | ---: | ---: | ---: |
| Independent carbon-greedy | 50 kW | 60 min | 3.000 kg |
| Centralized ASAP | 18 kW | 0 min | 3.528 kg |
| Coordinated CP-SAT, worst-case delay | 18 kW | 0 min | 3.136 kg |

In this run, switching from average delay to worst-case delay reduced the longest bay delay from 210 to 150 minutes. The missed-start replay preserved a committed charge and rescheduled all 48 kWh by the deadline. [Workload, data source, and reproduction](docs/FEEDER_REPLAY.md)

The early-charge guarantee gave every bay 4 kWh by hour two, then finished all six charges by hour six. The guarantee cost 0.176 kg of estimated CO₂ compared with the same pausable chargers without the early minimum. [Early-departure comparison](docs/FEEDER_REPLAY.md#early-departure)

## Run locally

Use Node 24 and Python 3.11. Start the frontend and backend from the repository root in separate terminals.

```sh
npm ci
npm run dev
```

```sh
python -m pip install -r backend/requirements.lock -e "./backend[dev]"
python -m uvicorn app.main:app --port 8000
```

Open the [local coordinator](http://localhost:3000/dashboard/coordinator). It runs without credentials using a labeled synthetic grid profile. To use the historical readings, run `python backend/scripts/fetch_feeder_grid.py` once after installing the backend. For Google sign-in and stored household schedules, see the [Supabase setup](docs/SETUP.md#enable-the-household-dashboard).

## Documentation

- [API reference](docs/API.md)
- [Deployment and migration](docs/DEPLOYMENT.md)
- [Tests](docs/TEST_INFRA.md)
- [Contributing](CONTRIBUTING.md)
