# Repository Guide

## Source And Installation Boundaries

- Treat `.opencode/agents/siri.md`, `.opencode/commands/*.md`, and the packaged scripts as sources. `scripts/install.sh` copies them to the OpenCode and `$HOME/.local/bin` user locations; do not edit those installed copies.
- The installer copies every matching command and executable, records a manifest, and backs up replaced files under `${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay/backups/`. Reinstalling keeps the first install's backup, because uninstall restores from it; changed copies of already installed files go to a separate `-replaced` backup. Keep install and uninstall behavior symmetric when adding a packaged file.
- `.opencode/package.json` only pins the OpenCode plugin dependency. There is no npm build, lint, or test script.

## Execution Model

- `scripts/siri-relay-ask` is the native Siri execution boundary: it copies one resolved instruction to the clipboard, drives Type to Siri with an embedded JavaScript for Automation script, and serializes callers through `siri-ui.lock`. It must confirm that Siri's window is open before pasting and before pressing Return, because keystrokes otherwise reach the frontmost app. On macOS 27 Spotlight's window also belongs to the `Siri` process and opens when Siri is off or set to Siri Classic, so it must also confirm that the text field has Siri AI's placeholder. Its accessibility ID is the same in both. Never parallelize calls.
- Siri Relay runs on macOS only. Do not add support for other platforms.
- Siri Relay supports three hosts: Claude Code, Codex, and OpenCode. It never calls or configures a model. Do not add setup steps or claims for other hosts. `scripts/siri-relay-mcp` is the shared adapter: a stdio MCP server without dependencies that only translates tool calls into `siri-relay-queue` commands. Keep policy in the queue, and enforce rules there rather than relying on prompts. The `.opencode` agent and commands are an optional extra, installed only for OpenCode users.
- MCP agents may not confirm or retry by themselves. `request_approval` runs `siri-relay-queue approve`, where the user decides in a macOS dialog. MCP output must never mention `/siri` commands or `siri-relay-queue` commands (`SIRI_QUEUE_CLIENT=mcp` selects the wording).
- `scripts/siri-relay-queue` owns ordering, confirmation, duplicates, retries, and history in `queue.db`. The `siri` agent may only `add` and `run`; `confirm`, `retry`, `cancel`, and `mark-sent` belong to the user's slash commands. Never give the agent direct access to `siri-relay`.
- Only `SAFE_TYPES` run without confirmation; keep it an allowlist. A model can pick the wrong label, so back each rule with a check of the instruction where possible: `system.adjust` runs unasked only for volume, brightness, or appearance, and a weekday must match its date. An action is marked `running` before Siri is touched, so an interrupted one becomes `unknown` and is never retried automatically. Only exit code 75 from `siri-relay-ask` (UI lock timeout, nothing typed) is retried. Exit code 78 (Siri off or not opening, nothing typed) fails every queued action in the request at once.
- Prompts must submit plans through a quoted heredoc (`<<'PLAN'`), and pass any other text in single quotes. Double quotes let the shell expand text such as `$50`, and models often get apostrophe escaping wrong. Never write a literal `$` plus digit in `.opencode/commands/*.md`; OpenCode replaces it as a positional argument.
- Do not invoke real Siri automation while validating repository changes. Use `SIRI_DRY_RUN=1 ./scripts/siri-relay-ask "<instruction>"`; dry run exits before acquiring the UI lock or calling `pbcopy`/`osascript`.
- Runtime data belongs in `${XDG_DATA_HOME:-$HOME/.local/share}/siri-relay`, never in the repository. `siri-relay-ask` loads that directory's `.env` as defaults only, so explicit environment variables must continue to win.
- The normal `/siri` flow records actions in the queue but intentionally does not verify results; `sent` means handed to Siri. Helpers in `extras/verification/` are optional and must not be added to that flow unless this policy is deliberately changed.
- Changes to packaged agents or commands require reinstalling to update global copies and restarting OpenCode before testing installed behavior.

## Verification

- Run the complete package check with `./tests/test-package.sh`. It validates required files, zsh/Python syntax, portability and secret patterns, dry-run output, XDG-isolated state helpers, sandboxed install/uninstall restoration, and `git diff --check`.
- `tests/test_queue.py` and `tests/test_mcp.py` cover the queue and MCP server with mocked `pbcopy` and `osascript`; the package test runs them. Both scripts must stay compatible with macOS's Python 3.9.
- `evals/run.py` drives a real agent against the real MCP server and queue, with the typing script and dialog replaced. It costs the user model usage, so do not run it unasked. It is a development tool: never install it, and keep `SIRI_DRY_RUN=1` in the agent's environment as a second safeguard. If you change `SAFE_TYPES` or the MCP instructions, check `evals/cases.json` too.
- For a focused shell check, run `zsh -n <script>`. For a focused Python check, run `python3 -m py_compile <script>`.
- `./scripts/doctor.sh` is an environment diagnostic, not the package test; it expects macOS, `osascript`, `pbcopy`, and Python 3, and also reports installation state.
- The package test rejects personal paths, legacy state paths, and likely secrets in host adapters, scripts, `config`, and `extras`. Keep local `.env` files uncommitted.
