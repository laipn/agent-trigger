#!/usr/bin/env python3
"""Tests for the open-question recorders and stop check.

Run: python3 -m unittest discover -s tools -p 'test_*.py' -v
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOKS = os.path.join(REPO, "templates", "cursor", "hooks")
MISS_PREFIX = "Open-question miss:"
QUESTION = "What type of failures and warnings remain after the type fixes?"
WORKER = "bc-b9798625-c52e-5cbe-8e1c-f01cb816ff72"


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


class OpenQuestionCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["TMPDIR"] = self.tmp.name
        self.env["TEMP"] = self.tmp.name
        self.env["TMP"] = self.tmp.name
        self.cid = "conv-open-question-1"

    def tearDown(self):
        self.tmp.cleanup()

    def prompt(self, text, conversation_id=None):
        code, out, err = run_hook(
            "fire_question.py",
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

    def tool(self, name, payload, output="", conversation_id=None):
        code, out, err = run_hook(
            "record_question_tool.py",
            {
                "conversation_id": conversation_id or self.cid,
                "generation_id": "gen-1",
                "tool_name": name,
                "tool_input": payload,
                "tool_output": output,
                "hook_event_name": "postToolUse",
            },
            self.env,
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(out, "")

    def reply(self, text, conversation_id=None):
        code, out, err = run_hook(
            "record_question_reply.py",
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

    def stop(self, status="completed", conversation_id=None):
        code, out, err = run_hook(
            "question_stop.py",
            {
                "conversation_id": conversation_id or self.cid,
                "generation_id": "gen-1",
                "status": status,
                "hook_event_name": "stop",
            },
            self.env,
        )
        self.assertEqual(code, 0, err)
        return out

    def test_miss_when_question_is_dropped(self):
        self.prompt(QUESTION)
        self.reply("PLAN: The check is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_no_miss_when_reply_answers(self):
        self.prompt(QUESTION)
        self.reply("ANSWER: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")

    def test_no_miss_when_worker_is_assigned(self):
        self.prompt(QUESTION)
        self.tool("Task", {"description": "group remaining verify failures"})
        self.reply("PLAN: A worker is grouping the remaining failures.")
        self.assertEqual(self.stop(), "")

    def test_send_to_agent_counts_as_assigned(self):
        self.prompt(QUESTION)
        self.tool(
            "CallDynamicTool",
            {
                "namespace": "cursor",
                "toolName": "SendToAgent",
                "arguments": {
                    "agent_id": WORKER,
                    "message": "Group the remaining FAIL and WARN by kind.",
                },
            },
        )
        self.reply("PLAN: The worker is grouping the remaining failures.")
        self.assertEqual(self.stop(), "")

    def test_ordinary_prompt_does_not_require_an_answer(self):
        self.prompt("Continue the rebuild.")
        self.reply("PLAN: The rebuild is still running.")
        self.assertEqual(self.stop(), "")

    def test_worker_report_is_not_a_loom_question(self):
        self.prompt("Worker %s reports: Overlay areas finished. What next?" % WORKER)
        self.reply("PLAN: Sending the next step.")
        self.assertEqual(self.stop(), "")

    def test_later_prompt_keeps_an_unanswered_question(self):
        self.prompt(QUESTION)
        self.reply("PLAN: The check is still running.")
        self.assertEqual(self.stop(status="aborted"), "")
        self.prompt("Continue the rebuild.")
        self.reply("PLAN: The rebuild is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_check_does_not_wait_or_start_a_worker(self):
        with open(os.path.join(HOOKS, "question_stop.py"), encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("subprocess", source)
        self.assertNotIn("sleep", source)
        self.assertNotIn("urllib", source)
        self.prompt(QUESTION)
        self.reply("PLAN: The check is still running.")
        data = json.loads(self.stop())
        self.assertIn("Do not wait", data["followup_message"])

    def test_acknowledgment_is_not_an_answer(self):
        self.prompt(QUESTION)
        self.reply("Yes. I'll group the remaining failures.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_plan_line_with_the_answer_counts(self):
        self.prompt(QUESTION)
        self.reply("PLAN: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")

    def test_one_answer_leaves_the_other_question_open(self):
        self.prompt("What failed? How many warnings remain?")
        self.reply("The overlay check failed.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_url_query_is_not_a_question(self):
        self.prompt("See https://example.com/search?q=angel for the clip.")
        self.reply("PLAN: The check is still running.")
        self.assertEqual(self.stop(), "")

    def test_unrelated_task_does_not_assign_the_question(self):
        self.prompt(QUESTION)
        self.tool("Task", {"description": "Continue the rebuild."})
        self.reply("PLAN: The rebuild is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_mixed_worker_report_keeps_the_loom_question(self):
        self.prompt(
            "Worker %s reports: Overlay areas finished. Loom asks: What type of failures remain?"
            % WORKER
        )
        self.reply("PLAN: The check is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_stale_lock_recovery_keeps_a_fresh_lock(self):
        sys.path.insert(0, HOOKS)
        import question_state as qs

        old_tempdir = tempfile.tempdir
        tempfile.tempdir = self.tmp.name
        try:
            path = qs.state_path(self.cid)
            lock = path + ".lock"
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(lock, "w", encoding="utf-8") as f:
                f.write("999999\n0\n")
            fd, held = qs._lock(path)
            try:
                self.assertTrue(os.path.exists(held))
                with open(held, encoding="utf-8") as f:
                    token = f.read()
                self.assertTrue(token.startswith(str(os.getpid())))
            finally:
                qs._unlock(fd, held)
            self.assertFalse(os.path.exists(lock))

            with open(lock, "w", encoding="utf-8") as f:
                f.write("%s\n%s\n" % (os.getpid(), time.time()))
            with self.assertRaises(OSError):
                qs._lock(path)
            self.assertTrue(os.path.exists(lock))
            os.remove(lock)
        finally:
            tempfile.tempdir = old_tempdir

    def test_docs_heading_matches_the_setup_anchor(self):
        path = os.path.join(REPO, "docs", "cursor.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## Worked example: open question", text)
        self.assertIn("templates/cursor/hooks/fire_question.py", text)
        self.assertIn("templates/cursor/hooks/record_question_tool.py", text)
        self.assertIn("templates/cursor/hooks/question_stop.py", text)
        self.assertIn("templates/cursor/rules/open-question.mdc", text)


if __name__ == "__main__":
    unittest.main()
