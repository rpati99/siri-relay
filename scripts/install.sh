#!/bin/zsh

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

OPENCODE_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/opencode"
BIN_HOME="$HOME/.local/bin"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay"

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_HOME="$DATA_HOME/backups/$TIMESTAMP"
MANIFEST="$DATA_HOME/install-manifest.txt"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "Siri Relay currently supports macOS only."
  exit 1
fi

required_files=(
  "$ROOT/.opencode/agents/siri.md"
  "$ROOT/.opencode/commands/siri.md"
  "$ROOT/scripts/siri-relay-ask"
  "$ROOT/scripts/siri-relay"
)

for file in "${required_files[@]}"; do
  if [[ ! -f "$file" ]]; then
    echo "Missing required file: $file"
    exit 1
  fi
done

mkdir -p \
  "$OPENCODE_HOME/agents" \
  "$OPENCODE_HOME/commands" \
  "$BIN_HOME" \
  "$DATA_HOME" \
  "$BACKUP_HOME"

backup_file() {
  local existing="$1"
  local relative="$2"

  if [[ -f "$existing" ]]; then
    mkdir -p "$BACKUP_HOME/$(dirname "$relative")"
    cp "$existing" "$BACKUP_HOME/$relative"
    echo "Backed up: $existing"
  fi
}

backup_file \
  "$OPENCODE_HOME/agents/siri.md" \
  "opencode/agents/siri.md"

for command in "$ROOT"/.opencode/commands/*.md; do
  [[ -f "$command" ]] || continue

  backup_file \
    "$OPENCODE_HOME/commands/$(basename "$command")" \
    "opencode/commands/$(basename "$command")"
done

for executable in "$ROOT"/scripts/siri-relay*; do
  [[ -f "$executable" ]] || continue

  backup_file \
    "$BIN_HOME/$(basename "$executable")" \
    "bin/$(basename "$executable")"
done

: > "$MANIFEST"

install -m 0644 \
  "$ROOT/.opencode/agents/siri.md" \
  "$OPENCODE_HOME/agents/siri.md"

echo "$OPENCODE_HOME/agents/siri.md" >> "$MANIFEST"

for command in "$ROOT"/.opencode/commands/*.md; do
  [[ -f "$command" ]] || continue

  destination="$OPENCODE_HOME/commands/$(basename "$command")"

  install -m 0644 "$command" "$destination"
  echo "$destination" >> "$MANIFEST"
done

for executable in "$ROOT"/scripts/siri-relay*; do
  [[ -f "$executable" ]] || continue

  destination="$BIN_HOME/$(basename "$executable")"

  install -m 0755 "$executable" "$destination"
  echo "$destination" >> "$MANIFEST"
done

if [[ ! -f "$DATA_HOME/.env" ]]; then
  cp "$ROOT/config/env.example" "$DATA_HOME/.env"
  chmod 600 "$DATA_HOME/.env"
  echo "Created configuration: $DATA_HOME/.env"
else
  echo "Preserved existing configuration: $DATA_HOME/.env"
fi

printf '%s\n' "$BACKUP_HOME" > "$DATA_HOME/last-backup"

echo
echo "Siri Relay installed successfully."
echo
echo "Installed OpenCode commands and agent into:"
echo "  $OPENCODE_HOME"
echo
echo "Installed executables into:"
echo "  $BIN_HOME"
echo
echo "Backups were saved to:"
echo "  $BACKUP_HOME"
echo
echo "Make sure this is in your PATH:"
echo '  export PATH="$HOME/.local/bin:$PATH"'
echo
echo "Then run:"
echo "  ./scripts/doctor.sh"
