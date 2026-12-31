# 0348 — A member's space is a place of its own: shown to its owner, governed by the organisation, never a project

- **Status**: proposed, 2026-12-21 (product owner's review of the same day: "I see the projects, not my personal
  project"; then "it must be a real feature, not a concept put in place to make other features easier to integrate;
  there will be many personal automations and personal discussions"; stream S105; accepted when the owner merges it)
- **Concerns**: the `projects` rows of kind `personal` and everything that reads them
  (`apps/api/src/tranibor_api/services/personal_spaces.py` and its 72 callers), the project frame
  (`deps.project_context`), the owner's rights (`rbac.Principal.role_for`), the membership paths (an administrator's
  removal, an identity provider's sign-in, an account merge), the task loop (`services/assistant_tasks.py`), the
  console's navigation and its `/me/*` pages, the organisation's cost report and the Prometheus gauges; amends
  [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md) §1,
  [ADR 0133](0133-a-plugin-ships-an-assistant-an-organisation-installs-it-for-an-audience.md) (a connector reached
  from spaces), [ADR 0247](0247-a-work-item-has-a-responsible-person.md) (the holder of a space's work item),
  [ADR 0266](0266-the-console-searches-every-kind-in-one-request-and-asks-from-the-same-box.md) §2 (the owner searches
  their space) and [ADR 0313](0313-an-archived-project-can-be-erased-for-good-and-its-slug-is-never-given-again.md)
  (a space is erased by its own path); builds on [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md),
  [ADR 0334](0334-a-person-s-automation-is-a-recipe-that-reads-through-their-connectors-and-proposes-its-writes-as-one-batch.md)
  and [ADR 0338](0338-a-tool-is-offered-to-a-group-reads-under-its-owner-s-delegation-on-its-schedule-and-a-schedule-is-a-sentence.md)

## Context

ADR 0134 made a person's space a project of kind `personal`, created at their first conversation and "left out of
every project listing". It held discussions. Since then thirty-two records put more in it: assistant tasks (0137),
research jobs (0239), event rules that start a workflow (0273), discussion files (0237), the runs of a person's
automations (0334, 0335, 0338), the turns of a lent subscription (0297, 0303), the work owner of a personal runner
(0248, 0262). Not one of them gave the space a page, an owner's role, a lifecycle or a governance of its own: each
reached it as a container that was already there.

What the code holds on 2026-12-21 (`origin/main`, after 0.33.7):

| Aspect | What it is | What follows |
|:--|:--|:--|
| Where the person sees it | nowhere: not in `/projects`, the picker, search, the MCP or A2A doors; the console's strings say "your personal space" ten times; `/p/personal-…` typed by hand opens the **team project frame** (Members, Settings, a danger zone, DORA) | a person cannot find what runs in their name, nor what it costs |
| What runs in the person's name | three kinds kept in three places: artifact schedules (`/artifacts/{id}`), task subscriptions (an assistant's workspace tab), event rules (`/me/event-rules`, reached from one button) | no single list to see, pause or stop them |
| The owner's rights | no membership row; `role_for` falls back to the **organisation role**: an organisation viewer is a viewer in their own space | rights in one's own space depend on an unrelated role |
| Creation | lazy: ten call sites ensure it, five read it and fall back silently (an empty reach, "no personal space to run it in", an empty run list), one answers 404 | behaviour depends on whether the person ever opened a discussion |
| Exceptions | 72 files test `kind == "personal"` or go through `listed()`, `find_personal_space`, `owner_user_id` | every new feature must remember the exception; the default workflow is set by the first task published there (`definitions.publish_workflow`) |
| Work items | a task, automation or event-rule run is born unheld (ADR 0247: a schedule or a token leaves it unheld) so `/me/work-items` never lists it; `run_now` makes a new item per click with no check of an open one; nothing sweeps an open item with no live interpreter | in the product owner's own space, two task runs stayed open for sixteen days with no run, and their 52 deliveries filled the inbox |
| Money | no policy row, so no monthly cap of the space; the organisation's cost report reads ledger lines under row-level security and leaves out **other people's** personal spend; the Prometheus cost gauges key every space on `personal` with a dict comprehension, so spaces **overwrite** each other instead of being summed | the organisation pays for spend its administrators cannot see |
| Departure | a removed member's artifact schedules stop at their next fire, delegations are suspended (not revoked), event rules stop matching; nothing pauses or freezes the space itself; deleting a user cascades to the space | each schedule kind behaves differently; nothing is decided for the space |
| Connectors | an administrator "turns a connector on for your personal space" by selecting it in `org_connector_projects`, a project they cannot see | the gesture cannot be made from the console |

Person-owned rows already exist where nothing executes: artifact heads and grants (0295), memory stores (0136),
connected accounts (0135), event rules, task subscriptions, tool offers and write batches each carry their own
`owner_user_id`. What needs the project row is what executes and is paid for: work items and runs, the interpreter,
placement, the policy (network, sandbox, memory), the budget ladder and the cost ledger.

The product owner expects many personal automations and discussions. The space is the place most members will use
most; it must be a feature of its own, not a side effect of the features that store things in it.

## Decision

1. **A member's space is a place of the product.** In the console and the documentation it is **My space**, translated in each
   language of the console: the place of what a person does on their own behalf in one organisation — their discussions, what runs
   in their name, its runs and their outputs, their files and memory, the accounts and delegations they lent, and
   what it all costs. One per member and organisation, as today. It is never a project to anyone: never listed with
   projects, never opened in the project frame, never a target of a project's grant, launch, trigger or proposal.
   ADR 0134 §1's test ("not listed even to its owner over REST and MCP") stays true for project listings.

2. **The storage stays a `projects` row, behind one module.** The space keeps its row of kind `personal` as the
   container of what executes and is paid for: work items, runs, policy, ledger, row-level security. One module,
   `services/spaces` (today's `personal_spaces`), owns creation, lookup, the owner's role (point 4) and a capability
   table per kind: members, routing, default workflow, repositories, project triggers, launches, project erasure,
   grants to the project, hand-over of a work item. A call site asks the table (`capabilities(project).hand_over`)
   instead of comparing `kind`. A ratchet counts the comparisons of `Project.kind` with `personal` outside the
   module; its ceiling only goes down. `publish_workflow` never sets a space's default workflow.

3. **A space is created with the membership.** Every path that makes a person a member of an organisation (an
   administrator's invitation, an identity provider's sign-in that maps the organisation, SCIM through the edition
   hook, a merge) creates their space in the same transaction; a migration creates it for every member who has none.
   `find_personal_space` and its silent fallbacks go: `space_of(organisation, user)` returns the space of a member
   and raises for a non-member.

4. **The owner holds a role of their own.** `space_owner` is a role with a fixed set of permissions in the space
   (read, control its work items, publish a workflow into it, manage what runs in their name, read its spend), given
   by the module and never by a membership row; it does not depend on the person's organisation role. Whether a
   member may spend in their space is the organisation's policy (point 6). Nobody else holds a role in a space; the
   restrictive row-level policy of ADR 0134 is unchanged. A governed action of the space is therefore decided by its
   owner alone: one whose rule they could never meet (a rank above a project owner's, more than one approver, or
   someone other than the owner because they proposed it, own the agent that did, or are excluded) is refused when it
   is proposed (`undecidable_in_space`, S105-14) instead of waiting for good; the installation's sole member meets
   alone what a rule asks of other people (ADR 0242 §3), never the rank. Letting the organisation's approvers decide
   a space's request from the request alone, without reading the space, is left to a later decision.

5. **One gate between the project frame and the space.** `project_context` answers 404 for a space unless the route
   is declared able to serve one (a work item, a run, a decision, an action, a write batch: the pages a notice links
   to). The space has its own routes, `/orgs/{org}/me/space` and below, its own DTO, and its own console section
   (`/space`); `/p/personal-…` redirects there.

6. **The organisation governs spaces with a policy of its own.** **Administration › Spaces** holds: the audience that
   may spend in a space (`@members` by default), a monthly cap per person (50 USD by default, `null` for none, applied
   across every installation and automation of the person), the cap of one run, the network allowance, memory on or
   off, whether a personal runner and a lent subscription may serve, whether a search engine that may reuse
   queries may (off by default, never beyond the ceiling; ADR 0386, amendment of 2026-12-30), the retention of runs (90 days by default) and
   of discussions (the installation's, 30 days by default), and the connectors reachable from spaces (a flag on the
   organisation's connector replaces selecting the hidden project in `org_connector_projects`). Each space's policy
   row is derived from it; only a personal installation's owner (ADR 0242) edits their own.

7. **An administrator sees amounts, never content.** Per member: the cap, the number of active automations, the
   last activity, the state of the space. The organisation's cost report and its CSV include every space's spend,
   as totals. **Amended on 2026-12-24**
   ([ADR 0344](0344-a-code-session-opens-a-person-s-coding-cli-on-a-project-under-a-key-of-its-own-and-hands-a-work-item-back.md) §9):
   no per-member amount and no per-person breakdown of the spaces; a person's amount is named to them alone. The
   Prometheus gauges sum spaces under `personal`. The audit log is unchanged (it already records the gestures with
   the organisation's id). No administrator reads a space's discussions, runs, files or outputs.

   Decided on 2026-12-22, for what reads an organisation's projects outside this repository (the enterprise
   edition): a space is not one of the organisation's projects. It counts neither against a cap on the number
   of projects nor in the number of projects an organisation is said to hold, since it has its own cap, per
   person (point 6). An export of the organisation carries no space and nothing a space holds; at most a
   space's existence, owner, state and spend, the amounts an administrator already sees. Deleting the
   organisation erases its spaces with it.

8. **Everything that runs in a person's name is one list.** `GET /orgs/{org}/me/space/automations` returns, as one
   kind of row, the person's scheduled recipes (0334), assistant task subscriptions (0137) and event rules (0273):
   what it does, its trigger as a sentence (0338), its last and next run, its month's spend, its state (`active`,
   `paused`, `failing`, `stopped`), and `pause`, `resume` and `delete`. The MCP door gets the same list
   (`list_my_automations`). It is the heart of the console's section.

9. **A space's runs are held by their owner and never left open.** A work item of a space is held by the space's
   owner whatever started it (amends ADR 0247, under which a schedule or a token leaves an item unheld: in a space
   nobody else may hold it, so unheld only hid it). A manual run of a task or an automation that already has an open
   run returns that run unless the person asks for another. A sweep stops an open work item of a space whose
   interpreter has not moved for 24 hours, with the reason `stale`, and tells the owner.

10. **A space follows its member.** When a membership ends (any path), the space is **frozen** in the same
    transaction: every schedule, task subscription and event rule of the person is paused, their delegations are
    revoked, no turn or run starts. The space's content is kept for the organisation's retention of spaces (30 days
    by default) and then erased (discussions, work items and runs, outputs, files, memory); its ledger lines stay, as
    a project's do under ADR 0313. A person who comes back within the window finds their space unfrozen and what ran
    in their name still paused. Deleting a user goes through this path instead of the foreign key's cascade. A merge
    keeps ADR 0325's rule. A person who left no longer opens their space, nor reads or exports it: their space's
    overview says so while they are a member (S105-13), and the organisation's retention is the only window.

11. **A discussion about a project is paid by its person and counted for the project.** A discussion stays in its
    owner's space and under their cap; its ledger lines carry the project it is about (ADR 0230's `scope_ref`), so a
    project's spend shows *Discussions about this project* as one amount and a count, never a title or a word.

12. **The words.** The console and the documentation say *My space* and its translations; "personal space" leaves
    the strings. The code says *space* for the place. The other meanings of "personal" (the personal installation of
    ADR 0242, an agent's personal scope, a personal runner, a lent subscription that `serves: personal`) keep their
    names, and the glossary says which is which; `serves: personal` reads "My space only".

13. **A personal agent is its owner's; an administrator reads it for audit, and every such read is
    audited.** Decided on 2026-12-23 by the product owner: "once the author shares it, everyone reads the code,
    the administrator included"; "the author asks for the promotion"; then "the administrator keeps reading a
    personal agent, for audit, and the read leaves a trace". Amends
    [ADR 0061](0061-agent-ownership-scopes-and-forks.md)'s table for the `personal` column:
    - **this does not contradict point 7.** Point 7 keeps a space's discussions, runs, files and outputs from
      an administrator; an agent's definition (its description, specification, prompt, versions, source
      files, tools and grants, evaluations) is not in that list. An administrator reads it, so that what runs
      in the organisation can be audited. Do not "fix" one rule by the other;
    - every read of a personal agent's definition by someone other than its owner leaves `agent.read` in the
      audit log: the actor, the agent, what was read (`definition`, `version`, `source_file`, `access`,
      `export`, `evaluations`, `capability_requests`, `feedback_candidates`, `permission_trial`), the version
      and the file's path when there is one. The owner's own reads leave nothing. A list of agents never
      carries someone else's personal agent's description: it is read on the agent's own page, audited;
    - an administrator halts it (suspend, revoke, stop its runs). Publishing, releasing, editing, its
      credentials, its deletion, a fork and a transfer of ownership are its owner's alone: an administrator
      reads it, never acts as its owner;
    - **the owner asks for a promotion**, to the organisation or to a project, for its latest version. An
      administrator decides one to the organisation, the project's `project_owner` or an administrator one to
      a project; that `project_owner` reads the agent while the request is pending (audited like any other
      read). Accepting moves the agent (the move of ADR 0061, audited with the request) and is refused when
      the agent has a newer version than the one asked for; refusing says why; the owner may withdraw it.
      Once promoted, the agent is read by whoever sees its new scope. An administrator no longer promotes
      someone's personal agent on their own; the owner who is also the project's `project_owner`, or an
      administrator, still promotes their own agent directly;
    - an agent whose owner left (ADR 0252 §3: orphaned) is read by an administrator alone, audited; its pending
      request is withdrawn, and it follows its space's retention (point 10).

## What the person sees

```text
My space · Acme                                               This month 18.40 / 50.00 USD
────────────────────────────────────────────────────────────────────────────────────────
Waiting for you (2)       Weekly collections — 2 lines to confirm          Confirm · Refuse
Runs in my name (4)       Expense lines, every Monday 08:00   active   last ✓ Mon   4.10 USD   Pause
                          Weekly team review, Fridays         active   last ✓ Fri   2.91 USD   Pause
                          Collections digest (back-office)    failing  last ✗ today 1.20 USD   Pause
                          When a Teams message names me…      paused   —            0.00 USD   Resume
Discussions (91) · Runs · Artifacts (5) · Files · Memory · Connections · Spend
```

The tabs fold today's pages: discussions (`/ask`'s list), artifacts ("Mine" of `/artifacts`), connections
(`/me/connected-accounts`, the delegations, the AI account, the runner), event rules (`/me/event-rules`, now rows of
*Runs in my name*). The waiting band replaces the event proposal's link to `/me/pending`, a route the console never
had.

