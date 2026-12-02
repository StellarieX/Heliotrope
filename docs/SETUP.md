# Local setup

Use Node 24 and Python 3.11. Run the commands below from the repository root.

## Start the backend

Create and activate a Python virtual environment. In that environment, install the pinned dependencies and start FastAPI.

```sh
python -m pip install -r backend/requirements.lock -e "./backend[dev]"
python -m uvicorn app.main:app --app-dir backend --port 8000
```

Open `http://localhost:8000/docs` to inspect the API. To try a replay before configuring sign-in, open `http://localhost:8000/api/v1/coordination/replay`. The default source needs NESO connectivity or a verified live snapshot on disk. To prepare the fixed reference window, run the following command while online and request the replay with `?source=audited`.

```sh
python backend/scripts/fetch_feeder_grid.py --source audited
```

## Enable the household dashboard

The household and coordinator pages both use email and password sign-in. For local Supabase, start Docker and run `npx supabase@3.4.0 start` from the repository root. The migrations are in `supabase/migrations/`. Use a disposable local database if you need to reset and reapply them.

Copy `.env.example` to `.env.local`. Set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` from the local stack or your Supabase project. Enable Email sign-in and allow `http://localhost:3000/auth/callback` for confirmation links.

Persisted household execution also needs `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY` and `DATABASE_URL` in the FastAPI process environment. Account deletion uses the server-only `SUPABASE_SECRET_KEY`. Restart FastAPI after changing its environment. [Database role and connection setup](DEPLOYMENT.md)

## Start the frontend

```sh
npm ci
npm run dev
```

Open `http://localhost:3000`, sign in, and visit `/dashboard/coordinator` or `/dashboard`. In development the browser calls port 8000 directly. Set `NEXT_PUBLIC_BACKEND_URL` before starting Next.js to use another API address. For a same-origin development proxy, set `BACKEND_URL` to the API address and set `NEXT_PUBLIC_BACKEND_URL` to an empty value. [Replay controls](FEEDER_REPLAY.md)
