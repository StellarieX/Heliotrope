# Heliotrope

Six electric vehicles can each pick the cleanest hour to charge and still overload the feeder they share. Heliotrope shows what changes when a scheduler sees all six deadlines and the power available in each half-hour.

## Explore the app

| Page | What you can do |
| --- | --- |
| `/dashboard/coordinator` | Compare four charging plans on the same grid readings. Pick a bay and an unplug time, or miss a scheduled start and see whether the remaining charges still fit. |
| `/dashboard` | Save household loads, specify when they must be ready, and follow the resulting plan through starts, delays and overrides. |

Both pages use Supabase email and password sign-in. To try the feeder comparison from a terminal, start FastAPI and call the public replay endpoint. The replay simulates the chargers and reads Great Britain grid intensity from NESO. [Local setup](docs/SETUP.md)

## Read a result

Each bay needs 8 kWh. The feeder supplies 20 kW, of which 2 kW is already in use. Two 8 kW chargers fit at once. If all six start together, demand reaches 50 kW.

On the audited December 1, 2026 window, earliest-feasible charging kept demand at 18 kW but left two bays empty at hour two. The minimum-charge plan kept the same peak and gave every driver 4 kWh by that checkpoint. The live view repeats the comparison on a moving six-hour window. Emissions use GB carbon intensity. Rupee costs use a separate Madhya Pradesh reference tariff. [Reference figures and reproduction](docs/FEEDER_REPLAY.md)

## Work on Heliotrope

The Next.js frontend lives in `app/`. Its FastAPI client and shared load types live in `lib/`. The Python backend separates HTTP routes, domain models and scheduling services. Supabase migrations define the account and execution storage.

- [Set up the app](docs/SETUP.md)
- [Follow a request through the system](docs/ARCHITECTURE.md)
- [Call the API](docs/API.md)
- [Run the tests](docs/TEST_INFRA.md)
- [Deploy or migrate an installation](docs/DEPLOYMENT.md)
- [Documentation index](docs/INDEX.md)
- [Release history](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)
