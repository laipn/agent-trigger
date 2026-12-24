#!/usr/bin/env python3
"""Tests for the open-question recorders, tick, and stop check.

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
DUMP_PREFIX = "Open questions:"
QUESTION = "What type of failures and warnings remain after the type fixes?"
WORKER = "bc-b9798625-c52e-5cbe-8e1c-f01cb816ff72"


def run_hook(script, payload, env, args=None):
    cmd = [sys.executable, os.path.join(HOOKS, script)]
    if args:
        cmd.extend(args)
    proc = subprocess.run(
        cmd,
        input=json.dumps(payload) if payload is not None else "",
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
        self.env["OPEN_QUESTION_CHECK_S"] = "300"
        self.env["OPEN_QUESTION_DUMP_S"] = "3600"
        self.env["OPEN_QUESTION_DONE_S"] = "3600"
        self.cid = "conv-open-question-1"

    def tearDown(self):
        self.tmp.cleanup()

    def prompt(self, text, conversation_id=None, generation_id="gen-1"):
        code, out, err = run_hook(
            "fire_question.py",
            {
                "conversation_id": conversation_id or self.cid,
                "generation_id": generation_id,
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

    def tick(self, conversation_id=None):
        code, out, err = run_hook(
            "question_tick.py",
            None,
            self.env,
            args=["--conversation-id", conversation_id or self.cid],
        )
        self.assertEqual(code, 0, err)
        return out

    def load_state(self):
        sys.path.insert(0, HOOKS)
        import question_state as qs

        old_tempdir = tempfile.tempdir
        tempfile.tempdir = self.tmp.name
        try:
            return qs.load_state(self.cid), qs
        finally:
            tempfile.tempdir = old_tempdir

    def save_state(self, state):
        sys.path.insert(0, HOOKS)
        import question_state as qs

        old_tempdir = tempfile.tempdir
        tempfile.tempdir = self.tmp.name
        try:
            path = qs.state_path(self.cid)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(state, f)
        finally:
            tempfile.tempdir = old_tempdir

    def test_miss_when_question_is_dropped(self):
        self.prompt(QUESTION)
        self.reply("PLAN: The check is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_no_miss_when_reply_answers(self):
        self.prompt(QUESTION)
        self.reply("ANSWER: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")

    def test_no_miss_when_worker_is_forked_for_the_answer(self):
        self.prompt(QUESTION)
        self.tool("Task", {"description": "Answer the remaining verify failures question"})
        self.reply("PLAN: A worker is answering the remaining failures question.")
        self.assertEqual(self.stop(), "")

    def test_send_to_agent_does_not_count_as_being_answered(self):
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
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_status_underway_is_not_an_answer(self):
        self.prompt("Are you outperforming the body-tracking at finding faces?")
        self.reply(
            "STATUS: [Face check](https://cursor.com/agents/%s):\n"
            "Checking whether face finding outperformed body tracking."
            % WORKER
        )
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        self.assertIn("underway", data["followup_message"])

    def test_status_with_the_answer_counts(self):
        self.prompt("Are you outperforming the body-tracking at finding faces?")
        self.reply(
            "STATUS: [Face check](https://cursor.com/agents/%s):\n"
            "No. The reframe used the same face boxes as body tracking."
            % WORKER
        )
        self.assertEqual(self.stop(), "")

    def test_ordinary_prompt_does_not_require_an_answer(self):
        self.prompt("Continue the rebuild.")
        self.reply("PLAN: The rebuild is still running.")
        self.assertEqual(self.stop(), "")

    def test_worker_report_is_not_a_user_question(self):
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
        with open(os.path.join(HOOKS, "question_tick.py"), encoding="utf-8") as f:
            tick = f.read()
        self.assertNotIn("subprocess", tick)
        self.assertNotIn("sleep", tick)
        self.prompt(QUESTION)
        self.reply("PLAN: The check is still running.")
        data = json.loads(self.stop())
        self.assertIn("Do not wait", data["followup_message"])
        self.assertIn("Fork a worker", data["followup_message"])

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

    def test_unrelated_task_does_not_mark_the_question_being_answered(self):
        self.prompt(QUESTION)
        self.tool("Task", {"description": "Continue the rebuild."})
        self.reply("PLAN: The rebuild is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_mixed_worker_report_keeps_the_user_question(self):
        self.prompt(
            "Worker %s reports: Overlay areas finished. Loom asks: What type of failures remain?"
            % WORKER
        )
        self.reply("PLAN: The check is still running.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_worker_report_can_answer_a_recorded_question(self):
        self.prompt("Are you outperforming the body-tracking at finding faces?")
        self.tool(
            "Task",
            {"description": "Answer whether face finding outperformed body tracking"},
            output="started %s" % WORKER,
        )
        self.prompt(
            "Worker %s reports: No. The reframe used the same face boxes as body tracking."
            % WORKER,
        )
        self.reply("STATUS: The worker report is in.")
        self.assertEqual(self.stop(), "")

    def test_stalled_fork_becomes_unanswered_after_five_minutes(self):
        self.env["OPEN_QUESTION_CHECK_S"] = "1"
        self.prompt(QUESTION)
        self.tool(
            "Task",
            {"description": "Answer the remaining failures question"},
            output="started %s" % WORKER,
        )
        self.reply("PLAN: A worker is answering the remaining failures question.")
        self.assertEqual(self.stop(), "")
        state, _qs = self.load_state()
        for item in state.get("tasks") or []:
            item["forked_at"] = time.time() - 5
            item["status"] = "being_answered"
        self.save_state(state)
        data = json.loads(self.tick())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_hourly_dump_skips_an_identical_list(self):
        self.env["OPEN_QUESTION_DUMP_S"] = "1"
        self.prompt(QUESTION)
        self.tool("Task", {"description": "Answer the remaining failures question"})
        self.reply("PLAN: A worker is answering the remaining failures question.")
        self.assertEqual(self.stop(), "")
        state, _qs = self.load_state()
        state["dump_started_at"] = time.time() - 5
        self.save_state(state)
        first = json.loads(self.tick())
        self.assertIn(DUMP_PREFIX, first["followup_message"])
        self.assertIn(QUESTION, first["followup_message"])
        second = self.tick()
        self.assertEqual(second, "")

    def test_hourly_dump_runs_when_the_list_changes(self):
        self.env["OPEN_QUESTION_DUMP_S"] = "1"
        self.prompt(QUESTION)
        self.tool("Task", {"description": "Answer the remaining failures question"})
        self.reply("PLAN: A worker is answering the remaining failures question.")
        self.assertEqual(self.stop(), "")
        state, _qs = self.load_state()
        state["dump_started_at"] = time.time() - 5
        self.save_state(state)
        first = json.loads(self.tick())
        self.assertIn(QUESTION, first["followup_message"])
        self.prompt("How many warnings remain?")
        self.tool("Task", {"description": "Answer how many warnings remain"})
        self.reply("PLAN: A worker is answering the warnings question.")
        self.stop()
        state, _qs = self.load_state()
        state["last_dump_at"] = time.time() - 5
        self.save_state(state)
        later = json.loads(self.tick())
        self.assertIn("How many warnings remain?", later["followup_message"])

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
        self.assertIn("templates/cursor/hooks/question_tick.py", text)
        self.assertIn("templates/cursor/rules/open-question.mdc", text)
        self.assertIn("every hour", text)
        self.assertIn("tracked task", text)
        self.assertIn("un-Done", text)
        self.assertNotIn(".cursor/open-questions.md", text)
        self.assertNotIn("Remove it once a reply actually answers it", text)

    def test_answered_question_stays_as_a_tracked_task(self):
        self.prompt(QUESTION)
        self.reply("ANSWER: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")
        state, _qs = self.load_state()
        self.assertNotIn("questions", state)
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], "answered")
        self.assertIn(QUESTION, tasks[0]["text"])

    def test_chain_on_the_same_point_is_one_task(self):
        self.prompt(
            "Are you outperforming the body-tracking at finding faces? "
            "Did face finding beat body tracking?"
        )
        state, _qs = self.load_state()
        self.assertNotIn("questions", state)
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        chain = tasks[0].get("chain") or []
        self.assertEqual(len(chain), 2)
        self.assertIn("Are you outperforming the body-tracking at finding faces?", chain)
        self.assertIn("Did face finding beat body tracking?", chain)

    def test_unrelated_questions_are_separate_tasks(self):
        self.prompt("What failed? How many warnings remain?")
        state, _qs = self.load_state()
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 2)
        texts = [item.get("text") for item in tasks]
        self.assertIn("What failed?", texts)
        self.assertIn("How many warnings remain?", texts)

    def test_answered_task_moves_to_done_after_an_hour(self):
        self.env["OPEN_QUESTION_DONE_S"] = "1"
        self.prompt(QUESTION)
        self.reply("ANSWER: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")
        state, _qs = self.load_state()
        for item in state.get("tasks") or []:
            item["answered_at"] = time.time() - 5
            item["status"] = "answered"
        self.save_state(state)
        self.assertEqual(self.tick(), "")
        state, _qs = self.load_state()
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], "done")

    def test_follow_up_keeps_an_answered_task_open(self):
        self.env["OPEN_QUESTION_DONE_S"] = "1"
        self.prompt(QUESTION)
        self.reply("ANSWER: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")
        self.prompt("What type of failures remain after those type fixes?")
        state, _qs = self.load_state()
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], "unanswered")
        self.assertIn(QUESTION, tasks[0].get("chain") or [tasks[0]["text"]])
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_loom_asking_about_an_old_question_undones_the_same_task(self):
        self.env["OPEN_QUESTION_DONE_S"] = "1"
        self.prompt(QUESTION)
        self.reply("ANSWER: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")
        state, _qs = self.load_state()
        for item in state.get("tasks") or []:
            item["answered_at"] = time.time() - 5
            item["status"] = "answered"
        self.save_state(state)
        self.tick()
        state, _qs = self.load_state()
        self.assertEqual((state.get("tasks") or [])[0]["status"], "done")
        self.prompt("Loom asks: What type of failures and warnings remain after the type fixes?")
        state, _qs = self.load_state()
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], "unanswered")
        self.assertIn(QUESTION, tasks[0].get("chain") or [tasks[0]["text"]])
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))

    def test_partial_chain_answer_leaves_the_task_open(self):
        self.prompt(
            "Are you outperforming the body-tracking at finding faces? "
            "Did face finding beat body tracking?"
        )
        self.reply("ANSWER: Face finding used the same boxes.")
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        state, _qs = self.load_state()
        self.assertEqual((state.get("tasks") or [])[0]["status"], "unanswered")

    def test_shared_word_does_not_group_distinct_questions(self):
        self.prompt("What failed in the overlay check? How many overlay warnings remain?")
        state, _qs = self.load_state()
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 2)

    def test_unrecorded_question_is_a_miss(self):
        self.prompt(QUESTION)
        state, _qs = self.load_state()
        state["tasks"] = []
        state["last_asked"] = [QUESTION]
        self.save_state(state)
        data = json.loads(self.stop())
        self.assertTrue(data["followup_message"].startswith(MISS_PREFIX))
        self.assertIn(QUESTION, data["followup_message"])

    def test_redelivered_prompt_does_not_reopen_an_answered_task(self):
        self.prompt(QUESTION, generation_id="gen-1")
        self.reply("ANSWER: Overlay gaps remain. Track names are agent logic.")
        self.assertEqual(self.stop(), "")
        self.prompt(QUESTION, generation_id="gen-1")
        state, _qs = self.load_state()
        self.assertEqual((state.get("tasks") or [])[0]["status"], "answered")
        self.assertEqual(self.stop(), "")

    def test_legacy_questions_merge_into_tasks(self):
        self.prompt(QUESTION)
        state, qs = self.load_state()
        state["questions"] = ["How many warnings remain?"]
        self.save_state(state)
        self.prompt("Continue the rebuild.")
        state, _qs = self.load_state()
        texts = []
        for item in state.get("tasks") or []:
            texts.extend(item.get("chain") or [item.get("text")])
        self.assertTrue(any(QUESTION in (text or "") for text in texts))
        self.assertTrue(any("How many warnings remain?" in (text or "") for text in texts))
        self.assertNotIn("questions", state)

    def test_duplicate_matching_tasks_are_merged(self):
        self.prompt(QUESTION)
        state, _qs = self.load_state()
        first = dict((state.get("tasks") or [])[0])
        second = dict(first)
        second["text"] = QUESTION
        second["chain"] = [QUESTION]
        state["tasks"] = [first, second]
        self.save_state(state)
        self.prompt(QUESTION, generation_id="gen-2")
        state, _qs = self.load_state()
        tasks = state.get("tasks") or []
        self.assertEqual(len(tasks), 1)
        self.assertIn(QUESTION, tasks[0].get("chain") or [tasks[0]["text"]])

    def test_bridging_question_merges_matching_groups(self):
        sys.path.insert(0, HOOKS)
        import question_state as qs

        groups = qs.group_same_point([
            "alpha bravo charlie delta?",
            "echo foxtrot golf hotel?",
            "alpha bravo echo foxtrot?",
        ])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 3)

    def test_nonfinite_done_interval_uses_the_default(self):
        sys.path.insert(0, HOOKS)
        import question_state as qs

        self.env["OPEN_QUESTION_DONE_S"] = "nan"
        old = os.environ.get("OPEN_QUESTION_DONE_S")
        os.environ["OPEN_QUESTION_DONE_S"] = "nan"
        try:
            self.assertEqual(qs.done_interval_s(), 3600.0)
        finally:
            if old is None:
                os.environ.pop("OPEN_QUESTION_DONE_S", None)
            else:
                os.environ["OPEN_QUESTION_DONE_S"] = old


if __name__ == "__main__":
    unittest.main()
