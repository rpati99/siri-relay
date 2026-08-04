#!/bin/zsh

set -euo pipefail
setopt NULL_GLOB

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
TEMP_ROOT="$(mktemp -d)"

cleanup() {
  rm -rf "$TEMP_ROOT"
}

trap cleanup EXIT INT TERM

pass() {
  printf '✓ %s\n' "$1"
}

fail() {
  printf '✗ %s\n' "$1" >&2
  exit 1
}

cd "$ROOT"

echo "Siri Relay package tests"
echo

required_files=(
  ".opencode/agents/siri.md"
  ".opencode/commands/siri.md"
  ".opencode/commands/siri-confirm.md"
  ".opencode/commands/siri-cancel.md"
  "scripts/install.sh"
  "scripts/uninstall.sh"
  "scripts/doctor.sh"
  "scripts/siri-relay-ask"
  "scripts/siri-relay"
  "config/env.example"
  "README.md"
  "LICENSE"
)

for file in "${required_files[@]}"; do
  [[ -f "$file" ]] || fail "Missing required file: $file"
done

pass "Required files exist"

grep -Fq 'from <start time> to <computed end time>' \
  .opencode/commands/siri.md ||
  fail "OpenCode command does not require explicit Calendar end times"

grep -Fq 'Ignore it silently' .opencode/commands/siri.md ||
  fail "OpenCode command does not silently ignore UI echoes"

grep -Fq 'do not count or report it as a skipped duplicate' \
  .opencode/commands/siri.md ||
  fail "OpenCode command can still misreport an echoed action as skipped"

grep -Fq 'Freeze that original action list before the first tool call' \
  .opencode/commands/siri.md ||
  fail "OpenCode command does not freeze compound-request context"

grep -Fq 'Execute the frozen actions sequentially' \
  .opencode/commands/siri.md ||
  fail "OpenCode command does not serialize compound-request actions"

grep -Fq 'siri-relay "<fully resolved Siri instruction>"' \
  .opencode/commands/siri.md ||
  fail "OpenCode command does not use the packaged executor"

grep -Fq '"*": deny' \
  .opencode/agents/siri.md ||
  fail "Siri agent can still request permission for unrelated shell commands"

grep -Fq '"siri-relay *": allow' \
  .opencode/agents/siri.md ||
  fail "Siri executor is not explicitly allowed"

if grep -RInF 'siri-relay-ask "<fully resolved Siri instruction>"' \
  .opencode
then
  fail "The OpenCode adapter invokes the low-level executor directly"
fi

[[ ! -f .claude/commands/siri.md && \
   ! -f .agents/skills/siri/SKILL.md ]] ||
  fail "Unsupported Claude Code or Codex adapters are still packaged"

if grep -InE 'CLAUDE_HOME|AGENTS_HOME|\.claude|\.agents' \
  scripts/install.sh scripts/doctor.sh
then
  fail "Installer or doctor still configures an unsupported AI host"
fi

pass "OpenCode compound execution and permission regressions are guarded"

