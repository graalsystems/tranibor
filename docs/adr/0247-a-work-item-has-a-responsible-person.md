# 0247 — A work item has a responsible person, who takes charge, hands over and releases

> **Amended by [ADR 0348](0348-a-member-s-space-is-a-place-of-its-own-shown-to-its-owner-governed-by-the-organisation-never-a-project.md) §9** (2026-12-21, S105-08): in a member's space every work item is held by the space's owner whatever started it (offered, or accepted from their own person session), and is held until it ends; a token, a schedule or a trigger no longer leaves it unheld.

> **Amended by [ADR 0405](0405-a-person-s-own-token-may-accept-what-they-are-offered-and-lends-their-subscription-only.md)** (2027-01-01, proposed): where the deployment opts in, the person's own API token accepts what is offered to them (§2), which lends their subscription only.

- **Status**: proposed, 2026-11-29 (the product owner's decisions of 2026-11-26, stream S89, phase C; amends
  [ADR 0153](0153-a-human-step-may-be-addressed-to-a-person.md) §1, §2 and §5 and
  [ADR 0196](0196-an-actions-approvers-come-from-its-work-item.md) §1, §2 and §4, each clause quoted under
  "Amended, and how"; keeps [ADR 0077](0077-delegated-identity-between-steps.md) §2: the initiator stays fixed at
  birth)
- **Concerns**: `work_items` (four new columns) and a new append-only table `work_item_responsibility`
  (`apps/api/src/tranibor_api/db/models/work_items.py`); a new `services/responsibility.py`; `routers/workitems.py`
  (`list_work_items` and the gestures) and a new `routers/my_work.py`; the birth paths: `services/tickets.py`
  (`create_work_item`, `work_item_dtos`), `services/routing.py` (`WorkItemBirth`, `new_work_item`),
  `services/conversation_launches.py` (`confirm`), `services/triggers.py` (`fire`, `_open`), the tracker birth of
  `routers/webhooks.py`; the membership writers: `routers/admin.py` (`removeMember`, `addMember`) and
  `routers/auth.py` (`_revoke_unmapped_memberships`); `services/human_assignee.py`, `services/actions.py`
  (`rendered_approval` and the exclusion check), `services/my_pending.py`; `decision_session.py` and
  `freshness.py`, reused; `packages/contracts` (`openapi.yaml`, `schemas/workflow.schema.json` and `HumanActor`,
  `TriggerConfig` in `project.py`, `schemas/plugin-tracker-profile.schema.json`, `EventType` in `enums.py`);
  `packages/core` (`WorkItemData` in `domain.py`, `_check_action_approval` in `dsl/validator.py`); the tracker
  adapters (`tracker/github.py`, `tracker/gitlab.py`, `tracker/plugin.py`); the board and the item page
  (`apps/web/src/app/p/[slug]/board/page.tsx`, `apps/web/src/app/p/[slug]/items/[id]/page.tsx`); the CLI's
  `items`. Builds on [ADR 0008](0008-idempotence-and-run-id.md),
  [ADR 0102](0102-a-tracker-comment-carries-no-decision.md),
  [ADR 0113](0113-a-workflow-starts-from-a-trigger.md),
  [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md),
  [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md),
  [ADR 0158](0158-an-assistant-may-propose-to-start-a-project-s-workflow.md) and
  [ADR 0161](0161-a-member-links-their-forge-accounts.md). Siblings of the same stream: the personal runner
  ([ADR 0262](0262-a-person-s-own-machine-runs-that-person-s-runs.md)) and the subscription
  ([ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)), which
  name "the accepted responsible person" as the work owner of phase C; in phase B, proven chat accounts and event
  proposals ([ADR 0273](0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md))
  and personal notices ([ADR 0246](0246-a-person-is-told-in-person-by-a-link.md)); proposed beside this one for
  phase C, a responsible person's step at their runner
  ([ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md)), which is the only record
  that lets the responsible person change a run

> **Amended by [ADR 0403](0403-an-open-work-item-always-has-a-responsible-person.md)** (2026-12-31): §4, §6, §7, §8 and §11. Where nobody would hold an open work item of a
> shared project, the project's rule now offers it to its tech lead or to a maintainer.
>
> **Amended by [ADR 0404](0404-a-person-may-agree-in-advance-to-the-work-items-they-are-given.md)** (2026-12-31): §2. A person may agree in advance, from their own session, to
> accept what they are given; it lends their subscription only.

