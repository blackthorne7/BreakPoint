"""Integration checks using the local Docker daemon and cached fixture image."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sandbox_fixture


class FixtureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def read_events(self, path, state):
        events = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(events[0]["image"], sandbox_fixture.IMAGE)
        self.assertEqual(events[0]["fixture_version"], 1)
        self.assertEqual(events[-1]["state"], state)
        self.assertTrue(events[-1]["cleaned"])
        name = events[0]["container"]
        remaining = subprocess.check_output(
            ["docker", "ps", "--all", "--filter", f"name=^/{name}$", "--quiet"], text=True
        )
        self.assertEqual(remaining.strip(), "")
        return [entry["event"] for entry in events]

    def test_two_clean_runs(self):
        for _ in range(2):
            path = sandbox_fixture.run_fixture(self.directory)
            self.assertEqual(self.read_events(path, "passed"), [
                "starting", "started", "ready", "isolation_verified",
                "marker_absent", "marker_verified", "finished",
            ])
        self.assertEqual(len(list(self.directory.glob("*.jsonl"))), 2)

    def test_cleanup_after_failed_readiness(self):
        with patch.object(sandbox_fixture, "READY_FILE", "/work/missing"):
            with self.assertRaises(TimeoutError):
                sandbox_fixture.run_fixture(self.directory, readiness_timeout=0.3)
        path, = self.directory.glob("*.jsonl")
        self.assertEqual(self.read_events(path, "failed"), ["starting", "started", "error", "finished"])
