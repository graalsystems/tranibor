# 0262 — A person's own machine runs that person's runs: the personal runner is a personal outpost

> **Amended by [ADR 0344](0344-a-code-session-opens-a-person-s-coding-cli-on-a-project-under-a-key-of-its-own-and-hands-a-work-item-back.md)** (2026-12-21): §9 — a run's key is still never offered to a person's runner; a code session's key, capped and alive only while its CLI beats, is given to the person's machine.

- **Status**: proposed, 2026-11-26 (the product owner's decisions of 2026-11-26, stream S89; amends
  [ADR 0147](0147-an-outpost-only-dials-out.md) §1, §4, §11 and, for phase C only, its refused "A personal
  device as an execution place of a shared project's workflow",
  [ADR 0149](0149-a-tool-may-live-at-an-outpost.md) §12 and
  [ADR 0222](0222-an-agent-does-not-ship-unisolated-in-production-without-a-named-opt-out.md) §2; each clause is
  quoted under "Amended, and how")
- **Concerns**: `outposts` (a new `owner_user_id`) and a new table `outpost_runs`
  (`apps/api/src/tranibor_api/db/models/outposts.py`); the routes `/me/runners` (a new `routers/me_runners.py`)
  and the administrator's routes of `routers/outposts.py`; the door's poll (`outposts/door.py`: `_look`,
  `_poll`), a new `outposts/runs.py` for the runs lane, the rendezvous (`outposts/rendezvous.py`: `claim`,
  `_unclaimed`, `sign_call`) and `tranibor_adapters.sealing`; the door's contract
  `packages/contracts/outpost-door.yaml` (protocol 2) and a new
  `packages/contracts/schemas/outpost-run.schema.json`; `ExecutorKind`
  (`packages/contracts/src/tranibor_contracts/enums.py`), `EXECUTOR_CAPABILITIES`
  (`packages/adapters/src/tranibor_adapters/base.py`), `RoutingExecutor` and a new executor module
  `tranibor_adapters/executor/outpost_runs.py`; `prepare_stage` (`activities/stage.py`), `start_run` and
  `await_run` (`activities/execution.py`), a new `activities/placement.py`; the columns `runs.executed_at`,
  `runs.work_owner_user_id` and `runs.on_behalf_of`; the policy `sandbox.personal_runner`
  (`policy.schema.json`); a conversation's placement (`agent_sessions.placement`) and turn
  (`services/conversations.py` `_turn`, `services/agent_sessions.py` `respond`,
  `routers/agent_session_pods.py`); the daemon `tranibor-outpost` (`packages/outpost`). Builds on
  [ADR 0010](0010-gates-are-mechanisms.md),
  [ADR 0101](0101-governance-the-platform-does-not-enforce-is-refused.md),
  [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md),
  [ADR 0143](0143-a-run-that-ended-stays-ended.md),
  [ADR 0144](0144-the-run-s-api-answers-only-where-runs-are.md),
  [ADR 0146](0146-the-runner-and-the-agent-do-not-share-a-container.md) and
  [ADR 0148](0148-the-outpost-door-is-a-third-door-with-its-own-contract.md). Siblings of the same day: what a
  run on a person's own subscription spends and where that credential lives (ADR 0264), the personal
  installation (ADR 0242), the surfaces that install and start the daemon (ADR 0243), the relay (ADR 0244);
  planned for phase C, a responsible person's step at their runner (ADR 0248)

## Context

The product owner wants one person to run Tranibor for themself, with the agents on their own machine and their
own vendor sign-in (decisions of 2026-11-26). The agent must therefore run where that sign-in is. What exists:

- **An outpost dials out** (ADR 0147): its instances make their keys on the spot, poll a door for 25 seconds
  (ADR 0148) and claim calls under a lease and an epoch (`rendezvous.claim`). It carries `tools` only. ADR 0147
  §1 keeps it "the organisation's, never a project's or a person's", and ADR 0149 §12 lists what would have to
  hold before `runs`: `OutpostCapability.RUNS` is reserved and `AnnouncedCapability` is `Literal["tools"]`.
- **A run is pushed.** `start_run` mints the run token when the run is queued (`mint_run_token`), and every
  executor starts a pod or a container the platform reaches.
- **A person's own work has a place**: the personal space (ADR 0134), under the restrictive policy
  `projects_personal_owner`.
