# Templates

- [SKILL.md](SKILL.md): a skill with a trigger line in its description and the steps in its body. Copy it to your skills folder, for example `.claude/skills/branch-head-check/SKILL.md`.
- [AGENTS.md](AGENTS.md): a trigger table for `triggers.md` or an AGENTS.md section.
- [claude-code-settings.json](claude-code-settings.json): Claude Code hooks. Copy to `.claude/settings.json`.
- [claude-code-branch-head-check.sh](claude-code-branch-head-check.sh): a `UserPromptSubmit` hook script that reports a moved branch head.
- [cursor-hooks.json](cursor-hooks.json): Cursor hooks. Copy to `.cursor/hooks.json`.
- [cursor/](cursor/): a Cursor rule with `globs`, a `hooks.json` with `afterFileEdit` and `stop` hooks, and the two Python hook scripts, for the edit checks of a rule doc. Also an always-on rule, recorders and a `stop` hook for a missed new-task handoff, an always-on rule, recorders and a `stop` hook for reply prefixes, an always-on rule, recorders and a `stop` hook for a coordinator next step, and an always-on rule, recorders, a `stop` hook, and a 5-minute tick for an open question. See [docs/cursor.md](../docs/cursor.md).

Hook scripts must be executable (`chmod +x`). Review them before you enable them.
