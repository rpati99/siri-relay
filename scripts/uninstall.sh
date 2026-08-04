#!/bin/zsh

set -euo pipefail

OPENCODE_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
# Retained only to restore files replaced by pre-OpenCode-only releases.
CLAUDE_HOME="$HOME/.claude"
AGENTS_HOME="$HOME/.agents"
BIN_HOME="$HOME/.local/bin"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay"

MANIFEST="$DATA_HOME/install-manifest.txt"
LAST_BACKUP_FILE="$DATA_HOME/last-backup"

if [[ ! -f "$MANIFEST" ]]; then
  echo "No Siri Relay installation manifest was found."
  echo "Nothing was removed."
  exit 0
fi

BACKUP_HOME=""

if [[ -f "$LAST_BACKUP_FILE" ]]; then
  BACKUP_HOME="$(cat "$LAST_BACKUP_FILE")"
fi

echo "Removing files installed by Siri Relay..."

while IFS= read -r installed_file; do
  [[ -n "$installed_file" ]] || continue

  if [[ -f "$installed_file" ]]; then
    rm "$installed_file"
    echo "Removed: $installed_file"
  fi
done < "$MANIFEST"

if [[ -n "$BACKUP_HOME" && -d "$BACKUP_HOME" ]]; then
  echo
  echo "Restoring files that existed before installation..."

  if [[ -d "$BACKUP_HOME/opencode" ]]; then
    mkdir -p "$OPENCODE_HOME"
    cp -R "$BACKUP_HOME/opencode/." "$OPENCODE_HOME/"
    echo "Restored OpenCode configuration"
  fi

  if [[ -d "$BACKUP_HOME/claude" ]]; then
    mkdir -p "$CLAUDE_HOME"
    cp -R "$BACKUP_HOME/claude/." "$CLAUDE_HOME/"
    echo "Restored legacy Claude Code configuration"
  fi

  if [[ -d "$BACKUP_HOME/agents" ]]; then
    mkdir -p "$AGENTS_HOME"
    cp -R "$BACKUP_HOME/agents/." "$AGENTS_HOME/"
    echo "Restored legacy Codex skills"
  fi

  if [[ -d "$BACKUP_HOME/bin" ]]; then
    mkdir -p "$BIN_HOME"
    cp -R "$BACKUP_HOME/bin/." "$BIN_HOME/"
    chmod +x \
      "$BIN_HOME"/siri-relay*(N) \
      2>/dev/null || true
    echo "Restored existing executables"
  fi
fi

rm -f "$MANIFEST"

echo
echo "Siri Relay was uninstalled."

if [[ -n "$BACKUP_HOME" && -d "$BACKUP_HOME" ]]; then
  echo "Previous files were restored from:"
  echo "  $BACKUP_HOME"
fi

echo
echo "Runtime configuration and backups were preserved at:"
echo "  $DATA_HOME"
