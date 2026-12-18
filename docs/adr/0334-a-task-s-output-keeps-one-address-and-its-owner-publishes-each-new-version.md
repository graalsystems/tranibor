# 0334 — A task's output keeps one address, and its owner publishes each new version

- **Status**: proposed, 2026-12-18 (stream S103, story S103-00); accepted when the owner merges it
- **Concerns**: `artifact_heads.source_subscription_id` (new), `services.person_artifacts` (the head a task
  subscription writes, its erasures), `services.task_delivery` and `services.assistant_tasks` (the run that
  writes it), `services.personal_notices` (a new kind, `artifact_version_ready`), the console's artifact page
  (`apps/web/src/components/ask/artifact-viewer.tsx`); builds on [ADR 0137](0137-a-standing-read-only-delegation.md)
  (tasks), [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md)
  §9, §10, §12 and §14 (heads, publication, copies), [ADR 0309](0309-an-artifact-is-made-at-four-levels-dressed-by-the-design-system-and-checked-before-it-is-delivered.md)
  §5 (a version made again is not published) and [ADR 0246](0246-a-person-is-told-in-person-by-a-link.md)
  (personal notices); changes no contract

## Context

The engine directors' weekly review is an assistant task (ADR 0137) of a plugin: scheduled every Thursday at
13:00, also run on demand, read-only delegation, run in the subscriber's personal space. Its result is to be
read by an organisation group (`engine-architecture-engineering`), not only by the person who subscribed.

What the code does today, for that request:

- **Each run is a new work item** in the subscriber's personal space (`assistant_tasks.start_run`); its
  outputs are that work item's artifacts, and the inbox lists them (`task_delivery.inbox`). Nobody else reads a
  personal space.
- **Sharing a work item's output makes a copy** (ADR 0295 §14, S95-11): a head owned by the sharer, one per
  person, **work item** and output. A weekly task therefore gives its readers a new artifact, at a new address,
  every week, and its owner shares by hand each week again: the group's members are told of 52 artifacts a
  year, each read once.
- **A workflow may publish by itself** (S95-12, `workflow_publications`), but its `who_acts` deliberately
  excludes a standing subscription and a schedule: nobody accepted what a scheduled run wrote.
- **A version made again lands on the same head and is not published** (ADR 0309 §5, S97-11): the owner is
  told "Its readers still read version N until you publish this one". That is the shape wanted here.

The owner (Vincent, 2026-12-18) chose **option A**: no automatic publication; each new version waits for
one gesture of its owner.

## Decision

1. **One head per subscription and output.** The output a task subscription delivers — the outputs the task's
   `deliver_outputs` names, else its report (`report` or `report.md`) — has **one head**, owned by the
   subscriber, keyed by (subscription, output name): `artifact_heads.source_subscription_id` (new, nullable,
   no foreign key, as `installation_id` and a subscription's `delegation_id`; unique with the owner and the
   name), `origin` `task:<subscription id>`, `installation_id` the subscription's installation. It is created
   by the first run that writes it, titled with the task's name, and **kept** from then on: no discussion holds
   it, so the retention of orphans never reaches it, and unkeeping it is refused as for a copy (409
   `from_a_task`).
2. **Each run that ends in success writes the head's next revision.** Once the run's work item ended in a
   terminal state whose outcome is `success` (the rule the other channels follow, #1739), the latest version of
   each of those outputs on the work item is copied to the head as in S95-11: same content, type and digest,
   bytes under the head's own key, `source_version` the work item's version, the producer the work item
   (`work-item:<id>`, which a reader is told as `work-item` without its id), restricted when the work item is
   marked (ADR 0114). **Content equal to the head's latest revision makes no revision.** The work item keeps
   its own artifact: the inbox, the channels and the work item's page are unchanged.
   - **Which runs**: a run the subscription started (schedule, poll, event) and a run its subscriber started on
     demand from the task's page. A run started from a discussion answers that discussion (ADR 0239's
     `conversation` delivery) and writes no head; a make (ADR 0309) has its own. The subscription a run belongs
     to is named in the work item when it starts (`documents.task.subscription_id`): a run started before this
     ADR names none and writes nothing, so nothing is back-filled.
   - **Once per run** (ADR 0008): what the pass did is kept in the work item (`documents.task_head`, by output
     name), in the transaction that writes the revision; a second pass, a second replica or a retry writes
     nothing twice. Runs that ended before one pass are written in the order they ended.
