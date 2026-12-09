# 0278 — A plugin server may ask each member for a secret of their own

- **Status**: accepted, 2026-12-09 (the product owner's decision of the same day: BoondManager gives each
  member an API user token of their own, while the organisation's `client_token` and `client_key` stay the
  organisation's; everything specific to Boond stays in the plugin, the core gains one generic mechanism)
- **Concerns**: `packages/contracts` (`plugin-server.schema.json` gains `member_secret_fields`;
  `openapi.yaml` gains five routes and `OrgConnectorServer.member_secret_fields`; `contract-change`),
  `packages/core` (`plugins`, the load-time checks), `apps/api` (`services/member_secrets.py`,
  `routers/member_secrets.py`, `services/plugin_servers.py` `plugin_client` / `connector_client`,
  `services/broker.py` `_client_for`, `effects.py`), `apps/web` (My account, the connector's page),
  `docs/plugins.md`, `docs/security.md`
- **Builds on**: [ADR 0058](0058-connector-secrets-are-write-only-values.md) (a secret is a write-only,
  sealed value), [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md) (a plugin's
  server), [ADR 0107](0107-an-agent-acts-under-an-identity.md) and
  [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md) (a call may carry a person),
  [ADR 0161](0161-a-member-links-their-forge-accounts.md) and
  [ADR 0273](0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md) (a member's
  own accounts, in My account), [ADR 0226](0226-the-former-name-leaves-every-layer-wire-included.md) (the
  former names leave; a new header has none)

## Context

A plugin server's `secret_fields` (ADR 0058, ADR 0096) are the organisation's: one value per connector, typed
by an administrator, delivered to the server's pod. Some sources do not work that way. BoondManager signs a
call with the organisation's client token and key, **and** with an API user token that belongs to one member:
the source decides what that member may read from that token. The three identity modes of ADR 0135 do not
fit: `user_exchange` needs a source that trusts the identity provider, and `user_consent` needs an OAuth
authorization server. A member's API token is neither; it is a secret the member holds and types once.

The platform must not know anything about Boond. It needs one generic thing: a way for a server to say "I
need this secret from each member", a place where the member types it, and a rule for when it travels.

## Decision

1. **A server declares the secrets it asks of each member.** `plugin-server.schema.json` gains an optional
   `member_secret_fields`: a list of `{name, title, description?}`, `name` as a `secret_fields` name
   (`^[a-z][a-z0-9_]{0,63}$`), `title` at most 100 characters (what the console labels the field with),
   `description` at most 500 (where to find the value). At most 8. The load of a plugin refuses a name
   declared twice, a name that is also a `secret_fields` name or a `config_schema` property (one name, one
   meaning), and `_server_token`. The declaration is copied to the connector with the server's other fields
   (`plugin_server.member_secret_fields`) and the connector's console view carries it
   (`OrgConnectorServer.member_secret_fields`). Absent or empty: nothing below applies, and a server
   written before this ADR behaves as it did.
2. **A member types it in My account, next to their linked accounts**, as "a secret for connector X"
   (`PUT /me/connector-secrets/{connector}/{field}?org=`). The value is sealed in the existing store (ADR
   0058), under `user/<user_id>/member/<connector>/<field>` in the organisation's namespace: no new table,
   no new key, the shredding of an organisation's secrets covers it. It is **never read back**: no route
   returns it, and `GET /me/connector-secrets` says only, per field, whether it is set and when it was
   last replaced. The member replaces it by writing again and deletes it with `DELETE` on the same path.
   A field the connector's server does not declare is a 404; a value is 1 to 4096 characters of printable
   ASCII with no space at either end (it travels in a header: a line break would be a second header), else 422.
3. **Writing needs a person, freshly authenticated.** The write and the delete are refused (403) to an API
   token, a machine, an outpost and a run: only a console session, an embedded component or a developer
   surface writes it (`decision_session.require_person_session`, ADR 0154 §7). The write needs an authentication less than
   15 minutes old (`freshness.require_fresh_authentication`, 401 `step_up_required`), as the approval of a
   decision does: a workstation left open must not let someone else swap the token under which the owner's
   reads are made. The member's own delete does not need it (deleting a secret never reveals one).
4. **An administrator sees that a member has one, never the value.** `GET
   /orgs/{org}/connectors/{name}/member-secrets` (`tools:grant`, as the connector's other administration) lists the declared fields and, per
   member who has set at least one, which fields and when. `DELETE
   /orgs/{org}/connectors/{name}/member-secrets/{user_id}/{field}` removes it (an administrator who leaves
   a member's token in place after the member left, or a token that leaked). An administrator cannot write
   one for a member. Every write and delete is audited (`member_secret.set`, `member_secret.delete`,
   `member_secret.admin_delete`) with the organisation, the connector, the field and the member, never a value.
5. **A call carries the member's values, for that call only.** When the platform calls a plugin's server
   that declares `member_secret_fields`, and **a person stands behind the call**, it sends each field the
   person has set in `X-Tranibor-Member-Secret-<field>` (the field's underscores written as hyphens: a
   proxy drops a header name with an underscore), next to the platform's token, which still authenticates the
   platform to the server. There is **no** `X-Choregos-` twin: ADR 0226's window exists for the headers that
   were read before the rename, no plugin server ever read a former name of this one, and the ratchet of
   `tests/docs/test_former_name.py` counts a new one as a regression. A person stands behind a call when:
   - the call is made in `user_exchange` or `user_consent` (ADR 0135): the person of the `Acting`;
   - a conversation calls a tool in `service` mode: the person of the conversation (the server then has the
     organisation's secrets and the member's);
   - a run or a governed action was started by a person (`person:<email>` or `mcp:<email>` in
     `initiated_by`, ADR 0077 §2), who is a member of the connector's organisation.
   A call with no person (a schedule, a trigger, a tracker event, a machine, a `subscriber:` start, a
   discovery, a health check) sends **nothing**; a person who has set nothing sends nothing; a field is sent
   only if declared. The platform never substitutes another member's value, the organisation's, or a
   default. The server decides: Boond's plugin answers `not linked` and says where to link.
   A connector reached through the organisation's MCP gateway or an outpost is not a plugin's server and
   sends none.
6. **The value is handled as a secret from end to end.** Opened from the store only to build that call's
   headers; registered with `tranibor_core.redaction.remember_secret` so that an error that quotes it is
   masked; never put in the model's context, a tool result, a log line, a run's environment or an event;
   the request headers are not logged by the MCP client. The audit of the call (the `TOOL_CALLED` event of a
   conversation or of a run) names the **fields** sent (`member_secrets: [<field>, ...]`), never a value.
7. **The console says what is asked and what is set.** `GET /me/connector-secrets` lists, for each of the
   caller's organisations, the connectors whose server declares fields, with each field's title,
   description, and `set`/`updated_at`; My account shows it and a connector with a field not yet set is
   marked, so a member knows why a source answered `not linked`. An agent's call that fails for want of the
   secret surfaces the **server's own error text** to the agent and the person (the server knows what is
   missing and where to link it); the platform adds no message of its own, since only the server knows
   whether it needed the value.
8. **Not decided here.** A rotation reminder or expiry; a value shared by a team; validating the value
   against the source at write time (only the server can, and would need a new call to it); the same
   mechanism for a connector that is not a plugin's server; delivering the value in a request body.

## Alternatives rejected

- **A kind of connected account (`connected_accounts`).** It means an OAuth consent whose refresh token the
  platform exchanges; a pasted token has no exchange, no expiry the platform can read, no revocation at the
  source. Overloading the table would make every reader of `connected_accounts` check a mode that is not an
  identity mode.
- **A new table `member_secrets`.** The store already seals, versions, scopes by organisation, and is
  shredded with it; a second table would repeat the key hierarchy for one more name pattern.
- **The member's token in the organisation's configuration.** It would be a secret of the organisation:
  every administrator's write path, every member's reach through one value, and an organisation-wide
  identity for a source that bills and authorises by person.
- **A body argument the agent fills.** The value would go through the model's context.
- **Sending the secret to a call without a person, from the connector's owner.** A schedule would then read
  as someone who is not there.
