#!/bin/sh
# Claude Code UserPromptSubmit hook: report when a branch head moved.
# Prints JSON with additionalContext only when the head differs from the stored SHA.
# Stores nothing itself. Update the stored SHA in a reviewed commit.

cat > /dev/null   # discard the hook input

REPO="owner/repo"
BRANCH="main"
STATE_FILE="${CLAUDE_PROJECT_DIR:-.}/.claude/branch-head-sha"

stored=$(cat "$STATE_FILE" 2>/dev/null | tr -d '[:space:]')
head=$(git ls-remote "https://github.com/$REPO" "refs/heads/$BRANCH" 2>/dev/null | cut -c1-7)

# Accept only a short hex SHA.
if ! printf '%s' "$head" | grep -Eq '^[0-9a-f]{7}$'; then
  exit 0
fi

if [ "$head" != "$stored" ]; then
  printf '{"hookSpecificOutput":{"hookEventName":"UserPromptSubmit","additionalContext":"Branch %s of %s is now at %s. The stored SHA is %s."}}\n' \
    "$BRANCH" "$REPO" "$head" "${stored:-unset}"
fi
exit 0
