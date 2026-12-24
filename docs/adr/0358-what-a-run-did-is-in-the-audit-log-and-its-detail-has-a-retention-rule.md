# 0358 — What a run did is in the audit log, and its detail has a retention rule

- **Status**: accepted, 2026-12-23
- **Concerns**: `apps/api` (`services/run_audit.py`, `services/data_retention.py`, `services/run_compaction.py`,
  `GET /platform/data-retention`, `tranibor-admin data prune`, migration `9c4e2a7b1d58`), the console's Data
  retention page, the chart's `global.dataRetention`; builds on
  [ADR 0182](0182-the-audit-log-is-a-hash-chain-the-database-keeps.md) and
  [ADR 0221](0221-the-audit-log-forgets-a-verified-prefix-behind-a-checkpoint-written-first.md)

## Context

No agent appeared as an actor in the audit log: what a run did lived only in its journal (`run_events`) and a
few tables. That journal is most of the database and nothing removed it; the written procedure was SQL run by
hand. Removing it would also have removed the only account of what the run did.

## Decision

### 1. One `run.finish` entry per ended run

- One pass of the API writes it, over `runs`, rather than each of the writers that close a run (some close with
  a bulk `UPDATE`). It claims the run by a conditional update of `runs.finish_audited_at` in the transaction
  that writes the entry, so every replica may run it and a run is written once. A run resumed after waiting for
  a person ends again and gets another entry (`resumption`).
- The actor is the agent (`actor_kind` `agent`, its registry id, or its slug when it has none); a job or a
  decision step is the platform's (`system`).
- The entry holds names, ids and figures: agent and version, work item, step, stage, model, who it acted for,
  status, duration, cost, tokens, the number of platform tool calls, and the external writes counted by
  `connector.operation` (at most 50 names). Never a prompt, an argument or a message.
- It is written at least a minute after the end, and waits up to 15 minutes for the run's spend. The erasure of
  a project or of a member's space writes, in its own transaction, the entries the pass had not written yet.

### 2. Personal use is for that person alone

A run in a personal space is written with `personal: true` and its figures. It names no person, space, ticket
or work item, nor an agent that is not known to be a shared one (the actor is then `personal`). A run's id
holds its work item's, so the entry calls such a run `run:` followed by the first 32 hex characters of the
SHA-256 of its id: whoever holds the run can find the entry, and the entry does not lead to the run.

### 3. A rule per kind of data, off by default

- Kinds and floors in days: run detail (30), platform events (30), webhook deliveries (7), received events (30),
  network decisions (30), assistants' tool reads (90). `0`, the default of every kind, keeps for ever. A rule
  below its floor stops the API at start-up and the chart at render time.
- Run detail goes only for an ended run past the rule **that has its entry**; a run without one gets it first,
  marked `backfilled`; one that cannot get it keeps its detail, does not hold the others back, and the pass is
  reported failed. The gates' verdicts (`gate.outcome`) stay: they are the evidence of what let the work item go on.
- The audit log and the cost ledger have no rule here.
- Deletes are in batches, `FOR UPDATE SKIP LOCKED` on PostgreSQL, with a pause; one replica runs the pass of an
  interval.

### 4. Compaction, off by default

For a run ended for longer than a delay: consecutive text fragments become one line, each tool call keeps its
opening line and one line with its final state, and only the last list of available commands stays. The
transcript reads the same. A live run is never touched, and a late batch for a compacted or emptied run is
accepted as nothing.

## Consequences

- Once a run's detail is removed, its transcript holds only its gate verdicts, and what is computed from the
  journal for that run is empty or partial: context breakdown, access report, answer and handoff recap, the
  agents' tree, the activity's step counts, a personal job's counts, and the refusals counted by the denials
  gauge. The entry, the run's row and the cost ledger stay.
- The entry's writes come from governed actions that went out; what an agent's own built-in tools did is not in
  it.
- The first upgrade records only the runs that ended in the last seven days, up to 200 a minute; older ones are
  recorded when the run-detail rule reaches them.
- The migration builds its indexes in the transaction: on a large `run_events`, writes wait while it does.
- `audit_log.target_id` is widened to 128 characters: a run's id may be that long.
