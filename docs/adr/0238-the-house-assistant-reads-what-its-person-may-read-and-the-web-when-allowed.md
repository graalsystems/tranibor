# 0238 — The house assistant reads what its person may read, and the web when the organisation allows it

> **Amended by [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)** (2026-12-09): what the house assistant reads includes the MCP connectors opened to Ask, as the person; a source read does not taint the discussion (to confirm).

- **Status**: accepted, 2026-11-30 (product owner's decisions of 2026-11-30, after the chat redesign
  review, decision "scope"; story S63-68, built by the S63 stories that follow)
- **Concerns**: the assistant manifest (`knowledge`, a new additive value `reach: person`),
  `readable_bases`, `knowledge/access.visible_to`, a new `hidden_from_ask` flag on a knowledge base,
  an administrator screen "What Ask can read", `web_search`, `web_fetch` (a `WebCaller` that is a run or
  a conversation turn), `PolicyCeiling.web_search`, `record.context.tainted_restricted`, the injection
  guard; amends [ADR 0138](0138-the-knowledge-an-assistant-offers.md) §4 and its rejected alternative,
  [ADR 0083](0083-web-search-is-a-governed-tool-whose-backend-declares-what-it-keeps.md) and
  [ADR 0127](0127-an-agent-is-a-closed-set.md) (`tools.web`)

## Context

ADR 0138 and ADR 0159 let an assistant read knowledge bases bound at install. A member who asks the house
assistant (ADR 0236) a question about their organisation expects an answer from everything they may
already read, and sometimes from the web. Binding bases one by one is an administrator gesture the
member cannot see, and evals run as fixture persons (precedent ADR 0159, ADR 0235) cannot know which
bases a real person reads.

## Decision

1. **Knowledge `reach: person`** (a new additive manifest value, ADR 0168). The assistant may read **every
   base of the organisation where `knowledge/access.visible_to(principal, org, base, grants)` holds at
   this turn**, minus the bases an administrator flagged **`hidden_from_ask`** (opt-out). A base that
   becomes unreadable stops being served at the next turn. The person's rights are the only fence.
   Bases of the `personal` kind (ADR 0237) are never in this reach, except the current discussion's own
   files.
2. **Ranked by the focus, at most 8 bases per search.** `readable_bases(session, record)` ranks the
   bases by `served_to_project(focus)` and fans a search out over at most 8. When more are readable, the
   **truncation is visible** (a step says "searched 8 of 23 bases"). Retrieval is unchanged (hybrid RRF
   in `knowledge/index.py`); each source shows its base and document version.
3. **Stated limit: permissions are per base, not per document.** A broad SharePoint site indexed in one
   base is exposed to every reader of that base, exactly as `/knowledge` already exposes it. Bases must
   therefore be **configured per audience before** Ask is enabled, and the base-creation screen
   pushes "one base per audience". The administrator screen **"What Ask can read"** shows each base's
   real audience and its `hidden_from_ask` switch: information and an opt-out, not a barrier.
4. **The web, when the organisation allows it.** `web_search` is offered in discussions when the agent
   version names `tools.web` and `web_search.offered(session, personal_space)` holds, which means the
   personal space's policy under the organisation's `PolicyCeiling.web_search` (**born closed, off
   under `regulated`**). The redaction 422 (`query_redacted`) goes back to the model; the person sees
   **each query as a step**. Queries are fingerprinted in the ledger, not stored in clear
   (ADR 0083). `web_fetch` takes a `WebCaller` (a run or a conversation turn); its network is the
   personal space's effective network intersected with the assistant's.
5. **Taint, per call.** The first **restricted read** (ADR 0114: a restricted base passage or a marked
   work item) or **file read** in a discussion (ADR 0237) sets `record.context.tainted_restricted`.
   The rule is applied **at every tool call** in the booking wrapper (ADR 0235), not once per turn:
   from then on **the web tools are withdrawn for the rest of the discussion** and **every proposal
   carries the mark**.
   *(Wording amended by [ADR 0283](0283-the-prompt-cache-holds-a-stable-prefix-of-tools.md): "withdrawn" is at the
   call; the tools stay in the list so the prompt cache's prefix holds, and the call is refused.)*
6. **`web_fetch` only fetches URLs returned by the discussion's own searches.** A URL a person or a
   document pastes is not fetched; this closes the exfiltration path through a crafted URL.
7. **Web and file results go through the injection guard in `block` mode** (ADR 0235 §1): a page or a
   file that tries to give instructions is blocked, not summarised.

## Amendments to earlier records

- **ADR 0138 §4** (the knowledge an assistant offers is seeded and bound at install) and its **rejected
  alternative** (evals run as fixture persons): `reach: person` reads what the person may read; the
  evals still run as fixture persons (precedent ADR 0159 and ADR 0235) and prove the rule on fixtures,
  not on a real organisation's bases.
- **ADR 0083 and ADR 0127 `tools.web`**: web tools are available to conversation turns, not only to
  runs, under the same ceiling and redaction.

Each amended record carries an `Amended by` banner naming this record.

## Rejected alternatives

- **Bind every base at install**: invisible to the member, forgotten on every new base.
- **Per-document permissions**: they require an index with synchronised permissions for every source;
  out of scope (a later decision if the limit of point 3 proves too narrow).
- **Web and restricted content together, with a warning**: a warning does not stop a query from
  carrying a restricted passage.
- **An administrator allow-list of bases**: the product owner chose opt-out; the screen of point 3 is
  where an administrator hides a base.

## Consequences

- A badly configured base becomes visible in answers to everyone who may read it. This is the
  configuration responsibility the product owner asked for, and the screen of point 3 is how it is seen.
- A discussion that read something restricted cannot search the web any more; the person starts another.

## What this does not prove

- This is a decision record: no manifest value, flag, screen or tool change exists yet. The taint,
  the cap of 8 and the opt-out are proven by the stories that build them, each with a test that fails
  without it.
- It does not prove that bases of a real organisation are partitioned by audience; that is the
  administrator's work, before enabling Ask.
