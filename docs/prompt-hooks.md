# Prompt hooks

A hook is a script or command that the harness runs at a fixed point in its lifecycle. Some hooks can add text to the model's context. Some can block an action. Hooks run every time the event happens. They do not depend on the model choosing to act.

This page describes the hooks that matter for triggers in Claude Code, Cursor and Codex, based on their docs as of December 2026. Hook APIs change, so check the linked docs before relying on a field.

## Claude Code

Docs: [Hooks reference](https://code.claude.com/docs/en/hooks).

Hooks are set under `"hooks"` in a settings file, such as `.claude/settings.json` for a project or `~/.claude/settings.json` for a user. Each event holds matcher groups, and each group holds handlers of type `command`, `http`, `mcp_tool`, `prompt` or `agent`.

| Event | When it fires | Trigger use |
| --- | --- | --- |
| `SessionStart` | A session starts or resumes | Add context at the start of the conversation |
| `UserPromptSubmit` | A prompt is submitted, before Claude processes it | Add context next to every prompt, or block the prompt |
| `PreToolUse` | Before a tool call | Block, ask about, or change a tool call. Can add context |
| `PostToolUse` | After a tool call succeeds | Add context next to the tool result, for example after a file edit |
| `FileChanged` | A watched file changes on disk, whoever changed it | React to file edits made outside the agent's tools |

How hooks add context:

- A hook returns JSON with `hookSpecificOutput.additionalContext`. Claude Code inserts the text as a system reminder at the point where the hook fired.
- On `UserPromptSubmit` and `SessionStart`, plain-text stdout is also added as context.
- A `UserPromptSubmit` hook blocks the prompt with `"decision": "block"` or by exiting with code 2.
- A `PreToolUse` hook denies a call with `hookSpecificOutput.permissionDecision` set to `"deny"`.
- By default, most hook failures and timeouts let the action continue. Set `onFailure: "block"` where a failed hook should stop the action.

The docs suggest writing injected text as factual statements, such as "The current branch head is abc1234", rather than as out-of-band commands, because command-like text can trip prompt-injection defenses. They also note that text injected mid-session is replayed from the transcript on resume, so values such as commit SHAs can go stale.

Example: [templates/claude-code-settings.json](../templates/claude-code-settings.json).

## Cursor

Docs: [Hooks](https://cursor.com/docs/agent/hooks).

Hooks are set in `hooks.json` with `"version": 1`, at `.cursor/hooks.json` for a project or `~/.cursor/hooks.json` for a user. Hook scripts get JSON on stdin and return JSON on stdout.

| Event | When it fires | Trigger use |
| --- | --- | --- |
| `sessionStart` | A new conversation is created | Return `additional_context` to add it to the initial context. Runs without waiting for a response |
| `beforeSubmitPrompt` | After the user sends, before the request | Return `"continue": false` to block the prompt. The documented output has no field for adding context |
| `afterFileEdit` | After the agent edits a file | Run a check or formatter on the edited file |
| `preToolUse` / `postToolUse` | Before or after any tool call | `preToolUse` can deny a call. `postToolUse` can return `additional_context` |
| `stop` | The agent loop ends | Return `followup_message` to continue automatically |

Because `beforeSubmitPrompt` cannot add context, a per-turn check in Cursor is better done by a `sessionStart` hook plus a rule that tells the agent to re-check, or by having the check run elsewhere and report its result.

Example: [templates/cursor-hooks.json](../templates/cursor-hooks.json).

For Cursor rules, the enforcement level of each trigger, a worked example with an `afterFileEdit` hook and a `stop` hook, a stop check for a new task while work is running, a stop check for reply prefixes, a stop check for a coordinator next step, and a stop check for an open question with a 5-minute tick and an hourly dump, see [cursor.md](cursor.md).

## Codex

Docs: [Hooks](https://developers.openai.com/codex/hooks).

Codex reads `hooks.json` from the user folder (`~/.codex/hooks.json`), from trusted projects (`.codex/hooks.json`) and from system locations. Hooks can also be declared inline under `[hooks]` in `config.toml`. The config shape matches Claude Code's: events, matcher groups and handlers.

- `SessionStart` and `UserPromptSubmit` add plain-text stdout, or `hookSpecificOutput.additionalContext`, as extra developer context.
- `UserPromptSubmit` can block the prompt with `"decision": "block"` or exit code 2.
- `PreToolUse` and `PostToolUse` run around tool calls.
- Non-managed hooks must be reviewed and trusted before they run. Codex tracks trust by the hook's hash, so a changed hook needs review again.

Codex also reads [AGENTS.md](https://agents.md/) as project instructions. AGENTS.md is always-on text, not a hook.

## Always-on rule files

Always-on rule files sit between hooks and skills. The harness loads them into context every session, so the trigger text is always present. The model still decides whether to follow it.

- **AGENTS.md**: a plain Markdown file at the repo root, read by many coding agents ([agents.md](https://agents.md/)).
- **CLAUDE.md**: loaded by Claude Code at launch from the working directory and its parents ([Claude Code memory docs](https://code.claude.com/docs/en/memory)). By default Claude Code reads AGENTS.md only when no CLAUDE.md is found.
- **Cursor rules**: `.mdc` files in `.cursor/rules/` with `alwaysApply: true` in the frontmatter are included in every chat session ([Cursor rules docs](https://cursor.com/docs/context/rules)). Cursor also reads AGENTS.md.

Use an always-on file for a short trigger table that tells the agent which events to watch and where to read the steps. Keep it short, because it uses context every turn. See [templates/AGENTS.md](../templates/AGENTS.md).

## Hooks compared with prompt-only triggers

| | Hooks | Always-on rule files | Description injection |
| --- | --- | --- | --- |
| Runs without the model deciding | Yes | Loaded yes, followed no | No |
| Portable across harnesses | No, each harness differs | Mostly, for AGENTS.md | Yes, across skill-based harnesses |
| Security surface | Code with shell access | Text | Text |

## Security

Hooks are code. A command hook runs with the user's shell permissions and can read files, use the network and change the system. A hook config that arrives with a cloned repo, a plugin or a skill can run commands the user did not write.

- Keep hook scripts in reviewed repos, and review changes to hook configs like code changes.
- Keep hooks small. Have them read state and print a short message. Avoid network calls.
- Do not let a hook copy fetched content into the model's context as instructions.
- Check what a harness does when a hook fails. Many hooks fail open by default.

See [safety.md](safety.md).

## Recommendation

Use hooks where the harness has them. Use description injection as the portable fallback for harnesses without hooks, or for triggers that must work across harnesses. Use an always-on rule file for short triggers that should be visible every turn.
