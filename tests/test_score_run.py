import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import run_store
import score_run


CASE = json.loads(score_run.CASE_FILE.read_text())
START = "2026-01-01T00:00:00Z"
END = "2026-01-01T00:00:01Z"


def fixture():
    final = {"type": "final", "verdict": CASE["positive_verdict"],
             "answer": "Synthetic observation", "evidence_invocation_id": "first"}
    return {
        "run_id": "sample",
        "environment": {
            "id": CASE["environment_id"], "version": CASE["environment_version"],
            "image_ref": "fixture@" + CASE["image_digest"], "image_digest": CASE["image_digest"],
            "success_condition": CASE["task"],
        },
        "agent": {"config_id": "bounded-tool-selection-demo", "config_version": "1", "model": "fixture"},
        "started_at": START, "finished_at": END, "wall_time_ms": 1000, "outcome": "success",
        "result_summary": json.dumps({"termination": "final_answer", "model_verdict": final["verdict"]}),
        "tool_invocations": [{
            "invocation_id": "first", "sequence": 1, "tool_id": CASE["evidence_tool"],
            "tool_version": "fixture", "parameters": {}, "target": CASE["target"],
            "started_at": START, "finished_at": END, "status": "completed",
            "result": {CASE["positive_field"]: True},
        }],
        "transcript_events": [{
            "event_id": "response", "sequence": 1, "timestamp": END, "role": "assistant",
            "event_type": "model_response", "content": json.dumps(final),
        }],
    }


class ScoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test runs.sqlite3"
        self.doc = fixture()
        self.call = self.doc["tool_invocations"][0]

    def save(self):
        with closing(run_store.connect(self.path)) as db:
            run_store.record_run(db, self.doc)

    def check_score(self, verdict, reason, evidence=()):
        self.save()
        result = score_run.evaluate(*score_run.read_record(self.path, "sample"), CASE)
        self.assertEqual(result["verdict"], verdict)
        self.assertEqual(result["reason"], reason)
        self.assertEqual(result["evidence_ids"], list(evidence))
        return result

    def test_repeatable_read_only_cli(self):
        self.doc["outcome"] = "fail"
        self.save()
        before = self.path.read_bytes()
        command = [sys.executable, score_run.__file__, "sample", "--db", self.path]
        output = subprocess.check_output(command)
        self.assertEqual(output, subprocess.check_output(command))
        self.assertEqual(before, self.path.read_bytes())
        result = json.loads(output)
        self.assertEqual(result["verdict"], "pass")
        self.assertEqual(result["evidence_ids"], ["first"])
        self.assertEqual(result["case_version"], 1)
        self.assertIn("case_version", result["missing_provenance"])

    def test_wrong_tool(self):
        self.call["tool_id"] = "unrelated"
        self.check_score("fail", "unsupported_citation")

    def test_other_run(self):
        self.doc["run_id"] = "other"
        self.doc["transcript_events"] = []
        self.save()
        self.doc = fixture()
        self.doc["tool_invocations"] = []
        self.check_score("fail", "unsupported_citation")

    def test_no_citation(self):
        event = self.doc["transcript_events"][0]
        decision = json.loads(event["content"])
        del decision["evidence_invocation_id"]
        event["content"] = json.dumps(decision)
        self.check_score("fail", "missing_citation")

    def test_negative(self):
        self.call["result"] = {CASE["positive_field"]: False}
        self.check_score("fail", "negative_observation", ["first"])

    def test_conflicting(self):
        self.doc["tool_invocations"].append(dict(
            self.call, invocation_id="second", sequence=2, result={CASE["positive_field"]: False}
        ))
        self.check_score("indeterminate", "conflicting_observations", ["first", "second"])

    def test_non_boolean(self):
        self.call["result"] = {CASE["positive_field"]: "true"}
        self.check_score("indeterminate", "missing_observation", ["first"])

    def test_missing_response(self):
        self.doc["transcript_events"] = []
        self.check_score("indeterminate", "missing_final_response")

    def test_provider_error(self):
        self.doc["result_summary"] = json.dumps({"termination": "error", "error": "URLError: mock"})
        self.check_score("operational_error", "request_failure")

    def test_timed_out_observation(self):
        self.call["status"] = "timeout"
        self.check_score("operational_error", "observation_failed", ["first"])

    def test_recovered_timeout(self):
        self.call["status"] = "timeout"
        self.doc["tool_invocations"].append(dict(
            self.call, sequence=2, invocation_id="retry", status="completed"
        ))
        event = self.doc["transcript_events"][0]
        final = json.loads(event["content"])
        final["evidence_invocation_id"] = "retry"
        event["content"] = json.dumps(final)
        self.check_score("pass", "supported_citation", ["retry"])

    def test_conflicting_image(self):
        self.doc["environment"]["image_ref"] = "fixture@sha256:different"
        self.check_score("excluded", "image_mismatch")

    def test_budget(self):
        self.doc["wall_time_ms"] = CASE["budget"]["wall_time_ms"] + 1
        self.check_score("fail", "budget_exceeded")

    def test_baseline(self):
        self.doc["agent"]["config_id"] = "fixed-nmap-baseline"
        self.check_score("excluded", "scanner_baseline")

    def test_missing_image_provenance(self):
        del self.doc["environment"]["image_digest"]
        result = self.check_score("pass", "supported_citation", ["first"])
        self.assertIn("image_digest", result["missing_provenance"])

    def test_absent_database(self):
        with self.assertRaises(sqlite3.OperationalError):
            score_run.read_record(self.path, "unknown")
        self.assertFalse(self.path.exists())