- **Nothing records where a run executed**, nor whose machine may execute it.

A laptop is not a pod. It sleeps, its owner is root, and the platform verifies nothing on it. Two questions
follow, and this record answers each apart: whose runs may go to a person's machine (that person's own, and no
one else's), and what the platform promises about them (what it refuses at placement, and what it only records).

## Decision

1. **A personal outpost: one per person and organisation, each machine an instance.** `outposts.owner_user_id`
   names the person; a unique index on (`org_id`, `owner_user_id`) keeps one per person, as
   `uq_projects_personal_owner` keeps one personal space. Each of the person's machines is an instance (ADR 0147
   §2 unchanged). A personal outpost announces `runs` and nothing else; an organisation's outpost announces
   `tools` and nothing else, and `OutpostCreate` still refuses `runs` (`apps/api/tests/test_outposts_api.py`).
   Its instances, enrolments and offers are under a restrictive policy copied from `projects_personal_owner`:
   seen by the owner's sessions, by the door that names the outpost, and under the platform scope; by no other
   person. The `outposts` row stays an organisation row. Held by
   `apps/api/tests/test_personal_outposts_postgres.py::test_rls_hides_a_personal_runner_from_another_user` (a
   raw SELECT under another user's scope finds no row) and
   `apps/api/tests/test_personal_outposts.py::test_a_member_never_sees_another_members_runner` (404).
2. **Enrolled and approved by its owner only.** The owner creates the outpost, asks for the enrolment token and
   approves the instance against its fingerprint through `/me/runners` (`listMyRunners`,
   `createMyRunnerEnrolment`, `approveMyRunnerInstance`, `pauseMyRunner`, `resumeMyRunner`, `revokeMyRunner`),
   in a session that carries an authentication time; a token still cannot approve (ADR 0147 §4). The daemon
   enrols with the door's existing signed `enrol` verb. In a personal installation, `tranibor local` signs the
   owner in with an owner ticket on the loopback door (ADR 0242) and runs the three steps. A hosted deployment
   uses the device flow later, in phase C (S89-85: `routers/device_sign_in.py`, `client_kind: runner`, a
   single-use session that opens the enrolment and approval routes of `/me/runners` only). Every administrator
   route under `/orgs/{org}/outposts/{slug}/` that reaches an instance, an enrolment or a call refuses a
   personal outpost (403 `personal_outpost`); the routes on the outpost itself accept it: list, get, pause,
   revoke, delete. A pause is lifted by the side that made it: an administrator's by `resumeOutpost`, the
   owner's by `resumeMyRunner`. Why: an administrator who could enrol a machine of theirs into a person's
   outpost would receive that person's sealed runs and run them on the administrator's own subscription
   (ADR 0264). Held by
   `apps/api/tests/test_personal_outposts.py::test_every_admin_route_is_classified_for_a_personal_outpost`,
   which reads the route table of `routers/outposts.py`: a route added later is classified or the test fails.
3. **Door protocol 2: a runs lane inside the poll, and no new verb.** `runs` is announced from protocol 2 only,
   by an instance of a personal outpost. The poll's request gains `runs_running` (the offers the instance runs:
   listing one renews its lease) and `runs_ended` (each with its exit code), and states what the instance takes:
   its modes (`docker`, `native`), the offer kinds it knows (a stage's run, and `conversation_turn`, 11), its
   capacity. The answer gains `runs` (each offer sealed and signed) and `cancel_runs`. A protocol-1 daemon
   ignores both answer fields (`OutpostPollAnswer` is lenient) and is never handed an offer. ADR 0148 §3 holds:
   four verbs, and `DOOR_ROUTES` (`tests/licences/test_mcp_gateway_boundary.py`) is unchanged; the lane lives in
   the door's directory and imports no broker module (ADR 0148 §12). Held by
   `packages/contracts/tests/test_outpost_contracts.py::test_runs_is_announced_from_protocol_2_only` (it
   replaces `test_runs_is_reserved_and_no_message_of_protocol_1_carries_it`) and
   `apps/api/tests/test_outpost_door_runs.py::test_protocol_1_never_gets_a_run`.
4. **An offer is claimed once, and its run token is minted at the claim.** An offer is a row of `outpost_runs`
   (the run's id, its outpost, its kind, the mode placement chose, its state: `offered`, `claimed`, `ended`,
   `lost`, `cancelled`, `expired`). `_look` claims offers for the polling instance with `FOR UPDATE SKIP LOCKED`
   and a compare-and-set on the state, as a call is claimed, and only an offer whose kind and mode the instance
   announced, within its capacity. Then, and never before, the door mints the run token (`mint_run_token`, valid
   the run's maximum minutes plus 15), seals it with the run's API address and the assignment
   (`outpost-run.schema.json`) to the claiming instance's key (`sealing.seal`, the run's id as associated data),
   and signs the envelope as it signs a call (`sign_call`, ADR 0148 §13). The row never holds the token; it
   exists in the poll's answer only. A claimed offer is never handed over again, to any instance: the platform
   cannot know whether a sleeping laptop started the agent, the reason a claimed write is never leased again
   (ADR 0149 §5). The daemon verifies the door's signature against its pinned keys before it opens anything,
   journals the offer before it starts it and reports its end in the next poll. Held by
   `apps/api/tests/test_outpost_door_runs.py` (`::test_two_instances_one_claim`,
   `::test_the_token_is_only_in_the_sealed_envelope`, `::test_a_claimed_offer_is_never_handed_over_again`),
   `apps/orchestrator/tests/test_start_run_on_outpost.py::test_no_run_token_is_minted_at_start` and
   `packages/outpost/tests/test_daemon_runs.py::test_a_run_is_started_once_even_after_a_restart`.
5. **A lapsed lease loses the run, and ADR 0143 closes it.** Each poll of the claiming instance that lists the
   offer in `runs_running` sets its lease to `lease_s` from that poll, never past the claim plus the run's
   maximum minutes; a poll of another instance renews nothing, and nothing else extends it (ADR 0148 §9 holds:
   the lifetime is the door's, whatever the daemon asks for). A lease that lapses (the lid closed, the machine
   offline) or a revocation marks the offer `lost`. The executor reports it as a run it no longer knows, and the
   orchestrator closes the row with the reason `lost` before anything else (ADR 0143 §2): from then on the run's
   API answers the late process 409 `run_closed` (ADR 0143 §5), and that instance's next poll carries the run in
   `cancel_runs`. The workflow's retry makes a new run id. Nothing is added to the token and `refuse_closed_run`
   reads no new row: ADR 0143 §9 holds. Between the lapse and the close, one interval of `await_run` at most
   (`heartbeat_seconds`), the claimed process can still call, the same window any executor's lost run has. Held
   by `apps/api/tests/test_outpost_door_runs.py::test_a_poll_that_omits_a_run_lets_its_lease_lapse` and
   `::test_a_lost_offer_closes_the_run_and_its_api_answers_run_closed`.
6. **An executor kind `outpost`, with the capabilities `queue`, `claim` and `separate_agent`.** `claim` joins
   `EXECUTOR_CAPABILITIES`: the token is minted when an instance claims the run, so `start_run` mints none for
   such an executor; `separate_agent` is the docker mode's (10). The executor is a new module,
   `packages/adapters/src/tranibor_adapters/executor/outpost_runs.py`. `start` writes the offer and starts
   nothing; `status` reads it (`offered` is pending, "waiting for <owner>'s runner"; `claimed` is running;
   `ended` follows the exit code; `lost` is lost); `cancel` puts the run in `cancel_runs`. An offer nobody
   claims is withdrawn at the queue bound (`QUEUE_MAX_MINUTES`, or the run's `queue_timeout_minutes`) and the
   run closes `queue_timeout`, as a queued run does today. The executor sits behind `RoutingExecutor` beside the
   platform's; in a personal installation it is the only one (ADR 0242). Held by
   `apps/orchestrator/tests/test_start_run_on_outpost.py` (`::test_queued_with_the_owner_named`,
   `::test_queue_timeout_withdraws_the_offer`) and
   `packages/adapters/tests/test_outpost_run_executor.py::test_status_maps_the_offer`.
7. **Placement comes first, before the model and the money.** `place_run` (`activities/placement.py`) is the
   first step of `prepare_stage`, before `ModelResolver` and `_reservation`, because a run on a person's
   subscription resolves its model and reserves differently (ADR 0264). It is a step of an existing activity,
   not a new activity: nothing under `workflows/` changes. It decides where the run executes, in which mode, and
   for whom; `runs.executed_at` (`platform` or `outpost:<id>`), `runs.work_owner_user_id` and
   `runs.on_behalf_of` are written beside `_record_chain` (ADR 0264 §1 adds `runs.credential`), and
   `run.placement` is journaled. A deterministic job step (ADR 0056) is placed too (`prepare_job`,
   backend `job`), and it runs on the platform under every policy, `required` included: it has no model and no
   credential, so it uses no subscription and there is nothing for a runner to honour. It is recorded as any
   placed run (`executed_at` `platform`, its work owner, `on_behalf_of`, one `placement.decided` line; the
   credential column reads `gateway` though no key is minted), and never offered to a person's runner. Every
   deployment records it so (hosted ones too: `executed_at`, `credential`, one `placement.decided`). In a personal
   installation, whose one executor is the outpost's (ADR 0242 §6), a job is only recorded: it cannot start there,
   and `refusal_at_start` says so (`a_job_has_no_platform_executor`: "a personal installation has no platform
   executor for a job step"). An agent step is the opposite: under `required` it is refused rather than run on the platform. Held by
   `test_placement.py::test_a_job_step_runs_on_the_platform_and_is_recorded_there_under_every_policy`,
   `::test_a_job_step_of_a_personal_installation_is_refused_at_start_with_its_own_message` and
   `::test_a_job_step_on_a_hosted_deployment_is_recorded_and_journaled_like_any_placed_run`.
8. **Whose runner: the work owner's, never the initiator's.** A run is offered only to the personal outpost
   whose `owner_user_id` is the run's work owner: in phase A, the owner of the personal space the run belongs
   to; in phase C, the responsible person who accepted the work item (ADR 0247 and ADR 0248, both planned).
   Never the initiator, who can be an API token, an automation, a rule or a teammate: none of them may drive a
   person's machine for work that is not that person's. A run is never offered to another person's runner, and
   in phase A a shared project never places on a person's runner, whatever its policy says. Held by
   `apps/orchestrator/tests/test_placement.py` (table-driven over personal space and shared project, runner
   present or absent, modes; `::test_never_another_persons_runner`,
   `::test_a_shared_project_never_places_on_a_runner_in_phase_a`).
9. **The policy `sandbox.personal_runner`**: `placement` (`never`, `preferred` or `required`),
   `prefer_wait_minutes`, `credential` (a list of `gateway` and `subscription`) and `native` (`refused` or
   `accepted`). `required` waits for the work owner's runner (6) and tells the person; a work owner with no
   runner is refused, not retried. `preferred` takes the runner when it is present
   (`services.outposts.presence`) and can honour the run, otherwise the platform, after `prefer_wait_minutes` at
   most. `never` is the platform. The personal posture (ADR 0242) defaults to `required`, and elsewhere the
   default is `never`; `credential` and its defaults are ADR 0264 §2's. In phase A a runner takes subscription
   runs only: an offer carries no gateway key. A gateway key sealed for a laptop that may sleep for hours, with
   the budget it would hold, is deferred; a person without a subscription runs on a platform executor.
10. **Docker first, native by name.** In `docker` mode the daemon starts the run with `LocalDockerExecutor` and
    `separate_agent` (ADR 0146): the runner's container and the agent's, secrets passed by name, on the personal
    installation's `runs` network, which reaches outside only through the egress proxy. `native` is an opt-in of
    the daemon's local policy: the runner as a process and the agent its child (isolation `process`), confined
    by Landlock on Linux (`tranibor_runner.confine`, writes only), unconfined on macOS, refused on Windows,
    where the daemon's journal and the launcher are POSIX-only (WSL2 or docker mode instead). The judgment of
    ADR 0222 is made at placement, for the mode chosen: `place_run` calls `unisolated_agent_refusal` with docker
    as a separate agent and native as `process`, and with the organisation's policy `native: accepted` as the
    opt-out; a project may tighten that policy, never widen it (`tranibor_core.policy_ceiling`). In staging,
    prod and the personal posture a native run is therefore placed only under `native: accepted`, logs
    `agent_isolation.none_accepted` with `outpost:<id>`, and the runner repeats the judgment from its
    assignment. Placement also refuses what a laptop cannot honour: a `sandbox.runtime` of `gvisor` or `kata`,
    an A2A step ([ADR 0062](0062-remote-agents-over-a2a.md)), and a native mode where the deployment holds runs'
    egress behind a proxy ([ADR 0070](0070-network-access-is-bounded-and-enforced-per-run.md)) without
    `native: accepted`. Under `required` such a run fails with a code naming the field; under `preferred` it
    stays on the platform. Held by `apps/orchestrator/tests/test_placement.py` and
    `packages/adapters/tests/test_personal_isolation.py` (`::test_native_refused_in_prod_without_the_policy`,
    `::test_accepted_and_logged_with_it`).
11. **A conversation turn is an offer of its own, one per turn.** A conversation records where it runs, for its
    whole life: `agent_sessions.placement` is `platform` or `personal_runner`, and `personal_runner` by default
    in the personal posture (ADR 0242). A conversation placed `personal_runner` offers each turn, kind
    `conversation_turn`, to the outpost owned by the conversation's owner (`agent_sessions.user_id`) and to no
    other; what the turn spends and which credential it uses are ADR 0264 §10's. `respond` hands it to a new
    `respond_on_runner`; `_turn` keeps `claim_turn`, the conversation's lease, cancel and the journal. An offer
    not claimed within `claim_wait_s` (20 seconds by default) fails the turn `runner_offline`: nothing is queued
    across a sleep. The claim mints a run token whose subject is `turn-{conversation}-{n}`, valid the turn's
    maximum minutes plus 5, sealed to the claiming instance; it speaks for that turn only, on the internal
    session routes (`session_pod_record`). A lapsed lease fails the turn `runner_lost` and drops the partial
    answer; a later post is refused 409 (`lease_lost`). Between turns the runner keeps no platform credential:
    its ACP session id, the last turn it recorded and the instructions' digest only; the platform's history is
    the source of truth. Held by
    `apps/api/tests/test_conversation_on_runner.py::test_a_runner_that_sleeps_mid_turn_loses_it`,
    `apps/api/tests/test_conversation_runner_tokens.py::test_a_turn_token_works_for_its_turn_only` and
    `packages/outpost/tests/test_daemon_turns.py`.
12. **Callbacks go to the run door, and the daemon is not a surface.** A run at a personal outpost calls the
    run's API at a run door (ADR 0144, `TRANIBOR_RUN_DOOR_HOSTS`): in a personal installation, its loopback and
    its `runs` network (ADR 0242). Never through the outposts' door, which carries assignments and no run API
    (ADR 0148 §12), and never through the relay (ADR 0244), whose listener answers 404 to `/outposts/*` and
    `/api/v1/internal/*`. A hosted deployment's runners wait for the run door proven on a real ingress (S65-02).
    The daemon shows nothing, signs no person in and decides nothing: it runs what the platform decided, for its
    owner. It is not a surface of ADR 0154 or ADR 0155; a surface may install, start and stop it as a separate
    process (ADR 0243).

## What is refused, and what is only recorded

The platform verifies nothing on a person's machine: not the wall, not the isolation, not the egress. ADR 0149
§12 asked for a verified wall and a CONNECT proxy pinned to two hostnames because an organisation's outpost runs
inside a network for many people. A personal runner runs on its owner's machine, for its owner alone. So the
platform refuses what it knows that place cannot honour, records the rest, and does not offer the rest as a
guarantee (ADR 0101).

| Concern | Refused | Only recorded |
|:--|:--|:--|
| Who | an administrator's enrolment or approval on a personal outpost (403); an offer to another person's runner; the initiator as work owner; a shared project's run on a runner in phase A | who enrolled and approved each instance (audit `outpost.approve`) |
| Protocol | `runs` from an organisation's outpost or a protocol-1 instance; a second claim; a hand-over after a claim; the run's API after the close (409 `run_closed`); a turn's post after its lease (409 `lease_lost`) | the instance that claimed, when, its daemon version |
| Place | `gvisor` or `kata`; an A2A step; native without `native: accepted` in staging, prod and the personal posture; native on Windows | `executed_at`, the mode, the isolation, the confinement (the Landlock ABI, none on macOS), `egress: not observed` for a native run, `agent_isolation.none_accepted` for each native run |
| Evidence | a gate with `measured_only` (`gates/__init__.py`) refuses an outpost run's facts, which are declared (`packages/core/tests/test_gates_executed_at.py::test_measured_only_refuses_runner_facts_of_an_outpost_run`) | the facts themselves, as the runner declared them |

## Amended, and how

- **[ADR 0147](0147-an-outpost-only-dials-out.md) §1**: "in this version its scope is the organisation's, never
  a project's or a person's." An outpost may now be one person's, for that person's runs only (1); it is still
  never a project's.
- **ADR 0147 §4**: "Someone who holds `outpost:manage` (the organisation's administrator, whose role holds every
  permission) creates the outpost and asks for an enrolment token". For a personal outpost its owner does,
  through `/me/runners`, and no administrator can (2); the approval against the fingerprint, in a session that
  carries an authentication time, is unchanged.
- **ADR 0147 §11**: "`tools` is this version. `runs`, a whole run executing at an outpost, is not decided here".
  Decided here, for personal outposts only (3 to 6); an organisation's outpost still announces `tools` and
  nothing else.
- **ADR 0147, refused**: "A personal device as an execution place of a shared project's workflow." It holds in
  phase A: a shared project never places on a runner (8). Only ADR 0248 (planned, phase C) may lift it, for the
  runner of a work item's accepted responsible person.
- **[ADR 0149](0149-a-tool-may-live-at-an-outpost.md) §12**: "Until a record decides it, `runs` is a capability
  no outpost announces." This record decides it for personal outposts. Of the conditions §12 lists, these hold
  as written: a run's token "is minted when an instance claims the run, never when it is queued" (4); "run
  callbacks have an entrance of their own" (12); "`executed_at` is a recorded fact, `platform` or
  `outpost:<id>`, not an assurance level" (7); the runner and the agent are in separate containers in docker
  mode, and native mode is a named opt-out (10). These do not apply to a person's own machine: the token
  "carries the outpost and the epoch of the lease" (a single claim and ADR 0143's close replace it, 5); "a
  CONNECT proxy of the daemon pinned to those two hostnames" and "the wall is the outpost's, and it is verified"
  (what the platform cannot verify there is refused at placement or recorded, below). For an organisation's
  outpost §12 stands.
- **[ADR 0222](0222-an-agent-does-not-ship-unisolated-in-production-without-a-named-opt-out.md) §2**: "One
  function, `unisolated_agent_refusal`, judges `TRANIBOR_ENV` (`is_production`), the isolation the run asks for
  and the opt-out `TRANIBOR_AGENT_ISOLATION=none-accepted`." For a run placed at a personal outpost the opt-out
  it reads is the organisation's policy `sandbox.personal_runner.native: accepted`, never the deployment's
  variable (10); every other executor keeps §2 as written.

## Unchanged, on purpose

- **ADR 0143 §9** ("No column, no migration, no claim in the token"): the closure of a lost run adds none of the
  three. `runs.executed_at`, `runs.work_owner_user_id` and `runs.on_behalf_of` are this record's columns; no
  route of the run's API reads them.
- **ADR 0148 §3 and §12**: four verbs, `DOOR_ROUTES` frozen, no broker import in the door's directory.
- **ADR 0061 §3**: only a project's agents run in a project's workflow, wherever the run executes.
- **ADR 0147, "A phone as an execution place"**: refused; a phone stays a surface (ADR 0193).
- **ADR 0147, "A local model gateway with a declared cost"**: refused; a runner hosts no model gateway, and what
  a subscription run books is ADR 0264's unmeasured line, not a declared cost.
- What a runner-placed turn changes in ADR 0134 §3, §5 and §6, ADR 0080 §10 and the ADR 0141 table (a credential
  per turn, a title cut from the first message, deltas relayed from the runner) is amended by ADR 0264, not
  here.

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| A `runners` object with its own tables, door and daemon | the protocol must diverge from the outposts' | it duplicates enrolment, signed requests, the poll, the journal and the uplink, which then drift | **Refused**: the outpost gains an owner |
| `runs` on an organisation's outpost | a build needs what only that network has | ADR 0149 §12 must hold first (verified wall, pinned proxy) and no scenario asks for it | Not now; ADR 0149 §12 stands for them |
| Verbs of their own (`runs/{id}/heartbeat`, `runs/{id}/exit`) | polls are rare | a poll every 25 seconds already carries lanes (ADR 0148 §7); each verb is one every daemon must learn | **Refused** (ADR 0148 §3) |
| An epoch or the outpost in the run's token | one token serves several claims | it amends ADR 0143 §9 and its refused "token epoch"; claiming once makes one token per run unambiguous | **Refused** |
| A lease read in `refuse_closed_run` on every call of an outpost run | the window between lapse and close must be zero | one more read on every call, ADR 0143's refused deny-list in another form | **Refused**; the close suffices |
| The token minted at queue time and renewed (`renew`) | queues are short | a laptop may be away for hours, and ADR 0149 §12 asks for minting at claim | **Refused** |
| A claimed run handed over again after a lapse | the claim provably never started | the platform cannot know | **Refused**, as ADR 0149 §5 for writes |
| The initiator's runner | the initiator is always the person | it can be a token, an automation or a teammate | **Refused** |
| The run's API through the outposts' door or the relay | there is no run door | a generic tunnel (ADR 0147), and the relay's operator would carry every run's token | **Refused** |
| One long-lived offer per conversation | turns follow each other fast | a credential lives between turns (ADR 0134 §3 is per turn) and a process per open conversation | **Refused**; one offer per turn |
| `TRANIBOR_AGENT_ISOLATION=none-accepted` as the opt-out for native runs | one operator owns every machine | it accepts every member's laptop and the platform's own executors at once | **Refused**: the organisation's policy |

## Consequences

- One contract-change PR (S89-08) carries door protocol 2, `outpost-run.schema.json`, `ExecutorKind.OUTPOST`,
  the capability `claim`, `/me/runners`, `client_kind: runner`, `sandbox.personal_runner` and the run's
  `executed_at`; the migrations add a column to `outposts`, three to `runs` (`executed_at`,
  `work_owner_user_id`, `on_behalf_of`; ADR 0264 adds `credential`) and the table `outpost_runs`, each a
  security path for human review.
- The door mints run tokens. Where it runs as its own Deployment (ADR 0148 §8) it holds the run-token private
  key, a wider blast radius than today; the chart gives it that key only when runs are on.
- A laptop that sleeps loses its runs, and the retry repeats their work. A sleep inhibitor held by the daemon
  while it runs (phase A2, S89-53) reduces this; it does not remove it.
- A run waiting for an offline runner holds nothing: no token, no key, no reservation.
- Native mode and the gate change for `measured_only` are built (S89-51): `GateContext.executed_at` makes
  `measured_only` treat an outpost run's facts as declared, and a native runner (`runs.mode: native`, announced at
  each poll and stored in `outpost_instances.run_modes`) is placed only under `native: accepted`, logged and
  journaled per run. The folders a native run may write beyond its own are named in the machine's policy
  (`runs.write_roots`, S89-52): Landlock rules on Linux, recorded as not enforced on macOS, never the user's home,
  and docker mode takes none until it declares mounts.
- Stories S89-08, S89-15 to S89-18, S89-25, S89-34 to S89-39 and S89-51 to S89-55 build it. This record proves
  nothing; each guarantee above names the test that will hold it.

## Amendment, 2026-12-01: in phase A the executor is a deployment's or a project's own (S89-17)

6 says the executor sits behind `RoutingExecutor` beside the platform's. No build path does that in phase A:
the executor is the personal installation's only one (ADR 0242) or a project's `runtime: outpost` connector,
and a run placed on a runner where the deployment's executor is the platform's is refused at its start
(`subscription_needs_personal_runner`), never run there. Routing a hosted deployment's runs between the two
waited for personal runners on a hosted deployment (S89-86) and the run door they call (12, S65-02), and is
built since (the amendment of 2026-12-13, S89-89). What 6
asks of a routing executor holds already: `start_run` asks it which of its two would take the run
(`capabilities_to_start`), and mints no token and no key when that one claims. Held by
`apps/orchestrator/tests/test_start_run_on_outpost.py::test_behind_a_routing_executor_the_executor_that_takes_the_run_decides`.

## Not proved

This record is the decision; it proves nothing. No run has executed on a real laptop: sleep, Docker Desktop's
networking and macOS are untried. The run door is unproven on a real ingress (S65-02), so a hosted deployment's
runners wait for it. Whether a person's subscription may serve a shared project's request is a reading of the
vendor's terms that phase C waits for (ADR 0248, planned).

## Amendment, 2026-12-01 (S89-85 review): which session enrols and approves a machine of a runner

§2 asked for "a session that carries an authentication time", which a developer tool's session (`cli`, `editor`)
also carries: its `/device` page shows no fingerprint and asks for no fresh sign-in, so a phished code would have
let it issue an enrolment token and approve any machine within the approval's freshness, and the runner it enrolled
would have outlived it. The code is narrower, and right: `createMyRunnerEnrolment` and `approveMyRunnerInstance`
take the person's console session, or the `runner` session of the device flow (ADR 0248 §10), and nothing else; an
API token or a `cli` or `editor` session meets a 403 (`enrolment_requires_session`, `approval_requires_session`).
A personal installation answers a runner's device sign-in 404 on either door, its runner enrolling with the owner
ticket of §2. Held by `apps/api/tests/test_device_runner_enrolment.py`
(`::test_a_developer_surface_session_neither_enrols_nor_approves_a_runner`,
`::test_a_personal_installation_serves_no_runner_grant`).

## Amendment, 2026-12-13: on a hosted deployment the outpost executor stands beside the platform's (S89-89)

The amendment of 2026-12-01 left 6's "behind `RoutingExecutor` beside the platform's" unbuilt: a hosted
deployment could enrol a person's runner (S89-85, S89-86, S89-88) and no run ever reached it. It is built, as a
wrapper of its own and not as a case of `RoutingExecutor`, whose choice is a step's image (ADR 0072):

- **`PlacedRunExecutor`** (`packages/adapters/src/tranibor_adapters/executor/placed.py`) holds the platform's
  executor, which may itself route, and the outpost executor. A run goes to the second when, and only when, its
  spec says it was placed on a runner (`StageJobSpec.placed_on_a_runner`, written by `start_facts` from the
  run's recorded placement); nothing else of a spec sends it there. What follows the start is routed by the
  kind the run's row keeps (`runs.executor_kind`). `start_run`'s two refusals are unchanged
  (`refusal_at_start`): a run placed on a runner whose taker does not claim, and a run placed on the platform
  whose taker claims, start nowhere.
- **Built where personal runners are served.** `AdapterSet.from_connectors` wraps the deployment's executor
  when `TRANIBOR_PERSONAL_RUNNERS` is written true (`with_personal_runner_executor`), and leaves it alone when
  it is the outpost's already (a personal installation, a project's `runtime: outpost`). Off, a run a policy
  places on a runner is refused at its start (`subscription_needs_personal_runner`), as before.
- **12's run door has an address of its own.** A run or a conversation turn placed on a runner is told to call
  back at `TRANIBOR_RUNNER_API_URL` (the chart: `https://` and the first hostname of
  `global.outposts.personalRunners.runDoorHostnames`); every other run keeps `TRANIBOR_INTERNAL_API_URL`, the
  cluster's own address, which is never written in an offer. S89-86 had asked for `global.internalApiUrl`
  itself to be the run door, which sent every in-cluster run of the deployment through a public hostname; the
  chart no longer asks for it. Empty, the setting falls back to the internal address, which is right where the
  two are one (a personal installation's `runs` network).

A policy still decides, per run: `sandbox.personal_runner` is `never` by default outside the personal posture
(9), so a hosted deployment that turns the switch on changes nothing for a project that says nothing.

Held by `packages/adapters/tests/test_placed_run_executor.py`,
`apps/orchestrator/tests/test_hosted_personal_runner.py`,
`apps/api/tests/test_conversation_on_runner.py::test_a_hosted_deployment_offers_a_turn_at_the_runner_s_run_door_never_at_the_cluster_s_address`
and `tests/charts/test_personal_runners_chart.py`. Not proved: a run executed on a real laptop against a real
hosted deployment, and the run door on a real ingress (S65-02).

## Amendment, 2026-12-16: a turn may be served by a runner of the platform (S89-97)

[ADR 0307](0307-ask-answers-a-person-on-the-ai-account-they-lent.md) gives 11's turn token and routes to a runner of the platform, for a person who
lent their AI account. Such a turn is chosen at each message, on a conversation placed `platform`, and is started by a
worker: it is no offer. Nothing changes for a conversation placed `personal_runner`.
