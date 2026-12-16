"""stop hook: send the checker's findings back so the agent keeps fixing.

Cursor calls stop when the agent loop ends. A non-empty "followup_message" in
the output is submitted as the next user message. "loop_count" in the input
counts the follow-ups already sent, and loop_limit in hooks.json caps them.
"""
import hashlib, json, os, subprocess, sys, tempfile

CHECKER = ["tools/check.py"]


def state_path(root, conversation_id):
    key = hashlib.sha256((conversation_id or "none").encode()).hexdigest()[:16]
    return os.path.join(tempfile.gettempdir(), "cursor-edit-checks", key + ".json")


def main():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return 0
    if event.get("status") != "completed":
        return 0
    root = (event.get("workspace_roots") or [os.getcwd()])[0]
    sp = state_path(root, event.get("conversation_id"))
    if not os.path.exists(sp):
        return 0  # this conversation did not edit the rule doc
    with open(sp, encoding="utf-8") as f:
        record = json.load(f)
    path = os.path.join(root, record["file"])
    # Run the checker again, so fixes made after the last edit are counted.
    try:
        run = subprocess.run([sys.executable, *CHECKER, path, "--root", root], cwd=root,
                             capture_output=True, text=True, timeout=100)
        findings = [l for l in run.stdout.splitlines() if l.startswith("finding:")]
        error = None if run.returncode in (0, 1) else (run.stderr or run.stdout).strip()[-2000:]
    except Exception as e:
        findings, error = [], repr(e)
    if error:
        msg = f"The checker for {record['file']} did not run: {error}. Report this instead of finishing."
    elif findings:
        msg = (f"{record['file']} still has {len(findings)} checker finding(s):\n" + "\n".join(findings)
               + "\nFix them, or suppress each one with a reason, then run the edit checks the trigger table names.")
    else:
        os.remove(sp)
        return 0
    print(json.dumps({"followup_message": msg}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
