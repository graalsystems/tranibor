# 0279 — A connector is managed and used by the groups the organisation names

- **Status**: accepted, 2026-12-09 (the owner's request of the same day, about the `dns-ovh` connector: "a
  group `infrastructure-admins`, Vincent and Hany, configures it and uses it, nobody else"); story
  OR-1209-03. Two points are the owner's to confirm, marked **to confirm**.
- **Concerns**: two new columns `org_connectors.manager_groups` and `org_connectors.user_groups`,
  `services/org_connector_access.py` (`may_manage`, `require_connector_manager`, `may_use`), a new service
  `services/connector_persons.py`, `routers/org_connectors.py`, `services/broker.py` (`tools_of_selection`,
  `broker_tools`), `services/agent_reach.py`, `services/agent_sessions.py` (`session_tools`),
  `services/conversation_needs.py`, `services/conversation_toolset.py`, `services/ask_sources.py`
  (`reach_tools`, `admin_view`, `person_sources`), the contract (`OrgConnector`, `OrgConnectorUpdate` and
  `AskConnector` gain fields, additive, `contract-change`); extends
  [ADR 0074](0074-catalogue-rights.md) (who decides what a connector reaches),
  [ADR 0160](0160-groups-belong-to-the-organisation.md) (the groups the lists name) and
  [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md) (Ask's
  reach)

## Context

Every write route of an organisation connector asks for `tools:grant`, that is, an organisation
administrator. Nothing says who may configure one particular connector, and nothing says who may use its
tools: an operation's `groups` are *project* groups (a run's project), and the broker has no person in scope.
`dns-ovh` needs both: the infrastructure team configures it and its runs use it, and the rest of the
organisation must not reach it. Who *approves* its writes already has an answer (`approver_group`, ADR 0052),
and which projects reach it too (`selected_projects`, ADR 0074).

## Decision

1. **Managers.** `org_connectors.manager_groups` is a list of group slugs (default empty). A member of one of
   them may, on **that** connector, change its configuration, type or clear its secrets, edit its
   description and run its discovery. The organisation's administrator keeps everything that decides who
   reaches it or what it may do: its availability, **both lists**, the hosts it opens in the egress
   allowlist (`allow_egress`), its deletion, its operations' policies (the second lock, ADR 0014), and a key
   the deployment holds (`env:` references stay a platform administrator's). Widening who configures does not
   widen what a configuration may reach.
2. **Users.** `org_connectors.user_groups` is a list of group slugs (default empty, meaning everyone, as
   before). When it is not empty, the connector's tools are offered only to a run or a discussion acting for
   a member of one of those groups. **No person, no tool**: a run with nobody behind it, or whose person has
   no account or is not a member of the organisation, is not offered the connector (fail closed), and the
   run's reach report says why (`restricted to the groups …`). An organisation administrator is not a member
   by being one: the list names who uses, and an administrator who must use it joins the group.
3. **Who the person is.** A run acts for the person `knowledge.on_behalf.acts_for_item` names (the accepted
   responsible person, else the initiator, ADR 0248); a discussion acts for its user
   (`AgentSessionRecord.user_id`). The groups are read for the organisation with `groups_for_org` from the
   identity provider's claim and the organisation's table (ADR 0160). The filter is the broker's own
   (`tools_of_selection(person=…)`), so it covers a named connector, a profile entry, a bound need, a
   session's tools and Ask's reach alike, and a tool a run lists is the tool a call finds.
4. **Names, not rows.** A list holds slugs, as `approver_group` and an assistant's audience do, so that a group
   carried by the identity provider counts as one of the organisation's table. A deleted group closes access
   rather than opening it: its members are no longer found in it, and a non-empty list that matches nobody
   offers the connector to nobody.
5. **Ask.** A connector opened to Ask (ADR 0277) and restricted to groups is offered to the discussions of
   its members only. The member's sources list (`GET /me/conversations/sources`) omits a source the person
   may not use; the administrator's table (`GET /orgs/{org}/ask/connectors`) names the groups a connector is
   restricted to (`user_groups`).
6. **Audited.** A change to either list is recorded as `org.connector.groups`, with both lists before and
   after. Saying the same thing again records nothing. Configuration by a manager is audited as the
   administrator's is (`org.connector.update`, `connector.secret.*`), under the manager's own identity.

It does not decide who may *read* the connector (every member still does, and sees the lists), a person-level
group on an operation, or who approves a write (`approver_group`, unchanged). Changing only the lists or the
description of a connector no longer re-checks its configuration, resets its state or rolls a plugin's
server.

## Consequences

- A group of the identity provider that nobody in the organisation carries is accepted in a list and offers
  nothing; the console lists the organisation's own groups as suggestions only.
- **To confirm**: that "use" also hides the tools from that person's discussions (this decision does), and
  that the operations' policies stay with the administrator.
- The two heads Alembic found on main (a work item's change set and the connector's last discovery) are
  joined by this revision's migration.
