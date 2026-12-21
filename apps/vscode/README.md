# Tranibor for Visual Studio Code

Work through your Tranibor platform from the editor: what runs on it — work items, workflow stages, agents —
what it spends, and what waits for you.

**Nothing runs on your machine.** The extension is a surface of the platform
([ADR 0155](https://github.com/graalsystems/tranibor/blob/main/docs/adr/0155-the-editor-is-a-surface-of-the-platform.md)):
it calls your instance's API under your own identity and shows what the platform serves. Agents, tools and models
run in the platform's sandbox, under its budgets, audit and approvals.

## What it shows

- **Live** (in the Tranibor view of the activity bar): what runs on your instance — project, work item, then each
  run, agent session or conversation turn, with its state (an icon, a word and your theme's colour), elapsed time,
  tokens and cost so far. A figure the platform does not know reads `—`, never 0.
- **The status line**: `N running · — waiting for you · $X today`. "Waiting for you" reads `—` until your instance
  can list it.

- **Work on a work item here** (right-click a work item of the Live view, or run the command and type its
  key): **Tranibor: Work on this work item locally** opens a terminal of the editor and runs
  `tranibor code --item FON-123` in it. The terminal opens in your workspace, so open the clone of the project's
  repository first, and have the [`tranibor` CLI](https://graal.systems/en/docs/agentic-platform/) installed and
  signed in as yourself. The CLI does the session (it pauses the item, checks out its branch, starts your coding
  tool and hands the item back); the editor reimplements none of it.
- **The handoff**: **Tranibor: Show the handoff of a work item** opens, as a Markdown page, what a person needs to
  take an item over: its state, the specification, what the last run did, the gates that refused it and the end of
  the check log. It needs the right to control the project's work items, and it opens nothing on the platform.

Sign in with **Tranibor: Sign in** and your own API token (the console: My account → API tokens). It reads what
you may read; it decides nothing.

## Settings

- `tranibor.instanceUrl` — your instance's address, as you open its console.
- `tranibor.organisation` — the organisation the views show.

## Privacy

No telemetry. The extension talks to the instance you configure, and to nobody else.

Apache-2.0, © GRAAL.SYSTEMS SAS.
