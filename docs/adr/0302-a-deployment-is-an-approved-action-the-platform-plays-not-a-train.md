# 0302 — A deployment is an approved action the platform plays, not a train

- **Status**: accepted, 2026-12-14, the train removed 2026-12-16 (S58-30c); stories S58-28 to S58-30; amends
  [ADR 0035](0035-governed-actions-in-the-core.md) (an effect may be planned when its action is
  proposed) and [ADR 0006](0006-three-production-locks.md) (production has another way in); supersedes
  [ADR 0041](0041-approval-follows-what-the-batch-ships.md) and the release train of [ADR 0181](0181-the-contracts-speak-no-trade.md) round D; builds on
  [ADR 0224](0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md) (the profile
  `gitops/gitops@1`)
- **Concerns**: `tranibor_api.planned_effects`, `services/actions.propose`,
  `tranibor_software_delivery.gitops_sync`, the DSL's production lock, the console's transition form and approval page
- **Contract**: the description of `State.production`; no shape changes

## Context

A workflow reached production in one way: `via: release_train`. The train is a second engine beside the
workflow's: its own durable workflow per environment, its schedule, windows, soak, canary, freeze, approvals and
rollback, its page, its CLI, its section of the policy and its own connector kind (`cd`). Deploying a merged change
with Argo CD took a connector, a policy section, an environment and a schedule, none of which said "Argo CD syncs
these applications now".

Meanwhile three things it was built to provide exist elsewhere:

- an approval a person gives, with step-up and separation of duties, belongs to **governed actions** (ADR 0035);
- Argo CD itself is a **GitOps provider plugin** (`gitops-argocd`): its reads, its plan and its sync are operations
  with a policy, a journal and an idempotency key;
- schedules, deny windows, canaries and rollbacks belong to the **GitOps controller** (sync windows, Argo
  Rollouts) and to the workflow (`not_before`).

On the first production instance no project ever configured a `cd` connector and no release was ever made. The
projects that deploy do so with an agent that holds a sync tool, so that what runs is what a model chose to call.

## Decision

1. **`gitops.sync` is a governed effect.** A system transition's action carries it, with the applications to deploy
   (by default the project's `delivery.gitops.apps`, else its slug) and, when the organisation has several, the
   connector. Any connector that implements `gitops/gitops@1` serves it. No agent is involved.
2. **An effect may be planned** (`declare_planned_effect`). When the action is proposed, the plan reads the system
   and returns the concrete effects and a summary. The action stores those: `gitops.sync` becomes one
   `connector.call` of `sync_application` per application, and its summary (revision now → revision asked, what is
   created, updated, deleted, what blocks it) is the approver's reading. A planned effect adds no way to write: policy, approval
   conditions, journal, retries and idempotency are those of the calls it comes down to.
3. **What is approved is what runs.** The revision is read after the provider was asked to read git again, and
   written in the call. A commit pushed while the approval waits is not deployed. An application under automated sync
   takes no revision: the plan says it is not pinned.
4. **The platform reads on its own only what the policy allows.** `call_unattended` refuses an operation that needs
   an approval in this project. A plan that cannot be read is not proposed: the work item takes `on_fail`, with the
   reason.
5. **`applications_healthy` waits for the result.** A sync is asynchronous. The guarantee passes when every
   application runs the approved revision and is healthy; it waits while a sync or a rollout moves; it fails at once
   when the provider says the sync failed, and after `grace_minutes` (10) when the application is neither there nor
   moving. A guarantee that waits after an action needs `timeout_hours`: without it the work item returned to its
   state and proposed the action again (`action.wait_without_timeout`).
6. **No automatic rollback.** What a person approved is not undone on a health a controller may take minutes to
   settle. `on_fail` hands the work item to a person, who reverts in git or rolls back with the provider.
7. **Production has one door.** A `production: true` state is reached by a governed
   action whose `approval` is **written in the workflow** (through a carrier too, until S58-30c). Without it the project's policy could let every operation
   through and production would open with nobody. The lock does not ask which effect the action has: production is
   not always Argo CD.
8. **The release train leaves in steps.** The templates stop using it and it is marked deprecated (S58-29); it is
   removed, with the `cd` connectors, the trains page and the CLI commands, one release later (S58-30), and not
   before a deployment by `gitops.sync` is recorded (#3158). In between, a workflow that takes a train is no longer
   published (S58-30b): a version already stored runs and is read until the code goes. The code went with S58-30c
   ([below](#what-the-removal-took-and-what-it-left-s58-30c)).

## What the removal took and what it left (S58-30c)

Gone: the boarding, the train's routes and contract fields, its page, its commands, its Prometheus series, its alert
and runbook, the carrier seam (`tranibor_core.carriers`), the figures an extension filled on a project, the webhook
`/webhooks/argocd`, the permissions on trains, the `release_train` section of the policy's schema.

Four things a reader would expect to be gone stay:

1. **What reads the past.** A stored workflow version keeps its document and its digest: `via` and `train` are still
   read by the Python contracts and no longer by the JSON schema. A stored policy with `delivery.release_train` loads,
   the section ignored. The journey still draws the departures a work item took.
2. **What replays.** The interpreter's boarding and wait stay for recorded histories, behind the marker
   `release-train-removed`. Past it a work item that reaches a train's step goes to a person at once, and one that
   was waiting does so after two hours at most. The alternative, letting the boarding's activity fail, retried for
   hours and then ended the work item with nobody told.
3. **What finishes.** `ReleaseTrain` is still registered. A worker that starts ends every running train: one that
   deploys finishes its promotion, its verification or its rollback, since cutting it would leave an environment that
   nobody verified; the others stop with nothing deployed. Its code goes when no history of it is replayed (S58-30d).
   *Done after 0.33.5 (S58-30d)*: the workflow, its activities, the worker's ending of the trains and the `train-*`
   histories are deleted. An installation upgrades through a 0.33 release first, whose worker ends its trains.
4. **What has another user.** The `cd` slot, its connectors and its fakes serve the provisioning steps
   `gitops.write_project_manifests` and `argocd.wait_synced`. `releases` and `deployments` are written by
   `gitops.sync` and read by the DORA figures and the memory.

## Alternatives rejected

- **Keeping the train and giving it a better form**: the second engine stays, with two places that hold an approval.
- **A `does: sync` step effect**: a step effect has no approval, no journal of what it called, and no plan.
- **Letting an agent deploy with the sync tool**: what is approved is then an instruction, not a call. The
  `gitops-steward` agent remains for diagnosis.
- **Planning when the effect plays**: the approver would approve a sentence, and the revision could have moved.
- **Asking every `production` state for a health guarantee**: the validator does not know what the deployment is.

## Consequences

- A project with an Argo CD connector deploys with one transition, shown as such on the map and in the approval.
- The plan has the limits of the profile: hooks, sync waves and admission are not simulated. An application with
  several sources shows, and pins, its first source's revision.
- A read that fails while planning spends one of the transition's attempts.
- A deployment by `gitops.sync` is recorded when `applications_healthy` rules on it (S58-30a): one approved action is
  one deployment, `succeeded` or `failed`, in the tables the train wrote, so the DORA figures and the memory's
  deployments read both. A deployment whose transition has no such guarantee, or whose guarantee was still waiting at
  the transition's `timeout_hours`, is not recorded: nothing said how it went.
- Nothing batches several work items into one departure any more. A project that wants it
  writes a workflow whose work item is the release.
