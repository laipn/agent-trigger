"""Shared state for the reply-prefix recorders and stop check.

The recorders write one JSON file per conversation. The stop check reads it.
Nothing here rewrites a reply.
"""
import hashlib
import json
import os
import re
import tempfile

MISS_PREFIX = "Reply prefix miss:"
MISS_MESSAGE = (
    "Reply prefix miss: the user-visible reply has no prefix line. "
    "Rewrite the reply so it starts with a prefix in the form "
    "`STATUS: [Task](https://cursor.com/agents/<id>):`, using STATUS, PLAN, "
    "EDIT, NEED YOU, CLARIFICATION, WARNING, ANSWER, FOLLOW UP, DONE, or SUMMARY. "
    "Put each prefix on its own line."
)

PREFIX_LINE = re.compile(
    r"(?m)^(STATUS|PLAN|EDIT|NEED YOU|CLARIFICATION|WARNING|ANSWER|FOLLOW UP|DONE|SUMMARY):"
    r"\s*\[[^\]]+\]\(https://cursor\.com/agents/[^)]+\):"
)


def state_path(conversation_id):
    key = hashlib.sha256((conversation_id or "none").encode()).hexdigest()[:16]
    folder = os.path.join(tempfile.gettempdir(), "cursor-reply-prefix")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, key + ".json")


def load_state(conversation_id):
    path = state_path(conversation_id)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_state(conversation_id, data):
    path = state_path(conversation_id)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def has_prefix(reply):
    text = (reply or "").lstrip()
    if not text:
        return False
    first = text.splitlines()[0].strip()
    return bool(PREFIX_LINE.match(first))


def is_followup_prompt(prompt):
    return (prompt or "").lstrip().startswith(MISS_PREFIX)
