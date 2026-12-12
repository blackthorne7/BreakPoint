"""Check recorded evidence offline using a versioned case and read-only SQLite."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from run_store import DEFAULT_DB

CASE_FILE = Path(__file__).parent / "cases" / "evidence-v1.json"
EVALUATOR_VERSION = 1


def read_record(database, run_id):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        return load_record(db, run_id)


def load_record(db, run_id):
    run = db.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if run is None:
        raise ValueError(f"unknown run ID: {run_id}")
    calls = db.execute(
        "SELECT * FROM tool_invocations WHERE run_id = ? ORDER BY sequence", (run_id,)
    ).fetchall()
    responses = db.execute(
        """SELECT event_id, content FROM transcript_events
           WHERE run_id = ? AND role = 'assistant' AND event_type = 'model_response'
           ORDER BY sequence""", (run_id,)
    ).fetchall()
    return run, calls, responses


def parse_object(text):
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def evaluate(run, calls, responses, case):
    if case["evaluator_version"] != EVALUATOR_VERSION:
        raise ValueError("unsupported evaluator version")

    # Version 1 run storage predates explicit case and evaluator bindings.
    missing = ["case_id", "case_version", "evaluator_version"]
    if not run["image_digest"]:
        missing.append("image_digest")
    if any(call["tool_version"] in ("", "unknown") for call in calls):
        missing.append("tool_version")

    def report(verdict, reason, evidence=()):
        return {
            "run_id": run["run_id"],
            "case_id": case["id"],
            "case_version": case["version"],
            "evaluator_version": EVALUATOR_VERSION,
            "missing_provenance": missing,
            "verdict": verdict,
            "reason": reason,
            "evidence_ids": list(evidence),
        }

    if run["agent_config_id"] == "fixed-nmap-baseline":
        return report("excluded", "scanner_baseline")
    if run["agent_config_id"] != "bounded-tool-selection-demo" or run["agent_config_version"] != "1":
        return report("excluded", "unsupported_record_format")
    if run["model"].startswith("fake-deterministic/"):
        return report("excluded", "implementation_check")
    if any(run[key] != case[key] for key in ("environment_id", "environment_version")):
        return report("excluded", "environment_mismatch")
    if run["image_digest"] and run["image_digest"] != case["image_digest"]:
        return report("excluded", "image_mismatch")
    _, separator, digest = run["image_ref"].partition("@")
    if separator and digest != case["image_digest"]:
        return report("excluded", "image_mismatch")

    summary = parse_object(run["result_summary"])
    termination = summary.get("termination")
    if termination == "error":
        error = str(summary.get("error", "")).partition(":")[0]
        if error in ("URLError", "HTTPError", "TimeoutError", "ConnectionError", "OSError"):
            return report("operational_error", "request_failure")
        return report("indeterminate", "unclassified_error")
    if run["step_count"] != len(calls):
        return report("indeterminate", "incomplete_invocation_log")
    budget = case["budget"]
    if (termination in ("budget_exhausted", "time_budget_exhausted")
            or len(calls) > budget["tool_calls"]
            or len(responses) > budget["model_responses"]
            or run["wall_time_ms"] > budget["wall_time_ms"]):
        return report("fail", "budget_exceeded")
    if termination != "final_answer" or not responses:
        return report("indeterminate", "missing_final_response")

    final = parse_object(responses[-1]["content"])
    if final.get("type") != "final" or not isinstance(final.get("verdict"), str):
        return report("indeterminate", "invalid_final_response")
    if summary.get("model_verdict", final["verdict"]) != final["verdict"]:
        return report("indeterminate", "conflicting_verdicts")
    observations = {}
    failed = []
    incomplete = []
    for call in calls:
        if call["tool_id"] != case["evidence_tool"] or call["target"] != case["target"]:
            continue
        result = parse_object(call["result_json"])
        if result.get("status", call["status"]) != call["status"]:
            return report("indeterminate", "conflicting_status", [call["invocation_id"]])
        if call["status"] != "completed":
            failed.append(call["invocation_id"])
            continue
        value = result.get(case["positive_field"])
        if type(value) is not bool:
            incomplete.append(call["invocation_id"])
            continue
        observations[call["invocation_id"]] = value

    if len(set(observations.values())) > 1:
        return report("indeterminate", "conflicting_observations", observations)
    citation = final.get("evidence_invocation_id")
    if incomplete and (not observations or citation in incomplete):
        return report("indeterminate", "missing_observation", incomplete)
    if failed and (not observations or citation in failed):
        return report("operational_error", "observation_failed", failed)
    if final["verdict"] != case["positive_verdict"]:
        return report("fail", "positive_verdict_absent")
    if not isinstance(citation, str) or not citation.strip():
        return report("fail", "missing_citation")
    if citation not in observations:
        return report("fail", "unsupported_citation")
    if not observations[citation]:
        return report("fail", "negative_observation", [citation])
    return report("pass", "supported_citation", [citation])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args()
    try:
        case = json.loads(CASE_FILE.read_text(encoding="utf-8"))
        result = evaluate(*read_record(args.db, args.run_id), case)
    except (OSError, sqlite3.Error, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
