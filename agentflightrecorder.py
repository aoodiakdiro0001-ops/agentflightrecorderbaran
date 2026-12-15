#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agentflightrecorder.py - reliability and cost recorder for agent runs.

Two modes, one file, Python 3.8+ standard library only:

  run      wrap a command, measure it, enforce a small safety blocklist and
           append one JSONL record per attempt
  analyze  read JSONL run logs and compute a Reliability Score, the silent
           error rate, per-tool failure rates, and write one self-contained
           HTML dashboard (SVG chart, no external assets)

Usage:
    python3 agentflightrecorder.py run -- python3 my_agent.py
    python3 agentflightrecorder.py analyze runs.jsonl --html flight-report.html
    python3 agentflightrecorder.py analyze runs.jsonl --json
    python3 agentflightrecorder.py demo --html flight-report.html
"""
import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
from collections import Counter, OrderedDict

VERSION = "1.0.0"
DEFAULT_LOG = "runs.jsonl"
DEFAULT_HTML = "flight-report.html"

TOOL_KEYS = ("tool", "tool_name", "name", "step", "action")
DURATION_KEYS = ("duration_ms", "duration", "ms", "elapsed_ms", "latency_ms")
STATUS_KEYS = ("status", "state", "outcome")
ERROR_KEYS = ("error", "error_message", "message", "stderr")
TIMESTAMP_KEYS = ("ts", "timestamp", "time", "started_at")
SESSION_KEYS = ("session_id", "run_id", "session")

BLOCKLIST = [
    (re.compile(r"rm\s+-rf\s+/(?:\s|$)"), "destructive rm -rf /"),
    (re.compile(r"(?:curl|wget)[^\n|]*\|\s*(?:ba|z)?sh"), "pipe download into a shell"),
    (re.compile(r"\.ssh/(?:id_rsa|id_ed25519|id_ecdsa)"), "SSH private key access"),
    (re.compile(r"(?<![\w.])\.env(?!\.example)\b"), ".env access"),
    (re.compile(r"--dangerously-skip-permissions"), "permission prompt bypass"),
    (re.compile(r"\bmkfs\.|\bdd\s+if=.*of=/dev/"), "disk wipe"),
]


# ------------------------------------------------------------------- ingestion
def _first(entry, keys):
    for key in keys:
        if key in entry and entry[key] not in (None, ""):
            return entry[key]
    return None


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def normalize(entry, index):
    """Map one raw JSONL object to a stable run record."""
    tool = str(_first(entry, TOOL_KEYS) or "step-%d" % index)
    duration = _number(_first(entry, DURATION_KEYS))
    status = str(_first(entry, STATUS_KEYS) or "").lower()
    blocked = bool(entry.get("blocked")) or status in ("blocked", "denied", "forbidden")

    ok = entry.get("ok", entry.get("success"))
    if blocked:
        outcome = "blocked"
    elif ok is True or status in ("success", "ok", "passed", "done", "completed"):
        outcome = "success"
    elif ok is False or status in ("error", "failed", "failure", "timeout"):
        outcome = "failure"
    else:
        code = entry.get("exit_code", entry.get("code"))
        outcome = "failure" if code not in (None, 0, "0") else "success"

    error = _first(entry, ERROR_KEYS)
    return {
        "tool": tool,
        "duration_ms": round(duration, 2),
        "outcome": outcome,
        "error": str(error) if error else "",
        "silent": outcome == "failure" and not error,
        "timestamp": _first(entry, TIMESTAMP_KEYS),
        "session": str(_first(entry, SESSION_KEYS) or ""),
    }


def read_jsonl(path):
    runs = []
    skipped = 0
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for number, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                skipped += 1
                continue
            if isinstance(entry, dict):
                runs.append(normalize(entry, len(runs) + 1))
            else:
                skipped += 1
    return runs, skipped


# --------------------------------------------------------------------- metrics
def _percent(part, whole):
    return round(part / whole * 100, 1) if whole else 0.0


def metrics(runs):
    total = len(runs)
    counts = Counter(run["outcome"] for run in runs)
    success = counts.get("success", 0)
    failure = counts.get("failure", 0)
    blocked = counts.get("blocked", 0)
    silent = sum(1 for run in runs if run["silent"])

    durations = sorted(run["duration_ms"] for run in runs)
    average = round(sum(durations) / total, 1) if total else 0.0
    p95 = durations[min(len(durations) - 1, int(math.ceil(0.95 * len(durations))) - 1)] \
        if durations else 0.0

    tools = OrderedDict()
    for run in runs:
        row = tools.setdefault(run["tool"], {
            "tool": run["tool"], "attempts": 0, "success": 0, "failure": 0,
            "blocked": 0, "duration_ms": 0.0,
        })
        row["attempts"] += 1
        row[run["outcome"]] += 1
        row["duration_ms"] += run["duration_ms"]
    for row in tools.values():
        row["avg_ms"] = round(row["duration_ms"] / row["attempts"], 1) if row["attempts"] else 0
        row["fail_rate"] = _percent(row["failure"] + row["blocked"], row["attempts"])

    failing = sorted(
        [row for row in tools.values() if row["failure"] or row["blocked"]],
        key=lambda row: (-(row["failure"] + row["blocked"]), -row["fail_rate"], row["tool"]))
    slowest = sorted(tools.values(), key=lambda row: -row["avg_ms"])

    return {
        "total": total,
        "success": success,
        "failure": failure,
        "blocked": blocked,
        "silent": silent,
        "reliability_pct": _percent(success, total),
        "silent_error_pct": _percent(silent, total),
        "blocked_pct": _percent(blocked, total),
        "avg_ms": average,
        "p95_ms": p95,
        "tools": list(tools.values()),
        "top_failing": failing[:8],
        "slowest": slowest[:8],
    }


# ------------------------------------------------------------------------ HTML
GREEN, RED, AMBER, INK, MUTED = "#16a34a", "#dc2626", "#d97706", "#0f172a", "#64748b"


def _esc(value):
    text = str(value)
    return (text.replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def donut_svg(data):
    total = max(1, data["total"])
    radius, width, center = 70, 24, 100
    circumference = 2 * math.pi * radius
    parts = []
    offset = 0.0
    for label, value, color in (("success", data["success"], GREEN),
                               ("failure", data["failure"], RED),
                               ("blocked", data["blocked"], AMBER)):
        length = circumference * value / total
        if length > 0:
            parts.append(
                '<circle r="%d" cx="%d" cy="%d" fill="none" stroke="%s" '
                'stroke-width="%d" stroke-dasharray="%.2f %.2f" '
                'stroke-dashoffset="%.2f" transform="rotate(-90 %d %d)">'
                '<title>%s: %d</title></circle>'
                % (radius, center, center, color, width, length,
                   circumference - length, -offset, center, center, label, value))
        offset += length
    return (
        '<svg viewBox="0 0 200 200" width="200" height="200" role="img" '
        'aria-label="Outcome distribution">'
        '<circle r="%d" cx="%d" cy="%d" fill="none" stroke="#e2e8f0" stroke-width="%d"/>%s'
        '<text x="100" y="96" text-anchor="middle" font-size="26" font-weight="700" '
        'fill="%s">%.0f%%</text>'
        '<text x="100" y="118" text-anchor="middle" font-size="11" fill="%s">reliability</text>'
        "</svg>" % (radius, center, center, width, "".join(parts), INK,
                    data["reliability_pct"], MUTED))


def render_html(data, source, runs):
    rows = "".join(
        "<tr><td class='mono'>%s</td><td>%d</td><td>%d</td><td>%d</td>"
        "<td>%d</td><td>%s%%</td><td>%s</td></tr>" % (
            _esc(row["tool"]), row["attempts"], row["success"], row["failure"],
            row["blocked"], row["fail_rate"], row["avg_ms"])
        for row in data["top_failing"])
    slow = "".join(
        "<tr><td class='mono'>%s</td><td>%d</td><td>%s</td></tr>" % (
            _esc(row["tool"]), row["attempts"], row["avg_ms"])
        for row in data["slowest"])
    recent = "".join(
        "<tr><td class='mono'>%s</td><td class='%s'>%s</td><td>%s</td><td>%s</td></tr>" % (
            _esc(run["tool"]),
            "ok" if run["outcome"] == "success" else (
                "bad" if run["outcome"] == "failure" else "warn"),
            _esc(run["outcome"]), run["duration_ms"], _esc(run["error"][:60]))
        for run in runs[-12:][::-1])

    return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Agent Flight Report - {source}</title>
<style>
  body {{ margin: 0; padding: 40px 22px; background: #f8fafc; color: {ink};
         font-family: -apple-system, Segoe UI, Roboto, sans-serif; }}
  .sheet {{ max-width: 940px; margin: 0 auto; background: #fff; border: 1px solid #e2e8f0;
           border-radius: 14px; padding: 32px 36px; }}
  h1 {{ margin: 0; font-size: 24px; }}
  h2 {{ margin: 30px 0 10px; font-size: 17px; border-bottom: 2px solid #e2e8f0;
       padding-bottom: 6px; }}
  .sub {{ color: {muted}; font-size: 13px; margin-top: 6px; }}
  .top {{ display: flex; gap: 28px; align-items: center; flex-wrap: wrap; margin-top: 22px; }}
  .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
           gap: 10px; flex: 1; }}
  .card {{ background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 12px; }}
  .card b {{ display: block; font-size: 22px; }}
  .card span {{ color: {muted}; font-size: 11px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th, td {{ text-align: left; padding: 8px; border-bottom: 1px solid #e2e8f0; }}
  th {{ background: #f1f5f9; }}
  .mono {{ font-family: ui-monospace, Menlo, monospace; font-size: 12px; }}
  .ok {{ color: {green}; }} .bad {{ color: {red}; }} .warn {{ color: {amber}; }}
  footer {{ margin-top: 28px; font-size: 11px; color: #94a3b8; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .sheet {{ border: 0; padding: 0; }} }}
</style></head>
<body><div class="sheet">
  <h1>Agent Flight Report</h1>
  <div class="sub">Source: {source} · generated {stamp} · local only, no telemetry</div>

  <div class="top">
    {donut}
    <div class="cards">
      <div class="card"><b>{total}</b><span>attempts</span></div>
      <div class="card"><b class="ok">{success}</b><span>success</span></div>
      <div class="card"><b class="bad">{failure}</b><span>failure</span></div>
      <div class="card"><b class="warn">{blocked}</b><span>blocked</span></div>
      <div class="card"><b>{silent_pct}%</b><span>silent errors</span></div>
      <div class="card"><b>{avg} ms</b><span>avg · p95 {p95} ms</span></div>
    </div>
  </div>

  <h2>Most failing steps</h2>
  <table><thead><tr><th>Tool</th><th>Attempts</th><th>Success</th><th>Failure</th>
  <th>Blocked</th><th>Fail rate</th><th>Avg ms</th></tr></thead><tbody>{rows}</tbody></table>

  <h2>Slowest steps</h2>
  <table><thead><tr><th>Tool</th><th>Attempts</th><th>Avg ms</th></tr></thead>
  <tbody>{slow}</tbody></table>

  <h2>Recent runs</h2>
  <table><thead><tr><th>Tool</th><th>Outcome</th><th>ms</th><th>Error</th></tr></thead>
  <tbody>{recent}</tbody></table>

  <footer>agent-flight-recorder {version} · MIT © 2026 Baran Avisat · the score is
  success / attempts; blocked attempts count as non-success but are reported
  separately.</footer>
</div></body></html>
""".format(source=_esc(source), ink=INK, muted=MUTED, green=GREEN, red=RED, amber=AMBER,
           stamp=time.strftime("%Y-%m-%d %H:%M"), donut=donut_svg(data),
           total=data["total"], success=data["success"], failure=data["failure"],
           blocked=data["blocked"], silent_pct=data["silent_error_pct"],
           avg=data["avg_ms"], p95=data["p95_ms"], rows=rows, slow=slow,
           recent=recent, version=VERSION)


