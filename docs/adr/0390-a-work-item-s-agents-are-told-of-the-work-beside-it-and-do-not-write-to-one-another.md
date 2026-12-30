# 0390 — A work item's agents are told of the work beside it, and do not write to one another

- **Status**: accepted, 2026-12-28 (the product owner's question of 2026-12-28, stream S111; completes
  [ADR 0308](0308-a-work-item-may-wait-for-others-and-the-board-says-what-to-do-next.md), whose dependencies across
  projects it decides; beside [ADR 0315](0315-a-merge-refused-on-a-conflict-follows-the-workflow-and-the-next-step-resolves-it.md))
- **Concerns**: the context pack of a step (`activities/neighbours.py`), `tranibor_core.path_scopes`,
  `work_item_dependencies`, `WorkItemBlocker`, `change_requests`

## Context

Dozens of agents run at once, on one project or on several. ACP
([ADR 0002](0002-acp-as-the-agent-contract.md)) links a runner to the agent of one run, and a workflow chains
the steps of one work item: nothing goes from one work item to another. The product owner asked whether agents
should have a messaging system, to talk and to order their work.

What a real project shows, from 16 to 28 December 2026: 87 pull requests by agents, up to 15 runs at once, and 10 pull
requests that had to bring the base branch in before they merged. Over 84 work items, 630 pairs were in progress at the
same time; 229 changed a file in common, 103 of them a file other than Markdown. Comparing the scopes the work items had
declared (`allowed_paths`) finds all of those 103, and 91 pairs that shared nothing in the end. The scope is
enforced, so finding them all is partly by construction; it is one project over twelve days.

What messages between agents bring elsewhere is weak. In CooperBench (652 tasks for two agents), letting the agents
write to each other did not significantly raise success, and took up to a fifth of their steps. Here a message
would cost more still: a run is a pod that lives for minutes, so its reader is often not born or already gone; a text
from an agent that read a public ticket would reach an agent with other rights, a road for prompt injection
between work items and around the marks of [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md); and an
order agreed between two agents is a decision nobody recorded.

What the agents lack is facts the platform already holds: who else is changing these files, what must come first,
and what has just landed.

## Decision

1. **A step is told of its neighbours.** A step that works on a repository reads, among its context's related items,
   the work items of its project in progress whose scope meets its own: key, title, state, the shared part of the
   scope and the pull request. Scopes are compared as patterns, as the scope gate reads them, in the repository each
   one changes. A work item whose scope is not declared yet is told of every declared one: its plan can still go
   around them. At most ten, those that share more than Markdown first. A work item that is marked, not started, closed,
   or whose scope is the whole repository is not told.
2. **A work item may wait for a work item of another project** of its organisation. `blocked_by` takes its id or its
   key; the caller must be able to read that project, and one they may not read answers as an unknown one does. A cycle
   is refused across projects too. The waiting work item shows that blocker's key and project, never its title: its
   readers may not be the other project's. A confidential project
   ([ADR 0372](0372-a-person-belongs-to-an-organisation-without-its-projects-and-a-project-can-be-kept-to-its-members.md))
   and a personal space are waited for only within them, since even a key would say what they hold; a project that
   becomes confidential, or is erased, is no longer waited for from the others, and a start that waited is dropped
   and told. Everything else is ADR 0308's: the start is refused, remembered, and made
   when the last blocker is done.
3. **A step is told of what merged beside it.** When a pull request of the project merged after the work item's first
   run, and what it changed is in the work item's scope, the next steps read it among the related items: which work
   item, and which files, from the forge's diff and not from what an agent said of it. It is read when the step
   starts: nothing is sent, and nothing is written on the other work items.
4. **It informs; it does not hold back.** No lock on a file, and no wait added because two scopes meet: about half of
   those pairs share nothing in the end, and the merge already settles what conflicts (ADR 0315). Only a person or
   a plan makes a work item wait (`blocked_by`).
5. **Agents do not write to one another.** What an agent finds for another work item is a finding, filed and triaged
   by the platform, or a memory of the project.
6. **What another work item says is data.** Titles and paths of these entries come from a tracker or an agent. One that
   reads like an instruction is left out of the entry; it does not stop the step that would have read it.

## Consequences

- The plan is where a neighbour helps most: the scope is not written yet. Later steps read it to leave the
  other's part alone.
- About twenty short lines more in a prompt, at most (ten neighbours, ten merges), and two queries more when a step
  starts.
- The date of a merge and the files it changed are kept on its pull request's row. Those merged before are not told.
- An agent may take a neighbour for a reason to stop or to ask. The entry says what to do ("leave its part to it"); the
  evals of the roles do not measure it yet.
- A neighbour read at the start of a step may have ended before the step does.

## Not decided here

- **A typed notice between work items** ("this interface changed", "this is a duplicate"). To be looked at again one
  month after the three points are in production, on one measure: agents that redid work because another work item had
  found something and nobody told them.
- Neighbours in another project that changes the same repository.
- The plan of several work items as one graph.
