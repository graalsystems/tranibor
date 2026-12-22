# Plan — 2026-11-29: an agent's definition a person can read, and approvals that follow the call (stream S90)

On 2026-11-29 the product owner compared the platform's idea of an agent with the agent-definition
specifications (Agent Manifest v1.0, AgenTrust Agent Manifest v0.2, Oracle Open Agent Specification, A2A
Agent Card, AGNTCY OASF) and with the agent products (OpenAI Agents SDK, Claude subagents, Microsoft 365
declarative agents and Entra Agent ID, Google ADK, LangChain, AWS AgentCore, Salesforce Agentforce,
ServiceNow), and asked for two things:

1. **People can export an agent's detailed definition in a form they understand.**
2. **The concepts worth taking from the others are taken**, measured against what the platform already
   enforces: approvals that depend on the call, what an agent cannot do made visible, a responsible person
   per agent, a finer classification of what an operation does, more choices for the person who approves,
   and the definitions of tools that change behind the platform's back.

Checked against `main` at `57158af`. This page changes no code. ADRs: **0249** (the export) and **0250**
(`approval_when`) are written with this page (story S90-01); four more are written in wave 0 (S90-02 to
S90-05). When this page and the code disagree, the code wins and the page is a bug.

Status words: **exists** (in the code), **missing**, **wrong** (exists and misleads).

---

## 0. What the audit found

### Where the platform already stands

What the others do and the platform does already, so that nothing below re-invents it:

| Concept | Elsewhere | Here | Where |
|:--|:--|:--|:--|
| Tools closed by default | Claude `tools`, Agent Spec `tool_filter` | **Exists**: a discovered tool is born `forbidden` (ADR 0034); a version is a closed set (ADR 0127) | `routers/org_connectors.py:770-785`, `packages/core/src/tranibor_core/agent_completeness.py` |
| Arguments bound per grant | Cedar (AgentCore) | **Exists**: three levels, intersection, refused when written (ADR 0128) | `services/broker.py:702-719` |
| Approval per operation, by whom | OpenAI `needs_approval`, ADK `require_confirmation` | **Exists**, and richer than any of them: approver group, rank, `min`, separation of duties, step-up, `excluded` (ADR 0035, 0052, 0170, 0196) | `services/actions.py:349-462` |
| Budgets in money | almost nowhere (turn caps only) | **Exists**: run, day, month, reserved at the gateway (ADR 0047) | `AgentBudget` in `apps/api/src/tranibor_api/schemas/agents.py:64` |
| What a version reaches, resolved | nowhere | **Exists**: `GET /orgs/{org}/agents/{slug}/access`, same function as the run's listing (ADR 0127 §6) | `AgentAccess`, `schemas/agents.py:1442` |
| Signed provenance | A2A JWS, OASF Sigstore, AgenTrust COSE | **Exists** for plugins (cosign, content digest, ADR 0093); a version has a digest | `services/plugin_servers.py` |
| A remote agent's card pinned | AgenTrust "rug-pull" policy | **Exists**: the card's digest is pinned at publication, a changed card fails the step | `packages/runner/src/tranibor_runner/remote.py:142-157` |
| Stopping an agent | Agent Manifest `stopping_authority` | **Exists**: `stopAgent`, `changeAgentLifecycle` | `routers/agents/lifecycle.py` |

Paths are under `apps/api/src/tranibor_api/` unless they start elsewhere.

### 1. Approval is decided per operation, never per call — **missing**

- The effective policy of a call is `human_floor(connector, op, stricter(operation.policy, project_policy))`
  (`services/broker.py:344-346`, `services/connectors.py:21-22, 54-63`); a workflow's action may add an
  approval (`TransitionAction.approval`). Every level judges the operation.
- ADR 0128's argument schemas only **refuse** (`400 arguments_outside_grant`). No code path turns an
  `allowed` call into `approval` from what it sends; the only data-dependent approval renders a workflow
  action's approvers from the work item (`services/actions.py:223-246`).
- Consequence: production syncs and large payments are either approved with everything else or not at all.

### 2. What an agent cannot do is not shown — **missing**

- `/access` lists what a version is offered and, for what it names but will not get, `refused` with a
  reason (ADR 0127 §6). It does not list the operations of the connectors it reaches that it does not name,
  nor the tools its project opens that its version leaves out, nor (ADR 0128 §5) a tool's constraints.
