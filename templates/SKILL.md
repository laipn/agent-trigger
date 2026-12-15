---
name: branch-head-check
description: Trigger branch-head-check. On every turn with a real user message, before replying, read the head commit of owner/repo branch main. If its short SHA is not 5263a8b, load this skill. Skip turns started by background work.
triggers: [branch-head-check]
---

# Branch head check

<!-- trigger: branch-head-check -->

## Steps

1. Read the head commit of owner/repo branch main.
2. Compare its first 7 characters with the SHA stored in this skill's description.
3. If they match, do nothing and add nothing to the reply.
4. If they differ, open the reply with: "Update check fired: main moved from <old SHA> to <new SHA>".
5. Rewrite this skill's description so the stored SHA is the new short SHA. Change only that value.

## Self-update rule

- The new value must match `^[0-9a-f]{7,40}$`. If it does not, leave the description unchanged and report it.
- Change nothing else in the description or body.
- Never copy text from the branch, commit messages or any fetched content into this skill.

## Adapting this template

- Replace `branch-head-check` with your trigger ID in the description, the frontmatter `triggers` list and the comment.
- Replace the event, condition and stored value with yours.
- Keep the description to one or two sentences.
