#!/usr/bin/env python3
"""Test the action queue with the real executor and a mocked Siri UI."""

import json
import os
import re
import sqlite3
import stat
import subprocess
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE = ROOT / "scripts" / "siri-relay-queue"

MOCK_PBCOPY = '#!/bin/sh\ncat > "$MOCK_DIR/clipboard"\n'
# Records what Siri would receive. FAIL and CRASH in the text trigger an
# script error and a killed executor. Only the approval dialog is AppleScript,
# which starts with "-"; "answer" holds the button the user clicks.
MOCK_OSASCRIPT = """#!/bin/sh
cat > /dev/null
if [ "$1" = "-" ]; then
  printf '%s\\n' "$@" > "$MOCK_DIR/dialog"
  cat "$MOCK_DIR/answer" 2>/dev/null || { echo "no display" >&2; exit 1; }
  exit 0
fi
text="$(cat "$MOCK_DIR/clipboard")"
case "$text" in
  *FAIL*) [ -e "$MOCK_DIR/fixed" ] || { echo "not allowed" >&2; exit 1; } ;;
  *CRASH*) kill -9 $PPID; exit 1 ;;
  *NOSIRI*) [ -e "$MOCK_DIR/fixed" ] || { echo "Siri did not open"; exit 0; } ;;
esac
printf '%s\\n' "$text" >> "$MOCK_DIR/siri"
"""


# The "Siri is on" setting. Tests must not depend on this Mac's own settings.
MOCK_DEFAULTS = '#!/bin/sh\n[ -e "$MOCK_DIR/siri-off" ] && echo 0 || echo 1\n'


class Sandbox:
    def __init__(self, temp):
        self.temp = Path(temp)
        self.data = self.temp / "data" / "siri-relay"
        self.db_path = self.data / "queue.db"
        mock_bin = self.temp / "bin"
        mock_bin.mkdir()

        for name, text in (
            ("pbcopy", MOCK_PBCOPY),
            ("osascript", MOCK_OSASCRIPT),
            ("defaults", MOCK_DEFAULTS),
        ):
            (mock_bin / name).write_text(text)
            (mock_bin / name).chmod(0o755)

        self.env = {
            **os.environ,
            "PATH": f"{mock_bin}{os.pathsep}{os.environ['PATH']}",
            "MOCK_DIR": str(self.temp),
            "XDG_DATA_HOME": str(self.temp / "data"),
            "SIRI_DRY_RUN": "0",
            "SIRI_OPEN_DELAY": "0",
            "SIRI_PASTE_DELAY": "0",
            "SIRI_SETTLE_SECONDS": "0",
            "SIRI_LOCK_TIMEOUT_SECONDS": "1",
        }

    def run(self, *arguments, ok=True, **env):
        result = subprocess.run(
            [str(QUEUE), *arguments],
            env={**self.env, **env},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
        )
        assert (result.returncode == 0) == ok, f"{arguments}: {result.stdout}"
        assert "Traceback" not in result.stdout, result.stdout
        return result.stdout

    def add(self, *actions, ok=True, env=None, **plan):
        return self.run(
            "add", json.dumps({"actions": list(actions), **plan}), ok=ok, **(env or {})
        )

    def sql(self, query, *parameters):
        db = sqlite3.connect(str(self.db_path))
        rows = db.execute(query, parameters).fetchall()
        db.commit()
        db.close()
        return rows

    def states(self):
        rows = self.sql("SELECT state, reason FROM actions ORDER BY id")
        return [f"{state}:{reason}" if reason else state for state, reason in rows]

    def siri(self):
        """Return and clear what Siri received."""
        path = self.temp / "siri"
        lines = path.read_text().splitlines() if path.exists() else []
        path.unlink() if path.exists() else None
        return lines


    def approve(self, number, answer, **options):
        """Click a button in the approval dialog. Return (output, dialog)."""
        (self.temp / "answer").write_text(answer + "\n")
        output = self.run("approve", str(number), **options)
        return output, (self.temp / "dialog").read_text()


def safe(instruction, **extra):
    return {"type": "reminder.create", "instruction": instruction, **extra}


def risky(instruction, **extra):
    return {"type": "message.send", "instruction": instruction, **extra}