for file in scripts/* extras/verification/*; do
  [[ -f "$file" ]] || continue

  shebang="$(head -n 1 "$file")"

  case "$shebang" in
    *python*)
      python3 -m py_compile "$file"
      ;;
    *zsh*|*bash*|*"/sh")
      zsh -n "$file"
      ;;
  esac
done

python3 -m py_compile ios/bridge/server.py
pass "Script syntax is valid"

if grep -RInE \
  '/Users/|rdprajapati|icloud\.com|~/bin/|\$HOME/bin/|\.local/share/siri-agent|Bearer [A-Za-z0-9._-]{10,}' \
  .opencode scripts ios config extras \
  --exclude-dir='__pycache__'
then
  fail "Personal data, old paths, or possible secrets were found"
fi

pass "Portability and secret scan passed"

dry_run_output="$(
  SIRI_DRY_RUN=1 \
  ./scripts/siri-relay \
  "Create a reminder tomorrow at 9 AM called Package Test"
)"

[[ "$dry_run_output" == \
  "[DRY RUN] Create a reminder tomorrow at 9 AM called Package Test" ]] ||
  fail "Repository dry-run failed"

pass "Repository dry-run works"

if ./scripts/siri-relay-ask >/dev/null 2>&1; then
  fail "Executor accepted an empty instruction"
fi

ENV_STATE_HOME="$TEMP_ROOT/env-state"
mkdir -p "$ENV_STATE_HOME/siri-relay/siri-ui.lock"
printf 'SIRI_DRY_RUN=1\n' > "$ENV_STATE_HOME/siri-relay/.env"

env_default_output="$(
  XDG_DATA_HOME="$ENV_STATE_HOME" \
  ./scripts/siri-relay-ask "Loaded from configuration"
)"

[[ "$env_default_output" == "[DRY RUN] Loaded from configuration" ]] ||
  fail "Executor did not load .env defaults"

printf 'SIRI_DRY_RUN=0\n' > "$ENV_STATE_HOME/siri-relay/.env"

env_override_output="$(
  XDG_DATA_HOME="$ENV_STATE_HOME" \
  SIRI_DRY_RUN=1 \
  ./scripts/siri-relay-ask "Explicit environment wins"
)"

[[ "$env_override_output" == "[DRY RUN] Explicit environment wins" ]] ||
  fail "Stored configuration overrode the explicit environment"

pass "Executor input, configuration precedence, and dry-run lock bypass work"

MOCK_BIN="$TEMP_ROOT/mock-bin"
MOCK_STATE="$TEMP_ROOT/mock-state"
mkdir -p "$MOCK_BIN" "$MOCK_STATE"

cat > "$MOCK_BIN/pbcopy" <<'MOCK_EOF'
#!/bin/zsh
cat > "$MOCK_CLIPBOARD"
MOCK_EOF

cat > "$MOCK_BIN/osascript" <<'MOCK_EOF'
#!/bin/zsh
cat >/dev/null
[[ "${MOCK_OSASCRIPT_FAIL:-0}" != "1" ]]
MOCK_EOF

chmod +x "$MOCK_BIN/pbcopy" "$MOCK_BIN/osascript"

PATH="$MOCK_BIN:$PATH" \
MOCK_CLIPBOARD="$TEMP_ROOT/clipboard" \
XDG_DATA_HOME="$MOCK_STATE" \
SIRI_DRY_RUN=0 \
SIRI_OPEN_DELAY=0 \
SIRI_PASTE_DELAY=0 \
SIRI_SETTLE_SECONDS=0 \
./scripts/siri-relay-ask "Mock native action"

[[ "$(cat "$TEMP_ROOT/clipboard")" == "Mock native action" ]] ||
  fail "Executor did not send the exact instruction to the clipboard"

[[ ! -d "$MOCK_STATE/siri-relay/siri-ui.lock" ]] ||
  fail "Executor did not release the UI lock after success"

if PATH="$MOCK_BIN:$PATH" \
  MOCK_CLIPBOARD="$TEMP_ROOT/clipboard" \
  MOCK_OSASCRIPT_FAIL=1 \
  XDG_DATA_HOME="$MOCK_STATE" \
  SIRI_DRY_RUN=0 \
  SIRI_OPEN_DELAY=0 \
  SIRI_PASTE_DELAY=0 \
  SIRI_SETTLE_SECONDS=0 \
  ./scripts/siri-relay-ask "Expected mock failure" >/dev/null 2>&1
then
  fail "Executor hid an AppleScript failure"
fi

[[ ! -d "$MOCK_STATE/siri-relay/siri-ui.lock" ]] ||
  fail "Executor did not release the UI lock after failure"

mkdir -p "$MOCK_STATE/siri-relay/siri-ui.lock"

if PATH="$MOCK_BIN:$PATH" \
  MOCK_CLIPBOARD="$TEMP_ROOT/clipboard" \
  XDG_DATA_HOME="$MOCK_STATE" \
  SIRI_DRY_RUN=0 \
  SIRI_LOCK_TIMEOUT_SECONDS=1 \
  ./scripts/siri-relay-ask "Expected lock timeout" >/dev/null 2>&1
then
  fail "Executor ignored an occupied UI lock"
fi

pass "Mocked native execution, failure cleanup, and lock timeout work"

STATE_HOME="$TEMP_ROOT/state"

XDG_DATA_HOME="$STATE_HOME" \
  ./scripts/siri-relay-ledger set \
  '{"destination":"Apple Park","route_mode":"transit"}' \
  >/dev/null

XDG_DATA_HOME="$STATE_HOME" \
  ./scripts/siri-relay-pending set \
  '{"action":"message.send","instruction":"Test message"}' \
  >/dev/null

XDG_DATA_HOME="$STATE_HOME" \
  ./scripts/siri-relay-log \
  "success" \
  "reminder.create" \
  "Create a test reminder" \
  '{"source":"package-test"}' \
  >/dev/null

[[ -f "$STATE_HOME/siri-relay/context.json" ]] ||
  fail "Ledger state was not created"

[[ -f "$STATE_HOME/siri-relay/pending.json" ]] ||
  fail "Pending state was not created"

[[ -f "$STATE_HOME/siri-relay/actions.jsonl" ]] ||
  fail "Action log was not created"

XDG_DATA_HOME="$STATE_HOME" \
  ./scripts/siri-relay-ledger set \
  '{"event":{"title":"Package Test"},"unknown":"ignored"}' \
  >/dev/null

ledger_json="$(
  XDG_DATA_HOME="$STATE_HOME" ./scripts/siri-relay-ledger get
)"

python3 -c '
import json, sys
data = json.load(sys.stdin)
assert data["destination"] == "Apple Park"
assert data["route_mode"] == "transit"
assert data["event"]["title"] == "Package Test"
assert "unknown" not in data
assert data["updated_at"]
' <<< "$ledger_json" || fail "Ledger did not preserve and merge context"

if XDG_DATA_HOME="$STATE_HOME" \
  ./scripts/siri-relay-ledger set 'not-json' >/dev/null 2>&1
then
  fail "Ledger accepted malformed JSON"
fi

pending_json="$(
  XDG_DATA_HOME="$STATE_HOME" ./scripts/siri-relay-pending get
)"

python3 -c '
import json, sys
data = json.load(sys.stdin)
assert data["action"] == "message.send"
assert data["instruction"] == "Test message"
assert data["created_at"]
' <<< "$pending_json" || fail "Pending action did not round-trip"

XDG_DATA_HOME="$STATE_HOME" \
  ./scripts/siri-relay-pending clear >/dev/null

[[ "$(XDG_DATA_HOME="$STATE_HOME" ./scripts/siri-relay-pending get)" == \
  "null" ]] || fail "Pending action did not clear"

python3 -c '
import json, sys
lines = [json.loads(line) for line in open(sys.argv[1])]
assert len(lines) == 1
assert lines[0]["status"] == "success"
assert lines[0]["action"] == "reminder.create"
assert lines[0]["details"] == {"source": "package-test"}
' "$STATE_HOME/siri-relay/actions.jsonl" ||
  fail "Action log entry was malformed"

XDG_DATA_HOME="$STATE_HOME" ./scripts/siri-relay-ledger clear >/dev/null

cleared_ledger="$(
  XDG_DATA_HOME="$STATE_HOME" ./scripts/siri-relay-ledger get
)"

python3 -c '
import json, sys
data = json.load(sys.stdin)
assert data["destination"] is None
assert data["event"] is None
assert data["updated_at"]
' <<< "$cleared_ledger" || fail "Ledger did not clear context"

pass "Runtime context merge, pending lifecycle, logging, and validation work"

TEST_HOME="$TEMP_ROOT/home"

mkdir -p \
  "$TEST_HOME/.config/opencode/agents" \
  "$TEST_HOME/.config/opencode/commands" \
  "$TEST_HOME/.claude/commands" \
  "$TEST_HOME/.agents/skills/siri/agents" \
  "$TEST_HOME/.local/bin"

printf 'original agent\n' \
  > "$TEST_HOME/.config/opencode/agents/siri.md"

printf 'original command\n' \
  > "$TEST_HOME/.config/opencode/commands/siri.md"

printf 'original Claude command\n' \
  > "$TEST_HOME/.claude/commands/siri.md"

printf 'original Codex skill\n' \
  > "$TEST_HOME/.agents/skills/siri/SKILL.md"

printf 'original Codex metadata\n' \
  > "$TEST_HOME/.agents/skills/siri/agents/openai.yaml"

cat > "$TEST_HOME/.local/bin/siri-relay-ask" <<'ORIGINAL_EOF'
#!/bin/zsh
echo original executor
ORIGINAL_EOF

chmod +x "$TEST_HOME/.local/bin/siri-relay-ask"

cat > "$TEST_HOME/.local/bin/siri-relay" <<'ORIGINAL_EOF'
#!/bin/zsh
echo original neutral executor
ORIGINAL_EOF

chmod +x "$TEST_HOME/.local/bin/siri-relay"

HOME="$TEST_HOME" \
XDG_CONFIG_HOME="$TEST_HOME/.config" \
XDG_DATA_HOME="$TEST_HOME/.local/share" \
./scripts/install.sh \
>/dev/null

[[ -f "$TEST_HOME/.config/opencode/agents/siri.md" ]] ||
  fail "Installer did not install the agent"

[[ -f "$TEST_HOME/.config/opencode/commands/siri-confirm.md" ]] ||
  fail "Installer did not install all OpenCode commands"

[[ "$(cat "$TEST_HOME/.claude/commands/siri.md")" == \
  "original Claude command" ]] ||
  fail "Installer modified an unsupported Claude Code configuration"

[[ "$(cat "$TEST_HOME/.agents/skills/siri/SKILL.md")" == \
  "original Codex skill" ]] ||
  fail "Installer modified an unsupported Codex configuration"

[[ -x "$TEST_HOME/.local/bin/siri-relay-ask" ]] ||
  fail "Installer did not install the executor"

if grep -Eq '/\.claude/|/\.agents/' \
  "$TEST_HOME/.local/share/siri-relay/install-manifest.txt"
then
  fail "OpenCode-only manifest contains an unsupported host"
fi

installed_dry_run="$(
  HOME="$TEST_HOME" \
  XDG_CONFIG_HOME="$TEST_HOME/.config" \
  XDG_DATA_HOME="$TEST_HOME/.local/share" \
  PATH="$TEST_HOME/.local/bin:$PATH" \
  SIRI_DRY_RUN=1 \
  siri-relay \
  "Create a reminder tomorrow at 9 AM called Installed Test"
)"

[[ "$installed_dry_run" == \
  "[DRY RUN] Create a reminder tomorrow at 9 AM called Installed Test" ]] ||
  fail "Installed executor dry-run failed"

HOME="$TEST_HOME" \
XDG_CONFIG_HOME="$TEST_HOME/.config" \
XDG_DATA_HOME="$TEST_HOME/.local/share" \
./scripts/uninstall.sh \
>/dev/null

[[ "$(cat "$TEST_HOME/.config/opencode/agents/siri.md")" == \
  "original agent" ]] ||
  fail "Original agent was not restored"

[[ "$(cat "$TEST_HOME/.config/opencode/commands/siri.md")" == \
  "original command" ]] ||
  fail "Original command was not restored"

[[ "$(cat "$TEST_HOME/.claude/commands/siri.md")" == \
  "original Claude command" ]] ||
  fail "Uninstaller modified an unsupported Claude Code configuration"

[[ "$(cat "$TEST_HOME/.agents/skills/siri/SKILL.md")" == \
  "original Codex skill" ]] ||
  fail "Uninstaller modified an unsupported Codex configuration"

[[ "$(cat "$TEST_HOME/.agents/skills/siri/agents/openai.yaml")" == \
  "original Codex metadata" ]] ||
  fail "Uninstaller modified unsupported Codex metadata"

[[ "$("$TEST_HOME/.local/bin/siri-relay-ask")" == \
  "original executor" ]] ||
  fail "Original executor was not restored"

[[ "$("$TEST_HOME/.local/bin/siri-relay")" == \
  "original neutral executor" ]] ||
  fail "Original neutral executor was not restored"

[[ ! -f "$TEST_HOME/.config/opencode/commands/siri-confirm.md" ]] ||
  fail "Packaged confirmation command remained after uninstall"

[[ ! -f "$TEST_HOME/.local/bin/siri-relay-ledger" ]] ||
  fail "Packaged helper remained after uninstall"

pass "OpenCode-only install, dry-run, uninstall, and restoration work"

LEGACY_HOME="$TEMP_ROOT/legacy-home"
LEGACY_DATA="$LEGACY_HOME/.local/share/siri-relay"
LEGACY_BACKUP="$LEGACY_DATA/backups/legacy"

mkdir -p \
  "$LEGACY_HOME/.claude/commands" \
  "$LEGACY_HOME/.agents/skills/siri" \
  "$LEGACY_BACKUP/claude/commands" \
  "$LEGACY_BACKUP/agents/skills/siri"

printf 'installed legacy Claude command\n' \
  > "$LEGACY_HOME/.claude/commands/siri.md"
printf 'installed legacy Codex skill\n' \
  > "$LEGACY_HOME/.agents/skills/siri/SKILL.md"
printf 'pre-install Claude command\n' \
  > "$LEGACY_BACKUP/claude/commands/siri.md"
printf 'pre-install Codex skill\n' \
  > "$LEGACY_BACKUP/agents/skills/siri/SKILL.md"
printf '%s\n' \
  "$LEGACY_HOME/.claude/commands/siri.md" \
  "$LEGACY_HOME/.agents/skills/siri/SKILL.md" \
  > "$LEGACY_DATA/install-manifest.txt"
printf '%s\n' "$LEGACY_BACKUP" > "$LEGACY_DATA/last-backup"

HOME="$LEGACY_HOME" \
XDG_CONFIG_HOME="$LEGACY_HOME/.config" \
XDG_DATA_HOME="$LEGACY_HOME/.local/share" \
./scripts/uninstall.sh >/dev/null

[[ "$(cat "$LEGACY_HOME/.claude/commands/siri.md")" == \
  "pre-install Claude command" ]] ||
  fail "Legacy uninstall did not restore a replaced Claude Code file"

[[ "$(cat "$LEGACY_HOME/.agents/skills/siri/SKILL.md")" == \
  "pre-install Codex skill" ]] ||
  fail "Legacy uninstall did not restore a replaced Codex file"

pass "Legacy multi-host installations remain safely uninstallable"

git diff --check
pass "Git whitespace check passed"

echo
echo "All package tests passed."
