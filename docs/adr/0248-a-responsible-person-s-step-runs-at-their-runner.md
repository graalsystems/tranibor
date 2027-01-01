# 0248 — A responsible person's step runs at their runner, under their rights

> **Amended by [ADR 0404](0404-a-person-may-agree-in-advance-to-the-work-items-they-are-given.md)** (2026-12-31): §1. Under an agreement made in advance, the responsible person is the run's work
> owner for their lent subscription only: neither its subject nor its machine.

- **Status**: proposed, 2026-11-29 (the product owner's decisions of 2026-11-26, stream S89, phase C; amends
  [ADR 0097](0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md) §1,
  [ADR 0107](0107-an-agent-acts-under-an-identity.md) §3 and
  [ADR 0077](0077-delegated-identity-between-steps.md) §3, and lifts, for a work item's accepted responsible
  person only, the refusal of [ADR 0147](0147-an-outpost-only-dials-out.md) "A personal device as an execution
  place of a shared project's workflow", as [ADR 0262](0262-a-person-s-own-machine-runs-that-person-s-runs.md)
  announced; keeps [ADR 0061](0061-agent-ownership-scopes-and-forks.md) §3; each clause is quoted under
  "Amended, and how"; §6 and §7 amended by [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md),
  2026-12-15: see the amendment at the end)
- **Concerns**: the run's chain at stage start (`_record_chain` in
  `apps/orchestrator/src/tranibor_orchestrator/activities/stage.py`, and `activities/job.py`,
  `activities/decision.py`) and ADR 0262 §7's columns `runs.work_owner_user_id` and `runs.on_behalf_of`; the run's
  access record (`GET /runs/{id}/access`, `getRunAccess`); restricted reads (`knowledge/on_behalf.py`: `person_of`,
  `OnBehalf`, built today from `item.initiated_by` in `routers/internal.py` and in
  `apps/orchestrator/src/tranibor_orchestrator/activities/stage_tools.py`); the exchange's subject
  (`services/identity_exchange.py`); placement (`place_run`, `activities/placement.py`, ADR 0262 §7) and the
  policy `sandbox.personal_runner` (`policy.schema.json`); a new organisation setting `project_subscriptions`
  (a key of `Organization.settings`, written by `PATCH /orgs/{org}`); the one stop path
  (`services/run_cancel.py`, `cancel_run_now`) called from the responsibility gestures (a new
  `services/responsibility.py`, ADR 0247); separation of duties (`_one_of_its_approvers`, `services/actions.py`);
  the device flow (`routers/device_sign_in.py`: `startDeviceSignIn`, `decideDeviceRequest`, `client_kind: runner`)
  with `routers/me_runners.py` and a new `packages/outpost/src/tranibor_outpost/personal.py`; the chart's personal
  runners (`charts/tranibor/values.yaml`). Builds on [ADR 0010](0010-gates-are-mechanisms.md),
  [ADR 0101](0101-governance-the-platform-does-not-enforce-is-refused.md),
  [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md),
  [ADR 0142](0142-a-stop-interrupts-what-is-in-flight.md),
  [ADR 0143](0143-a-run-that-ended-stays-ended.md), ADR 0262 (the personal runner),
  [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md) (the
  subscription) and [ADR 0242](0242-a-personal-installation-is-one-person-s-production.md) (the personal
  installation). Siblings of the same stream, proposed beside this one:
  [ADR 0273](0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md)
  (`subscriber:<email>`, S89-57), [ADR 0246](0246-a-person-is-told-in-person-by-a-link.md) (personal notices,
  S89-58) and [ADR 0247](0247-a-work-item-has-a-responsible-person.md) (a work item has a responsible person,
  S89-73)

## Context

The product owner's third situation (decisions of 2026-11-26): an organisation, an association or a team with
projects, where each person takes charge of a request and carries it end to end, with the agents on their own machine
and, where it is allowed, their own subscription. ADR 0247 gives a work item a responsible person, `offered` or
`accepted`, changed by taking charge, handing over, accepting, refusing and releasing, accepted only by the person
under ADR 0247 §2, and leaves `initiated_by` as it was born (ADR 0077 §2). This record decides what that person
changes for the runs of the item: where they execute, with whose rights, on which credential, and who may approve what
they propose.

