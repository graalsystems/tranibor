# 0286 — A connector opened to Ask must refuse an unauthenticated or forged token

- **Status**: accepted, 2026-12-10; story S63-131; builds on
  [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md) (owner decision of
  2026-12-10: "rights are managed in the services that expose the MCP servers") and
  [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)
- **Concerns**: `services/ask_sources.py` (`offer`), `services/mcp_probe.py` (an explicit token),
  `PUT /orgs/{org}/ask/connectors/{name}` (`offerAskConnector`), the page *Administration > Ask*, the fakes of
  the identity provider and of the MCP servers

## Context

ADR 0282 lets Ask offer every operation of an opened connector: the service that exposes the MCP server
decides, per person, what each may do. That holds only if the server really checks who calls it. A server that
lists its tools, or answers, to a request with no token or with a token nobody issued, enforces nothing: the
platform would have removed its own per-operation filter on the strength of a guarantee it never checked.

## Decision

1. **Opening is checked.** When a connector goes from closed to open, the platform asks its server (under the
   connector's egress scope, `initialize` then `tools/list`, never `tools/call`) twice: with **no
   `Authorization` header**, and with a **forged token**: three base64url parts shaped like an RS256 JWT
   (`iss` = the organisation's issuer, `aud` = the connector's exchange audience, `exp` five minutes ahead, a
   random signature), then the same with `alg: none`. A real person's or administrator's token is **never**
   sent: it would hand a live, replayable credential to the server under test.
2. **Verdict.** A refusal is HTTP 401 or 403, or a JSON-RPC error, on `initialize` or `tools/list`. A 2xx
   `tools/list` with at least one tool means the server does not enforce identity: 422
   `identity_not_enforced` with `reason` `unauthenticated_listing` or `forged_token_accepted` (and
   `foreign_audience_accepted`, reserved for the optional probe with a validly signed token for another
   audience, which an operator may switch on later). An empty list passes, with a note in the audit. A network
   error, a timeout or a 5xx is 502 `probe_failed`: nothing is opened (fail closed; the administrator is there
   and retries).
3. **Audited override.** A server that lists publicly and checks rights on each call is a valid design the
   probe cannot tell apart from an open one. The administrator who knows it opens it anyway with
   `accept_open_listing: true` and a `reason` (required, at most 500 characters); the opening is audited as
   `ask.connector.offered` with the override and the reason. Without a reason the request is 422. The override
   never skips a network failure (502): it answers a verdict, not an absence of one.
4. **Audit.** A refusal is audited as `ask.connector.offer_refused` (the reason, what was sent and the HTTP
   status that came back, never a token) and committed before the error is raised, or the 422 would roll it
   back.
5. **Only the opening.** A connector already open is not probed again, and the body of the request is optional:
   a bodyless request stays valid. Re-checking an open connector on a schedule (and withdrawing it when a
   definite failure shows), with the verdict shown in the table, is a later story (it needs a migration and a
   field of `AskConnector`).
6. **Not proven by this**: a server that checks the signature but not the audience, or that lists only to
   some valid callers, passes the probe. The probe lowers the risk, it does not replace the server's own
   review.
7. **A plugin's server (S63-180).** It is asked at its own Service, which the platform wrote when it declared
   the server, and not at an address of the connector's configuration. It must refuse a request without the
   platform's token, which the probe never sends.

## Consequences

- The contract (`offerAskConnector`) gains an optional body `AskConnectorOffer` and two error codes: a
  `contract-change` PR, before the implementation.
- The fakes of the identity provider and of the MCP servers verify the tokens they are given, so a test can
  open a strict server and be refused by an open one.
