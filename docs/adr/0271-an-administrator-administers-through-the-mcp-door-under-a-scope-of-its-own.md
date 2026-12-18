# 0271 — An administrator administers through the MCP door, under a scope of its own

- **Status**: accepted, 2026-12-09 (proposed 2026-12-06), as written: agents keep no admin tool, the second administrator and the 0231 boundary stay; amended 2026-12-16 (point 1, when the door announces the scope)
- **Concerns**: the MCP door (`mcp/admin_tools.py`, `mcp/tools.py` `announced_tools`, `mcp/caller.py`,
  `mcp/oauth.py`), the `TokenScope` contract (`openapi.yaml`, `mcp:admin`), `docs/integrations.md`,
  `docs/security.md`, `docs/usage.md`; applies [ADR 0030](0030-an-mcp-door-for-external-clients.md) points 3 and 5
  and [ADR 0163](0163-a-client-prepares-a-person-s-decision-the-person-decides.md) (the audit names the channel);
  keeps [ADR 0231](0231-a-source-the-operator-trusts-lets-one-administrator-install-its-plugins-that-bring-a-server.md) out of the door;
  builds on [ADR 0050](0050-skill-supply-chain-gate.md) and [ADR 0139](0139-an-assistant-through-the-mcp-door-and-an-embedded-component.md)

## Context

An organisation's administrator already does, in the console and over REST, the work of running the
platform: install, upgrade and remove plugins, create and configure a plugin's server instances, configure the
organisation's connectors, set the policy ceiling, change who holds which role. They now want to do the same
from the client they work in (Claude Code, an assistant reached from claude.ai), and to ask it questions
("what plugin is behind on its version, who approved the last install?").

The door was built for the opposite: it reads, opens work items and drafts a decision. Nothing on it
administers, and `mcp:write` cannot be the scope that opens administration: a token minted to open work items
for a team must not also hold the means to widen a ceiling.

## Decision

1. **A scope of its own, `mcp:admin`**, distinct from `mcp:write`, listed in `scopes_supported`, minted from
   My account, the CLI (`--scope mcp:admin`) or granted by the identity provider. It adds tools; it takes none
   away and it implies neither of the others.
2. **The tools exist only for a person who administers.** `admin_*` tools are announced when the token carries
   `mcp:admin` AND the principal is `org_admin` of at least one organisation, on the root door (not a project's
   `/mcp/projects/{P}`, not a project-bound token, not an assistant's connector). Anyone else does not see them,
   and calling one answers -32602 like an unknown tool (ADR 0030 point 3). Every tool takes the organisation's
   slug; one the person does not administer is refused with the words used for one that does not exist.
   **No agent, machine account, outpost or run ever holds them** (a token attached to an agent, a `machine`
   principal and an outpost are all refused by `administered`): the first release is conservative, and nothing
   in it needs them.
3. **Reads** (not counted as writes): installed plugins and the updates offered, plugin profiles, a server's
   instances and their state, the organisation's connectors (configuration, never secrets or their references),
   plugin requests waiting for a second administrator, members and roles, the policy ceiling, the organisation's
   recent audit entries.
4. **Writes run the REST route's own function**, as the person, in a savepoint: plugin install, upgrade and
   uninstall; server instance create and delete; a connector's non-secret configuration, description and
   `allow_egress`; the policy ceiling; a member's role. The rights check, validation, errors, services and
   audit rows are the route's; the door adds one `mcp.admin.write` row (the channel, the client, the agent) and
   the usual `mcp.call` row, so each write counts in the day's budget (ADR 0163 point 4). A refusal leaves
   nothing, not even the door's row.
5. **The second administrator stays.** An install or upgrade that needs one returns the pending approval, its
   reason and the console link (`pending_approval`, no success wording). **The ADR 0231 waiver does not apply
   to the door**: the handlers get settings with `legacy_decision_routes` emptied, and the door's principal is
   not a person's session anyway.
6. **What never goes through a model**, each refused with the console link and a reason the model can relay:
   - a secret's value or reference (any argument whose key names a secret, a password, a token or a key);
   - approving a second person's request: no tool exists, it is a decision;
   - removing the policy ceiling (it lifts every cap at once; setting or tightening it is allowed);
   - granting `org_admin`, changing an administrator's role (so a last administrator cannot be demoted here,
     where the REST route has no such guard), and inviting someone unknown to the organisation;
   - a connector's `availability`, and anything platform-wide: no tool in this release is platform-scoped.
7. **Descriptions are English, schemas strict** (`additionalProperties: false`, patterns of the REST contract),
   and every tool says in its description what it will not do.

## Alternatives considered

- *`mcp:write` plus the role.* Rejected: a token minted for the team's work items would silently gain the means
  to administer for whoever happens to be an administrator.
- *Re-implementing the operations as door-local services.* Rejected: two sets of rules to keep identical. The
  route functions are plain async functions; the door calls them, so a rule changed there changes here.
  Nothing outside `routers/` imports a router (ADR 0099), so `routers/mcp_admin_routes.py` registers the four
  route modules with the door at start-up.
- *Letting the door approve the second administrator's request.* Rejected: ADR 0030 point 5 (the client never
  decides) and ADR 0231 (the waiver is a person's gesture).
- *Agents with the tools.* Deferred: it needs the agent's version to name them (ADR 0033) and a way to bound
  them per organisation; nothing asks for it yet.

## Consequences

- A token with `mcp:admin` is as sensitive as an administrator's session on the operations it names: My account
  and the CLI describe it so, and its default expiry applies.
- A client reaches administration through OAuth only if the identity provider grants `mcp:admin`; one that
  grants nothing still gets `mcp:read`.
- The audit answers "through which client": `mcp.admin.write` carries the tool, the client and the arguments'
  names (never secret values: none are accepted).
- Proved: announcement and -32602, each write through the service and audited, secrets refused, pending path,
  waiver closed. Not proved here: a real identity provider granting the scope. The web token card names an
  `mcp:admin` token as one that administers the organisation (`shell.tokensCard.scopeMcpAdmin`).

## Amendment, 2026-12-16: the door announces `mcp:admin` only when the operator says the identity provider grants it

Point 1 listed `mcp:admin` in `scopes_supported` on every instance. What "not proved here" left open happened: a
client asks for every scope announced, and Keycloak refuses the whole request for one the realm does not know. On
an instance whose realm had `mcp:read` and `mcp:write` only, nobody could sign in any more: `invalid_scope` from
Claude Code, `insufficient_scope` when claude.ai registered itself.

`scopes_supported` is now `mcp:read` and `mcp:write`; `TRANIBOR_MCP_OAUTH_ADMIN_SCOPE` (chart
`global.mcp.oauth.adminScope`, off by default) adds `mcp:admin`. Off also suits least privilege: with the scope
announced, every administrator's client asks for the administration tools, wanted or not. The setting changes the
announcement only: a token that carries `mcp:admin`, minted here or granted by the identity provider, opens the
tools as before.
