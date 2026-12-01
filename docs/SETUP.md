# Setup

## Run the shared feeder coordinator

Install Node 24 and Python 3.11. From the repository root, install and start the frontend in one terminal.

```sh
npm ci
npm run dev
```

Install and start the backend in a second terminal from the same directory. Activate a Python 3.11 virtual environment before installing.

```sh
python -m pip install -r backend/requirements.lock -e "./backend[dev]"
python -m uvicorn app.main:app --app-dir backend --port 8000
```

Open `http://localhost:3000/dashboard/coordinator`. By default, the development browser calls `http://localhost:8000` directly, with loopback CORS enabled by the backend. If you use a different backend URL, set `NEXT_PUBLIC_BACKEND_URL` in `.env.local` before starting Next.js. For a same-origin proxy, set `BACKEND_URL` and set `NEXT_PUBLIC_BACKEND_URL` to an empty value in development. [Shared feeder scenarios and historical data](FEEDER_REPLAY.md)

## Enable the household dashboard

Install Docker and use the Supabase CLI version pinned in CI (`3.4.0`). Start the local stack with `supabase start`. Apply the migrations with `supabase db reset` **only on a disposable local database**. Keep Email sign-in enabled and configure callback URLs for the target environment.

Copy `.env.example` to `.env.local`. Use the project URL and publishable key from `supabase status` to set `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` for Next.js. Set `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, and `DATABASE_URL` in the backend process environment. Keep the secret key and database URL server-side. [Deployment and callback setup](DEPLOYMENT.md)
