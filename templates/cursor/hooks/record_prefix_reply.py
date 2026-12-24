"""afterAgentResponse recorder: save the assistant reply for the prefix check.

Cursor sends the reply text as JSON on stdin. This hook records it for the
stop check. It does not rewrite the reply.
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
    conversation_id = event.get("conversation_id")
    reply = event.get("text") or ""
    state = ps.load_state(conversation_id)
    state["last_reply"] = reply
    ps.save_state(conversation_id, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
