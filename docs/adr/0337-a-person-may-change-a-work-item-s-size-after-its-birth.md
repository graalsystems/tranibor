# 0337 — A person may change a work item's size after its birth

- **Status**: proposed, 2026-12-20 (a defect met on an operator's production instance on 2026-12-19)
- **Concerns**: `PATCH /work-items/{id}` (`routers/workitems.py` `update_work_item`, `WorkItemUpdate`), the MCP
  door's `update_work_item` (`mcp/work_item_tools.py`); builds on [ADR 0311](0311-the-mcp-door-can-set-up-a-project-and-drive-its-work-items.md)

## Context

A work item's size (`S`, `M`, `L`, `XL`) is given at its birth or by the step that specifies it (`outputs.size`).
The platform judges every later step by it: `diff_size_max` reads its diff bound from the size, and the engine
budgets each stage by it.

On 2026-12-19 a work item's change went 93 lines over its bound after a review asked for fixes and their tests.
The agent asked the person to "accept the overage and raise the cap for this ticket". The person agreed, and
nothing could do it: no route, no console gesture and no MCP tool changes a size once the work item exists. The
only ways left were a write in the database, or cutting tests to fit the bound.

## Decision

1. **`size` on `PATCH /work-items/{id}`.** `WorkItemUpdate` takes `size`, one of the four. It may be sent with
   `fields` and `blocked_by`, or alone. Another value is 422 and nothing changes.
2. **The same right as the rest of the patch.** `item:control`, the right that already gives a size at birth.
   A viewer is refused (403).
3. **Audited, and only when it changes.** A change writes `workitem.size` with `before` and `after`. The same
   size writes nothing.
4. **The next step reads it.** Nothing is re-judged in place. A step parked on `diff_size_max` takes the new
   bound when it is replayed (`rerun_stage`, or the abandon request's replay). The stage budgets that follow
   are computed from the new size too.
5. **The door does the same.** The MCP door's `update_work_item` takes `size` and calls the same route as the
   person, as ADR 0311 sets for every write there. A client changes the size when the person asked for it.

## Alternatives rejected

- **A decision option that raises the bound by itself.** The agent's question would hold the effect, and every
  workflow would have to declare it. A size is a property of the work item, and the patch already changes
  the work item's properties.
- **Raising the bound in the policy.** That would widen every work item of every project to fix one.

## Consequences

- An agent's "raise the cap for this ticket" has a gesture in the API and at the MCP door.
- A step that specifies the work item may still set its size (`outputs.size`): a later specification overrides
  a person's change, as it overrides the size given at birth.
- Contract change: `WorkItemUpdate.size` in `openapi.yaml`. No migration.
