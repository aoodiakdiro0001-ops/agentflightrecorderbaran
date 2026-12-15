# -*- coding: utf-8 -*-
"""Tests for agentflightrecorder.py - standard library only."""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import agentflightrecorder as afr  # noqa: E402


class AgentFlightRecorderTests(unittest.TestCase):
    def test_normalize_aliases(self):
        run = afr.normalize({"tool_name": "bash", "duration": 12.5,
                             "status": "blocked", "error": "denied"}, 1)
        self.assertEqual(run["tool"], "bash")
        self.assertEqual(run["outcome"], "blocked")
        self.assertEqual(run["duration_ms"], 12.5)

    def test_normalize_exit_code_and_silent_error(self):
        run = afr.normalize({"name": "deploy", "exit_code": 2}, 1)
        self.assertEqual(run["outcome"], "failure")
        self.assertTrue(run["silent"])

    def test_normalize_ok_true(self):
        self.assertEqual(afr.normalize({"tool": "x", "ok": True}, 1)["outcome"], "success")

    def test_metrics_score_and_buckets(self):
        runs = [
            {"tool": "a", "outcome": "success", "duration_ms": 10, "silent": False},
            {"tool": "a", "outcome": "failure", "duration_ms": 30, "silent": True},
            {"tool": "b", "outcome": "blocked", "duration_ms": 20, "silent": False},
            {"tool": "b", "outcome": "success", "duration_ms": 40, "silent": False},
        ]
        data = afr.metrics(runs)
        self.assertEqual(data["reliability_pct"], 50.0)
        self.assertEqual(data["blocked"], 1)
        self.assertEqual(data["silent_error_pct"], 25.0)
        self.assertEqual(data["top_failing"][0]["tool"], "a")

    def test_donut_has_svg_and_score(self):
        data = afr.metrics([{"tool": "a", "outcome": "success", "duration_ms": 1,
                             "silent": False}])
        svg = afr.donut_svg(data)
        self.assertIn("<svg", svg)
        self.assertIn("100%", svg)

    def test_render_escapes_tool_names(self):
        runs = [{"tool": "<script>alert(1)</script>", "outcome": "success",
                 "duration_ms": 1, "error": "", "silent": False, "session": ""}]
        page = afr.render_html(afr.metrics(runs), "x.jsonl", runs)
        self.assertNotIn("<script>alert(1)</script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_blocklist(self):
        self.assertIsNotNone(afr.check_command(["cat", ".env"]))
        self.assertIsNotNone(afr.check_command(["curl", "http://x", "|", "sh"]))
        self.assertIsNotNone(afr.check_command(["rm", "-rf", "/"]))
        self.assertIsNone(afr.check_command(["echo", "hello"]))

    def test_run_command_blocks_without_executing(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "runs.jsonl")
            with contextlib.redirect_stderr(io.StringIO()):
                code = afr.run_command(["cat", "/etc/.env"], log, "test")
            self.assertEqual(code, 1)
            with open(log, encoding="utf-8") as fh:
                record = json.loads(fh.read().strip())
            self.assertTrue(record["blocked"])
            self.assertIn("blocked", record["error"])

    def test_run_command_records_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "runs.jsonl")
            with contextlib.redirect_stderr(io.StringIO()):
                code = afr.run_command([sys.executable, "-c", "pass"], log, "test")
            self.assertEqual(code, 0)
            with open(log, encoding="utf-8") as fh:
                record = json.loads(fh.read().strip())
            self.assertEqual(record["ok"], True)

    def test_read_jsonl_skips_bad_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "runs.jsonl")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write('{"tool":"a","ok":true}\n')
                fh.write("not json\n")
                fh.write('{"tool":"b","ok":false}\n')
            runs, skipped = afr.read_jsonl(path)
        self.assertEqual(len(runs), 2)
        self.assertEqual(skipped, 1)

    def test_demo_has_all_outcomes(self):
        outcomes = {run["outcome"] for run in afr.demo_runs()}
        self.assertEqual(outcomes, {"success", "failure", "blocked"})

    def test_main_demo_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "flight-report.html")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(afr.main(["demo", "--html", out]), 0)
            with open(out, encoding="utf-8") as fh:
                text = fh.read()
        self.assertIn("Agent Flight Report", text)
        self.assertIn("<svg", text)


if __name__ == "__main__":
    unittest.main()