What the earlier records leave:

- **Whose runner.** A run is offered only to the personal outpost of its work owner, never to the initiator's and
  never to another person's (ADR 0262 §8). In phase A the work owner is the personal space's owner, and "a shared
  project never places on a person's runner, whatever its policy says"; for phase C, ADR 0262 §8 names "the
  responsible person who accepted the work item".
- **What a runner takes.** "In phase A a runner takes subscription runs only: an offer carries no gateway key"
  (ADR 0262 §9). A subscription serves its work owner only, in phase C "under an organisation switch of its own,
  off by default" (ADR 0264 §2), and "a shared project's request on a personal plan (phase C) needs a legal
  reading before it ships" (ADR 0264, "Recorded, and not prevented").
- **Whose rights.** A run acts on behalf of its initiator (ADR 0097 §1): `person_of` reads `initiated_by`, and
  `OnBehalf` is built from the work item's initiator at three routes of `routers/internal.py` and in
  `activities/stage_tools.py`. An agent acts on behalf of a person "only when a person signed in started the work"
  (ADR 0107 §3), and the exchange of ADR 0077 §3 takes the initiator as its subject. A work item born from a
  tracker event, a trigger or a schedule names no person: whoever takes charge of it could not lend it their
  rights, and placing its step at their runner would make a run act for nobody on a machine somebody owns.
- **Why a personal device was refused.** ADR 0147: "A run's rights are the run's, not its launcher's; on a
  machine whose owner is root they become that person's, and every guarantee that is a mechanism in a pod the
  platform controls (ADR 0010) becomes that person's promise."
- **Who approves.** Separation of duties refuses whoever proposed an action and whoever owns the agent that
  proposed it (`_one_of_its_approvers`); the sole member of a personal installation meets it alone, freshly signed
  in (ADR 0242 §3).

The decisions of 2026-11-26 that bound this record: a decision is taken only in a signed-in person session, and a chat
carries a link to it, never the decision (ADR 0102 §2 and ADR 0030 §5 kept), with a fresh authentication where the
organisation sets `approval_freshness_s` (ADR 0170 §1) and for every decision of a personal installation's sole member
(ADR 0242 §3); a run whose runner is offline waits and its person is told, and a project may choose a fallback to the
platform; a subscription serves only its work owner, never the initiator and never another member's runner; the switch
that lets a subscription serve a shared project ships off, and a legal reading is owed.

