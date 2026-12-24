"""Shared state for the coordinator next-step recorders and stop check.

The recorders write one JSON file per conversation. The stop check reads it.
Nothing here sends a worker the next step.
"""
import hashlib
import json
import os
import re
import tempfile
import time

MISS_PREFIX = "Coordinator next-step miss:"
MISS_MESSAGE = (
    "Coordinator next-step miss: a worker reported unfinished work, and this "
    "turn ended without sending that worker the next step. Send each unfinished "
    "linked worker its next step before you stop. A worker notice is not enough."
)

AGENT_ID = re.compile(
    r"bc-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)
REPORT_HINT = re.compile(
    r"\b(worker|reports?|reported|idle|unfinished|subagent|still working|"
    r"in progress|next step)\b",
    re.IGNORECASE,
)
FINISHED = re.compile(
    r"\b(task is finished|task finished|work is finished|work finished|"
    r"finished its task|completed its task|DONE:)\b",
    re.IGNORECASE,
)
UNFINISHED = re.compile(
    r"\b(unfinished|still working|in progress|not finished|idle|"
    r"remaining work|next step)\b",
    re.IGNORECASE,
)
SEND_TOOLS = {
    "sendtoagent",
    "send_to_agent",
    "sendtoagenttool",
}
LAUNCH_TOOLS = {
    "task",
    "creategoal",
}


def state_folder():
    folder = os.path.join(tempfile.gettempdir(), "cursor-coordinator-next-step")
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        os.chmod(folder, 0o700)
    except OSError:
        pass
    return folder


def state_path(conversation_id):
    key = hashlib.sha256((conversation_id or "none").encode()).hexdigest()[:16]
    return os.path.join(state_folder(), key + ".json")


def fail_path():
    return os.path.join(state_folder(), "save-failed")


def _lock(path):
    lock = path + ".lock"
    for _ in range(50):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            return fd, lock
        except FileExistsError:
            time.sleep(0.02)
    raise OSError("coordinator next-step state lock timed out")


def _unlock(fd, lock):
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.remove(lock)
    except OSError:
        pass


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
    fd, lock = _lock(path)
    tmp = path + "." + str(os.getpid()) + ".tmp"
    try:
        flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC
        handle = os.open(tmp, flags, 0o600)
        with os.fdopen(handle, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        if os.path.exists(fail_path()):
            os.remove(fail_path())
    except Exception:
        try:
            with open(fail_path(), "w", encoding="utf-8") as f:
                f.write("save failed\n")
            os.chmod(fail_path(), 0o600)
        except OSError:
            pass
        raise
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
        _unlock(fd, lock)


def update_state(conversation_id, mutator):
    path = state_path(conversation_id)
    fd, lock = _lock(path)
    try:
        state = {}
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict):
                    state = data
            except Exception:
                state = {}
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
        return state
    except Exception:
        try:
            with open(fail_path(), "w", encoding="utf-8") as f:
                f.write("save failed\n")
        except OSError:
            pass
        raise
    finally:
        _unlock(fd, lock)


def delete_state(conversation_id):
    path = state_path(conversation_id)
    try:
        os.remove(path)
    except OSError:
        pass


def worker_ids(text):
    found = []
    seen = set()
    for match in AGENT_ID.finditer(text or ""):
        worker = match.group(0).lower()
        if worker not in seen:
            seen.add(worker)
            found.append(worker)
    return found


def is_followup_prompt(prompt):
    return (prompt or "").lstrip().startswith(MISS_PREFIX)


def is_worker_report(prompt):
    text = prompt or ""
    if is_followup_prompt(text):
        return False
    if not worker_ids(text):
        return False
    return bool(REPORT_HINT.search(text) or UNFINISHED.search(text) or FINISHED.search(text))


def report_is_finished(prompt):
    text = prompt or ""
    if UNFINISHED.search(text):
        return False
    return bool(FINISHED.search(text))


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


def sent_worker_ids(event):
    name, payload = unwrap_tool(event)
    ids = []
    if name in SEND_TOOLS or name.endswith("sendtoagent"):
        target = payload.get("agent_id") or payload.get("agentId") or payload.get("id")
        if target:
            ids.extend(worker_ids(str(target)))
    if name in LAUNCH_TOOLS:
        resume = payload.get("resume") or payload.get("agent_id") or payload.get("agentId")
        if resume:
            ids.extend(worker_ids(str(resume)))
        output = event.get("tool_output") or event.get("result") or ""
        ids.extend(worker_ids(str(output)))
    cleaned = []
    seen = set()
    for worker in ids:
        worker = str(worker).lower()
        if AGENT_ID.fullmatch(worker) and worker not in seen:
            seen.add(worker)
            cleaned.append(worker)
    return cleaned


def launched_worker_ids(event):
    name, payload = unwrap_tool(event)
    if name not in LAUNCH_TOOLS:
        return []
    if payload.get("resume"):
        return []
    output = event.get("tool_output") or event.get("result") or ""
    return worker_ids(str(output) + " " + json.dumps(payload))


def missing_next_steps(state):
    unfinished = [w.lower() for w in (state.get("unfinished") or [])]
    sent = {w.lower() for w in (state.get("sent") or [])}
    return [w for w in unfinished if w not in sent]


def save_failed():
    return os.path.exists(fail_path())
