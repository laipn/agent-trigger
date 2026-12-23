# The trigger model

A prompt trigger has four parts: an event, a condition, a trigger and an action. Each trigger also names where it is enforced.

## Event

An event is something that happens. Examples:

- a user message arrives
- the agent edits a file
- a commit is about to be made, or a push lands
- the agent calls a tool
- a session starts or resumes

## Condition

A condition decides whether the trigger applies to this occurrence of the event. For example: the edited file is `BUILD.md`, the user message is a real message and not a background wake, or the branch head changed. A trigger with no condition applies to every occurrence of its event.

## Trigger

A trigger binds one event and one condition to one action. It also declares its enforcement point.

## Action

An action is what runs when the trigger fires. It is either a set of instructions written in place, or a pointer to a rule or skill that the agent reads fresh at that moment. Pointing to a rule is better when the rule changes often, because the trigger then always uses the current version.

## Enforcement point

The enforcement point says what makes the trigger fire:

- **prompt only**: the trigger is text the model reads, such as a skill description, an always-on rule file or a system prompt. The model decides whether to act on it.
- **tool hook**: the harness runs a script at a lifecycle point, such as before a prompt, at session start or around a tool call. See [prompt-hooks.md](prompt-hooks.md).
- **file watcher**: a process watches files and runs something when they change.
- **VCS hook**: a git hook, or a CI job on push or pull request.

Prompt-only triggers depend on the model. The other three run without it. A trigger can list more than one enforcement point, for example `prompt only, VCS hook` when a prompt asks the agent to run a check and a git hook also runs it.

## Example trigger table

| ID | Event | Condition | Action | Enforcement |
| --- | --- | --- | --- | --- |
| branch-head-check | User message | The message is a real user message | [Branch head check](../templates/SKILL.md#steps) | prompt only |
| session-rules | Session start | Always | templates/AGENTS.md#triggers | tool hook |
| file-edited | File edit | The edited file is a tracked doc | Run the doc checks for that file | tool hook |
| config-changed | File change | `config.yaml` changed on disk | Reload the config | file watcher |
| before-commit | Commit | `triggers.md` exists | tools/check_triggers.py | VCS hook |
| before-push | Push or pull request | Always | tools/check_triggers.py | VCS hook |
| new-task-handoff | Agent finishes | The user gave a new task while work was already running | Report a miss when the reply has no new worker link | tool hook |

The ID column is how the checker matches triggers to skills. A skill claims a trigger by naming its ID. See [tools/check_triggers.py](../tools/check_triggers.py) for the formats it accepts.
