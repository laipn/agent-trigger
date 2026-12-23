#!/usr/bin/env python3
"""Tests for the new-task handoff recorders and stop check.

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
    "New-task handoff miss: the user gave a new task while work was already running, "
    "and the reply has no new worker link. Start a new session to finish the current "
    "work, take the new task in this session, and put the new worker chat URL in the "
    "reply. This check does not start the session."
)
WORKER = "https://cursor.com/agents/bc-new-worker"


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


class HandoffCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["TMPDIR"] = self.tmp.name
        self.cid = "conv-handoff-1"

    def tearDown(self):
        self.tmp.cleanup()

    def prompt(self, text, conversation_id=None):
        code, out, err = run_hook(
            "record_prompt.py",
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
            "record_reply.py",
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
            "new_task_handoff_stop.py",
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

    def start_running_work(self):
        self.prompt("Rebuild the cut list")
        self.reply("PLAN: rebuilding the cut list.")
        self.assertEqual(self.stop(), "")

    def test_miss_when_new_task_arrives_while_work_is_running(self):
        self.start_running_work()
        self.prompt("Also restyle the preview cards")
        self.reply("PLAN: taking the restyle in this session.")
        out = self.stop()
        data = json.loads(out)
        self.assertEqual(data["followup_message"], MISS)

    def test_no_miss_when_reply_has_a_new_worker_link(self):
        self.start_running_work()
        self.prompt("Also restyle the preview cards")
        self.reply(
            "PLAN: [Finish the cut list](%s): finishing the current work.\n"
            "Taking the restyle in this session." % WORKER
        )
        self.assertEqual(self.stop(), "")

    def test_status_question_is_not_a_new_task(self):
        self.start_running_work()
        self.prompt("What's the status?")
        self.reply("PLAN: still rebuilding the cut list.")
        self.assertEqual(self.stop(), "")

    def test_ack_is_not_a_new_task(self):
        self.start_running_work()
        self.prompt("continue")
        self.reply("PLAN: continuing the rebuild.")
        self.assertEqual(self.stop(), "")

    def test_no_miss_when_previous_work_was_done(self):
        self.prompt("Rebuild the cut list")
        self.reply("DONE: the cut list is rebuilt.")
        self.assertEqual(self.stop(), "")
        self.prompt("Also restyle the preview cards")
        self.reply("PLAN: restyling the preview cards.")
        self.assertEqual(self.stop(), "")

    def test_first_turn_is_not_a_miss(self):
        self.prompt("Rebuild the cut list")
        self.reply("PLAN: rebuilding the cut list.")
        self.assertEqual(self.stop(), "")

    def test_aborted_stop_does_not_report(self):
        self.start_running_work()
        self.prompt("Also restyle the preview cards")
        self.reply("PLAN: taking the restyle in this session.")
        self.assertEqual(self.stop(status="aborted"), "")

    def test_followup_still_missing_reports_again(self):
        self.start_running_work()
        self.prompt("Also restyle the preview cards")
        self.reply("PLAN: taking the restyle in this session.")
        first = json.loads(self.stop())
        self.assertEqual(first["followup_message"], MISS)
        self.prompt(MISS)
        self.reply("PLAN: still working on the restyle here.")
        second = json.loads(self.stop(loop_count=1))
        self.assertEqual(second["followup_message"], MISS)

    def test_followup_with_worker_link_clears_the_miss(self):
        self.start_running_work()
        self.prompt("Also restyle the preview cards")
        self.reply("PLAN: taking the restyle in this session.")
        self.assertIn("followup_message", self.stop())
        self.prompt(MISS)
        self.reply("PLAN: [Finish the cut list](%s): finishing the current work." % WORKER)
        self.assertEqual(self.stop(loop_count=1), "")

    def test_repeated_old_worker_link_is_still_a_miss(self):
        old = "https://cursor.com/agents/bc-old-worker"
        self.prompt("Rebuild the cut list")
        self.reply("PLAN: [Rebuild](%s): rebuilding." % old)
        self.assertEqual(self.stop(), "")
        self.prompt("Also restyle the preview cards")
        self.reply("PLAN: [Rebuild](%s): still on the old worker." % old)
        data = json.loads(self.stop())
        self.assertEqual(data["followup_message"], MISS)

    def test_check_does_not_start_a_session(self):
        with open(os.path.join(HOOKS, "new_task_handoff_stop.py"), encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("subprocess", source)
        self.assertNotIn("urllib", source)
        self.assertNotIn("requests", source)
        self.start_running_work()
        self.prompt("Also restyle the preview cards")
        self.reply("PLAN: taking the restyle in this session.")
        data = json.loads(self.stop())
        self.assertIn("This check does not start the session.", data["followup_message"])

    def test_docs_heading_matches_the_setup_anchor(self):
        path = os.path.join(REPO, "docs", "cursor.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## Worked example: new task while work is running", text)
        self.assertIn("templates/cursor/hooks/record_prompt.py", text)
        self.assertIn("templates/cursor/hooks/record_reply.py", text)
        self.assertIn("templates/cursor/hooks/new_task_handoff_stop.py", text)
        self.assertIn("templates/cursor/rules/new-task-handoff.mdc", text)


if __name__ == "__main__":
    unittest.main()
