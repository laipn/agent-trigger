# Triggers

Copy this table into your project's `triggers.md`, or into AGENTS.md under a "Triggers" heading. Keep one row per trigger. The checker reads the ID, Action and Enforcement columns.

The Action column names a skill (`skill:<name>`), a file, or a file with an anchor (`path/to/file.md#heading`). The Enforcement column is one or more of: `prompt only`, `tool hook`, `file watcher`, `VCS hook`.

| ID | Event | Condition | Action | Enforcement |
| --- | --- | --- | --- | --- |
| branch-head-check | User message | The message is a real user message | skill:branch-head-check | prompt only |
| session-rules | Session start | Always | templates/AGENTS.md#triggers | tool hook |
| before-commit | Commit | `triggers.md` exists | tools/check_triggers.py | VCS hook |

On every turn with a real user message, check this table before replying. When a row's event and condition hold, run its action, reading the linked skill or rule fresh.
