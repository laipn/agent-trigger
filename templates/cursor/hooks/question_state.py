"""Shared state for the open-question recorders, tick, and stop check.

The recorders write one JSON file per conversation. The stop check and the
tick read it. Nothing here answers a question or starts a worker.
"""
import hashlib
import json
import os
import re
import tempfile
import time

MISS_PREFIX = "Open-question miss:"
MISS_MESSAGE = (
    "Open-question miss: a recorded user question is unanswered. Fork a worker "
    "whose job is that answer. A STATUS line that only says the check is "
    "underway does not count as answered. Do not wait for that answer before "
    "ending the turn."
)
DUMP_PREFIX = "Open questions:"
LIST_FILE_NAME = os.path.join(".cursor", "open-questions.md")
STATUS_UNANSWERED = "unanswered"
STATUS_BEING_ANSWERED = "being_answered"
STATUS_ANSWERED = "answered"
CHECK_INTERVAL_S = 300.0
DUMP_INTERVAL_S = 3600.0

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
    r"^(STATUS|PLAN|EDIT|NEED YOU|CLARIFICATION|WARNING|ANSWER|FOLLOW UP|DONE|SUMMARY):\s*"
    r"(?:\[[^\]]+\]\([^)]+\):\s*)?",
    re.IGNORECASE,
)
ACK_OR_PROMISE = re.compile(
    r"^(yes|ok|okay|sure|thanks|thank you|got it|will do|looking|checking|"
    r"i will|i'll|we will|we'll)\b",
    re.IGNORECASE,
)
UNDERWAY = re.compile(
    r"^(checking|looking|comparing|reporting|trying|working)\b|"
    r"\b(underway|still running|being checked|will report|will compare|"
    r"check is underway|the check is underway|is answering|are answering|"
    r"being answered|worker is answering|worker is grouping|is grouping)\b",
    re.IGNORECASE,
)
URL = re.compile(r"https?://\S+", re.IGNORECASE)
FORK_TOOLS = {
    "task",
    "createagent",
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


def check_interval_s():
    raw = os.environ.get("OPEN_QUESTION_CHECK_S")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return CHECK_INTERVAL_S


def list_file_path():
    override = os.environ.get("OPEN_QUESTION_LIST_PATH")
    if override:
        return override
    return os.path.join(os.getcwd(), LIST_FILE_NAME)


def dump_interval_s():
    raw = os.environ.get("OPEN_QUESTION_DUMP_S")
    if raw:
        try:
            return float(raw)
        except ValueError:
            pass
    return DUMP_INTERVAL_S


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
        if tracked_questions(state):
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
    text = (prompt or "").lstrip()
    return text.startswith(MISS_PREFIX) or text.startswith(DUMP_PREFIX)


def is_worker_report(prompt):
    text = prompt or ""
    return bool(AGENT_ID.search(text) and WORKER_REPORT.search(text))


def worker_ids_in(text):
    return [match.group(0).lower() for match in AGENT_ID.finditer(text or "")]


def _normalize_status(raw):
    if isinstance(raw, dict):
        status = raw.get("status")
        if status in {STATUS_UNANSWERED, STATUS_BEING_ANSWERED, STATUS_ANSWERED}:
            return status
        if raw.get("answered"):
            return STATUS_ANSWERED
        if raw.get("assigned"):
            return STATUS_BEING_ANSWERED
    return STATUS_UNANSWERED


def _question_items(state):
    items = []
    now = time.time()
    for raw in state.get("questions") or []:
        if isinstance(raw, dict):
            text = raw.get("text") or ""
            items.append({
                "text": text,
                "status": _normalize_status(raw),
                "asked_at": float(raw.get("asked_at") or now),
                "checked_at": float(raw.get("checked_at") or now),
                "forked_at": raw.get("forked_at"),
                "worker_id": (raw.get("worker_id") or "") or None,
            })
        elif raw:
            items.append({
                "text": str(raw),
                "status": STATUS_UNANSWERED,
                "asked_at": now,
                "checked_at": now,
                "forked_at": None,
                "worker_id": None,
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


def _not_an_answer(body):
    text = (body or "").strip()
    if not text:
        return True
    if "still running" in text.lower():
        return True
    if ACK_OR_PROMISE.match(text):
        return True
    if UNDERWAY.search(text):
        return True
    return False


def reply_answers(reply):
    text = reply or ""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return False
    bodies = [_reply_body(line) for line in lines]
    return any(body and not _not_an_answer(body) for body in bodies)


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


def tool_output_text(event):
    out = event.get("tool_output") or event.get("result") or event.get("output") or ""
    if isinstance(out, dict):
        return json.dumps(out)
    return str(out)


def is_fork(event):
    name, payload = unwrap_tool(event)
    if name not in FORK_TOOLS:
        return False
    if payload.get("resume") or payload.get("resume_agent_id") or payload.get("resumeAgentId"):
        return False
    return True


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


def fork_covers(question, event):
    if not is_fork(event):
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
    if ANSWER_LINE.search(reply or "") and open_count <= 1:
        return True
    qtok = _tokens(question)
    rtok = _tokens(reply)
    if not qtok or not rtok:
        return False
    for q in qtok:
        for t in rtok:
            if q == t or q.startswith(t) or t.startswith(q):
                return True
    return False


def tracked_questions(state):
    return [
        item for item in _question_items(state)
        if item["text"] and item["status"] != STATUS_ANSWERED
    ]


def open_questions(state):
    return [
        item["text"]
        for item in tracked_questions(state)
        if item["status"] == STATUS_UNANSWERED
    ]


def listed_open_questions(state):
    return [item["text"] for item in tracked_questions(state)]


def new_question(text, now=None):
    stamp = time.time() if now is None else now
    return {
        "text": text,
        "status": STATUS_UNANSWERED,
        "asked_at": stamp,
        "checked_at": stamp,
        "forked_at": None,
        "worker_id": None,
    }


def drop_answered(state):
    items = [
        item for item in _question_items(state)
        if item["text"] and item["status"] != STATUS_ANSWERED
    ]
    state["questions"] = items
    return items


def mark_reply(state, reply):
    items = _question_items(state)
    open_count = sum(1 for item in items if item["status"] != STATUS_ANSWERED)
    for item in items:
        if item["status"] != STATUS_ANSWERED and reply_covers(item["text"], reply, open_count):
            item["status"] = STATUS_ANSWERED
    state["questions"] = items
    drop_answered(state)


def mark_fork(state, event, now=None):
    stamp = time.time() if now is None else now
    items = _question_items(state)
    worker_ids = worker_ids_in(tool_output_text(event))
    worker_id = worker_ids[0] if worker_ids else None
    for item in items:
        if item["status"] == STATUS_UNANSWERED and fork_covers(item["text"], event):
            item["status"] = STATUS_BEING_ANSWERED
            item["forked_at"] = stamp
            item["checked_at"] = stamp
            if worker_id:
                item["worker_id"] = worker_id
    state["questions"] = items


def mark_worker_finished(state, worker_id, report=None):
    wid = (worker_id or "").lower()
    if report:
        mark_reply(state, report)
    items = _question_items(state)
    for item in items:
        if item["status"] != STATUS_BEING_ANSWERED:
            continue
        if wid and item.get("worker_id") and item["worker_id"].lower() != wid:
            continue
        item["status"] = STATUS_UNANSWERED
        item["worker_id"] = None
        item["forked_at"] = None
    state["questions"] = items
    drop_answered(state)


def reclassify(state, now=None):
    stamp = time.time() if now is None else now
    interval = check_interval_s()
    items = _question_items(state)
    for item in items:
        if item["status"] == STATUS_ANSWERED:
            continue
        if item["status"] == STATUS_BEING_ANSWERED:
            forked_at = item.get("forked_at")
            if forked_at is None:
                forked_at = item.get("checked_at") or stamp
            try:
                forked_at = float(forked_at)
            except (TypeError, ValueError):
                forked_at = stamp
            if stamp - forked_at >= interval:
                item["status"] = STATUS_UNANSWERED
                item["worker_id"] = None
                item["forked_at"] = None
        item["checked_at"] = stamp
    state["questions"] = items
    drop_answered(state)
    return state


def dump_due(state, now=None):
    stamp = time.time() if now is None else now
    questions = listed_open_questions(state)
    if not questions:
        return False
    last = state.get("last_dump_questions")
    if last is not None and list(last) == list(questions):
        return False
    last_at = state.get("last_dump_at")
    started = state.get("dump_started_at")
    if last_at is None:
        if started is None:
            return False
        try:
            started = float(started)
        except (TypeError, ValueError):
            return False
        return stamp - started >= dump_interval_s()
    try:
        last_at = float(last_at)
    except (TypeError, ValueError):
        return True
    return stamp - last_at >= dump_interval_s()


def list_markdown(state):
    questions = listed_open_questions(state)
    lines = ["# Open questions", ""]
    if not questions:
        lines.append("None.")
    else:
        for question in questions:
            lines.append("- " + question)
    lines.append("")
    return "\n".join(lines)


def write_list_file(state):
    path = list_file_path()
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    text = list_markdown(state)
    previous = None
    if os.path.exists(path) and not os.path.islink(path):
        try:
            with open(path, encoding="utf-8") as f:
                previous = f.read()
        except OSError:
            previous = None
    if previous == text:
        return path
    tmp = path + "." + str(os.getpid()) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    return path


def dump_message(state):
    write_list_file(state)
    path = list_file_path()
    try:
        with open(path, encoding="utf-8") as f:
            body = f.read().strip()
    except OSError:
        body = list_markdown(state).strip()
    return DUMP_PREFIX + "\n" + body


def mark_dumped(state, now=None):
    stamp = time.time() if now is None else now
    state["last_dump_at"] = stamp
    state["last_dump_questions"] = listed_open_questions(state)


def note_open_questions(state, now=None):
    stamp = time.time() if now is None else now
    if listed_open_questions(state) and state.get("dump_started_at") is None:
        state["dump_started_at"] = stamp
    if not listed_open_questions(state):
        state.pop("dump_started_at", None)
    write_list_file(state)


def followup_for(state, now=None, include_miss=True):
    stamp = time.time() if now is None else now
    parts = []
    unanswered = open_questions(state)
    if include_miss and unanswered:
        parts.append(MISS_MESSAGE)
        for question in unanswered:
            parts.append("- " + question)
    if dump_due(state, stamp):
        parts.append(dump_message(state))
        mark_dumped(state, stamp)
    if not parts:
        return ""
    return "\n".join(parts)


def list_state_files():
    folder = state_folder()
    paths = []
    try:
        names = os.listdir(folder)
    except OSError:
        return paths
    for name in names:
        if name.endswith(".json") and not name.endswith(".tmp"):
            paths.append(os.path.join(folder, name))
    return paths


def conversation_id_for_path(path):
    try:
        data = _read_state_file(path)
    except StateError:
        return None
    return data.get("conversation_id")


def save_failed(conversation_id=None):
    if conversation_id is None:
        return os.path.exists(fail_path())
    return os.path.exists(fail_path(conversation_id))
