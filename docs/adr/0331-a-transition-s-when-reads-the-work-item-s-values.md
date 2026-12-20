# 0331 — A transition's `when` reads the work item's values, and a pull request's approval says its risk

- **Status**: proposed, 2026-12-18 (stream S101, story S101-06: the lead time of a real work item measured on
  2026-12-17, [the plan](../plan/PLAN-2026-12-18-ticket-lead-time.md)); accepted when the owner merges it
- **Concerns**: `workflow.schema.json` (`transition.when`, `$defs/outputCondition`: descriptions only),
  `tranibor_contracts.workflow.Transition.when` (its docstring), `tranibor_core.dsl.when_values`,
  `WorkflowEngine.{declared_outputs, item_values_needed}`, the interpreter (`last_stage`, `_when_values`, the
  patch id `when-reads-the-work-item`), the activities `load_context` and `work_item_values`, the local mode,
  `create_human_request` and `tranibor_orchestrator.activities.change_brief`, the console's decision card
  (`apps/web/src/components/change-brief.tsx`); amends [ADR 0106](0106-a-workflow-chooses-its-next-step-from-the-agent-s-answer.md)
  §1 and §6; reads [ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md)'s artifacts

## Context

A production work item took 2 h 37 from its triage to its verification on dev; its single longest wait was the
maintainer's pull request approval, 60 of those minutes. The triage had answered `risk: high, size: M`; the
review and the security review had approved, and the reviewer had listed suggestions it did not block on. None
of that was on the card: it asked "Approve the move to Pull request approved?", and the maintainer opened each
step to find out.

A project that wants a low-risk change to go through without that wait could not say so. ADR 0106 had `when`
read the outputs of the work item's **last** stage. At the pull request the last stage is the review, or the
release notes: `risk` is the triage's, four steps earlier, and a `when: { risk: low }` there never matched.

## Decision

1. **`when` reads the work item's values, the last stage's answer first.** For each name a `when` reads:
   1. **the last stage's answer** (the last agent, job or decision step), for a name its step declares
      (`outputs`, a decision's questions) or that it wrote;
   2. otherwise **the work item's value**: the latest version of the output of that name that a step of the
      work item produced in its current pass (ADR 0049 artifacts; a new pass reads none of the one before, as
      `last_outputs` does), when it is a single value: a text of at most 200 characters, a finite number or a
      boolean;
   3. found in neither, the name is missing, and the condition does not hold (ADR 0106 §3, unchanged).

   No operator is added: what changes is where the value is read, not how it compares.
2. **Precedence keeps ADR 0106 §3.** A step that declares `done` and stays silent leaves `done` missing: an
   older `done: false` of the same name never stands in for it, so a silent agent still takes the default and
   a loop cannot be kept going by a stale answer. The last stage's written value wins over the work item's on a
   name both hold.
3. **What is a work item's value.** An inline revision produced by a run of that work item, whose bytes still
   hash to its digest. A file, a document longer than a value, a revision a person, an application (A2A) or an
   assistant handed to the work item, or one altered in the database is never read: a person cannot route a
   work item by uploading a file named `risk`.
4. **Replay.** The interpreter asks for the work item's values only when a `when` leaving the state names
   something the last stage's step neither declares nor wrote (`item_values_needed`), and only then asks
   `workflow.patched("when-reads-the-work-item")` and runs the `work_item_values` activity, whose answer the
   history records. A workflow whose `when` read only the last stage's answer — every workflow before this
   ADR that worked — gains no command and no marker. A history recorded before the marker, where such a name
   never matched, replays the old way (`wi-when-reads-the-work-item-before-the-marker-S101-06.json`). The step
   whose answer is `last_outputs` (`last_stage`, its key) crosses a `continue_as_new` in the payload, and a
   restarted interpreter reads it back with `last_outputs` from the same run (`load_context`).
5. **A pull request's approval says what the steps answered.** When the platform asks a person to approve
   a step leaving a state a pull request was opened into (`does: open_pr`, or a stored workflow's `pr_`
   state), `create_human_request` adds to the request's payload, under `change_brief`: `risk` and `size`
   (the work item's values, else its columns), each step's latest `verdict` (or `*_verdict`), and the
   `## Suggestions` section of each step's latest `review_markdown` (or `*_review_markdown`), cut at 4,000
   characters. It is read from the work item's artifacts when the request is made; no agent writes a new
   output. The payload is free-form (`HumanRequest.payload`, `additionalProperties: true`): no API contract
   changes, and a request made before this ADR has no brief. The tracker's comment does not carry it: the
   review's text stays where the work item's readers read it. The console draws it above the decision's
   buttons.
6. **A policy that requires a person wins — and today none does.** We looked for one: the policy's
   `approvals.spec|prod|scope_change`, the software-delivery section's `delivery.approvals.merge`,
   `review.require_human_for_risk` and a transition's `review.humans.required: by_policy` are all accepted by
   the schema and enforced by nothing; ADR 0044 and ADR 0101 refuse them when a policy or a workflow is written
   (`policy.approval_not_enforced`, `policy.review_not_enforced`, `review.humans_not_enforced`). A person's
   approval is a human step of the workflow, and whoever may save the workflow (a maintainer) decides when it
   is skipped. Should a policy rule that requires a person be enforced one day, it will win over the
   workflow's `when`; this ADR adds none.

## The pattern

```yaml
  - { id: t-triage, from: inbox, to: triaged, by: triager, outputs: [size, risk] }
  # …
  - { id: t-open-pr, from: notes_written, to: awaiting_pr_approval, by: platform, does: open_pr }
  - id: t-approve-low-risk
    from: awaiting_pr_approval
    to: pr_approved
    by: platform
    when: { risk: low, size: S }
  - { id: t-approve-pr, from: awaiting_pr_approval, to: pr_approved, by: maintainers, on_reject: addressing_review }
```

Declared first, the platform's step is tried first; the maintainer's, without `when`, is the default the
validator requires (`when.no_default`). The merge's gates still judge the commit that is merged.

## Consequences

- A project routes on any earlier answer of its work item: a triage's risk at the pull request, a
  classification at the release. Existing workflows select exactly as before.
- The validator is unchanged: it already accepts a `when` on any output some step declares
  (`when.unknown_output`), which is now what is read.
- A maintainer approving a pull request reads the risk, the size, the verdicts and the suggestions on the
  card. Not shown: findings, the diff's size, the CI's state; they stay on the work item's page.
- Not decided here: conditions on a work item's fields, on gate outcomes, or across names (`a > b`), as in
  ADR 0106; a brief for an approval that is not a pull request's.

## Amendment, 2026-12-20: an approval or a task (LEARNING-187)

§5 was coded for a request of kind `approval` only. A human step whose transition carries a form (and an
attestation) asks a request of kind `task`: on an operator's production instance, LEARNING-187's
`t-approve-pr` (`by: maintainers`, with a form and an attestation) asked a task, and its card carried no
brief. The brief now goes with both kinds a person decides a step by (`JUDGING_REQUESTS`: `approval` and
`task`, the ones whose verdict judges the decisions before them, ADR 0121 §6), always on a step that
approves a pull request (`approves_a_pull_request`). A question, a scope change or any other request carries
none. The console reads it on the same two kinds, in the inbox and on the work item's page
(`requestBriefOf`).
