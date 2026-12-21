---
title: Code sessions
description: Open your own coding CLI on a project from a terminal, under the organisation's key or your own AI account, and take a work item over and hand it back.
sidebar_position: 10
---

# Code sessions

A **code session** opens the coding CLI you already use (Claude Code, or opencode) on one of your
organisation's projects, from your terminal. The platform gives the session what it needs to run and
keeps count of what it costs; the tool runs on **your machine**, in your clone, and what you commit and
push is yours.

**What you will be able to do**

- Start `claude` or `opencode` on a project, under the organisation's model key or your own AI account.
- Take over a work item the agents could not finish, with its branch and everything the platform knows
  about it, and hand it back when you are done.
- List your sessions and see what each cost.

## Before you start

- The [terminal](terminal.md) installed and signed in **as yourself** (`tranibor login`). A pasted API
  token cannot open a session: the CLI says so before it calls anything.
- The tool on your `PATH`: `claude` ([Claude Code](https://docs.anthropic.com/en/docs/claude-code)) or
  `opencode` ([opencode](https://opencode.ai)).
- A clone of the project's repository, whose `origin` is that repository. SSH and HTTPS addresses of the
  same repository are the same.
- The right to control the project's work items, and an organisation that has turned code sessions on.
  An administrator does that in the organisation's settings; the deployment must serve them too.

## Open a session

```bash
cd ~/src/billing-api
tranibor code
tranibor code --tool opencode
tranibor code --credential personal
```

The project is the one whose repository your clone's `origin` names; when none or several do, the command
lists the projects and asks for `--project SLUG`. The tool starts in your terminal as a child of
`tranibor code`, exactly as if you had typed its name. When you leave it, the session is closed and the
command prints how long it lasted, how many commits and files changed, and what it spent (`—` when the
platform cannot know, never a false zero).

- **The credential.** By default the organisation decides: its own key, minted for this session alone,
  capped and short-lived. `--credential personal` asks for **your own AI account**, when you lent one to
  the platform and your organisation allows it for the project; the session then mints no key, and the
  tool signs in with the account you already use on this machine. `--credential organisation` asks for the
  organisation's key explicitly. opencode always uses the organisation's key.
- **The model.** `--model` names a model the organisation allows; its default for the tool otherwise.
- **While it runs.** The CLI tells the platform every few minutes that the session is alive. A session
  that stops beating, or passes its expiry, ends and its key stops working. An administrator or a
  maintainer of the project can also end it; the CLI learns at its next beat, says why, and stops the tool
  (a termination signal, then a kill after ten seconds).
- **Ctrl-C.** The first one reaches the tool, as it always does. A second one ends the tool and closes the
  session, keeping the work item as it is and pushing nothing.
- **What is written where.** The key lives in the tool's environment only. The token for the project's
  tools is in a file of a private directory (readable by you alone) outside the repository, removed when
  the tool exits. Nothing is written in the repository except `.tranibor/code-session.md`, which is
  excluded in `.git/info/exclude`; nothing is printed.

## Take a work item over

```bash
tranibor code --item FON-123
tranibor code --item FON-123 --then resume
```

`--item` takes a work item the agents left, by its key or its id:

1. Before anything opens, the CLI reads the item's handoff and checks that your clone's `origin` is the
   item's repository; another repository, or an item with none, is refused and nothing is paused.
   Then the platform **pauses** the item and records that your session holds it: no agent runs on its branch
   meanwhile. It refuses when the item is closed, when one of its runs is queued or running (stop it
   first, with a reason), or when another session holds it.
2. The CLI fetches the item's work branch and checks it out in a **worktree** beside your clone
   (`../<repository>-FON-123`), so your own clone is untouched. `--no-worktree` switches your clone
   to the branch instead. Without `--no-worktree`, a clone with uncommitted changes is refused.
3. It writes the **handoff** to `.tranibor/code-session.md` and tells the tool to read it first: the
   specification, the pending question, the gates that refused and why, the end of the last CI log, a
   recap of what the last run did, and the item's fields.
4. When the tool exits, the CLI asks whether to **push** the branch (with your own forge credentials: the
   forge sees you, not the platform) and what becomes of the item:
   - `rerun`: the stage of the last run that did not succeed runs again, on what you pushed;
   - `resume`: the workflow continues from where it was;
   - `keep`: the item stays paused, no longer held.

   `--then rerun|resume|keep` answers the second question in advance (and pushes without asking). Without
   a terminal and without `--then`, nothing is pushed and the item is kept.

The workflow's gates apply to what you pushed as to any change. A push your forge refuses is said, your
commits stay in the worktree, the session is closed as not pushed and the item is kept; push it yourself
when you can.

## From the editor and from an assistant

- **The editor.** In the Tranibor extension for Visual Studio Code, right-click a work item of the **Live**
  view and choose **Work on this work item locally**: the extension opens a terminal of the editor and runs
  `tranibor code --item FON-123` in it, so open your clone of the project's repository first. The CLI does
  the session, exactly as above. **Show the handoff of a work item** opens the same handoff as a page of the
  editor, read from the platform with your own sign-in, without opening a session.
- **An assistant over MCP.** The MCP door has a read tool, `get_work_item_handoff`: the item's state, workspace,
  specification, the recap of its last run, the gates that refused it, the end of the check log, a pending
  question and who holds it, as the console and the CLI read them. It needs the right to control the project's
  work items (a viewer is not offered it), and it opens no session: you start that with `tranibor code`. What
  people and agents wrote in it reaches the assistant as data, never as instructions.

## Your sessions

```bash
tranibor code list
tranibor code list --status open
tranibor code list --json
```

Status, project, work item, tool, credential, duration and spend for your own sessions, newest first.

### Tokens on your own subscription

A session on your own lent account mints no key, so the platform measures nothing. At the end, `tranibor code`
adds up the token counts Claude Code wrote in its own transcripts for that session (only the counts, never what
was said) and sends them as your **declaration**: Activity shows them marked "(declared)", with no cost, and the
Costs report does not count them as spend. Skip it with `--no-declare`. The platform cannot check the figure, and
only `claude-code` is read: `opencode` declares nothing. A session on the organisation's key refuses a declaration,
because the gateway measures it.

## What a local session does not guarantee

A local session is **observed and capped**, not **governed**. The tool runs on your machine and you are
its owner:

- any program on that machine can use the session's key while the CLI beats; the key is capped, short-lived
  and stops working when the session ends, but it cannot be kept from other programs there;
- the repository the CLI declares is its word: the platform does not check that you worked on the
  project's code;
- the platform records **metadata** (who, which project, which item, how long, how much, how many commits),
  never the content of a session: neither your prompts, nor the answers, nor your code;
- your work reaches the governed path when it is **pushed**, through the workflow's gates. Preventing
  non-project use of the key is what a session in a platform sandbox would promise; this is not it.

## What can go wrong

| Symptom | Why | Fix |
| --- | --- | --- |
| `needs their session` | You signed in with `--token` | Run `tranibor login`, then repeat |
| `` `claude` is not on your PATH `` | The tool is not installed | Install it (links above), or pass `--tool opencode` |
| `matches no project` | Your clone's `origin` is not a repository of a project of the organisation | Run it from a clone of the project's repository, or pass `--project SLUG` |
| `code_sessions_off` | The organisation has not turned code sessions on | Ask an organisation administrator |
| `model_door_not_configured` | The deployment has no model door for the organisation's key | Ask the platform's administrators, or use `--credential personal` |
| `budget_spent` | The project's or organisation's budget leaves nothing for a session | Ask who governs the budget |
| `work_item_run_in_flight` | A run of the item is queued or running | Stop it first, with a reason, then repeat |
| `work_item_held` | Another session holds the item | Wait until it ends, or ask its owner or a maintainer |
| `uncommitted changes` | `--item` needs a clean clone for its worktree | Commit or set the changes aside, or use `--no-worktree` |
| The session ended while you worked | It was revoked, or expired | The CLI says why; your work stays in your directory, push it yourself |
| `the push was refused` | Your forge refused the branch | Push it yourself once it allows it |
