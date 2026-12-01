# 0232 — A workflow's action writes fields and a note on its own work item's tracker

- **Status**: accepted, 2026-11-30 (asked by the product owner on 2026-11-30, from finding #2422)
- **Concerns**: [ADR 0035](0035-governed-actions-in-the-core.md) (governed actions), [ADR 0197](0197-a-workflow-files-a-work-item-in-another-project.md)
  (the other core effect that goes through a tracker), [ADR 0228](0228-servicenow-is-a-built-in-tracker.md)
  (ServiceNow is a core tracker), ADR 0233 (a template may accept several
  trackers, #2436), `apps/api/src/tranibor_api/effects.py` (`tracker.update`)

## Context

A governed action's effects write into systems that are not ours. The core ships `connector.call` (an
operation of an organisation connector), `check` and `work_item.file` (a work item filed in another project,
ADR 0197). None of them writes on the action's **own** work item through its project's tracker. The
ServiceNow plugin's triage workflow writes the classification the service desk settled with two
`connector.call`s to the plugin's server (`update_record`, `add_work_note`). Where that server does not run
(Docker Compose, a laptop: ADR 0096), a project on the core's ServiceNow tracker (ADR 0228) had no governed
way to write it back, though the tracker adapter already knows how (`set_fields`, a work note).

## Decision

1. **A core effect `tracker.update`**, `{fields: {<name>: <value>}, note: <text>}`, at least one of the two.
   It writes on the action's work item, under its key, through its project's tracker, built as the
   platform builds it everywhere else (`project_tracker`: Jira, GitHub, GitLab, Azure Boards, ServiceNow, a
   plugin's server).
2. **The adapter's rules hold.** The fields go through `set_fields`: ServiceNow writes its updatable fields
   only and refuses `priority`, a reference field takes a sys_id, and the bookkeeping fields are skipped. The
   note goes through `upsert_status_comment` (a work note on ServiceNow, never a customer-visible comment). A
   field the tracker refuses refuses the action (`EffectRefused`); an unreachable tracker fails it, to be
   retried.
3. **Idempotent under its key.** The same values written again change nothing. The note carries a marker of
   the effect's key (`tranibor:action:<key>`), so a replayed effect leaves one note.
4. **Policy `approval`**, as `work_item.file`. The effect also refuses an action that is not approved:
   nothing is written on a proposal.
5. **An internal tracker writes nothing outside.** The work item already lives in the platform; the effect
   answers `written: false`.
6. **No compensation.** A tracker keeps no earlier value the platform could restore. A workflow puts this
   effect last; a later effect's failure does not undo it.

## Consequences

- The ServiceNow plugin can ship a triage workflow that runs on the core's ServiceNow tracker alone: the
  agent reads the incident from the work item, the service desk settles the classification, and
  `tracker.update` writes it with a work note. That workflow and its template are the plugin's
  (`tranibor-agents`), and need a core that declares the effect (the plugin's floor).
- The answer `{key, fields, note, tracker, written}` lets a later effect or the journal cite what was written.
- Nothing changes in the contracts: an effect's name is a free string in `workflow.schema.json`, and an
  unknown one was already `forbidden`.

## Rejected alternatives

- **A state's `tracker:` block writing fields.** The states already move the tracker's status, without a
  person's decision on the values; a classification settled by a person belongs to an approved action.
- **Leaving it to `connector.call`.** It needs an organisation connector that serves the operation. The core
  tracker is a project connector and has no operations.
