# Heliotrope

Heliotrope coordinates flexible electrical loads around feeder capacity and grid carbon intensity. The shared feeder coordinator compares six charging bays under independent carbon-greedy scheduling, centralized ASAP, and coordinated CP-SAT. It shows where independent schedules overload the feeder and how a coordinated plan can recover from a missed start. [Shared feeder replay](docs/FEEDER_REPLAY.md)

The household dashboard schedules saved appliances from energy, runtime or temperature requirements and ready-by times. It compares ASAP, greedy, and CP-SAT plans. Deadlines, energy delivery, thermal comfort, and capacity are hard constraints. The household provider configured in the deployment blueprint uses weather to estimate grid carbon intensity.

The feeder coordinator is a stateless replay of simulated loads and events. The authenticated household dashboard uses Supabase Auth for Google sign-in and PostgreSQL for private profiles, loads, preferences, and account-owned execution history. Public profiles expose the chosen username, display name, and photo.

## Local setup

Use Node 24 and Python 3.11. Start the frontend and backend from the repository root in separate terminals.

```sh
npm ci
npm run dev
```

```sh
python -m pip install -r backend/requirements.lock -e "./backend[dev]"
python -m uvicorn app.main:app --port 8000
```

Open `http://localhost:3000/dashboard/coordinator`. The built-in synthetic grid profile works without credentials. The historical snapshot is optional. For Google sign-in and stored schedules, configure Supabase separately. [Setup](docs/SETUP.md) · [Documentation index](docs/INDEX.md)
