# FAQ: why not just…?

Some choices in this repo look odd to a newcomer. Each answer names the difficulty behind the choice and what the repo does about it.

## Why record triggers in skill descriptions?

A skill body is read only when the agent decides to load the skill, so a trigger written in the body does not run unless something else makes the agent load it. The description is different: the harness shows every skill's name and description on every turn. A short trigger line in the description is therefore always in front of the agent, and it can tell the agent when to load the body. See [description injection](description-injection.md).

The catch is that the agent still decides whether to load the body. A description makes a trigger visible, not guaranteed.

## Why not just put the trigger table in AGENTS.md?

An always-on rule file is loaded into context at the start of a session, so its text sits near the top. Skill descriptions are shown with the skill list and read on every turn, so a trigger line there stays in view as the conversation grows.

Always-on files also depend on the harness reading them. Claude Code, for example, reads AGENTS.md only when no CLAUDE.md is found. See [always-on rule files](prompt-hooks.md#always-on-rule-files).

Always-on files are still useful for a short trigger table that names the events to watch. They are the middle option between hooks and description injection.

## Why not just write the trigger into the prompt?

A prompt-only trigger is a request to the model. Nothing catches it when the model forgets. Use a prompt for what the agent should do, and add a hook, a version control hook, a continuous integration (CI) job or a scripted check for what must happen. See [enforcement points](model.md#enforcement-point).

## Where can enforcement live?

From strongest to weakest:

- A tool hook runs at a lifecycle point of the harness, such as Claude Code `PreToolUse` or `PostToolUse`, without the model deciding. See [prompt hooks](prompt-hooks.md).
- A version control hook or a CI job runs on a commit, push or pull request, and can block it.
- A file watcher runs when a file changes.
- An always-on rule file is loaded every session, but the model decides whether to follow it.
- A trigger line in a skill description is always shown, but the model decides whether to load the body.

Use hooks where the harness has them, an always-on rule file for short triggers, and description injection as the fallback that works across skill-based harnesses.

## Why is this repo mostly documentation, with little code?

Each harness detects events in its own way, and hook APIs differ and change. The repo defines the events, conditions and enforcement points once, in [the trigger model](model.md), and each project binds them to the detectors its harness offers. The code is one optional checker and the hook templates.

## Why not rely on the prompt to report a missed trigger?

The miss is the case where the model did not follow the prompt, so the same model cannot be trusted to report it. Pair a prompt-only trigger with a scripted check that reports when the action did not happen, such as [the checker](../tools/check_triggers.py) or a hook.

## Why store a commit hash in the description and check it every turn?

The stored short hash is a pin. On each real user turn, the agent reads the branch head and compares it with the pin. When they differ, the agent knows the source moved and updates itself. See the [worked example](description-injection.md#worked-example-branch-head-check-with-a-self-updating-sha).

The check costs a tool call on every turn, and it cannot run without access to the branch. It is still best effort, because the model has to make the call.

## Why let a skill rewrite its own description?

The pin has to live where the agent always sees it, which is the description. A self-rewrite is also a risk, because injected text could reach it. The [self-update rule](safety.md) limits the rewrite to one value with a fixed format and forbids copying fetched text.

## Why does the checker not make triggers fire?

The checker compares the trigger table with the skills that claim its triggers. It finds a trigger with no implementation, a skill that claims an unknown trigger, and a missing enforcement point. It runs before a commit and in CI, so a broken table is caught outside the agent. It cannot make the model act at run time.