## Consequences

- One module and one gate replace 72 files' knowledge of the kind; the ratchet keeps it so.
- A space exists for every member, so a feature never asks whether it exists.
- The organisation sees and caps what spaces spend; today's report under-counts it.
- A space's work items appear where a person looks for their work, and stale ones end.
- What a removed member ran in their name stops at once, the same way for every kind, instead of at each kind's
  next fire.
- The contract changes: a space DTO and its routes, the organisation's space policy, the administrator's per-member
  aggregates, the automation row, `subject_project` on cost rows (a `contract-change` pull request, S105-01).
- A space keeps the project row's limits: what executes there runs through the same interpreter, placement and
  ledger as a team project. That is the point of point 2.

## Alternatives discarded

- **List the hidden project to its owner in `/projects`** (the first proposal of 2026-12-21). The person would see a
  project with members, settings and a danger zone that mean nothing, and the space would stay a project in their
  mind and in the code.
- **A person as the owner of every row, with no container.** Work items, runs, the ledger, policies, model profiles,
  memory facts, network decisions, outpost runs and some twenty other tables are keyed on `project_id`; the
  interpreter's workflow ids, placement, the budget ladder and the ledger's row-level security resolve the project.
  Each would become "a project or a person", and the exception of today would move into the engine, in more places.
  Where nothing executes, rows are already owned by the person (0295, 0136, 0135), and they stay so.