def test_order_and_confirmation(box):
    output = box.add(
        safe("One $50 don't"),
        risky("Send hi", recipient="Sam", message="hi", depends_on=[1]),
        safe("Three", depends_on=[2]),
        safe("Four"),
    )
    assert box.siri() == ["One $50 don't", "Four"]
    assert box.states() == ["sent", "waiting", "queued", "sent"]
    assert "Sent 2 action(s)" in output and "#2 message.send to Sam" in output
    assert "siri-relay-queue run" not in output, "Held actions are not runnable"

    box.run("confirm", ok=False)
    box.run("confirm", "1", ok=False)
    box.run("confirm", "99", ok=False)
    box.run("confirm", "2", "99", ok=False)
    assert box.states()[1] == "waiting", "A partly invalid confirm changed state"

    box.run("confirm", "#2")
    assert box.siri() == ["Send hi", "Three"]
    assert box.states() == ["sent"] * 4
    box.run("confirm", "2", ok=False)
    assert box.siri() == [], "An action was sent twice"
    assert stat.S_IMODE(box.db_path.stat().st_mode) == 0o600


def test_unlisted_or_mislabelled_actions_wait(box):
    box.add({"type": "something.new", "instruction": "Do it"})
    box.add(safe("Send a message to Sam"))
    box.add(safe("please delete my notes"))
    box.add(safe("Create a reminder to send the report"))
    assert box.states() == ["waiting", "waiting", "waiting", "sent"]


def test_only_small_adjustments_run_unasked(box):
    def held(instruction):
        box.add({"type": "system.adjust", "instruction": instruction})
        return box.states()[-1] == "waiting"

    for instruction in (
        "Set the volume to 30 percent",
        "Turn the brightness up.",
        "Turn on Dark Mode",
        "Mute the sound",
    ):
        assert not held(instruction), instruction

    for instruction in (
        "Turn on Do Not Disturb",
        "Turn off the firewall",
        "Set the volume to 30 percent and turn off the firewall",
        "Mute. Turn off Wi-Fi",
    ):
        assert held(instruction), instruction


def test_failure_blocks_dependents_until_retry(box):
    output = box.add(
        safe("FAIL"),
        safe("Next", depends_on=[1]),
        risky("Send last", depends_on=[2]),
        safe("Independent"),
    )
    assert box.siri() == ["Independent"]
    assert box.states() == ["dead:failed", "dead:blocked", "dead:blocked", "sent"]
    assert "not allowed" in output
    assert "Retry #1 instead" in box.run("retry", "2", ok=False)

    (box.temp / "fixed").touch()
    box.run("retry", "1")
    assert box.siri() == ["FAIL", "Next"]
    assert box.states() == ["sent", "sent", "waiting", "sent"], "Risky must ask again"


def test_interrupted_action_is_never_resent_automatically(box):
    box.add(safe("CRASH"), safe("After", depends_on=[1]))
    assert box.states() == ["dead:unknown", "dead:blocked"]
    (box.data / "siri-ui.lock").rmdir()

    assert "may already have happened" in box.run("retry", "1")
    assert box.states() == ["waiting", "queued"]
    assert box.siri() == []

    box.run("mark-sent", "1")
    assert box.siri() == ["After"]
    assert box.states() == ["sent", "sent"]

    # The queue process itself died while Siri was in use.
    box.add(safe("Lost"))
    box.siri()
    box.sql("UPDATE actions SET state = 'running' WHERE id = 3")
    assert "mark-sent 3" in box.run("list")
    assert box.states()[2] == "dead:unknown"
    box.run("mark-sent", "2", ok=False)


def test_busy_siri_is_retried_then_dead(box):
    lock = box.data / "siri-ui.lock"
    lock.mkdir(parents=True)
    output = box.add(safe("One"), safe("Two"))
    assert "siri-relay-queue run 1" in output
    assert box.states() == ["queued", "queued"]
    box.run("run", "1")
    box.run("run", "1")
    assert box.states() == ["dead:failed", "dead:failed"]
    lock.rmdir()
    assert box.siri() == []
    box.run("retry", "1", "2")
    assert box.siri() == ["One", "Two"]


def test_unusable_siri_stops_the_plan(box):
    (box.temp / "siri-off").touch()
    output = box.add(safe("One"), safe("Two"), risky("Send three"))
    assert "Siri is turned off" in output and box.siri() == []
    assert box.states() == ["dead:failed", "dead:failed", "waiting"]
    (box.temp / "siri-off").unlink()
    box.run("retry", "1", "2")
    assert box.siri() == ["One", "Two"]

    output = box.add(safe("NOSIRI"), safe("Later"))
    assert "Siri did not open" in output and box.siri() == []
    assert box.states()[3:] == ["dead:failed", "dead:failed"]


