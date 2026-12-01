# 0230 — A discussion is about something: everything, a project or a work item

> **Amended by [ADR 0236](0236-every-member-can-ask-a-house-assistant-installed-started.md)** (2026-11-30): §5 (the house assistant is the default before the first ready assistant), §6 (the entry is `/ask`, with search, pin, rename, retention and a banned-words test) and §9 (a persistent non-modal side panel).

> **Amended (S63-39, 2026-11-30)**: point 3 is **superseded** by [ADR 0235](0235-a-discussion-starts-somewhere-and-every-tool-it-calls-is-booked.md): a discussion's scope sets defaults, not a
> fence; the platform readers are offered in every scope and limited by the person's rights and the
> discussion's organisation. Point 1 is amended: the scope is where a discussion starts, not what it is
> limited to. The tools are booked on one path ([ADR 0235](0235-a-discussion-starts-somewhere-and-every-tool-it-calls-is-booked.md) point 4). The other points stand.

> **Amended by [ADR 0237](0237-a-file-dropped-into-a-discussion-is-that-discussions-private-source.md)** (2026-11-30): §8, handing a discussion's file to the ticket is an explicit option, never a default.

- **Status**: accepted, 2026-11-30 (product owner's brief of 2026-11-30, inspired by orca.dev's chats
  tied to a scope); stories S63-31 to S63-38
- **Concerns**: `agent_sessions` (`kind = conversation`), `GET /me/conversations`, the assistant
  conversation's tools, the console (`/conversations`, project and work item pages, the launcher);
  amends [ADR 0139](0139-an-assistant-through-the-mcp-door-and-an-embedded-component.md) (the
  console is a surface with a scope, not only an embedded component),
  [ADR 0154](0154-the-terminal-is-a-surface-of-the-platform.md) and
  [ADR 0187](0187-the-workspace-is-one-screen-and-the-flow-is-live.md) (the web gets the terminal's
  chat, scoped the same way); consumes [ADR 0201](0201-a-person-hands-files-to-a-work-item.md)

## Context

The console has an assistant conversation page, but a person must first find "Assistants", pick an
installation, and then talk to something that knows nothing of the project or ticket they were
looking at. The first draft of this work (a generic side panel on every page) would have made that
easier to reach and no more useful. Reading the code shows why:

1. **An assistant's turn reads no platform data.** `conversation_extras` offers knowledge bases,
   memory, proposable writes, tasks and `launch__*` tools, plus the connectors bound as needs. The
   work item, spec, plan, runs, artefacts, pending decisions and activity that the console shows are
   served to MCP-door clients (`mcp/tools.py`: `search_work_items`, `get_work_item`, `summarize_run`,
   `list_pending_decisions`, …) but not to an assistant's agent. A "chat about this ticket" would
   therefore be decoration: the page's `context` is a hint that `_check_context` accepts only when
   the assistant's embed declares a `context_schema`.
2. **A conversation has no subject.** `agent_sessions.project_id` is the person's personal space
   (ADR 0134); `context` is free-form and unindexed. Nothing can list "my discussions about this
   project", and the list at `/conversations` is flat.
3. **The picker is the first screen.** Choosing an installation, with its status and "memory,
   accounts and tasks", is an administrator's question, not an end user's.

## Decision

1. **Three scopes, inferred from where the person is.** `everything` (the organisation: home and
   the launcher outside a project), `project` (a project page), `work_item` (a work item page). The
   console shows the scope as a visible chip the person can change before the first message
   ("About: PROJ-42 · Everything"); it cannot change once the conversation has started.
2. **The scope is stored on the conversation**, not only in `context`: `scope_kind`
   (`organisation` | `project` | `work_item`) and `scope_ref` (the project id or the work item
   id, never a slug or an `ACME-101` reference, which can be renamed; names are read on show and only
   if the person can still read the subject), both nullable-by-default as `organisation`, indexed with
   `user_id` and `last_activity_at`. `GET
   /me/conversations` filters on them and returns, for each, the title, `last_activity_at`, the scope
   (with a display name) and the number of pending proposals. This is a contract change (S63-32).
   `context` stays what the surface tells the agent; it no longer carries the subject.
3. **Project and ticket chat reads the platform, as the person.** A conversation of scope `project`
   or `work_item` is offered read-only platform tools, built on the MCP door's own implementations so
   that there is one reading code: project overview and workflow, search and get work item (spec,
   plan, status), run summary, artefacts, pending decisions, recent activity. They run with the
   person's identity and organisation roles, **never wider than the console**: a person who cannot
   open a project cannot discuss it (404 on opening, same as the console), and a tool answers only for
   the conversation's scope plus what that scope contains. Without this story (S63-33) the project and
   ticket panels are not shipped: they would be decoration.
4. **The assistant reports, then acts when the person says so.** The assistant reads freely; every
   write stays a proposal (ADR 0158, S63-10): a card says what will happen, with Confirm and Cancel,
   and after confirmation links to what was created. No new write path: the existing
   `/me/conversations/{id}/actions` confirm/refuse.
5. **A default assistant per scope.** An organisation setting (administrator) names which installed
   assistant answers in Everything, Project and Ticket. The person is not asked to choose; a
   secondary "Ask a different assistant" remains. When the scope has no default, the first ready
   assistant of the person's audience answers; when there is none, the empty state says so. S63-34.
6. **Discussions, not conversations, in the UI.** `/conversations` becomes "Discussions": grouped and
   filterable by scope, with title, last activity and pending proposals, resumable. A project page
   has a "Discussions" panel and a work item page a "Discussion" panel, each listing "your discussions
   about this" and opening one. Each scope has three or four suggested prompts ("Why is this ticket
   waiting?", "What changed in this project this week?", "Turn this into a request for the team").
   No end-user screen shows "installation", "agent version" or "launch binding"; those stay in
   `/assistants/manage`.
7. **Discussions stay personal.** A conversation is its person's (ADR 0134), including on a shared
   ticket: no one else reads it. A shared ticket discussion is a later decision with its own ADR (who
   reads it, the retention of a text that names several people, the erasure of one participant,
   RGPD). Until then, the work item page lists only the viewer's own.
8. **Files on a ticket discussion go to the work item** through ADR 0201, only when the workflow
   declares `metadata.attachments`; otherwise the drop zone is absent. The terminal side is the CLI's.
9. **The launcher stays, as a quick entry to the current scope** (Ctrl+/ or the header button): it
   opens the same discussion surface for the scope inferred from the page, with "Open full page". It
   is not a second implementation: it hosts the same `ConversationThread` the page does.

## Where the brief was challenged

- The brief's "Everything" scope covers the launcher and home; it does not mean the agent sees every
  project. Without a project it reads only what the person's rights list (search, pending decisions),
  with the same limits as the MCP door.
- Page `context` is no longer the carrier of scope; it is kept only for assistants that declare a
  `context_schema`, as a hint beside the stored scope.

## Consequences

- One contract change (`scope_kind`, `scope_ref`, list filters, `pending_proposals`) and a default-
  assistant organisation setting; no new write path.
- Conversations opened before this ADR are `organisation` scope.
- The read tools make an assistant's turn more expensive and more sensitive: they are metered like
  any tool call, audited in the conversation transcript, and bounded in size (the MCP door's limits).

## What this does not prove

- Quality of the answers on real projects and tickets; that is evaluated per assistant, not by this
  ADR. Shared discussions and retention of a shared transcript are not decided.
