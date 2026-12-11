# 0290 — A run's two-step write is applied by the platform

- **Status**: accepted, 2026-12-11; story S63-134; amends
  [ADR 0284](0284-a-two-step-write-is-previewed-at-the-source-and-confirmed-once.md) (its "Outside Ask"
  consequence), follows [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md)
  (rights are enforced by the service; the platform owns its own gates); finding #3033
- **Concerns**: `services/broker.py` (`two_step_name`, `without_confirm`, `confirmed_for_a_read`,
  `without_property`, `BrokerTool.announcement`, `check_arguments`, `propose_call`, `write_through_action`),
  `routers/internal.py` (`_read_by_the_broker`), `effects.py` (`_decided`, the `connector.call` effect),
  `services/changed_arguments.py` (an approver's changed arguments)

## Context

ADR 0284 made Ask honour a connector's `config.confirm_argument` (ada's `confirm`: the server previews while it is
false and applies once it is true) and left runs out: an agent in a run that calls a connector write goes through
the broker (`write_through_action` for an `allowed` write, `propose_call` for an `approval` one), both play the
`connector.call` effect (`effects._call_the_connector`), and that effect sent the model's arguments. Against a
two-step server the call answered a preview with a 200, the platform journaled the action `succeeded` and nothing
was written. The argument was also in the schema the model saw, so it could be set. ADR 0284 feared that forcing
`true` there would claim a person approved an autonomous call.

## Decision

The confirm argument is the PLATFORM's, never the model's, on every path. It is not consent and does not stand for
a person: it is the platform telling the server to apply a write the platform has already authorised. For a run,
the authorisation is the one the action already has: the organisation's policy for an `allowed` write (the
journal says `decided by policy`), the approver for an `approval` write. The service still enforces its own
rights (ADR 0282).

1. **Not offered, not accepted.** `BrokerTool.announcement()` removes the property and its `required` entry from
   the schema the agent sees and says so in the description. A value the model sends is dropped by
   `write_through_action` and `propose_call` before the call is keyed (`call_id`) and stored, so the action's
   arguments and its id are the same with and without the model's value. An approver's changed arguments
   (`changed_arguments`) are cleaned the same way. `check_arguments` checks as the platform will send it (false),
   so a server whose schema requires the argument does not make every call a 400.
2. **Sent true, once, by the effect.** `_decided` (the one place where an action's `connector.call` is prepared,
   whoever approved it: policy or a person, and any Ask action filed as governed) drops whatever the stored
   arguments carry under the name, checks them with it false, lets `_platform_arguments` compute `action_key`
   over the arguments WITHOUT it (the key, and the `Idempotency-Key`, are unchanged by the declaration) and only
   then sets it to true. The effect is played once per attempt like any effect (ADR 0008).
3. **A run's read is forced false** (`confirmed_for_a_read`, in `_read_by_the_broker`), as ADR 0284 did for Ask: a
   write the administrator classed as a read can never apply.
4. **No preview of runs' approvals (not built).** Runs' approvals have no preview hook: the card an approver reads
   is the action's own arguments and its effects, and only Ask's cards carry a source preview (`diff`,
   `_source_preview`). Building one is a feature of its own; the approver decides on the arguments, as before. The
   effect forces `true` after the approval. A follow-up would call the tool with the argument false under the
   identity the write will run with when the approval is proposed, and store the answer on the action.

## Consequences

- An `allowed` or approved write of a run reaches a two-step server applied exactly once, and the action says
  `succeeded` only when the server applied it.
- A connector without the declaration, and an operation whose schema lacks the argument, are unchanged.
- No workflow or activity signature changes (the change is inside the effect and the broker): no replay history
  is affected.
- Ask's governed (`console`) actions, played by the same effect, now also apply on approval instead of
  previewing silently.
- Not proven live against the real ada server; the tests use the scriptable `FakeMcpServer`.