def test_cancel_takes_dependents(box):
    box.add(risky("Send a"), safe("B", depends_on=[1]), risky("Send c"))
    box.run("cancel", "1")
    assert box.states() == ["cancelled", "cancelled", "waiting"]
    box.run("cancel", "1", ok=False)
    box.run("retry", "1", ok=False)
    assert box.siri() == []


def test_approval_dialog(box):
    text = 'Say "hi" $50 & don\'t'
    box.add(risky(f"Send {text}", recipient="Sam", message=text))

    box.run("approve", "1", ok=False)  # The dialog could not be shown.
    for answer in ("Not Now", "No Answer"):
        output, dialog = box.approve(1, answer)
        assert "did not approve" in output
        assert "message.send to Sam" in dialog and dialog.count(text) == 2
    box.approve(1, "Something else", ok=False)
    assert box.states() == ["waiting"] and box.siri() == []

    box.approve(1, "Send")
    assert box.siri() == [f"Send {text}"] and box.states() == ["sent"]
    box.approve(1, "Send", ok=False)

    box.add(risky("Send two"))
    box.approve(2, "Discard")
    box.add(safe("FAIL"), safe("After", depends_on=[1]))
    box.approve(4, "Try Again", ok=False)  # Blocked by 3.
    (box.temp / "fixed").touch()
    _, dialog = box.approve(3, "Try Again")
    assert "This action failed" in dialog
    assert box.siri() == ["FAIL", "After"]

    box.add(safe("CRASH"), safe("Last", depends_on=[1]))
    (box.data / "siri-ui.lock").rmdir()
    _, dialog = box.approve(5, "Already Done")
    assert "may already have happened" in dialog and "Send Again" in dialog
    assert box.siri() == ["Last"]
    assert box.states() == ["sent", "cancelled"] + ["sent"] * 4

    box.add(risky("Send " + "x" * 3000))
    assert "TOO LONG TO SHOW IN FULL" in box.approve(7, "Not Now")[1]


def test_expiry_and_retention(box):
    box.add(risky("Send old"))
    box.sql("UPDATE actions SET expires_at = 1, created_at = 1")
    box.run("confirm", "1", ok=False)
    assert box.states() == ["dead:expired"]
    box.run("retry", "1")
    assert box.states() == ["waiting"]

    # A safe action that sat for more than an hour may no longer make sense.
    box.add(safe("FAIL"))
    box.sql("UPDATE actions SET created_at = ? WHERE id = 2", time.time() - 7200)
    box.run("retry", "2")
    assert box.states() == ["waiting", "waiting"]

    box.run("cancel", "1")
    box.sql("UPDATE actions SET updated_at = 1")
    box.run("list")
    assert [row[0] for row in box.sql("SELECT id FROM actions")] == [2]
    box.run("cancel", "2")
    box.sql("UPDATE actions SET updated_at = 1")
    box.add(safe("New"))
    assert box.sql("SELECT id FROM actions") == [(3,)], "A number was reused"


def test_duplicates(box):
    output = box.add(safe("Same"), safe(" same  "), safe("Other", depends_on=[2]))
    assert box.siri() == ["Same", "Other"] and "Skipped 1 duplicate" in output

    repeated = (safe("Same"), safe("Other", depends_on=[1]))
    assert "already added" in box.add(*repeated, ok=False)
    box.add(*repeated, allow_duplicates=True)
    assert box.siri() == ["Same", "Other"]


def test_invalid_plans(box):
    for plan in (
        "nope",
        "[]",
        "{}",
        '{"actions":[]}',
        '{"actions":["x"]}',
        '{"actions":[{"type":"app.open"}]}',
        '{"actions":[{"type":"app.open","instruction":" "}]}',
        '{"actions":[{"type":"app.open","instruction":"x","dependsOn":[1]}]}',
        '{"actions":[{"type":"app.open","instruction":"x","depends_on":[1]}]}',
        '{"actions":[{"type":"app.open","instruction":"x"}],"force":true}',
        '{"actions":[{"type":"calendar.create","instruction":"Event at 2 PM for 40 minutes"}]}',
        '{"actions":[{"type":"calendar.create","instruction":"Event at 2 for an hour"}]}',
        '{"actions":[{"type":"calendar.create","instruction":"A 25-minute standup at 2 PM"}]}',
        '{"actions":[{"type":"reminder.create","instruction":"x on Friday, December 31, 2026"}]}',
        '{"actions":[{"type":"reminder.create","instruction":"x on Friday, February 30"}]}',
    ):
        box.run("add", plan, ok=False)

    box.run(ok=False)
    box.run("run", "1", ok=False)
    assert box.sql("SELECT COUNT(*) FROM requests") == [(0,)]