## Context

The product owner's third situation (2026-11-26) is "an organisation, an association or a team with projects,
where each person takes charge of a request and is responsible for it end to end". Nothing on `main` names who
carries a work item:

- **`initiated_by` is fixed at birth.** The door a work item came through writes it once
  (`services/initiator.py`, ADR 0077 §2): `person:<email>`, `mcp:<email>`, `tracker:<source>`, `trigger:<name>`,
  `schedule:<name>`, and the other kinds. ADR 0097 §1 makes it the person a run acts for. It answers "who
  started this", which stays true when someone else carries the work; changing it would rewrite the chain the
  access record shows and the person whose rights a run used.
- **`reporter` and `created_by`** are written once too (#1179): who filed the item, as its tracker names them.
- **`human_requests.assignee`** (ADR 0153 §4) replaces a workflow's actor for one request, by an organisation
  administrator's gesture. It addresses one decision, not a work item.
- **A tracker's assignees** reach `WorkItemData.assignees` as logins (`tracker/github.py`, `tracker/gitlab.py`),
  and a login is never compared with anything (ADR 0161 §2).
- **Phase A and B already point here.** ADR 0262 §8 and ADR 0264 §2 give a shared project's run to "the
  responsible person who accepted the work item", never to the initiator; ADR 0273 §11 makes the person who
  confirms an event proposal its accepted responsible person; ADR 0246 tells a person when a work item is offered
  to them (`item_offered`).

Two questions are kept apart. This record decides what a responsible person is, how the role changes hands and
who may change it. ADR 0248 decides what an accepted responsible person changes for a run: whose rights, whose
runner, whose subscription. Until it lands, the responsible person changes no run (12).

## Decision

1. **A responsible person, beside the initiator, never instead of it.** `work_items` gains
   `responsible_user_id` (a user, nullable), `responsible_state` (`offered` or `accepted`; a check keeps it null
   exactly when nobody is named), `responsible_since` and `responsible_source` (the door or the gesture that set
   it, 4 and 7). `initiated_by`, `reporter` and `created_by` are untouched: no gesture of this record writes
   them. `WorkItem` gains `responsible` (nullable: the user's id, e-mail and display name, the state, since, the
   source), read for a whole page in one query (`work_item_dtos`); a work item born before the migration has
   none. Held by `apps/api/tests/test_work_item_responsible.py` (S89-75:
   `::test_a_work_item_shows_its_responsible_person`, `::test_no_gesture_writes_initiated_by`).
2. **Offered or accepted, and only the person accepts, in their own session.** `offered` names a person and gives
   nothing: an offered person is told (ADR 0246) and acts for nobody. `accepted` is set by the person themself, from a
   person session (`require_person_session`: a console cookie, an embedded frame's token or a developer surface's
   session; never an API, MCP, A2A or run token). A claim or an acceptance needs a fresh authentication as well
   (`require_fresh_authentication`, 10 minutes, the default of a governed action's `step_up_minutes`): it is the
   gesture that, under ADR 0248, lets runs act for that person and use their runner. It is a gesture of its own, not
   one of the approvals ADR 0170 §1 lists, so it asks these 10 minutes whether or not the organisation sets
   `approval_freshness_s`. At birth the creator's own person session suffices (7): creating the item in their own name
   is the gesture ADR 0097 §1 already lets act for them, and it asks no fresher authentication than the creation did.
   Nobody accepts for someone else, an administrator included: an assignment is an offer (4). Held by
   `apps/api/tests/test_work_item_responsibility.py` (S89-76: `::test_an_api_token_claim_is_not_accepted`,
   `::test_accepting_needs_a_fresh_authentication`, `::test_nobody_accepts_for_someone_else`).
3. **Who may hold a work item.** A person (a `users` row without `is_service`: never a machine account,
   ADR 0131 §2) who is a member of the organisation, holds `item:control` in the item's project and can read
   the item (ADR 0114 §2, the bases as they are now). In a personal space, its owner and nobody else (ADR 0134
   §1). A claim, a hand-over or an assignment to anyone else is answered 422 `cannot_hold`, naming the condition
   that failed. The same three conditions are read again wherever the holder is used (the template of 9 and 10,
   the views of 11, ADR 0248): a holder who no longer meets them counts as nobody there until the item is
   released or reassigned, and the item page says "held by <person>, who can no longer hold it". Held by
   `apps/api/tests/test_work_item_responsibility.py::test_a_holder_who_lost_item_control_counts_as_nobody` and
   `::test_an_offer_to_someone_who_cannot_read_the_item_is_refused`.
4. **The gestures.**

   | Gesture | Who | Result | Asks |
   |:--|:--|:--|:--|
   | claim (take charge) | a member who may hold it (3), on an item nobody holds | the claimer, `accepted` from a person session, `offered` from a token | a fresh authentication for `accepted` |
   | hand over | the accepted holder, to a member who may hold it | the recipient, `offered` | a reason |
   | assign | a `project_owner` of the project or an `org_admin`, to any member who may hold it, themself included, held or not | the recipient, `offered` | a reason |
   | accept | the person offered | that person, `accepted` | a person session and a fresh authentication |
   | refuse | the person offered | nobody | an optional reason |
   | release | the holder; a `project_owner` or an `org_admin` | nobody | a reason when it is not the holder's own |

   Taking an item someone else holds, offered or accepted, is a hand-over by that holder or an assignment, and
   nothing else: a contributor's claim on a held item is 409 `already_held`. Every gesture is a compare-and-set
   on the holder and the state, so two claims make one holder and the other is 409; a gesture repeated by the
   person it already describes answers the current state and writes nothing (ADR 0008). A closed work item
   answers every gesture 409 `work_item_closed` and keeps its holder, the record of who carried it. The REST API
   and the CLI carry every gesture; the MCP door may claim (always `offered`) and release, and has no tool that
   accepts (ADR 0030 §5). Held by `apps/api/tests/test_work_item_responsibility.py`
   (`::test_a_contributor_cannot_take_an_item_someone_holds`, `::test_two_claims_make_one_holder`,
   `::test_a_hand_over_needs_a_reason`, `::test_a_closed_item_refuses_every_gesture`).
5. **Every change leaves a history, an audit row and an event.** `work_item_responsibility` keeps one row per
   change: the work item, from whom, to whom, the state, the gesture, the source, the reason, `via` (the
   principal's credential: `cookie`, `frame`, `surface`, a token, or `system` for a door or a membership
   change), who made it, when. No route updates or deletes a row. The table is keyed on the item's project and
   resolves its organisation through `choregos_project_org`, as every project-keyed table does, so a personal
   space's history is hidden from another person as the space is (ADR 0134). Each gesture is audited
   `workitem.responsible.<gesture>` with the before, the after, the reason and `via`, and emits
   `tranibor.workitem.responsible_changed` (a new `EventType`) with the states and the people's ids, never the
   reason; a marked item's event carries no content (ADR 0114 §6). The history is read through its own route
   (`listWorkItemResponsibility`). An offer is told to the person offered through ADR 0246's outbox
   (`item_offered`, keyed by the history row's id): a link to the item page, never a control that accepts.
6. **A member who leaves releases what they held.** Each path that ends a membership or takes `item:control`
   away releases, in the same transaction, what the person held or was offered where they no longer may hold it:
   `removeMember` (the organisation, or one project), `_revoke_unmapped_memberships` (an identity provider's
   sign-in that drops an organisation role) and `addMember` when the new role leaves them without
   `item:control` in that project (a project role adds to the organisation's, `rbac.py`). The history says
   `via: system`, the reason `membership_removed` or `role_lowered`, and the audit names who removed the member.
   The guard of 3 covers a path this list misses: the holder then counts as nobody. Held by
   `apps/api/tests/test_work_item_responsibility.py::test_removing_a_member_releases_what_they_held` and
   `::test_a_sign_in_that_drops_the_role_releases_what_they_held`.
7. **Each door sets it at birth.**

   | Door | Responsible at birth |
   |:--|:--|
   | The console and REST (`createWorkItem` gains `responsible`: `me`, a member's e-mail, or nothing) | `me`: the creator, `accepted` from a person session, `offered` from a token; an e-mail: that member, `offered`; an address that names nobody who may hold the item: 422, nothing created; nothing: nobody, the default in a shared project |
   | The MCP door | `me` or an e-mail: `offered` (the door's principal is a token) |
   | A personal space, whatever the door | its owner, `accepted`, when the item is born from the owner's own person session; otherwise (a token, a schedule, a poll, an event or a rule of ADR 0273 started as `subscriber:<email>`) nobody: no offer, so no notice and no pending entry (5, 11), the owner being the space's work owner anyway (ADR 0262 §8); the owner may claim it (4) |
   | A launch confirmed in a conversation (ADR 0158 §5) or an event proposal confirmed (ADR 0273 §11) | the confirming person, `accepted`; `offered` when the confirmation came from a token that `TRANIBOR_LEGACY_DECISION_ROUTES` still lets through |
   | A tracker item (webhook or sync) | the assignee whose stable id a proven link names, `offered` (8); otherwise nobody |
   | An HTTP trigger whose `TriggerConfig.responsible` points at an e-mail | that member, `offered`; a value that names nobody who may hold the item gives an item nobody holds, and the trigger's answer and its `received_events` row say `responsible_not_offered`; never guessed. A trigger fed by a chat event is not decided here |
   | A fan-out child ([ADR 0199](0199-a-fan-outs-children-are-the-platforms.md)) | its parent's holder, `offered`; from then on the child's holder is its own, accepted, handed over or released for that child alone |
   | Every other door (a schedule outside a personal space, a finding, the A2A door, an evaluation, a demonstration) | nobody |

   Whatever the door, a person who did not make the gesture themself is only offered the item, or, in a personal
   space, nothing. Held by
   `apps/api/tests/test_work_item_responsible_at_birth.py` (S89-77:
   `::test_a_launch_confirmed_by_a_person_makes_them_responsible`, `::test_a_token_that_says_me_is_only_offered`,
   `::test_an_unknown_address_is_refused_and_nothing_is_created`, `::test_a_trigger_pointer_only_offers`,
   `::test_a_scheduled_item_in_a_personal_space_offers_nothing`).
8. **A forge assignee is offered the item, through a proven link only.** The tracker adapters carry the
   assignees' stable ids beside their logins (`WorkItemData.assignee_ids`: GitHub's and GitLab's numeric user
   ids; a tracker plugin's item may carry them too, `plugin-tracker-profile.schema.json`, a Forgejo one for
   instance). An id that a verified linked account of the same provider and instance names (ADR 0161 §1 and §3)
   offers the item to that member, source `tracker`: the first such assignee, in the tracker's order, who may
   hold it. A login is never compared (ADR 0161 §2), and a link an administrator declared (ADR 0161 §5) offers
   nothing until its member proves it. A later change of assignee is followed while the item is held by an offer
   the tracker made, or by nobody; once anyone has accepted, or an offer came from elsewhere, the change is
   recorded in `received_events` (`responsible_not_applied`) and not applied. Jira and Azure Boards are not
   mapped: they have no linked provider. Nothing is written back to the tracker. A member who refused the item
   is not offered it again by a later change of assignee (the next proven assignee is, or nobody). The write is a
   compare-and-set on the whole holding that was read (holder, state, source and date), so a person's gesture
   between the tracker's read and its write wins. Held by `apps/api/tests/test_tracker_assignee_responsible.py`
   (S89-78: `::test_a_github_assignee_with_a_proven_link_is_offered_the_item`,
   `::test_a_declared_link_offers_nothing`, `::test_a_tracker_change_after_an_acceptance_is_journaled_not_applied`,
   `::test_the_first_assignee_in_the_trackers_order_holds_it`,
   `::test_a_link_of_another_provider_or_another_organisation_offers_nothing`,
   `::test_who_may_hold_the_item_is_checked_beyond_item_control`,
   `::test_only_an_event_that_changed_the_assignees_is_followed`,
   `::test_a_change_made_between_the_read_and_the_write_is_not_overwritten`,
   `::test_an_item_that_has_a_holder_is_not_offered_at_birth`,
   `::test_a_member_who_refused_the_item_is_not_offered_it_again`).
9. **A human step may be addressed to the responsible person.** A human actor's `user` accepts the literal
   `{{ work_item.responsible }}` beside an e-mail (`HumanActor.user`, `$defs.humanActor.user` of
   `workflow.schema.json`). It is resolved when the request is listed or answered, never stored when the request is
   created: the accepted holder at that moment answers, so after a hand-over the new holder answers once they accept,
   and the previous one no longer does. An offered person answers nothing until they accept. With a `group`, ADR 0153
   §2 holds, with one addition (amended below): the group may answer once the SLA has passed, and at once while nobody
   has accepted, since there is no person to wait for. Without a `group` and with nobody accepted, only an
   administrator's override (ADR 0153 §3) or a reassignment (ADR 0153 §4) moves the request, and the validator warns
   `actor.responsible_without_group`. A request an administrator reassigned keeps its override: a hand-over does not
   move it. The rank (`item:decide`) is still asked. `/me/pending` lists the step for the accepted holder, and an
   acceptance that re-addresses a waiting step tells the new holder (ADR 0246 §1, kind `human_step`, whose key names
   the person); the hand-over before it re-addresses nothing, since an offered person answers nothing. A workflow that
   does not use the template keeps its digest (ADR 0153 §8). Held by `apps/api/tests/test_human_actor_responsible.py`
   (S89-79: `::test_after_a_hand_over_the_new_responsible_answers_the_step`,
   `::test_an_offered_person_does_not_answer`, `::test_a_reassigned_request_is_not_moved_by_a_hand_over`,
   `::test_an_acceptance_tells_the_new_holder_of_a_waiting_step`).
10. **An action may exclude the responsible person.** `approval.excluded` may hold exactly
    `{{ work_item.responsible }}`, alone in its entry; an approver group may not read it, and the validator
    (`_check_action_approval`, ADR 0196 §4 as amended below) refuses it there and refuses every other `work_item.*`
    template. It names the holder, offered or accepted. It is rendered when the action is proposed and stored, as
    ADR 0196 renders an exclusion, and read again at each decision and settlement: whoever held the item when the
    action was proposed and whoever holds it when it is decided are both excluded, so a hand-over never opens the
    decision to the person who now carries the work. An item nobody held at either moment excludes nobody (ADR 0196
    §2). The sole member of a personal installation keeps the 2026-11-26 amendment of ADR 0196 (ADR 0242). Held by
    `apps/api/tests/test_human_actor_responsible.py::test_the_responsible_person_cannot_approve_an_excluding_action`
    and `::test_a_hand_over_does_not_lift_the_exclusion`.
11. **My work, in every surface.** `listWorkItems` gains a `responsible` filter (`me`, `none` or a user's id);
    `GET /me/work-items` (`listMyWorkItems`) lists what I hold and what is offered to me across the organisation's
    projects and my personal space, readable items only (ADR 0114 §2); `/me/pending` gains the kind `item_offered`,
    its id the responsibility history row's id, the reference of ADR 0246's `item_offered` notice, so that ADR 0194's
    read and the outbox tell a device of one offer once; an offer reaches the inbox and the phone as any pending
    gesture does. The board filters Mine, Unheld and All and shows each holder; the item page shows Responsible with
    Take charge, Hand over, Accept, Refuse and Release, each to whom it is allowed; the CLI's `tranibor items mine`,
    `claim`, `accept` and `release` go through the surface session, and `accept` asks for `tranibor login` again when
    the authentication is too old. Every new route has its web client (ADR 0099,
    `tests/web/test_api_routes_have_a_client.py`). Held by
    `apps/api/tests/test_my_work.py::test_my_work_lists_only_what_i_hold_and_what_is_offered_to_me` (S89-80).
12. **This record changes no run.** The responsible person is a fact about the work item. Whom a run acts for
    (ADR 0097 §1, the initiator), whose runner it goes to (ADR 0262 §8: in phase A and B a personal space's owner,
    and never a shared project's run on a runner) and which credential it uses (ADR 0264 §2) do not read it.
    ADR 0248 (proposed, S89-74) decides what an `accepted` holder changes, and reads nothing else: a run's work
    owner and on-behalf subject; a step at that person's runner, which waits while the runner is offline and
    tells its person, and falls back to the platform only when the project chose it; never another member's
    runner, never the initiator's; and an organisation switch, shipped off, that a legal reading must precede
    before a person's subscription serves a shared project. A hand-over or a release cancels what runs for the
    previous holder (S89-83, the plan's invariant 6); this record gives it the history row and the event it
    acts on.

## What is refused, and what is only recorded

| Concern | Refused | Only recorded |
|:--|:--|:--|
| Accepting | `accepted` set by anyone but the person, or from a token (403 `decision_requires_session`), or with an authentication older than 10 minutes (401 `step_up_required`); an acceptance through the MCP door or from a chat | who accepted, through which credential (`via`), when |
| Taking | a claim on an item someone holds (409 `already_held`); a take-over without the holder's hand-over or a project owner's assignment (403); a gesture on a closed item (409) | every gesture, with its reason, in the history, the audit and the event |
| Holding | an offer to a machine account, to a non-member, to someone without `item:control` or who cannot read the item (422 `cannot_hold`); a hand-over or an assignment without a reason (422); a hand-over in a personal space | a holder who lost a condition later, shown and counted as nobody (3) |
| Doors | an address at birth that names nobody who may hold the item (422, nothing created); a token's `me` made `accepted` | a trigger's pointer that names nobody (`responsible_not_offered`); an item nobody holds |
| Trackers | a login or a declared link as a match; a tracker change that would move an acceptance or an offer the tracker did not make | the change, in `received_events` (`responsible_not_applied`); no write-back |
| Workflows | the template in an approver group, any other `work_item.*` template, an offered person answering a step | the person a request resolved to when it was answered, in its decision's audit |

## Amended, and how

- **[ADR 0153](0153-a-human-step-may-be-addressed-to-a-person.md) §1**: "**`HumanActor` gains `user`** — an
  e-mail address, matched without regard to case — and `group` becomes optional." `user` may also be the literal
  `{{ work_item.responsible }}`, which names the work item's accepted responsible person when the request is
  listed or answered (9). An actor naming nobody is still refused.
- **ADR 0153 §2**: "Both: the person is asked first; once the request's SLA has passed (its `due_at`:
  `sla_hours`, 24 h by default) a member of the group may answer too, and the person still may." With the
  template as the `user` and nobody accepted, a member of the group may answer at once, since there is no
  person to ask first; with an accepted holder, the person is asked first and the group after the SLA, as
  written (9).
- **ADR 0153 §5**: "**The request shows who it waits for**: `HumanRequest.assignee` (`user`, `group`,
  `reassigned`), read from the override when there is one, else from the workflow's actor at the request's
  transition." With the template and no override, the request shows the person it resolves to at the moment it
  is read, marked as the responsible person, or that nobody has accepted the work item yet (9).
- **[ADR 0196](0196-an-actions-approvers-come-from-its-work-item.md) §1**: "It is rendered when the action is
  proposed, with the context of the title and the params, and the action stores the rendered group." The context
  of an exclusion gains `work_item.responsible`; an approver group may not read it. An exclusion written with it
  is stored as rendered and also read again at each decision (10).
- **ADR 0196 §2**: "`approval.excluded` lists up to ten identities — an e-mail address, or exactly one
  `{{ fields.<name> }}` — rendered the same way." An entry may also be exactly `{{ work_item.responsible }}`,
  which excludes the holder when the action was proposed and the holder when it is decided (10).
- **ADR 0196 §4**: "The validator refuses any other template in an approval (a filter, two fields, a field
  beside text in an exclusion) and a field `metadata.inputs` does not declare." It accepts one template that
  is not a field, exactly `{{ work_item.responsible }}`, alone in an exclusion's entry, and keeps refusing it in
  an approver group, and every other `work_item.*` template anywhere (10).

## Unchanged, on purpose

- **[ADR 0077](0077-delegated-identity-between-steps.md) §2**: the initiator is written once, at birth, by the
  door the work item came through. The responsible person is another column with its own history; nothing here
  writes `initiated_by`, and ADR 0273's new kind `subscriber:<email>` is written at birth like every other.
- **ADR 0153 §3, §4 and §8**: the administrator's audited override; reassigning one request stays an organisation
  administrator's gesture, and its override wins over the template; the digest of a workflow that does not use the
  template.
- **ADR 0196 §3 and §5, and its amendment of 2026-11-26** (the sole member of a personal installation, ADR 0242).
- **[ADR 0097](0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md) §1, ADR 0077 §3, ADR 0262 §8
  and ADR 0264 §2**: a run acts for its initiator and goes where phase A places it; only ADR 0248 may change that,
  for an `accepted` holder (12).
- **ADR 0102 §1 and §2, [ADR 0030](0030-an-mcp-door-for-external-clients.md) §5**: a tracker login is not a
  principal, and no decision comes from a comment, a chat control or the MCP door. A notice of an offer carries a
  link (ADR 0246).
- **ADR 0161 §2 and §5**: only `external_id` is matched; an administrator may still declare a forge account,
  which offers nothing here until it is proven.
- **ADR 0114 §2**: reading a marked work item needs reading every base it names; holding it does too (3).

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| A changeable `initiated_by` | one column is simpler | the chain and the person a run acted for are rewritten after the fact (ADR 0077 §2, ADR 0097 §1) | **Refused**: a column of its own |
| `human_requests.assignee` as the holder | one decision is all that changes hands | it is one request's, by an administrator (ADR 0153 §4) | **Refused**; kept for what it does |
| The tracker's assignee mirrored as the holder | the tracker is where the team works | a login is not an identity, Jira and Azure Boards have no linked provider, and anyone who forges a delivery would name the person runs act for | **Refused**: an assignee with a proven link is offered (8) |
| A declared link offers too | members never sign in to the forge | an administrator's typo offers another member's work and tells them | **Refused** until the member proves it |
| A hand-over that takes effect at once | the recipient is always willing | runs would act for a person, on their runner, who never agreed | **Refused**: an offer the recipient accepts |
| Any contributor may take a held item | a small team trusts itself | a silent take-over of someone's work, and under ADR 0248 the cancellation of their runs | **Refused**: the holder or a project owner |
| Several responsible people | a pair carries a request | ADR 0248 needs one work owner; a group already answers human steps | **Refused**: one holder, a history |
| The creator by default in a shared project | the creator usually carries it | a token, an automation or someone filing for a colleague would become responsible | **Refused**: nobody unless named; a personal space's owner |
| The template resolved when the request is created | a stable assignee per request | a hand-over leaves waiting steps with the previous holder | **Refused**: resolved when listed or answered |
| An exclusion rendered at the proposal only | ADR 0196's rule, unchanged | a hand-over lets the new holder approve what their work proposed | **Refused**: both holders excluded |
| A trigger's delivery refused when its pointer names nobody | the caller can fix its payload | an incident is lost because an address is stale | **Refused**: born unheld, said in the answer |
| Accepting from a chat control or a notice | one tap | a vendor's signed id is not a Tranibor session (ADR 0102 §2, ADR 0030 §5) | **Refused**: a link to the console |
| An offer that expires | stale offers clutter the board | an assignee on leave loses work offered to them without anyone deciding | **Refused** for now; the board shows each offer's age |

## Consequences

- One contract-change PR (S89-75, ADR 0001) adds, all optional or new (ADR 0168 §2): `WorkItem.responsible`,
  `WorkItemCreate.responsible`, the `responsible` query of `listWorkItems`, the gestures (`claimWorkItem`,
  `offerWorkItem` for a hand-over or an assignment, `acceptWorkItem`, `refuseWorkItem`, `releaseWorkItem`),
  `listWorkItemResponsibility`, `listMyWorkItems`, the pending kind `item_offered` and the `EventType`. S89-78
  adds `assignee_ids` to the tracker plugin profile; S89-79 changes `HumanActor.user` and the validator; S89-77
  adds `TriggerConfig.responsible`.
- One migration adds four columns to `work_items` and the table `work_item_responsibility`, a security path for
  human review.
- A personal installation (ADR 0242) has one person: its sole member holds what is held there, and nothing can be
  handed over.
- An offered person who never answers holds the item until they refuse, a project owner reassigns it or they
  leave the project.
- Stories S89-75 to S89-80 and S89-83 build it; the chat trigger of S89-87 is decided by ADR 0273 §15. This record proves
  nothing; each guarantee above names the test that will hold it.

## Not decided here

- Writing the responsible person back to the tracker as its assignee, and which side wins when both change.
- Mapping Jira and Azure Boards assignees, which waits for their linked providers.
- A trigger fed by a chat event (S89-87) is decided by [ADR 0273](0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md)
  §15: the account that counts is the one the chat door addressed, the item is born `offered` and an event someone
  else wrote may open it; a member who may not hold it is offered nothing and nothing opens.
- What an `accepted` holder changes for a run, and whether a person's subscription may serve a shared project:
  ADR 0248 and the legal reading it owes.