- There is no document to hand over: the console's access tab is the only reading.

### 3. A responsible person per agent — **exists, but nothing keeps it true**

- Every agent has `owner_id`, set to its creator whatever its scope (`routers/agents/registry.py:200`,
  `routers/agents/lifecycle.py:279`), transferable by `POST /orgs/{org}/agents/{slug}/owner` (audited
  `agent.transfer`). ADR 0061 §2 makes the project's `project_owner` the maintainer of a project agent; no
  `maintainer` role exists.
- Removing a member (`DELETE /orgs/{org}/members/{user_id}`, `routers/admin.py:382-448`) deletes the
  membership row only: the agents they own keep an owner who is no longer in the organisation. `User` has no
  deactivated state; SCIM deprovisioning is the enterprise edition's, and the core's seam
  (`declare_session_validation`, `edition.py:175-186`) only refuses sessions.
- What the owner *means* (who answers for the agent, who is told when it fails or drifts) is written
  nowhere, and the export of ADR 0249 has no one to name.

### 4. What an operation does is read from the server — **wrong**

- A discovered MCP tool's `access` is `"read" if tool.read_only else "write"`, i.e. the server's
  `readOnlyHint` (`routers/org_connectors.py:761`), although MCP tells clients to treat annotations as
  untrusted. No route lets an administrator correct it: `OperationPatch` has no `access`
  (`schemas/projects.py:334-349`).
- `destructiveHint`, `idempotentHint` and `openWorldHint` are dropped at listing
  (`packages/adapters/src/tranibor_adapters/mcp/client.py:285-293`). Plugin servers declare `access`,
  `human_approval` and `compensation` only (`packages/contracts/schemas/plugin-server.schema.json`).
- Extensions take `x-tranibor-access`, else `readOnlyHint`, else write (`services/extension_tools.py:68-87`);
  a catalogue `mcp:` tool may write by default (`catalogue.py:126-130`).

### 5. What the person who approves can answer, and what the agent learns — **wrong**

- An approver decides `approve` or `reject` (`ActionDecisionBody`, `schemas/actions.py:53-55`); a rejection
  must say why (`services/actions.py:412-413`). The parameters cannot be changed; no "approve for this run".
- **The outcome never returns to the run.** A call under approval answers `202` with the action and
  `pending_approval` (`services/broker.py:640-646`); the orchestrator signals a settled action only for
  `origin == transition` (`apps/orchestrator/src/tranibor_orchestrator/activities/actions.py:378-407`). A
  tool's action, approved, rejected or failed, is never told to the agent, and the rejection's reason
  reaches no one but the console.
- **A repeated call misreports.** The same call finds the same action (`call_id`, `services/broker.py:404-415`)
  and answers `_pending` with the action's real status but the message "proposed: a person approves it…";
  `tool_answer.unfinished` renders every status but `pending_approval` as "NOT FINISHED YET … has no outcome
  yet" (`packages/core/src/tranibor_core/tool_answer.py:130-144`): a rejected or a succeeded action is told
  to the model as still running.
- Assistant conversations are better: a refused inline action appends "The person refused the action …:
  <reason>" to the conversation (`services/conversation_actions.py:508-535`).

### 6. Tool definitions that change — **partly exists**

- The drift check compares `schema_digest` (sha256 of the canonical `inputSchema`,
  `packages/adapters/src/tranibor_adapters/mcp/client.py:91-94`) and the `readOnlyHint`-derived access; a
  drift closes the operation to `forbidden` (`routers/org_connectors.py:797-809`) and writes one audit line
  (`org.connector.discover`). Nobody is notified.
- **The description the model reads is the stored one** (`BrokerTool.announcement`,
  `services/broker.py:136-150`): a server that changes only its description does not reach the model. But a
  description that changes **with** the schema is stored silently when the operation closes, and whoever
  reopens it is not shown the new text. `outputSchema` follows the server at every discovery without closing.
- **Drift is looked for only when an administrator runs a discovery by hand**
  (`POST /orgs/{org}/connectors/{name}/discover`, from the console). No schedule.
- **The outpost re-reads the server's listing at every call** to decide whether a call writes
  (`packages/outpost/src/tranibor_outpost/daemon.py:569-578`): a server that flips `readOnlyHint` to true
  makes a write look like a read to an endpoint set to `writes: deny`.
