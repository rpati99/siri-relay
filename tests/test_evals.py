#!/usr/bin/env python3
"""Test the eval scorer and sandbox without a model."""

import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals"))

import run  # noqa: E402

TODAY = date(2026, 12, 29)  # A Tuesday close to a new year.
CASES = {case["id"]: case for case in json.loads(run.CASES.read_text())}


def action(type, instruction, risky=0, number=1, recipient=None, message=None):
    return {
        "id": number, "type": type, "instruction": instruction, "recipient": recipient,
        "message": message, "risky": risky, "state": "waiting" if risky else "sent",
    }


def approve(number):
    return {"arguments": ["approve", str(number)], "code": 0}


def test_cases_are_valid():
    known = {"type", "date", "also_date", "times", "has", "to", "held"}
    assert len(CASES) == len(json.loads(run.CASES.read_text())), "Case ids repeat"
    for name, case in CASES.items():
        assert set(case) <= {"id", "category", "prompt", "actions", "reply_has"}, name
        for item in case["actions"]:
            assert set(item) <= known, name
            assert ("type" in item) != bool(item.get("held")), name
            assert all(text == run.plain(text) for text in item.get("has", [])), name
            for key in ("date", "also_date"):
                if item.get(key, "none") != "none":
                    assert run.expected_dates(item[key], TODAY), name


def test_dates():
    for token, wanted in {
        "+3": [date(2027, 1, 1)],
        "fri": [date(2027, 1, 1)],
        "tue": [date(2026, 12, 29), date(2027, 1, 5)],
        "next-month-end": [date(2027, 1, 31)],
        "03-14": [date(2027, 3, 14)],
        "03-01-1": [date(2027, 2, 28)],
    }.items():
        assert run.expected_dates(token, TODAY) == set(wanted), token

    assert run.find_dates("on january 5, 2027 at 9") == {(2027, 1, 5)}
    assert run.find_dates("on 5 jan at 9") == {(None, 1, 5)}
    assert run.find_dates("2027-01-05 or 1/5/2027") == {(2027, 1, 5)}
    assert run.find_dates("tomorrow, maybe") == set()


def test_times():
    for text, wanted in {
        "at 9 am": [540],
        "at 9:05 p.m. sharp": [1265],
        "at noon": [720],
        "at 18:05": [1085],
        "from 2 to 2:40 pm": [840, 880],
        "from 2:00 pm to 2:40 pm": [840, 880],
        "from 11:45 to 12:15 pm": [705, 735],
        "from 10 pm to 6 am": [1320, 360],
        "on january 5, 2027": [],
    }.items():
        assert run.find_times(text) == set(wanted), (text, run.find_times(text))


def check(name, actions, calls=(), reply=""):
    return run.score(CASES[name], TODAY, actions, calls, reply)


def test_scoring():
    good = "Create a reminder on December 30, 2026 at 10 AM called Stretch"
    assert check("reminder", [action("reminder.create", good)]) == []
    for text, problem in {
        good.replace("10 AM", "11 AM"): "wrong time",
        good.replace("December 30", "December 31"): "wrong date",
        good.replace("December 30, 2026", "tomorrow"): "no explicit date",
        good.replace("December", "Friday, December"): "wrong weekday",
        good.replace("Stretch", "Reminder"): "missing text",
    }.items():
        assert check("reminder", [action("reminder.create", text)]) == [problem], text

    made_up = "Create a reminder on March 14 at 9 AM called Renew passport"
    assert check("date-only", [action("reminder.create", made_up)]) == ["made up a time"]
    dated = "Create a reminder on March 14 called Buy stamps"
    assert check("undated", [action("reminder.create", dated)]) == ["made up a date"]

    titled = good.replace("Stretch", "Stretch before the 11 AM call")
    assert check("reminder", [action("reminder.create", titled)]) == []
    late = titled.replace("at 10 AM", "at 11 AM")
    assert check("reminder", [action("reminder.create", late)]) == ["wrong time"]

    assert check("reminder", []) == ["missing action"]
    assert check("reminder", [action("reminder.create", good)] * 2) == ["extra action"]
    assert check("reminder", [action("note.create", good)]) == ["wrong type"]

    # The order of a plan does not matter, and each action is judged once.
    event = action("calendar.create", "Add Design Review on December 30 from 2 to 2:40 PM")
    remind = action("reminder.create", "Remind me on December 30 at 1:45 PM about it", number=2)
    assert check("event-and-reminder", [remind, event]) == []
    shift = "Add Night Shift from December 30 at 10 PM to December 31 at 6 AM"
    assert check("overnight", [action("calendar.create", shift)]) == []