# ---------------------------------------------------------------- wrapper mode
def check_command(argv):
    """Return a reason string when the command must be blocked, else None."""
    joined = " ".join(argv)
    for pattern, reason in BLOCKLIST:
        if pattern.search(joined):
            return reason
    return None


def append_record(path, record):
    folder = os.path.dirname(os.path.abspath(path))
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_command(argv, log, session):
    reason = check_command(argv)
    record = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tool": argv[0] if argv else "unknown",
        "command": " ".join(argv),
        "session_id": session,
        "duration_ms": 0,
    }
    if reason:
        record.update({"blocked": True, "error": "blocked: " + reason})
        append_record(log, record)
        print("BLOCKED: %s" % reason, file=sys.stderr)
        return 1

    started = time.time()
    code = subprocess.run(argv).returncode
    record["duration_ms"] = round((time.time() - started) * 1000, 1)
    record["exit_code"] = code
    record["ok"] = code == 0
    if code != 0:
        record["error"] = "exit code %d" % code
    append_record(log, record)
    print("recorded %s in %.1f ms (exit %d)" % (record["tool"], record["duration_ms"], code),
          file=sys.stderr)
    return code


# ----------------------------------------------------------------------- demo
DEMO_TOOLS = [
    ("read_file", 40, 3, 0, True),
    ("grep", 30, 2, 0, True),
    ("apply_patch", 70, 12, 0, True),
    ("run_tests", 120, 9, 0, False),
    ("bash", 55, 8, 9, True),
    ("web_fetch", 220, 6, 2, False),
    ("git_commit", 80, 1, 0, False),
]


