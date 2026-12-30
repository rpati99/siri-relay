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
  ".opencode/commands/siri-retry.md"
  ".opencode/commands/siri-queue.md"
  "scripts/install.sh"
  "scripts/uninstall.sh"
  "scripts/doctor.sh"
  "scripts/siri-relay-ask"
  "scripts/siri-relay"
  "scripts/siri-relay-queue"
  "scripts/siri-relay-mcp"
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

for file in .opencode/commands/siri.md .opencode/agents/siri.md; do
  grep -Fxq "siri-relay-queue add - <<'PLAN'" "$file" ||
    fail "$file does not submit the plan through a quoted heredoc"
done

if grep -RInE 'siri-relay[a-z-]*( [a-z-]+)? "' .opencode/agents .opencode/commands; then
  fail "A prompt double-quotes text, which lets the shell expand it"
fi

allowed_commands="$(grep -E '^ +".*": allow$' .opencode/agents/siri.md | sort)"

[[ "$allowed_commands" == '    "siri-relay-maps *": allow
    "siri-relay-queue add *": allow
    "siri-relay-queue run *": allow' ]] ||
  fail "Siri agent permissions changed: $allowed_commands"

# The first rule blocks other tools, including subagents, which would otherwise
# have unrestricted shell access. The second blocks other shell commands.
grep -A3 '^permission:$' .opencode/agents/siri.md | tr '\n' '|' |
  grep -Fxq 'permission:|  "*": deny|  bash:|    "*": deny|' ||
  fail "Siri agent can still use other tools or shell commands"

if grep -RInE '\$[0-9]' .opencode/commands; then
  fail "OpenCode would replace a dollar amount in a command as an argument"
fi

if grep -RInF 'siri-relay-ask' .opencode/agents .opencode/commands; then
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

python3 -m py_compile tests/test_queue.py tests/test_mcp.py tests/test_evals.py evals/run.py

# The Siri script is embedded in zsh, so check it separately without running it.
sed -n "/<<'JXA'\$/,/^JXA\$/p" scripts/siri-relay-ask | sed '1d;$d' > "$TEMP_ROOT/siri.js"
[[ -s "$TEMP_ROOT/siri.js" ]] || fail "Siri script was not found"
osacompile -l JavaScript -o "$TEMP_ROOT/siri.scpt" "$TEMP_ROOT/siri.js" ||
  fail "Siri script does not compile"
pass "Script syntax is valid"

if grep -RInE \
  '/Users/|rdprajapati|icloud\.com|~/bin/|\$HOME/bin/|\.local/share/siri-agent|Bearer [A-Za-z0-9._-]{10,}' \
  .opencode scripts config extras evals \
  --exclude-dir='__pycache__' --exclude-dir='results'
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

printf '#!/bin/sh\necho 1\n' > "$MOCK_BIN/defaults"

chmod +x "$MOCK_BIN/pbcopy" "$MOCK_BIN/osascript" "$MOCK_BIN/defaults"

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
else
  [[ $? == 75 ]] || fail "Executor did not report a busy UI with exit code 75"
fi

pass "Mocked native execution, failure cleanup, and lock timeout work"

python3 tests/test_evals.py || fail "Eval checks failed"
pass "Evals score plans correctly and cannot reach Siri"

python3 tests/test_queue.py || fail "Action queue checks failed"
pass "Queue ordering, confirmation, dead queue, and prompt examples work"

python3 tests/test_mcp.py || fail "MCP server checks failed"
pass "MCP server works without a model and leaves approval to the user"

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

[[ ! -f "$TEST_HOME/.local/bin/siri-relay-queue" ]] ||
  fail "Packaged helper remained after uninstall"

pass "OpenCode-only install, dry-run, uninstall, and restoration work"

REINSTALL_HOME="$TEMP_ROOT/reinstall-home"
REINSTALL_DATA="$REINSTALL_HOME/.local/share/siri-relay"
REINSTALL_AGENT="$REINSTALL_HOME/.config/opencode/agents/siri.md"
RETIRED_FILE="$REINSTALL_HOME/.local/bin/siri-relay-retired"

run_reinstall_script() {
  HOME="$REINSTALL_HOME" \
  XDG_CONFIG_HOME="$REINSTALL_HOME/.config" \
  XDG_DATA_HOME="$REINSTALL_HOME/.local/share" \
  "./scripts/$1" >/dev/null
}

mkdir -p "$(dirname "$REINSTALL_AGENT")"
printf 'original agent\n' > "$REINSTALL_AGENT"

run_reinstall_script install.sh

# Simulate a user edit and a file that a later release no longer packages.
printf 'edited after install\n' > "$REINSTALL_AGENT"
printf 'retired\n' > "$RETIRED_FILE"
printf '%s\n' "$RETIRED_FILE" >> "$REINSTALL_DATA/install-manifest.txt"

# Backup names have one-second resolution.
sleep 1.1
run_reinstall_script install.sh

cmp -s .opencode/agents/siri.md "$REINSTALL_AGENT" ||
  fail "Reinstall did not update the installed agent"

grep -Rqx 'edited after install' "$REINSTALL_DATA/backups" ||
  fail "Reinstall discarded an edited installed file"

run_reinstall_script uninstall.sh

[[ "$(cat "$REINSTALL_AGENT")" == "original agent" ]] ||
  fail "Uninstall after a reinstall did not restore the original agent"

leftovers=(
  "$REINSTALL_HOME"/.local/bin/siri-relay*
  "$REINSTALL_HOME"/.config/opencode/commands/siri*.md
)

(( ${#leftovers[@]} == 0 )) ||
  fail "Uninstall after a reinstall left files behind: ${leftovers[*]}"

# A fresh install after uninstalling must back up the current files again.
printf 'newer original agent\n' > "$REINSTALL_AGENT"
sleep 1.1
run_reinstall_script install.sh
run_reinstall_script uninstall.sh

[[ "$(cat "$REINSTALL_AGENT")" == "newer original agent" ]] ||
  fail "A fresh install reused the backup from an uninstalled release"

pass "Reinstalling preserves the original files and user edits"

# Someone who does not use OpenCode gets the MCP server and nothing else.
MCP_HOME="$TEMP_ROOT/mcp-home"
mkdir -p "$MCP_HOME"

mcp_install_output="$(
  env -u XDG_CONFIG_HOME -u XDG_DATA_HOME \
    HOME="$MCP_HOME" PATH=/usr/bin:/bin:/usr/sbin:/sbin ./scripts/install.sh
)"

[[ ! -e "$MCP_HOME/.config" ]] ||
  fail "Installer created OpenCode files for someone who does not use it"

[[ -x "$MCP_HOME/.local/bin/siri-relay-mcp" ]] ||
  fail "Installer did not install the MCP server"

[[ "$mcp_install_output" == *"claude mcp add"*"$MCP_HOME/.local/bin/siri-relay-mcp"* ]] ||
  fail "Installer did not explain how to connect an agent"

env -u XDG_CONFIG_HOME -u XDG_DATA_HOME \
  HOME="$MCP_HOME" PATH=/usr/bin:/bin:/usr/sbin:/sbin ./scripts/uninstall.sh >/dev/null

for host in claude codex opencode; do
  grep -Fq "$host mcp add" README.md && [[ "$mcp_install_output" == *"$host mcp add"* ]] ||
    fail "Setup command for $host is missing from the README or installer"
done

[[ ! -e "$MCP_HOME/.local/bin/siri-relay-mcp" ]] ||
  fail "MCP server remained after uninstall"

pass "Install works without OpenCode"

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