3. **Nothing publishes by itself.** ADR 0295 §9 and ADR 0309 §5 hold: the head's readers keep the published
   version until its owner publishes another; a new revision is the owner's alone until then. A head nobody
   reads is written all the same, and shared by hand like any artifact (the first share publishes).
4. **The owner is told, and publishes in one gesture.** When a run writes a revision and the head has readers
   (a grant names anyone) and the new revision is not the published one, the owner gets a personal notice
   (ADR 0246) of a new kind, `artifact_version_ready`, once per (head, version): "Version N+1 of <name> is
   ready; its readers still read version N", linking to the artifact's page. The line names the task and output
   names (identifiers of the plugin's manifest) and version numbers, never the content. It is closed `moot`
   at delivery when the head is gone, no longer shared, the version was published, or a newer one was written
   (that one has its own notice). On the artifact's page the owner sees which version its readers read and, on
   the latest, **one button** publishes it (`POST /artifacts/{id}/publish` with that `version`, from a session as
   every publish). A restricted revision asks ADR 0295 §10's second confirmation, which names the version and
   its restricted sources.
5. **A subscription that ends leaves the head as it is.** Removing the subscription, or its delegation no
   longer holding (revoked, expired, suspended: ADR 0137 points 3-4), leaves the head, its revisions, its grants
   and its published version to its owner; no further run writes to it. A subscription made again is another
   subscription, and gets another head: the owner erases or keeps sharing the old one. Disabling a subscription
   stops its schedule; a run on demand still writes.
6. **Erased as ADR 0295 §12 says of heads.** The erasure by user of the task's installation takes the head
   (it carries that `installation_id`), its revisions, bytes and grants, as for what a discussion wrote. The
   erasure by subject takes the head's revisions copied from the task runs whose reads were about the subject,
   as it takes the copies of those runs (ADR 0295 §14), with what is left of the head said as for a
   discussion's: a published revision that goes is unpublished, a head left with no revision goes, its title
   goes. A head outlives the work items it was copied from: the retention of a personal space's work items
   does not reach it.

## The pattern

```text
Thursday 13:00   schedule ──▶ work item TASK-weekly_review-…-20270107T1200 ──(success)──▶ head v7 (owner's)
                                                                                     │
                 readers (group engine-architecture-engineering) still read v6 ◀─────┤
                 owner: notice "Version 7 of weekly_review is ready; its readers still read version 6"
                 owner: /artifacts/<head> ──[Publish version 7]──▶ readers read v7, same address
```

## Alternatives discarded

- **Option B, automatic publication** of each successful run to the head's readers. Discarded by the owner: a
  scheduled run's result reaches a group with nobody having read it, under a read-only delegation of one
  person. ADR 0295 §9 ("no tool publishes") and ADR 0309 §5 would need an exception for schedules, which are
  precisely what S95-12 refused to act for.
- **S95-12 extended to subscriptions**: a task's workflow declaring `publish:` to a group. It would still
  publish without a person (the same objection), it would make a plugin's workflow name an organisation's
  group, and S95-12's head is per **work item**: a weekly task would still give a new address each week.
- **A new head each week** (today's behaviour, by hand): one artifact per run, each shared again, each told to
  every reader. Discarded by the request itself: the readers want one address.
- **Publishing through the work item's copy** (ADR 0295 §14's `source_version`): its head is per work item, the
  wrong key. A head keyed by the subscription with copies of successive work items is the smallest change that
  keeps §14's rules (a copy, its provenance, its mark).

## Relation to ADR 0332 (proposed in #3364)

A person's automation (stream S102, PR #3364, numbered 0332 there) runs a recipe on a schedule and proposes its
writes as one batch; its point 9 is about that automation's runs. This ADR does not change it: if an automation's
runs come to produce an artifact meant for readers, the same rule applies — one head per (standing thing,
output), a revision per successful run, published by its owner's gesture — and that ADR may cite this one. Nothing
here touches #3364.

## Consequences

- The weekly review is one artifact at one address; its readers are told once (the first share, ADR 0295 §11),
  and read a new version when the owner publishes it. The owner is told each week, by the channels they chose.
- `artifact_heads` gains one nullable column and one unique constraint (`uq_artifact_heads_owner_subscription_name`);
  the policies do not move: the head is its owner's and its readers' like any other.
- No contract changes: the head is an ordinary person's artifact to the API (its `origin` says `task:`), the
  publish route and the grants are ADR 0295's.
- What is not decided here: a head for a run started from a discussion; publishing a version older than the
  latest from the notice (the page's version list already does); a per-subscription choice of which outputs to
  keep (the task's `deliver_outputs` decides).
