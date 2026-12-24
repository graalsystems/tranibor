# 0360 — An extension may ship the audit log to several destinations, and the retention waits for each

- **Status**: proposed, 2026-12-23
- **Concerns**: `tranibor_api.audit_export.destinations` (new), `audit_export.exporter` (`selects`),
  `audit_retention` (`gates`), `extensions.declare_audit_destinations`, the chart's
  `global.auditExport.egress.always`; builds on
  [ADR 0207](0207-the-audit-chains-are-shipped-to-a-siem-from-a-durable-cursor.md) (whose guarantees it keeps)
  and [ADR 0221](0221-the-audit-log-forgets-a-verified-prefix-behind-a-checkpoint-written-first.md)

## Context

ADR 0207 ships the chains to one sink per deployment, chosen in the chart by whoever operates it. Two needs do
not fit. An organisation that has two receivers (the security team's SIEM, an archive) has to pick one. And a
deployment that hosts several organisations cannot let each send its own log to its own receiver, since the
setting is the deployment's. Where destinations are kept, who may add one and how each vendor's API is spoken
to are choices of an extension; the order, the cursor and the retry must not be written twice, because that is
where entries get lost.

## Decision

1. **An extension says where to, the core ships.** It declares one provider
   (`extensions.declare_audit_destinations`): `await provider(session)` answers the `Destination`s that exist
   now. A second provider stops the start. The deployment's own sink (ADR 0207) is unchanged and lives beside.
2. **Each destination has its own cursors**, rows of `audit_export_cursors` under its `key`. The guarantee of
   ADR 0207 holds for each: in order per chain, at least once, never ahead of the receiver. A key that is
   empty, too long, given twice or the deployment sink's own is refused.
3. **One task per destination, at most four delivering at once in a process.** A receiver that is down waits
   on its own back-off and the others go on. The bound exists because a delivery holds a database connection
   while the receiver answers.
4. **A destination names its organisations, or says all with `None`.** An empty list is refused: read as
   "all" it would send every organisation's log to one receiver.
5. **A filter leaves gaps, openly.** `selects` keeps some entries out and the cursor passes them. Each event
   still proves itself (`canonical`, `hash`); a missing one can no longer be told from a filtered one, so a
   destination meant as evidence has no filter.
6. **The audit's retention waits for every destination**, paused ones included, unless one says it does not
   hold it (`holds_retention`). A destination that is dead therefore stops the purge: it shows as entries held
   back, and deleting the destination or switching that flag off is somebody's decision.
7. **The core tells what came of a delivery** (`DeliveryReport`) and offers the gestures a console needs: send
   again from a date or start from now (`cursors_at`), forget (`forget_cursors`), how far behind (`backlog`).
8. **`AUDIT_EXPORT_FEATURES`** names what is there, so that an extension detects it without reading a version.

## Consequences

- Without an extension nothing changes: no task starts, no setting appears.
- `global.auditExport.egress.always` renders the API's egress rule when the chart's own sink is off.
- The lag metric of ADR 0207 has one series per `sink`, so one per destination.
- A sink that must split a batch (a receiver's size limit) does it itself, and may deliver part of a batch
  before failing: the batch is sent again, as "at least once" already allows.
- Splitting deliveries between replicas is still by the cursor's lock: nothing elects a leader.

## Alternatives

- **A list of sinks in the chart**: each change is a deployment, and an organisation cannot own its receiver.
- **One receiver that fans out** (a collector such as Vector or Cribl): works today with ADR 0207 and stays
  the right answer for whoever already runs one; it does not give an organisation its own destination, and
  the retention cannot know what the collector delivered.
