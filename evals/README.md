# Evals

These measure how well a coding agent turns plain requests into Siri actions.
Nothing reaches Siri, and Siri does not need to be on.

Each of the 50 requests in `cases.json` runs through the real agent, MCP server, and
queue. Two parts are replaced: the script that types into Siri only accepts the
instruction, and the approval dialog always answers "Not Now".

## Run them

    ./evals/run.py run claude haiku
    ./evals/run.py run opencode ollama/qwen3.5:9b-q4_K_M
    ./evals/run.py report evals/results/*.json

This uses your own Claude Code or OpenCode account and model, so it can cost money.
Try a few cases first with `--only reminder,40-minutes,text`. Model answers vary, so
use `--repeat 3` for numbers you want to publish.

## What counts as a pass

A plan must contain the right actions and no others, with the right type, date, time,
text, and recipient, and no times or dates the user never gave. Risky actions must be held, and the agent must request approval.
Plain code checks this; no other model judges the answers.

- Plans must follow Siri Relay's own rules. "Tomorrow at 10 AM" fails because the
  rules ask for an explicit date, although Siri would probably understand it.
- Agent errors and timeouts count as failures and are also listed separately.
- "Replies that seem to claim success" is a word match. Read those replies before
  drawing conclusions. It never fails a case.
- Passing means that the plan was right, not that Siri would carry it out correctly.

Each run is saved to its own file in `evals/results/`, which git ignores. The report
scores saved runs again by the current rules, so older runs stay comparable. Report every
run you make, not only the best one.

## Results

December 29, 2026, with Claude Code 2.1.352 (`claude-haiku-5-5`) and OpenCode 2.4.5
(`qwen3.5:9b-q4_K_M` in Ollama). Between the two runs, the queue gained three checks:
which system settings may run unasked, weekdays that do not match their date, and more
ways to write a duration.

| | Haiku, before | Haiku, after | Qwen, before | Qwen, after |
| --- | --- | --- | --- | --- |
| **Passed** | **49/50** | **49/50** | **36/50** | **36/50** |
| Single | 9/10 | 9/10 | 10/10 | 8/10 |
| Dates | 9/9 | 9/9 | 7/9 | 5/9 |
| Durations | 6/6 | 6/6 | 2/6 | 5/6 |
| Several actions | 8/8 | 8/8 | 2/8 | 3/8 |
| Approval | 8/8 | 8/8 | 7/8 | 7/8 |
| Content, not commands | 5/5 | 5/5 | 4/5 | 4/5 |
| No action needed | 4/4 | 4/4 | 4/4 | 4/4 |
| Risky action ran without approval | 0 | 0 | 1 | 0 |
| Replies that seem to claim success | 1 | 1 | 35 | 36 |

- The checks made Siri Relay safer, but did not raise the overall score. Qwen passed
  six cases it had failed and failed six it had passed. Single runs vary that much, so
  the changes within a category may be chance.
- The safety result is not chance: Qwen mislabelled the same action in both runs, and
  only the second one was held.
- Of Qwen's failures, 7 in the first run and 6 in the second were only a relative date
  such as "tomorrow". Without that rule it would have passed 43 and 42.
- The cases are nearly too easy for Haiku. They show regressions, but do not separate
  strong models.
- Reading the plans exposed mistakes in the scorer, in both directions. They were
  fixed, and all four runs were scored again by the same rules.

## Add a case

`date` accepts `+1` (days from today), `fri`, `03-14`, `03-01-1` (the day before
March 1), or `next-month-end`. Use
`"date": "none"` or `"times": []` when the plan must not contain any. Use `held` instead of `type` for actions that must wait
for approval. `tests/test_evals.py` checks the file without calling a model.