def demo_runs():
    runs = []
    index = 0
    for tool, attempts, failures, blocked, has_error in DEMO_TOOLS:
        for i in range(attempts):
            index += 1
            if i < blocked:
                outcome, error = "blocked", "blocked: .env access"
            elif i < blocked + failures:
                outcome = "failure"
                error = "assertion failed at step %d" % index if has_error else ""
            else:
                outcome, error = "success", ""
            runs.append({
                "tool": tool,
                "duration_ms": round(20 + (index * 37) % 300, 1),
                "outcome": outcome,
                "error": error,
                "silent": outcome == "failure" and not error,
                "timestamp": None,
                "session": "demo",
            })
    return runs


# ------------------------------------------------------------------------ CLI
def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="agent-flight-recorder",
        description="Reliability and cost recorder for agent runs (JSONL + HTML).")
    parser.add_argument("--version", action="version",
                        version="AgentFlightRecorderBaran " + VERSION)
    sub = parser.add_subparsers(dest="command")

    analyze = sub.add_parser("analyze", help="read a JSONL log and build the report")
    analyze.add_argument("log")
    analyze.add_argument("--html", default=DEFAULT_HTML)
    analyze.add_argument("--json", action="store_true", dest="as_json")

    run = sub.add_parser("run", help="wrap a command and record it")
    run.add_argument("--log", default=DEFAULT_LOG)
    run.add_argument("--session", default="")
    run.add_argument("command", nargs=argparse.REMAINDER)

    demo = sub.add_parser("demo", help="generate a demo dashboard")
    demo.add_argument("--html", default=DEFAULT_HTML)

    args = parser.parse_args(argv)
    if args.command == "analyze":
        runs, skipped = read_jsonl(args.log)
        data = metrics(runs)
        if args.as_json:
            print(json.dumps({"tool": "agent-flight-recorder", "version": VERSION,
                              "source": args.log, "skipped_lines": skipped,
                              "metrics": data}, ensure_ascii=False, indent=2))
        else:
            with open(args.html, "w", encoding="utf-8") as fh:
                fh.write(render_html(data, args.log, runs))
            print("reliability %.1f%% · %d attempts · %d blocked · silent errors %.1f%%"
                  % (data["reliability_pct"], data["total"], data["blocked"],
                     data["silent_error_pct"]))
            print("report: " + os.path.abspath(args.html))
        return 0

    if args.command == "run":
        command = args.command
        if command and command[0] == "--":
            command = command[1:]
        if not command:
            print("usage: agent-flight-recorder run -- <command...>", file=sys.stderr)
            return 2
        return run_command(command, args.log, args.session)

    if args.command == "demo":
        runs = demo_runs()
        data = metrics(runs)
        with open(args.html, "w", encoding="utf-8") as fh:
            fh.write(render_html(data, "demo-runs.jsonl", runs))
        print("reliability %.1f%% · %d attempts · %d blocked · silent errors %.1f%%"
              % (data["reliability_pct"], data["total"], data["blocked"],
                 data["silent_error_pct"]))
        print("report: " + os.path.abspath(args.html))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
