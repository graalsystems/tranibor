# 0254 — A tool's definition is pinned whole, its drift is looked for on a schedule, and an outpost keeps what it saw

- **Status**: proposed, 2026-12-02, by the product owner's request of that day ("go with your
  recommendations", plan [PLAN-2026-11-29-agent-definition-and-approvals](../plan/PLAN-2026-11-29-agent-definition-and-approvals.md),
  decision D7, story S90-05)
- **Concerns**: `connector_operations` (a new `definition_digest`, a held `pending_definition`),
  `routers/org_connectors.py` (`discover`, `update_operation`), `packages/adapters/src/tranibor_adapters/mcp/client.py`
  (`schema_digest`, `list_tools`), a new periodic loop in the API's lifespan (`main.py`), the inbox
  (`agent_social.notify`) and `/readiness`, the outpost daemon (`packages/outpost/src/tranibor_outpost/daemon.py`,
  `_is_write`, `_lets_through`) and `OutpostCall` (through a `contract-change` PR); amends
  [ADR 0034](0034-connectors-by-capability.md) (a drifted tool closes) and
  [ADR 0147](0147-an-outpost-only-dials-out.md) §6 (what an outpost reads from its server); builds on
  [ADR 0252](0252-every-agent-has-a-responsible-person-kept-true-when-people-leave.md) and
  [ADR 0253](0253-an-operation-s-access-and-effects-are-the-organisation-s-to-classify-a-server-only-suggests.md)

## Context

A server can change a tool after an organisation opened it: a new argument, a new meaning, a new description the
model reads. AgenTrust calls it a "rug pull" and pins a hash of each tool; the platform pins part of it. Checked on
`main` at `52d4c22`:

- **The digest covers the input schema only.** `schema_digest` is the sha256 of the canonical `inputSchema`
  (`mcp/client.py:91-94`); the drift check compares it and the access derived from `readOnlyHint`
  (`routers/org_connectors.py:797`). A drift closes the operation to `forbidden` and writes one audit line,
  `org.connector.discover`; nobody is told.
- **The model reads the stored description**, not the server's (`BrokerTool.announcement`,
  `services/broker.py:136-150`), so a description changed alone does not reach it. But a description changed with
  the schema is stored silently when the operation closes (`org_connectors.py:808`), and whoever reopens it is not
  shown the new text. `outputSchema` follows the server at every discovery without closing; `title` and the other
  annotations are dropped.
- **Drift is looked for only when an administrator runs a discovery by hand** (`POST …/discover`, from the
  console). Between two discoveries the broker calls the server with the old schema's understanding.
- **An outpost re-reads its server's listing at every call** to decide whether the call writes (`_is_write`,
  `daemon.py:569-578`, as ADR 0147 §6 says: "never from the call"). A server that flips `readOnlyHint` to true makes
  a write pass an endpoint set to `writes: deny` (finding [#2536](https://github.com/graalsystems/tranibor/issues/2536)).
- A remote A2A agent is pinned well: its card's digest is taken at publication and a changed card fails the step
  (`packages/runner/src/tranibor_runner/remote.py:142-157`).

## Decision

1. **The definition is pinned whole.** `definition_digest` is the sha256 of the canonical JSON of
   `{inputSchema, description, title, annotations}` (the four MCP hints, as ADR 0253 stores them). `outputSchema`
   stays out: it bounds what the agent reads (#755) and does not change what the tool does; its changes are listed
   in the discovery's difference without closing. The former `schema_digest` is kept for one minor and then
   dropped.

2. **The upgrade closes nothing.** An operation whose `definition_digest` is empty learns it at its next discovery
   without counting a drift, as a plugin's first listing already learns its schema (`org_connectors.py:790-796`).

3. **A change waits for a person, who sees it.** When the definition drifts, the operation closes to `forbidden` as
   today, and the new definition is **held** (`pending_definition`) instead of replacing the one in force: the
   description the model would read stays the former until a person reopens the operation. The operation's GET
   returns both definitions and their difference; reopening (`PATCH …/operations/{operation}` with a policy other
   than `forbidden`) must name the `definition_digest` it accepts, which applies the held definition; naming
   another digest is a `409`. ADR 0128's argument constraints and ADR 0250's conditions that name an argument the
   new schema no longer declares are listed in the difference, and reopening is refused until they are changed.

4. **Discovery runs on a schedule.** A loop in the API's lifespan, beside the plugin index refresh, rediscovers each
   organisation connector of kind `mcp` (and each plugin server instance) every interval: a deployment setting
   `TRANIBOR_CONNECTOR_DISCOVERY_INTERVAL_S` (6 hours by default, at least 15 minutes, `0` turns it off) that an
   organisation may lengthen, never shorten. One connector at a time, under an advisory lock so that one replica
   discovers it; a connector at a paused or revoked outpost is skipped; a server that does not answer marks the
   connector in error, as a manual discovery does, and closes nothing.

5. **A drift is told to people.** Each drift is audited `org.connector.drift` with the operation and the
   difference's keys, shown in `/readiness`, and written to the inbox of the organisation's administrators and of
   the responsible persons (ADR 0252) of the agents whose versions grant the operation.

6. **An outpost keeps what it saw** (amends ADR 0147 §6). The daemon records, per endpoint and tool, the
   classification it first read from its server. A tool once seen as a write stays a write: a later listing that
   says it reads is ignored until the outpost's owner accepts the change locally (`tranibor-outpost accept-read`,
   logged by the daemon; the local audit log's events are a contract enum about calls, so the acceptance is not
   one of its lines). A tool seen as a read that the server now says writes is a write at once.
   `OutpostCall` also carries the access the platform pinned for the operation, and the daemon treats the call as a
   write when either the call or its own record says so, never the reverse. This keeps §6's guarantee: the control
   plane can make an outpost refuse more, never less, and the outpost still decides from what it can verify alone.

7. **What stays unpinned, and why.** An extension's tools run in the API's image, whose digest is their pin. A
   catalogue `mcp:` tool is called by name and never listed (`apps/api/src/tranibor_api/catalogue.py:116-137`): its
   definition is the operator's file. Pinning a remote catalogue tool's schema would need its listing at load time;
   that is left to a later decision.

## Consequences

- A server can no longer change what the model reads, or what an approver opened, without a person seeing the
  difference first; and the change is found within hours, not at the next manual discovery.
- An upgraded platform closes nothing on its first discovery.
- Opening an operation gets one more step when its server changed: confirming the digest.
- The outpost needs its own small store of first-seen classifications, and `OutpostCall` one field: a
  `contract-change` PR and an outpost release.

## Alternatives rejected

- **Checking the definition at every call.** A `tools/list` per call doubles the latency of every call and the
  load on the server, to catch a change a schedule catches within hours.
- **Replacing the description as soon as it changes, without closing.** The description is part of what the model
  is told to do; changing it is changing the tool.
- **The outpost deciding from the call alone.** It would let whoever holds the control plane turn a write into a
  read; ADR 0147 §6 refused that and still does.
