"""stop hook: report a user-visible reply that has no prefix line.

When the agent finishes, if a prefix was due and the reply has no prefix
line, return a followup_message that reports the miss. This check does not
rewrite the reply.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prefix_state as ps  # noqa: E402


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    if event.get("status") != "completed":
        return 0
    conversation_id = event.get("conversation_id")
    state = ps.load_state(conversation_id)
    if not state:
        return 0
    if not (state.get("prefix_due") or state.get("pending_miss")):
        return 0
    reply = state.get("last_reply") or ""
    if ps.has_prefix(reply):
        state["pending_miss"] = False
        state["prefix_due"] = False
        ps.save_state(conversation_id, state)
        return 0
    state["pending_miss"] = True
    ps.save_state(conversation_id, state)
    print(json.dumps({"followup_message": ps.MISS_MESSAGE}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
