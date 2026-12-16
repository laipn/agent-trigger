"""afterFileEdit hook: run the scripted checker when the agent edits the rule doc.

Cursor sends the event as JSON on stdin, with "file_path" set to the edited file.
The docs list no output fields for afterFileEdit, so this hook only records the
result. stop_check.py reads the record and sends findings back to the agent.
"""
import hashlib, json, os, subprocess, sys, tempfile

DOC_NAMES = {"RULES.md"}
CHECKER = ["tools/check.py"]


def state_path(root, conversation_id):
    key = hashlib.sha256((conversation_id or "none").encode()).hexdigest()[:16]
    folder = os.path.join(tempfile.gettempdir(), "cursor-edit-checks")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, key + ".json")


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    path = event.get("file_path") or ""
    if os.path.basename(path) not in DOC_NAMES:
        return 0
    root = (event.get("workspace_roots") or [os.getcwd()])[0]
    record = {"file": os.path.relpath(path, root)}
    try:
        run = subprocess.run([sys.executable, *CHECKER, path, "--root", root], cwd=root,
                             capture_output=True, text=True, timeout=100)
        findings = [l for l in run.stdout.splitlines() if l.startswith("finding:")]
        record.update({"exit": run.returncode, "findings": findings})
        if run.returncode not in (0, 1):
            record["error"] = (run.stderr or run.stdout).strip()[-2000:]
    except Exception as e:  # a failed checker is reported, not hidden
        record.update({"exit": None, "findings": [], "error": repr(e)})
    with open(state_path(root, event.get("conversation_id")), "w", encoding="utf-8") as f:
        json.dump(record, f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