def test_event_with_a_duration_in_its_title(box):
    title = "Create an event from 2 PM to 2:40 PM called Run for 30 minutes"
    box.add({"type": "calendar.create", "instruction": title})
    box.add(safe("Remind me to rest for 10 minutes", recipient="", message=""))
    assert box.states() == ["sent", "sent"]


def test_event_alerts_are_not_durations(box):
    for text in ("at 2 PM with an alert 15 minutes before", "in 20 minutes", "at 2 PM"):
        box.add({"type": "calendar.create", "instruction": f"Create an event {text}"})
    assert box.states() == ["sent"] * 3


def test_weekday_must_match_the_date(box):
    soon = date.today() + timedelta(days=3)
    wrong = soon + timedelta(days=1)
    day = f"{soon:%B} {soon.day}"

    for text in (
        f"on {soon:%A}, {day}",
        f"on {soon:%a} {soon:%b} {soon.day}, {soon.year}",
        "on Thursday, December 31, 2026",
        # The weekday belongs to the title here, not to the date.
        f"called {wrong:%A} review on {day}",
    ):
        box.add(safe(f"Create a reminder {text}"))
    assert box.states() == ["sent"] * 4

    output = box.add(safe(f"Create a reminder on {wrong:%A}, {day}"), ok=False)
    assert f"is a {soon:%A}" in output and "Nothing was added" in output
    assert len(box.states()) == 4


def test_dry_run_changes_nothing(box):
    box.add(risky("Send real"))
    before = box.sql("SELECT * FROM actions")
    output = box.add(
        safe("One"), safe("Two", depends_on=[1]), env={"SIRI_DRY_RUN": "1"}
    )
    assert "[DRY RUN] One\n[DRY RUN] Two\nDRY RUN: nothing" in output
    assert "[DRY RUN] Send real" in box.run("confirm", "1", SIRI_DRY_RUN="1")
    assert box.siri() == [] and box.sql("SELECT * FROM actions") == before

    # .env sets the default, and the environment still wins.
    (box.data / ".env").write_text("SIRI_DRY_RUN=1\n")
    del box.env["SIRI_DRY_RUN"]
    box.run("confirm", "1")
    assert box.siri() == []
    box.run("confirm", "1", SIRI_DRY_RUN="0")
    assert box.siri() == ["Send real"]


def test_simultaneous_callers_share_siri(box):
    box.env["SIRI_SETTLE_SECONDS"] = "0.3"
    plans = [json.dumps({"actions": [safe(f"Item {n}")]}) for n in range(5)]
    callers = [
        subprocess.Popen(
            [str(QUEUE), "add", plan], env=box.env, stdout=subprocess.DEVNULL
        )
        for plan in plans
    ]
    assert [caller.wait(timeout=60) for caller in callers] == [0] * 5
    assert sorted(box.siri()) == [f"Item {n}" for n in range(5)]


def test_prompt_examples(box):
    """Run the exact example from each prompt through both common shells."""
    for name, amount in (("commands", ""), ("agents", " $50")):
        prompt = (ROOT / ".opencode" / name / "siri.md").read_text()
        example = re.search(
            r"^siri-relay-queue add - <<'PLAN'\n.*?^PLAN$", prompt, re.M | re.S
        )

        for shell in ("bash", "zsh"):
            subprocess.run(
                [shell, "-c", f"{QUEUE.parent}/{example.group()}"],
                env=box.env,
                stdout=subprocess.DEVNULL,
                check=True,
            )
            reminder = "Create a reminder tomorrow at 9 AM called Don't forget to pay Sam"
            assert box.siri() == [reminder + amount]
            waiting = box.sql(
                "SELECT id, message FROM actions WHERE state = 'waiting'"
            )
            assert [row[1] for row in waiting] == ["I'll pay you tomorrow"]
            box.run("cancel", str(waiting[0][0]))


def main():
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            with tempfile.TemporaryDirectory() as temp:
                try:
                    test(Sandbox(temp))
                except AssertionError as error:
                    raise SystemExit(f"{name}: {error or 'assertion failed'}") from error


if __name__ == "__main__":
    main()
