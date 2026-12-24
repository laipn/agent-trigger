"""Shared state for the open-question recorders and stop check.

The recorders write one JSON file per conversation. The stop check reads it.
Nothing here answers a question or starts a worker.
"""
import hashlib
import json
import os
import re
import tempfile
import time

MISS_PREFIX = "Open-question miss:"
MISS_MESSAGE = (
    "Open-question miss: Loom asked a question, and this turn ended without "
    "answering it and without assigning a worker to answer it. Answer each open "
    "question, or assign a worker to answer it, before you stop. Do not wait "
    "for that answer before ending the turn."
)

QUESTION_START = re.compile(
    r"^(what|why|how|when|where|which|who|whom|whose|is|are|was|were|"
    r"do|does|did|can|could|should|would|will|may|might)\b",
    re.IGNORECASE,
)
LOOM_ASKED = re.compile(
    r"\bLoom\s+(asks|asked|is waiting on)\b",
    re.IGNORECASE,
)
WORKER_REPORT = re.compile(
    r"\b(worker|reports?|reported|subagent)\b",
    re.IGNORECASE,
)
AGENT_ID = re.compile(
    r"bc-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
ANSWER_LINE = re.compile(r"(?m)^\s*ANSWER:")
PREFIX_LINE = re.compile(
    r"^(STATUS|PLAN|EDIT|NEED YOU|CLARIFICATION|WARNING|ANSWER|FOLLOW UP|DONE|SUMMARY):\s*",
    re.IGNORECASE,
)
ACK_OR_PROMISE = re.compile(
    r"^(yes|ok|okay|sure|thanks|thank you|got it|will do|looking|checking|"
    r"i will|i'll|we will|we'll)\b",
    re.IGNORECASE,
)
URL = re.compile(r"https?://\S+", re.IGNORECASE)
SEND_TOOLS = {
    "sendtoagent",
    "send_to_agent",
    "sendtoagenttool",
}
LAUNCH_TOOLS = {
    "task",
    "creategoal",
}
LOCK_STALE_S = 5.0
STOP_WORDS = {
    "what", "why", "how", "when", "where", "which", "who", "whom", "whose",
    "this", "that", "with", "from", "have", "been", "were", "will", "your",
    "about", "after", "before", "their", "them", "then", "than", "into",
}


class StateError(Exception):
    """Existing conversation state could not be read."""


def _owner_tag():
    if hasattr(os, "getuid"):
        return str(os.getuid())
    return re.sub(r"[^A-Za-z0-9._-]", "_", os.environ.get("USERNAME") or "user")


def state_folder():
    folder = os.path.join(tempfile.gettempdir(), "cursor-open-question-" + _owner_tag())
    if os.path.lexists(folder) and os.path.islink(folder):
        raise StateError("open-question state folder is a symlink")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    if os.path.islink(folder):
        raise StateError("open-question state folder is a symlink")
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    if hasattr(os, "getuid"):
        try:
            if os.stat(folder).st_uid != os.getuid():
                raise StateError("open-question state folder is not owned by this user")
        except OSError as exc:
            raise StateError("open-question state folder could not be checked") from exc
    return folder


def state_path(conversation_id):
    key = hashlib.sha256((conversation_id or "none").encode()).hexdigest()[:16]
    return os.path.join(state_folder(), key + ".json")


def fail_path(conversation_id=None):
    if conversation_id is None:
        return os.path.join(state_folder(), "save-failed")
    return state_path(conversation_id) + ".save-failed"


def _pid_alive(pid):
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                return False
            exit_code = ctypes.c_ulong()
            ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            kernel32.CloseHandle(handle)
            return bool(ok) and exit_code.value == 259
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _lock_token(lock):
    try:
        with open(lock, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


def _lock_stale(lock):
    try:
        age = time.time() - os.path.getmtime(lock)
    except OSError:
        return True
    pid = 0
    text = _lock_token(lock) or ""
    first = text.strip().splitlines()[0] if text.strip() else ""
    if first.isdigit():
        pid = int(first)
    if pid and not _pid_alive(pid):
        return True
    return age >= LOCK_STALE_S and not pid


def _lock(path):
    lock = path + ".lock"
    token = "%s\n%s\n" % (os.getpid(), time.time())
    for _ in range(50):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, token.encode())
            except OSError:
                pass
            return fd, lock
        except FileExistsError:
            if _lock_stale(lock):
                seen = _lock_token(lock)
                if seen is not None and _lock_token(lock) == seen and _lock_stale(lock):
                    stale_name = lock + ".stale." + str(os.getpid())
                    try:
                        os.rename(lock, stale_name)
                    except OSError:
                        continue
                    if _lock_token(stale_name) == seen:
                        try:
                            os.remove(stale_name)
                        except OSError:
                            pass
                    else:
                        try:
                            os.rename(stale_name, lock)
                        except OSError:
                            pass
                continue
            time.sleep(0.02)
    raise OSError("open-question state lock timed out")


def _unlock(fd, lock):
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.remove(lock)
    except OSError:
        pass


def _read_state_file(path):
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as exc:
        raise StateError("open-question state is unreadable") from exc
    if not isinstance(data, dict):
        raise StateError("open-question state is unreadable")
    return data


def _clear_fail_marker(conversation_id):
    path = fail_path(conversation_id)
    if os.path.lexists(path) and not os.path.islink(path):
        try:
            os.remove(path)
        except OSError:
            pass


def _write_fail_marker(conversation_id):
    path = fail_path(conversation_id)
    if os.path.lexists(path) and os.path.islink(path):
        return
    flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags, 0o600)
        try:
            os.write(fd, b"save failed\n")
        finally:
            os.close(fd)
    except OSError:
        pass


