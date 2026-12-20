# 0342 — A platform finding is filed in the project the policy names

- **Status**: proposed, 2026-12-20 (a defect met on an operator's production instance on 2026-12-18)
- **Concerns**: `FindingType` and `FindingsPolicy` (`packages/contracts`, a `contract-change`), the
  `triage_finding` activity (`activities/findings.py`), the `report_finding` tool and the agents' invariants
  (`tranibor_playbooks`); builds on [ADR 0217](0217-a-workflow-declares-its-own-finding-types.md) and #3251

## Context

An agent reports what it meets outside its work item's scope with `report_finding`, and the platform files it as
a work item of the project the agent runs for. Some of what it meets is not the project's at all: the workspace it
was given, the runner, a tool missing from its sandbox, a token refused.

On 2026-12-18 the `learning` project received some fifteen work items about one such defect (a workspace
provisioned without a checkout, so every tracked file seemed deleted). Each agent that met it filed it again,
worded its own way. They filled the board the project's people read, each asked a decision nobody in the
project could take, and the people who could fix it, the platform's, never saw them. #3251 now makes a repeat of
an open work item one more occurrence; it does not move the first one to the people who own the defect.

## Decision

1. **A core finding type `platform`.** A problem of the platform the run works on, not of the project. It is
   valid in every workflow, as `security`, `docs` and `ux` are (ADR 0217). The `report_finding` tool offers it, and
   the agents' invariants say when to use it: the workspace they were given, the runner, a tool missing from the
   sandbox, a token refused.
2. **`findings.platform_project` in the policy.** The slug of a project of the same organisation. A `platform`
   finding is filed there instead of in the project where it was found. Absent, it stays where it was found, as
   before: nothing changes for a project that names none.
3. **Only in the same organisation.** The name is looked up among the organisation's projects. A name no project
   of the organisation holds keeps the finding where it was found, and the worker's log says why.
4. **Never from a restricted work item.** A finding of a work item marked by a restricted knowledge base stays in
   its project (ADR 0114): its content is for the readers of that work item.
5. **Deduplicated where it is filed.** The comparison of #3251 runs against the open work items of the named
   project, so the fifteen findings above become one work item and fourteen occurrences.
6. **Told, never started.** The work item it was found in gets a comment naming the project and the key. The new
   work item carries the labels `found-in:<project>` and `type:platform`, and its body names the project and the
   work item where it was found. It is never started by the finding's triage (`agent_ready` is false): the people
   of the named project decide.
7. **Not in the project's memory.** A platform finding is not a fact about the project's code: it is not written
   to the memory of either project.

## Alternatives rejected

- **A deployment setting naming one project for the whole instance.** It would file one organisation's findings
  in another's project, with their evidence.
- **Recognising platform problems from their wording.** The agent knows what it met; a pattern over titles would
  guess, and move a project's own defect out of its sight.
- **Opening an issue on the platform's public repository.** The evidence of a run is the operator's, not the
  vendor's, and an instance may have no way out.

## Consequences

- A project that wants its agents' platform findings out of its board sets `findings.platform_project`; the
  operator creates the project that receives them.
- A finding filed before this decision keeps its type and its work item.
- A workflow that declared its own type named `platform` keeps it for its work items (a workflow's declaration
  comes first, ADR 0217); publication now refuses a new one, as for any name the core owns.
