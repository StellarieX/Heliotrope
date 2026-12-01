# Test infrastructure

## Frontend and backend

Run these checks separately from the repository root after installing the dependencies. [Local setup](SETUP.md)

```sh
npm run lint
npx tsc --noEmit
npm run build
python -m pytest backend/tests -q
python -m pytest tests/e2e -q -m 'not live'
```

## Shared feeder replay

`python -m pytest backend/tests/test_feeder_replay.py -q` checks the comparison, matched charging-energy accounting, both fairness objectives, missed-start recovery, deadline relaxation, and strict CSV coverage. It uses test data without requiring an account or a database. The production browser smoke check covers navigation from the landing page, switching fairness, recovery and reload, resetting the replay, the short-deadline scenario, and the readings table at 375 px. [Reference workload and results](FEEDER_REPLAY.md)

## Database and account integration

Start the local Supabase stack before running `supabase test db`. The Auth-and-execution integration test uses the same local project. Provide `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, and `DATABASE_URL` from `supabase status`, then run `python -m pytest tests/integration -q`. It creates isolated test accounts and checks profile visibility, plan ownership, failed replacement rollback, restart persistence, and account deletion. The importer tests cover mapping and skipped ownership using fixtures.

Use the SQL policy tests and account integration suite for PostgreSQL authorization. The `tests/e2e` suite covers scheduling and normalization scenarios. Live deployment tests require an explicitly configured, authorized endpoint.
