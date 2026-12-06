# 0235 — A discussion starts somewhere, the person's rights are its only fence, and every tool it calls is booked

- **Status**: accepted, 2026-11-30 (product owner's review of the "Ask" redesign, 2026-11-30); stories
  S63-39 to S63-48
- **Concerns**: the assistant conversation's turn (`services/conversation_respond`, `conversation_extras`,
  `assistant_reads`, the cost ledger), the MCP door's readers (`mcp/tools.py`), `POST /me/conversations`,
  the SSE stream of a turn, `ask_assistant`, `tranibor ask`; **supersedes**
  [ADR 0230](0230-a-discussion-is-about-something-everything-a-project-or-a-work-item.md) point 3 (a tool
  answers only for the scope's own contents) and [ADR 0159](0159-an-assistant-may-read-the-organisation-s-knowledge-bases-by-reference.md)
  on per-person answer variance; **amends** ADR 0230 point 1,
  [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md) (compression, the tool-call
  cap), [ADR 0139](0139-an-assistant-through-the-mcp-door-and-an-embedded-component.md) and
  [ADR 0154](0154-the-terminal-is-a-surface-of-the-platform.md) (`about` on `ask_assistant`, `tranibor ask
  --about`); **enforces** [ADR 0133](0133-a-plugin-ships-an-assistant-an-organisation-installs-it-for-an-audience.md)
  point 6 (personal data is governed by code: every read is journaled); **amended** 2026-12-04 by S63-94
  (point 3: no card for a discussion about everything)

## Context

Reading the code against ADR 0230 and the open stories S63-33 to S63-38 (PRs #2452 to #2457, all still open)
showed four gaps that a better screen would not close:

1. **A scope was a fence.** ADR 0230 point 3 limited a ticket discussion to its ticket (#2452's
   `WORK_ITEM_TOOLS` allow-list). "What is waiting for me?" asked on a ticket could not be answered, and a
   question about a second ticket needed a new discussion.
2. **A conversation's extra tools are not booked.** Platform, knowledge, launch and task tools run through
   `conversation_extras` with no ledger line, no `TOOL_CALLED` event, no injection guard and no
   `assistant_reads` line; only connector calls are booked, by `_book_the_tool_call`. The tool-call cap
   compares against the conversation's running `tool_calls`, not the turn's.
3. **Compression ignores the model.** A 12k tool result can push the previous turn out of the context.
4. **The door and the chat read differently.** The MCP door's readers are bound to the caller's project; the
   chat would have needed a second implementation.

## Decision

1. **A discussion starts somewhere, and the person's rights are its only fence.** The scope of ADR 0230
   (everything, a project, a work item) sets the **defaults** of the tools (the ticket or project an argument
   falls back to) and what the focus card shows. It is not a fence: a discussion may read anything the person
   can open in the console, in the discussion's organisation, and nothing more. A person who loses a right
   loses the read at the next call.
2. **Platform readers are written once**, in the MCP door (`mcp/tools.py`), and offered in every scope of a
   discussion through a wrapper that calls them as the person (`Caller(person, None, {"mcp:read"})`) with
   the discussion's organisation. They never cross organisations (the door's readers honour `ctx.org`, a work
   item key is looked up in the organisation and an ambiguous key is refused). Additive under ADR 0168.
3. **A focus card is built at every turn, as the person**, and injected as a **tail data block** (a data
   message after the history, replaced each turn, never accumulated), not in the system prompt, so the prompt
   cache holds and a right lost since the last turn applies at once. It carries what the surface shows: for a
   ticket its state, who it waits for, the last events, artefact names; for a project its counts and waiting
   decisions; for everything what waits for the person.

   *Amendment of 2026-12-04 (S63-94).* **A discussion about everything has no card, at any turn**: the card
   is built only for a ticket or a project scope (`focus_card` returns `None` otherwise). The card of what
   waits for the person was read by the model as "the focus shown" and named in answers about anything else
   (seen live on dev on 2026-12-03). What waits is read on demand, with `platform_whats_waiting`, and cited
   as a numbered source like any other read (point 6). The ticket and project cards say what the discussion
   is about and ask the model to name it by its key or its name, never as a card or a focus.
4. **One booking path for every tool call of a discussion** (`services/conversation_booking.book_call`):
   the injection guard under the personal space's policy, a `CostLedger` line with the session, the
   installation and the user, the `TOOL_CALLED` event, and one `assistant_reads` line with an explicit
   **subject** and **never the content** (ADR 0133 point 6). Connector, platform, knowledge, file, web,
   memory, task and launch calls all go through it. **The cap counts the turn**: the number of calls made in
   this turn is compared with the cap; `agent_sessions.tool_calls` stays the running total.
5. **Opt-in stream events.** A client that asks (`events: ["steps","sources","proposals"]`, optional on the
   message body) receives the SSE events `step`, `source` and `proposal`. Their names are deliberately
   outside `response.*`: a client that does not ask, or an old parser, sees exactly today's stream. Steps and
   sources are journaled as labels in the conversation's events and returned by `GET /me/conversations/{id}`.
6. **Numbered sources.** Every citable result of a turn (a passage, a work item, a run, an artefact, a page,
   a file) is numbered `[n]` in one registry per turn; `citations` stays for compatibility.
7. **Compression is relative to the model's input window**, not a fixed count, and an old tool result is
   replaced by a one-line receipt (tool, subject, size) rather than dropped. Amends ADR 0134.
8. **A discussion opened through a restricted MCP token inherits the token's project and scopes**:
   `ask_assistant` cannot be used to read what the token could not. `ask_assistant(about=…)` and
   `tranibor ask --about` (ADRs 0139 and 0154) start a discussion on a project or a work item.
9. **Answers differ by person because rights differ.** This supersedes ADR 0230 point 3 and the
   consequence of ADR 0159 that owners bind the bases their audience reads. Two people of one audience get
   different answers when they may read different things; that is the rule, not a defect. Evals run as
   **fixture persons** (ADR 0140): a suite names the rights of the person it plays.
10. **A project carries notes for Ask, written by its owners** (S63-66). `projects.assistant_notes` is
    markdown of at most 4000 characters, written through `PATCH /projects/{id}` by whoever holds
    `project:write` (the project's owners and the organisation's administrators), read by everyone who reads
    the project. A discussion receives them as **data, not instructions**, inside a labelled fence in the
    focus card (and in `project_overview`), only for a person who may read the project: they say how to
    answer ("client ACME; write in French"), they widen nothing, since the person's rights stay the fence.

## Rejected alternatives

- **A fence per scope** (#2452's `WORK_ITEM_TOOLS` allow-list). It makes "what is waiting for me" fail on a
  ticket and duplicates, scope by scope, a check the person's rights already make.
- **Metering only connector calls.** The platform and knowledge reads are the sensitive ones: without a ledger
  line, a reads-journal line and a guard, a privacy officer cannot answer "what did the assistant read".
- **The focus card in the system prompt.** It would break the prompt cache each turn and keep a lost right
  until the next conversation.
- **A second implementation of the readers for the chat.** The door's would drift from it.

## Consequences

- Every extra tool call of a conversation costs a ledger line and an `assistant_reads` line; the reads
  journal grows with usage and follows the retention of ADR 0133 point 6.
- A discussion can answer from more data than ADR 0230 allowed; the guard is the person's rights, tested
  with a right lost mid-discussion.
- No contract change in this ADR: every change it names is an optional field, a new tool, a new event behind
  opt-in or a new route (ADR 0168).

## What this does not prove

- Anything shipped: the stories S63-40 to S63-48 deliver it, each with a test that fails without it and a
  live check on the dev deployment with real data.
- The quality of the answers; that is evaluated per assistant (ADR 0140).
