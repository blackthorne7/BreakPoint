# BreakPoint status

Updated December 12, 2026. See the [roadmap](PLAN.md) for acceptance criteria.

## Working prototype

- One digest-pinned Struts target with an internal Docker network and a loopback proxy. Lab startup and cleanup are manual.
- A host-side Python demo with fixed actions, budgets, optional notes and a check that the verdict cites a positive result. The scanner supplies the evidence. Independent ground truth is still open.
- Local SQLite storage, event logs and a two-run comparison command. The static demo uses limited JSON summaries.
- Explicit provider settings now replace the sponsor defaults. Existing users must supply the endpoint or base URL, model and API key in the process environment. See [provider configuration](docs/demo.md#provider-configuration).

## Historical evidence

The [baseline](baseline-run.json) took 11.17 seconds. Both [Luna attempts](agent-comparison.json) succeeded in one call, taking 16.61 and 15.16 seconds. Two earlier infrastructure failures are recorded separately. The sample cannot establish improvement. No provider cost was reported.

The last public check on December 12 returned HTTP 200 for the homepage and HTTP 404 for both JSON exports. Local source changes require a separate deployment. The original plans and handoff remain in Git at commit `02a6ed7` under `PLAN.md`, `LUNA_PLAN.md` and `PROGRESS.md`.

## Milestone 1 verified on December 12

The [offline fixture](sandbox_fixture.py) uses a fresh container per run. Rootless Docker passed both [integration tests](tests/test_sandbox_fixture.py). Two consecutive runs checked isolation and verified an absent marker before writing it. A missing readiness file forced a timeout. All three containers were removed, verified through Docker's container list. A separate CLI run recorded the pinned image, fixture version, lifecycle events and successful cleanup in a local JSON Lines file.

These checks cover the inert fixture only. The Struts environment still has a manual lifecycle.

## Next milestone

Milestone 2 covers versioned cases and deterministic offline scoring of synthetic and historical records.
