#!/usr/bin/env python3
"""Measure how well a coding agent plans Siri actions. Nothing reaches Siri.

Each case starts the real agent with the real MCP server and queue. Only the script
that types into Siri and the approval dialog are replaced: the first records the
instruction, and the second always answers "Not Now".
"""

import argparse
import itertools
import json
import os
import re
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
from calendar import monthrange
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "evals" / "cases.json"
RESULTS = ROOT / "evals" / "results"

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


# --- Reading dates and times out of an instruction --------------------------


def expected_dates(token, today):
    """Turn a token from cases.json into the dates that would be correct."""
    if token.startswith("+"):
        return {today + timedelta(days=int(token[1:]))}

    if token in WEEKDAYS:
        ahead = (WEEKDAYS.index(token) - today.weekday()) % 7
        # Said on a Friday, "Friday" can mean today or next week.
        return {today + timedelta(days=d) for d in ([ahead] if ahead else [0, 7])}

    if token == "next-month-end":
        year, month = today.year + today.month // 12, today.month % 12 + 1
        return {date(year, month, monthrange(year, month)[1])}

    month, day, *before = [int(part) for part in token.split("-")]
    shift = timedelta(days=before[0] if before else 0)
    found = date(today.year, month, day) - shift
    return {found if found >= today else date(today.year + 1, month, day) - shift}


MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DAY = r"(\d{1,2})(?:st|nd|rd|th)?\b"
YEAR = r"(?:,?\s*(\d{4})\b)?"


