# Heliotrope documentation

To run your first comparison, start FastAPI and request the six-bay replay. Add Supabase sign-in to explore the same workload in the browser. [Local setup](SETUP.md)

| Question | Guide |
| --- | --- |
| Why can six individually efficient charging plans overload one feeder? | [Shared feeder replay](FEEDER_REPLAY.md) |
| How does a dashboard action reach the solver or change a saved plan? | [Architecture](ARCHITECTURE.md) |
| Which inputs, responses and error codes should a client handle? | [API reference](API.md) |
| Which checks run locally, in CI and against a deployment? | [Testing](TEST_INFRA.md) |
| Where do credentials, grid snapshots and household records live in production? | [Deployment and migration](DEPLOYMENT.md) |

For service configuration and the execution lifecycle, see the [backend guide](../backend/README.md).
