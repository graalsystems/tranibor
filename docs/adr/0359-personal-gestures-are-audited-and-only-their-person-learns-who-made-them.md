# 0359 — Personal gestures are audited, and only their person learns who made them

- **Status**: accepted, 2026-12-23
- **Concerns**: `apps/api/src/tranibor_api/services/audit_personal.py`, `services/audit_reading.py`,
  `services/assistant_usage.py`, the routes of a person's discussions, memory and task subscriptions,
  `tests/architecture/test_every_change_leaves_a_trace.py`; builds on
  [ADR 0276](0276-an-audit-entry-has-a-page-and-shows-its-own-link-not-the-chains.md)

## Context

Personal use of an assistant wrote nothing to the audit log: a discussion opened, stopped, given another model or
deleted (unless it held a file), a person's memory corrected, erased or exported. Some sixty of the routes that
change something never reached the audit writer, and nothing stopped the next one. The product owner's rule: the
audit records **gestures, never content**, and a person's detailed usage is for that person alone;
administrators see team totals only.

## Decision

1. **One row per gesture**, ids and closed values in the payload: `conversation.create`, `.delete`, `.stop`,
   `.model`, `assistant.memory.edit`, `.erase`, `.export`, `assistant.task.update`, `.delete`, and
   `space_automation.pause`, `.resume`, `.delete` (an automation switched or removed from the person's own space,
   ADR 0348 §8). Target: the discussion, the assistant installation or the automation. No title, no text, no subject.
2. **No row for a rename** (a title is content, and the gesture carries no risk), a pin, an effort, a message or a
   turn (the turns are booked in the cost ledger). No row for a purge by retention: it is nobody's gesture.
3. **One row per discussion opened**, not one per day or per person: about a hundred a month today, thousands
   later, which is small beside what runs write, and it is the row the deletion answers to.
4. **The actor is masked at reading** for a closed set of personal actions (`PERSONAL_ACTIONS`, plus an artifact
   erased with its discussion): anybody but the person gets no id, e-mail or name, and no `filename` or `name`
   from the payload. Whatever selects or matches rows by their actor (the filter, a search, a person's page) takes
   `attributable_to(reader)`, or the answer itself would say who it was. The chain and its export keep the actor.
5. **Team totals** are a read of the cost ledger, `GET /orgs/{org}/assistant-usage`, under `audit:read`, with
   cells under five people withheld. API only: the console's JavaScript budget left no room for a card.
6. **A route that changes something reaches `audit.record`** or is listed with its reason in
   `tests/architecture/silent_routes.tsv`, which can only shrink. The reading is static and follows names, not
   objects, so it errs towards asking for a reason.

## Consequences

- An administrator can count how often personal gestures happen, not who made them, through the platform.
- It is a mask, not a secret: the database, the SIEM export, the hash of a chained entry, and rows about shared
  things that name a discussion can all say who. The cost report grouped by `person` (ADR 0344 §9) still names
  people and their spend; this decision does not change it, nor the list of members' spaces with each one's
  amounts and counts (ADR 0348 §7).
- A discussion has no sharing and no switch for its tools, so there is no row for either.
- The guard does not prove that a row is written on every path, nor that it says enough.
