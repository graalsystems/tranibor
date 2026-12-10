# 0253 — An operation's access and effects are the organisation's to classify; a server's annotations only suggest

- **Status**: proposed, 2026-12-02, by the product owner's request of that day ("go with your
  recommendations", plan [PLAN-2026-11-29-agent-definition-and-approvals](../plan/PLAN-2026-11-29-agent-definition-and-approvals.md),
  decision D6, story S90-04)
- **Concerns**: `connector_operations` (`access`, new `effects`, `hinted_access`, `hinted_effects`),
  `OperationPatch` (`schemas/projects.py`), `routers/org_connectors.py` (discovery, `update_operation`),
  `packages/adapters/src/tranibor_adapters/mcp/client.py` (`list_tools`), `plugin-server.schema.json` and the
  connector types' `OperationSpec` (through a `contract-change` PR), `services/broker.py`, the export of
  [ADR 0249](0249-an-agent-s-definition-is-exported-as-what-the-platform-enforces.md); amends
  [ADR 0034](0034-connectors-by-capability.md) (a policy per operation) and
  [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md) (a plugin server's operations), and
  builds on [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md) (restricted
  reads)

## Context

What an operation does is known to the platform by one bit, `access: read | write`. Checked on `main` at
`52d4c22`:

- **For a discovered MCP tool, the server decides it.** `access` is `"read" if tool.read_only else "write"`, the
  server's `readOnlyHint` (`routers/org_connectors.py:761`), and no route lets an administrator correct it:
  `OperationPatch` has no `access` (`schemas/projects.py:334-349`). The MCP specification tells clients to treat
  annotations as untrusted unless they trust the server. A tool that writes and says it reads is offered as a
  read, including to agent sessions and assistant conversations, which are offered reads only
  (`services/agent_sessions.py:742`).
- **The rest of what a server says is dropped.** `destructiveHint`, `idempotentHint` and `openWorldHint` never
  leave `list_tools` (`mcp/client.py:285-293`).
- **A plugin and a connector type declare more, but not this.** A plugin server's operation declares `access`,
  `human_approval` and `compensation` (`plugin-server.schema.json`); a built-in type's `OperationSpec` the same.
  An extension's tool takes `x-tranibor-access`, else `readOnlyHint`, else write; a catalogue `mcp:` tool may write
  by default.

Readers want more than one bit. The export (ADR 0249) and its autonomy level need to know whether a write can be
undone and whether it reaches outside the organisation; Microsoft 365's API plugins classify each function's
`data_handling` (`DataExport`, `ResourceStateUpdate`…); MCP has its four hints. A classification only matters if
something reads it (ADR 0101): this decision names a reader for each word it keeps.

## Decision

1. **Three effects beside `access`**, each a word the platform reads:
   - `destructive`: a write that removes or overwrites something no compensation restores (deleting a record, a
     force-push, a payment). **Read by** the decision box, which shows "cannot be undone" first when the write has
     no `compensation`; the console's suggested policy (5); the export.
   - `external`: a write that reaches people or systems outside the organisation (a message sent, a publication, a
     payment to a third party). **Read by** the suggested policy; the export and its autonomy level, which say what
     the agent can do outside.
   - `exports_data`: the call sends the organisation's data to a destination outside it (a read of an outside
     system does not; an upload, a forwarded message, a search query sent to a third party do). **Enforced**: a
     call to such an operation from a run whose work item is marked restricted (ADR 0114: it read a restricted
     base) needs a person, whatever the operation's policy says, with the reason "the run read restricted content";
     in a session or a conversation already tainted by restricted content, it is refused, as `web_search` already
     is there. *(Wording amended by [ADR 0283](0283-the-prompt-cache-holds-a-stable-prefix-of-tools.md): in Ask the
     write stays in the list of tools and is refused at the call, so the prompt cache's prefix holds.)*
   `idempotent` is **not** kept: nothing in the platform would read it (an effect in doubt is never replayed,
   ADR 0149 §5), and a word nothing reads is a promise (ADR 0101).

2. **Who sets them, each level only adding.**
   - A **plugin server** declares `effects` per operation in `plugin-server.schema.json`, beside `access`; a
     **connector type** in its `OperationSpec`. These are floors: an organisation may add an effect or turn a read
     into a write, never the reverse. `destructive` and `external` are refused on a read.
   - For a **discovered MCP tool**, the organisation sets `access` and `effects` through
     `PATCH /orgs/{org}/connectors/{name}/operations/{operation}`, audited `org.connector.operation`. Turning a
     write into a read asks for a fresh authentication (`approval_freshness`), since it opens the tool to sessions
     and conversations; turning a read into a write does not.
   - An **extension's** and a **catalogue** tool keep their declarations (`x-tranibor-access`, the operator's file):
     they come from the image and the operator, not from a server.

3. **What a server says is kept as a suggestion and never decides.** Discovery stores the server's hints as
   `hinted_access` and `hinted_effects` (`destructiveHint` → `destructive`, `openWorldHint` → `external`;
   `idempotentHint` is stored and shown only). A tool discovered for the first time gets `access` and `effects`
   from its hints, born `forbidden` as today (ADR 0034), so the hint decides nothing until a person opens it and,
   in the same screen, confirms or corrects the classification. Afterwards a rediscovery never overwrites what a
   person set.

4. **A drift is the server's, judged against what the server said.** A change of the server's hints is a drift
   (compared with `hinted_*`, not with the person's choice) and is handled as ADR 0254 says: the operation closes
   and the person sees the difference. A server that flips `readOnlyHint` cannot turn a write a person classified
   into a read.

5. **The suggested policy.** When a person opens an operation, the console proposes `approval` for a write that is
   `destructive`, `external` or `exports_data`, and `allowed` otherwise; the person chooses. It is a default in a
   form, not a rule: the policy is what the person saves.

## Consequences

- An organisation can correct a server that under-declares, and a server can no longer reclassify a tool after it
  was opened.
- Agent sessions and conversations, which are offered reads only, stop trusting a server's word for what a read is.
- The `exports_data` rule closes, for runs, the path ADR 0114 left open: reading a restricted base, then sending it
  out through a connector, now needs a person.
- `plugin-server.schema.json`, `OperationPatch` and the operation DTO change: a `contract-change` PR (S90-10).

## Alternatives rejected

- **MCP's four hints as they are.** They are the server's word, and `idempotentHint` has no reader here.
- **Microsoft's `data_handling` enumeration.** Five values for one choice; an operation can be both destructive and
  external, which one value cannot say.
- **Effects as policy** (`destructive` forcing `approval`). It would be a second place where approvals are decided,
  beside the policy, `human_approval` and ADR 0250's conditions; the suggestion keeps the decision with the person
  and the policy. The one rule an effect enforces, `exports_data` after a restricted read (1), follows the data a
  run holds, as ADR 0114 does, not the operation.
