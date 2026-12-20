# 0336 — A deployment may let a person's client take their decision at the door

- **Status**: proposed, 2026-12-19 (asked for by the product owner on 2026-12-19, for an operator's production instance)
- **Concerns**: the MCP door (`mcp/tools.py`: `take_decision`, `instructions()`; `mcp/transport.py`), the
  decision route (`routers/workitems.py` `post_decision`, unchanged); amends [ADR 0030](0030-an-mcp-door-for-external-clients.md)
  point 5 and [ADR 0163](0163-a-client-prepares-a-person-s-decision-the-person-decides.md) point 2 and its
  Amendment 1 point 4, for a deployment that opts in; builds on [ADR 0154](0154-the-terminal-is-a-surface-of-the-platform.md) §7

## Context

ADR 0163 lets a person's client prepare their decision and leaves the decision to the person, in the console,
freshly signed in. On a project with dozens of findings, the person read the drafts, agreed with them, and
asked their client to take them: "approve the ones that are fine, I want it to move". Each decision then
cost a click, a re-authentication and a page per work item, for decisions already reviewed.

A deployment can already let an API token decide: `TRANIBOR_LEGACY_DECISION_ROUTES` naming `post_decision`
opens `POST /work-items/{id}/decisions` to a token, with the route's rank, addressee, gesture and audit
checks, and only the person's fresh session waived. The CLI then decides; the MCP door did not.

## Decision

1. **Only where the deployment opens the route.** The door offers `take_decision` only when
   `TRANIBOR_LEGACY_DECISION_ROUTES` names `post_decision`. Anywhere else, ADR 0030 point 5 and ADR 0163
   stand unchanged: no tool decides, and the door's instructions forbid deciding.
2. **The route itself decides.** `take_decision(work_item, request_id?, kind, answer?, reason?, values?,
   transition_id?, granted_paths?, attested?)` calls `post_decision` with the caller's principal: the same request
   lookup (the one named, else the one the console shows), rank (`item:decide`), addressee (ADR 0153),
   gesture policy, decision ledger, audit and delivery to the interpreter. There is no second decision path.
3. **An attestation only on the person's word.** A task that asks for an attestation ("I have read the
   specification") is sent with `attested: true` only when the client passes `attested`, which the tool
   tells it to do only when the person told it to attest in their name; otherwise the route refuses it and
   the task stays the person's. The decision's audit carries `canal: mcp` and the token's name, so an
   attestation made through a client is told apart from one ticked in the console. The person asked for
   this on 2026-12-19: specifications their client reviewed and they delegated are approved without a page
   per work item.
4. **The guards of a write.** `mcp:write` and `item:decide`, like `draft_decision`; it counts in the
   person's writes of the day through the door, and each call is audited as `mcp.call` beside the decision's
   own audit.
5. **The instructions say it.** Where the tool is offered, the door's instructions replace "You can NEVER
   approve, reject or answer a decision" with: take only the decisions the person asked you to take, never
   attest only when they told you to, otherwise draft.

## Alternatives rejected

- **Deciding through the database or a signal to the interpreter**: it skips the rank, addressee and gesture
  checks, the ledger and the audit.
- **A setting of its own**: the deployment's opening of `post_decision` already says a token may decide;
  a second switch would let the door and the API disagree.

## Consequences

- A deployment that names `post_decision` sees `take_decision` announced to its members with `mcp:write`.
- When `TRANIBOR_LEGACY_DECISION_ROUTES` stops naming `post_decision`, the tool disappears with it.
- No contract, migration or workflow change.
