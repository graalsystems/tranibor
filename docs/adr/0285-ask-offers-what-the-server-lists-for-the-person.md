# 0285 — Ask offers what the server lists for the person

- **Status**: accepted, 2026-12-10; story S63-130; amends
  [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md) (every operation of
  an opened connector is offered, the service decides at the call)
- **Concerns**: `packages/adapters/.../specs.py` (the `mcp` type's `config.lists_per_person`, `_mcp_check`),
  `packages/adapters/.../fakes/mcp.py` (`listed_for`, `listing_status`), `services/broker.py` (`begin_list_as`,
  `list_as`, `_client_of`), `services/ask_person_listing.py` (new), `services/ask_sources.py` (`reach`),
  `config.py` (two settings), `metrics.py` (one series); touches
  [ADR 0254](0254-a-tool-s-definition-is-pinned-whole-and-its-drift-is-looked-for-on-a-schedule.md) (none: a
  listing never brings a definition in)

## Context

ada answers `tools/list` by person: `list_tools` hides the DAR tools (`DAR_READ_TOOLS`, `DAR_WRITE_TOOLS`) from
whoever is not in DAR. The platform discovers a connector once, as the administrator who asked for it, so the
operations it holds are that administrator's view, and since ADR 0282 Ask offers every discovered operation to
everyone. A member outside DAR was offered DAR tools, the model tried them, and ada refused at the call. The
refusal is right (the service decides) but the model wasted a call and told the member about tools they
could not have.

## Decision

1. **Explicit opt-in.** The `mcp` connector type takes `config.lists_per_person` (a boolean, `false` by
   default, validated by `_mcp_check`, shown by the generated settings form). Most servers list the same
   tools to everyone; for them a listing per person is about five round trips for nothing.
2. **The listing is made as the person.** `broker.list_as(session, connector, acting)` takes the steps a call
   takes (the route, the organisation's network bounds, the person's exchanged or consented token, the egress
   allowlist; `_client_of` is shared with `_call`) and sends `initialize` and `tools/list`. Never under the
   connector's own identity (ADR 0135): another mode is refused.
3. **Only names are used.** `ask_sources.reach`, and only `reach` (not `reached_write`: what was proposed stays
   confirmable and the server judges at the call), keeps the operations in force (`held_back` still applies)
   whose **name** the person's listing contains. The operations remain the discovered, pinned ones. A tool the
   person lists that was never discovered is not offered; it is counted in a log line and in
   `tranibor_ask_listing_undiscovered_total` so an administrator discovers the connector again.
4. **Sequential tokens, parallel listings.** Tokens are drawn one after another (they write the secret store,
   on the session); each listing starts as soon as its client exists, holds no session, and is bounded by
   `ask_person_listing_timeout_s` (3 s). The request's transaction is released while they run.
5. **Cache in the process, no messages.** An LRU keyed by `(org_id, connector.id, user_id,
   connector.discovered_at, connector.updated_at)`, kept `ask_person_listing_ttl_s` (600 s); a discovery or an
   edit is a new key on every replica. Only names are kept. There is no Redis in the platform.
6. **Failure modes.** A listing is not a security boundary (the service decides, ADR 0282), so a listing that
   cannot be had fails open:

   | the listing | Ask offers |
   |---|---|
   | the names listed | those, within the operations in force |
   | an empty list | nothing of that connector |
   | 401 or 403 to the person's valid token | nothing of that connector: every call would be refused |
   | no sign-in, no consent (`SignInAgain`, `AccountNotConnected`) | every operation: the first call gives the link to connect |
   | timeout, 5xx, network, no route, an exchange the provider fails | the person's last good listing if under 24 h old, else every operation |

   A failure is kept 60 s so that a down server is not asked every turn; a missing sign-in is not kept.

## Consequences

- Ask stops offering a person tools the server hides from them, for the connectors that declare it.
- **Latency** of a cache miss: about two identity-provider round trips per connector (one after another,
  refresh then exchange) plus the parallel listing. Serving a stale listing while it refreshes is a follow-up.
- A listing that returned nothing because the server is misconfigured hides the connector from that person for
  ten minutes at most.
- **Related finding #3032, not fixed here**: a re-discovery run by a less-privileged administrator does not
  see tools the first one saw, and `apply_listing` deletes those operations. The listing of this ADR narrows
  what the discovery found; it does not widen it.
- Not proven live against the real ada server; the latency of a miss was not measured live.
