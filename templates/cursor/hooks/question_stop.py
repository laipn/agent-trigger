"""stop hook: report a miss when a Loom question was dropped.

When the agent finishes, if Loom asked a question and the turn neither
answered it nor assigned a worker to answer it, return a followup_message.
This check does not answer the question, start a worker, or wait.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import question_state as qs  # noqa: E402


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    if event.get("status") != "completed":
        return 0
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")
    if qs.save_failed(conversation_id):
        print(json.dumps({"followup_message": qs.MISS_MESSAGE}))
        return 0
    try:
        state = qs.load_state(conversation_id)
    except qs.StateError:
        print(json.dumps({"followup_message": qs.MISS_MESSAGE}))
        return 0
    if not state:
        return 0
    expected = state.get("generation_id")
    if expected and generation_id and expected != generation_id:
        return 0

    def decide(current):
        current_generation = current.get("generation_id")
        if current_generation and generation_id and current_generation != generation_id:
            current["_stale"] = True
            return
        due = bool(current.get("question_due") or current.get("pending_miss"))
        missing = qs.open_questions(current) if due else []
        if missing:
            current["pending_miss"] = True
            current["question_due"] = True
            current["_miss"] = True
            return
        current["pending_miss"] = False
        current["question_due"] = False
        if not qs.open_questions(current):
            current["questions"] = []
            current["_delete"] = True

    try:
        updated = qs.update_state(conversation_id, decide)
    except Exception as exc:
        sys.stderr.write("open-question stop failed: %s\n" % exc)
        print(json.dumps({"followup_message": qs.MISS_MESSAGE}))
        return 0
    stale = bool(updated.pop("_stale", False))
    delete = bool(updated.pop("_delete", False))
    miss = bool(updated.pop("_miss", False))
    if stale:
        return 0
    if delete:
        qs.delete_state(conversation_id, generation_id)
        return 0
    if miss:
        print(json.dumps({"followup_message": qs.MISS_MESSAGE}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
