# 0281 — An installed assistant narrows the operations it calls on a connector

- **Status**: accepted, 2026-12-10 (owner decision, 2026-12-10: "an administrator can narrow, for ONE
  installed assistant, the operations it may call on a bound connector — restriction only, never wider than
  the connector's own rule"); story OR-1210-assistant-operations.
- **Concerns**: a new column `assistant_tool_bindings.disabled_operations`,
  `services/assistants.py` (`set_disabled_operations`, the readiness), `services/conversation_needs.py`
  (`_reached_needs`), `services/assistant_tasks.py` (`read_operation`), `services/assistant_reach.py`
  (`closed_operations`), `services/assistant_sources.py` (`needs_for`), `routers/assistants.py`, the
  contract (a new path `setAssistantNeedOperations`, a new schema `AssistantNeedOperations`;
  `AssistantBinding` and `AssistantNeedOperation` gain a field, additive, `contract-change`), the console's
  card *Sources and operations* and the assistant's *Sources* tab; extends
  [ADR 0133](0133-a-plugin-ships-an-assistant-an-organisation-installs-it-for-an-audience.md) (an installation
  binds needs to connectors) and [ADR 0034](0034-connectors-by-capability.md) (a policy per operation, a
  discovered tool born closed)

## Context

The rule of a connector's operation (`ConnectorOperation.policy`: allowed, on approval, forbidden) is the
connector's, shared by every agent and assistant that uses it. An assistant's need is bound to a connector and
copies the manifest's operations (`assistant_tool_bindings.operations`); nothing let an organisation say that
one assistant must not call one of them while another assistant, or a plain agent, still may. OR-1204-21 left
it as "does not prove: an operation narrowed for ONE installation". The only per-installation gesture was
switching an optional need off as a whole.

## Decision

1. **What is stored.** Each binding keeps `disabled_operations`, a JSON list of the manifest's operations of
   the need switched off for that installation (default empty). The switched-off ones are stored, not the
   allowed ones: an operation a new version of the manifest adds is on by default. That is safe because the
   connector's rule still gates it, and an operation discovered on a connector starts `forbidden`
   (`connector_discovery`), so a new operation is callable only once an administrator opened it on the
   connector *and* nobody switched it off here (ADR 0034). Storing the allowed ones would have silently dropped every
   operation a plugin upgrade adds, which a binding never did before.
2. **Who.** `PUT /orgs/{org}/assistants/{slug}/bindings/{need}/operations` with `{"disabled": [...]}`, the
   whole list (empty switches all back on), asks for what binding a need asks for: `assistant:manage` on the
   installation (the organisation's administrator and the installation's owner groups). Narrowing is a
   restriction of what the installation already reaches, strictly less than switching an optional need off,
   which the owners already do. An operation the need's manifest does not declare, or a need not bound yet,
   is refused (422) and nothing changes. Audited as `assistant.operations` (the new list and the previous).
3. **Where it is enforced.** In `conversation_needs._reached_needs`, the one place where an installation's
   bindings become `<need>__<operation>` tools: after the broker has applied the connector's rule
   (`tools_of_selection`), a switched-off operation is dropped. Everything an assistant calls through a need
   goes there: a discussion's read tools (`need_tools`), its proposable writes (`write_tools`, inline and
   governed), the previews, a task step's tools (`task_need_tools`), and the confirmation of a proposal made
   before, which reads the proposable writes again and refuses `not_available`. A task's own read (a poll's
   operation, `assistant_tasks.read_operation`) refuses a switched-off operation before calling. The same
   connector reached by another binding, another assistant or an agent naming the connector is not filtered.
4. **The connector's rule wins.** The filter only removes tools; nothing adds one back. An operation the
   connector forbids, restricts to groups or does not serve stays out whatever the list says; the console
   shows its box disabled.
5. **What reads it.** The assistant's *Sources* tab (`needs_for`) marks a switched-off operation
   `disabled: true` and `available: false`; the installation's DTO lists `disabled_operations` per binding.
   The readiness (`closed_operations`) no longer counts an operation switched off here as one the
   installation misses: an organisation that keeps an operation forbidden on the connector can switch it off
   for an assistant that does not need it, and the installation becomes `ready`.

## Consequences

- A binding still requires its connector to serve every operation the manifest declares
  (`binding_problems`), switched off or not: narrowing is about calls, not about which connector fits.
- A governed action already proposed and waiting in the console is decided there as before; switching its
  operation off afterwards does not withdraw it (the console's approver decides it, and the connector's rule
  still judges it when run).
- Ask's reach of connectors opened to it (ADR 0277) has no binding and is not narrowed by this.
- The downgrade drops the column: every installation then calls what the connector's rule allows again.
