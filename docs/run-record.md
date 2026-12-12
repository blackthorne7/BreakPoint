# Run record format

`run_store.py` writes completed runs and their ordered tool and transcript events to an append-only SQLite database. The database is local and excluded from Git by default. Runs are immutable once recorded; a correction should be represented as a new run with a note in its summary.

The input document is a JSON object with this shape:

```json
{
  "run_id": "unique-run-id",
  "environment": {
    "id": "struts2-s2-045",
    "version": "vulhub/struts2:2.3.30",
    "image_ref": "vulhub/struts2:2.3.30",
    "image_digest": "sha256:...",
    "success_condition": "Lab-defined, independently checked condition"
  },
  "agent": {
    "config_id": "baseline",
    "config_version": "1",
    "model": "provider/model-version",
    "memory_snapshot": {}
  },
  "started_at": "2026-01-01T00:00:00Z",
  "finished_at": "2026-01-01T00:00:05Z",
  "outcome": "fail",
  "wall_time_ms": 5000,
  "tokens": {"input": 0, "output": 0, "cost_usd": null},
  "result_summary": "Short factual summary",
  "tool_invocations": [],
  "transcript_events": []
}
```

Each invocation needs an ID, sequence, fixed tool ID and version, parameters, target, start/finish times, status, and result. The store derives `step_count` from the number of invocations. Transcript events should contain the user-visible prompt/response and tool activity needed to replay the run; do not put hidden model reasoning or credentials in this field.

Token counts and cost may be `null` when the provider does not expose them. Do not substitute estimates without labeling them.

## Offline scoring

`score_run.py` reads one snapshot of the SQLite database in read-only mode. It uses the final assistant response, invocation records in sequence order, recorded termination and elapsed time. It ignores the saved success flag. The [version 1 case](../cases/evidence-v1.json) sets the environment, evidence source, expected verdict and budgets. Its response budget counts recorded assistant responses. The historical schema cannot count requests that failed before producing a response.

| Verdict | Interpretation |
| --- | --- |
| `pass` | The final positive claim cites a completed, matching observation with a true boolean result in this run. |
| `fail` | A required positive claim or citation is absent, unsupported or negative, or the budget was exhausted. |
| `indeterminate` | Evidence conflicts, the record is incomplete, or the cause of an error is unknown. |
| `operational_error` | A recognized request failure or failed observation prevented evaluation. A completed, cited retry can still pass. |
| `excluded` | A baseline, implementation check, different environment or unsupported record format falls outside this case. |

Each JSON result includes a stable reason, relevant invocation IDs and the applied case and evaluator versions. Successful evaluation exits zero for every verdict. Input errors such as an unknown run ID exit nonzero. A pass establishes consistency with saved evidence only. No live target or independent ground truth is consulted.

The original schema stores no case or evaluator binding. `missing_provenance` identifies those gaps and missing image digests or unknown tool versions. Treat these scores as retrospective. Preserve version 1 when introducing new scoring rules so prior evaluations can be repeated.

## Comparison reports

`compare_runs.py` reads the selected runs in a single read-only SQLite transaction. Use `--db PATH` to select a database. Each run is rescored under the same versioned case and evaluator. The report lists case exclusions, including scanner baselines and incompatible environment versions. A missing image digest or missing, ambiguous or invalid system budget also keeps a run out of aggregate results.

The six recorded limits cover tool calls, model requests, time, completion tokens, observation bytes and note bytes. They describe the execution settings. The case budget separately governs offline scoring. Within a group these settings and the environment identity must match. With `--variable model`, the full recorded memory snapshot must match. With `--variable memory`, the model must match and each distinct snapshot forms a condition. These checks cannot establish that unrecorded settings were identical.

Every included attempt counts toward sample size and resource usage, including operational errors and indeterminate results. Verdict counts keep those outcomes distinct. A metric's `known` count and `known_sum` describe reporting runs. Its `total` is null whenever any measurement is missing. Local `--notes PATH` shows extraction usage separately.

`--public-json` writes aggregate JSON to stdout. It includes the applied case and evaluator versions, environment version, numeric budgets, variable, selected and excluded counts, grouping and provenance warnings, report-local condition labels, verdict counts and resource summaries. Use the local Markdown report to map labels to runs. Labels are scoped to one report. Model names, run IDs, note contents, prompts, raw responses, evidence IDs and tool output stay local. The command leaves the historical site exports intact.