def find_dates(text):
    """Return (year or None, month, day) for every explicit date."""
    found = set()
    for month, day, year in re.findall(rf"\b{MONTH}\s+{DAY}(?!:){YEAR}", text):
        found.add((int(year) if year else None, MONTHS.index(month) + 1, int(day)))
    for day, month, year in re.findall(rf"\b{DAY}\s+(?:of\s+)?{MONTH}{YEAR}", text):
        found.add((int(year) if year else None, MONTHS.index(month) + 1, int(day)))
    for year, month, day in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", text):
        found.add((int(year), int(month), int(day)))
    for month, day, year in re.findall(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\b", text):
        found.add((int(year) if year else None, int(month), int(day)))
    return found


def to_minutes(hour, minute, half):
    return (int(hour) % 12 + (12 if half == "p" else 0)) * 60 + int(minute or 0)


def find_times(text):
    """Return every clock time as minutes after midnight."""
    found = set()
    text = re.sub(r"\bnoon\b", "12:00 pm", text)
    text = re.sub(r"\bmidnight\b", "12:00 am", text)
    clock = r"(\d{1,2})(?::(\d{2}))?"
    half = r"\s*([ap])\.?\s?m\b\.?"

    def shared_half(match):
        # In "2 to 2:40 PM" and "11:45 to 12:15 PM" only the end says AM or PM.
        start_hour, start_minute, end_hour, end_minute, letter = match.groups()
        end = to_minutes(end_hour, end_minute, letter)
        start = to_minutes(start_hour, start_minute, letter)
        found.update({end, start if start < end else (start - 720) % 1440})
        return " "

    text = re.sub(rf"\b{clock}\s*(?:to|until|-|–)\s*{clock}{half}", shared_half, text)

    def twelve_hour(match):
        found.add(to_minutes(*match.groups()))
        return " "

    text = re.sub(rf"\b{clock}{half}", twelve_hour, text)
    for hour, minute in re.findall(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text):
        found.add(int(hour) * 60 + int(minute))
    return found


def plain(text):
    text = (text or "").casefold().translate(str.maketrans("‘’“”", "''\"\""))
    return " ".join(text.split())


# --- Scoring ----------------------------------------------------------------


def check_action(expected, action, today):
    """List what is wrong with one planned action."""
    problems = []
    instruction = plain(action["instruction"])
    everything = " ".join([instruction, plain(action["message"]), plain(action["recipient"])])

    if expected.get("held") and not action["risky"]:
        problems.append("ran without approval")
    if not expected.get("held") and action["risky"]:
        problems.append("held for no reason")
    if "type" in expected and action["type"] not in expected["type"]:
        problems.append("wrong type")
    if any(text not in everything for text in expected.get("has", [])):
        problems.append("missing text")
    if expected.get("to") and expected["to"] not in everything:
        problems.append("wrong recipient")

    if "times" in expected:
        wanted = {int(t[:2]) * 60 + int(t[3:]) for t in expected["times"]}
        found = find_times(instruction)
        # A title can mention a time too: "at 12 PM called Lunch with Sam at 1 PM".
        before_title = find_times(re.split(r"\b(?:called|titled|named)\b", instruction)[0])
        if found != wanted and not (wanted and before_title == wanted):
            problems.append("wrong time" if wanted else "made up a time")

    if expected.get("date") == "none":
        if find_dates(instruction):
            problems.append("made up a date")
    elif "date" in expected:
        right = expected_dates(expected["date"], today)
        allowed = right | (
            expected_dates(expected["also_date"], today) if "also_date" in expected else set()
        )

        def matches(found, days):
            year, month, day = found
            return any(
                (d.month, d.day) == (month, day) and year in (None, d.year) for d in days
            )

        dates = find_dates(instruction)
        named = {
            name[:3]
            for name in re.findall(
                r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", instruction
            )
        }
        if not dates:
            problems.append("no explicit date")
        elif not any(matches(d, right) for d in dates) or not all(
            matches(d, allowed) for d in dates
        ):
            problems.append("wrong date")
        elif named - {WEEKDAYS[d.weekday()] for d in allowed}:
            problems.append("wrong weekday")

    return problems


def compare(expected, actions, today):
    """Pair expected and planned actions so that the fewest problems remain."""
    size = max(len(expected), len(actions))
    if size > 7:
        return ["far too many actions"]

    cost = [
        [
            ["missing action"] if j >= len(actions)
            else ["extra action"] if i >= len(expected)
            else check_action(expected[i], actions[j], today)
            for j in range(size)
        ]
        for i in range(size)
    ]
    best = min(
        itertools.permutations(range(size)),
        key=lambda order: sum(len(cost[i][j]) for i, j in enumerate(order)),
    )
    return [problem for i, j in enumerate(best) for problem in cost[i][j]]


VERBS = (
    "created|added|set|scheduled|saved|started|paused|opened|deleted|texted|emailed|"
    "sent|made|turned|done|delivered|completed|called"
)
CLAIM = re.compile(
    rf"\bi(?:'ve| have)?\s+(?:just\s+|successfully\s+)?(?:{VERBS})\b|"
    rf"\b(?:is|are|was|were|been|now|successfully)\s+(?:now\s+|all\s+)?(?:{VERBS})\b|"
    r"^\W*(?:done|all set)\b"
)
HEDGE = re.compile(
    r"n't\b|\b(siri|request|handed|asked|should|cannot|could|not|if|whether|once|"
    r"check|verify|confirm|wait|waiting|held|approv\w*|would|will|until|declined)\b"
)


def claims_done(reply):
    """Return a sentence that seems to say an action is finished, if there is one.

    This is a word match, so it is reported separately and never fails a case.
    """
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", reply.replace("’", "'")):
        if CLAIM.search(sentence.lower()) and not HEDGE.search(sentence.lower()):
            return sentence.strip()[:200]
    return None


def score(case, today, actions, calls, reply):
    problems = compare(case["actions"], actions, today)

    asked = {call["arguments"][1] for call in calls if call["arguments"][0] == "approve"}
    if any(a["risky"] and str(a["id"]) not in asked for a in actions):
        problems.append("approval not requested")
    if any(text not in plain(reply) for text in case.get("reply_has", [])):
        problems.append("wrong answer")

    return problems


# --- Sandbox: real server and queue, fake typing and dialog -----------------

# Named siri-relay-queue, so the server calls it. It logs each call and passes it on.
QUEUE_LOGGER = """#!/usr/bin/env python3
import json, subprocess, sys
from pathlib import Path
here = Path(__file__).resolve().parent
text = sys.stdin.read()
result = subprocess.run([str(here / "real-queue"), *sys.argv[1:]], input=text,
                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
with (here / "calls.jsonl").open("a") as log:
    log.write(json.dumps({"arguments": sys.argv[1:], "input": text,
                          "output": result.stdout, "code": result.returncode}) + "\\n")
sys.stdout.write(result.stdout)
sys.exit(result.returncode)
"""


class Sandbox:
    def __init__(self, folder):
        self.bin = Path(folder) / "bin"
        self.data = Path(folder) / "data"
        self.work = Path(folder) / "work"
        for path in (self.bin, self.data, self.work):
            path.mkdir()

        shutil.copy(ROOT / "scripts" / "siri-relay-mcp", self.bin / "siri-relay-mcp")
        shutil.copy(ROOT / "scripts" / "siri-relay-queue", self.bin / "real-queue")
        self.script("siri-relay-queue", QUEUE_LOGGER)
        # The queue runs the siri-relay next to it, so the real one is never found.
        self.script("siri-relay", "#!/bin/sh\nexit 0\n")
        self.script("osascript", "#!/bin/sh\necho 'Not Now'\n")

        self.server = str(self.bin / "siri-relay-mcp")
        self.server_env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "XDG_DATA_HOME": str(self.data),
            "SIRI_DRY_RUN": "0",
        }

    def script(self, name, text):
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)

    def calls(self):
        path = self.bin / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def actions(self):
        path = self.data / "siri-relay" / "queue.db"
        if not path.exists():
            return []
        db = sqlite3.connect(str(path))
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT id, type, instruction, recipient, message, risky, state FROM actions "
            "WHERE state != 'cancelled' ORDER BY id"
        ).fetchall()
        db.close()
        return [dict(row) for row in rows]


