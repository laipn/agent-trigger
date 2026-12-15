# Templates

- [SKILL.md](SKILL.md): a skill with a trigger line in its description and the steps in its body. Copy it to your skills folder, for example `.claude/skills/branch-head-check/SKILL.md`.
- [AGENTS.md](AGENTS.md): a trigger table for `triggers.md` or an AGENTS.md section.
- [claude-code-settings.json](claude-code-settings.json): Claude Code hooks. Copy to `.claude/settings.json`.
- [claude-code-branch-head-check.sh](claude-code-branch-head-check.sh): a `UserPromptSubmit` hook script that reports a moved branch head.
- [cursor-hooks.json](cursor-hooks.json): Cursor hooks. Copy to `.cursor/hooks.json`.

Hook scripts must be executable (`chmod +x`). Review them before you enable them.
