"""beforeSubmitPrompt hook: record each user question.

Cursor sends the prompt as JSON on stdin. This hook records user questions,
reclassifies them, and can close a question when a worker report answers it.
It does not block the prompt and does not wait for an answer.
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import question_state as qs  # noqa: E402


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        print(json.dumps({"continue": True}))
        return 0
    prompt = event.get("prompt") or ""
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")
    now = time.time()

    def mutate(state):
        state["conversation_id"] = conversation_id
        followup = qs.is_followup_prompt(prompt)
        pending = bool(state.get("pending_miss"))
        asked = qs.questions_in(prompt)
        qs.reclassify(state, now)
        outstanding = bool(qs.tracked_questions(state) or pending)
        current_generation = state.get("generation_id")
        seen = list(state.get("seen_generations") or [])
        if (
            generation_id
            and current_generation
            and generation_id != current_generation
            and generation_id in seen
        ):
            return
        if current_generation and generation_id and current_generation != generation_id:
            state["previous_generation_id"] = current_generation
        state["generation_id"] = generation_id
        if generation_id and generation_id not in seen:
            seen.append(generation_id)
            state["seen_generations"] = seen[-20:]
        state["followup"] = followup or pending
        if followup:
            state["pending_miss"] = True
            qs.note_open_questions(state, now)
            return
        state.pop("last_reply", None)
        items = qs._question_items(state)
        known = {item["text"]: item for item in items}
        if asked:
            for question in asked:
                if question not in known:
                    items.append(qs.new_question(question, now))
                    known[question] = items[-1]
            state["questions"] = items
            state["question_due"] = True
        elif qs.is_worker_report(prompt):
            qs.mark_reply(state, prompt)
            ids = qs.worker_ids_in(prompt)
            if ids:
                qs.mark_worker_finished(state, ids[0], None)
            state["question_due"] = bool(qs.tracked_questions(state))
        elif outstanding:
            state["questions"] = items
            state["question_due"] = True
        else:
            state["questions"] = []
            state["question_due"] = False
        qs.reclassify(state, now)
        qs.note_open_questions(state, now)
        state["pending_miss"] = pending

    try:
        qs.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("open-question fire failed: %s\n" % exc)
    print(json.dumps({"continue": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
