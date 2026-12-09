# 0277 — Ask uses the MCP servers an administrator opens to it, each member as themselves

- **Status**: accepted, 2026-12-09 (the owner's request of the same day: "the conversations have no access
  to the MCP servers; find a way for every member to connect to them so they can be used in the
  conversations, notably to prepare a product's tickets"); stories S63-117 to S63-121. Two decisions in it
  are the product owner's to confirm, marked **to confirm** below.
- **Concerns**: a new column `org_connectors.offered_to_ask`, a new service `services/ask_sources.py`,
  `services/conversation_toolset.py` (`turn_toolset`), `services/identity_exchange.py` (`SignInAgain`),
  `services/broker.py` (`_client_for`), `services/connected_accounts.py` (`begin` for a `user_exchange`
  connector), the routes `GET /orgs/{org}/ask/connectors`, `PUT` and `DELETE
  /orgs/{org}/ask/connectors/{name}` and `GET /me/conversations/sources` (additive, `contract-change`), the
  setting `TRANIBOR_ASK_SOURCE_TOOL_CAP`, the `ask` plugin's instructions (0.3.5); amends
  [ADR 0133](0133-a-plugin-ships-an-assistant-an-organisation-installs-it-for-an-audience.md) §2 (an
  assistant's tools come only from its needs),
  [ADR 0236](0236-every-member-can-ask-a-house-assistant-installed-started.md) (the house assistant declares
  no business vocabulary: it still does not, the reach is a platform rule),
  [ADR 0238](0238-the-house-assistant-reads-what-its-person-may-read-and-the-web-when-allowed.md) (what
  the house assistant reads now includes the connectors an administrator opens),
  [ADR 0074](0074-catalogue-rights.md) (`selected_projects` availability is lifted for Ask's discussions on
  an opened connector), [ADR 0127](0127-an-agent-is-a-closed-set.md) (a conversation turn's tools) and
  [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md) (a missing sign-in token becomes a
  connection to make); keeps
  [ADR 0271](0271-an-administrator-administers-through-the-mcp-door-under-a-scope-of-its-own.md) §6 (opening
  a connector lifts an availability, so no `admin_*` tool does it)

## Context

A member asked Ask, the house assistant, about the group's finances. Ask answered that it has no
Insights360 tool. It was right, and nothing could be done about it:

1. Ask declares no need (`plugins/ask/assistants/ask.yaml`) and its agent names no MCP server
   (`plugins/ask/agents/ask.yaml`). A turn's MCP tools come from only two places, the assistant's bound
   needs and the agent spec's `mcp_servers` (`turn_toolset`); for Ask both are empty.
2. A binding cannot fix it. A binding is keyed by a need the manifest declares, a need lists fixed
   operation names, and the house assistant carries no business vocabulary (ADR 0133 §7, ADR 0236).
3. `selected_projects` connectors, which is what the group's internal servers (insights360, ophelie, ada)
   are, are dropped by the broker in a personal space, where a discussion runs and which no administrator
   ever selects.
4. Without a binding the identity falls back to the connector's own service identity, and these servers
   declare only `user_exchange`: a service call cannot succeed, and must not (ADR 0135).

The use that matters is the one the owner named: preparing a product's tickets means reading the
tracker's and the knowledge tools' own data, as the person, in the conversation.

## Decision

1. **A platform rule, opt-in per connector.** An organisation administrator **opens** an MCP connector to
   Ask (`org_connectors.offered_to_ask`). Every installation of the house assistant (plugin and assistant
   of `ask_install`) is then offered, at every turn, that connector's operations, named
   `<connector>__<operation>`. Nothing is declared in the `ask` manifest, so the rule applies whatever Ask
   version is installed and the manifest schema does not change.
2. **Reads only, under the organisation's policy.** Only operations the organisation's policy leaves
   `allowed` and that are not writes are offered. An operation under `approval`, `forbidden`, or restricted
   to project groups (a personal space has none) is not. Opening a connector lifts its `selected_projects`
   availability for Ask's discussions, as the S63-89 binding lift does; it is therefore the
   `SET_AVAILABILITY` gesture (ADR 0074), which only an organisation administrator holds.
3. **Always as the person.** A connector is offerable only if it calls as the person: `user_consent`
   (complete consent settings) or `user_exchange` (an audience declared). Service-only connectors,
   `mcp-outpost` and `mcp-gateway` connectors and non-MCP connectors are not offerable (a 422
   `not_offerable` with the reason); the administrator page shows them with it. There is never a fallback
   to the connector's own identity.
4. **Connecting.** `user_consent` uses the existing connected-accounts flow, unchanged. `user_exchange`
   draws on the refresh token sealed at sign-in; when it is missing or expired (`SignInAgain`, a
   subclass of `IdentityUnavailable`) the broker answers `account_not_connected` with a connect URL
   instead of a bare `identity_unavailable`, and `POST /me/connected-accounts/{connector}/connect`
   returns the platform's own sign-in URL, which redirects back to the console. An exchange the identity
   provider refuses stays `identity_unavailable`: that is a rights decision, not a missing connection. A
   delegation's missing offline token is not turned into a link (it is the delegator's, not the
   caller's).
5. **A cap.** At most `TRANIBOR_ASK_SOURCE_TOOL_CAP` source tools per turn (default 96, so that the total
   stays below 128 with Ask's own tools), taken round-robin across connectors, connectors and operations
   in name order. Left out, and named on the administrator page: tools beyond the cap, names longer than
   64 characters or outside `[A-Za-z0-9_-]`, and names that collide with a tool of the turn.
6. **Visibility.** A member sees, in the composer, which sources Ask can use and which need a connection
   (`GET /me/conversations/sources`, no token is drawn to answer it); an administrator sees every MCP
   connector, why one is not offerable and what was left out. Opening and withdrawing are audited
   (`ask.connector.offered`, `ask.connector.withdrawn`).
7. **Booking is unchanged.** Every call goes through `answer_session_tool`: ledger line, `tool.called`
   with `as: person:<sub>`, the per-turn cap, the injection guard, egress and network policy.
8. **A source read does not taint the discussion** (**to confirm** with the product owner). By analogy
   with a base that is not restricted under `reach: person` (ADR 0238 §1), a read through an opened
   connector leaves `tainted_restricted` unchanged, so web search stays available in the same
   discussion. The risk is that text from a source (a ticket's body) is an injection vector; the existing
   guard is the only protection. The possible follow-up: a connector marked restricted taints.
9. **Phase 2, writes (S63-121), future.** A reached connector's `allowed` write operations offered as
    inline proposals the person confirms, run as the person through `conversation_actions`. An operation
    under `approval` stays out. Until then, "preparing a product's tickets" works as: Ask reads the
    tracker and knowledge as the member, and the existing `propose_work_item` card files them.

## Rejected alternatives

- **Bindings or needs on Ask.** A need names fixed operations and Ask may carry no business vocabulary
  (ADR 0133 §7).
- **A manifest value `tools: [{reach: person}]`.** A contract change on `assistant.schema.json`, and an
  older Ask would get nothing, as happened with 0.3.2.
- **Opt-out.** Every new server would reach every member's discussion without anyone seeing it.
- **A shared service identity.** Every member would read with the bot's rights.
- **Meta-tools that search for tools.** Worth doing if the cap starts to cut useful tools.
- **Reach per audience.** Later, through several Ask installations.
- **No contract change** (admins open connectors only through the MCP admin door). Rejected: the console
  would have no gesture for either side, and ADR 0271 §6 keeps an availability change out of the door.

## Consequences

- Opening Insights360 to Ask lets every member's discussion ask it questions, each answered under that
  member's own rights on the server; the server's refusals reach the person as refusals, not as absences.
- A refresh token dies with the SSO session, so `user_exchange` will often answer "sign in again"; the
  link handles it. Adding `offline_access` to the sign-in scopes is an operations decision.
- The sign-in branch that does not seal the refresh token (a per-organisation provider) cannot serve
  `user_exchange` at all; that is a separate finding.
- Tool count and token cost grow with the connectors opened; the cap and the per-conversation budget bound
  them.
- A connector's tools Ask offers are the ones the organisation has already classified: closing an
  operation in the policy closes it for Ask too.