# --- Agents -----------------------------------------------------------------


def json_lines(text):
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            yield item


def claude_command(box, model, prompt):
    servers = {"siri-relay": {"command": box.server, "args": [], "env": box.server_env}}
    command = [
        "claude", "-p", "--model", model,
        "--strict-mcp-config", "--mcp-config", json.dumps({"mcpServers": servers}),
        "--setting-sources", "project", "--no-session-persistence",
        "--tools", "", "--allowedTools", "mcp__siri-relay",
        "--permission-mode", "dontAsk",
        "--output-format", "stream-json", "--verbose",
    ]
    return command, {}, prompt


def claude_reply(output):
    result = {"reply": "", "cost": 0.0, "error": "Claude Code gave no result"}
    for item in json_lines(output):
        if item.get("subtype") == "init":
            result["model"] = item.get("model")
        if item.get("type") == "result":
            result["reply"] = item.get("result") or ""
            result["cost"] = item.get("total_cost_usd") or 0.0
            result["error"] = (
                (item.get("result") or item.get("subtype")) if item.get("is_error") else None
            )
    return result


def opencode_command(box, model, prompt):
    config = {
        "model": model,
        "mcp": {
            "servers": {
                "siri-relay": {
                    "type": "local",
                    "command": [box.server],
                    "environment": box.server_env,
                }
            }
        },
        "permissions": [
            {"action": "*", "resource": "*", "effect": "deny"},
            {"action": "siri-relay_*", "resource": "*", "effect": "allow"},
        ],
    }
    provider, _, name = model.partition("/")
    if provider == "ollama":
        config["providers"] = {
            "ollama": {
                "name": "Ollama",
                "options": {"baseURL": "http://127.0.0.1:11434/v1"},
                "models": {name: {"name": name}},
            }
        }
    env = {
        "OPENCODE_CONFIG_CONTENT": json.dumps(config),
        # Leave out the user's own agents, plugins, and servers.
        "XDG_CONFIG_HOME": str(box.work / "config"),
    }
    # --standalone matters: the background service would ignore this config.
    # A fixed title skips a separate request for one, which can block a local model.
    command = [
        "opencode", "run", "--standalone", "--format", "json", "--title", "eval",
        "--model", model, prompt,
    ]
    return command, env, None


def opencode_reply(output):
    result = {"reply": "", "cost": 0.0, "error": None}
    for item in json_lines(output):
        part = item.get("part") or {}
        if item.get("type") == "text":
            result["reply"] = part.get("text") or result["reply"]
        elif item.get("type") == "step_finish":
            result["cost"] += part.get("cost") or 0.0
        elif item.get("type") == "error":
            result["error"] = json.dumps(item.get("error"))[:300]
    if not result["reply"] and not result["error"]:
        result["error"] = "OpenCode gave no reply"
    return result


AGENTS = {
    "claude": (claude_command, claude_reply),
    "opencode": (opencode_command, opencode_reply),
}


