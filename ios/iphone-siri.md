---
description: Convert a rough iPhone request into one precise multi-action Siri instruction
agent: build
---

User request:

$ARGUMENTS

Rewrite the request as one explicit Siri instruction optimized for completing multiple related Apple actions in one turn.

Rules:

1. Resolve exact dates, times, durations, titles, addresses, recipients, buffers, and dependencies.
2. Put actions in clear execution order using “First”, “Then”, and “Finally”.
3. Name the target Apple app or object for each action.
4. Avoid vague pronouns such as “it”, “that”, and “there”.
5. Repeat critical addresses, titles, and times when later steps depend on them.
6. Perform all arithmetic before producing the prompt.
7. Do not invent live traffic or transit duration.
8. When live routing is required, explicitly ask Siri to retrieve the current transit duration and use it in the later calculation.
9. State the desired arrival time, departure calculation, and reminder offset explicitly.
10. Do not call tools, bash, Python, web search, or external commands.
11. Return exactly one JSON object and no Markdown:

{
  "siri_prompt": "one complete Siri instruction"
}