def load_state(conversation_id):
    return _read_state_file(state_path(conversation_id))


def update_state(conversation_id, mutator):
    path = state_path(conversation_id)
    fd, lock = _lock(path)
    try:
        state = _read_state_file(path)
        mutator(state)
        tmp = path + "." + str(os.getpid()) + ".tmp"
        handle = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        _clear_fail_marker(conversation_id)
        return state
    except Exception:
        _write_fail_marker(conversation_id)
        raise
    finally:
        _unlock(fd, lock)


def delete_state(conversation_id, generation_id=None):
    path = state_path(conversation_id)
    fd, lock = _lock(path)
    try:
        state = _read_state_file(path)
        current = state.get("generation_id")
        if generation_id and current and current != generation_id:
            return False
        if state.get("questions") and open_questions(state):
            return False
        try:
            os.remove(path)
        except OSError:
            pass
        _clear_fail_marker(conversation_id)
        return True
    finally:
        _unlock(fd, lock)


def is_followup_prompt(prompt):
    return (prompt or "").lstrip().startswith(MISS_PREFIX)


def is_worker_report(prompt):
    text = prompt or ""
    return bool(AGENT_ID.search(text) and WORKER_REPORT.search(text))


def _question_items(state):
    items = []
    for raw in state.get("questions") or []:
        if isinstance(raw, dict):
            text = raw.get("text") or ""
            items.append({
                "text": text,
                "answered": bool(raw.get("answered")),
                "assigned": bool(raw.get("assigned")),
            })
        elif raw:
            items.append({
                "text": str(raw),
                "answered": bool(state.get("answered")),
                "assigned": bool(state.get("assigned")),
            })
    return items


def questions_in(prompt):
    text = (prompt or "").strip()
    if not text or is_followup_prompt(text):
        return []
    if is_worker_report(text) and not LOOM_ASKED.search(text):
        return []
    cleaned = URL.sub(" ", text)
    found = []
    parts = re.split(r"(?<=[?])\s+", cleaned)
    for part in parts:
        chunk = part.strip()
        if not chunk:
            continue
        if "?" in chunk or LOOM_ASKED.search(chunk) or QUESTION_START.search(chunk):
            if chunk not in found:
                found.append(chunk)
    if not found and (LOOM_ASKED.search(cleaned) or QUESTION_START.search(cleaned)):
        found.append(cleaned.strip())
    return found