This record answers ADR 0147's objection head on. The run's rights are made the responsible person's on purpose (1,
2), so on their machine they become nothing more than theirs; what the platform cannot verify there is refused at
placement or recorded (ADR 0262's table, and the table below); and what their machine proposed in a shared project is
approved by someone else (9).

## Decision

1. **A run records, at stage start, for whom it works.** Two values are written beside `initiated_by` by
   `_record_chain` (`activities/stage.py`) and its siblings in `activities/job.py` and `activities/decision.py`, on
   ADR 0262 §7's columns:
   - `runs.work_owner_user_id`: in a personal space, its owner (ADR 0262 §8, unchanged); in any other project, the
     work item's responsible person when they accepted it under ADR 0247 §2; otherwise none.
   - `runs.on_behalf_of`: for a run whose initiator is `subscriber:<email>`, that person while a valid ADR 0137
     delegation backs the run's task (ADR 0273 §12), else none, even once the item has an accepted responsible
     person: an acceptance neither widens ADR 0137 §3's read-only bound nor lifts ADR 0273 §12. For every other
     run, the accepted responsible person; else the person the initiator names under ADR 0097 §1 (`person:`,
     `mcp:`, `trial:`, a fan-out child's parent followed); else none. The column holds the subject with what made
     them so: `responsible:<user_id>`, `initiator:<user_id>` or `delegation:<id>` (the ADR 0137 delegation, which
     names its person), or nothing.

   A shared project is a project of an organisation installation that is not a personal space
   ([ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md)), as ADR 0242 uses the term:
   a personal installation has no shared project (ADR 0242, "Unchanged, on purpose"). A personal installation's
   other projects are not shared, and follow every rule below that names a project that is not a personal
   space; the rules that name a shared project (9, and the lifting of ADR 0147) do not reach them.

   An item that is only `offered` gives neither: an offer is not consent, and a tracker assignee or a trigger's
   pointer only ever offers (ADR 0247 §7). A fan-out child has a holder of its own (ADR 0247 §7: offered to its
   parent's holder, then accepted, handed over or released for that child alone): its work owner and a `responsible`
   subject come from the child's own accepted holder, never from its parent's; only the initiator fallback follows the
   parent, up to the five levels ADR 0097 §1 already follows. Both are a snapshot: the item may change hands, the run
   does not. The access record shows both beside the chain, and the console says "for <person>, at <their runner or
   the platform>". Neither enters `StageInput` nor the run token, and the runner never receives the person's identity
   as a credential ([ADR 0107](0107-an-agent-acts-under-an-identity.md) §7). Held by
   `apps/orchestrator/tests/test_placement_owner.py` (`::test_the_work_owner_is_the_accepted_responsible_person`,
   `::test_a_fan_out_child_is_owned_by_its_own_holder`) and `apps/api/tests/test_knowledge_on_behalf.py`
   (`::test_an_offered_item_names_no_subject`, `::test_an_accepted_subscriber_item_keeps_its_delegation_subject`)
   (S89-81).
2. **Restricted reads are judged with that subject, and a hand-over ends them at once.** `OnBehalf` is built from
   the run's `on_behalf_of`, never from `item.initiated_by` again (the three routes of `routers/internal.py`,
   `activities/stage_tools.py`), and `pin` judges the same person at stage start. At every read (ADR 0097 §3) the
   API also compares the snapshot with the item's subject now: a run whose subject is no longer the item's
   (handed over, released, or accepted by someone else since the run started) is refused, with a sentence naming
   both people. What a run read stays marked on the item (ADR 0114 §1), and whoever filed the request still has to
   read every base the item names to read it (ADR 0114 §2): acting for the responsible person lends nothing to the
   initiator. Held by `apps/api/tests/test_knowledge_on_behalf.py`
   (`::test_an_accepted_responsible_person_is_the_runs_subject`,
   `::test_after_a_hand_over_the_previous_subject_reads_nothing`) (S89-81).
3. **A connector call on a person's behalf is made for the same subject.** Where a run's call uses the person's
   identity (ADR 0107 §1, the `user_exchange` of `services/identity_exchange.py`,
   [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md); for runs, #756), the exchange's subject is the
   run's `on_behalf_of`: for `responsible:` and `initiator:`, drawn from that person's own sealed sign-in
   (`seal_refresh_token`); for `delegation:`, from the delegation's sealed offline token (ADR 0137 §3,
   `identity_exchange.subject_token(secret_name=…)`), within the delegation's read-only bound; never stored, logged or
   handed to the run. A subject that is not a person stays the tool error ADR 0077 §3 names, with no fallback to the
   connector's own identity. The audit line says `as: person:<subject> via run:<id>` (ADR 0107 §8) and why that person
   is the subject.
4. **A project's step may run at its work owner's runner, when its project opts in.** ADR 0262 §8's phase-A bar ends
   for a project that is not a personal space (a shared project, or a personal installation's other project, 1) whose
   effective `sandbox.personal_runner.placement` is `preferred` or `required`: `place_run` offers the run to the
   personal outpost whose `owner_user_id` is the run's `work_owner_user_id`, and to no other. Never the initiator's
   runner, never a teammate's that is online when the work owner's is not, never an administrator's, and never a
   runner a workflow or an agent version names (ADR 0147's refused "Placement in the agent version" holds; per-step
   placement is not added, see the alternatives). With no work owner (nobody accepted), `preferred` runs the step on
   the platform and `required` refuses it, not retried, `no_work_owner`, with a sentence that says to take charge,
   accept and rerun the stage (`rerun_stage`, ADR 0142 §2). The rest of ADR 0262 holds as written: one claim, the run
   token minted at the claim and sealed to the claiming instance, a lapsed lease closing the run through ADR 0143,
   docker first and native only under `native: accepted`, gVisor, Kata and A2A refused at placement, callbacks to the
   run door. ADR 0061 §3 holds: only the project's agents run in its workflow, at the version the workflow resolves,
   and the vendor CLI reads none of the person's own MCP servers, hooks, plugins or `CLAUDE.md` (ADR 0264 §5). Held by
   `apps/orchestrator/tests/test_placement_owner.py` (`::test_never_another_members_runner`,
   `::test_never_the_initiators_runner`, `::test_nobody_accepted_has_no_work_owner`) (S89-82).
5. **An offline runner: the run waits and its person is told; the platform takes it only where the project chose
   so.** Under `required` the offer waits for the work owner's runner (ADR 0262 §6: "waiting for <owner>'s runner"
   on the item, then `queue_timeout` at the queue bound), holding no token, no key and no reservation. The work
   owner is told as the owner of any waiting run is (S89-55: one notice per runner per hour, through their personal
   notices, ADR 0246, and [ADR 0194](0194-a-person-s-devices-are-told-by-web-push.md)'s Web Push); the notice is a
   link, it decides nothing. Under `preferred` the platform takes the run after `prefer_wait_minutes` at most, as a
   gateway run booked and budgeted as any platform run (so the project's `credential` must list `gateway`), and
   `executed_at: platform` says so on the run and to its approvers. The fallback is the platform's executor and
   nothing else: no value of the policy names another person's runner. Held by
   `apps/orchestrator/tests/test_placement_owner.py` (`::test_required_waits_and_tells_the_work_owner`,
   `::test_preferred_falls_back_to_the_platform_only`).
6. **At a runner, a project's step runs on its work owner's own subscription, behind a switch that ships off.** A
   runner still takes subscription runs only (ADR 0262 §9, kept in phase C): a gateway key sealed for a laptop that
   may sleep, the reservation it would hold and a model gateway that laptop must reach are left to a record of their
   own. A step of a project that is not a personal space is therefore placed at a runner only where ADR 0264 §2 lets
   the subscription serve it: the project's `credential` lists `subscription`, the runner announces the provider and,
   the work owner being an accepted responsible person, "an organisation switch of its own, off by default" (ADR 0264
   §2) is on. That switch is `project_subscriptions`: a key of `Organization.settings`, written by `PATCH /orgs/{org}`
   and read by placement through one module, as the `tool_scripts` switch is
   ([ADR 0122](0122-an-agent-may-call-its-run-s-tools-from-a-script.md) §6). It is off by default and is not offered:
   `PATCH /orgs/{org}` refuses to turn it on (409 `legal_reading_owed`) and the console shows it disabled with that
   reason, until an amendment of this record records the reading (7). While it is off, `preferred` keeps the step on
   the platform and `required` refuses it, not retried, with a code that names the switch. It holds in every
   installation, a personal one included: ADR 0264 §2 makes no exception, and ADR 0242 §8 decides "from the run's
   place and its work owner, never from the environment's name", so neither the posture nor `sole_member` lifts it. A
   personal installation's projects, which are not shared (1), therefore wait for the reading too, and the refusal
   ADR 0242's consequences describe for them lasts until it is recorded; a personal space's runs need no switch
   (ADR 0264 §2, their owner's own work). Held by
   `apps/orchestrator/tests/test_placement_owner.py::test_a_subscription_outside_a_personal_space_needs_the_organisation_switch`
   (in an organisation installation and in a personal one) and
   `apps/api/tests/test_project_subscriptions.py::test_the_switch_is_not_offered_before_the_legal_reading`.
7. **The legal reading is owed, and is recorded here before the switch is offered.** ADR 0264 reads Anthropic's "Legal
   and compliance" page for Claude Code as allowing a person's own work, on their own machine, through the published
   Claude Code. Serving a shared project goes further: colleagues file the request, follow it and approve what it
   proposes. The reading GraalSystems owes before the switch is offered answers at least: whether a plan's token (Pro,
   Max, or a Team or Enterprise seat) may serve a request of an organisation's project that its holder accepted;
   whether that use stays "ordinary, individual usage of Claude Code and the Agent SDK" and is not to "route requests
   through Free, Pro, Max, or Ultra plan credentials on behalf of their users"; whether the answer depends on the
   plan; whether a project of a personal installation, which holds its one person alone (ADR 0242 §2), is the person's
   own work that ADR 0264's reading already covers; and what an organisation must tell its members before it turns the
   switch on. It is recorded as a dated amendment of this record (the pages read and the date of each, who read them,
   the answer, the plans it covers); the story that lifts the refusal of (6) cites it and may narrow the switch to the
   plans, or to the installations, the reading allows. Until then the mechanisms of ADR 0264 prove that the token
   never reaches the platform, and nothing proves the use permitted. Gemini stays refused (ADR 0264 §12).
8. **A hand-over cancels the previous holder's runs, claimed ones included.** When an item is handed over or
   released, or its holder leaves the project (ADR 0247), every open run of that item whose `work_owner_user_id`
   or `on_behalf_of` names the previous holder is stopped through the one stop path (`cancel_run_now`,
   `services/run_cancel.py`, ADR 0142 §2), reason `handed_over` or `released`, wherever it executes: an unclaimed
   offer is withdrawn; a claimed run's row is closed first (ADR 0143 §2) and its instance finds the run in
   `cancel_runs` at its next poll (ADR 0262 §3); a platform run's executor is stopped. From the close the run's API
   answers the late process 409 `run_closed` (ADR 0143 §5), a late result changes nothing (`already_recorded`,
   ADR 0143 §6), and its restricted reads were refused from the hand-over on (2). Letting a claimed run finish
   would keep one person's machine, and their subscription, working for an item another person now holds. The
   interpreter takes the cancelled stage to a person and does not retry it (ADR 0142 §2); the new holder, once
   they have accepted, reruns it, and it is placed for them. A result written before the stop keeps how it ended
   (first writer wins, ADR 0142 §2). Held by
   `apps/api/tests/test_work_item_responsibility.py::test_a_hand_over_cancels_the_previous_holders_runs_claimed_ones_included`
   (S89-83).
9. **In a shared project, whoever ran a step on their own machine does not approve what it proposed.** For separation
   of duties (`_one_of_its_approvers`, `services/actions.py`) in a shared project, the owner of the personal outpost
   named by the proposing run's `executed_at` counts as a proposer, beside whoever proposed and whoever owns the
   proposing agent: under `separation_of_duties` (the default) they neither approve nor settle the governed actions
   that run proposed, 422 with a sentence that says why. Their machine produced the proposal, its facts are declared
   (ADR 0262, "Evidence"), and they are root there: approving it themself would let one person both make an effect and
   allow it. A rule that sets `separation_of_duties: false` already lets a person approve what they proposed, and this
   adds nothing to it. The rule is not added in a personal space, whose runs are its owner's own work (ADR 0262 §8)
   and which nobody else reads (`projects_personal_owner`), so that a governed action a project agent proposed there
   can still be decided by the owner, the only person who sees it; nor in a personal installation, which has no shared
   project and whose sole member meets separation of duties alone with a fresh authentication (ADR 0242 §3). The two
   rules are tested together. Held by `apps/api/tests/test_actions_personal_runner_sod.py`
   (`::test_the_runner_owner_cannot_approve_what_their_runner_proposed`,
   `::test_a_personal_space_owner_still_decides_what_their_runner_proposed`) and
   `apps/api/tests/test_sole_member_decides.py` (S89-84).
10. **A hosted deployment enrols a runner with the device flow.** As ADR 0262 §2 announced: the daemon starts a device
    authorization with `client_kind: runner` (`startDeviceSignIn`) and prints the user code with its instance's
    fingerprint; the person opens `/device`, freshly signed in, compares the fingerprint the page shows with the one
    their own machine printed and approves (`decideDeviceRequest`); the session that results is of kind `runner` and
    valid for one enrolment: one token (`createMyRunnerEnrolment`), then the approval of the instance whose
    fingerprint was approved at `/device` (`approveMyRunnerInstance`), then ended; it opens no other route, and acts
    for the person who approved; the daemon then enrols with the door's signed `enrol` verb. No administrator and no
    API token takes part. A personal installation keeps the owner ticket on the loopback door (ADR 0242 §4,
    [ADR 0243](0243-surfaces-may-install-and-supervise-a-personal-installation-and-its-runner.md)). Runs reach a
    hosted deployment's runners only once the run door is proven on a real ingress (S65-02, ADR 0262 §12) and the
    chart turns them on with a run door hostname, the door receiving the run-token key only then; the prod and staging
    presets leave them off (S89-86). Held by `apps/api/tests/test_device_runner_enrolment.py` (S89-85) and
    `charts/tranibor/tests/outposts_test.yaml` (S89-86).
11. **Decisions stay where they were.** Accepting a work item is the person's own gesture, accepted under ADR 0247 §2;
    a token, an MCP client, a tracker assignment, a trigger or a chat event never makes anyone a run's subject or work
    owner. Approvals and answers are taken only in a signed-in person session
    ([ADR 0102](0102-a-tracker-comment-carries-no-decision.md) §2,
    [ADR 0030](0030-an-mcp-door-for-external-clients.md) §5); a fresh authentication is required where the
    organisation sets `approval_freshness_s` ([ADR 0170](0170-sign-in-security-moves-into-the-core.md) §1), and for
    every decision of a personal installation's sole member (ADR 0242 §3). A notice about a waiting run, an offered
    item or a pending approval carries a link (ADR 0273, ADR 0246), never a decision.

## What is refused, and what is only recorded

ADR 0262's table holds for the run at a runner of a project that is not a personal space as it holds for a
personal space's. This record adds:

| Concern | Refused | Only recorded |
|:--|:--|:--|
| Whose runner | another member's runner, the initiator's, an administrator's; a runner for an item only offered; a runner for a project that did not opt in | who accepted the item, when and from which session (ADR 0247's history); `work_owner_user_id` and `on_behalf_of` on each run |
| Whose rights | an offered person as a run's subject; a restricted read of a run whose subject is no longer the item's | which of `responsible`, `initiator` or `delegation` made the subject, on the access record |
| Credential | a subscription in a project that is not a personal space while the switch is off, a personal installation's included; the switch turned on before the legal reading (409 `legal_reading_owed`); a gateway key at a runner | the run's `credential` and `executed_at` (ADR 0264 §1) |
| Hand-over | a claimed run that keeps working for the previous holder; a late result (`already_recorded`), every other late call (409 `run_closed`) | the stop's reason and who made the gesture (audit `run.cancel`) |
| Approval | in a shared project, the runner's owner approving or settling what their runner proposed | `executed_at`, shown to whoever decides |
| Enrolment | an administrator's enrolment or approval of a person's runner (ADR 0262 §2); a `runner` session on any route but the two of (10) | a device code can be phished, as ADR 0242 says of a phone's: a person who approves a code another machine printed enrols that machine; the fingerprint comparison is theirs, and `/me/runners` lists and revokes each instance |
| On the machine | what ADR 0262 refuses at placement | every credential a run receives is readable by the runner's owner while it is valid: its run token, its git token (`postRunGitToken`: an installation token, `contents: write` on the run's one repository, one hour) and the secrets its step names; so is every file it checks out. A project that does not accept this keeps `placement: never` |

Recorded, and not prevented:

- **A fresh sign-in is the organisation's setting.** Where `approval_freshness_s` is absent, ADR 0170 §1 asks for
  none outside the personal posture, so an approval of what a runner proposed is taken in a person session
  without one; this record changes nothing there. Accepting a work item, the gesture that lends a person's runner
  and rights to its runs, asks one whatever the setting (ADR 0247 §2).

## Amended, and how

Each amendment holds for the runs of a work item, and changes nothing for a run whose item has no accepted
responsible person.

- **[ADR 0097](0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md) §1**: "**A run acts on behalf of its
  initiator.** The initiator is the work item's `initiated_by` (ADR 0077 §2), copied onto the run at stage start." A
  run now acts on behalf of its `on_behalf_of`, written at stage start (1): for a `subscriber:<email>` initiator, that
  person under a valid delegation (ADR 0273 §12) or nobody, whoever holds the item; for every other run, the item's
  accepted responsible person (a fan-out child's own, ADR 0247 §7), else the person its initiator names as §1 says, a
  fan-out child's parent followed. §2 and §3 judge that person; at every read §3 also refuses a run whose subject is
  no longer the item's (2).
- **[ADR 0107](0107-an-agent-acts-under-an-identity.md) §3**: "**On behalf of a person only when a person signed in
  started the work.** The initiator must be `person:`, `mcp:` or the inbound A2A door — a principal authenticated by
  the identity provider." A person who accepted the work item under ADR 0247 §2 counts as a person signed in starting
  it, for the runs that begin while they hold it (1, 11), except a `subscriber` item's runs, which keep ADR 0137 §3's
  bound. Acting as the Jira user named in a webhook stays refused: a tracker assignee is offered the item, never made
  its accepted responsible person.
- **[ADR 0077](0077-delegated-identity-between-steps.md) §3**: "subject = the work item's initiator (only when it is a
  person who signed in through the identity provider)". The subject is the run's `on_behalf_of` (3), drawn from the
  person's own sealed sign-in, or from the delegation's sealed offline token for `delegation:` (ADR 0137 §3); the rest
  of §3 (at call time, for one call, never stored, logged or returned to the run, no silent fallback) holds.
- **[ADR 0147](0147-an-outpost-only-dials-out.md), refused**: "A personal device as an execution place of a shared
  project's workflow." Lifted for one case only: a step of a shared project's work item whose responsible person
  accepted it under ADR 0247 §2, at that person's own runner, in a project whose policy opts in, on that person's own
  subscription where the switch allows it (4, 6). It holds for every other case: the initiator's device, another
  member's, an item only offered, a project that did not opt in. Its reasoning is answered by (1), (2) and (9); its
  last sentence, "A personal agent does not run in a project's workflow either", stands (ADR 0061 §3).

## Unchanged, on purpose

- **[ADR 0061](0061-agent-ownership-scopes-and-forks.md) §3**: "A personal agent never runs in a project's
  workflow; a project agent runs only in its project." Wherever the run executes (4).
- **ADR 0077 §2**: `initiated_by` is written once, at birth; the responsible person is another field, of ADR 0247.
- **ADR 0262 §8 and §9, ADR 0264 §2**: a run goes to its work owner's runner and to no other, never the
  initiator's; a runner takes subscription runs only; a subscription serves its work owner only, in phase C under
  ADR 0264 §2's organisation switch (6), in a personal installation as elsewhere.
- **[ADR 0242](0242-a-personal-installation-is-one-person-s-production.md) §8**: the posture sets defaults, and
  whether a run may use a subscription is decided by ADR 0264 §2 alone (6).
- **ADR 0143 §9**: nothing is added to the run token; a hand-over closes a run through §2 and §5.
- **[ADR 0153](0153-a-human-step-may-be-addressed-to-a-person.md) §4**: reassigning one waiting request stays an
  organisation administrator's gesture; the responsible person changes only through ADR 0247's gestures.
- **ADR 0114**: the mark and its rule of reading.
- **ADR 0102 §2, ADR 0030 §5 and ADR 0170 §1**: decisions in a signed-in person session, with a fresh
  authentication where the organisation sets `approval_freshness_s` (11).
- **ADR 0242 §3**: the sole member decides alone, freshly signed in; the rule of (9), for shared projects, does
  not reach a personal installation.
- **ADR 0147, "A phone as an execution place" and "Placement in the agent version"**: refused.

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| The initiator as the run's subject and work owner (ADR 0097 §1 as written) | whoever files a request always carries it | a tracker, a trigger or a colleague files it: the run acts for nobody, or for the filer on another person's machine | **Refused** |
| The responsible person as subject once offered | assignments by a tracker or a teammate are trusted | an offer is not consent, and acting as a tracker's user is ADR 0107 §3's refused case | **Refused**: accepted only |
| A claimed run finishes after a hand-over; only unclaimed offers are withdrawn | the step is nearly done | the previous holder's machine and subscription keep working for an item someone else holds | **Refused** |
| A fallback to another member's runner | a teammate is online | another person's subscription and machine serve work that is not theirs (ADR 0264 §2, the vendor's terms) | **Refused**; the platform is the only fallback |
| Placement per step in the workflow (`placement` on an agent actor) | a step needs the person's machine and the next does not | a workflow contract change and a second key beside the policy, cousin of ADR 0147's refused placement in the agent version | Not now: one policy per project |
| `StageInput.subject`, sent to personal runners only | the runner must know whom it works for | a `Strict` schema needs a runner minimum-version gate (ADR 0264 §1's reason), and the runner needs nothing of it | **Refused**: on the `runs` row |
| A gateway offer at a runner | a member without a subscription wants their machine | a live key on a laptop that sleeps, a reservation held while it does, a model gateway the laptop must reach | Not here: a record of its own |
| The switch offered now, to any organisation administrator | the reading turns out favourable | the platform would ship a use whose permission nobody has read | **Refused** until (7) |
| A personal installation exempt from the switch (`sole_member`) | one person's projects are their own work | ADR 0264 §2 names no exception, and ADR 0242 §8 decides from the run's place and its work owner, never from the posture | **Refused**; the reading (7) may narrow the switch to it first |
| A deployment variable that turns the switch on, on the operator's own reading | a self-hosted operator has read the terms for their plan | each operator repeats a reading GraalSystems owes once | Not now; the reading (7) may choose it |
| The runner's owner approving with a fresh authentication | a team of two | the owner made the effect on a machine the platform does not see | **Refused** in a shared project |
| A hosted runner enrolled by an administrator's token | an IT department provisions the machines | an administrator's machine would receive a person's runs (ADR 0262 §2) | **Refused** |

## Consequences

- No new column: ADR 0262 §7's `runs.work_owner_user_id` and `runs.on_behalf_of` carry (1), `on_behalf_of` as
  `responsible:<user_id>`, `initiator:<user_id>` or `delegation:<id>`. The access record's two fields are a contract
  change (ADR 0001); the switch is a key of `Organization.settings`, with no migration.
- A behaviour change owes a release note: the runs of an item with an accepted responsible person read restricted
  bases with that person's rights, no longer with the initiator's.
- Until the legal reading is recorded, no step of a project that is not a personal space runs at a runner, in an
  organisation's deployment or in a personal installation (6): a personal installation runs agent stages in its
  owner's personal space only, as in phase A (ADR 0242, "Consequences"), and a hosted deployment's runners also
  wait for the run door (S65-02).
- One item can mix runs on the platform (a fallback, measured, budgeted) and runs at a runner (unmeasured
  `subscription` lines, ADR 0264 §7); the costs page shows them apart and each run says where it executed.
- Cancelling at a machine is cooperative: between the close and the instance's next poll, or until its lease
  lapses if it sleeps, the process may still work locally; every call it makes to the platform is refused.
- Stories S89-81 to S89-86 build it, on ADR 0247's S89-75 and S89-76. This record proves nothing; each guarantee
  above names the test that will hold it.

## Not proved

This record is the decision; it proves nothing. No step outside a personal space has run at a person's runner. The
legal reading of (7) has not been made, and nothing here shows that the use it asks about is permitted. The run door
is unproven on a real ingress (S65-02). Whether a cancel reaches a sleeping machine before its lease lapses is
untried; the close of ADR 0143 does not depend on it.

## Amendment, 2026-12-15: the legal reading of (7) is made, and the switch of (6) is offered (S89-93)

The product owner decided it on 2026-12-15, from two pages of the vendor read that day, *Legal and compliance* and
*Authentication* of Claude Code. The questions of (7), the answer to each, the plans it covers and what stays
unsettled are in [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md),
"The legal reading ADR 0248 §7 asked for". In short: an accepted responsible person's own Claude subscription may
serve their own runs in an organisation's projects, on every plan that makes such a token, where their
organisation's administrator turned the switch on after telling its members what follows.

`project_subscriptions` is therefore written by `PATCH /orgs/{org}`, by an organisation administrator, off by default,
with two states instead of one: `unmasked_projects` (what `true` meant here) and `every_project`. For a step at a
person's runner the two are the same switch, and everything else of (6) holds. The refusal `legal_reading_owed` was
never built, nor was the test (6) names for it; what holds the switch now is
`apps/api/tests/test_lent_subscriptions.py` and `packages/core/tests/test_project_subscriptions_switch.py`.