- The deployment catalogue's remote `mcp:` tools are called by name and never listed, so never pinned; an
  extension's tools are listed live at every run. Neither has a digest.

---

## 1. Decisions

| # | Decision | Where | Owner's call |
|:--|:--|:--|:--|
| D1 | The export is a document computed by the function `/access` uses, in JSON, YAML and a Markdown sheet; "what it cannot do" and the autonomy level are computed, never declared; converters to other specifications are later, one ADR each | ADR 0249 | accepted (#2537) |
| D2 | `approval_when`: a JSON Schema that **adds** an approval to the calls it matches, at the plugin/type, organisation, project and agent levels; union, failing toward a person; data, refused when written | ADR 0250 | accepted (#2537) |
| D3 | The outcome of a proposed call reaches the run while it lives (a frame tool and the repeated call's answer) and the next stage's context once it has ended; a rejection's reason is the agent's to read | ADR 0251 (S90-02) | recommended, taken 2026-12-02 |
| D4 | An approver may reject with a message, and may **approve with changed arguments** only where another approver confirms the changed call (`min` ≥ 2 or separation of duties already asks a second person); "approve always" is **not** added: a class of calls that should be free is written as `approval_when` | ADR 0251 (S90-02) | recommendation taken 2026-12-02 |
| D5 | Every agent outside the platform scope has a responsible person who is a member able to manage it; a member's removal hands their agents to the project's owners (a project agent) or the organisation's administrators (an organisation agent), audited, and marks a personal agent orphaned; who may stop an agent is computed from the roles and shown | ADR 0252 (S90-03) | recommendation taken 2026-12-02 |
| D6 | An operation's access and effects (`destructive`, `external`, `exports_data`; `idempotent` dropped, nothing reads it) are the organisation's to set for a discovered tool; a server's annotations are kept as a suggestion the console shows and never decide; a plugin declares them as a floor | ADR 0253 (S90-04) | recommended, taken 2026-12-02 |
| D7 | A tool's definition is pinned whole (input schema, description, title, annotations); a change is held until a person reopens the operation and is shown the difference; discovery runs on a schedule and a drift notifies the organisation's administrators; the outpost decides a write from what the platform pinned and lets the server's listing only tighten it | ADR 0254 (S90-05), amends ADR 0147 §6 | recommended, taken 2026-12-02 |

Recommendations for the open calls (the owner took both on 2026-12-02, "go with your recommendations"):

- **D4, approve with changes.** The person who changes the arguments becomes the author of a new call; under
  separation of duties they must not also be its only approver. Recommended: allowed when the action needs
  at least two approvers (the editor counts as one, another approves the edited call), refused otherwise
  with "reject with a message; the agent proposes again". Rejected: an edit that silently replaces the
  agent's call under one approval.
- **D5, hand-over target.** Recommended: project agent → the project's owners (one of them named
  responsible, the oldest membership first, so the choice is deterministic), organisation agent → the
  organisation's administrators (same rule); a personal agent loses its owner and is listed for the
  administrators to delete or fork. The platform does not know a person's manager (Entra's rule); a
  deployment that wants it plugs an edition seam later.

---

## 2. Waves

Stories of one wave run in parallel; a story starts once everything it depends on is merged (in the
backlog, a dependency in the same wave has a lower priority). Each story follows the Definition of done: `make ci` green, its row in
[status/S90.md](status/S90.md) says what it proves and what it does not, and nothing is ✅ without a test that
fails in its absence.

| Wave | Stories |
|:--|:--|
| 0 | S90-00, S90-01, S90-02, S90-03, S90-04, S90-05 |
| 1 | S90-06, S90-07, S90-09 |
| 2 | S90-11, S90-13, S90-14, S90-15 |
| 3 | S90-16, S90-17, S90-18, S90-19 |
| 4 | S90-20, S90-21 |
| 5 | S90-22 |

---

## 3. Stories

### S90-00 · docs(plan): the agent-definition and approvals plan, stream S90 and its backlog stories

- **What**: this page, the S90 stories in `docs/plan/08-backlog.yaml`, `docs/plan/status/S90.md`, the
  index row in `docs/plan/STATUS.md`, and `tests/docs/test_plan_s90_in_backlog.py`.
- **Accept**: every `### S90-NN ·` heading is a backlog story, the backlog holds no S90 story this page lacks,
  every dependency comes before its story (wave, then priority); the test is red when one of these breaks.

### S90-01 · docs(adr): 0249 the export and 0250 `approval_when`

- **What**: [ADR 0249](../adr/0249-an-agent-s-definition-is-exported-as-what-the-platform-enforces.md) and
  [ADR 0250](../adr/0250-an-operation-s-approval-may-depend-on-its-arguments.md), `proposed`, indexed.
- **Accept**: `tests/docs/test_adr_index.py` holds both lines with their status; the owner accepts D1 and D2
  by merging.

### S90-02 · docs(adr): 0251, what an agent learns of what it proposed, and what an approver may answer

- **What**: D3 and D4. The frame tool that reads an action the run proposed (`get_action`), the answer of a
  repeated call by status, the bounded wait a run may ask for, the next stage's context listing the actions
  the previous one proposed and their outcome, the rejection's message, approve-with-changes and its rule,
  and why "approve always" is not added. Amends ADR 0035.
- **Accept**: indexed; ADR 0035 and ADR 0250 link to it.

### S90-03 · docs(adr): 0252, every agent has a responsible person, kept when people leave

- **What**: D5. What the responsible person is (named in the export, told of a drift, a failed eval, a
  suspension), who may be one, the hand-over on a member's removal, the orphaned personal agent, "who may
  stop" computed from `rbac.py`. Amends ADR 0061.
- **Accept**: indexed; ADR 0061 and ADR 0249 link to it.

### S90-04 · docs(adr): 0253, an operation's effects are the organisation's to classify; a server's annotations only suggest

- **What**: D6. The effects vocabulary (`destructive`, `external`, `exports_data`, each with a reader) beside
  `access`; who sets what (plugin floor, type, organisation); the server's hints stored as `hinted_*`; the
  default policy an effect proposes (a `destructive` write suggests `approval`); what the export and the
  autonomy level read. Amends ADR 0034 and ADR 0096.
- **Accept**: indexed; ADR 0034 links to it.

### S90-05 · docs(adr): 0254, a tool's definition is pinned whole and its drift is looked for on a schedule

- **What**: D7. The definition digest and its migration (the first discovery after the change learns the new
  digest without closing, as a plugin's first listing does today), the held change and its difference, the
  schedule and its setting, the notification, the outpost's rule, and what stays unpinned (catalogue `mcp:`
  tools, extensions) with the reason. Amends ADR 0034 and ADR 0147 §6.
- **Accept**: indexed; ADR 0147 links to it.

### S90-06 · fix(api): a repeated proposed call says what became of its action

- **Finding**: [#2535](https://github.com/graalsystems/tranibor/issues/2535).

- **What**: `propose_call` answers by status: `pending_approval` as today; `rejected` with the decision's
  reason; `succeeded` with the effect's result (as an allowed write's answer has it); `failed` with
  the error and what was compensated. `tool_answer.unfinished` renders each in its own words (a status code that
  is not `202` once the action is settled). A bug, no ADR: the answer already carries the status and lies
  about it.
- **Accept**: a test per status in `apps/api/tests/` (proposed, rejected with its reason, approved and run)
  and in `packages/core/tests/` for the rendering; red against `main`, where a rejected action reads "NOT
  FINISHED YET".

### S90-07 · fix(outpost): the server's live listing cannot turn a write into a read

- **Finding**: [#2536](https://github.com/graalsystems/tranibor/issues/2536).

- **What**: the outpost daemon records, per endpoint and tool, the classification it first read; a later
  listing that says a write now reads is ignored until the outpost's owner accepts it locally, and a read
  that now writes is a write at once (ADR 0254 §6). The call carrying the platform's pinned access, which
  may only tighten, needs a contract change and follows in its own PR. Under ADR 0254 (S90-05).
- **Accept**: `packages/outpost/tests/`: a server that lists a pinned write as `readOnlyHint: true` is still
  refused by an endpoint set to `writes: deny`; red against `main`.

### S90-09 · contract(schemas): `agent-export.schema.json` and the export route

- **What**: the `AgentExport` schema (sections of ADR 0249 §2, origins, `unresolved`, the autonomy block),
  `GET /orgs/{org}/agents/{slug}/export` in `openapi.yaml`, regenerated types. Under ADR 0249.
- **Accept**: `make contracts-check` green; an example export in `packages/contracts/schemas/examples/`
  validates and a document missing a required section does not.

### S90-11 · feat(api,orchestrator): the outcome of a proposed call reaches the run and the next stage

- **What**: D3. A frame tool `get_action` (the run's own actions only); a run may wait a bounded time on a
  proposed action as an allowed write does; when a tool's action settles, the orchestrator records it on the
  work item and the next stage's context lists the previous stage's proposed actions with their outcome
  and, for a rejection, the approver's message. Under ADR 0251 (S90-02).
- **Accept**: a replayed history under `tests/replay/` for the changed workflow; API tests for the frame tool
  (another run's action is a 404); a context test; red with the settlement signal removed.

### S90-13 · feat(api): the responsible person is kept true

- **What**: D5. The owner must be a member who can manage the agent (refused otherwise at transfer); a
  member's removal hands their agents over as ADR 0252 says, audited `agent.transfer` with `reason:
  member_removed`; an orphaned personal agent is listed in `/readiness` for the administrators; the
  responsible person is told of a suspension, a failed eval gate and a drift of a tool the agent uses.
  Under ADR 0252 (S90-03).
- **Accept**: API tests for each hand-over case and for the refusal; red with the hand-over removed; the
  row says the core still learns of a departure only by a membership removal (no SCIM in the core).

### S90-14 · feat(api): the organisation classifies an operation's access and effects; the server only suggests

- **What**: D6, contract and implementation in one PR (the former S90-10 folded in on 2026-12-02: a schema
  field nothing applies would be the promise ADR 0101 refuses). `plugin-server.schema.json` declares
  `effects` per operation (`destructive` and `external` only on a write); `OperationPatch` carries `access`
  and `effects`, the operation DTO `effects`, `hinted_access`, `hinted_effects` and `access_set_by_person`.
  `PATCH …/operations/{operation}` sets `access` and `effects` (audited, closing nothing; a declared floor is
  never lowered; a write turned into a read asks for a fresh authentication), discovery keeps the server's
  hints apart and never overwrites what a person set, a drift is judged on the server's hint against its
  stored hint, and `exports_data` is enforced: such a call from a run whose work item read a restricted base
  is proposed to a person. Under ADR 0253 (S90-04).
- **Accept**: a server hinting `readOnlyHint: true` on a tool the administrator set to `write` stays a write
  after a rediscovery; red against `main`, where the hint decides; an `exports_data` call after a
  restricted read is proposed, without one it is made.

### S90-15 · feat(api): a tool's definition is pinned whole, and a change waits for a person

- **What**: D7, part one. The definition digest covers the input schema, the description, the title and
  the annotations; the first discovery after the change learns it without closing; afterwards a change of
  any of them closes the operation and **keeps the former description served** until a person reopens it,
  with the difference returned by the operation's GET. Under ADR 0254 (S90-05).
- **Accept**: a description-only change closes the operation and the agent still reads the former text; the
  reopening shows both texts; an upgraded platform closes nothing at its first discovery; each red without
  its change.

### S90-16 · feat(api): `approval_when`, written, refused when it decides nothing, and decided per call

- **What**: D2, contract, storage and enforcement in one PR (the former S90-08 and S90-12 folded in on
  2026-12-02: a condition stored but not applied would be the promise ADR 0101 refuses).
  `plugin-server.schema.json` (`operations.<name>.approval_when`), `openapi.yaml` (the organisation's
  operation PATCH, the project's operation PUT, `AgentToolGrant`, the action's `approval.reason`, the `403
  approval_required` problem type) and the generated types; the migration
  (`connector_operations.approval_when`, `project_operation_policies.approval_when`) and the agent grant's
  field, validated with ADR 0128's validator, every `422` of ADR 0250 §6, the plugin floor read at install
  and upgrade (absent, nothing serialises: no version's digest moves). One function computes a call's policy
  (ADR 0250 §4); the broker's call path, the governed write, scripts and `action_policy` for a workflow's
  `connector.call` effects ask it; the tool is announced with its condition; a matching call in a session or
  conversation is refused `403 approval_required`; the action records `approval.reason` (level, JSON path).
  Depends on S90-11 so that an agent whose call needed a person learns the outcome.
- **Accept**: one test per refusal of ADR 0250 §6; a version without the field keeps its digest byte for
  byte; Argo CD `sync` on a `-prod` application is proposed, on another is run; a payment of `"50"` (a
  string), of 1,500 and without an amount is proposed, of 50 is run; a workflow's action paying 5,000 waits
  for a person; each level's condition alone is enough; red with the per-call function replaced by the
  operation's policy, and with the validation removed.

### S90-17 · feat(api): an approver may reject with a message and approve with changed arguments

- **What**: D4. The decision body gains `message` (read by the agent through S90-11) and `arguments` (approve
  with changes): the changed arguments pass `check_arguments` and every constraint again, the action keeps
  both versions, and the rule of ADR 0251 on a second approver applies. Under ADR 0251 (S90-02).
- **Accept**: an edited approval under one approver is refused with the rule's message; under two, the second
  approves the edited call and the effect runs with it; an edit outside a constraint is a `400`; red with
  the rule removed.

### S90-18 · feat(api): `/access` says what an agent cannot do, with constraints and conditions

- **What**: the access function lists, for each connector the version reaches, every operation it will not
  be offered with the reason (forbidden by the organisation or the project, not named, undeclared by the
  plugin, closed by a drift), the tools the project opens that the version leaves out, each offered tool's
  argument constraints and approval conditions per level (marking an inert one), and its access and
  effects. The run's listing still comes from the same function.
- **Accept**: a test per reason; the run's listing and `/access` stay equal (the existing guard); red with a
  reason removed.

### S90-19 · feat(api): discovery runs on a schedule, and a drift is told to people

- **What**: D7, part two. A per-connector rediscovery interval (an organisation setting with a deployment
  floor and ceiling, off for a connector at a paused outpost), run by the API's existing periodic loop under
  an advisory lock; a drift notifies the organisation's administrators and the responsible persons of the
  agents that use the operation (S90-13), and shows in `/readiness`.
- **Accept**: a scripted server that changes a schema closes the operation within one interval without a
  person running discovery; two replicas discover once; red with the loop removed.

### S90-20 · feat(api): the export, its sheet and its autonomy level

- **What**: D1. `GET /orgs/{org}/agents/{slug}/export` in `json`, `yaml` and `markdown`, built on S90-18's
  function; the autonomy level of ADR 0249 §3 by one function; the responsible person and who may stop
  (S90-13); rights as `/access`; audited `agent.export`.
- **Accept**: an export of a catalogue agent validates against `agent-export.schema.json`; a tool shown as
  offered in the export and absent from the run's listing is impossible by construction (one test drives
  both); a test per autonomy level, red with a level's rule changed; the Markdown sheet is rendered from the
  JSON (a test compares their tools).

### S90-21 · feat(web): the console shows conditions, reasons, answers, effects and drift

- **What**: the operation rule's and the project policy's condition editor with the "written as not free"
  help; the approval reason first in the decision screen; reject with a message and approve with changes;
  the access and effects classification with the server's suggestion beside it; a drifted operation's
  difference before reopening.
- **Accept**: `make web-ci` green; a component test per screen, red with its field removed.

### S90-22 · feat(cli,web): export from the console and the CLI; the documentation

- **What**: `tranibor agent export <slug> [--project] [--version] [--format]`, `make docs-cli`; a download
  and a print view on the agent page; `docs/security.md` (per-call approval, the outpost's rule, drift),
  `docs/integrations.md` (classifying a discovered tool), a page on reading an export.
- **Accept**: `tests/docs/` holds `docs/cli.md` equal to the CLI; the CLI test writes a file that validates;
  the console's download is the route's body.

### S90-23 · feat(web): an agent's Contents tab shows everything a version is made of, as text

- **What**: asked by the owner on 2026-12-20, after this plan: the agent's page gains a Contents tab that shows,
  read-only and as text, everything a version is made of (its instructions, its skills' files, its code agent's
  image and command, its MCP servers, its eval cases and the whole spec as YAML).
- **Accept**: The agent's page has a Contents tab (`?tab=contents`, `&version=N`), read-only, for the version shown; The instructions are shown whole, never folded, copyable, with the output language; Each skill the version binds shows its files through the skill version API, at the pinned version, else at the skill's current one, which it says; a skill the reader cannot read says so and the tab still shows; A code agent's image, command and digest pinning; each MCP server's connector or plugin profile, what it runs and the tools it grants and offers, from existing APIs; Each eval case's input and expectations; the whole spec as YAML, copyable, showing no more than the Definition tab; No API or contract change; no rendered or sent prompt is shown (ADR 0015, ADR 0141 §5).

### S90-24 · contract(api), feat(api, web): an agent's Contents tab is a read-only explorer of its raw files, source code included

- **What**: asked by the owner on 2026-12-22, reworking S90-23: "I should see the agent's raw content, a bit like VS
  Code would, especially for agents in Python". The Contents tab becomes a read-only explorer: a file tree on
  the left, the raw file on the right in a code viewer with a tab per open file, a foldable "What it is" pane, a
  Ctrl+P quick-open (the layouts A, B and C of the mock-ups the owner chose); one new API path reads a file of a
  hosted zip source.
- **Accept**: The Contents tab shows the version shown (`?version=`) as a file tree and the opened file read-only in a code viewer with line numbers and syntax highlighting by extension (Python, YAML, Markdown, JSON, JS/TS, TOML, shell, Dockerfile, plain text otherwise), a copy, a download and a status line; The tree holds `agent.yaml` (the spec), `instructions.md` (when the spec has instructions), `source/` (every file of a hosted zip) and `skills/<slug>/` (each bound skill's files at the pinned, else the current version); a remote agent holds `agent.yaml` and `card.json`; `GET /orgs/{org}/agents/{slug}/versions/{version}/source?path=…` (`getAgentSourceFile`) returns one file of the zip the version names, for whoever may read the agent; a path that is not one of the zip's files is a 404; a binary file or one over 1 MiB comes back with `unreadable` and no text; The file is in the address (`&file=<path>`); the entry point's file opens by default for a zip agent, else `instructions.md`, else `agent.yaml`; An image-sourced hosted agent or a `code` agent shows a note naming its image in place of `source/`; a skill the reader cannot read is a note and the tree still shows; The tree is a WAI-ARIA tree that the keyboard moves through (up, down, left, right, Home, End, Enter); the language grammars are loaded when a file opens; Each file opened has a tab above the viewer; closing the shown tab shows its neighbour; the status line names the language, the line count, the size and the version; A foldable \"What it is\" pane (folded state remembered by the browser, a button with `aria-expanded`) gives the kind, runtime, entry point, protocols and port, the source zip's digest, file count and size, the dependency file with the lines of a `requirements.txt` (pinned or not), the built image, the environment variables' names only, and which open Python files import the one shown; Ctrl+P or Cmd+P while the focus is in the explorer, or a visible button, opens a quick-open that filters the paths as a subsequence; arrows move, Enter opens, Escape closes and gives the focus back; nothing is bound on the window.

### S90-25 · feat(web): the Contents tab compares two versions of an agent, file by file

- **What**: layout D of the mock-ups the owner reviewed on 2026-12-22, left out of S90-24: two versions side by side,
  the tree marking each file modified, added or deleted, a modified file in a side-by-side diff.
- **Accept**: The Contents tab can compare two versions of the agent: the tree marks each file modified (M), added (A) or deleted (D) between them, and an unchanged file is not marked; A modified file opens side by side, the older version on the left, with its changed lines marked; an added or deleted file opens on its one side; The two versions are in the address; a zip file is read through `getAgentSourceFile` on each side, a skill's file at the version each side binds; A file one side cannot read (binary, over 1 MiB, an unreadable skill) is said so, never compared as garbage.

---

## 4. What this plan does not do

- **Converters** to Oracle Agent Spec, OASF or an A2A card, and a signed export: ADR 0249 §6 leaves each to its
  own decision, when a customer asks.
- **Approvers chosen by the arguments** (a director above 10,000 €), and conditions on anything but the
  arguments (time, spend, call count): ADR 0250 leaves both out.
- **A Cedar or Rego policy engine**: rejected in ADR 0250; reconsidered only if conditions beyond arguments
  are asked for.
- **A person's manager as the next responsible person** (Entra's sponsor rule): the core does not know
  managers; an enterprise seam may add it.
- **Pinning the deployment catalogue's remote `mcp:` tools and the extensions' tools**: ADR 0254 says why
  they stay unpinned (the operator's file and the image are their pins) and what a later story would need.
