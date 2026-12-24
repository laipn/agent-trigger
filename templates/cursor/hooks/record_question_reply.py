"""afterAgentResponse recorder: save whether the reply answered the open question.

A PLAN-only running notice does not count as an answer. Assigning a worker
is recorded separately. This hook does not rewrite the reply.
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
    conversation_id = event.get("conversation_id")
    generation_id = event.get("generation_id")
    reply = event.get("text") or ""

    def mutate(state):
        expected = state.get("generation_id")
        if expected and generation_id and expected != generation_id:
            return
        state["last_reply"] = reply
        qs.mark_reply(state, reply)

    try:
        qs.update_state(conversation_id, mutate)
    except Exception as exc:
        sys.stderr.write("open-question reply record failed: %s\n" % exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