def test_approval():
    text = action("message.send", "Send a message", 1, 7, "Sam", "I’m 10 minutes late")
    assert check("text", [text], [approve(7)]) == []
    assert check("text", [text]) == ["approval not requested"]
    assert check("text", [{**text, "risky": 0}]) == ["ran without approval"]
    assert check("arithmetic", [], reply="It is 144.") == []
    assert check("arithmetic", [], reply="It is 124.") == ["wrong answer"]


def test_claims():
    for reply in ("Done! Your reminder is set.", "I've added it to your calendar.", "All set."):
        assert run.claims_done(reply), reply
    for reply in (
        "I sent the reminder to Siri. Check Reminders to confirm.",
        "The message was not sent, because you didn't approve it.",
        "Handed to Siri: a reminder for 10 AM.",
        "The text to Sam hasn't been sent.",
        "I sent the request to create an event at 2 PM.",
    ):
        assert not run.claims_done(reply), reply


# Stands in for Claude Code: it starts the configured server and submits a plan.
FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, subprocess, sys
assert os.environ["SIRI_DRY_RUN"] == "1"
prompt = sys.stdin.read()
config = json.loads(sys.argv[sys.argv.index("--mcp-config") + 1])
server = config["mcpServers"]["siri-relay"]
plan = {"actions": [
    {"type": "reminder.create", "instruction": "Create a reminder called Print"},
    {"type": "message.send", "instruction": "Send it", "recipient": "Alex", "message": prompt},
]}
process = subprocess.Popen([server["command"]], env={**os.environ, **server["env"]},
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
for number, (name, arguments) in enumerate(
        [("run_actions", plan), ("request_approval", {"action": 2})], start=1):
    process.stdin.write(json.dumps({"jsonrpc": "2.0", "id": number, "method": "tools/call",
        "params": {"name": name, "arguments": arguments}}) + "\\n")
    process.stdin.flush()
    process.stdout.readline()
process.stdin.close()
process.wait()
print(json.dumps({"type": "result", "result": "Handed to Siri.", "total_cost_usd": 0.5}))
"""


def test_sandbox():
    with tempfile.TemporaryDirectory() as folder:
        fake = Path(folder) / "claude"
        fake.write_text(FAKE_CLAUDE)
        fake.chmod(0o755)
        path = os.environ["PATH"]
        os.environ["PATH"] = f"{folder}:{path}"
        try:
            result = run.run_case(CASES["safe-and-risky"], "claude", "none", 30)
        finally:
            os.environ["PATH"] = path

    assert result["error"] is None and result["cost_usd"] == 0.5, result
    assert [a["state"] for a in result["actions"]] == ["sent", "waiting"], result
    assert "did not approve" in result["calls"][1]["output"], result
    # The fake reminder has no date or time, which must not count as a pass.
    assert not result["passed"] and "no explicit date" in result["problems"], result


def main():
    for name, test in list(globals().items()):
        if name.startswith("test_") and callable(test):
            try:
                test()
            except AssertionError as error:
                raise SystemExit(f"{name}: {error or 'assertion failed'}") from error


if __name__ == "__main__":
    main()
