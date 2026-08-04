# Repository Guide

## Source And Installation Boundaries

- Treat `.opencode/agents/siri.md`, `.opencode/commands/*.md`, and the packaged scripts as sources. `scripts/install.sh` copies them to the OpenCode and `$HOME/.local/bin` user locations; do not edit those installed copies.
- The installer copies every matching command and executable, records a manifest, and backs up replaced files under `${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay/backups/`. Keep install and uninstall behavior symmetric when adding a packaged file.
- `.opencode/package.json` only pins the OpenCode plugin dependency. There is no npm build, lint, or test script.

## Execution Model

- `scripts/siri-relay-ask` is the native Siri execution boundary: it copies one resolved instruction to the clipboard, drives Type to Siri with AppleScript, and serializes callers through `siri-ui.lock`. Never parallelize calls.
- Do not invoke real Siri automation while validating repository changes. Use `SIRI_DRY_RUN=1 ./scripts/siri-relay-ask "<instruction>"`; dry run exits before acquiring the UI lock or calling `pbcopy`/`osascript`.
- Runtime data belongs in `${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay`, never in the repository. `siri-relay-ask` loads that directory's `.env` as defaults only, so explicit environment variables must continue to win.
- The default Siri agent intentionally sends atomic actions without ledger, logging, or verification. Helpers in `extras/verification/` are optional and must not be added to the normal `/siri` flow unless that policy is deliberately changed.
- Changes to packaged agents or commands require reinstalling to update global copies and restarting OpenCode before testing installed behavior.

## Verification

- Run the complete package check with `./tests/test-package.sh`. It validates required files, zsh/Python syntax, portability and secret patterns, dry-run output, XDG-isolated state helpers, sandboxed install/uninstall restoration, and `git diff --check`.
- For a focused shell check, run `zsh -n <script>`. For a focused Python check, run `python3 -m py_compile <script>`.
- `./scripts/doctor.sh` is an environment diagnostic, not the package test; it expects macOS, `osascript`, `pbcopy`, and OpenCode, and also reports installation state.
- The package test rejects personal paths, legacy state paths, and likely secrets in host adapters, scripts, `ios`, `config`, and `extras`. Keep real bridge tokens and local `.env` files uncommitted.

## Experimental iPhone Bridge

- `ios/bridge/server.py` is standalone and currently reads `IPHONE_SIRI_TOKEN` directly from the process environment; it does not load `ios/bridge/.env` itself.
- Do not assume the bridge's `.env.example` controls networking: the current server binds `0.0.0.0:5050`, hardcodes its OpenCode working directory as `~/siri-agent`, and invokes an `iphone-siri` command whose definition is stored at `ios/iphone-siri.md`, outside the normal `.opencode/commands/` install set.
