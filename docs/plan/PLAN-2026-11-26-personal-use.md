# Plan — 2026-11-26: Tranibor for oneself, on one's own subscription

> English on purpose (ADR 0046). The plan is committed by its first story, S89-00. A supervising session may
> fan it out one story per worker and one PR per story; `sprint` in the backlog is the plan's wave.

Source: the product owner's requests of 2026-11-26. They asked whether Tranibor could use a person's own Claude or
Gemini subscription ("with Claude we have setup tokens"), how a desktop agent environment that runs the vendors'
CLIs on its users' subscriptions does it, and then for three situations to work end to end:

1. **(first)** one person runs Tranibor for themself, downloaded as the CLI, a desktop app (to create) or with
   Docker, and uses it from the web console or from their phone;
2. events from Slack, Microsoft Teams or Notion concern a person and call for an action (a workflow or other);
3. an organisation, an association or a team with projects, where each person takes charge of a request and is
   responsible for it end to end.

Throughout, agents run on the person's own machine (a **personal runner**, also used for local actions on that
machine) with the person's **own subscription** (`claude setup-token` gives `CLAUDE_CODE_OAUTH_TOKEN`, valid one
year).

Stream number: **S89**. ADR numbers: **0262** to **0248**, and the reserved **0194**. Before each ADR-creating story,
list `docs/adr/` on `main` and take the next free number if another session took one.

## 0. The constraint that shapes everything

The vendors' terms decide the design, not the other way round. Anthropic's legal and compliance page for Claude
Code says that OAuth authentication of the Free, Pro, Max, Ultra, Team and Enterprise plans supports ordinary use of
Claude Code and Anthropic's own applications, that third-party developers may not offer Claude.ai login in their
applications nor route requests through those credentials on behalf of their users, and that developers may not
collect, store or intermediate Claude.ai credentials or session tokens. It also says an end user may sign in to the
unmodified Claude Code binary with their own subscription. Google's Gemini CLI terms treat third-party tools using
Gemini CLI OAuth as grounds for suspension, and Google enforced it in 2026.

So the platform **never** holds, stores, relays or intermediates a subscription credential, and never uses one for
someone else. The only permitted pattern is the unmodified vendor CLI, signed in by the person, on the person's
machine, for the person's own work. This plan turns that into mechanisms with tests (ADR 0010, ADR 0101): the
credential lives in the personal runner's keychain and reaches only the child environment of the vendor CLI; a
canary proves it is nowhere on the platform side.

The repository was on the wrong side of that line in one place: the demo's `agent-creds` cluster-wide secret, filled
from a person's local credentials file and used by every run (`demo/values-demo.yaml`, `demo/README.md`). S89-56
retires it.

## 1. What exists and what is missing

| Need | State on `main` |
|:--|:--|
| A place that executes a person's runs | **partial**: outposts dial out, enrol with Ed25519/X25519 keys, long-poll the door and claim under a lease (ADR 0147-0149), but carry tools only; `runs` is reserved (ADR 0149 §12) and an outpost is an organisation's, never a person's (ADR 0147 §1) |
| Runs pulled rather than pushed | **missing**: every executor is pushed and the run token is minted at queue time (`activities/execution.py`) |
| The vendor CLI's own login | **partial**: with no run key the backends leave the CLI's authentication alone (`backends/base.py`), but the agent's HOME is a per-run directory and gemini-cli is forced to an API key |
| Costs without a gateway | **partial**: an unmeasured line exists for a gateway without spend read-back and for remote agents (ADR 0062 §6); a budget is still a reservation (ADR 0047) |
| A personal installation | **partial**: `docker compose up` is a development install (development sign-in, fsync off, the Docker socket in the worker) |
| A terminal and an editor | **exists**, but neither may run an agent on the person's machine (ADR 0154 §1, ADR 0155 §1) |
| A desktop app, a relay, Web Push | **missing** (ADR 0194 is cited by ADR 0193 and has no file) |
| Events addressed to a person | **partial**: the person-scoped event door matches an e-mail (`services/task_events.py`); no Slack or Notion intake; Teams only in the agents repository |
| A person responsible for a work item | **missing**: `initiated_by` is fixed at birth and nothing else names a holder |

Everything here is community edition. Nothing reads, needs or changes the enterprise edition.

## 2. Decisions of the product owner (2026-11-26)

| Topic | Decision |
|:--|:--|
| Order | Scenario 1 first, then 2, then 3 |
| Records amended | For this scope only: ADR 0154 §1 and 0155 §1, ADR 0147 (§1 and its refused personal device), ADR 0149 §12, ADR 0107 §6-7, ADR 0004, ADR 0047 and plan decision D6 for subscription runs, ADR 0222's opt-out. ADR 0061 §3 is kept |
| Phone | Through a relay hosted by GraalSystems; the installation dials out |
| Desktop app | Tauri |
| Execution on the laptop | Docker by default; native as an explicit opt-in, recorded on every run |
| Runner offline (scenario 3) | The run waits and its person is told; a project may choose a fallback to the platform |
| Costs of subscription runs | A separate line, not measured, outside every USD budget; turn and minute caps kept |
| Approvals from a chat | A link to the console; the decision is taken after a fresh sign-in |
| Sign-in of a personal installation | No password: an owner key on the computer, a phone paired by QR code, passkeys |
| Console chat | On the subscription from phase A: conversation turns run on the personal runner |
| Phone notifications | Web Push in the browser, with a notification-only service worker |
| Gemini | Claude only in phase A; Gemini or its successor after a spike |

On 2026-11-30, for scenario 3 (a person of an organisation, the runner on their laptop), the product owner added
that the desktop app also enrols a runner on a hosted deployment and connects Claude, with no local stack
(S89-88), that My runner says on each instance whether Claude is connected and what to do next (S89-54), and that
the app opens its native Connect Claude window from the exact link `tranibor://connect-claude` only (S89-48).

## 3. The architecture, in one page

