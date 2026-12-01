# Contributing

Use Node 24 and Python 3.11. The shared feeder replay is the quickest way to start working on scheduling and coordination. Configure a local Supabase project for changes that touch authentication, profiles, or persisted execution. [Local setup](docs/SETUP.md)

## Project conventions

- Keep route-specific components with their routes and shared logic in `lib/`.
- Use `lib/api/client.ts` for frontend calls to FastAPI. Update `lib/api/types.ts` when the response shape changes.
- Use strict TypeScript and the `@/*` path alias. Keep FastAPI routes focused on HTTP concerns and put scheduling logic in `backend/app/services/`.
- Add database changes under `supabase/migrations/`. Cover changes to ownership policies with SQL or account integration tests.

## Reporting results

- Label synthetic intensity, estimated emissions, and simulated events where readers encounter them.
- Represent unknown numeric values with `null` in JSON. Surface infeasibility and solver failures explicitly.
- Compare schedules over the same workload and accounting boundary. State the grid source and what the reported metric measures.
- Update the relevant docs when changing setup, behavior, or API contracts. Record the verification commands and any coverage gaps in the pull request. [Test infrastructure](docs/TEST_INFRA.md) · [API](docs/API.md)
