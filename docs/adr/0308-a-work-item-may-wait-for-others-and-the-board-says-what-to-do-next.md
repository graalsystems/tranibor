# 0308 — A work item may wait for others, and the board says what to do next

- **Status**: proposed, 2026-12-17 (the product owner's review of a real project's board, 2026-12-17, stream S96)
- **Concerns**: `work_item_dependencies` (new table); `WorkItemCreate.blocked_by`, `WorkItemDto.blocked_by`;
  `postWorkItemAction` (`mark_agent_ready`, `resume`, `migrate`, `stop`); the internal tracker's `link`; the
  interpreter's `migrate` control and its human requests; the board (`apps/web/src/components/workflows/board*`)

## Context

On 2026-12-17 the product owner opened the board of a project planned in 35 work items, filed in order through the MCP
door, each saying in its body which ones it waits for. In the owner's words: "you cannot tell where to start, how to launch it,
or which tasks block the others; it is very confusing." Reading the code and that board gave six causes.

1. **A dependency is only text.** Every tracker adapter has `link(a, b, "blocks")`; the internal tracker's does
   nothing, and nothing in the platform reads a link back. The plan's order lives in the bodies.
2. **The newest card is on top.** A column lists the API's order, newest first: the project's last work item (29)
   sits above its first one (16).
3. **A pause says neither why nor how to leave it.** The card shows "Paused"; the reason given with the pause is
   kept in the audit log, not shown; resuming is three clicks away.
4. **No place says what to do now.** The counters are per workflow: the development workflow's header said "0 waiting
   for a person" while 15 tasks of another workflow waited for the same person. Nothing names the one ticket ready to start.
5. **Every card shows "0.00 US$"**, a ticket that never ran included.
6. **Changing a workflow under open tickets fails in three ways.** `migrate` is refused while a person is asked,
   where `reroute` is accepted; after a `reroute` the task of the arrival state comes about 30 s later, with
   nothing on the ticket meanwhile (first read as a missing task: the timestamps show it was asked on its own); a `migrate` accepted on a paused ticket waits for the resume without a word on the ticket; and a ticket
   that never started cannot be stopped, only started then stopped, after which it still shows its first state. And
   a task done by someone else is typed again: its form never reads the work item's fields of the same name, so the
   first four tickets of that project were closed with the proofs "ok" and "in git".

## Decision

1. **A work item may wait for others.** It holds the list of work items it waits for (`blocked_by`), in its own
   project: at creation (`WorkItemCreate.blocked_by`, keys or ids), by `PATCH`, and through the tracker's `link`
   (`blocks`), which the internal tracker now records. A cycle, or a work item of another project, is refused with
   422. The DTO gives each blocker's key, title and whether it is closed, and `blocked` when one is still open.
2. **A blocked work item does not start, and starts once unblocked when it was asked to.** `mark_agent_ready`,
   `resume` and `start: true` on a work item with an open blocker answer 409 and name the blockers, unless the
   caller sends `force` (audited). A start refused that way, or asked at creation, is remembered: when its last blocker
   closes as done, the platform starts or resumes it, and says so on its timeline. A blocker that ends abandoned
   starts nothing: the work item's responsible person is told. At creation, `start: true` on a blocked work item is not
   refused: the work item is filed held (201) with its start remembered, so a plan filed in order needs no second
   gesture; `force` starts it at once. "Done" is a terminal state whose outcome is `success`; a declined or
   cancelled blocker drops the remembered start, and the person told is the responsible person, else the one who
   asked. (Settled by S96-03.)
3. **The card says where the ticket stands.** Open blockers ("Blocked by PROJ-12, PROJ-15", linked); or
   "Ready to start" with a Start button when nothing blocks a ticket that never started; a pause shows its reason, who
   paused and when, and a Resume button. No cost is shown before a first run.
4. **A column reads in the project's order**: by the key's number, ascending (then by creation), paused tickets
   still after the moving ones.
5. **The board opens on what to do next, for the person reading it.** One band above the workflows: the requests
   waiting for them (every workflow of the project), the tickets ready to start, and the ones failed; each line is a
   link, and an empty band says there is nothing to do.
6. **Changing a workflow keeps the ticket moving.** `migrate` is accepted while a person is asked: the request is
   closed as superseded, as `reroute` does. After either, a state whose way out is a human task asks it at once. A
   `migrate` received during a pause is written on the ticket ("migration waiting for the resume") until it applies.
   `stop` on a work item that never started closes it as abandoned, and a stopped work item shows its terminal state.
7. **A task's form starts from the work item's fields of the same name.** A proof an executor wrote on the work item
   is in the form; the person reads it and approves.
8. **A finding waits for the work item it was found in.** A finding often points at code that only its origin's
   branch holds: started at once, its agents read a main without that code, and ask a person where to read it,
   or which work item to merge first (2026-12-18). When `triage_finding` files a finding's work item while its
   origin is open, it records that the new work item waits for the origin (`created_by` = the finding), holds it,
   and remembers a start asked by the platform (`by: platform`); `FindingsTriage` no longer starts it. When the
   origin closes, the platform starts it, audited as `system`, **whatever the origin's end**: the hold only orders
   the finding after its origin, and a finding of an abandoned work item may still be true of main, so it is not
   left held for nobody. A person may start it earlier with `force`, as any blocked work item. A finding of a
   closed origin is filed as before.

## Consequences

- A project planned in order is read on its board: what blocks what, what is ready, what waits for whom. The
  pauses an operator set by hand to hold tickets back become unnecessary once (2) is there.
- Two new contract fields (`blocked_by` in and out) and one table: a `contract-change` in S96-02.
- Starting on unblock is a platform action on a person's behalf: it is audited under the person who asked for the
  start, and never happens for a work item nobody asked to start.
- The one start no person asked for is a finding's (8): the platform filed the work item and asked its start, and
  says so on its timeline ("by the platform: the finding waited for the work item it was found in").
- External trackers keep their own links; importing them (Jira "is blocked by", GitHub sub-issues) is not in this
  decision.

## Not decided here

- A graph or plan view of a project's dependencies.
- Dependencies across projects: decided since by
  [ADR 0390](0390-a-work-item-s-agents-are-told-of-the-work-beside-it-and-do-not-write-to-one-another.md) §2.
