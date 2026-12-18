# 0318 — The agent SDK moves to the ACP library 1.x; the wire version stays 1

- **Status**: accepted, 2026-12-17 (finding #2622, from the dependency triage of #2521)
- **Concerns**: `packages/agent-sdk` (`session.py`, `pyproject.toml`), `.github/dependabot.yml`, `uv.lock`
- **Amends**: [0002](0002-acp-as-the-agent-contract.md) (ACP is the agent contract: the library that
  carries it is now 1.x), [0063](0063-agents-written-in-code.md) (the SDK's pin)

## Context

The agent SDK is an ACP agent written with the official `agent-client-protocol` Python library, pinned
exactly (`==0.12.1`). Dependabot proposed 1.1.0 and its CI failed on `ImportError: cannot import name
'start_tool_call' from 'acp'`: the 1.x line dropped the module-level helpers `start_tool_call`,
`update_tool_call` and `update_agent_message_text`. The issue asked whether the wire `PROTOCOL_VERSION`
moves with the library, and what that means for agents already published.

## Findings

Read from the installed wheels of 0.12.1 and 1.1.0:

1. **`acp.PROTOCOL_VERSION` is `1` in both.** The library's major version is the Python API's, not the
   protocol's: ACP's `protocolVersion` is a single integer, and it did not move. `initialize` answers
   `min(requested, PROTOCOL_VERSION)` as before.
2. **The messages the SDK sends are the same on the wire**: `session/update` with `sessionUpdate:
   tool_call`, `tool_call_update` and `agent_message_chunk`, the fields `toolCallId`, `title`, `kind`,
   `status`, `rawInput`, `rawOutput`, and `session/request_permission` with `allow_once` / `reject_once`
   options. The schema models the helpers built (`ToolCallStart`, `ToolCallProgress`, `AgentMessageChunk`)
   still exist in `acp.schema`, with snake_case constructor names (`populate_by_name`) and camelCase
   aliases on the wire. `AllowedOutcome`, `DeniedOutcome`, `RequestPermissionResponse`,
   `PermissionOption`, `ToolCallUpdate`, `PromptResponse`, `RequestError` and `run_agent` are unchanged.
3. The runner does not depend on the library: `tranibor_runner.acp` is its own JSON-RPC client, and it
   negotiates `protocolVersion` 1.

## Decision

1. `packages/agent-sdk` pins `agent-client-protocol==1.1.0` and builds its three notifications from the
   schema models itself (`RunSession.say`, `guarded`, `_report`), instead of the removed helpers: they were
   one-line constructors, so nothing is lost.
2. **No wire change, so no compatibility break.** An agent built on the SDK of an earlier release, on 0.x
   of the library, and one built on this release speak the same ACP version 1 and the same messages: a
   runner of either side reads the other. Published agents need no rebuild for this change; they get the
   library's new version when their SDK does.
3. The Dependabot rule that ignored the library's major versions is removed. Majors of the library stay
   pinned exactly and are bumped by a PR whose CI runs the SDK's tests and the `conformance-backends` job.
4. `packages/agent-sdk/tests/test_acp_wire.py` pins what a runner relies on: the integer version and the
   JSON shape of the three notifications. If a later library release changes either, that test, not a
   deployed runner, is the first to say so.

## Consequences

- A future ACP protocol version 2 (a change of `PROTOCOL_VERSION`) would be a different decision: the
  runner and the SDK negotiate by `min()`, so a runner on 1 would still reach an agent that answers 1, and
  that case gets its own ADR.
- Not proved here: a third-party ACP agent or client built on another library (only the SDK's agents and
  the runner's own client are exercised).
