"""beforeSubmitPrompt hook: record a worker report for the next-step check.

Cursor sends the prompt as JSON on stdin. This hook records unfinished linked
workers from a worker report. It does not block the prompt.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import next_step_state as ns  # noqa: E402


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        print(json.dumps({"continue": True}))
        return 0
    prompt = event.get("prompt") or ""
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")

    def mutate(state):
        followup = ns.is_followup_prompt(prompt)
        pending = bool(state.get("pending_miss"))
        state["generation_id"] = generation_id
        state["followup"] = followup or pending
        if followup:
            state["pending_miss"] = True
            return
        state["sent"] = []
        state.pop("last_reply", None)
        if ns.is_worker_report(prompt):
            linked = list(state.get("linked") or [])
            unfinished = list(state.get("unfinished") or [])
            for worker in ns.worker_ids(prompt):
                if worker not in linked:
                    linked.append(worker)
                if ns.report_is_finished(prompt):
                    unfinished = [w for w in unfinished if w != worker]
                elif worker not in unfinished:
                    unfinished.append(worker)
            state["linked"] = linked
            state["unfinished"] = unfinished
            state["report_due"] = bool(unfinished) and not ns.report_is_finished(prompt)
        else:
            state["report_due"] = False
        state["pending_miss"] = pending

    try:
        ns.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("coordinator next-step fire failed: %s\n" % exc)
    print(json.dumps({"continue": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
