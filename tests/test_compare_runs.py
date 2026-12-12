import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import compare_runs
import run_store
from test_score_run import fixture


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "runs.sqlite3"
        self.ids = []

    def save(self, *, model="private-model", memory=None, limit=3, cost=None, failure=False,
             baseline=False, environment="Vulhub Struts 2.3.30"):
        doc = fixture()
        run_id = f"private-run-{len(self.ids)}"
        self.ids.append(run_id)
        doc["run_id"] = run_id
        doc["environment"]["version"] = environment
        doc["agent"].update(model=model, memory_snapshot=memory or {})
        if baseline:
            doc["agent"]["config_id"] = "fixed-nmap-baseline"
        doc["tokens"] = {"input": 10, "output": 2, "cost_usd": cost}
        call = doc["tool_invocations"][0]
        call["invocation_id"] = run_id + "-call"
        call["result"]["output"] = "private-output"
        event = doc["transcript_events"][0]
        event["event_id"] = run_id + "-response"
        decision = json.loads(event["content"])
        decision.update(evidence_invocation_id=call["invocation_id"], answer="private-answer")
        event["content"] = json.dumps(decision)
        if failure:
            doc["result_summary"] = json.dumps({"termination": "error", "error": "HTTPError: private"})
        if limit is not None:
            limits = dict.fromkeys(compare_runs.LIMITS, 10)
            limits.update(max_tool_calls=limit, model=model, extra="private-extra")
            event["sequence"] = 2
            doc["transcript_events"].insert(0, {
                "event_id": run_id + "-config", "sequence": 1, "timestamp": doc["started_at"],
                "role": "system", "event_type": "agent_config", "content": json.dumps(limits),
            })
        with closing(run_store.connect(self.path)) as db:
            run_store.record_run(db, doc)

    def report(self, variable="memory"):
        return compare_runs.compare(self.path, self.ids, variable)[1]

    def test_aggregate_and_unknown_cost(self):
        self.save(cost=0.2)
        self.save(failure=True)
        self.save(memory={"notes": ["private-note"]}, cost=0)
        group, = self.report()["groups"]
        self.assertTrue(group["has_contrast"])
        first, second = group["samples"]
        self.assertEqual(first["sample_size"], 2)
        self.assertEqual(first["verdicts"], {"pass": 1, "operational_error": 1})
        self.assertEqual(first["token_cost_usd"], {"known": 1, "known_sum": 0.2, "total": None})
        self.assertEqual(second["token_cost_usd"]["total"], 0)
        for key, expected in [("step_count", 2), ("wall_time_ms", 2000), ("input_tokens", 20), ("output_tokens", 4)]:
            self.assertEqual(first[key]["total"], expected)

    def test_mismatched_controls(self):
        self.save()
        self.save(model="other")
        self.save(limit=4)
        report = self.report()
        self.assertEqual(set(report["separated_by"]), {"model", "budget"})
        self.assertEqual(len(report["groups"]), 3)
        self.assertFalse(any(group["has_contrast"] for group in report["groups"]))
        model_report = self.report("model")
        self.assertEqual(model_report["separated_by"], ["budget"])
        self.assertTrue(model_report["groups"][0]["has_contrast"])

    def test_distinct_notes_are_different_controls(self):
        self.save(memory={"notes": ["one"]})
        self.save(memory={"notes": ["two"]})
        self.assertEqual(self.report("model")["separated_by"], ["memory"])

    def test_exclusions(self):
        self.save(baseline=True)
        self.save(limit=None)
        self.save(environment="different")
        report = self.report()
        self.assertEqual(report["groups"], [])
        self.assertEqual(report["excluded"], {
            "scanner_baseline": 1, "missing_budget": 1, "environment_mismatch": 1
        })

    def test_public_cli(self):
        self.save()
        self.save(memory={"notes": ["private-note"]})
        before = self.path.read_bytes()
        cmd = [sys.executable, compare_runs.__file__, *self.ids, "--db", self.path, "--public-json"]
        output = subprocess.check_output(cmd)
        self.assertEqual(output, subprocess.check_output(cmd))
        self.assertNotIn(b"private", output)
        self.assertNotIn(b"invocation_id", output)
        self.assertEqual(json.loads(output), self.report())
        self.assertEqual(before, self.path.read_bytes())

    def test_duplicate(self):
        self.save()
        self.ids *= 2
        with self.assertRaisesRegex(ValueError, "duplicates"):
            self.report()