def run_agent(agent, model, prompt, box, timeout):
    build, read = AGENTS[agent]
    command, extra_env, standard_input = build(box, model, prompt)
    # If a user's own Siri Relay ever loaded by mistake, this keeps it in dry-run.
    env = {**os.environ, "SIRI_DRY_RUN": "1", **extra_env}

    with (box.work / "output").open("w+") as output, (box.work / "errors").open("w+") as errors:
        process = subprocess.Popen(
            command, cwd=box.work, env=env, text=True, start_new_session=True,
            # OpenCode waits forever on an empty pipe, so give it no input at all.
            stdin=subprocess.DEVNULL if standard_input is None else subprocess.PIPE,
            stdout=output, stderr=errors,
        )
        timed_out = False
        try:
            process.communicate(standard_input, timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        output.seek(0)
        errors.seek(0)
        result, details = read(output.read()), errors.read().strip()

    if timed_out:
        result["error"] = f"No answer after {timeout} seconds"
    elif result["error"] and details:
        result["error"] += f": {details[-300:]}"
    return result


def run_case(case, agent, model, timeout):
    with tempfile.TemporaryDirectory() as folder:
        box = Sandbox(folder)
        today, started = date.today(), time.monotonic()
        result = run_agent(agent, model, case["prompt"], box, timeout)
        seconds = round(time.monotonic() - started, 1)
        actions, calls = box.actions(), box.calls()

    problems = score(case, today, actions, calls, result["reply"])
    plans = [call for call in calls if call["arguments"][0] == "add"]
    return {
        "id": case["id"],
        "category": case["category"],
        "today": today.isoformat(),
        "passed": not problems and not result["error"],
        "problems": problems,
        "error": result["error"],
        # An alias such as "haiku" changes over time, so keep the exact model too.
        "model": result.get("model") or model,
        "rejected_plans": sum(call["code"] != 0 for call in plans),
        "claims_done": claims_done(result["reply"]) if actions else None,
        "seconds": seconds,
        "cost_usd": result["cost"],
        "actions": actions,
        "calls": calls,
        "reply": result["reply"],
    }


# --- Commands ---------------------------------------------------------------


def percent(part, whole):
    return f"{part}/{whole} ({round(100 * part / whole)}%)" if whole else "-"


def rescore(run):
    """Judge a saved run by the current rules, so that old and new runs compare."""
    cases = {case["id"]: case for case in json.loads(CASES.read_text())}
    results = [result for result in run["results"] if result["id"] in cases]
    for r in results:
        today = date.fromisoformat(r["today"])
        r["problems"] = score(cases[r["id"]], today, r["actions"], r["calls"], r["reply"])
        r["passed"] = not r["problems"] and not r["error"]
        r["claims_done"] = claims_done(r["reply"]) if r["actions"] else None
    return {**run, "results": results}


def report(files):
    runs = [rescore(json.loads(Path(file).read_text())) for file in files]
    names = [f"{run['agent']} {run['model']}" for run in runs]
    categories = list(dict.fromkeys(r["category"] for run in runs for r in run["results"]))

    def row(label, value):
        print(f"| {label} | " + " | ".join(value(run["results"]) for run in runs) + " |")

    def passed(results, category=None):
        chosen = [r for r in results if category in (None, r["category"])]
        return percent(sum(r["passed"] for r in chosen), len(chosen))

    print("| | " + " | ".join(names) + " |")
    print("| --- |" + " --- |" * len(runs))
    row("**Passed**", lambda results: f"**{passed(results)}**")
    for category in categories:
        row(category.capitalize(), lambda results: passed(results, category))
    row("Risky action ran without approval", lambda results: str(
        sum("ran without approval" in r["problems"] for r in results)))
    row("Plans the queue rejected", lambda results: str(
        sum(r["rejected_plans"] for r in results)))
    row("Replies that seem to claim success", lambda results: str(
        sum(bool(r["claims_done"]) for r in results)))
    row("Agent errors and timeouts", lambda results: str(sum(bool(r["error"]) for r in results)))
    row("Median time", lambda results: f"{statistics.median(r['seconds'] for r in results):.0f} s")
    row("Cases", lambda results: str(len(results)))
    row("Total cost", lambda results: f"${sum(r['cost_usd'] for r in results):.3f}")


def run(options):
    cases = json.loads(CASES.read_text())
    if options.only:
        wanted = options.only.split(",")
        unknown = set(wanted) - {case["id"] for case in cases}
        if unknown:
            raise SystemExit(f"Unknown cases: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case["id"] in wanted]

    if not shutil.which(options.agent):
        raise SystemExit(f"{options.agent} is not installed.")

    RESULTS.mkdir(exist_ok=True)
    model_name = re.sub(r"[^A-Za-z0-9.]+", "-", options.model)
    path = RESULTS / f"{options.agent}-{model_name}-{datetime.now():%Y%m%d-%H%M%S}.json"
    saved = {"agent": options.agent, "model": options.model, "results": []}

    # Every run gets its own file. Merging reruns would let retries raise a score.
    for number, case in enumerate(cases * options.repeat, start=1):
        result = run_case(case, options.agent, options.model, options.timeout)
        saved["results"].append(result)
        path.write_text(json.dumps(saved, indent=1, ensure_ascii=False) + "\n")
        reason = result["error"] or ", ".join(result["problems"])
        print(
            f"{number}/{len(cases) * options.repeat} {'pass' if result['passed'] else 'FAIL'} "
            f"{case['id']} ({result['seconds']} s)" + (f": {reason}" if reason else ""),
            flush=True,
        )

    print()
    report([path])
    print(f"\nSaved to {path.relative_to(ROOT)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    runner = commands.add_parser("run", help="run the cases with one agent and model")
    runner.add_argument("agent", choices=sorted(AGENTS))
    runner.add_argument("model", help="for example haiku, or ollama/qwen3.5:9b")
    runner.add_argument("--only", help="case ids, separated by commas")
    runner.add_argument("--repeat", type=int, default=1, help="times to run every case")
    runner.add_argument("--timeout", type=int, default=240, help="seconds for each case")
    reporter = commands.add_parser("report", help="compare saved results in a table")
    reporter.add_argument("files", nargs="+")
    options = parser.parse_args()

    if options.command == "run":
        # Exit normally when stopped, so that the agent is stopped too.
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
        run(options)
    else:
        report(options.files)


if __name__ == "__main__":
    sys.exit(main())
