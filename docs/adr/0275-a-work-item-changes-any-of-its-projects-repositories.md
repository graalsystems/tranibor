# 0275 — A work item changes any of its project's repositories

- **Status**: accepted, 2026-12-09, by the product owner ("a work item must be able to handle several
  repositories. A ticket is a business need; the technical split across repositories must not show in the
  tickets") — stream S58; supersedes [ADR 0124](0124-a-project-may-hold-several-repositories-a-work-item-works-on-one.md)
  point 2 ("a work item works on one repository") and its out-of-scope line "one change across several
  repositories in one work item: use a fan-out"; ADR 0124 point 1 ("a project may hold several
  repositories") stays. The default scope `all` and the sequential merge without revert confirmed by the
  product owner on 2026-12-09
- **Concerns**: the reserved field `fields.repository` and `documents.repository_fixed`
  (`tranibor_core.repositories`), the project key `delivery.work_item_scope` and `delivery.merge_order`,
  `NamedRepository.access`, `StageDelivery` and `ResultDelivery` (`tranibor_contracts.delivery`,
  `stage-input.schema.json`, `stage-result.schema.json`), the `WorkItem` DTO and `GitToken` (`openapi.yaml`);
  the orchestrator's git activities (`activities/repositories.py`, `stage.py`, `job.py`, `run_network.py`,
  `outcome.py`, `decision.py`, `judged.py`); the software-delivery plugin (`source_control.py`, `facts.py`,
  `gates.py`); the runner's workspace (`workspace.py`, `runner.py`, `scope.py`) and the Tekton executor; the
  git token (`POST /internal/runs/{id}/git-token`), the run's network (`services/network.py`), the webhook
  dispatch (`routers/webhooks.py`, `tracker/github_events.py`, `azure_devops_events.py`); a new
  `change_requests` table; the console's ticket page; builds on
  [ADR 0008](0008-idempotence-and-run-id.md) (idempotence),
  [ADR 0070](0070-network-access-is-bounded-and-enforced-per-run.md) (the run's network),
  [ADR 0073](0073-github-app-installations-are-discovered-not-typed.md) (installations claimed per owner),
  [ADR 0118](0118-what-the-tracker-says-about-a-ticket-is-a-reserved-field.md) (a reserved field),
  [ADR 0119](0119-an-agent-declares-the-workspace-it-needs.md) (the workspace a run sees) and
  [ADR 0171](0171-what-is-merged-is-what-was-judged.md) (what is merged is what was judged)

## Context

ADR 0124 let a project hold several repositories and kept every work item on one of them, its target:
one branch, one pull request, one diff, one set of checks. A change that spans repositories was meant to
be a fan-out (ADR 0057), one child work item per repository, joined by a parent.

That is the split the product owner refuses. A ticket is a business need — "rotate the platform's
certificate authority", "rename the tenant field" — and the person who files it neither knows nor should
have to say which of the platform team's repositories (ADR 0124's example) it touches. A fan-out makes
the tracker show one ticket per repository, asks whoever files the need to pre-split it, and joins
changes that must be judged together (the API and its client) as if they were independent.

Today the single-repository assumption sits in every layer: the core resolver returns one target, the
stage input carries one `delivery.repo`, the runner clones one repository at the workspace root, the
token is minted for one repository, the gates read one diff, `item.pr_url` holds one pull request, and the
webhook dispatch matches an event to `<repo>#<n>` built from the event's own repository — so a pull
request, check or merge event on another repository than the issue's is dropped
(`_work_item_from_branch` in `tracker/github_events.py`, the same branch key in `azure_devops_events.py`).

## Decision

1. **Scope.** A work item changes a **set** of its project's repositories, its scope.
   `fields.repository` stays the one reserved name: a string is one repository (exactly today's
   behaviour), a list is several. Absent, the scope is given by a new project key
   `delivery.work_item_scope: all | primary`, default `all`. The behaviour change is stated plainly: an
   unfixed work item of a project that already holds several repositories moves from "primary" to "all";
   work items with `documents.repository_fixed` keep their one repository. A scope holds at most
   **10** repositories: a project of more that does not set the key works on its primary alone, and
   setting `all` there is refused.
2. **Fixing.** The scope is fixed at the first git activity, as ADR 0124 fixed the target
   (`documents.repository_fixed`: a string for one, a list for several). Widening a fixed scope is always
   allowed; removing a member that has a pushed branch or a pull request is refused (409).
3. **Workspace layout.** A scope of one is today's root layout, byte for byte. A scope of several clones
   each member under `<root>/<name>/`, each its own git directory with its own DoD commands. Allowed and
   denied paths, and diffs, are workspace-relative (`<name>/...`).
4. **Read-only members.** `NamedRepository.access: write | read` (default `write`): a `read` member is
   cloned and never pushed, and never a scope's lead nor the project's primary.
5. **Change set.** Each member with commits gets a branch (its own `branch_for`) and its own pull request;
   the pull request bodies are cross-linked. The change set is stored in a new `change_requests` table
   (organisation RLS, unique `(work_item_id, repository)`, index `(repo_path, branch)`). `item.pr_url`
   stays and names the lead member's pull request (the primary if it is a member, otherwise the first one
   opened). The `WorkItem` DTO gains `workspaces[]`, `change_set[]` and one `change_request` link per pull
   request (`links` is already an array). Release trains stay per `pr_url` (out of scope).
6. **Gates aggregate** into one `DeliveryFacts`: the diff is combined, with prefixed paths, so the size and
   scope bounds apply to the whole change; `ci_green`, `review_approved`, the scans and the provenance are
   worst-of (any fail fails, any pending is pending). `judged_commit` becomes a per-repository map (the
   legacy single record is still read). Check-runs are published on each member.