def _reply_body(line):
    return PREFIX_LINE.sub("", line or "").strip()


def reply_answers(reply):
    text = reply or ""
    if ANSWER_LINE.search(text):
        return True
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    bodies = [_reply_body(line) for line in lines]
    if all(
        (not body)
        or "still running" in body.lower()
        or ACK_OR_PROMISE.match(body)
        for body in bodies
    ):
        return False
    return True


def tool_name(event):
    name = event.get("tool_name") or event.get("toolName") or ""
    return re.sub(r"[^a-z0-9_]", "", str(name).lower())


def tool_input(event):
    data = event.get("tool_input") or event.get("arguments") or event.get("input") or {}
    return data if isinstance(data, dict) else {}


def unwrap_tool(event):
    name = tool_name(event)
    payload = tool_input(event)
    if name in {"calldynamictool", "call_dynamic_tool"}:
        inner = payload.get("toolName") or payload.get("tool_name") or ""
        nested = payload.get("arguments") or payload.get("tool_input") or {}
        if not isinstance(nested, dict):
            nested = {}
        return re.sub(r"[^a-z0-9_]", "", str(inner).lower()), nested
    return name, payload


def assigned_worker(event):
    name, payload = unwrap_tool(event)
    if name in SEND_TOOLS or name.endswith("sendtoagent"):
        target = payload.get("agent_id") or payload.get("agentId") or payload.get("id")
        return bool(target)
    if name in LAUNCH_TOOLS:
        return True
    return False


def payload_text(event):
    _name, payload = unwrap_tool(event)
    parts = []
    for key in ("description", "prompt", "message", "title", "task", "name"):
        val = payload.get(key)
        if isinstance(val, str):
            parts.append(val)
    return " ".join(parts)


def _tokens(text):
    return {
        tok for tok in re.findall(r"[a-z0-9]{4,}", (text or "").lower())
        if tok not in STOP_WORDS
    }


def assignment_covers(question, event):
    if not assigned_worker(event):
        return False
    text = payload_text(event)
    if not text.strip():
        return False
    lowered = text.lower()
    if "answer" in lowered or "question" in lowered:
        return True
    qtok = _tokens(question)
    ttok = _tokens(text)
    if not qtok or not ttok:
        return False
    for q in qtok:
        for t in ttok:
            if q == t or q.startswith(t) or t.startswith(q):
                return True
    return False


def reply_covers(question, reply, open_count):
    if not reply_answers(reply):
        return False
    if ANSWER_LINE.search(reply or "") or open_count <= 1:
        return True
    qtok = _tokens(question)
    return bool(qtok and (qtok & _tokens(reply)))


def open_questions(state):
    return [
        item["text"]
        for item in _question_items(state)
        if item["text"] and not item["answered"] and not item["assigned"]
    ]


def mark_reply(state, reply):
    items = _question_items(state)
    open_count = sum(1 for item in items if not item["answered"] and not item["assigned"])
    for item in items:
        if not item["answered"] and not item["assigned"] and reply_covers(item["text"], reply, open_count):
            item["answered"] = True
    state["questions"] = items
    state["answered"] = bool(items) and all(item["answered"] or item["assigned"] for item in items)


def mark_assignment(state, event):
    items = _question_items(state)
    for item in items:
        if not item["answered"] and not item["assigned"] and assignment_covers(item["text"], event):
            item["assigned"] = True
    state["questions"] = items
    state["assigned"] = bool(items) and all(item["answered"] or item["assigned"] for item in items)


def save_failed(conversation_id=None):
    if conversation_id is None:
        return os.path.exists(fail_path())
    return os.path.exists(fail_path(conversation_id))