1. **The personal runner is a personal outpost** (ADR 0262). An outpost gains an owner; each machine is an
   instance; only its owner enrols and approves it. Door protocol 2 adds a runs lane inside the poll, with no new
   verb. An offer is claimed once, the run token is minted at claim and sealed to the instance key, the poll renews
   the lease, and a lapsed lease closes the run through ADR 0143. `executed_at` records where a run executed.
   Placement happens before model resolution and reservation; the run goes to its **work owner** (the personal
   space's owner, later the accepted responsible person), never to the initiator and never to another person.
2. **A subscription stays on its owner's machine** (ADR 0264). The credential source travels in the sealed offer,
   never in `StageInput`. The platform reserves nothing, mints no key and books a `subscription` line. Shapes are
   refused at every platform ingress, the runner scrubs every body it sends by exact value, no platform container
   mounts the Docker socket where subscription runs are allowed, and a canary searches everything.
3. **A personal installation is one person's production** (ADR 0242): `TRANIBOR_ENV=personal`, every production
   refusal, one person enforced by the database, the sole member deciding alone with a fresh sign-in, sign-in by
   owner ticket, QR pairing and passkeys, doors told apart by the edge's listener, a bundle on published images.
4. **Surfaces may supervise** (ADR 0243): `tranibor local …` and the Tauri app start the stack and the runner as
   separate processes, and run no agent themselves.
5. **A relay passes TLS through** (ADR 0244): the phone reaches the installation by SNI; the relay never terminates
   TLS and never carries the runner's traffic.
6. **Web Push** (ADR 0194) tells the person a decision waits, straight from the installation to the push service.
7. **Conversations run on the runner too**: one offer per turn, Claude Code with only the platform's tools.
8. **Phase B** adds proven chat accounts and a chat door (ADR 0273) and personal notices (ADR 0246); **phase C**
   adds the responsible person (ADR 0247) and runs their steps at their runner, under their rights (ADR 0248);
   that runner is enrolled on a hosted deployment with the device flow, from the daemon or from the desktop app
   with no local stack (S89-85, S89-86, S89-88).

## 4. Invariants, each held by a test

1. No subscription credential on the platform side, for runs and conversations (S89-33, S89-40, S89-20, S89-21).
2. No platform service mounts the Docker socket in the personal posture (S89-27).
3. A personal outpost is enrolled and approved by its owner only (S89-15, S89-85, S89-88).
4. A subscription serves only its work owner's runs, on the work owner's runner (S89-18, S89-66).
5. The console in the desktop app gets no IPC (S89-48); the runner-only mode opens no console at all (S89-88).
6. A hand-over cancels what runs for the previous holder (S89-83).
7. Decisions are taken in a signed-in session with a fresh authentication (unchanged).

## 5. Waves

| Waves | Phase | What lands |
|:--|:--|:--|
| 0 | A | the plan and six records (S89-00 to S89-06) |
| 1 | A | the spike and the contract (S89-07, S89-08) |
| 2 to 6 | A | the posture and its sign-in; the personal outpost, its runs lane, executor and placement; the guards; the runner side; the relay server |
| 7 to 10 | A | the CLI, the bundle, the starter, conversations on the runner, the relay agent, Web Push, the desktop app, the proofs (S89-32, S89-33, S89-40, S89-47) |
| 11 to 16 | B | chat accounts, the chat door, rules, proposals, personal notices |
| 17 to 22 | C | the responsible person and their runner, enrolled on a hosted deployment, from the desktop app too (S89-88) |

Stories of the agents repository carry a `PP-` heading and have no backlog entry here.

## 6. Stories

**Phase A — scenario 1, a person on their own machine.**

### S89-00 · docs(plan): Tranibor for oneself on one's own subscription, stream S89 and its backlog stories

Phase A, wave 0, size S. Depends on: nothing.

Acceptance:

- docs/plan/PLAN-2026-11-26-personal-use.md is in the repository and every S89 story heading of the plan is a backlog story
- tests/docs/test_plan_s89_in_backlog.py turns red when a story is removed from the backlog or when a dependency does not come before its story

Where: `docs/plan/PLAN-2026-11-26-personal-use.md`, `docs/plan/status/S89.md`, `tests/docs/test_plan_s89_in_backlog.py`.

The test that fails without it: `tests/docs/test_plan_s89_in_backlog.py`.

PLAN-2026-11-26-personal-use. sprint is the plan's wave. The stories of the agents repository (PP-NN) have no entry here.

### S89-01 · docs(adr): 0240, a person's own machine runs that person's runs (the personal outpost)

Phase A, wave 0, size S. Depends on: S89-00.

Acceptance:

- The record is indexed as proposed and quotes each clause it amends: ADR 0147 §1, §11 and its refused personal device, ADR 0149 §12, ADR 0222 §2
- Each amended record carries a dated amendment note pointing back

Where: `docs/adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md`, `docs/adr/README.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

The product owner's decisions of 2026-11-26. ADR 0143 §9, ADR 0148 §3/§12 and ADR 0061 §3 are kept.

### S89-02 · docs(adr): 0241, a person's own subscription is used only by the vendor CLI on that person's runner

Phase A, wave 0, size S. Depends on: S89-00.

Acceptance:

- The record is indexed as proposed, starts from the vendor terms and names every mechanism with the test that will hold it
- Plan decision D6 is amended in docs/plan/00-index.md for subscription runs only; ADR 0107 §6-7, 0004, 0047 §1, 0010, 0029 §5, 0134 §3/§5/§6, 0080 §10 and the 0141 table carry amendment notes

Where: `docs/adr/0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md`, `docs/plan/00-index.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

A decision PR for D6. ADR 0109 §1 is unchanged: a subscription is not a gateway.

### S89-03 · docs(adr): 0242, a personal installation is one person's production

Phase A, wave 0, size S. Depends on: S89-00.

Acceptance:

- The record is indexed as proposed; plan decisions D9 and D11 are amended for the personal posture only; ADR 0184 §1 and ADR 0029 §3 carry amendment notes

Where: `docs/adr/0242-a-personal-installation-is-one-person-s-production.md`, `docs/plan/00-index.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

A decision PR for D9 and D11. The development compose.yaml stays a developer install.

### S89-04 · docs(adr): 0243, surfaces may install and supervise a personal installation and its runner

Phase A, wave 0, size S. Depends on: S89-00.

Acceptance:

- The record is indexed as proposed; ADR 0154 §1/§10 and ADR 0155 §1 carry amendment notes; the desktop app is a fifth surface that runs no agent in its own process

Where: `docs/adr/0243-surfaces-may-install-and-supervise-a-personal-installation-and-its-runner.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

ADR 0151 §3 is unchanged: the CLI binary still refuses every server module.

### S89-05 · docs(adr): 0244, a hosted relay reaches a personal installation by TLS passthrough

Phase A, wave 0, size S. Depends on: S89-00.

Acceptance:

- The record is indexed as proposed and says what the relay sees, keeps and never carries (runner and run-API traffic)

Where: `docs/adr/0244-a-hosted-relay-reaches-a-personal-installation-by-tls-passthrough.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

Amends nothing; records why it is not ADR 0147's refused generic relay.

### S89-06 · docs(adr): 0194, a person's devices are told by Web Push, with a notification-only service worker

Phase A, wave 0, size S. Depends on: S89-00.

Acceptance:

- The reserved number is written and indexed as proposed; ADR 0193 carries an amendment note (a progressive web app is refused except for notifications)

Where: `docs/adr/0194-a-person-s-devices-are-told-by-web-push.md`, `docs/adr/0193-the-phone-is-a-surface-of-the-platform.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

ADR 0193 and S81-02/S81-03 cite 0194, which had no file.

### S89-07 · spike(runner): Claude Code on a subscription through claude-agent-acp, measured

Phase A, wave 1, size M. Depends on: S89-02.

Acceptance:

- Measured in the runner image and natively (Linux, macOS arm64) with HOME forced as workspace.agent_home does: a setup-token token completes an ACP prompt; the ACP error when signed out; usage-limit texts; hosts contacted; loadSession and session/load; CLAUDE_CONFIG_DIR isolation; precedence against ANTHROPIC_API_KEY; request_permission for MCP tools; usage reported
- The findings are fixtures under packages/runner/tests/fixtures/subscription/ that later tests read

Where: `trials/2026-12-personal-subscription/README.md`, `packages/runner/tests/fixtures/subscription/`.

The test that fails without it: the tests of S89-22 and S89-23 fail while the fixtures are missing.

Gates S89-21 to S89-24 and S89-38. A trial README records what was run and on which versions.

### S89-08 · contract(schemas): personal runners, subscription runs, personal sign-in and turns on a runner

Phase A, wave 1, size L. Depends on: S89-01, S89-02, S89-03, S89-04, S89-05, S89-06.

Acceptance:

- contract-change, additions only: door protocol 2 (runs lane, cancel_runs, runs_running, runs_ended, runner block), outpost-run.schema.json, ExecutorKind outpost, executor capability claim, /me/runners, client_kind browser and runner, /auth/owner, /auth/methods, /me/device-pairings, /auth/device/session, passkey routes, cost kind subscription, policy sandbox.personal_runner, run executed_at and credential, Conversation.placement, AgentSessionTurn and its result extended, the turn deltas route, offer kind conversation_turn, relay.yaml, local-status.schema.json
- OutpostCreate still refuses runs; test_runs_is_reserved_and_no_message_of_protocol_1_carries_it becomes test_runs_is_announced_from_protocol_2_only

Where: `packages/contracts/outpost-door.yaml`, `packages/contracts/openapi.yaml`, `packages/contracts/schemas/outpost-run.schema.json`, `packages/contracts/src/tranibor_contracts/enums.py`, `packages/contracts/relay.yaml`.

The test that fails without it: `packages/contracts/tests/test_outpost_contracts.py::test_runs_is_announced_from_protocol_2_only`.

One contract-change PR (ADR 0001), human review owed (ADR 0180 §3). No StageInput change.

### S89-09 · feat(core): personal is a production environment, and production is named in one place

Phase A, wave 2, size M. Depends on: S89-03.

Acceptance:

- TRANIBOR_ENV=personal is production: dev login, fakes, demo connectors, the direct gateway, a superuser role, clear Temporal payloads and unisolated agents are refused
- Every literal staging/prod check calls is_production(); an architecture test refuses a new one

Where: `packages/core/src/tranibor_core/production.py`, `apps/api/src/tranibor_api/config.py`, `packages/adapters/src/tranibor_adapters/builtins.py`.

The test that fails without it: `tests/architecture/test_production_is_named_once.py`.

packages/core/src/tranibor_core/production.py is the one place.

### S89-10 · feat(api): a personal installation holds one person, enforced by the database

Phase A, wave 3, size M. Depends on: S89-09.

Acceptance:

- An installation row records the posture; a trigger on memberships refuses a second person on every path; machine accounts are accepted; the API refuses to start on a mismatch

Where: `apps/api/src/tranibor_api/personal_installation.py` (not `services/installation.py`), `apps/api/src/tranibor_api/db/models/installation.py`, `apps/api/src/tranibor_api/bootstrap.py`.

The test that fails without it: `apps/api/tests/test_personal_single_member_postgres.py`.

Proven on PostgreSQL under the application role.

### S89-11 · feat(api): the sole member decides alone, with a fresh sign-in, recorded as such

Phase A, wave 4, size M. Depends on: S89-10.

Acceptance:

- In the personal posture the only person passes separation of duties, group-addressed steps and ADR 0196 excluded, always with a fresh authentication, and the decision records sole_member: true; the same case stays refused in prod

Where: `apps/api/src/tranibor_api/personal_installation.py` (`sole_member`), `apps/api/src/tranibor_api/services/actions.py`, `apps/api/src/tranibor_api/services/human_assignee.py`.

The test that fails without it: `apps/api/tests/test_sole_member_decides.py`.

services/actions.py, services/agent_releases.py, services/human_assignee.py.

### S89-12 · feat(api,web): the owner signs in on the loopback door; the edge names the door by listener

Phase A, wave 3, size L. Depends on: S89-09.

Acceptance:

- POST /auth/owner opens a session from a 60-second single-use ticket signed by the owner key, on the loopback door only; per-door cookies; a request without a door in the personal posture is refused

Where: `apps/api/src/tranibor_api/owner_sign_in.py`, `apps/api/src/tranibor_api/routers/auth.py`, `apps/web/src/app/login/page.tsx`.

The test that fails without it: `apps/api/tests/test_owner_sign_in.py`.

The door is decided by the edge listener, never by the Host header.

### S89-13 · feat(api,web): pair a phone from the computer with a one-time link shown as a QR code

Phase A, wave 4, size M. Depends on: S89-12.

Acceptance:

- Only the owner on the loopback door, freshly signed in, creates a 5-minute pairing; it is exchanged once on the relay door for a session listed and revocable under My account

Where: `apps/api/src/tranibor_api/routers/device_sign_in.py`, `apps/web/src/app/pair/page.tsx`.

The test that fails without it: `apps/api/tests/test_device_pairing.py`.

client_kind browser; a computer-initiated pre-approved device authorization.

### S89-14 · feat(api,web): passkeys sign the owner in and re-authenticate them on the relay door

Phase A, wave 5, size L. Depends on: S89-13.

Acceptance:

- WebAuthn with the relay hostname as RP ID and user verification; a passkey re-authentication counts as fresh for ADR 0170; a regressed counter and a foreign origin are refused

Where: `apps/api/src/tranibor_api/passkeys.py`, `apps/web/src/app/account/passkeys/page.tsx`.

The test that fails without it: `apps/api/tests/test_passkeys.py`.

Every route answers 404 outside the personal posture.

### S89-15 · feat(outposts): a person's own outpost, enrolled and approved by its owner only

Phase A, wave 2, size M. Depends on: S89-08.

Acceptance:

- outposts.owner_user_id with a restrictive RLS policy; /me/runners; one per person and organisation; every administrator route refuses to enrol or approve a personal outpost

Where: `apps/api/src/tranibor_api/db/models/outposts.py`, `apps/api/src/tranibor_api/routers/me_runners.py`.

The test that fails without it: `apps/api/tests/test_personal_outposts.py`.

Organisation outposts stay tools-only.

### S89-16 · feat(outposts): the door's runs lane, an offer claimed once, the run token minted at claim

Phase A, wave 3, size L. Depends on: S89-15.

Acceptance:

- outpost_runs claimed once (SKIP LOCKED + CAS); the token is minted at claim and sealed to the instance key; a poll naming the run renews its lease; a lapsed lease marks it lost and the run is closed through ADR 0143

Where: `apps/api/src/tranibor_api/outposts/runs.py`, `apps/api/src/tranibor_api/outposts/door.py`.

The test that fails without it: `apps/api/tests/test_outpost_door_runs.py`.

Reuses outposts/door.py, outposts/rendezvous.py and sealing.py.

### S89-17 · feat(executor): the outpost executor offers a run and mints nothing

Phase A, wave 4, size L. Depends on: S89-16.

Acceptance:

- ExecutorKind outpost (queue, claim, separate_agent): start writes the offer, status reads it (waiting for the owner's runner), cancel goes through cancel_runs, the queue timeout withdraws it

Where: `packages/adapters/src/tranibor_adapters/executor/outpost_runs.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/execution.py`.

The test that fails without it: `apps/orchestrator/tests/test_start_run_on_outpost.py`.

Registered as a runtime type behind RoutingExecutor.

### S89-18 · feat(orchestrator): a run is placed on its work owner's runner, or refused, never downgraded

Phase A, wave 5, size M. Depends on: S89-17.

Acceptance:

- place_run runs in prepare_stage before model resolution and reservation; work_owner is the personal space's owner, never the initiator; the personal posture defaults to required and subscription; a subscription profile maps to the provider's model id
- runs.work_owner_user_id and on_behalf_of are recorded next to the run chain

Where: `apps/orchestrator/src/tranibor_orchestrator/activities/placement.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/stage.py`.

The test that fails without it: `apps/orchestrator/tests/test_placement.py`.

Refused at placement: gVisor, A2A steps, policies a laptop cannot honour.

### S89-19 · feat(cost): a subscription run reserves nothing, mints no key, and is booked apart

Phase A, wave 6, size M. Depends on: S89-18.

Acceptance:

- No reservation, no key, no spend read; one ledger line of kind subscription at 0, unmeasured, outside every USD budget; turns and minutes still end the run

Where: `apps/orchestrator/src/tranibor_orchestrator/activities/outcome.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/run_key.py`.

The test that fails without it: `apps/orchestrator/tests/test_subscription_spend.py`.

The run keeps a nominal budget.usd the contract requires, labelled not a budget.

### S89-20 · feat(security): a subscription credential is refused and scrubbed on the platform side

Phase A, wave 2, size L. Depends on: S89-08.

Acceptance:

- One module defines the subscription shapes; they join SECRET_PATTERNS, redaction and SECRET_FILE_PATTERNS; /api/v1/internal refuses them; connector, secret and launch-env writes answer 422; DirectGateway and the worker refuse a shaped value

Where: `packages/core/src/tranibor_core/subscription_credentials.py`, `packages/core/src/tranibor_core/redaction.py`.

The test that fails without it: `packages/core/tests/test_subscription_credentials.py`.

No Temporal scrub codec (ADR 0264).

### S89-21 · feat(runner): the personal-runner mode, subscription only at an outpost, scrubbed by exact value

Phase A, wave 3, size M. Depends on: S89-07, S89-08.

Acceptance:

- A subscription run off an outpost exits with its own code; no model listener; gateway variables removed; every URL and body the runner sends the platform is scrubbed by exact value; a push whose diff holds the token is refused

Where: `packages/runner/src/tranibor_runner/runner.py`, `packages/runner/src/tranibor_runner/loopback/agent.py`.

The test that fails without it: `packages/runner/tests/test_subscription_run.py`.

The runner's single HTTP client to the platform carries the scrub.

### S89-22 · feat(runner,outpost): Claude Code on the person's subscription

Phase A, wave 4, size M. Depends on: S89-21.

Acceptance:

- tranibor-outpost personal login claude reads the token from stdin into the OS keychain or a 0600 file; the daemon announces anthropic only while one is present; the token reaches only the child environment of a subscription run; the ACP pre-flight maps a signed-out CLI to subscription_login_required

Where: `packages/outpost/src/tranibor_outpost/secrets.py`, `packages/runner/src/tranibor_runner/backends/claude_code.py`.

The test that fails without it: `packages/runner/tests/test_claude_subscription.py`.

Reads the S89-07 fixtures.

### S89-23 · feat(runner,orchestrator): a subscription signed out or at its limit stops for its person

Phase A, wave 5, size M. Depends on: S89-22.

Acceptance:

- Signatures from the spike give subscription_login_required and subscription_limit for subscription runs only; a patch marker makes them needs-human and never retried; older histories replay unchanged

Where: `packages/runner/src/tranibor_runner/budget.py`, `apps/orchestrator/src/tranibor_orchestrator/workflows/interpreter.py`.

The test that fails without it: `apps/orchestrator/tests/test_subscription_never_retries.py`.

Like BUDGET_NEVER_RETRIES.

### S89-24 · feat(network): a subscription run's egress names its provider's hosts, and only that run's

Phase A, wave 6, size S. Depends on: S89-18.

Acceptance:

- Provider hosts measured by the spike are implied only for subscription runs; a deny list wins and placement then refuses the subscription; gateway runs never get a provider host

Where: `apps/api/src/tranibor_api/services/network.py`.

The test that fails without it: `apps/api/tests/test_network_subscription_hosts.py`.

services/network.py.

### S89-25 · feat(outpost): the daemon runs runs in docker mode, never one run twice

Phase A, wave 5, size L. Depends on: S89-16, S89-22.

Acceptance:

- The daemon verifies, opens and journals each run before starting it; docker mode uses LocalDockerExecutor with separate_agent on the runs network, secrets passed by name; cancel stops it; the end is reported in the next poll; capabilities are computed

Where: `packages/outpost/src/tranibor_outpost/runs.py`, `packages/outpost/src/tranibor_outpost/runhost_docker.py`.

The test that fails without it: `packages/outpost/tests/test_daemon_runs.py`.

Native mode is S89-51.

Contract, by addition and outside S89-08's list: the optional `runs` block of `outpost-policy.schema.json`
(`OutpostRunsPolicy`, `IMAGE_REFERENCE_PATTERN`, `DOCKER_NETWORK_PATTERN`, `DEFAULT_RUNS_NETWORK`) and its
generated `ts/schemas.ts`. It goes in the wave PR as a `contract(schemas)` commit of its own, labelled
contract-change (ADR 0001).

### S89-26 · build(outpost): a native tranibor-outpost binary for Linux and macOS

Phase A, wave 6, size M. Depends on: S89-25.

Acceptance:

- A second build target, daemon plus runner, for linux x86_64/arm64 and macOS arm64/x86_64, refusing the API, the orchestrator, sqlalchemy and temporalio; the smoke runs doctor --json; Windows is pointed to WSL2

Where: `tools/cli_binary/build.py`.

The test that fails without it: `tests/tools/test_runner_binary.py`.

Unsigned until BLOCKERS S62-07 is resolved.

### S89-27 · feat(deploy): the personal bundle on published images, with an edge, durable data and no Docker socket in the platform

Phase A, wave 6, size L. Depends on: S89-09, S89-12, S89-16.

Acceptance:

- deploy/personal/compose.yaml uses only published images; only the edge publishes, on 127.0.0.1; no platform service mounts the Docker socket; PostgreSQL keeps fsync; secrets come from a generated file; /outposts and /api/v1/internal are routed on the loopback listener only; outposts on, executor outpost, run-door hosts set
- A runner profile mounts the socket into the person's runner container only

Where: `deploy/personal/compose.yaml`, `deploy/personal/Caddyfile`, `deploy/personal/Caddyfile.relay`.

The test that fails without it: `tests/deploy/test_personal_compose.py`.

The development compose.yaml is unchanged.

### S89-28 · feat(cli): tranibor local init, up, down, status, doctor, open and logs, by subprocess only

Phase A, wave 7, size L. Depends on: S89-27.

Acceptance:

- init writes the data directory, secrets and the owner key; up starts the bundle of the CLI's own version; open signs an owner ticket; status and doctor answer local-status.schema.json; no server module is imported

Where: `packages/cli/src/tranibor_cli/local/__init__.py`.

The test that fails without it: `tests/architecture/test_cli_local_imports_no_server.py`.

FORBIDDEN_MODULES unchanged.

What S89-27's review changed in the bundle this story ships, and what `up` owes it: the bundle has a fourth
file, `Caddyfile.relay`, which `edge-relay` mounts (package data and the binary's build included); each image
of this repository is `<image>:${TRANIBOR_VERSION}@${TRANIBOR_<COMPONENT>_DIGEST}`, so `up` writes
`<data>/release.env` with the variables the bundle declares in `x-release-env`, the digests read from a
verified source (a signed release manifest the CLI ships, or `cosign verify`), and passes it as a second
`--env-file`, which a test checks with `docker compose config` on the shipped bundle and exactly `up`'s
arguments; the CLI's copy declares `x-release-env`, so it takes no entry in `ALLOWED`
(`tests/architecture/test_supply_chain_pinned.py`). Before compose runs, `up` refuses a subscription
credential's shape (`tranibor_core.subscription_credentials`' shapes) in every value it hands compose:
`secrets.env`, `release.env` and the variables it sets itself, `x-secrets-env.optional` included (the shell's
value of a variable the bundle names never reaches compose); a test starts nothing when `secrets.env`'s
`ANTHROPIC_API_KEY` holds a subscription token.

### S89-29 · feat(cli): the personal runner beside the stack, started, enrolled and watched

Phase A, wave 8, size M. Depends on: S89-28, S89-26, S89-22.

Acceptance:

- local up downloads and verifies tranibor-outpost at the stack's version, writes its policy, starts it and enrols it with an owner ticket; local runner login claude passes stdin through without reading it or putting it in argv or environment

Where: `packages/cli/src/tranibor_cli/local/runner.py`.

The test that fails without it: `packages/cli/tests/test_local_runner.py`.

One enrolment API for the CLI and the desktop app.

### S89-30 · feat(deploy,cli): backups and restore of a personal installation, with a proof

Phase A, wave 8, size M. Depends on: S89-28.

Acceptance:

- Nightly and pre-upgrade backups of every database and the object store, a manifest first and a completion marker last; local backup and restore; doctor warns on an old or same-disk backup; a nightly proof restores a finished work item

Where: `deploy/personal/backup.py`, `packages/cli/src/tranibor_cli/local/backup.py`.

The test that fails without it: `tests/deploy/test_personal_backup.py`.

### S89-31 · feat(api): a personal installation seeds its starter into the owner's personal space

Phase A, wave 8, size M. Depends on: S89-27.

Acceptance:

- The offline lock carries the personal-assistant plugin (PP-01); the seed installs it idempotently into the personal space with placement required and credential subscription; the agent stages keep the claude-code backend

Where: `apps/api/src/tranibor_api/personal_seed.py`, `plugins/offline/plugins.lock`.

The test that fails without it: `apps/api/tests/test_personal_seed.py`.

The plugin itself is PP-01 in the agents repository.

### PP-01 · feat(agents): the personal-assistant plugin, for a fresh personal installation

In the agents repository. The plugin requires `requests` and reuses its brief writer and assistant. Its template
`personal-request` runs brief, approval, deliverable and acceptance with no server, so it runs on a personal
installation; its agent stages keep the `claude-code` backend. Evals and structure tests in that repository.
S89-31 locks the published archive.

### S89-32 · ci: the personal installation end to end on Linux, to a finished work item

Phase A, wave 9, size M. Depends on: S89-29, S89-11, S89-19, S89-31.

Acceptance:

- Job personal-install: local init and up on images built in CI, an owner ticket, a work item placed on the runner, a scripted ACP agent on a fake subscription, a sole-member approval, the item done; nightly on the published release

Where: `tools/personal_install_check.py`, `.github/workflows/ci.yml`.

The test that fails without it: the personal-install job.

### S89-33 · test(e2e): the subscription canary, the token is nowhere on the platform side

Phase A, wave 9, size M. Depends on: S89-25, S89-21, S89-20, S89-19.

Acceptance:

- A canary token goes through a full run; it and its base64 and URL forms are absent from every table, decoded Temporal history, docker inspect of every platform container, log, object and relay log; a tool call, a question and a push are part of the run; a positive control sees the agent received it

Where: `tests/e2e/test_subscription_never_reaches_platform.py`.

The test that fails without it: `tests/e2e/test_subscription_never_reaches_platform.py`.

Runs per PR in process and nightly against the bundle.

### S89-34 · feat(api): a conversation records where it runs; on the personal runner it asks no gateway

Phase A, wave 6, size S. Depends on: S89-08, S89-18.

Acceptance:

- agent_sessions.placement, personal_runner by default in the personal posture; opening one calls no gateway; hosted, voice and JSON assistants are refused with the field named; NULL reads as platform

Where: `apps/api/src/tranibor_api/services/conversations.py`, `apps/api/src/tranibor_api/services/agent_sessions.py`.

The test that fails without it: `apps/api/tests/test_conversation_on_runner.py::test_opening_on_the_personal_runner_asks_no_gateway`.

cost_ledger.subscription added by the same migration.

### S89-35 · feat(api): a turn token speaks for its turn only on the internal session routes

Phase A, wave 7, size S. Depends on: S89-34.

Acceptance:

- A turn-{id}-{n} run token is accepted only for a runner-placed conversation, its current turn, under its lease and before the turn is answered; 409 lease_lost otherwise

Where: `apps/api/src/tranibor_api/routers/agent_session_pods.py`, `packages/core/src/tranibor_core/hosted.py`.

The test that fails without it: `apps/api/tests/test_conversation_runner_tokens.py`.

Hosted pods' session tokens are unchanged.

### S89-36 · refactor(api): one toolset for a conversation turn, served to the prompt loop and to the internal tool routes

Phase A, wave 8, size M. Depends on: S89-35.

Acceptance:

- turn_toolset serves the same names to respond and to /internal/agent-sessions/{id}/tools; launch__x only proposes; behaviour of platform conversations unchanged

Where: `apps/api/src/tranibor_api/services/conversation_toolset.py`.

The test that fails without it: `apps/api/tests/test_conversation_runner_tools.py`.

### S89-37 · feat(api): a runner-placed turn is offered to its owner's runner, streamed from its deltas, booked without a gateway

Phase A, wave 9, size L. Depends on: S89-36, S89-16.

Acceptance:

- One conversation_turn offer per turn; deltas journaled and pruned at the answer; the result route books the history once; a subscription ledger line at 0; no key, reservation or model title; an unclaimed offer fails runner_offline, a lapsed lease runner_lost

Where: `apps/api/src/tranibor_api/services/runner_turns.py`, `apps/api/src/tranibor_api/services/turn_follow.py`.

The test that fails without it: `apps/api/tests/test_conversation_on_runner.py`.

### S89-38 · feat(runner): serve-turn, one conversation turn run by Claude Code on the subscription

Phase A, wave 8, size L. Depends on: S89-35, S89-22.

Acceptance:

- A runner-owned CLAUDE_CONFIG_DIR, the instructions as project memory, only the MCP loopback, built-in tools denied twice, ANTHROPIC_* removed; session/load when the platform's history matches, a recap otherwise; deltas batched and scrubbed

Where: `packages/runner/src/tranibor_runner/serve_turn.py`.

The test that fails without it: `packages/runner/tests/test_serve_turn.py`.

### S89-39 · feat(outpost): the daemon hands a conversation_turn offer to serve-turn and stops it on cancel

Phase A, wave 9, size M. Depends on: S89-38, S89-25.

Acceptance:

- The turn token travels in the environment, never argv; the offer stays in runs_running while the child lives; cancel sends SIGTERM; capacity is reported; an unknown kind is refused

Where: `packages/outpost/src/tranibor_outpost/daemon.py`.

The test that fails without it: `packages/outpost/tests/test_daemon_turns.py`.

### S89-40 · test(subscription): the canary covers a conversation turn end to end

Phase A, wave 10, size M. Depends on: S89-37, S89-39, S89-33.

Acceptance:

- A fake agent leaks the token in a chunk, an MCP argument, a tool title and stderr; after the turn the canary is absent from every body sent, table, journal event and log

Where: `tests/subscription/test_conversation_canary.py`.

The test that fails without it: `tests/subscription/test_conversation_canary.py`.

### S89-41 · feat(web): a runner-placed conversation says where it runs and why a turn failed

Phase A, wave 10, size S. Depends on: S89-37.

Acceptance:

- Runs on your runner, on your Claude subscription; no dollar figure; its own message for runner_offline, runner_lost, runner_unsupported, subscription_limited and subscription_unauthorized

Where: `apps/web/src/components/assistants/conversation-view.tsx`.

The test that fails without it: `apps/web/tests/assistants-conversation.test.tsx`.

### S89-42 · feat(relay): the SNI relay routes TLS without terminating it

Phase A, wave 2, size L. Depends on: S89-05, S89-08.

Acceptance:

- A bounded ClientHello parser routes <id>.<domain> to one install's control session and splices bytes; the relay holds no private key for the name; rate limits, suspension, random ids, pairing by device code, metadata-only logs

Where: `packages/sni-relay/src/tranibor_sni_relay/passthrough.py`.

The test that fails without it: `packages/sni-relay/tests/test_passthrough.py`.

packages/sni-relay, Apache-2.0.

### S89-43 · feat(relay,deploy,cli): the installation's relay agent, its own certificate, and tranibor local relay

Phase A, wave 8, size L. Depends on: S89-42, S89-27, S89-28.

Acceptance:

- local relay enable pairs the install and sets its public URL; the agent dials out and splices to the edge; the certificate comes by TLS-ALPN-01; /api/v1/internal and /outposts answer 404 on the relay listener

Where: `packages/sni-relay/src/tranibor_sni_relay/agent.py`, `packages/cli/src/tranibor_cli/local/relay.py`.

The test that fails without it: `tests/relay/test_relay_end_to_end.py`.

Proven with the Pebble test CA.

### S89-44 · ops(relay): a relay anyone can run, and the runbook of the hosted one

Phase A, wave 3, size M. Depends on: S89-42.

Acceptance:

- charts/tranibor-relay renders with no secret in values and a passthrough service; docs/relay.md says what the relay sees and keeps; the runbook covers abuse, suspension, key rotation, certificate limits and incidents

Where: `charts/tranibor-relay/Chart.yaml`, `docs/relay.md`.

The test that fails without it: `tests/charts/test_relay_chart.py`.

The hosted deployment lives in an operations repository, neither the core nor the enterprise edition.

### S89-45 · feat(api,web): Web Push from an installation to its person's browsers

Phase A, wave 8, size M. Depends on: S89-06, S89-28.

Acceptance:

- /me/push-subscriptions and the VAPID key route; keys generated per installation; a pending decision sends an RFC 8291 push straight to the push service, never through the relay; the payload holds kind, title, line and reference; a notification-only service worker and a manifest

Where: `apps/web/public/sw.js`, `apps/api/src/tranibor_api/routers/push_subscriptions.py`.

The test that fails without it: `apps/api/tests/test_push_subscriptions.py`.

Delivers S81-02 and S81-03 for every installation.

### S89-46 · feat(web): the console on a phone through the relay: pairing, passkey, inbox, approval

Phase A, wave 6, size M. Depends on: S89-13, S89-14.

Acceptance:

- On a 390x844 touch viewport: pair, create a passkey, see a pending decision, approve with a passkey step-up, see the item done; no horizontal overflow, 44 px targets

Where: `apps/web/src/app/pair/page.tsx`.

The test that fails without it: `apps/web/e2e/phone.spec.ts`.

### S89-47 · test(e2e): scenario 1 end to end through the relay, from a phone viewport

Phase A, wave 10, size M. Depends on: S89-43, S89-46, S89-32, S89-33.

Acceptance:

- Through the relay with the Pebble CA: a request created from a phone viewport, run by the docker daemon with a fake ACP agent on a canary subscription, its deliverable approved with a passkey, the canary absent everywhere on the platform side

Where: `tests/relay/test_scenario_one.py`.

The test that fails without it: `tests/relay/test_scenario_one.py`.

The single proof of scenario 1.

### S89-48 · feat(desktop): the Tauri app supervises the personal installation and its runner

Phase A, wave 9, size L. Depends on: S89-28, S89-29, S89-43.

Acceptance:

- Sidecars tranibor and tranibor-outpost; first launch runs doctor, init and up and opens the console signed in; a tray; a native window with bundled assets for Connect Claude; the console origins get no IPC
- The app registers the tranibor:// scheme, and only exactly tranibor://connect-claude opens the native Connect Claude window; any other URL or query is ignored, and never stored or logged

Where: `apps/desktop/src-tauri/src/main.rs`, `apps/desktop/src-tauri/capabilities/default.json`.

The test that fails without it: `apps/desktop/src-tauri/tests/supervisor.rs`.

apps/desktop. The deep link is the product owner's request of 2026-11-30.

### S89-49 · test(desktop): the desktop app end to end in CI

Phase A, wave 10, size M. Depends on: S89-48.

Acceptance:

- Linux with a real Docker: first launch to a signed-in console and a work item; Windows: the UI with a fake CLI; macOS: build and Rust tests, said in the status row

Where: `apps/desktop/e2e/first-launch.spec.ts`.

The test that fails without it: `apps/desktop/e2e/first-launch.spec.ts`.

### S89-50 · build(desktop): signed installers and auto-update

Phase A, wave 10, size M. Depends on: S89-48.

Acceptance:

- macOS notarized dmg, Windows Authenticode installer, Linux AppImage and deb; an updater manifest signed with its own key; a backup before a stack upgrade; no downgrade past a migrated schema

Where: `.github/workflows/release.yml`, `apps/desktop/src-tauri/tauri.conf.json`.

The test that fails without it: `apps/desktop/src-tauri/tests/updater.rs`.

Blocked by BLOCKERS S62-07 (certificates).

### S89-51 · feat(gates,isolation): a personal runner's facts are declared; native mode needs a named acceptance

Phase A, wave 7, size M. Depends on: S89-18, S89-25.

Acceptance:

- GateContext carries executed_at and measured_only treats an outpost run's facts as declared; native mode on a personal runner is accepted only through policy native: accepted, logged and journaled per run

Where: `packages/core/src/tranibor_core/gates/__init__.py`, `packages/outpost/src/tranibor_outpost/runhost_native.py`.

The test that fails without it: `packages/core/tests/test_gates_executed_at.py`.

The daemon's native run host comes with it.

### S89-52 · feat(runner,outpost): local actions, the folders a native run may write are named on the machine

Phase A, wave 8, size M. Depends on: S89-51.

Acceptance:

- runs.write_roots in the machine's policy reach Landlock on Linux and are recorded as not enforced on macOS; HOME itself is refused; docker mode needs declared mounts; the platform cannot widen them

Where: `packages/runner/src/tranibor_runner/confine.py`, `packages/outpost/src/tranibor_outpost/policy.py`.

The test that fails without it: `packages/runner/tests/test_local_write_roots.py`.

### S89-53 · feat(outpost): the runner keeps the machine awake while it holds a run

Phase A, wave 6, size S. Depends on: S89-25.

Acceptance:

- caffeinate on macOS, systemd-inhibit on Linux when available, none recorded otherwise; released when the last run ends

Where: `packages/outpost/src/tranibor_outpost/awake.py`.

The test that fails without it: `packages/outpost/tests/test_awake.py`.

### S89-54 · feat(web): My runner, and where a run executed

Phase A, wave 7, size M. Depends on: S89-15, S89-18, S89-19.

Acceptance:

- My runner lists instances, modes, providers announced (never a value), last seen and waiting runs; the run page shows executed_at and the credential; the administrators' page shows personal runners apart with no approve action
- My runner shows each instance as Claude connected or not connected, with the next step: the exact link tranibor://connect-claude, else the CLI command for the posture, else the docker command; the run page and the notice of a run stopped on subscription_login_required (S89-23) link to it; no page has a field for a token

Where: `apps/web/src/app/me/runners/page.tsx`.

The test that fails without it: `apps/web/tests/my-runners.test.tsx`.

Connect Claude's next step is the product owner's request of 2026-11-30.

### S89-55 · feat(api): a person is told when runs wait for their offline runner

Phase A, wave 5, size S. Depends on: S89-17.

Acceptance:

- One notice per runner per hour names the runs that wait and the time left before their queue timeout

Where: `apps/api/src/tranibor_api/services/outpost_runs.py`.

The test that fails without it: `apps/api/tests/test_offline_runner_notice.py`.

Carried by Web Push once S89-45 lands.

### S89-56 · chore(demo): retire the cluster-wide subscription secret and keep it out

Phase A, wave 3, size S. Depends on: S89-20.

Acceptance:

- The agent-creds secret and the copy of a local credentials file leave demo/; a test refuses CLAUDE_CODE_OAUTH_TOKEN, agent-creds and claudeAiOauth in charts, demo, compose files and examples

Where: `demo/README.md`, `demo/values-demo.yaml`.

The test that fails without it: `tests/dev/test_no_platform_held_subscription.py`.

The demo points to the personal runner.

**Phase B — scenario 2, events addressed to a person.**

### S89-57 · docs(adr): 0245, a member proves their chat accounts, and an event is addressed to one person

Phase B, wave 11, size S. Depends on: S89-00.

Acceptance:

- Indexed as proposed; amendment notes on ADR 0161, 0102, 0137, 0097 and 0077; a third party's event may only notify or propose

Where: `docs/adr/0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

Decisions stay in signed-in surfaces (ADR 0102 §2 and 0030 §5 kept).

### S89-58 · docs(adr): 0246, a person is told in person, by a link

Phase B, wave 11, size S. Depends on: S89-00.

Acceptance:

- Indexed as proposed; amendment note on ADR 0153's limits

Where: `docs/adr/0246-a-person-is-told-in-person-by-a-link.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

### S89-59 · fix(api): background task runs are started by subscriber:<email>, not by the person

Phase B, wave 11, size M. Depends on: S89-57.

Acceptance:

- Schedule, poll and event task runs carry subscriber:<email> and act for the person only under a valid ADR 0137 delegation; run_now keeps person:<email>

Where: `apps/api/src/tranibor_api/services/initiator.py`, `apps/api/src/tranibor_api/services/assistant_tasks.py`.

The test that fails without it: `apps/api/tests/test_knowledge_on_behalf.py`.

Flips the assertion at apps/api/tests/test_assistant_tasks.py:89; a release note.

### S89-60 · feat(api): a member proves their Slack account by signing in with Slack

Phase B, wave 12, size L. Depends on: S89-57.

Acceptance:

- A chat_account connector of type slack-oidc enables the link; the team must be allowed; a chat account is never declared by an administrator; no token is kept

Where: `packages/adapters/src/tranibor_adapters/chat_accounts.py`.

The test that fails without it: `apps/api/tests/test_chat_linked_accounts.py`.

Extends services/linked_accounts.py.

### S89-61 · feat(api): Entra and Notion accounts are linked the same way

Phase B, wave 13, size M. Depends on: S89-60.

Acceptance:

- Entra by OIDC and PKCE keyed by oid within its tenant; Notion by OAuth with owner=user, the token dropped

Where: `packages/adapters/src/tranibor_adapters/chat_accounts.py`.

The test that fails without it: `apps/api/tests/test_chat_linked_accounts.py`.

### S89-62 · contract(schemas): ChatEvent v1; feat(adapters): Slack deliveries verified and normalised

Phase B, wave 12, size M. Depends on: S89-57.

Acceptance:

- contract-change: chat-event.schema.json; Slack v0 signing with a 300-second window, url_verification, mentions, direct messages and a shortcut normalised; the model carries no token

Where: `packages/contracts/schemas/chat-event.schema.json`, `packages/adapters/src/tranibor_adapters/chat/slack.py`.

The test that fails without it: `packages/adapters/tests/test_chat_slack.py`.

### S89-63 · feat(adapters): Teams activities and Notion webhooks verified and normalised

Phase B, wave 13, size M. Depends on: S89-62.

Acceptance:

- The Bot Framework token ported from the desk plugin; the Notion signature under its verification token

Where: `packages/adapters/src/tranibor_adapters/chat/teams.py`, `packages/adapters/src/tranibor_adapters/chat/notion.py`.

The test that fails without it: `packages/adapters/tests/test_chat_teams.py`.

### S89-64 · feat(api): the chat door addresses each event to one member through a proven account

Phase B, wave 13, size L. Depends on: S89-60, S89-62.

Acceptance:

- POST /webhooks/chat/{org}/{connector} verifies, answers within three seconds, deduplicates, resolves addressees through verified links only and journals outcomes, never the text

Where: `apps/api/src/tranibor_api/routers/chat_events.py`, `apps/api/src/tranibor_api/services/chat_intake.py`.

The test that fails without it: `apps/api/tests/test_chat_door.py`.

### S89-65 · feat(api): Slack Socket Mode feeds the same door without a public URL

Phase B, wave 14, size M. Depends on: S89-64.

Acceptance:

- An envelope is acknowledged before processing and routed once across replicas and reconnects; off starts no loop

Where: `packages/adapters/src/tranibor_adapters/chat/slack_socket.py`.

The test that fails without it: `apps/api/tests/test_slack_socket_mode.py`.

The default for a personal installation.

### S89-66 · feat(api): a person's event rules decide what an event addressed to them does

Phase B, wave 14, size L. Depends on: S89-64, S89-59.

Acceptance:

- notify, propose, task or start, written only in a person session; an event written by someone else may only notify or propose (422 at write); an hourly cap per rule

Where: `apps/api/src/tranibor_api/services/event_rules.py`.

The test that fails without it: `apps/api/tests/test_event_rules.py`.

### S89-67 · feat(api): an event proposal waits in my pending list and only my session confirms it

Phase B, wave 15, size M. Depends on: S89-66.

Acceptance:

- Listed in /me/pending; confirmed only through a person session, re-checking the project right; filed as person:<email>; a token gets 403; expired after seven days

Where: `apps/api/src/tranibor_api/services/event_proposals.py`.

The test that fails without it: `apps/api/tests/test_event_proposals.py`.

### S89-68 · feat(api,orchestrator): the person a step is addressed to is told in person

Phase B, wave 13, size L. Depends on: S89-60, S89-58.

Acceptance:

- A personal notice outbox keyed by person, kind and reference; Slack direct message, e-mail and Web Push in the person's order; never fails the act; a marked item is withheld

Where: `apps/api/src/tranibor_api/services/personal_notices.py`.

The test that fails without it: `apps/orchestrator/tests/test_human_request_notices.py`.

### S89-69 · fix(adapters): a Slack notice carries links, not decision buttons that never post back

Phase B, wave 11, size S. Depends on: S89-57.

Acceptance:

- No Slack message carries a button other than the open link; the S3-07 row is corrected to what is proven

Where: `packages/adapters/src/tranibor_adapters/notify/slack.py`.

The test that fails without it: `packages/adapters/tests/test_slack_notifier.py`.

### S89-70 · feat(api): inbound webhooks reach a personal installation through its relay hostname

Phase B, wave 14, size S. Depends on: S89-64, S89-43.

Acceptance:

- Webhook paths are public on the relay listener and internal routes stay 404; a readiness item checks reachability; a signed delivery through the relay is verified at the install

Where: `apps/api/src/tranibor_api/services/readiness.py`.

The test that fails without it: `tests/relay/test_webhook_through_relay.py`.

### S89-71 · feat(web): my chat accounts, event rules, proposals and notice channels

Phase B, wave 16, size M. Depends on: S89-60, S89-66, S89-67, S89-68.

Acceptance:

- A person links accounts, writes rules (task and start hidden for events from anyone), confirms or refuses proposals and orders notice channels; every new /me route has a client

Where: `apps/web/src/app/me/event-rules/page.tsx`.

The test that fails without it: `tests/web/test_api_routes_have_a_client.py`.

### S89-72 · docs(procedures): set up Slack, the Teams bot and the Notion webhook

Phase B, wave 16, size S. Depends on: S89-64, S89-65, S89-70.

Acceptance:

- Each chat connector type has its procedure and page, including what a personal installation needs

Where: `packages/core/src/tranibor_core/procedures`.

The test that fails without it: make procedures-check.

**Phase C — scenario 3, a person responsible for a request.**

### S89-73 · docs(adr): 0247, a work item has a responsible person

Phase C, wave 17, size S. Depends on: S89-00.

Acceptance:

- Indexed as proposed; amendment notes on ADR 0153 §1/§5 and 0196 §1-2; ADR 0077 §2 kept

Where: `docs/adr/0247-a-work-item-has-a-responsible-person.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

### S89-74 · docs(adr): 0248, a responsible person's step runs at their runner, under their rights

Phase C, wave 17, size S. Depends on: S89-01, S89-02.

Acceptance:

- Indexed as proposed; amendment notes on ADR 0097 §1, 0107 §3 and 0077 §3; lifts ADR 0147's refused personal device for an accepted responsible person only; a legal reading recorded before subscriptions serve a shared project

Where: `docs/adr/0248-a-responsible-person-s-step-runs-at-their-runner.md`.

The test that fails without it: `tests/docs/test_adr_index.py`.

ADR 0061 §3 kept.

### S89-75 · contract(openapi): a work item has a responsible person, with a history

Phase C, wave 18, size M. Depends on: S89-73.

Acceptance:

- contract-change: WorkItem.responsible (offered or accepted), its history, audit and event; a page reads them in one query; initiated_by untouched

Where: `apps/api/src/tranibor_api/db/models/work_items.py`, `packages/contracts/openapi.yaml`.

The test that fails without it: `apps/api/tests/test_work_item_responsible.py`.

### S89-76 · feat(api): take charge, hand over, accept, refuse and release a work item

Phase C, wave 19, size L. Depends on: S89-75.

Acceptance:

- accepted only from a person session; taking a held item needs the holder's hand-over or a project owner; removing a member releases what they held; every gesture audited

Where: `apps/api/src/tranibor_api/services/responsibility.py`.

The test that fails without it: `apps/api/tests/test_work_item_responsibility.py`.

### S89-77 · feat(api): each door sets the responsible person at birth

Phase C, wave 20, size M. Depends on: S89-76, S89-67.

Acceptance:

- The console's me or a member's e-mail; a confirmed launch or event proposal makes the confirming person accepted; a trigger's pointer offers; an unknown person is refused

Where: `apps/api/src/tranibor_api/services/tickets.py`.

The test that fails without it: `apps/api/tests/test_work_item_responsible_at_birth.py`.

### S89-78 · feat(adapters,api): a forge assignee with a proven link is offered the work item

Phase C, wave 19, size M. Depends on: S89-75.

Acceptance:

- GitHub, GitLab and Forgejo assignees with a link are offered, never accepted; a tracker change after an acceptance is journaled, not applied

Where: `packages/core/src/tranibor_core/domain.py`.

The test that fails without it: `apps/api/tests/test_tracker_assignee_responsible.py`.

Jira and Azure Boards wait for linked providers.

### S89-79 · contract(schemas): a human step and an exclusion may name the work item's responsible person

Phase C, wave 19, size M. Depends on: S89-75.

Acceptance:

- contract-change: user and excluded accept {{ work_item.responsible }}, resolved when a request is answered or listed; a hand-over re-addresses waiting steps

Where: `packages/contracts/schemas/workflow.schema.json`.

The test that fails without it: `apps/api/tests/test_human_actor_responsible.py`.

### S89-80 · feat(api,web,cli): my work, on the board, the item page and in the terminal

Phase C, wave 20, size M. Depends on: S89-76.

Acceptance:

- responsible filter, GET /me/work-items, the board's Mine view, the item page's gestures and the CLI's items mine, claim, accept and release

Where: `apps/api/src/tranibor_api/routers/my_work.py`.

The test that fails without it: `apps/api/tests/test_my_work.py`.

### S89-81 · feat(api,orchestrator): the accepted responsible person is the run's work owner and on-behalf subject

Phase C, wave 20, size M. Depends on: S89-76, S89-18.

Acceptance:

- For an accepted responsible person, work_owner and on_behalf_of name them and restricted bases are judged with their rights; a hand-over refuses the previous subject's reads

Where: `apps/api/src/tranibor_api/knowledge/on_behalf.py`.

The test that fails without it: `apps/api/tests/test_knowledge_on_behalf.py`.

### S89-82 · feat(orchestrator): a shared project's step runs at its responsible person's runner

Phase C, wave 21, size L. Depends on: S89-81, S89-51, S89-74.

Acceptance:

- The project's policy opts in; a run waits for the runner and its person is told, falls back to the platform only when the project chose it, and is never offered to another member's runner; a subscription in a shared project needs a separate organisation switch, off by default

Where: `apps/orchestrator/src/tranibor_orchestrator/activities/placement.py`.

The test that fails without it: `apps/orchestrator/tests/test_placement_owner.py`.

The legal reading of ADR 0248 comes before the switch is offered.

### S89-83 · feat(api): a hand-over cancels what runs for the previous holder

Phase C, wave 22, size S. Depends on: S89-82.

Acceptance:

- On hand-over or release the previous holder's runs are cancelled through the cancel lane, claimed ones included, and a late result is refused

Where: `apps/api/src/tranibor_api/services/responsibility.py`.

The test that fails without it: `apps/api/tests/test_work_item_responsibility.py`.

### S89-84 · feat(api): who ran a step on their own machine does not approve what it proposed

Phase C, wave 20, size S. Depends on: S89-18, S89-11, S89-74.

Acceptance:

- Outside the personal posture, the owner of the runner that executed a run cannot approve the governed actions it proposed

Where: `apps/api/src/tranibor_api/services/actions.py`.

The test that fails without it: `apps/api/tests/test_actions_personal_runner_sod.py`.

The sole member of a personal installation keeps S89-11's rule.

### S89-85 · feat(auth): a person enrols their runner with the device flow

Phase C, wave 18, size M. Depends on: S89-15, S89-74.

Acceptance:

- client_kind runner; the fingerprint shown and approved under fresh authentication; a single-use session usable only on the enrolment routes

Where: `apps/api/src/tranibor_api/routers/device_sign_in.py`, `packages/outpost/src/tranibor_outpost/personal.py`.

The test that fails without it: `apps/api/tests/test_device_runner_enrolment.py`.

For a hosted deployment; the personal installation enrols with an owner ticket.

### S89-86 · feat(chart): personal runners on a hosted deployment

Phase C, wave 19, size M. Depends on: S89-16, S89-85.

Acceptance:

- Runs enabled only with a run door hostname; the door gets the run-token key only then; prod and staging presets leave them off

Where: `charts/tranibor/values.yaml`.

The test that fails without it: the chart render tests under charts/tranibor/tests.

Proving the run door on a real ingress stays S65-02's job.

### S89-87 · feat(api): a project trigger may take a verified chat event and offer the item to the linked member

Phase C, wave 21, size M. Depends on: S89-64, S89-77.

Acceptance:

- A trigger bound to a chat connector opens a work item in the internal tracker and offers it to the member the proven account names; they act for nobody until they accept

Where: `apps/api/src/tranibor_api/services/triggers.py`.

The test that fails without it: `apps/api/tests/test_triggers_from_chat.py`.

### S89-88 · feat(desktop): the app enrols a runner on a hosted deployment and connects Claude, without a local stack

Phase C, wave 20, size M. Depends on: S89-48, S89-85, S89-86.

Acceptance:

- The desktop app's runner-only mode for a hosted deployment, with no tranibor local, compose or stack: the person gives the platform's https URL and organisation, and an http URL is refused except on the loopback
- The app runs its sidecar tranibor-outpost personal enrol --url --org --json (the device flow), shows the user code, the verification URI and the fingerprint natively, and opens /device in the system browser, where the person signs in afresh and compares the fingerprint
- Once enrolled it writes the daemon's policy (control plane and door keys from the enrolment's answer only, docker mode), starts tranibor-outpost run supervised, and shows Claude connected or not from tranibor-outpost doctor --json
- Connect Claude and the tranibor://connect-claude deep link (from the hosted console's My runner, S89-54) spawn tranibor-outpost personal login claude and write the setup token to its standard input only; the token is never typed in a page the platform serves
- contract-change: the machine-readable output of personal enrol --json, an addition with a closed schema
- Windows has no native runner (ADR 0262 §10): the mode is refused there or uses the outpost image, and the status row says which
- Invariants: enrolment by the owner only (device flow, fresh authentication, fingerprint compared by the person); no console IPC, since this mode opens no console WebView; no subscription credential on the platform side; the app runs no agent

Where: `apps/desktop/src-tauri/src/runner_only.rs`, `packages/outpost/src/tranibor_outpost/cli.py`, `packages/contracts/schemas/outpost-personal-enrol.schema.json`.

The test that fails without it: `apps/desktop/src-tauri/tests/runner_only.rs` (a fake outpost sidecar records argv, environment and standard input: no tranibor sidecar and no docker or compose argv; an http URL refused except on the loopback; the policy pins the keys of the enrol output; a canary token on standard input only, absent from the log, the settings and the data directory).

Scenario 3, decided by the product owner on 2026-11-30: a person of an organisation, the runner on their laptop. S89-86 is what lets that runner receive runs. Its row cannot claim a run executed on a hosted deployment, nor signed builds (S89-50).

### S89-89 · feat(adapters,orchestrator,charts): a hosted deployment's runs reach their work owner's runner

Phase C, wave 20, size M. Depends on: S89-17, S89-18, S89-86.

Acceptance:

- On a deployment that serves personal runners (TRANIBOR_PERSONAL_RUNNERS written true) the workers put the outpost executor beside the platform's: a run placed on its work owner's runner is offered there, minted no token and no gateway key, and never started on the platform; every other run starts on the platform's executor as before
- Only the run's recorded placement sends it to a runner (StageJobSpec.placed_on_a_runner); what follows the start reaches the executor that took the run
- A run or a conversation turn placed on a runner calls back at TRANIBOR_RUNNER_API_URL, a run door; every other run keeps the cluster's own address, which is never written in an offer
- The chart renders TRANIBOR_RUNNER_API_URL from the first run door and no longer asks for global.internalApiUrl to be a run door
- Off, nothing changes: a run a policy places on a runner is still refused at its start (subscription_needs_personal_runner)
- Invariants: never downgraded to the platform, never another person's runner, no subscription credential on the platform side, no contract change

Where: `packages/adapters/src/tranibor_adapters/executor/placed.py`, `packages/adapters/src/tranibor_adapters/registry.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/{placement,stage}.py`, `apps/api/src/tranibor_api/services/runner_turns.py`, `charts/tranibor/templates/_helpers.tpl`.

The test that fails without it: `apps/orchestrator/tests/test_hosted_personal_runner.py` (the real offers port beside a fake platform executor: a run placed on Ada's runner is offered to it at the run door and starts nothing on the platform, a run placed on the platform starts there and is offered to nobody), `packages/adapters/tests/test_placed_run_executor.py`, `tests/charts/test_personal_runners_chart.py`.

Found on 2026-12-13 on a hosted deployment whose owner asked where to give their Claude sign-in: S89-85, S89-86 and S89-88 let a person enrol a machine there, and no run could reach it. Its row cannot claim a run executed on a real laptop against a real hosted deployment.

### S89-90 · feat(web): the console links to My runner where personal runners are served

Phase C, wave 20, size S. Depends on: S89-54, S89-86.

Acceptance:

- The account menu, under the person's name in the header and at the bottom of the sidebar, links to My runner (/me/runners) with the page's own name, after the person's access tokens
- The link is shown only where the deployment serves personal runners, which GET /me/runners alone says (a list, or 404): it is asked when the menu opens, a 404 is not asked again on its own, and a 404 or any other error shows no link and no message
- Opened where the route answers 404, My runner says in one sentence that personal runners are not turned on for this deployment and who turns them on, not a failed read; any other failure stays a failed read with its retry
- No API or contract change: the console reads the existing route only

Where: `apps/web/src/components/account/account-menu.tsx`, `apps/web/src/lib/my-runners-query.ts`, `apps/web/src/components/runners/my-runners.tsx`.

The test that fails without it: `apps/web/tests/account-menu.test.tsx` (the link on a list, no link on a 404 or on another error), `apps/web/tests/my-runners.test.tsx` (the sentence on a 404).

S89-54's row named the gap: My runner was reached by typing its address or from a run stopped on subscription_login_required. Its row cannot claim a link in the navigation's sections, nor that the console knows of the setting before the menu is opened.

### S89-91 · contract(api), feat(api,web): a person lends their own subscription to the platform's executors from their account

Phase C, wave 20, size M. Depends on: S89-89.

Acceptance:

- Off unless the operator turns it on (TRANIBOR_LENT_SUBSCRIPTIONS, off by default in every posture): nothing can be lent (404), the account page shows no card and no index entry, but a person whose token was sealed while it was on still sees it and withdraws it, token_for answers nothing and lent_providers is empty
- On, a person pastes what `claude setup-token` printed in My account, My subscription: PUT /me/lent-subscriptions/{provider}?org= takes a person's session authenticated less than 15 minutes ago, never an API token or a machine account, for an organisation the caller is a member of and a provider whose token can be lent (anthropic), 404 otherwise
- Only a whole token of that provider is taken: a refresh token, a provider API key, a credentials file, another provider's token, a token with a space or a line end around it, an empty or an over-long value are a 422 that never repeats what was sent
- The token is sealed in org_secrets under user/<user id>/subscription/<provider> by put_lent_subscription, 409 without a secrets key; put still refuses every subscription shape under every name, in both stores
- No route, log or audit entry holds the value: the answers say lent and updated_at, the audit names the provider and the version
- A person lists, replaces and withdraws their own only: a teammate's is never listed nor withdrawn; DELETE removes the row at once, a second one is a 404
- The account page's card is there only where the route answered a list (a 404 is not asked again), one row per organisation of the person; the box is a password box emptied once the token left; withdrawing asks for a confirmation
- Contract: listMyLentSubscriptions, lendMySubscription, withdrawMySubscription, with their schemas, in this PR with the routes and the console's client; no CONTRACT_ONLY and no NO_CLIENT_YET entry
- Invariants: never returned, never someone else's, never a sign-in of the platform's own, the vendor never called; every other door of ADR 0264 still refuses the shape

Where: `packages/contracts/openapi.yaml`, `apps/api/src/tranibor_api/routers/lent_subscriptions.py`, `apps/api/src/tranibor_api/schemas/lent_subscriptions.py`, `apps/api/src/tranibor_api/services/lent_subscriptions.py`, `apps/api/src/tranibor_api/secret_store.py`, `packages/core/src/tranibor_core/subscription_credentials.py`, `apps/web/src/components/accounts/my-lent-subscription.tsx`, `apps/web/src/lib/lent-subscriptions-query.ts`, `apps/web/src/app/account/page.tsx`.

The test that fails without it: `apps/api/tests/test_lent_subscriptions.py` (the switch, the person's session and its freshness, the token's shape, the organisation and the provider, the sealed row and its name, the audit, another member, both stores' `put`, the two readers), `packages/core/tests/test_subscription_credentials.py` (`is_lent_token`), `apps/web/tests/my-lent-subscription.test.tsx` and `apps/web/tests/account-page.test.tsx` (the card on a list, nothing on a 404 and no second request, the emptied box, the confirmation).

ADR 0297, the product owner's decision of 2026-12-13: the account's side only. Its row cannot claim that a run uses a lent token (S89-92: placement, the start, the executors, the runner off an outpost, the chart's value), nor anything seen in a real browser, nor that the vendor's terms allow it: they are read, not proven.

### S89-92 · feat(core,orchestrator,adapters,runner,charts): a run on a lent subscription starts on the platform's executor

Phase C, wave 20, size L. Depends on: S89-91.

Acceptance:

- On a deployment that serves lent subscriptions (TRANIBOR_LENT_SUBSCRIPTIONS, chart value global.lentSubscriptions.enabled, off by default and in the staging and prod presets), a run that stays on the platform is placed `platform`, `subscription` when sandbox.personal_runner.credential lists `subscription` before `gateway` (or alone) and its work owner lent a token for the step's provider; the gateway listed first, or alone, keeps it on the gateway
- The token is the run's work owner's and nobody else's: what the initiator or a teammate lent is never read; no work owner, project_subscriptions off in a project that is not a personal space, a step no vendor's CLI carries, sandbox.llm_security_analyzer or a denied provider host keep the run off it, the runtime class does not; `required` is unchanged
- Where the deployment does not serve it, placement reads and says nothing of a lent subscription: every run is placed and every refusal worded as before
- start_run opens the token inside the activity, for the specification handed to the executor only (StageJobSpec.subscription_token, in no dump and no print of it), mints no gateway key, and sets TRANIBOR_RUN_PLACE=platform, TRANIBOR_RUN_CREDENTIAL and TRANIBOR_RUN_PROVIDER; a token withdrawn, or a switch turned off, since the placement refuses the start (lent_subscription_withdrawn, lent_subscriptions_off), not retried and never on the gateway
- agent_sandbox, k8s_job, tekton, aca and local_docker write the token where they write the run token (the run's Secret, a job secret, docker's own environment) and name the vendor's variable for that run's runner alone; a run without one names no such variable
- The runner takes a subscription at an outpost or at `platform`, exactly, and nowhere else; a lent token its vendor refuses ends the run subscription_login_required with a summary and a question that say to lend it again from the account
- A lent run calls back at the cluster's own address, and is never offered to a person's runner
- Invariants: no contract change, never someone else's token, never in a payload, a row, a log or a pod specification, never moved to the organisation's gateway

Where: `packages/core/src/tranibor_core/{placement,domain,subscription_stop,exit_codes}.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/{placement,execution,stage}.py`, `packages/adapters/src/tranibor_adapters/executor/{tekton,agent_sandbox,local_docker,aca}.py`, `packages/runner/src/tranibor_runner/{subscription,runner,config}.py`, `charts/tranibor/templates/_helpers.tpl`, `charts/tranibor/values.yaml`.

The test that fails without it: `packages/core/tests/test_placement_lent.py` (the decision: the order of `credential`, nothing lent, nobody's run, a shared project, each step no subscription carries, `required`, a deployment that serves none; the start's two refusals; the token out of the specification's dump and print; the question that says to lend it again), `apps/orchestrator/tests/test_lent_subscription_runs.py` (prepare and start against the suite's fakes and the real secret store seam: Ada's token and never Bob's, no gateway key, the three variables, no token in the payload or the row, withdrawn or switched off since the placement, never offered to a runner, the cluster's address beside the outpost's executor), `packages/adapters/tests/test_lent_subscription_executors.py` (each of the five executors), `packages/runner/tests/test_subscription_run.py` and `test_claude_subscription.py` (the place `platform`, seven refused places, the sign-out's words), `tests/charts/test_lent_subscriptions_chart.py` (the switch, off in the presets, nothing else rendered).

ADR 0297, the product owner's decision of 2026-12-13: the run's side, after S89-91's account side. Its row cannot claim a run on a real cluster, the vendor's real CLI accepting a real token, the cluster's egress to the provider, nor that the vendor's terms allow it: they are read, not proven. In a project that is not a personal space the organisation's switch project_subscriptions is still needed, and nothing writes it yet (ADR 0248 §7).

### S89-93 · contract(api), feat(core,api,orchestrator,web): a person chooses where their AI account serves

Phase C, wave 20, size L. Depends on: S89-92.

Acceptance:

- The account page's section is My AI accounts: for the subscription a person lent it shows since when it is connected, where it serves (personal, projects named, all), what follows when it stops answering (ask, organisation) and its last stop; the choice is made with the paste or changed later without the token (PATCH /me/lent-subscriptions/{provider}?org=, a person's session, no fresh authentication, 404 when none is lent or the deployment serves none)
- An account whose person chose nothing, one lent before this story included, serves their personal space only; a choice of projects names at least one the person can read
- A run that stays on the platform is placed platform, subscription when its work owner chose their account for that project, whatever the order of sandbox.personal_runner.credential; never on the initiator's or a teammate's account; not chosen for the project, it goes to the gateway and says lent_not_for_this_project
- project_subscriptions is written by PATCH /orgs/{org}, by an organisation administrator (403 otherwise), audited, off by default: unmasked_projects, every_project or null; a stored true reads as unmasked_projects, any other value as off; the administration page has its card
- sandbox.llm_security_analyzer yields to the person in their own space and to every_project in a project, and never where the organisation's policy ceiling requires it; at a person's runner the rule is unchanged
- A run stopped by subscription_limit or subscription_login_required is followed by one on the gateway, its attempt given back, where its person chose organisation, and asks its person otherwise; the account then rests one hour after a limit, until it is lent again after a refusal (lent_at_rest)
- The row of lent_accounts is read and written by its owner alone (forced row-level security) and goes with the withdrawal
- ADR 0303 records the legal reading ADR 0248 §7 owed, with what stays unsettled in it
- Invariants: the token is returned by no route and is in no payload, row or log; nobody else's run; a history recorded before this story replays

Where: `packages/core/src/tranibor_core/{lent_choice,project_subscriptions_switch,placement,policy_ceiling}.py`, `packages/core/src/tranibor_core/dsl/engine.py`, `packages/contracts/openapi.yaml`, `apps/api/src/tranibor_api/{routers,schemas,services}/lent_subscriptions.py`, `apps/api/src/tranibor_api/routers/projects.py`, `apps/api/src/tranibor_api/db/models/lent_accounts.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/{placement,outcome}.py`, `apps/orchestrator/src/tranibor_orchestrator/workflows/interpreter_parts/stages.py`, `apps/web/src/components/accounts/{my-lent-subscription,ai-account-choice}.tsx`, `apps/web/src/components/admin/personal-ai-accounts.tsx`.

The test that fails without it: `packages/core/tests/test_placement_lent.py` and `test_project_subscriptions_switch.py` (the decision), `apps/api/tests/test_lent_subscriptions.py` (the routes and the switch), `apps/api/tests/test_rls_postgres.py` (the row), `apps/orchestrator/tests/test_lent_subscription_runs.py` (prepare, the stop, the hand-over through a real interpreter), `tests/replay/histories/wi-subscription-hands-over-S89-93.json`, `apps/web/tests/my-lent-subscription.test.tsx` and `org-personal-ai-accounts.test.tsx`.

ADR 0303, the product owner's decision of 2026-12-15. Its row cannot claim a run on a real cluster with a real token, nor that the vendor's terms allow it: they are read, not proven. A person's own API keys and other vendors' subscriptions are later stories.

### S89-94 · contract(api), feat(core,runner,api,orchestrator,web): a subscription run's tokens are counted, and its person sees and keeps a part of their plan

Phase C, wave 20, size L. Depends on: S89-93.

Acceptance:

- A run on a person's own subscription, on the platform or at their runner, journals the tokens of each turn by model (model.usage) and each usage window of the plan the vendor named (subscription.usage), numbers only; a gateway run's session asks for nothing; a conversation taken up again counts the run's own turns only; a turn that failed counts
- The run, its one subscription ledger line and the work item's totals hold those tokens, once; cost 0, priced_by none, no USD cap counts them; unmeasured only when the CLI counted none
- The plan's windows are kept on the account as soon as they are journaled, for a run on the platform, on the token the run started with, of its work owner's; forgotten when the token is replaced or withdrawn; a window past its reset is empty, one said to be reset more than eight days ahead is not kept
- reserve_percent (0 to 90, 0 by default, a whole number) is the person's, with the paste or by PATCH: once a window is as full as 100 less it, their next run is placed on the gateway and says lent_reserved with no figure of the plan, or is refused where the policy lists no gateway; a running run goes on
- After a limit the account rests until the full window is reset, an hour when no full window is known
- My AI accounts shows a bar per window with its reset, when it was said, the caller's runs and tokens over seven days, until when the reserve holds, and that the plan's type is not given to this kind of token; nothing known is said, never shown as empty
- Invariants: the token in no line; the vendor never called by the platform; nothing of one person's plan shown to anyone else, the run's stored journal included, nor written by another's run; what a CLI or a run writes that is not a bounded number is dropped

Where: `packages/core/src/tranibor_core/{subscription_usage,lent_choice,placement}.py`, `packages/runner/src/tranibor_runner/{subscription_meter,runner}.py`, `packages/runner/src/tranibor_runner/acp/client.py`, `packages/runner/src/tranibor_runner/backends/claude_code.py`, `packages/contracts/openapi.yaml`, `apps/api/src/tranibor_api/{routers,schemas,services}/lent_subscriptions.py`, `apps/api/src/tranibor_api/routers/internal.py`, `apps/api/src/tranibor_api/db/models/lent_accounts.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/outcome.py`, `apps/web/src/components/accounts/{ai-account-usage,ai-account-choice,my-lent-subscription}.tsx`.

The test that fails without it: `packages/core/tests/test_subscription_usage.py` and `test_placement_lent.py`, `packages/runner/tests/test_subscription_usage_journal.py`, `apps/api/tests/test_lent_subscription_usage.py` and `test_lent_subscriptions.py`, `apps/orchestrator/tests/test_subscription_spend.py` and `test_lent_subscription_runs.py`, `apps/web/tests/my-lent-subscription.test.tsx`, `apps/web/e2e/my-ai-accounts.spec.ts`.

ADR 0304, the product owner's request of 2026-12-15. Its row cannot claim a run on a real cluster with a real token; the CLI's messages were seen once on a real answer, the window field is one the vendor calls internal. Conversation turns at a person's runner still book no token.

### S89-95 · feat(orchestrator,core): a step that names no backend runs on the CLI its work owner's subscription needs

Phase C, wave 20, size M. Depends on: S89-93.

Acceptance:

- Neither the step nor its agent names a backend, the project's default is no vendor's CLI: the run is on claude-code when placement puts it there on its work owner's own subscription
- A backend the step or its agent names is kept; a CLI the project does not allow or the platform disabled is not used
- Kept off that CLI, the run's placement.decided line says what kept it off; a person who lent nothing is told nothing
- The Platform page says where a project chooses its backend

Where: `apps/orchestrator/src/tranibor_orchestrator/activities/stage_placement.py`, `packages/core/src/tranibor_core/placement.py`, `apps/web/src/lib/i18n/messages/{admin,project}.{en,fr}.ts`.

The test that fails without it: `apps/orchestrator/tests/test_lent_subscription_cli.py`.

ADR 0305.

### S89-96 · contract(api), feat(core,runner,api,orchestrator,web): a person checks that the AI account they lent answers

Phase C, wave 20, size M. Depends on: S89-94.

Acceptance:

- POST /me/lent-subscriptions/{provider}/check, in a person's session, starts one check of the caller's own account (202, check.state running); asked again while one runs it starts nothing; 404 when none is lent or the deployment does not serve it, 403 for an API token
- The check is one fixed prompt to the vendor's pinned CLI in a runner of the platform, on its smallest model, with no tool, behind the pod's egress proxy; a warm sandbox given a check makes it and runs no stage
- Its pod's token opens its network (the vendor's hosts, less what is denied), the proxy's report and POST /internal/account-checks/{id}, and no route of a run; an answer counts once, while the check is the account's
- ok clears the account's last stop, signed_out and limited are written as a run's stop, failed changes nothing but the check; the plan's windows are kept as a run's; a check with no answer after six minutes has failed
- My AI accounts has Check, says what it costs, waits for the end and says how it ended; a token just connected is checked once; nothing else asks; the page says that Ask does not use the account
- Invariants: the token in no payload, row, log, answer or dump; the platform never calls the vendor itself; what the model said is kept nowhere; AccountCheck has a replayed history

Where: `packages/core/src/tranibor_core/account_check.py`, `apps/api/src/tranibor_api/services/lent_checks.py`, `apps/api/src/tranibor_api/{routers,schemas,services}/lent_subscriptions.py`, `apps/api/src/tranibor_api/routers/internal.py`, `apps/orchestrator/src/tranibor_orchestrator/{activities,workflows}/account_check.py`, `packages/runner/src/tranibor_runner/{check_subscription,cli}.py`, `packages/contracts/openapi.yaml`, `apps/web/src/components/accounts/{ai-account-check,my-lent-subscription}.tsx`.

The test that fails without it: `packages/core/tests/test_account_check.py`, `apps/api/tests/test_lent_account_checks.py`, `apps/orchestrator/tests/test_account_check.py`, `packages/runner/tests/test_check_subscription.py`, `apps/web/tests/my-lent-subscription.test.tsx`, `apps/web/e2e/my-ai-accounts.spec.ts`.

ADR 0306, the product owner's request of 2026-12-16. Ask on the person's own account is a later story.

### S89-97 · contract(api), feat(core,runner,api,orchestrator,web): Ask answers a person on the AI account they lent

Phase C, wave 20, size L. Depends on: S89-96.

Acceptance:

- LentSubscriptionChoice.ask, false by default, is the person's, with the paste or by PATCH; a turn of their own discussion is then answered by the vendor's pinned CLI in a runner of the platform, in their own space, and in a project where the organisation's switch and serves let the account serve
- Each turn decides for itself: another vendor's model, an image, an account at rest or at its reserve, a denied vendor host, a hosted agent or a JSON answer, content.pii block: the gateway answers as before, and nothing is kept on the conversation
- What the CLI is handed (instructions, history, message, memory, each tool's answer) is masked by the platform with the gateway's detectors where the project's policy masks; the instructions are the ones the gateway's loop sends
- The tools' schemas are loaded on demand, built-in tools are off, and each call is shown in the thread as the platform loop's is
- The turn books its tokens on a subscription line at cost 0, the plan's windows go on the account, the answer's details say whose account answered and the account's page counts the answers
- lent_account_limited, lent_account_signed_out and lent_account_failed each have a message in both languages; with on_stop organisation the gateway answers the same message when nothing of the turn was shown and no tool was called, never otherwise
- Invariants: the token in no payload, row, log, answer or dump; another person's discussion never uses the account; a pod keeps nothing between two turns; LentTurn has a replayed history

Where: `packages/core/src/tranibor_core/{lent_turn,lent_choice,text_guard}.py`, `apps/api/src/tranibor_api/services/{lent_turns,runner_turns,conversations,lent_subscriptions}.py`, `apps/api/src/tranibor_api/routers/{agent_session_pods,internal}.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/lent_account.py`, `apps/orchestrator/src/tranibor_orchestrator/workflows/lent_turn.py`, `packages/runner/src/tranibor_runner/{serve_turn,vendor_tunnel,cli}.py`, `packages/contracts/openapi.yaml`, `apps/web/src/components/accounts/ai-account-choice.tsx`, `apps/web/src/components/ask/answer-details.tsx`.

The test that fails without it: `packages/core/tests/test_text_guard.py`, `apps/api/tests/test_ask_on_a_lent_account.py`, `apps/orchestrator/tests/test_lent_turn.py`, `packages/runner/tests/test_serve_turn_on_the_platform.py`, `apps/web/tests/my-lent-subscription.test.tsx` and `ask-thread.test.tsx`, `apps/web/e2e/my-ai-accounts.spec.ts`.

ADR 0307, the product owner's decision of 2026-12-16. Its row cannot claim an answer on a real cluster with a real token, nor that the vendor's terms allow it: they are read, not proven.

### S89-98 · contract(project,api), feat(api,orchestrator,web): an open work item always has a responsible person, by the project's own rule

Phase C, wave 20, size L. Depends on: S89-80.

Acceptance:

- ProjectConfig.responsibility (tech_lead, rule tech_lead or maintainers_in_turn, accept_within_hours 1 to 720) is set from the project's People settings; a project that never chose follows the defaults (tech_lead, 24 hours)
- Every door of a shared project that names nobody applies the rule; it offers, source default, and never accepts
- The tech lead is worked out on every read: the person named while they are an owner or an administrator, else the oldest project_owner, else the oldest org_admin
- In turn, two items born at once go to two maintainers (PostgreSQL)
- A refusal, a release, a departure and an offer nobody accepted in time go to the tech lead, who cannot refuse (409 tech_lead_answers)
- A default offer is free to take, excludes nobody from an approval and never comes before whoever started the work
- The items already open are given within ten minutes; a space's, an evaluation's and a demonstration's never are
- Readiness says who the tech lead is and how many open items nobody may hold

Where: `packages/contracts/src/tranibor_contracts/project.py`, `packages/contracts/openapi.yaml`, `apps/api/src/tranibor_api/services/{default_responsible,offered_by_default,responsibility,tracker_assignee,readiness}.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/{tracker,findings}.py`, `apps/web/src/components/project-settings/responsible-rule-card.tsx`, `apps/web/src/components/ticket/responsible.tsx`.

The test that fails without it: `apps/api/tests/test_default_responsible.py`, `apps/api/tests/test_responsible_by_default_migration.py`, `apps/web/tests/responsible-rule.test.tsx`.

ADR 0403, the product owner's decision of 2026-12-31. Accepting in advance is another story, S89-99.

### S89-99 · contract(project,api), feat(core,api,orchestrator,web): a person may agree in advance to the work items they are given

Phase C, wave 20, size L. Depends on: S89-98.

Acceptance:

- A maintainer agrees in advance from their own session, signed in less than ten minutes ago; a token is refused (403), an old sign-in asked again (401), anyone else's agreement unreadable
- An agreement names a project or all those they maintain, whose items (mine, maintainers, members), 1 to 50 open items and 90 days at most; it is ended at once and stops with the role
- It accepts what is offered to them when a person it names opened it, read from initiated_by; what a tracker, a trigger, a schedule, a finding or an agent opened waits for them
- Each project sets how far it goes, responsibility.standing_acceptance (none, mine, maintainers by default, members); the narrower wins
- It lends their subscription for what they or a maintainer opened, never their rights nor their runner; accepting by hand lends the rest
- The database refuses an acceptance no agreement of that person covers, and two items offered at once never pass its number (PostgreSQL)
- The history names the agreement, the item page says so, giving and ending are audited

Where: `apps/api/src/tranibor_api/services/standing_acceptances.py`, `apps/api/src/tranibor_api/routers/standing_acceptances.py`, `packages/core/src/tranibor_core/placement.py`, `apps/orchestrator/src/tranibor_orchestrator/activities/placement.py`, `packages/contracts/openapi.yaml`, `apps/web/src/components/account/standing-acceptance.tsx`.

The test that fails without it: `apps/api/tests/test_standing_acceptances.py`, `apps/api/tests/test_standing_acceptance_migration.py`, `apps/orchestrator/tests/test_placement_accepted_in_advance.py`, `apps/web/tests/standing-acceptance.test.tsx`.

ADR 0404, the product owner's decision of 2026-12-31. No reminder before an agreement ends: a story of its own.
