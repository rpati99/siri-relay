# Siri Relay

A reasoning and execution layer that adds native Siri workflows to OpenCode.

OpenCode handles intent resolution, calculations, dependency planning,
routing, and serialized execution. Siri remains the native execution layer on
the Apple device.

## Status

- macOS workflow: supported
- OpenCode adapter: supported
- iPhone Shortcut bridge: experimental
- Verification helpers: optional

## How it works

<pre>
User request
    ↓
OpenCode adapter
    ↓
Intent resolution + context + calculations
    ↓
Dependency-ordered atomic actions
    ↓
Executor routing
    ├── Type to Siri through AppleScript
    ├── Apple Maps URL
    ├── Local state helper
    └── Experimental iPhone bridge
    ↓
Native Apple apps
</pre>

A compound request is not sent to Siri as one overloaded prompt.

For example:

    create Calendar event
        ↓
    obtain transit duration
        ↓
    calculate departure time
        ↓
    calculate reminder time
        ↓
    create Reminder

OpenCode carries request context and dependencies between steps. Siri receives
one precise native action at a time.

## Requirements

- macOS
- OpenCode
- Siri enabled
- Type to Siri enabled
- Accessibility permission for the terminal application
- Python 3 for the experimental iPhone bridge

## Installation

Clone the repository:

    git clone https://github.com/YOUR_USERNAME/siri-relay.git
    cd siri-relay

Run the diagnostic check:

    ./scripts/doctor.sh

Install the OpenCode commands, agent, and executables:

    ./scripts/install.sh

Add the executable directory to your shell path:

    echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
    source ~/.zshrc

Run the diagnostic check again:

    ./scripts/doctor.sh

Restart OpenCode so it discovers the installed commands and agent.

## Usage

    /siri create a reminder tomorrow at 9 AM called Review launch plan

You can also provide a compound workflow:

    /siri create a calendar event tomorrow at 2 PM, calculate when I should leave based on transit time, and remind me 15 minutes before departure

## Safe testing

Dry-run mode prints the final Siri instruction without opening Siri:

    SIRI_DRY_RUN=1 siri-relay "Create a reminder tomorrow at 9 AM called Package Test"

Expected output:

    [DRY RUN] Create a reminder tomorrow at 9 AM called Package Test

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
    ├── context.json
    ├── pending.json
    ├── actions.jsonl
    └── siri-ui.lock

These files are not committed to Git.

## Uninstall

Run:

    ./scripts/uninstall.sh

The uninstaller removes files installed by this project. When installation
replaced existing OpenCode or executable files, the previous versions are
restored from the generated backup.

Runtime configuration and backups are preserved.

## iPhone bridge

The iPhone Shortcut and local Python bridge are experimental.

The bridge requires OpenCode 2 and an `IPHONE_SIRI_TOKEN` environment variable.
Never commit the real token or the local `.env` file.

    export IPHONE_SIRI_TOKEN="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
    python3 ios/bridge/server.py

It listens on `127.0.0.1:5050`, so only this Mac can reach it by default. To
reach it from an iPhone, put a private HTTPS proxy such as Tailscale Serve in
front of it. Setting `IOS_BRIDGE_HOST` to a network address also works, but
sends the token and requests unencrypted. `IOS_BRIDGE_PORT` changes the port.

The bridge runs OpenCode with an agent that has no tools, so a request can only
produce text for Siri.

See the `ios/` directory for the experimental implementation.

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
    ├── siri-relay-ledger
    ├── siri-relay-log
    ├── siri-relay-maps
    └── siri-relay-pending

    config/
    extras/
    ios/
    docs/
    examples/
    tests/

## Known limitations

- Siri does not provide a dependable public completion callback.
- UI automation depends on macOS Accessibility permission.
- Type to Siri timing may require local configuration adjustments.
- The iPhone bridge is experimental.
- Native action availability depends on Siri and the installed Apple apps.

## Disclaimer

This is an independent open-source project. It is not affiliated with,
endorsed by, or sponsored by Apple Inc. or the OpenCode project.