7. **Merge.** The order is `delivery.merge_order`; by default the secondaries in declaration order, the
   primary last. Merging is sequential and stops at the first failure; a merged member is never reverted;
   the change set becomes `partially_merged` and the work item escalates, naming what merged and what did
   not. A replay skips the merged members. An asynchronous merge queue: `merge_pr` returns `pending` and the
   workflow polls, behind a `patched` marker.
8. **Credentials and network.** One installation token per owner, covering the scope's repositories of
   that owner (`contents: write`), and a second one, `contents: read`, for that owner's `access: read`
   members. The runner hands a token only to a member whose https github.com URL names a repository the
   grant lists, never by owner name alone (a group of the same name on another forge gets none). Every owner must be claimed by the organisation (ADR 0073); an
   unclaimed owner is refused at `prepare_stage`, before any budget is spent. The run's network hosts are
   the union of the members' hosts.
9. **Events.** Webhooks match `(repository, head branch)` against `change_requests` before the
   `<repo>#<n>` regex fallback. This fixes today's bug: a pull request, check or merge event on another
   repository than the issue's is dropped (`tracker/github_events.py`, `azure_devops_events.py`).
   `scm.pr.merged` reaches the workflow only when every member is merged.
10. **Console.** The ticket page shows the scope ("all 4 repositories") and the change set; there is no
    repository picker (narrowing stays an API or field gesture).
11. **Tracker births.** An issue born in a secondary repository no longer narrows the scope (amends S58-04,
    `_secondary_repository_field` in `routers/webhooks.py`).

## Out of scope

- **Release trains** stay per `pr_url` (the lead member's pull request).
- **An atomic merge across repositories**: no forge offers it (decision 7 states what happens instead).
- **A repository picker in the console** (decision 10).
- What ADR 0124 left to the primary stays the primary's (readiness, knowledge bases a template ships,
  eval cells' toy repositories, the default workflow of ADR 0110), and GitLab still relies on the
  connector's Maintainer token reaching every repository of the project.

## Consequences

- A project with one repository, and a work item whose `fields.repository` is a string, behave exactly as
  today; every existing test runs unchanged.
- An unfixed work item of a project that already holds several repositories widens from the primary to
  every repository of the project, unless the project sets `delivery.work_item_scope: primary`.
- Version skew is loud: a runner older than this decision refuses `delivery.repositories` (the contract
  forbids extra keys), and the orchestrator emits it only when the scope holds several repositories.
- The blast radius widens: an instruction injected through a file of repository A can edit repository B.
  The mitigations are `access: read`, deny paths, the cap of 10, and tokens minted per owner for the listed
  repositories only, for one hour, held in memory.
- Every stage clones the whole scope; an agent that declares `workspace: none` still clones nothing.
- Idempotence (ADR 0008): one `change_requests` row per member, committed as soon as its pull request
  opens; the forge returns the pull request already open on a branch; pull request bodies are rewritten
  deterministically; a merge already done at the judged SHA is skipped.
- Temporal: only the merge loop changes workflow code (a `patched` marker and a recorded history);
  activity inputs are unchanged and result shapes only gain fields.

## Delivery

One pull request per slice, in waves {S58-05, S58-06} → {S58-07, S58-09, S58-10} → {S58-08, S58-11,
S58-12, S58-16} → {S58-13, S58-15} → {S58-14} → {S58-17}.

| Story | Slice | Depends on |
|:--|:--|:--|
| S58-05 | this decision, and ADR 0124's status note | — |
| S58-06 | contract-change: `StageDelivery.repositories`, `repositories_of`, `ResultDelivery.repositories`, `NamedRepository.access`, `merge_order`, `work_item_scope`; the stage-input, stage-result and project schemas; OpenAPI `GitToken.grants[]`, `WorkItem.workspaces`, `change_set`; a multi-repository stage-input example | — |
| S58-07 | the core scope resolver (scope, unknown names as a list, fixing a scope) and `activities/repositories.py` | S58-06 |
| S58-08 | the API: births, `PATCH`, the DTO, tracker births (decision 11) | S58-07 |
| S58-09 | the runner's multi-repository workspace (`workspace.py`, `runner.py`, `scope.py`, DoD per member) | S58-06 |
| S58-10 | tokens per owner, the network union, the Tekton executor | S58-06 |
| S58-11 | the stage and job input | S58-07, S58-10 |
| S58-12 | the `change_requests` table and the pull request effects (open, ensure, collect, scope), the judged map | S58-07 |
| S58-13 | gate aggregation (`facts.py`, `gates.py`) | S58-12 |
| S58-14 | the ordered merge, the change-set merge `patched` marker and replayed histories | S58-12, S58-13 |
| S58-15 | event correlation (webhook dispatch, the parsers) | S58-12 |
| S58-16 | the console's scope and change set, no picker | S58-06, S58-08 |
| S58-17 | a demo with two fake repositories, the documentation, the status rows | all |

## Alternatives rejected

- **A fan-out per repository**: it shows the split, which the product owner refused.
- **One combined pull request**: impossible across forges.
- **Lazy cloning through a tool**: it breaks the pre-admission of the run's network and token.
- **A new `fields.repositories` field**: it would invalidate the workflows that declare a `repositories`
  input.
- **The change set in `documents`**: the webhooks would have to scan JSON.
- **Advancing the merge from the API**: only the orchestrator acts on the judged commit (ADR 0171).
- **An atomic merge**: no forge offers it.