- **Rename `projects` to `spaces` in the schema.** A team project is a space with members; the rename would touch
  every query, migration and contract for no gesture a person makes.
- **Keep creation lazy and make the five fallbacks explicit.** The fallbacks are the symptom: a person who never
  opened a discussion is a member like the others.

## Stories

Stream S105: S105-01 the contract; S105-02 the module, its capability table, its ratchet and the gate (points 2, 5);
S105-03 creation with the membership and the backfill (point 3); S105-04 the owner's role (point 4); S105-05 the
organisation's space policy and the connector flag (point 6); S105-06 what an administrator sees, the cost report
and the gauges (point 7); S105-07 the list of what runs in a person's name, over REST and MCP (point 8); S105-08
held runs, a single open run, the stale sweep (point 9); S105-09 the frozen space and its erasure (point 10);
S105-10 the console's *My space* (points 1, 12 and the page above); S105-11 discussions counted for their project
(point 11); S105-12 the documentation's *My space* page; S105-13 what leaving does, said on the overview
(point 10); S105-14 a governed action its owner could never decide, refused when proposed (point 4); S105-17 a personal agent read by its owner and, audited, by an administrator; a promotion asked for and decided (point 13); S105-18 the console's request and its review (point 13). The frame is
[the plan of 2026-12-21](../plan/PLAN-2026-12-21-my-space.md).
