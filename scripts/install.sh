#!/bin/zsh

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

OPENCODE_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
BIN_HOME="$HOME/.local/bin"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay"

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_HOME="$DATA_HOME/backups/$TIMESTAMP"
REPLACED_HOME="$DATA_HOME/backups/$TIMESTAMP-replaced"
MANIFEST="$DATA_HOME/install-manifest.txt"
LAST_BACKUP_FILE="$DATA_HOME/last-backup"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "Siri Relay currently supports macOS only."
  exit 1
fi

required_files=(
  "$ROOT/.opencode/agents/siri.md"
  "$ROOT/.opencode/commands/siri.md"
  "$ROOT/scripts/siri-relay-ask"
  "$ROOT/scripts/siri-relay"
  "$ROOT/scripts/siri-relay-queue"
  "$ROOT/scripts/siri-relay-mcp"
)

for file in "${required_files[@]}"; do
  if [[ ! -f "$file" ]]; then
    echo "Missing required file: $file"
    exit 1
  fi
done

# A manifest means Siri Relay is already installed. Keep using the backup from
# the first install, because it holds the files that uninstall must restore.
if [[ -f "$MANIFEST" && -f "$LAST_BACKUP_FILE" ]]; then
  previous_backup="$(cat "$LAST_BACKUP_FILE")"

  if [[ -n "$previous_backup" && -d "$previous_backup" ]]; then
    BACKUP_HOME="$previous_backup"
  fi
fi

# The /siri command is an extra for OpenCode. Claude Code and Codex use MCP only.
INSTALL_OPENCODE=0

if [[ -d "$OPENCODE_HOME" ]] || command -v opencode >/dev/null 2>&1; then
  INSTALL_OPENCODE=1
fi

mkdir -p "$BIN_HOME" "$DATA_HOME" "$BACKUP_HOME"

backup_file() {
  local existing="$1"
  local relative="$2"
  local source="$3"
  local target="$BACKUP_HOME/$relative"

  [[ -f "$existing" ]] || return 0

  # Files from an earlier install are not originals. Save changed copies
  # separately so uninstall never restores them.
  if [[ -f "$MANIFEST" ]] && grep -Fxq -- "$existing" "$MANIFEST"; then
    if cmp -s "$existing" "$source"; then
      return 0
    fi

    target="$REPLACED_HOME/$relative"
  fi

  mkdir -p "$(dirname "$target")"
  cp "$existing" "$target"
  echo "Backed up: $existing"
}

destinations=()

if (( INSTALL_OPENCODE )); then
  mkdir -p "$OPENCODE_HOME/agents" "$OPENCODE_HOME/commands"

  for prompt in "$ROOT"/.opencode/agents/siri.md "$ROOT"/.opencode/commands/*.md; do
    relative="${prompt#$ROOT/.opencode/}"

    backup_file "$OPENCODE_HOME/$relative" "opencode/$relative" "$prompt"
    destinations+=("$OPENCODE_HOME/$relative")
  done
fi

for executable in "$ROOT"/scripts/siri-relay*; do
  [[ -f "$executable" ]] || continue

  backup_file \
    "$BIN_HOME/$(basename "$executable")" \
    "bin/$(basename "$executable")" \
    "$executable"

  destinations+=("$BIN_HOME/$(basename "$executable")")
done

# Record the backup and every destination before replacing anything, so an
# interrupted install can be repeated or uninstalled safely. Earlier entries
# are kept so uninstall also removes files that are no longer packaged.
printf '%s\n' "$BACKUP_HOME" > "$LAST_BACKUP_FILE"

{
  if [[ -f "$MANIFEST" ]]; then
    cat "$MANIFEST"
  fi

  printf '%s\n' "${destinations[@]}"
} | sort -u > "$MANIFEST.tmp"

mv "$MANIFEST.tmp" "$MANIFEST"

if (( INSTALL_OPENCODE )); then
  for prompt in "$ROOT"/.opencode/agents/siri.md "$ROOT"/.opencode/commands/*.md; do
    install -m 0644 "$prompt" "$OPENCODE_HOME/${prompt#$ROOT/.opencode/}"
  done
fi

for executable in "$ROOT"/scripts/siri-relay*; do
  [[ -f "$executable" ]] || continue

  destination="$BIN_HOME/$(basename "$executable")"

  install -m 0755 "$executable" "$destination"
done

if [[ ! -f "$DATA_HOME/.env" ]]; then
  cp "$ROOT/config/env.example" "$DATA_HOME/.env"
  chmod 600 "$DATA_HOME/.env"
  echo "Created configuration: $DATA_HOME/.env"
else
  echo "Preserved existing configuration: $DATA_HOME/.env"
fi

echo
echo "Siri Relay installed successfully."
echo
if (( INSTALL_OPENCODE )); then
  echo "Installed the OpenCode /siri commands and agent into:"
  echo "  $OPENCODE_HOME"
  echo
fi

echo "Installed executables into:"
echo "  $BIN_HOME"
echo
echo "Files that existed before installation are backed up in:"
echo "  $BACKUP_HOME"

if [[ -d "$REPLACED_HOME" ]]; then
  echo
  echo "Replaced files from the previous Siri Relay install were saved to:"
  echo "  $REPLACED_HOME"
fi

MCP_SERVER="$BIN_HOME/siri-relay-mcp"

echo
echo "Connect your coding agent. It uses the model you already have there:"
echo "  Claude Code:  claude mcp add --scope user siri-relay -- $MCP_SERVER"
echo "  Codex:        codex mcp add siri-relay -- $MCP_SERVER"
echo "  OpenCode:     opencode mcp add --global siri-relay -- $MCP_SERVER"
echo
# Problems here do not undo the install; the user can fix them afterwards.
"$ROOT/scripts/doctor.sh" || echo "Fix the ✗ items above before using Siri Relay."
