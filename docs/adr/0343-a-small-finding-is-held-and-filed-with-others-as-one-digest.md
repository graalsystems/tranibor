# 0343 — A small finding is held, and filed with others as one digest

- **Status**: proposed, 2026-12-20 (measured on an operator's production instance the same day)
- **Concerns**: `FindingsPolicy` and `FindingStatus`, the `tranibor.finding.held` event (`packages/contracts`, a
  `contract-change`), the policy engine (`tranibor_core.policy`), the `triage_finding` activity
  (`activities/findings.py`); builds on [ADR 0342](0342-a-platform-finding-is-filed-in-the-project-the-policy-names.md)
  and #3251

## Context

Every finding an agent reports becomes a work item of its own, and a work item of a development workflow costs a
specification, code, tests, two reviews and two approvals, whatever the finding says. On 2026-12-20 the
`learning` project of an operator's production instance counted 194 work items: 152 (78 %) were born of findings,
50 were delivered and 94 (62 %) cancelled. The findings cost 154 dollars over 853 runs, against 122 dollars over
373 runs for the 41 work items people planned. Among them: 60 `tech-debt`, 21 `docs`, 9 `ux`, 3 `flaky-test`, most of
them `low` (a documentation line, a metric label, an alert nobody asked for, two ADRs sharing a number).

#3251 makes a repeat of an open work item one more occurrence and ADR 0342 sends the platform's own problems to the
platform's project. Neither changes the price of a small, genuine finding: it still opens a work item, its own
workflow run and its own human approvals. A project can route findings to a workflow of their own by their
labels (`finding`, `type:<type>`, `severity:<severity>`), and one can qualify them before they are developed;
neither stops one line of documentation from being one work item.

## Decision

1. **`findings.hold_severities` in the policy.** A finding of a listed severity is `held`: a new finding status,
   with no work item. Empty, the default: every finding is filed, as before.
2. **`findings.hold_types` narrows it.** When it lists types, only those are held; empty, every type.
3. **Never `security` nor `platform`.** A security finding held would wait unseen, and a platform finding has its
   own home (ADR 0342): neither is held, whatever the policy lists.
4. **Never from a restricted work item.** A finding of a work item marked by a restricted knowledge base is filed
   as before (ADR 0114): a digest is read by the whole project.
5. **One digest per `digest_size` held findings** (5 by default, 2 to 50). The finding that makes the count files
   them all as one work item, labelled `finding`, `finding-digest`, `source:agent`, `needs-triage` and the
   `type:<type>` of each, its body listing each finding (title, type, severity, origin, occurrences, evidence cut at
   1,500 characters, suggested fix) in the order they were found. Each held finding becomes `created`, pointing at
   it. The digest is routed by its labels and started as a single finding's work item is
   (`auto_agent_ready_sizes`), so a project that qualifies its findings qualifies the digest too.
6. **A held finding is a candidate for deduplication.** Its repeat is one more occurrence of it, not a second
   held finding.
7. **Committed when filed.** As for a single finding (#744), the digest and its findings are committed as soon as the
   work item exists: a retry finds them `created`, and a retry of a held finding answers `held` and files nothing.

## Alternatives rejected

- **A digest on a schedule.** A count needs no clock nor a second workflow, and a quiet project's small findings
  wait no longer than its noisy one's; a schedule can come later on the same status.
- **Dropping small findings.** The evidence is real; the cost is in filing them one by one, not in keeping them.
- **Holding by the agent's estimate.** `S` says how long a fix takes, not whether it deserves its own pass.

## Consequences

- `learning` can hold its `low` documentation, debt, UX and flaky-test findings five at a time, and keep filing the
  rest one by one.
- The console's findings list filters on the new `held` status.
- Not done here, and next: comparing a finding with the work items closed without delivery in the last days (a
  finding cancelled as a duplicate comes back worded otherwise), and a held finding's human actions beyond those
  every finding has.
