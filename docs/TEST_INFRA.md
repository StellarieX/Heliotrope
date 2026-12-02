# Test infrastructure

## Frontend and backend

Run each command separately from the repository root after installing the dependencies. The backend suite covers service and API behavior. The end-to-end suite exercises the scheduling workflows across those boundaries. Leave `HELIOTROPE_E2E_BASE_URL` unset for an in-process run. [Local setup](SETUP.md)

```sh
npm run lint
npx tsc --noEmit
npm run build
python -m pytest backend/tests -q
python -m pytest tests/e2e -q -m 'not live'
```

## Shared feeder replay

Run `python -m pytest backend/tests/test_feeder_replay.py -q` for a focused check. The suite uses recorded grid readings and temporary snapshots. It exercises the offline and audited data paths, feeder capacity, per-bay charge limits, early departures, missed starts and short deadlines.

For a browser smoke test, sign in, switch between live and audited data, and inspect a bay at hour two. Simulate a missed start, reload the page, then switch to the short deadline. At a narrow viewport, verify that the readings table scrolls within the page. These are manual checks outside the CI workflow. [Replay controls](FEEDER_REPLAY.md)

## Database and account integration

Start the local Supabase stack before running `supabase test db`. The Auth-and-execution integration test uses the same local project. Provide `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, and `DATABASE_URL` from `supabase status`, then run `python -m pytest tests/integration -q`. It creates isolated test accounts and checks profile visibility, plan ownership, failed replacement rollback, restart persistence, and account deletion. The importer tests cover mapping and skipped ownership using fixtures.

Use the SQL policy tests and account integration suite for PostgreSQL authorization. The `tests/e2e` suite covers scheduling and normalization scenarios. Live deployment tests require an explicitly configured, authorized endpoint.
