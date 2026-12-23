# Plan 2026-12-23 — Scheduled automations: within the policy, and seen

Stream **S108**. Decision: [ADR 0356](../adr/0356-a-scheduled-automation-stays-within-the-organisation-s-policy-and-is-seen-by-its-owner-and-its-administrators.md).
Origin: the product owner's review of their own weekly automation ("I have no Automations tab", "it uses connectors
that were not authorised on the administration's page, and it works").

Where this page and the code disagree, the code wins and this page is fixed in the same pull request.

## Order

```text
S108-01 ADR, contract, migration ──┬─ S108-02 what a scheduled run may read ───┐
                                   ├─ S108-03 administrators' list, suspension ─┴─ S108-07 /admin/automations
                                   ├─ S108-04 an owner's tab and home block
                                   ├─ S108-05 the notice of a new version
                                   ├─ S108-06 the discussion's and the agreement's end
                                   └─ S108-08 a grant's limits as a form
S108-09 user documentation (after all)
```

S108-01 holds everything two stories would otherwise both write: the contract and its generated types, the one
migration, the backlog and the status rows. The other stories start from it at the same time and never touch
`packages/contracts` nor `migrations/`.

## The stories

| Story | Serves | Main files | Proof |
|:--|:--|:--|:--|
| S108-02 | `setAskConnectorScheduledReads`, `AskConnector.scheduled_reads`, `forbidden_reads`, `refused_reads`, 409 `not_on_schedule` | a new `services/scheduled_reads.py`, `recipe_tools`, `task_reads`, `automation_delegations`, `make_again`, `ask_sources`; the automation's page | a forbidden read answers by hand and is refused at the agreement, the schedule, the window and the call |
| S108-03 | `listOrgAutomations`, `suspendOrgAutomation`, `resumeOrgAutomation`, `ArtifactSchedule.suspended` | a new `services/org_automations.py` and router, `make_again`, `personal_notices`; the automation's page | the answer holds no title; a suspended schedule starts nothing and its owner cannot remake it |
| S108-04 | `ArtifactHead.schedule`, `listMyArtifacts?scheduled=` | `person_artifacts`, `automations`; `/artifacts`, the home | a tab and a block, absent without an automation |
| S108-05 | the notice, `SharedArtifact.made_at` | `make_jobs`, `automations`, `personal_notices`; a reader's page | one notice per version, none for a run that wrote none |
| S108-06 | `bounded_by`, `TRANIBOR_OFFLINE_SESSION_MAX_DAYS` | `assistant_retention`, `make_jobs`, `assistant_delegations`, `automation_delegations`, settings, the chart; the agreement's block | the retention pass leaves the discussion; the sooner bound wins |
| S108-07 | — (console) | `components/admin/automations*.tsx`, `/admin/ask` | both families, the switch, the list, the suspension |
| S108-08 | — (console) | `components/admin/automation-grants-admin.tsx` | a limit written from fields equals the JSON Schema sent |
| S108-09 | — (docs) | `docs/site/use/automations.md` | the page is in the instance's search |

## Not in this stream

- **S102-27** (#3723), testing the scheduled run now: its own pull request.
- **S91-38** (#3735), a row of the Artifacts page opening the artifact's page: its own pull request; S108-04 builds on
  its behaviour.
- **S105** (*My space*): every kind of thing that runs in a person's name. S108-04 is the artifacts' part.
- **Publishing by itself**: rejected (ADR 0335, option B).
