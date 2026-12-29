---
description: Confirm and execute the pending Siri communication action
agent: build
---

Load the pending action by running:

siri-relay-pending get

If no pending action exists, respond:

There is no pending Siri action.

If a pending action exists:

1. Read its type, recipient, message, and exact Siri instruction.
2. Display the recipient and exact message one final time.
3. Run:

   siri-relay '<stored siri_instruction>'

   Always use single quotes, never double quotes, so the shell cannot change
   dollar amounts or other special characters. Write each apostrophe inside it as `'\''`.

4. After the command is successfully invoked, run:

   siri-relay-pending clear

5. Update the Siri ledger with:
   - contact
   - last_action
   - message_draft as null

Do not claim that the message was independently verified as delivered.

Respond:

Sent the confirmed instruction to Siri.
