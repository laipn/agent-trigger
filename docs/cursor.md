# Cursor rules and hooks

Cursor has two features that carry triggers: **rules**, instruction files that Cursor adds to the model's context, and **hooks**, scripts that Cursor runs at fixed points of the agent loop. A rule is context, so it is still best effort. A hook runs without the model deciding, so it is a guaranteed run. This page maps each trigger to those features and gives worked examples for the edit checks of a rule doc, for a new task while work is running, for reply prefixes, for a coordinator next step after an unfinished worker report, and for an open question.

It follows the Cursor docs as of December 2026: [Rules](https://cursor.com/docs/context/rules) and [Hooks](https://cursor.com/docs/agent/hooks). Those pages now redirect to the docs of the Cursor desktop app's Agents Window. Both features change, so check the linked docs before relying on a field. For a short comparison with Claude Code and Codex, see [prompt-hooks.md](prompt-hooks.md#cursor). Five worked examples follow: edit checks for a rule doc, a stop check for a new task while work is running, a stop check for reply prefixes, a stop check for a coordinator next step, and a stop check for an open question.

## Rules

Project rules are `.mdc` files in `.cursor/rules/`, and they can sit in subfolders. A plain `.md` file in that folder is ignored by the rules system. Each rule has frontmatter with three fields, `description`, `globs` and `alwaysApply`, and their combination decides when the rule is included:

| `alwaysApply` | `description` | `globs` | Behavior |
| --- | --- | --- | --- |
| `true` | ignored | ignored | Included in every chat session |
| `false` | any | provided | Attached when a matching file is in context |
| `false` | provided | omitted | The agent reads the description and pulls the rule in when it judges it relevant |
| `false` | omitted | omitted | Included only when the rule is `@`-mentioned in chat |

`globs` takes path patterns, with several patterns separated by commas. User rules are global preferences set in the app, and team rules come from the dashboard. When rules conflict, team rules take precedence over project rules, and project rules over user rules.

A rule's content reaches the model as written. A file mentioned in a rule, such as `@checks.md`, is not inlined. The agent reads it with its tools when it decides to, so text that must always be in context goes in the rule body.

Every rule is prompt-only enforcement. Cursor decides when to load it, but the model still decides whether to follow it.

## Hooks

Hooks are set in a `hooks.json` file with `"version": 1`. Project hooks live at `<project>/.cursor/hooks.json` and run from the project root, so their commands use paths such as `.cursor/hooks/check.py`. User hooks live at `~/.cursor/hooks.json` and run from `~/.cursor/`. Enterprise and team hooks also exist, and project hooks run in any trusted workspace. Hook scripts get the event as JSON on stdin and return JSON on stdout. On Windows, the desktop app runs hook commands through PowerShell.

Each hook definition takes `command`, and optionally `type` (`"command"` or `"prompt"`), `timeout`, `matcher`, `failClosed` and, for `stop` and `subagentStop`, `loop_limit`. A `matcher` is a regular expression. For `afterFileEdit` it is tested against the fixed value `Write`, not against the file path, so a hook that should act only on one file checks `file_path` in its script.

| Event | When it fires | What it can return |
| --- | --- | --- |
| `sessionStart` | A new conversation is created | `additional_context`, added to the initial context, and `env`. It runs without waiting, so it cannot block |
| `beforeSubmitPrompt` | After the user sends, before the request | `"continue": false` to block the prompt, with `user_message`. No field adds context |
| `preToolUse` | Before any tool call | `"permission": "deny"` to block, with `agent_message` fed back to the agent. `"ask"` is accepted but not enforced |
| `beforeShellExecution`, `beforeMCPExecution` | Before a shell command or MCP call | `"permission"` set to `"allow"`, `"deny"` or `"ask"` |
| `postToolUse` | After a tool call succeeds | `additional_context`, injected after the tool result |
| `afterFileEdit` | After the agent edits a file | The input has `file_path` and `edits`. The docs list no output fields |
| `stop` | The agent loop ends | `followup_message`, which Cursor submits as the next user message when it is non-empty |
| `subagentStop` | A subagent finishes | `followup_message`, consumed only when the subagent's status is `"completed"` |

Exit code `2` blocks the action, like `"permission": "deny"`. A crash, timeout or other non-zero exit lets the action continue unless the hook sets `failClosed: true`. The `stop` input has `status` (`"completed"`, `"aborted"` or `"error"`) and `loop_count`. The default `loop_limit` is 5 automatic follow-ups per script.

## Enforcement levels

| Trigger event | Rule | Hook | Level with the hook |
| --- | --- | --- | --- |
| Session start | An `alwaysApply` rule is in context every session | `sessionStart` returns `additional_context` | The text is always added, and following it is still up to the model |
| User message | An `alwaysApply` rule, or a rule with a `description` | `beforeSubmitPrompt` can block a prompt but cannot add context | Blocking is guaranteed. Adding a per-turn check to context is not, so pair it with a script that reports a miss |
| File edit | A rule with `globs` is attached when a matching file is in context | `afterFileEdit` runs a script on the edited file | The script always runs. It records its result, because `afterFileEdit` has no documented output |
| Agent finishes | None | `stop` returns `followup_message` | Findings go back to the agent, which keeps going until they are gone or `loop_limit` is reached |
| Tool call | None | `preToolUse` denies, `postToolUse` adds context | Blocking and context injection are guaranteed |
| Shell command | None | `beforeShellExecution` allows, denies or asks | Blocking is guaranteed |
| Commit or push | None | None. Use a git hook or continuous integration (CI) | See [the enforcement points](model.md#enforcement-point) |

A hook guarantees that its script runs. When the script's result reaches the model as text, such as `additional_context` or `followup_message`, acting on that text is still up to the model. The gain is that a missed check is reported every time, instead of depending on the model remembering to run it.

## Worked example: edit checks for a rule doc

Goal: when the agent edits `RULES.md`, the scripted checker runs, and the agent does not finish while findings remain. The judgment checks, which need the model, stay in the rule.

1. **Rule.** Copy [templates/cursor/rules/edit-checks.mdc](../templates/cursor/rules/edit-checks.mdc) to `.cursor/rules/edit-checks.mdc`. Its `globs` attach it when `RULES.md` is in context, and its body tells the agent to run the edit checks and to act on findings a `stop` hook sends back. This part is best effort.

   ```markdown
   ---
   description: Edit checks for the rule doc
   globs: "docs/RULES.md, **/RULES.md"
   alwaysApply: false
   ---

   # Edit checks

   - After you edit `RULES.md`, run the edit checks that its trigger table names for that edit, reading each check fresh.
   - Before you finish, make sure `python tools/check.py docs/RULES.md` prints no findings, or that each finding left is suppressed with a reason.
   - When a `stop` hook sends back findings, fix them and run the checker again before you finish.
   ```

2. **Hooks.** Copy [templates/cursor/hooks.json](../templates/cursor/hooks.json) to `.cursor/hooks.json`, and the two scripts in [templates/cursor/hooks/](../templates/cursor/hooks/) to `.cursor/hooks/`.

   ```json
   {
     "version": 1,
     "hooks": {
       "afterFileEdit": [
         { "command": "python .cursor/hooks/after_edit_check.py", "timeout": 120 }
       ],
       "stop": [
         { "command": "python .cursor/hooks/stop_check.py", "timeout": 120, "loop_limit": 3 }
       ]
     }
   }
   ```

3. **After an edit.** `after_edit_check.py` reads `file_path` from stdin. When the file is `RULES.md`, it runs the checker and writes the findings to a record file in the temporary folder, named from the conversation id.
4. **When the agent stops.** `stop_check.py` looks for that record. When it exists, it runs the checker again, so fixes made after the last edit count. If findings remain, it returns a `followup_message` that lists them and asks the agent to fix them. If the checker is clean, it deletes the record and returns nothing. It does nothing when the conversation did not edit `RULES.md`, or when `status` is not `"completed"`.

The scripts are written in Python, so the same command works on Windows, macOS and Linux. Change `DOC_NAMES` and `CHECKER` in the scripts for another doc or checker. The checker is expected to print each finding on a line that starts with `finding:` and to exit with 1 when findings remain.

Limits of this setup:

- `afterFileEdit` fires after the agent edits a file. An edit made by a shell command or by another program does not fire it, so the `stop` hook checks only conversations where an agent edit fired.
- The `stop` hook covers the scripted checker only. A judgment check still depends on the rule, unless a prompt-based hook or a later review covers it.
- `loop_limit` stops the follow-ups after its count. Findings left at that point stay in the doc until a later check, a git hook or CI reports them.

## Worked example: new task while work is running

Goal: when the agent finishes, if the user gave a new task while work was already running and the reply has no new worker link, report a miss. The check does not start the session.

| ID | Event | Condition | Action | Enforcement |
| --- | --- | --- | --- | --- |
| new-task-handoff | Agent finishes | The user gave a new task while work was already running | Report a miss when the reply has no new worker link | tool hook |

1. **Always-on rule.** Copy [templates/cursor/rules/new-task-handoff.mdc](../templates/cursor/rules/new-task-handoff.mdc) to `.cursor/rules/new-task-handoff.mdc`. Its `alwaysApply` keeps the handoff in context every session. This part is best effort.

   ```markdown
   ---
   description: New-task handoff while work is running
   alwaysApply: true
   ---

   # New-task handoff

   - When the user gives a new task while work is already running, start a new session to finish the current work, take the new task in this session, and put the new worker chat URL in the reply.
   - Mark work that is still running with a `PLAN:` line, so the stop check can see that work was already running.
   - When a `stop` hook reports a new-task handoff miss, do that handoff and put the new worker chat URL in the reply. The check does not start the session.
   ```

2. **Hooks and recorders.** Copy [templates/cursor/new-task-handoff-hooks.json](../templates/cursor/new-task-handoff-hooks.json) to `.cursor/hooks.json`, and copy [templates/cursor/hooks/handoff_state.py](../templates/cursor/hooks/handoff_state.py), [templates/cursor/hooks/record_prompt.py](../templates/cursor/hooks/record_prompt.py), [templates/cursor/hooks/record_reply.py](../templates/cursor/hooks/record_reply.py) and [templates/cursor/hooks/new_task_handoff_stop.py](../templates/cursor/hooks/new_task_handoff_stop.py) to `.cursor/hooks/`. If `.cursor/hooks.json` already lists other hooks, add these three events to it.

   ```json
   {
     "version": 1,
     "hooks": {
       "beforeSubmitPrompt": [
         { "command": "python .cursor/hooks/record_prompt.py", "timeout": 10 }
       ],
       "afterAgentResponse": [
         { "command": "python .cursor/hooks/record_reply.py", "timeout": 10 }
       ],
       "stop": [
         { "command": "python .cursor/hooks/new_task_handoff_stop.py", "timeout": 10, "loop_limit": 3 }
       ]
     }
   }
   ```

3. **On each user prompt.** `record_prompt.py` saves the prompt. Work was already running when the previous recorded reply has a `PLAN:` line. The prompt counts as a new task unless it is a short acknowledgement, a status question, or the miss follow-up itself. The hook returns `"continue": true` and does not start a session.
4. **After the reply.** `record_reply.py` saves the assistant text and any `https://cursor.com/agents/<id>` links in it.
5. **When the agent stops.** `new_task_handoff_stop.py` runs only when `status` is `"completed"`. If the saved prompt was a new task, work was already running, and the reply has no worker link that was absent from the previous reply, it returns this `followup_message`:

   > New-task handoff miss: the user gave a new task while work was already running, and the reply has no new worker link. Start a new session to finish the current work, take the new task in this session, and put the new worker chat URL in the reply. This check does not start the session.

   The agent then does the handoff. The check itself does not create a session, call a network API, or start a worker.

Limits of this setup:

- The scripted check treats a `PLAN:` line as the sign that work was already running. A reply that leaves work running without that line is not caught.
- Whether a prompt is a new task is a short exclusion list, not a full reading of the request. A status question that does not match the list can be reported, and a new task worded as a short acknowledgement is not.
- Recorders write a state file in the temporary folder, named from the conversation id. If a recorder did not run, the stop check returns nothing.
- `loop_limit` stops the follow-ups after its count. A miss left at that point stays until a later turn.

## Worked example: reply prefixes

Goal: before the agent replies to the user, fire the prefix event. When the agent finishes, if the user-visible reply has no prefix line, report a miss.

| ID | Event | Condition | Action | Enforcement |
| --- | --- | --- | --- | --- |
| reply-prefix | User message | The agent is about to reply to the user | Lead the reply with a prefix line | tool hook |

1. **Always-on rule.** Copy [templates/cursor/rules/reply-prefixes.mdc](../templates/cursor/rules/reply-prefixes.mdc) to `.cursor/rules/reply-prefixes.mdc`. Its `alwaysApply` keeps the prefix rule in context every session. This part is best effort.

   ```markdown
   ---
   description: Reply prefixes on every user-visible reply
   alwaysApply: true
   ---

   # Reply prefixes

   - Before you reply to the user, fire the prefix event: lead the reply with a prefix in the form `STATUS: [Task](https://cursor.com/agents/<id>):`.
   - Use STATUS, PLAN, CHECK, EDIT, NEED YOU, CLARIFICATION, WARNING, ANSWER, FOLLOW UP, DONE, or SUMMARY. Put each prefix on its own line, ending at the final colon. Start the sentence on the next line.
   - When a `stop` hook reports a reply prefix miss, rewrite the reply so it starts with a prefix line.
   ```

2. **Hooks and recorders.** Copy [templates/cursor/reply-prefix-hooks.json](../templates/cursor/reply-prefix-hooks.json) to `.cursor/hooks.json`, and copy [templates/cursor/hooks/prefix_state.py](../templates/cursor/hooks/prefix_state.py), [templates/cursor/hooks/fire_prefix.py](../templates/cursor/hooks/fire_prefix.py), [templates/cursor/hooks/record_prefix_reply.py](../templates/cursor/hooks/record_prefix_reply.py) and [templates/cursor/hooks/prefix_stop.py](../templates/cursor/hooks/prefix_stop.py) to `.cursor/hooks/`. If `.cursor/hooks.json` already lists other hooks, add these three events to it.

   ```json
   {
     "version": 1,
     "hooks": {
       "beforeSubmitPrompt": [
         { "command": "python .cursor/hooks/fire_prefix.py", "timeout": 10 }
       ],
       "afterAgentResponse": [
         { "command": "python .cursor/hooks/record_prefix_reply.py", "timeout": 10 }
       ],
       "stop": [
         { "command": "python .cursor/hooks/prefix_stop.py", "timeout": 10, "loop_limit": 3 }
       ]
     }
   }
   ```

3. **On each user prompt.** `fire_prefix.py` records that a user-visible reply is due. The hook returns `"continue": true` and does not rewrite the reply.
4. **After the reply.** `record_prefix_reply.py` saves the assistant text.
5. **When the agent stops.** `prefix_stop.py` runs only when `status` is `"completed"`. If a prefix was due and the reply does not start with a prefix line, it returns this `followup_message`:

   > Reply prefix miss: the user-visible reply has no prefix line. Rewrite the reply so it starts with a prefix in the form `STATUS: [Task](https://cursor.com/agents/<id>):`, using STATUS, PLAN, CHECK, EDIT, NEED YOU, CLARIFICATION, WARNING, ANSWER, FOLLOW UP, DONE, or SUMMARY. Put each prefix on its own line.

   The agent then rewrites the reply. The check itself does not rewrite the reply.

Limits of this setup:

- The scripted check looks at the first non-empty line of the reply. A prefix later in the reply does not count.
- Recorders write a state file in the temporary folder, named from the conversation id. If a recorder did not run, the stop check returns nothing.
- `loop_limit` stops the follow-ups after its count. A miss left at that point stays until a later turn.

## Worked example: coordinator next step

Goal: when a worker reports and its task is still unfinished, the coordinator sends that worker the next step before the coordinator ends its turn. A worker notice is not enough. When the agent finishes without that send, report a miss. The check does not send the next step.

| ID | Event | Condition | Action | Enforcement |
| --- | --- | --- | --- | --- |
| coordinator-next-step | Agent finishes | A worker reported unfinished work | Send that worker the next step before the turn ends | tool hook |

1. **Always-on rule.** Copy [templates/cursor/rules/coordinator-next-step.mdc](../templates/cursor/rules/coordinator-next-step.mdc) to `.cursor/rules/coordinator-next-step.mdc`. Its `alwaysApply` keeps the next-step rule in context every session. This part is best effort.

   ```markdown
   ---
   description: Coordinator sends the next step after an unfinished worker report
   alwaysApply: true
   ---

   # Coordinator next step

   - When a worker reports and its task is still unfinished, send that worker the next step before you end the turn.
   - A worker notice is not enough. Telling the user that the worker reported does not send the next step.
   - When a `stop` hook reports a coordinator next-step miss, send each unfinished linked worker its next step before you stop.
   ```

2. **Hooks and recorders.** Copy [templates/cursor/coordinator-next-step-hooks.json](../templates/cursor/coordinator-next-step-hooks.json) to `.cursor/hooks.json`, and copy [templates/cursor/hooks/next_step_state.py](../templates/cursor/hooks/next_step_state.py), [templates/cursor/hooks/fire_next_step.py](../templates/cursor/hooks/fire_next_step.py), [templates/cursor/hooks/record_next_step_tool.py](../templates/cursor/hooks/record_next_step_tool.py), [templates/cursor/hooks/record_next_step_reply.py](../templates/cursor/hooks/record_next_step_reply.py) and [templates/cursor/hooks/next_step_stop.py](../templates/cursor/hooks/next_step_stop.py) to `.cursor/hooks/`. If `.cursor/hooks.json` already lists other hooks, add these four events to it.

   ```json
   {
     "version": 1,
     "hooks": {
       "beforeSubmitPrompt": [
         { "command": "python .cursor/hooks/fire_next_step.py", "timeout": 10 }
       ],
       "postToolUse": [
         { "command": "python .cursor/hooks/record_next_step_tool.py", "timeout": 10 }
       ],
       "afterAgentResponse": [
         { "command": "python .cursor/hooks/record_next_step_reply.py", "timeout": 10 }
       ],
       "stop": [
         { "command": "python .cursor/hooks/next_step_stop.py", "timeout": 10, "loop_limit": 3 }
       ]
     }
   }
   ```

3. **On each user prompt.** `fire_next_step.py` records worker ids from a worker report. An unfinished report marks those workers as needing a next step. A finished report clears them. The hook returns `"continue": true` and does not send a next step.
4. **After a tool call.** `record_next_step_tool.py` records a `SendToAgent` call, or a `Task` resume, as the next step sent to that worker. A `CallDynamicTool` wrapper around `SendToAgent` counts the same way. Only the target worker id counts. A new `Task` launch records the new worker and counts the kickoff as its first step.
5. **After the reply.** `record_next_step_reply.py` saves the assistant text. A user-visible worker notice does not count as sending the next step.
6. **When the agent stops.** `next_step_stop.py` runs only when `status` is `"completed"`. If a worker reported unfinished work and that worker was not sent a next step, it returns this `followup_message`:

   > Coordinator next-step miss: a worker reported unfinished work, and this turn ended without sending that worker the next step. Send each unfinished linked worker its next step before you stop. A worker notice is not enough.

   The agent then sends the next step. The check itself does not send a message, call a network API, or start a worker.

Limits of this setup:

- The scripted check treats a prompt or tool result with a worker chat id and report language as a worker report. A report that names no worker id is not caught.
- A user-visible reply that names the next step is still a miss until `SendToAgent` or a `Task` resume is recorded.
- A send to the target worker counts as the next step. The check does not judge whether the message text is a next step.
- Recorders write a state file in the temporary folder, named from the conversation id. If a recorder did not run, the stop check returns nothing.
- `loop_limit` stops the follow-ups after its count. A miss left at that point stays until a later turn.

## Worked example: open question

Goal: make each user question, or a chain of questions on the same point, a tracked task. Keep the tracked task as the record of each question. Do not keep a separate internal question list.

On every turn, and at least every 5 minutes, mark each recorded question as being answered, answered, or unanswered. A STATUS line that only says the check is underway does not count as answered. If it is unanswered, fork a worker whose job is that answer.

When a question looks answered, keep its task open for an hour. Move it to Done only if the task still has no follow-up. If Loom asks about an old question, un-Done that same task.

Dump the open questions every hour unless the same questions were already dumped. Report a miss when a user question has no corresponding tracked task. Do not block the turn waiting for that answer. The check does not answer the question or start a worker.

| ID | Event | Condition | Action | Enforcement |
| --- | --- | --- | --- | --- |
| open-question | User message, agent finishes, or 5-minute tick | A user question is recorded | Make each user question, or a chain of questions on the same point, a tracked task. Keep the tracked task as the record. Mark the question being answered, answered, or unanswered. When a question looks answered, keep its task open for an hour. Move it to Done only if the task still has no follow-up. If Loom asks about an old question, un-Done that same task. If it is unanswered, fork a worker whose job is that answer. Report a miss when a user question has no corresponding tracked task. Dump the open questions every hour unless the same questions were already dumped | tool hook |

1. **Always-on rule.** Copy [templates/cursor/rules/open-question.mdc](../templates/cursor/rules/open-question.mdc) to `.cursor/rules/open-question.mdc`. Its `alwaysApply` keeps the open-question rule in context every session. This part is best effort.

   ```markdown
   ---
   description: Record each user question as a tracked task, reclassify it, and fork a worker when it is unanswered
   alwaysApply: true
   ---

   # Open question

   - Make each user question, or a chain of questions on the same point, a tracked task.
   - Keep the tracked task as the record of each question. Do not keep a separate internal question list.
   - On every turn, and at least every 5 minutes, mark each recorded question as being answered, answered, or unanswered.
   - A STATUS line that only says the check is underway does not count as answered.
   - If a question is unanswered, fork a worker whose job is that answer.
   - When a question looks answered, keep its task open for an hour. Move it to Done only if the task still has no follow-up.
   - If Loom asks about an old question, un-Done that same task.
   - Report a miss when a user question has no corresponding tracked task.
   - Dump the open questions every hour unless the same questions were already dumped.
   - Do not block the turn waiting for that answer.
   - When a `stop` hook or the 5-minute tick reports an open-question miss, fork a worker whose job is that unanswered question before you stop.
   ```

2. **Hooks and recorders.** Copy [templates/cursor/open-question-hooks.json](../templates/cursor/open-question-hooks.json) to `.cursor/hooks.json`, and copy [templates/cursor/hooks/question_state.py](../templates/cursor/hooks/question_state.py), [templates/cursor/hooks/fire_question.py](../templates/cursor/hooks/fire_question.py), [templates/cursor/hooks/record_question_tool.py](../templates/cursor/hooks/record_question_tool.py), [templates/cursor/hooks/record_question_reply.py](../templates/cursor/hooks/record_question_reply.py), [templates/cursor/hooks/record_question_subagent.py](../templates/cursor/hooks/record_question_subagent.py), [templates/cursor/hooks/question_stop.py](../templates/cursor/hooks/question_stop.py) and [templates/cursor/hooks/question_tick.py](../templates/cursor/hooks/question_tick.py) to `.cursor/hooks/`. If `.cursor/hooks.json` already lists other hooks, add these five events to it. Cursor has no timer hook, so run `python .cursor/hooks/question_tick.py` at least every 5 minutes from a scheduler, and at least every hour for the dump.

   ```json
   {
     "version": 1,
     "hooks": {
       "beforeSubmitPrompt": [
         { "command": "python .cursor/hooks/fire_question.py", "timeout": 10 }
       ],
       "postToolUse": [
         { "command": "python .cursor/hooks/record_question_tool.py", "timeout": 10 }
       ],
       "afterAgentResponse": [
         { "command": "python .cursor/hooks/record_question_reply.py", "timeout": 10 }
       ],
       "subagentStop": [
         { "command": "python .cursor/hooks/record_question_subagent.py", "timeout": 10, "loop_limit": 3 }
       ],
       "stop": [
         { "command": "python .cursor/hooks/question_stop.py", "timeout": 10, "loop_limit": 3 }
       ]
     }
   }
   ```

3. **On each user prompt.** `fire_question.py` records each user question, or a chain of questions on the same point, as a tracked task. The tracked task is the record, with no separate question list. If Loom asks about an old question, the same task is un-Done.
4. **After a tool call.** `record_question_tool.py` marks a question as being answered only when a new `Task`, `CreateAgent`, or `CreateGoal` is forked whose job is that answer. `SendToAgent` to an existing worker does not count. A `Task` resume does not count.
5. **After the reply.** `record_question_reply.py` saves the assistant text. A reply that covers every question in the task marks the task answered and keeps it open for an hour. A `STATUS` or `PLAN` line that only says the check is underway does not count as answered.
6. **When a forked worker finishes.** `record_question_subagent.py` marks the task answered if the worker report answers it, and keeps that task open for an hour. If the worker finished without that answer, the question is unanswered.
7. **When the agent stops.** `question_stop.py` runs only when `status` is `"completed"`. It reclassifies each recorded question. If a question is unanswered, it returns this `followup_message`:

   > Open-question miss: a recorded user question is unanswered. Fork a worker whose job is that answer. A STATUS line that only says the check is underway does not count as answered. Do not wait for that answer before ending the turn.

8. **At least every 5 minutes.** `question_tick.py` reclassifies recorded question tasks. A question marked being answered with no answer after 5 minutes becomes unanswered. A task that looks answered moves to Done after an hour with no follow-up.

   Every hour, if open questions remain and that list is not identical to the previous dump, the tick or the stop check returns those questions under `Open questions:`. The check itself does not answer, start a worker, call a network API, or wait.

Limits of this setup:

- The scripted check treats a prompt with a question mark, a question word, or `Loom asks` as a question. A question worded as a statement is not caught.
- A worker report is not treated as a user question.
- Cursor has no timer hook. The 5-minute reclassify, the one-hour Done move, and the hourly dump need `question_tick.py` on a scheduler.
- The scripted check groups questions as one chain only when they share enough content words to ask the same point.
- Recorders write a state file in the temporary folder, named from the conversation id. If a recorder did not run, the stop check returns nothing.
- `loop_limit` stops the follow-ups after its count. A miss left at that point stays until a later turn or the next tick.

## The Terminal UI

The docs describe a second surface, the Terminal UI, which reads rules and hooks differently. It loads plain `*.md` files from `.grok/rules/`, and plain `*.md` files directly in `.cursor/rules/`, in full every session, and it does not read `.mdc` files. It reads hooks from `*.json` files under `.grok/hooks/` with PascalCase event names, and it also reads `.cursor/hooks.json`. Project hooks there need a trust step first. A rule set meant for both surfaces needs a copy as `*.md` in `.grok/rules/`, or its content in `AGENTS.md`, which both surfaces read. The Terminal UI pages are linked from the top of the [Hooks](https://cursor.com/docs/agent/hooks) and [Rules](https://cursor.com/docs/context/rules) pages.

## Security

Hooks are code with the user's shell permissions. Keep hook scripts in reviewed repos, review changes to `.cursor/hooks.json` like code changes, and do not let a hook copy fetched text into a follow-up message as instructions. See [safety.md](safety.md).
