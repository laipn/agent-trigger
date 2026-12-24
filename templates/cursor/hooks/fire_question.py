"""beforeSubmitPrompt hook: record questions Loom asked.

Cursor sends the prompt as JSON on stdin. This hook records open questions.
It does not block the prompt and does not wait for an answer.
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
        print(json.dumps({"continue": True}))
        return 0
    prompt = event.get("prompt") or ""
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")

    def mutate(state):
        followup = qs.is_followup_prompt(prompt)
        pending = bool(state.get("pending_miss"))
        asked = qs.questions_in(prompt)
        outstanding = bool(qs.open_questions(state) or pending)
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
            return
        state.pop("last_reply", None)
        items = qs._question_items(state)
        known = {item["text"]: item for item in items}
        if asked:
            for question in asked:
                if question not in known:
                    items.append({"text": question, "answered": False, "assigned": False})
                    known[question] = items[-1]
            state["questions"] = items
            state["answered"] = False
            state["assigned"] = False
            state["question_due"] = True
        elif outstanding:
            state["questions"] = items
            state["question_due"] = True
        else:
            state["questions"] = []
            state["answered"] = False
            state["assigned"] = False
            state["question_due"] = False
        state["pending_miss"] = pending

    try:
        qs.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("open-question fire failed: %s\n" % exc)
    print(json.dumps({"continue": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
