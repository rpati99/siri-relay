# Siri Relay

Let your coding agent use Siri: calendar events, reminders, notes, timers,
messages, and apps on your Mac.

Siri Relay plugs into Claude Code, Codex, or OpenCode. It has no model of its own,
and needs no API key or model settings. Your agent plans, a local queue runs one action at a time, and
Siri carries it out.

## Quick start

    git clone https://github.com/rpati99/siri-relay.git
    cd siri-relay
    ./scripts/install.sh

Then connect your agent:

| Agent | Command |
| --- | --- |
| Claude Code | `claude mcp add --scope user siri-relay -- ~/.local/bin/siri-relay-mcp` |
| Codex | `codex mcp add siri-relay -- ~/.local/bin/siri-relay-mcp` |
| OpenCode | `opencode mcp add --global siri-relay -- ~/.local/bin/siri-relay-mcp` |

Restart the agent and ask in plain words:

    Add lunch with Sam on Friday at 1 PM, and remind me an hour before.

## Status

- macOS 27 with Siri AI turned on: supported
- Siri Classic: not supported, because Cmd+Space opens Spotlight
- Earlier macOS versions: untested
- Claude Code, Codex, and OpenCode: supported through MCP
- OpenCode `/siri` commands: supported
- Other agents: not supported
- Verification helpers: optional

## How it works

<pre>
Your request
    ↓
Your coding agent and its model: plans exact, atomic actions
    ↓  MCP
Siri Relay queue: order, approval, duplicates, dead queue
    ↓  one action at a time
Type to Siri
    ↓
Native Apple apps
</pre>

A compound request is not sent to Siri as one overloaded prompt.

For example, "add a review tomorrow at 2 PM for 40 minutes, remind me 15 minutes
before, then text Sam" becomes:

    1. calendar event from 2:00 PM to 2:40 PM    runs immediately
    2. reminder at 1:45 PM                       runs immediately
    3. message to Sam                            waits for your approval

Siri does not return results, so an action cannot use another one's output. Live
travel times, for example, are not available.

## Requirements

- macOS 27 with Siri AI turned on
- Python 3
- Claude Code, Codex, or OpenCode 2
- Cmd+Space opening Siri rather than Spotlight
- Accessibility permission for the app that runs your agent, such as your terminal

Check your setup with `./scripts/doctor.sh`.

While an action runs, Siri Relay uses the keyboard for a few seconds and replaces
your clipboard. It types only while Siri's window is open; if Siri does not open,
the action fails and nothing is typed. If Siri is turned off or Spotlight opens
instead, the whole plan stops and you can retry it later.

## Which model should I use?

Whichever your agent uses. Date arithmetic and splitting requests depend on it, so
very small local models make more mistakes. The queue catches some of them, such as
an event duration without an end time or a weekday that does not match its date, but
not a wrong time or name.

## Approval

Creating or changing events, reminders, and notes, opening things, timers, and
similar safe actions run immediately. So do volume, brightness, and light or dark
mode, but no other setting. Everything else waits, including sending,
deleting, buying, posting, and security or privacy changes.

For a waiting action, your agent opens a macOS dialog with the exact text. Only
your click sends it; replying "yes" to the agent does not.

The dialog guards against mistakes, not against a hostile agent. The model labels
each action, so a mislabelled one could run, and an agent with unrestricted shell
access can control your Mac without Siri Relay. Keep your agent's own permission
prompts on.

You can also manage the queue in a terminal:

    siri-relay-queue list
    siri-relay-queue confirm 12
    siri-relay-queue retry 12
    siri-relay-queue cancel 12

Actions that could not be sent go to a dead queue instead of being lost:

| Reason | What happened | Retrying |
| --- | --- | --- |
| failed | Siri automation reported an error | Runs it again |
| unknown | Interrupted, so it may have happened | Asks for confirmation |
| blocked | An action it depends on was not sent | Retry that action instead |
| expired | Not sent within 24 hours | Asks for confirmation |

Retrying a risky action, or one older than an hour, always asks again. If an
unknown action did happen, record that with `siri-relay-queue mark-sent 12`.

