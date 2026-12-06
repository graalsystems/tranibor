# 0261 — An MCP server's sign-in is discovered, and the platform registers itself at its authorization server

- **Status**: proposed, 2026-12-02, at the product owner's request of that day (the library of MCP servers:
  "OAuth in one click", the OAuth entries greyed out, the custom server added elsewhere)
- **Concerns**: `services/mcp_probe.py` (new), `services/oauth_registration.py` (new, shared with
  `routers/remote_credentials.py`), `routers/mcp_catalogue.py` (the routes `POST /orgs/{org}/mcp-servers/probe` and
  `POST /orgs/{org}/mcp-servers/oauth-client`, `install_routes`), `services/connected_accounts.py` (the `resource`
  of RFC 8707), `routers/org_connectors.py` (`_discovery_client`), `tranibor_adapters.mcp.client` (`McpError.challenge`,
  `McpTool.title`), the fakes (`FakeMcpServer`, `FakeOAuthProvider`), the console's install drawer; amends
  [ADR 0065](0065-catalogues-of-mcp-servers-and-skills.md) §5 (`needs_oauth` no longer refuses an install) and
  [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md) point 6 (the `user_consent` settings are
  discovered, not typed)

## Context

ADR 0135 point 6 let an `oauth` catalogue entry install for each person's own consent, but only through the API and
with five settings typed by hand: the authorization and token endpoints, a client id an administrator registered at
the vendor beforehand, its secret, the scopes. The console never offered it: 24 of the 113 entries of the shipped
catalogue (Notion, Linear, Asana, Figma, GitLab…) were greyed out "Needs OAuth". Those are the servers people ask for
first.

The MCP authorization specification says how a client finds all of it without a person: the server's 401 names its
protected-resource metadata (RFC 9728), which names its authorization server, whose metadata (RFC 8414, or OpenID
Connect discovery) names its endpoints, its PKCE methods and, usually, a registration endpoint (RFC 7591) where a client
registers itself. The platform already registered itself that way at a remote agent's card (ADR 0062), in code private
to that router. A hosted assistant (claude.ai, ChatGPT) adds a remote server from its URL alone.

## Decision

1. **A server is probed before it is declared.** `POST /orgs/{org}/mcp-servers/probe {url}` (the organisation's
   administrator) calls `initialize` unauthenticated and answers what the server is: `serverInfo` (name, title,
   version, description, website, icons — only `https` addresses and small `data:image/…` values are kept), its tools
   (200 at most, with `readOnlyHint`) when it answers without a credential, and `auth`: `none`, `oauth` when its 401
   leads to an authorization server, `bearer` otherwise. It declares nothing. The console's preview of a custom server
   is built on it.
2. **The sign-in is discovered as the specification says.** The challenge's `resource_metadata`, else the well-known
   address with the server's path, then at its root; the first authorization server listed; its metadata at the
   path-aware RFC 8414 address, then OpenID Connect's two; a document whose `issuer` is not the server asked is not
   read (RFC 8414 §3.3). A server with no resource metadata at all is asked at its own origin, as the 2025-03-26
   revision did. Every endpoint must be `https` (as `user_consent` already required).
3. **PKCE `S256` is required.** An authorization server that does not advertise it is reported (`problem`) and nobody
   is signed in there through the platform, as the specification tells a client.
4. **The platform registers itself.** `POST /orgs/{org}/mcp-servers/oauth-client {url}` registers a public client
   (`token_endpoint_auth_method: none`, PKCE is its proof) whose only redirect is the connected accounts' callback,
   with the challenge's scope (else the resource's) and `offline_access` when offered (a connected account lives on
   its refresh token), and returns the `user_consent` an install takes. A secret the server issues anyway is returned
   this once and sealed by the install (ADR 0058). The registration is audited (`mcp_server.oauth_client_registered`).
   Without a registration endpoint the answer names the redirect URI to register by hand, and the console's
   "Advanced" fields take the client, prefilled with the discovered endpoints.
5. **The token is for that server only.** `user_consent` carries the `resource` (RFC 8707): the authorization and token
   requests (code and refresh) send it.
6. **Every host is the organisation's to open.** The server's host first, then each host the discovery reaches (its
   metadata, its authorization server): a host not open is a 409 `egress_required` naming it, or, with
   `allow_egress`, opened in the same transaction and asked again, each host once.
7. **`needs_oauth` installs directly** when the deployment can carry a person's sign-in: an `https` API address, or a
   loopback one, where an authorization server redirects the person's browser back. Otherwise the entry says why.
8. **A per-person server is discovered as the administrator.** A connector that declares `user_consent` and not
   `service` has no credential of its own: its tools are listed with the administrator's own connected account; with
   none, a 422 says where to connect it (the connector is not marked `error`), as ADR 0135's amendment does for
   `user_exchange`.

## Consequences

- The 24 OAuth entries of the catalogue install from the console: discover, register, install, then each member
  connects their account ("Connect your account" on the entry).
- A custom remote server can be previewed from its URL alone before it is declared (its name, icons, tools, sign-in).
- The DCR code of remote agents and MCP servers is one function; its messages are unchanged.
- Registrations accumulate at the vendor: one per install, never deleted by the platform (RFC 7592 is not
  implemented).

## Alternatives rejected

- **Ask the administrator for the endpoints and a client, as before.** The vendor's documentation is the only source,
  and most vendors expect dynamic registration.
- **Register once per deployment and share the client across organisations.** One organisation's registration would
  name another's consent screen and redirect; a client per install keeps an organisation's sign-in its own.
- **Client ID Metadata Documents** (the 2025-11-25 revision's alternative to DCR): they need the platform to publish
  a document at a URL the authorization server fetches; left for a later decision.
- **Fetch the server's icons in the API and serve them.** The probe hands the console what the server declares; how
  the console shows a third party's image is the library page's decision.
