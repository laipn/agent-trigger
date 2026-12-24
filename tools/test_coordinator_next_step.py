#!/usr/bin/env python3
"""Tests for the coordinator next-step recorders and stop check.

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
WORKER = "bc-b9798625-c52e-5cbe-8e1c-f01cb816ff72"
MISS_PREFIX = "Coordinator next-step miss:"
REPORT = (
    "Worker %s reports: Overlay areas finished. The Bratty Mage task is unfinished."
    % WORKER
)
NOTICE = "STATUS: Bratty Mage worker reported overlay finished. Next step is Roleplay stream."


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


class NextStepCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = os.environ.copy()
        self.env["TMPDIR"] = self.tmp.name
        self.env["TEMP"] = self.tmp.name
        self.env["TMP"] = self.tmp.name
        self.cid = "conv-next-step-1"

    def tearDown(self):
        self.tmp.cleanup()

    def prompt(self, text, conversation_id=None):
        code, out, err = run_hook(
            "fire_next_step.py",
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
            "record_next_step_tool.py",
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
            "record_next_step_reply.py",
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
            "next_step_stop.py",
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

    def test_miss_when_unfinished_report_has_only_a_notice(self):
        self.prompt(REPORT)
        self.reply(NOTICE)
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        self.assertIn(WORKER, data["followup_message"])

    def test_no_miss_when_next_step_was_sent(self):
        self.prompt(REPORT)
        self.tool("SendToAgent", {"agent_id": WORKER, "message": "Next step: Roleplay stream."})
        self.reply(NOTICE)
        self.assertEqual(self.stop(), "")

    def test_calldynamictool_send_counts_as_the_next_step(self):
        self.prompt(REPORT)
        self.tool(
            "CallDynamicTool",
            {
                "namespace": "cursor",
                "toolName": "SendToAgent",
                "arguments": {
                    "agent_id": WORKER,
                    "message": "Next step: Roleplay stream.",
                },
            },
        )
        self.reply(NOTICE)
        self.assertEqual(self.stop(), "")

    def test_message_naming_another_worker_does_not_count_as_sent(self):
        other = "bc-0f424236-f81d-50cb-900f-ac39ca6d639b"
        self.prompt(
            "Worker %s reports: unfinished. Worker %s reports: unfinished."
            % (WORKER, other)
        )
        self.tool(
            "SendToAgent",
            {
                "agent_id": WORKER,
                "message": "Next step. Also see worker %s." % other,
            },
        )
        self.reply(NOTICE)
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        self.assertIn(other, data["followup_message"])
        self.assertNotIn(WORKER, data["followup_message"].split("Unfinished workers:")[-1])

    def test_finished_report_does_not_require_a_next_step(self):
        self.prompt("Worker %s reports: DONE: the task is finished." % WORKER)
        self.reply("The worker finished.")
        self.assertEqual(self.stop(), "")

    def test_aborted_stop_does_not_report(self):
        self.prompt(REPORT)
        self.reply(NOTICE)
        self.assertEqual(self.stop(status="aborted"), "")

    def test_followup_still_missing_reports_again(self):
        self.prompt(REPORT)
        self.reply(NOTICE)
        first = json.loads(self.stop())
        self.assertTrue(first["followup_message"].startswith(MISS_PREFIX))
        self.prompt(first["followup_message"])
        self.reply(NOTICE)
        second = json.loads(self.stop(loop_count=1))
        self.assertTrue(second["followup_message"].startswith(MISS_PREFIX))

    def test_followup_with_sent_next_step_clears_the_miss(self):
        self.prompt(REPORT)
        self.reply(NOTICE)
        data = json.loads(self.stop())
        self.prompt(data["followup_message"])
        self.tool("SendToAgent", {"agent_id": WORKER, "message": "Next step: Roleplay stream."})
        self.reply("Sent the next step.")
        self.assertEqual(self.stop(loop_count=1), "")

    def test_ordinary_prompt_does_not_require_a_next_step(self):
        self.prompt("What is the Angel verify count?")
        self.reply("The check is still running.")
        self.assertEqual(self.stop(), "")

    def test_check_does_not_send_the_next_step(self):
        with open(os.path.join(HOOKS, "next_step_stop.py"), encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("subprocess", source)
        self.assertNotIn("urllib", source)
        self.assertNotIn("requests", source)
        self.prompt(REPORT)
        self.reply(NOTICE)
        data = json.loads(self.stop())
        self.assertIn("Send each unfinished linked worker", data["followup_message"])

    def test_mixed_reports_classify_each_worker(self):
        other = "bc-0f424236-f81d-50cb-900f-ac39ca6d639b"
        self.prompt(
            "Worker %s reports: DONE: the task is finished. "
            "Worker %s reports: the task is unfinished."
            % (WORKER, other)
        )
        self.reply(NOTICE)
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        self.assertIn(other, data["followup_message"])
        self.assertNotIn(WORKER, data["followup_message"].split("Unfinished workers:")[-1])

    def test_later_ordinary_prompt_keeps_an_outstanding_obligation(self):
        self.prompt(REPORT)
        self.reply(NOTICE)
        self.assertEqual(self.stop(status="aborted"), "")
        self.prompt("What is the Angel verify count?")
        self.reply("The check is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        self.assertIn(WORKER, data["followup_message"])

    def test_sent_worker_is_not_asked_again_after_another_report(self):
        other = "bc-0f424236-f81d-50cb-900f-ac39ca6d639b"
        self.prompt(REPORT)
        self.tool("SendToAgent", {"agent_id": WORKER, "message": "Next step: Roleplay stream."})
        self.reply(NOTICE)
        self.assertEqual(self.stop(), "")
        self.prompt("Worker %s reports: the task is unfinished." % other)
        self.tool("SendToAgent", {"agent_id": other, "message": "Next step: continue."})
        self.reply(NOTICE)
        self.assertEqual(self.stop(), "")

    def test_tool_result_report_requires_a_next_step(self):
        self.prompt("Continue the rebuild.")
        self.tool("Read", {"path": "report.txt"}, output=REPORT)
        self.reply(NOTICE)
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        self.assertIn(WORKER, data["followup_message"])

    def test_launched_worker_does_not_require_a_later_next_step(self):
        other = "bc-0f424236-f81d-50cb-900f-ac39ca6d639b"
        self.prompt("Start the rebuild.")
        self.tool("Task", {"description": "rebuild"}, output="Started %s" % WORKER)
        self.reply("Started the worker.")
        self.assertEqual(self.stop(), "")
        self.prompt("Worker %s reports: the task is unfinished." % other)
        self.tool("SendToAgent", {"agent_id": other, "message": "Next step: continue."})
        self.reply(NOTICE)
        self.assertEqual(self.stop(), "")

    def test_done_marker_with_following_text_counts_as_finished(self):
        self.prompt("Worker %s reports: DONE: archive delivered." % WORKER)
        self.reply("The worker finished.")
        self.assertEqual(self.stop(), "")

    def test_docs_heading_matches_the_setup_anchor(self):
        path = os.path.join(REPO, "docs", "cursor.md")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## Worked example: coordinator next step", text)
        self.assertIn("templates/cursor/hooks/fire_next_step.py", text)
        self.assertIn("templates/cursor/hooks/record_next_step_tool.py", text)
        self.assertIn("templates/cursor/hooks/next_step_stop.py", text)
        self.assertIn("templates/cursor/rules/coordinator-next-step.mdc", text)


if __name__ == "__main__":
    unittest.main()
