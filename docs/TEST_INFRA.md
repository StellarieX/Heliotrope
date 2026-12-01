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

`python -m pytest backend/tests/test_feeder_replay.py -q` checks the four-strategy comparison, matched charging-energy CO₂ and MPERC ToD INR accounting, minimax fairness bounds, per-bay `<= 8 kW` non-overlap between `floor` and `flex` stages, Hour-2 unplug trajectories and readiness costs across all six bays, atomic contiguity and guaranteed missed-start recovery, deadline relaxation diagnostics, live NESO mock fetch / verified cached fallback / 503 failure behavior, and SHA-256-verified audited Dec 1 mode (`source=audited`). It uses recorded NESO fixtures without requiring an account or a database. Browser checks cover navigation, switching grid data (`live` vs `audited`), readiness, and solver fairness controls, Hour-2 bay unplug selection, missed-start recovery and reload, signed negative/positive delta formatting, the short-deadline diagnostic, and 375 px mobile layout without horizontal overflow. [Reference workload and results](FEEDER_REPLAY.md)

## Database and account integration

Start the local Supabase stack before running `supabase test db`. The Auth-and-execution integration test uses the same local project. Provide `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, and `DATABASE_URL` from `supabase status`, then run `python -m pytest tests/integration -q`. It creates isolated test accounts and checks profile visibility, plan ownership, failed replacement rollback, restart persistence, and account deletion. The importer tests cover mapping and skipped ownership using fixtures.

Use the SQL policy tests and account integration suite for PostgreSQL authorization. The `tests/e2e` suite covers scheduling and normalization scenarios. Live deployment tests require an explicitly configured, authorized endpoint.
