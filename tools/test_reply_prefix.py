#!/usr/bin/env python3
"""Tests for the reply-prefix recorders and stop check.

Run: python3 -m unittest discover -s tools -p 'test_*.py' -v
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "templates", "cursor", "hooks")
MISS = (
    "Reply prefix miss: the user-visible reply has no prefix line. "
    "Rewrite the reply so it starts with a prefix in the form "
    "`STATUS: [Task](https://cursor.com/agents/<id>):`, using STATUS, PLAN, CHECK, "
    "EDIT, NEED YOU, CLARIFICATION, WARNING, ANSWER, FOLLOW UP, DONE, or SUMMARY. "
    "Put each prefix on its own line."
)
PREFIXED = (
    "ANSWER: [Prefix trigger](https://cursor.com/agents/bc-0f424236-f81d-50cb-900f-ac39ca6d639b):\n"
    "The reply starts with a prefix line."
)
CHECKED = (
    "CHECK: [Prefix trigger](https://cursor.com/agents/bc-0f424236-f81d-50cb-900f-ac39ca6d639b):\n"
    "The prefix check is underway."
)


def run_hook(script, payload, env):
    proc = subprocess.run(
        [sys.executable, os.path.join(HOOKS, script)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
        timeout=10,
    )
    return proc.returncode, proc.stdout, proc.stderr


class PrefixCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["TMPDIR"] = self.tmp.name
        self.env["TEMP"] = self.tmp.name
        self.env["TMP"] = self.tmp.name
        self.cid = "conv-prefix-1"

    def tearDown(self):
        self.tmp.cleanup()

    def prompt(self, text, conversation_id=None):
        code, out, err = run_hook(
            "fire_prefix.py",
            {
                "conversation_id": conversation_id or self.cid,
                "generation_id": "gen-1",
                "prompt": text,
                "hook_event_name": "beforeSubmitPrompt",
            },
            self.env,
        )
        self.assertEqual(code, 0, err)
        self.assertIn('"continue": true', out.replace("True", "true"))

    def reply(self, text, conversation_id=None):
        code, out, err = run_hook(
            "record_prefix_reply.py",
            {
                "conversation_id": conversation_id or self.cid,
                "generation_id": "gen-1",
                "text": text,
                "hook_event_name": "afterAgentResponse",
            },
            self.env,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")

    def stop(self, status="completed", loop_count=0, conversation_id=None):
        code, out, err = run_hook(
            "prefix_stop.py",
            {
                "conversation_id": conversation_id or self.cid,
                "generation_id": "gen-1",
                "status": status,
                "loop_count": loop_count,
                "hook_event_name": "stop",
            },
            self.env,
        )
        self.assertEqual(code, 0, err)
        return out

    def test_miss_when_reply_has_no_prefix(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply("Yes. I'll add a prefix trigger.")
        data = json.loads(self.stop())
        self.assertEqual(data["followup_message"], MISS)

    def test_no_miss_when_reply_starts_with_a_prefix(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply(PREFIXED)
        self.assertEqual(self.stop(), "")

    def test_no_miss_when_reply_starts_with_check(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply(CHECKED)
        self.assertEqual(self.stop(), "")

    def test_prefix_later_in_the_reply_is_still_a_miss(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply("Yes.\n" + PREFIXED)
        data = json.loads(self.stop())
        self.assertEqual(data["followup_message"], MISS)

    def test_aborted_stop_does_not_report(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply("Yes. I'll add a prefix trigger.")
        self.assertEqual(self.stop(status="aborted"), "")

    def test_followup_still_missing_reports_again(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply("Yes. I'll add a prefix trigger.")
        first = json.loads(self.stop())
        self.assertEqual(first["followup_message"], MISS)
        self.prompt(MISS)
        self.reply("Still no prefix.")
        second = json.loads(self.stop(loop_count=1))
        self.assertEqual(second["followup_message"], MISS)

    def test_followup_with_prefix_clears_the_miss(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply("Yes. I'll add a prefix trigger.")
        self.assertIn("followup_message", self.stop())
        self.prompt(MISS)
        self.reply(PREFIXED)
        self.assertEqual(self.stop(loop_count=1), "")

    def test_check_does_not_rewrite_the_reply(self):
        with open(os.path.join(HOOKS, "prefix_stop.py"), encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("subprocess", source)
        self.assertNotIn("urllib", source)
        self.assertNotIn("requests", source)
        self.prompt("Change agent-ops to demand prefixes")
        self.reply("Yes. I'll add a prefix trigger.")
        data = json.loads(self.stop())
        self.assertIn("Rewrite the reply", data["followup_message"])

    def test_same_line_prose_after_the_prefix_is_a_miss(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply(
            "ANSWER: [Prefix trigger](https://cursor.com/agents/bc-0f424236-f81d-50cb-900f-ac39ca6d639b): "
            "The sentence starts on the prefix line."
        )
        data = json.loads(self.stop())
        self.assertEqual(data["followup_message"], MISS)

    def test_placeholder_agent_link_is_a_miss(self):
        self.prompt("Change agent-ops to demand prefixes")
        self.reply("ANSWER: [Prefix trigger](https://cursor.com/agents/<id>):\nNope.")
        data = json.loads(self.stop())
        self.assertEqual(data["followup_message"], MISS)

    def test_stale_generation_reply_is_a_miss(self):
        self.prompt("Change agent-ops to demand prefixes")
        code, out, err = run_hook(
            "record_prefix_reply.py",
            {
                "conversation_id": self.cid,
                "generation_id": "gen-old",
                "text": PREFIXED,
                "hook_event_name": "afterAgentResponse",
            },
            self.env,
        )
        self.assertEqual(code, 0, err)
        data = json.loads(self.stop())
        self.assertEqual(data["followup_message"], MISS)

    def test_docs_heading_matches_the_setup_anchor(self):
        path = os.path.join(REPO, "docs", "cursor.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## Worked example: reply prefixes", text)
        self.assertIn("templates/cursor/hooks/fire_prefix.py", text)
        self.assertIn("templates/cursor/hooks/record_prefix_reply.py", text)
        self.assertIn("templates/cursor/hooks/prefix_stop.py", text)
        self.assertIn("templates/cursor/rules/reply-prefixes.mdc", text)


if __name__ == "__main__":
    unittest.main()
