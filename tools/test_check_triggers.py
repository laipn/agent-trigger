#!/usr/bin/env python3
"""Tests for check_triggers.py. Run: python3 -m unittest discover -s tools -p 'test_*.py' -v"""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_triggers as ct  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TABLE = """# Triggers

| ID | Event | Condition | Action | Enforcement |
| --- | --- | --- | --- | --- |
| branch-head-check | User message | Real user message | skill:branch-head-check | prompt only |
| session-rules | Session start | Always | rules/RULES.md#session-start | tool hook |
| before-commit | Commit | Always | tools/check.py | VCS hook |
| inline | File edit | Always | Run the doc checks | prompt only, VCS hook |
"""

SKILL = """---
name: branch-head-check
description: Trigger branch-head-check. On every user message, check the branch. Load this skill if it moved.
triggers: [branch-head-check]
---

# Branch head check

## Steps
"""


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        write(os.path.join(self.root, "triggers.md"), TABLE)
        write(os.path.join(self.root, "skills", "branch-head-check", "SKILL.md"), SKILL)
        write(os.path.join(self.root, "rules", "RULES.md"), "# Rules\n\n## Session start\n")
        write(os.path.join(self.root, "tools", "check.py"), "print('ok')\n")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--table", os.path.join(self.root, "triggers.md"),
                "--skills", os.path.join(self.root, "skills"), "--root", self.root] + list(extra)
        with redirect_stdout(out), redirect_stderr(err):
            code = ct.main(argv)
        return code, out.getvalue() + err.getvalue()


class CleanCases(Base):
    def test_clean_markdown_table(self):
        code, out = self.run_cli()
        self.assertEqual(code, 0, out)
        self.assertIn("ok: 4 trigger(s), 1 skill(s)", out)

    def test_clean_yaml_table(self):
        write(os.path.join(self.root, "triggers.md"), "# replaced")
        yaml_text = """triggers:
  - id: branch-head-check
    event: user message
    action: skill:branch-head-check
    enforcement: prompt only
  - id: session-rules
    action: "rules/RULES.md#session-start"
    enforcement: tool hook
  - id: before-commit
    action: tools/check.py
    enforcement: git hook
"""
        path = os.path.join(self.root, "triggers.yaml")
        write(path, yaml_text)
        out = io.StringIO()
        with redirect_stdout(out):
            code = ct.main(["--table", path, "--skills", os.path.join(self.root, "skills"), "--root", self.root])
        self.assertEqual(code, 0, out.getvalue())

    def test_repo_templates_and_example_are_clean(self):
        for table, skills in (("templates/AGENTS.md", "templates"), ("docs/model.md", None), ("docs/cursor.md", None)):
            argv = ["--table", os.path.join(REPO, table), "--root", REPO]
            if skills:
                argv += ["--skills", os.path.join(REPO, skills)]
            out = io.StringIO()
            with redirect_stdout(out):
                code = ct.main(argv)
            self.assertEqual(code, 0, table + ": " + out.getvalue())


class Findings(Base):
    def test_missing_skill(self):
        write(os.path.join(self.root, "triggers.md"), TABLE.replace("skill:branch-head-check", "skill:no-such-skill"))
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("missing-target: trigger 'branch-head-check'", out)
        self.assertIn("skill 'no-such-skill' not found", out)

    def test_missing_file(self):
        os.remove(os.path.join(self.root, "tools", "check.py"))
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("missing-target: trigger 'before-commit'", out)

    def test_missing_anchor(self):
        write(os.path.join(self.root, "triggers.md"), TABLE.replace("#session-start", "#no-such-heading"))
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("anchor '#no-such-heading' not found", out)

    def test_skill_claims_unknown_trigger_in_frontmatter(self):
        write(os.path.join(self.root, "skills", "other", "SKILL.md"),
              "---\nname: other\ndescription: Does things.\ntriggers:\n  - ghost-trigger\n---\n\n# Other\n")
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("unknown-trigger: skill 'other' claims trigger 'ghost-trigger'", out)

    def test_skill_claims_unknown_trigger_in_description(self):
        write(os.path.join(self.root, "skills", "desc", "SKILL.md"),
              "---\nname: desc\ndescription: Trigger stale-check. Every turn, load this skill.\n---\n\n# Desc\n")
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("claims trigger 'stale-check'", out)

    def test_skill_claims_unknown_trigger_in_comment(self):
        write(os.path.join(self.root, "skills", "c", "SKILL.md"),
              "---\nname: c\ndescription: Nothing.\n---\n\n<!-- trigger: old-trigger -->\n")
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("claims trigger 'old-trigger'", out)

    def test_missing_enforcement(self):
        write(os.path.join(self.root, "triggers.md"), TABLE.replace("| tools/check.py | VCS hook |", "| tools/check.py |  |"))
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("missing-enforcement: trigger 'before-commit'", out)
        self.assertIn("has no enforcement point", out)

    def test_unknown_enforcement(self):
        write(os.path.join(self.root, "triggers.md"), TABLE.replace("| tools/check.py | VCS hook |", "| tools/check.py | maybe later |"))
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("unknown enforcement point 'maybe later'", out)

    def test_no_enforcement_column(self):
        table = "| ID | Event | Action |\n| --- | --- | --- |\n| a | Commit | tools/check.py |\n"
        write(os.path.join(self.root, "triggers.md"), table)
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("missing-enforcement: trigger 'a'", out)

    def test_duplicate_id(self):
        write(os.path.join(self.root, "triggers.md"), TABLE + "| before-commit | Push | Always | tools/check.py | VCS hook |\n")
        code, out = self.run_cli()
        self.assertEqual(code, 1)
        self.assertIn("duplicate-id: trigger 'before-commit'", out)

    def test_table_inside_code_fence_is_ignored(self):
        fenced = "```\n| ID | Action | Enforcement |\n| --- | --- | --- |\n| fake | skill:none | |\n```\n\n"
        write(os.path.join(self.root, "triggers.md"), fenced + TABLE)
        code, out = self.run_cli()
        self.assertEqual(code, 0, out)


class InputErrors(Base):
    def test_missing_table_file(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = ct.main(["--table", os.path.join(self.root, "nope.md")])
        self.assertEqual(code, 2)

    def test_no_table_in_markdown(self):
        write(os.path.join(self.root, "triggers.md"), "# Nothing here\n")
        code, out = self.run_cli()
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
