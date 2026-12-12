# BreakPoint roadmap

Build a local sandbox that lets a researcher inspect an agent run even when no benchmark is attached. A benchmark adds a versioned task, evidence requirements, and comparison rules. Memory is an optional experiment.

## Architecture

| Responsibility | Owns | Produces |
| --- | --- | --- |
| Sandbox | Environment identity, isolation, readiness, resource limits, reset and cleanup | A record of the environment and lifecycle events |
| Run recorder | Ordered observations, visible decisions, timings, usage and termination | An immutable local run record |
| Benchmark | Case version, allowed evidence, scoring rule and comparison criteria | A verdict with evidence references and a reason |
| Reporting | Comparability checks and public field selection | Local comparisons and limited static summaries |

The existing runner combines several of these responsibilities. Separate them incrementally. Preserve historical run IDs and keep raw records local. The sandbox must operate without a provider account or scoring service. The benchmark must be able to evaluate a saved record offline.

## Milestones

### 1. Verify the sandbox lifecycle (completed for the inert fixture)

Use an inert local fixture to test startup, readiness, isolation, reset and teardown. Record the environment version and terminal state. Keep host credentials, container management access and public reporting outside the lab.

**Done when** an offline test can run twice from a clean state, verify that a marker from the first run is absent in the second, and demonstrate cleanup after a failed readiness check. No model calls or scoring are required.

### 2. Make scoring reproducible (completed for stored demo records)

Define a versioned case with a task, budget, expected evidence and evaluator version. Keep operational failures distinct from agent outcomes. Use synthetic records for supported, unsupported, missing and contradictory evidence.

**Done when** rescoring a saved fixture produces the same verdict and evidence references without starting a lab. Existing records remain readable and missing provenance is reported explicitly.

### 3. Compare runs fairly (completed for stored demo records)

Group records by case, environment version, budget and evaluator. Identify the experimental variable. Report sample sizes, failures, tool counts, elapsed time and available usage. Preserve unknown costs as unknown.

**Done when** a comparison explains mismatches, separates scanner and agent results, and exports only approved summary fields. Verify both public JSON links against the packaged site.

## Later decisions

Revisit additional environments, hosting and optional memory studies after the lifecycle and scoring checks pass. Track completed work in [PROGRESS.md](PROGRESS.md).
