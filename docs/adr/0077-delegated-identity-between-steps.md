# 0077 — Delegated identity between the steps of a work item

- **Status**: accepted, 2026-10-22 — points 2 and 4 implemented by S40-22; point 3 (on-behalf-of token
  exchange) not implemented (#756); point 1 amended by
  [ADR 0107](0107-an-agent-acts-under-an-identity.md) (2026-10-28): an agent may request a child agent,
  which the platform runs with the parent's identity attenuated
- **Concerns**: the run token (`security.py`, `mint_run_token`), the `runs` table, the run's access
  record (`GET /runs/{id}/access`), the tool broker (`services/courtier.py`), the connector types of
  the registry (`choregos_adapters`); builds on [ADR 0021](0021-spiffe-behind-the-run-token.md) (the
  run token and SPIFFE), [ADR 0034](0034-connectors-by-capability.md) (the broker),
  [ADR 0062](0062-remote-agents-over-a2a.md) (a remote agent that runs as the user who authorised)
  and [ADR 0075](0075-an-agent-reads-several-memories.md) (an agent's own memory)

## Context

On 2026-10-20 Vincent reviewed an agent-to-agent architecture where agent A delegates to agent B
by itself: A exchanges its token for one scoped to B (OAuth 2.0 token exchange, RFC 8693), puts it
in B's queue message, and B checks it against an ACL cached from an agent registry. B then acts on
A's behalf and cannot read A's data partitions.

What Choregos does today, checked in the code:

1. **No agent calls another.** A step is started by the workflow interpreter, never by an agent;
   the next step of a work item is a transition of its workflow (ADR 0003). There is no code path
   by which a run starts, or addresses, another run.
2. **The run token is a handle, not a set of rights.** It carries `sub = run_id`, the project and
   the work item (`mint_run_token`), nothing else. What a run may call is derived **server-side**
   from the run row at every request: its agent version's selection, the organisation's and the
   project's operation policies, the project's groups (`outils_du_courtier`). A stolen run token
   reaches at most what that run could reach, until it expires (ADR 0021 lists the expiry and the
   revocation debt).
3. **Downstream systems see the organisation, never a person.** A connector call uses the
   connector's credential, resolved by the broker (ADR 0034). The one exception is a remote A2A
   agent such as Rovo (ADR 0062), whose credential is the authorising user's own OAuth token.
4. **The chain is not recorded.** A run knows its work item and its agent; the access record does
   not say who started the work item, nor which earlier run produced the inputs a step reads.

So the reviewed architecture's token exchange answers a problem Choregos does not have (an agent
choosing to call another), and does not answer one it does have: a system downstream of a connector
cannot tell *which person* an agent acted for, and the record cannot show the chain.

## Decision

1. **Delegation stays orchestrated.** An agent never mints, holds or passes a credential for another
   agent. Handing work from A to B is a workflow transition; B's run gets its own run token, minted
   by the API at B's stage start, exactly as today. No inter-agent ACL and no registry cache: the
   right to call is decided at each request from the database (point 2 above), so a revocation holds
   at the next call.
2. **A run records its chain.** `runs` gains `initiated_by` (the principal that started the work
   item: a person's subject, a tracker event, a schedule, an external client of the MCP or A2A door)
   and `inputs_from` (the run ids whose outputs the step's input declares). The access record shows
   the chain `initiator → run A → run B` with the agent version of each run. Recorded at stage start,
   from data the orchestrator already holds; never sent by the agent.
3. **On-behalf-of only at the edge, only when the connector asks for it.** A connector type may
   declare `identity: on_behalf_of` (default: `service`, today's behaviour). For such a connector the
   broker performs an RFC 8693 token exchange **at call time**: subject = the work item's initiator
   (only when it is a person who signed in through the identity provider), actor = the run
   (`act: {sub: "run:<id>", agent: "<slug>@<version>"}`), audience = the connector, scopes = the
   operation's. The exchanged token is used for that one call and never stored, logged or returned
   to the run. An initiator that is not a person, or an exchange the identity provider refuses, is a
   tool error that says so — never a silent fallback to the service credential.
4. **Partitions are what the step declares.** B reads A's outputs only through its declared stage
   inputs; A's own memory (`own`, ADR 0075) stays A's. This is today's behaviour for memories; the
   story that implements point 2 checks it for artefacts and adds the test that fails if a step can
   read an artefact it did not declare.
   S40-22b closes the one gap found: `GET /internal/runs/{id}/ticket` served the work item's
   `spec_markdown` and `plan_markdown` to every run; it now serves them only when the run's
   transition declares them, like `/inputs/{name}`, and a *read* receipt follows what was served (#890).

## Implementation (S40-22)

- **Point 2.** The initiator is written once **on the work item**, at birth, by the door it came
  through (`work_items.initiated_by`, `services/initiator.py`): `person:<email>` (console, REST, API
  token), `mcp:<email>`, `schedule:<name>`, `work_item:<parent key>` (fan-out), `tracker:<source>`
  (webhook) or `tracker:sync`, `finding:<id>`, `eval`, `demo`, `trial:<email>`, `system`; the kind
  `a2a` is reserved for the inbound A2A door (S40-23). At stage start the orchestrator copies it onto
  the run and sets `runs.inputs_from` to the producers of the latest revision of each declared input
  and of each document the prompt embeds; a document a person edited after its run is not credited
  to that run. `GET /runs/{id}/access` gains `chain` (contract change), walked through
  `inputs_from` within the work item. A work item or a run from before the migration stays `NULL`:
  the record shows no chain rather than one guessed from `created_by`.
- **Point 4.** `GET /internal/runs/{id}/inputs/{name}` serves only a name the run's transition
  declares; `test_a_step_cannot_read_an_artefact_it_did_not_declare_as_an_input` fails without that
  guard. Not closed: `GET /internal/runs/{id}/ticket` still returns `spec_markdown` and
  `plan_markdown` to every step, declared or not (finding #890).

## Alternatives rejected

- **Agent-held exchanged tokens (the reviewed design).** A token at rest in a queue message outlives
  its purpose or forces a long TTL; the agent's code carries its own authorisation; choreography
  leaves no one who knows the work item's state (ADR 0003).
- **Delegating the run token itself to the connector.** It would reach a third party, which ADR 0021
  and `test_le_jeton_du_run_ne_sort_jamais_vers_un_mcp_distant` forbid.
- **Exchanging on every call by default.** Most connectors are organisation systems with a service
  account; asking the identity provider for a token per call would add latency and a hard dependency
  for no gain.

## Consequences

- One migration (`runs.initiated_by`, `runs.inputs_from`), a field on the access record, a
  connector-type declaration, and an exchange in the broker behind it; no contract change for the
  run token.
- The identity provider must allow token exchange for the platform's client (Keycloak: the token
  exchange feature and a permission per target client). Without it, `on_behalf_of` connectors are
  refused at creation, with the reason.
- Not decided here: SPIFFE as the actor's identity (ADR 0021 stays proposed); delegation across
  organisations.

## Amendment, 2026-11-29: a new initiator kind, the subscriber (ADR 0273)

The kinds of §2 gain `subscriber:<email>`: work a person's task subscription (ADR 0137) or own rule started while that person was not signed in at the door (an assistant task's schedule, poll or event, an event rule's `task` or `start`; ADR 0273 §12). `run_now` keeps `person:<email>`. It is written once at birth, like every initiator, and copied onto each run; `services/initiator.py` `KINDS` gains it. Whom such a run acts for is ADR 0097's, as amended by ADR 0273.

## Amendment, 2026-11-29: the exchange's subject is the run's on-behalf subject (ADR 0248)

In §3 the subject of the token exchange is the run's `on_behalf_of`, recorded at stage start and written `responsible:<user_id>`, `initiator:<user_id>` or `delegation:<id>` (ADR 0248 §1). For a `subscriber:<email>` initiator it is that person under a valid ADR 0137 delegation, or nobody, whoever holds the work item; the subject token is then the delegation's sealed offline token (ADR 0137 §3, `identity_exchange.subject_token(secret_name=…)`), never a sign-in of theirs, and the delegation's read-only bound holds. For any other run it is the work item's responsible person who accepted it under ADR 0247 §2 (a fan-out child's own holder), else the person who signed in and started it, as §3 said, each drawn from that person's own sealed sign-in. Everything else in §3 holds: the exchange happens at call time, for one call, and its token is never stored, logged or returned to the run; a subject that is not a person, or a refused exchange, is a tool error, never a fallback to the service credential. §2 is unchanged: `initiated_by` is still written once, at birth.

## Amendment, 2026-12-17: the prompt follows §4 too (#909)

§4 closed `GET /internal/runs/{id}/ticket` (S40-22b, #890); the prompt the orchestrator renders still embedded
`spec_markdown` and `plan_markdown` in every step's, declared or not. It now holds each only when the step's
transition names it in `inputs`, as the ticket route serves it, behind the interpreter's `workflow.patched` id
`prompt-documents-declared`, asked once when a work item's interpreter starts and carried across a
`continue_as_new`: a work item whose interpreter started before it keeps both in every step's prompt to its end. The
shipped templates declare them on every agent step that runs once they exist. The catalogue's context block
(`agent_catalogue/_context.md`) leaves them out of its `Input:` sections, since it shows them under their own
headings, which moves every internal agent's digest once (an installed agent is offered the update). A copy of a
core template a project stored, and a workflow an organisation wrote, declare them themselves
(`docs/deployment.md`, "Upgrading past 0.32.9: a step's prompt holds the spec and the plan it declares").