## OpenCode commands

If you use OpenCode, the installer also adds a dedicated agent that can do nothing
except plan Siri actions, with these commands:

    /siri create a reminder tomorrow at 9 AM called Review launch plan
    /siri-queue            show what is queued, waiting, failed, and sent
    /siri-confirm 12       send a waiting action
    /siri-retry 12         try a failed action again
    /siri-cancel 12        discard an action that was not sent

It uses your default OpenCode model. To choose another one just for Siri, add a
line such as `model: provider/model-name` below `mode: primary` in
`.opencode/agents/siri.md`, then run the installer again. Restart OpenCode after
installing.

## Safe testing

Dry-run mode prints the final Siri instruction without opening Siri:

    SIRI_DRY_RUN=1 siri-relay "Create a reminder tomorrow at 9 AM called Package Test"

Expected output:

    [DRY RUN] Create a reminder tomorrow at 9 AM called Package Test

With `SIRI_DRY_RUN=1` in the runtime configuration, your agent sees what a whole
plan would do, and nothing is sent or saved.

## Configuration

Runtime configuration is stored at:

    ~/.local/share/siri-relay/.env

Available settings include:

    SIRI_DRY_RUN=0
    SIRI_OPEN_DELAY=1.2
    SIRI_PASTE_DELAY=0.4
    SIRI_SETTLE_SECONDS=8
    SIRI_LOCK_TIMEOUT_SECONDS=60

Explicit environment variables take priority over values stored in `.env`.

## Why execution is serialized

Type to Siri is a shared UI surface. Sending multiple actions simultaneously
can cause overlapping input or duplicate submissions.

The executor therefore uses a local UI lock and releases it only after the
configured Siri settle period.

## Runtime state

Local state is stored outside the repository:

    ~/.local/share/siri-relay/
    ├── queue.db
    ├── queue-runner.lock
    └── siri-ui.lock

These files are not committed to Git. `queue.db` contains the text of your
actions and messages. Only your user account can read it, and finished actions
are deleted after 30 days.

## Uninstall

Run:

    ./scripts/uninstall.sh

The uninstaller removes files installed by this project. When installation
replaced existing OpenCode or executable files, the previous versions are
restored from the generated backup.

Runtime configuration and backups are preserved.

## Evals

50 requests measure how well an agent and its model plan Siri actions, without
touching Siri. Each model ran them twice:

| | Correct plans | Typical time | Cost of 50 |
| --- | --- | --- | --- |
| Claude Haiku 5.5 in Claude Code | 49 and 49 of 50 | 3 s | $0.05 |
| Qwen 3.5 9B (Q4), local, in OpenCode | 36 and 36 of 50 | 20 to 23 s | free |

The first run found a safety gap: Qwen labelled "Turn on Do Not Disturb" as a simple
adjustment, so it ran without approval. In the second run it made the same mistake,
and the queue held the action. See [evals/README.md](evals/README.md) for details.

## Security

Before publishing changes, scan for secrets and personal paths:

    grep -RIlE       '192\.168\.|icloud\.com|Bearer [A-Za-z0-9._-]{10,}|API[_-]?KEY|PASSWORD'       .       --exclude-dir=.git

Use dry-run mode before testing unfamiliar generated instructions.

## Project layout

    .opencode/
    ├── agents/
    └── commands/

    scripts/
    ├── install.sh
    ├── uninstall.sh
    ├── doctor.sh
    ├── siri-relay
    ├── siri-relay-ask
    ├── siri-relay-maps
    ├── siri-relay-mcp
    └── siri-relay-queue

    config/
    evals/
    extras/
    tests/

## Known limitations

- Siri does not provide a dependable public completion callback.
- UI automation depends on macOS Accessibility permission.
- Type to Siri timing may require local configuration adjustments.
- Native action availability depends on Siri and the installed Apple apps.

## Disclaimer

This is an independent open-source project. It is not affiliated with,
endorsed by, or sponsored by Apple Inc. or the OpenCode project.
