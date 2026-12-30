#!/bin/zsh

set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

OPENCODE_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
BIN_HOME="$HOME/.local/bin"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay"

FAILURES=0

pass() {
  printf '✓ %s\n' "$1"
}

warn() {
  printf '⚠ %s\n' "$1"
}

fail() {
  printf '✗ %s\n' "$1"
  FAILURES=$((FAILURES + 1))
}

echo "Siri Relay Doctor"
echo

if [[ "$(uname -s)" == "Darwin" ]]; then
  macos_version="$(sw_vers -productVersion)"

  if (( ${macos_version%%.*} >= 27 )); then
    pass "macOS $macos_version"
  else
    warn "macOS $macos_version is untested; Siri Relay needs Cmd+Space to open Siri"
  fi
else
  fail "macOS is required"
fi

for command in osascript pbcopy; do
  if command -v "$command" >/dev/null 2>&1; then
    pass "$command found"
  else
    fail "$command not found"
  fi
done

if command -v opencode >/dev/null 2>&1; then
  pass "OpenCode found; /siri commands are available for it"
fi

if command -v python3 >/dev/null 2>&1; then
  pass "python3 found"
else
  fail "python3 is required for the action queue"
fi

if [[ -f "$ROOT/.opencode/agents/siri.md" ]]; then
  pass "Repository Siri agent found"
else
  fail "Repository Siri agent missing"
fi

if [[ -f "$ROOT/.opencode/commands/siri.md" ]]; then
  pass "Repository /siri command found"
else
  fail "Repository /siri command missing"
fi

if [[ -x "$ROOT/scripts/siri-relay-ask" ]]; then
  pass "Repository Siri executor is executable"
else
  fail "Repository Siri executor is missing or not executable"
fi

if [[ -x "$ROOT/scripts/siri-relay-queue" ]]; then
  pass "Repository action queue is executable"
else
  fail "Repository action queue is missing or not executable"
fi

if [[ -x "$ROOT/scripts/siri-relay-mcp" ]]; then
  pass "Repository MCP server is executable"
else
  fail "Repository MCP server is missing or not executable"
fi

if [[ -x "$BIN_HOME/siri-relay-mcp" ]]; then
  pass "MCP server is installed: $BIN_HOME/siri-relay-mcp"
else
  warn "MCP server has not been installed yet"
fi

if command -v siri-relay >/dev/null 2>&1; then
  pass "Installed Siri executor is available through PATH"
elif [[ -x "$BIN_HOME/siri-relay" ]]; then
  warn "$BIN_HOME contains the executor but is not currently in PATH"
else
  warn "Packaged Siri executor has not been installed yet"
fi

if command -v opencode >/dev/null 2>&1; then
  if [[ -f "$OPENCODE_HOME/agents/siri.md" && \
        -f "$OPENCODE_HOME/commands/siri.md" ]]; then
    pass "OpenCode /siri command and agent are installed"
  else
    warn "OpenCode /siri command and agent are not installed"
  fi
fi

if [[ -f "$DATA_HOME/.env" ]]; then
  pass "Runtime configuration exists"
else
  warn "Runtime configuration will be created during installation"
fi

if [[ "$(defaults read com.apple.assistant.support 'Assistant Enabled' 2>/dev/null)" == "1" ]]; then
  pass "Siri is turned on"
else
  fail "Siri is turned off; turn it on in System Settings > Siri"
fi

accessibility="$(osascript -l JavaScript -e \
  'ObjC.import("ApplicationServices"); $.AXIsProcessTrusted()' 2>/dev/null)"

if [[ "$accessibility" == "true" ]]; then
  pass "This app has Accessibility permission"
else
  fail "This app needs Accessibility permission in System Settings > Privacy & Security"
fi

warn "Run this from the app that runs your agent; each app needs its own permission"
warn "Press Cmd+Space to check that it opens Siri, not Spotlight"

echo

if (( FAILURES == 0 )); then
  echo "Required repository checks passed."
  exit 0
fi

echo "$FAILURES required check(s) failed."
exit 1
