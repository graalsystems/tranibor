# 0282 — Ask offers every operation of an opened connector, the service that exposes it decides

- **Status**: accepted, 2026-12-10 (owner decision, 2026-12-10: "every operation must be usable on the MCP
  servers for Ask; rights are managed in the services that expose the MCP servers"); story S63-127; amends
  [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md) (points
  3 and 9 to 11: which operations Ask is offered)
- **Concerns**: `services/ask_sources.py` (`reach`, `reached_write`, `_org_operations`, `admin_view`),
  `services/broker.py` (`tools_of_selection`, a new keyword `service_decides`), `services/connectors.py`
  (`held_back`), the setting `TRANIBOR_ASK_SOURCE_TOOL_CAP` (default 96 to 200), the page *Administration ›
  Ask*; touches [ADR 0034](0034-connectors-by-capability.md) (a policy per operation, a discovered tool born
  closed) and [ADR 0254](0254-a-tool-s-definition-is-pinned-whole-and-its-drift-is-looked-for-on-a-schedule.md) (drift)

## Context

ADR 0277 offered Ask only the operations the organisation's policy leaves `allowed`, not restricted to project
groups, not under `approval`. In production every discovered tool is born `forbidden`
(`connector_discovery.apply_listing`, ADR 0034): the `ada` connector (77 operations) gave Ask nothing and
a reporting connector 13 of 61. An administrator would have had to open, one by one, operations of servers that
already decide, per person, what each may do.

Those connectors are called **as the person** (`user_exchange` or `user_consent`, never the connector's own
identity, ADR 0135): the service that exposes the MCP server applies the person's own rights. The
organisation's per-operation policy answers another question (what an agent running under the connector's or
a project's authority may do) and doubled the service's rights for Ask.

## Decision

1. On a connector opened to Ask (`offered_to_ask`, calling as the person), Ask is offered **every operation the
   connector has**. A read is called; a write is a proposal the person confirms, which runs as them
   (S63-121). The organisation's policy (`allowed`, `approval`, `forbidden`), the plugin's `human_approval`
   floor (the person's confirmation of the proposal is the human gesture) and an operation's project
   `groups` no longer filter what Ask offers or runs, nor do the `approval_when` conditions of any level.
2. **Kept**: a plugin server's undeclared tool (ADR 0096); an operation whose definition drifted and holds a
   `pending_definition` stays out until a person reopens it (integrity, not a right, ADR 0254); the
   connector's `user_groups` (ADR 0279); a read-only token's discussion proposes no write; the `exports_data`
   refusal after a restricted read (ADR 0253); the person's identity or consent, never a fallback to the
   connector's; the `selected_projects` lift; the argument constraints and schema checks of the broker.
   ADR 0281's `disabled_operations` belongs to an installation's binding; Ask declares no need and has none,
   so it does not apply.
3. **One rule, one parameter.** `tools_of_selection(..., service_decides=True)` is passed by `ask_sources`
   only (`reach`, and `reached_write` at confirmation), and `connectors.held_back` is the one rule both the
   broker and the administrator's counts (`_org_operations`) use. The broker's `call` never re-checked the
   policy; the gates on the path were the offer (policy, floor, groups) and, on a read, the `approval_when`
   refusal of `answer_session_tool`, which is empty for an Ask tool. Every other agent, assistant, run and
   project keeps the policy exactly as before.
4. `ask_source_tool_cap` defaults to 200 (production opens 161 operations across three connectors).

## Consequences

- An organisation can no longer close one operation for Ask alone: it closes the connector to Ask, restricts it
  by `user_groups`, or asks the service that exposes it to refuse that person. The administrator's page says
  so.
- A write still needs the person's confirmation on a card; a confirmed write runs once, as them.
- Drift still closes an operation, for Ask too.
- Up to 200 tools in a turn: a model may choose worse among many (the reason for ADR 0224's cap) and a
  provider may cap tools per request; not measured live (S63-127).
- Point 11 of ADR 0277 (a per-connector "writes too" switch) is moot: a write is proposed on every opened
  connector.
