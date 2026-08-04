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
  pass "macOS detected"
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
  pass "OpenCode host found"
else
  fail "OpenCode is required"
fi

if command -v python3 >/dev/null 2>&1; then
  pass "python3 found for the experimental iOS bridge"
else
  warn "python3 missing; experimental iOS bridge will not work"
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

if command -v siri-relay >/dev/null 2>&1; then
  pass "Installed Siri executor is available through PATH"
elif [[ -x "$BIN_HOME/siri-relay" ]]; then
  warn "$BIN_HOME contains the executor but is not currently in PATH"
else
  warn "Packaged Siri executor has not been installed yet"
fi

if [[ -f "$OPENCODE_HOME/agents/siri.md" ]]; then
  pass "An installed Siri agent currently exists"
else
  warn "No installed Siri agent found"
fi

if [[ -f "$OPENCODE_HOME/commands/siri.md" ]]; then
  pass "An installed /siri command currently exists"
else
  warn "No installed /siri command found"
fi

if [[ -f "$DATA_HOME/.env" ]]; then
  pass "Runtime configuration exists"
else
  warn "Runtime configuration will be created during installation"
fi

warn "Type to Siri must be enabled in macOS System Settings"
warn "Your terminal must have Accessibility permission"

echo

if (( FAILURES == 0 )); then
  echo "Required repository checks passed."
  exit 0
fi

echo "$FAILURES required check(s) failed."
exit 1
