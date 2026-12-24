# agent-trigger

Infrastructure for prompt triggers. A prompt trigger makes an AI agent run a set of instructions when an event happens, such as a user message, a file edit, a commit or a session start.

The repo is mostly documentation. It defines a small model, describes three ways to wire triggers into an agent, and ships one optional checker that compares a trigger table with the skills that implement it.

## Contents

- [docs/model.md](docs/model.md): the event, condition, trigger and action model, enforcement points, and an example trigger table.
- [docs/description-injection.md](docs/description-injection.md): putting a trigger line in a skill description, with a worked example.
- [docs/prompt-hooks.md](docs/prompt-hooks.md): deterministic hooks in Claude Code, Cursor and Codex, and always-on rule files.
- [docs/cursor.md](docs/cursor.md): Cursor rules and hooks, the enforcement level each gives a trigger, a worked example for the edit checks of a rule doc, a stop check for a new task while work is running, a stop check for reply prefixes, a stop check for a coordinator next step, and a stop check for an open question with a 5-minute tick and an hourly dump.
- [docs/safety.md](docs/safety.md): risks of self-updating instructions and rules for limiting them.
- [docs/faq.md](docs/faq.md): answers to "why not just…?" questions about these choices.
- [templates/](templates/): a skill template, an AGENTS.md trigger table, hook configs for Claude Code and Cursor, and a Cursor rule and hook scripts for edit checks.
- [tools/check_triggers.py](tools/check_triggers.py): checks that a trigger table and a skills folder agree.
- [hooks/pre-commit](hooks/pre-commit) and [.github/workflows/check-triggers.yml](.github/workflows/check-triggers.yml): run the checker before a commit and in CI.
- `AGENTS.md` and `.cursor/`: the agent-ops rules plus Cursor always-on rules and command hooks for reply prefixes, question tracking, keep working, coordinator next step, and new-task handoff. A worker that clones this repo loads those files. Cursor has no timer hook, so a background loop runs the five-minute question tick while the machine stays up.

## Quick start

1. List your triggers in a table. Copy [templates/AGENTS.md](templates/AGENTS.md) to `triggers.md` in your project and edit it. Give every trigger an enforcement point.
2. Pick an enforcement point for each trigger. See the table below.
3. Implement each trigger:
   - For a tool hook, copy the config from [templates/claude-code-settings.json](templates/claude-code-settings.json) or [templates/cursor-hooks.json](templates/cursor-hooks.json). For Cursor edit checks, the new-task handoff stop check, the reply-prefix stop check, the coordinator next-step stop check, and the open-question stop check with its 5-minute tick, see the rules and hooks in [templates/cursor/](templates/cursor/) and [docs/cursor.md](docs/cursor.md).
   - For a prompt-only trigger in a harness with skills, copy [templates/SKILL.md](templates/SKILL.md) and put the trigger line in its description.
   - For an always-on rule file, add the trigger table to AGENTS.md, CLAUDE.md or a Cursor rule.
4. Run the checker:

   ```sh
   python3 tools/check_triggers.py --table triggers.md --skills .claude/skills --root .
   ```

5. Optionally install the pre-commit hook:

   ```sh
   cp hooks/pre-commit .git/hooks/pre-commit && chmod +x .git/hooks/pre-commit
   ```

   The hook runs only when `triggers.md` exists in the repo root. Set `TRIGGER_TABLE` and `SKILLS_DIR` to use other paths.

## When to use which approach

| Approach | Use it when | Strength | Weakness |
| --- | --- | --- | --- |
| Tool hook | The harness runs hooks (Claude Code, Cursor, Codex) | Runs every time, without relying on the model | It is code with shell access. Config differs per harness |
| VCS hook or CI | The event is a commit, push or pull request, and the check can run outside the agent | Runs every time, and can block the commit or merge | Only covers version control events |
| File watcher | The event is a file change and the harness or OS can watch files | Catches changes made by any process | Needs a watcher that is running |
| Always-on rule file | The instruction is short and should be in context every turn | Simple, and loaded by the harness | Uses context every turn. The model can still skip it |
| Description injection | The harness has skills and no hooks, or the trigger must work across harnesses | Portable across skill-based harnesses | Depends on the model loading the skill body |

Recommendation: use hooks where the harness has them. Use description injection as the portable fallback. Use a VCS hook or CI when the event is a commit and the action can be checked by a script.

A prompt-only trigger is a request to the model. Nothing catches it when the model forgets. Pair it with a scripted check where you can, so a missed trigger gets reported.

## Checker

`tools/check_triggers.py` uses only the Python standard library. It reads a trigger table (Markdown or a small YAML subset) and a skills folder. It reports:

- a trigger whose action does not match any skill or action anchor
- a skill that claims a trigger missing from the table
- a trigger with no enforcement point, or an unknown one

Run its tests:

```sh
python3 -m unittest discover -s tools -p 'test_*.py' -v
```

## License

MIT. See [LICENSE](LICENSE).
