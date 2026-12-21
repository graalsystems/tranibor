# Plan 2026-12-21 — My space: a member's space as a place of its own

Stream **S105**. Decision: [ADR 0348](../adr/0348-a-member-s-space-is-a-place-of-its-own-shown-to-its-owner-governed-by-the-organisation-never-a-project.md).
Origin: the product owner's review of 2026-12-21 ("I see the projects, not my personal project"; "a real feature,
not a concept put in place to make other features easier to integrate"; "there will be many personal automations
and personal discussions").

This page is the implementation's frame: the order, the files to touch, what proves each story and what stays out.
Where this page and the code disagree, the code wins and this page is fixed in the same pull request.

## Order

```text
S105-01 contract ──┬─ S105-02 module, capability table, ratchet, gate ─┬─ S105-04 owner's role
                   │                                                    ├─ S105-08 held runs, one open run, stale sweep
                   ├─ S105-03 creation with the membership, backfill ───┴─ S105-09 frozen space, erasure
                   ├─ S105-05 organisation's space policy, connector flag ── S105-06 administrator's view, report, gauges
                   ├─ S105-07 what runs in my name (REST, MCP)
                   └─ S105-11 discussions counted for their project
S105-10 console (after 02, 05, 07) ── S105-12 documentation
```

S105-02 and S105-03 come first among the implementations: every later story calls `space_of` and asks the
capability table instead of comparing `kind`.

## S105-01 — the contract

`packages/contracts` (`openapi.yaml`, `ts/api.ts`) in one `contract-change` pull request (tag `spaces`); the names
below are the contract's:

- `GET /orgs/{org}/me/space` (`getMySpace`) → `MySpace`: `id`, `org`, `created_at`, `state` (`SpaceState`: `active`,
  `frozen`), `month` (`SpaceMonth`: `period`, `spent_usd`, `cap_usd`), `counts` (`MySpaceCounts`: `discussions`,
  `automations_active`, `runs_open`, `waiting`), `policy` (`MySpacePolicy`, the derived summary: `may_spend`,
  `month_cap_usd`, `run_cap_usd`, `network`, `memory_enabled`, `personal_runner_allowed`,
  `lent_subscription_allowed`, `run_retention_days`, `discussion_retention_days`).
- `GET /orgs/{org}/me/space/automations` (`listMySpaceAutomations`, filters `kind`, `state`) → `SpaceAutomationPage`
  of `SpaceAutomation`: `id` (`<kind>:<row id>`, unambiguous across kinds), `kind` (`SpaceAutomationKind`: `recipe`,
  `task`, `event_rule`), `title`, `trigger` (a sentence), `last_run` (`SpaceAutomationLastRun`: `at`, `outcome`,
  `work_item_id`), `next_run_at`, `month_spent_usd`, `state` (`SpaceAutomationState`: `active`, `paused`,
  `failing`, `stopped`), `state_detail`, `open_path`; `POST …/{automation_id}/pause` (`pauseMySpaceAutomation`),
  `…/resume` (`resumeMySpaceAutomation`), `DELETE …/{automation_id}` (`deleteMySpaceAutomation`).
- `GET /orgs/{org}/me/space/runs` (`listMySpaceRuns`: the space's work items, newest first, keyset-paged, a
  `WorkItemPage`; filters `open`, `automation`) and `GET /orgs/{org}/me/space/costs` (`getMySpaceCosts`: the
  `CostReport` shape, `group_by` `day`, `automation`, `assistant`).
- `GET` and `PUT /orgs/{org}/space-policy` (`getSpacePolicy`, `putSpacePolicy`) → `SpacePolicy` (point 6):
  `audience_groups` (default `["@members"]`), `month_cap_usd` (default 50), `run_cap_usd`, `network`
  (`SpaceNetwork`: `allow_domains`, `deny_domains`, the words of a project policy's `sandbox.network`),
  `memory_enabled`, `personal_runner_allowed`, `lent_subscription_allowed` (default true each: today's
  behaviour), `run_retention_days` (default 90), `discussion_retention_days` (null: the installation's),
  `frozen_retention_days` (default 30). `GET /orgs/{org}/spaces` (`listOrgSpaces`, filters `state`, `q`) →
  `OrgSpacePage` of `OrgSpace` (point 7): `user` (`SpaceOwner`: `id`, `display_name`, `email`), `state`,
  `month_spent_usd`, `month_cap_usd`, `automations_active`, `last_activity_at`; amounts and counts only.
- `OrgConnector.available_in_spaces` (boolean) and the same property on its update, `OrgConnectorUpdate`.
- `space_owner` in the contracts' `Role` (`packages/contracts/src/tranibor_contracts/enums.py`); a membership that
  asks for it is refused (422, `addMember`), the administration door does not offer it, and `rbac` maps it to no
  permission until S105-04.
- `subject_project` on cost rows and `discussions_about` (`CostDiscussionsAbout`: `spent_usd`, `count`) in a
  project's cost report (point 11).
- `again` (boolean query parameter, default false) on `runMyTask` (`POST /me/assistants/{org}/{slug}/tasks/{task}/run`)
  and `makeArtifactAgain` (`POST /artifacts/{id}/again`): start another run even when one is open (point 9,
  served by S105-08).

Each route enters `CONTRACT_ONLY` in `apps/api/tests/test_contract_conformance.py` and `NO_CLIENT_YET` in
`tests/web/test_api_routes_have_a_client.py` with the story that serves or calls it: S105-07 the `me/space` routes,
S105-05 `space-policy`, S105-06 `spaces`, S105-10 the console. The inputs the API already reaches by a served
operation (`available_in_spaces` on `updateOrgConnector`, `again` on the two runs) enter `CONTRACT_ONLY_INPUTS` and
are refused (422) until S105-05 and S105-08 serve them; the fields a served answer gains are optional and left out
of the answer until S105-05 and S105-11 fill them.

## S105-02 — one module, one table, one gate

- Rename `services/personal_spaces.py` to `services/spaces.py`; every caller moved in the same change, no
  re-export left.
- `Capabilities` (frozen dataclass) per kind: `members`, `routing`, `default_workflow`, `repositories`,
  `project_triggers`, `launches`, `project_erasure`, `project_grants`, `hand_over`, `separation_of_duties`.
  `capabilities(project)` is the only reader of `Project.kind` for behaviour; the module's named helpers answer
  the rest: `owner_of` (whose own work a run is), `is_space` (the gate, a gauge's label), `label` (the gauges'
  `personal`), and the SQL predicates `listed` (a listing or a lookup of a team's project) and `spaces_only`.
- Migrate the call sites the code inventory of 2026-12-21 lists (responsibility, tracker assignee, launches,
  event proposals, triggers, artifact grants, workflow publications, project erasure, actions, outpost runs,
  placement in `packages/core` and the orchestrator).
- `definitions.publish_workflow`: no default workflow when `capabilities(project).default_workflow` is false.
- `deps.project_context`: 404 for a space, its owner included, unless the route depends on
  `SpaceCapableProjectCtx` instead of `ProjectCtx`. The work item, run, decision and write batch routes
  (`/work-items/{id}…`, `/runs/{id}…`, `/me/write-batches…`) never went through the project frame; under
  `/projects/{id}` the declared ones are a space's work items (list, create), its live events, the definition of a
  workflow by name (the item page reads it), its actions (all five) and its policy (GET, PUT: a personal
  installation's owner edits it, ADR 0242, until S105-05 derives it). `GET /projects/{id}` is not declared: the
  console tells a space by its reserved slug prefix, which no team project may take.
- Ratchet: `apps/api/tests/test_space_kind_ratchet.py` counts, outside `spaces.py` and the migrations, the
  comparisons of a `kind` with `personal` or `standard`, the reads of `Project.kind` and the imports of the
  module's kinds; `listed()` is the module's sanctioned listing predicate and is not counted. Ceiling 0.
- **Proves**: the ratchet; one test per capability that a space refuses it; the gate answers 404 on `/projects/{id}`
  and 200 on a space's work item for its owner. **Does not prove** any console change.

## S105-03 — created with the membership

- `spaces.ensure_for_membership(session, organisation, user)` called by every membership insert of a person: an
  administrator's addition, to the organisation or to one of its projects (`routers/admin.py`), the identity
  provider's sign-in that maps the organisation (`routers/auth.py`), the bootstrap (`bootstrap.py`), the creation
  of an organisation (its creator, `routers/projects.py`), the merge (`services/user_admin.py`, after the moves:
  ADR 0325's rule keeps a space from being merged). The core holds no SCIM membership path (`edition.py` declares
  a group mapper the sign-in uses): an extension that writes memberships calls `ensure_for_membership`. A machine
  account gets no space.
- A migration (`20261221_1300_s105_03_spaces_for_members.py`) creates the space of every person with a membership
  (on the organisation or on one of its projects) who has none, with `personal_slug` and `space_name`;
  idempotent, `ON CONFLICT DO NOTHING` on the unique partial index.
- `find_personal_space` and `personal_space` go; `space_of` raises `NotAMemberError` (404, code `not_a_member`,
  as the project frame answers a non-member) for a non-member or a machine account, and creates a member's space
  that is still missing (a membership an extension wrote) rather than refuse a member. The five silent fallbacks
  (`assistant_made_of`, `assistant_sources`, `automation_delegations`, `automations` ×2) and the 404 of
  `lent_checks.network` become plain reads.
- **Proves**: a member created by each path has a space in the same transaction; the migration is replayable.

## S105-04 — the owner's role

- `Role.SPACE_OWNER` (S105-01) and its permission set in `rbac.py`: `project:read`, `item:control`, `item:decide`,
  `workflow:write`. What runs in the person's name is theirs by its `owner_user_id`, not by a permission; the
  space's policy is not the owner's to write (a personal installation's owner excepted, ADR 0242).
- The principal gets it for its own space only: `Principal.spaces` (`org → slug`), filled in
  `deps._principal_from_user` (and the principals built on a person's behalf) by `spaces.owned_by`, one query on
  `uq_projects_personal_owner`, never from a membership row (a row naming `space_owner` grants nothing).
  `role_for` answers `space_owner` there, and nothing for another person's space (the organisation role does
  not reach it); `permissions` gives the fixed set without the organisation role's; a governed action's rank
  there is a project owner's (`actions.rank`). A space's work item is a 404 to anyone but its owner
  (`work_item_access.load`), as under row-level security.
- **Proves**: an organisation viewer controls a work item of their own space; another member of any role reads
  nothing of it (PostgreSQL row-level security test, `test_rls_postgres.py`).

## S105-05 — the organisation's space policy

- `org_space_policies` (one row per organisation; defaults of ADR 0348 point 6). The space's `policies` row is
  derived from it on change and on creation; a personal installation keeps its owner's edit (ADR 0242).
- The monthly cap per person is a new rung of the reservation (ADR 0047), counted from ledger lines of the space
  (installations, automations, tasks, discussions together).
- `org_connectors.available_in_spaces` replaces the space's row in `org_connector_projects` (data migration). A
  `selected_projects` connector reaches every member's space when it is set, and none otherwise; an `all_projects`
  connector reaches them as before, and the connector's answer says so (`available_in_spaces` is true). Setting it
  is the organisation administrator's, audited (`org.connector.spaces`); turning a connector on for one space is
  refused (409).
- Both `GET` and `PUT` of the policy are the organisation administrator's, as the contract says. A member outside
  `audience_groups` is refused a turn (409 `space_spend_refused`) and a stage (budget refusal); `run_cap_usd`
  bounds one run of a work item in the space; `lent_subscription_allowed` false lends no subscription in a space.
- **Proves**: a turn and a task run refused once the person's month is spent; a connector off for spaces is not
  reached from a discussion.

## S105-06 — what an administrator sees

- `GET /orgs/{org}/spaces`: amounts and counts per member, read in the platform scope and filtered to aggregates.
- `routers/costs.py`: the organisation report sums spaces' lines in the platform scope and returns them as one
  *Spaces* line with a per-person breakdown; the CSV likewise.
- `metrics.py`: cost, daily cost and denials summed per label (today a dict comprehension keeps the last row).
- Grouped by work item, run or code session, the spaces' lines are the same one *Spaces* line (a grouping that
  would name what is in a space never does); by any other grouping (a day, a model), they join the report's
  lines. A space is `frozen` in the list once its owner holds no membership of the organisation.
- **Proves**: two members' spend appear in the report of an administrator who is neither; the gauge of two spaces
  is their sum.

## S105-07 — what runs in my name

- `services/space_automations.py` unions artifact schedules (`make_again`), task subscriptions (`assistant_tasks`)
  and event rules (`event_rules`) into one row shape; pause and resume write each kind's own switch.
- MCP door: `list_my_automations`, `pause_my_automation`, `resume_my_automation`.
- As built: a recipe's row id is its artifact's (one schedule per artifact); a task subscription is a row when its
  trigger fires without its person (schedule, poll, event), never `on_demand` only; every event rule is a row,
  whatever its action; the trigger is said by `tranibor_core.cron.sentence`, the console's reading ported, in
  English. `space_automations.month_cap`, `space_policy` and `space_state` are the seams S105-05 and S105-09 fill.
- **Proves**: each kind appears, pauses and resumes; a paused row does not fire in the task loop.

## S105-08 — held, single, never stale

- `responsibility.owners_birth`, asked by `birth_holder`, `confirming` and `trigger_holder`: in a space, the owner
  whatever the credential (amends ADR 0247), `accepted` from their own person session and `offered` otherwise
  (the check `accepted_by_self` keeps `accepted` the holder's own gesture); a release or a refusal of a space's
  item is 409 `held_until_it_ends`.
- `assistant_tasks.run_now` and `make_again.make_again`: return the open run unless `again=true` (`join_open`; a
  run started from a discussion neither joins nor is joined; an artifact joins a run of the same revision).
- The task loop gains a sweep (`services/stale_runs.py`, at most once per 10 minutes, 20 items per pass): an open
  work item of a space whose interpreter has not moved for 24 hours (the item, its events and its runs unwritten;
  not paused, no request or batch waiting for a person) is stopped with `stale` through
  `work_item_controls.stop_for_the_platform` and its owner told (a `run_stale` notice, ADR 0246).
- **Proves**: a scheduled run is listed by `/me/work-items`; two clicks make one run; a stuck item is stopped.

## S105-09 — a space follows its member

- `spaces.freeze` called by every membership end in this repository (`routers/admin.py` removal,
  `routers/auth.py` unmapped sign-in, the merge's source in `user_admin`; the enterprise edition's SCIM must call
  it too): pauses schedules, subscriptions and event rules, revokes delegations (`assistant_delegations`),
  stamps `projects.frozen_at`; a frozen space refuses new turns and runs (`space_frozen`). The state stays
  derived from the memberships (`spaces.owner_is_member`). The thaw is `ensure_for_membership`: the stamp goes,
  nothing resumes.
- The retention purge (`space_erasure.purge_frozen_spaces`, in `assistant_retention.PURGERS`) erases a frozen
  space past the window (discussions, work items and runs, outputs, files, memory), keeping ledger lines as the
  organisation's own (ADR 0313's way). The core has no user deletion: `space_erasure.delete_user` is the path,
  and `projects.owner_user_id` becomes `RESTRICT` so that a deletion skipping it is refused.
- **Proves**: after a removal, nothing of the person fires at the next loop; after the window, the content is gone
  and the ledger is not.

## S105-10 — the console's My space

- `apps/web/src/app/space/` with the tabs of ADR 0348 (overview, discussions, automations, runs, artifacts, files,
  memory, connections, spend); a nav entry after Home; `/p/personal-…` redirects to `/space`, except a space's work
  item, run and action (`/p/personal-…/items/{id}`, `/runs/{id}`, `/actions/{id}`): the API serves them for a space
  (S105-02's declared routes) and notices, the waiting list and the space's runs link there, so they keep their
  address, under My space's trail.
- The overview's waiting band replaces the event proposal's `/me/pending` link (`services/my_waiting.open_path`):
  `/space?proposal=<id>`.
- **Administration › Spaces**: the policy form and the per-member table.
- Strings: "personal space" leaves `messages/*`; the guard in `tests/web/` refuses it back.

## S105-11 — discussions counted for their project

- `CostLedger.subject_project_id`, written from the discussion's scope at booking; a project's report adds
  *Discussions about this project* (amount and count).
- Written by `costs.subject_project_of` on each booking of a discussion's line (a turn, a turn on a personal runner,
  a session's close, a tool call, a broker call of a proposal) and, through `costs.task_attribution`, on the lines
  of a job a discussion started (its task's `conversation_id`). Never the space the line is held in, nor a project
  gone since. The migration fills the past lines that name a session; a past job's lines are not filled.
- `discussions_about` is summed in the platform scope (the lines are in other people's spaces) and only the sum
  and the count of distinct discussions leave it. `subject_project` names a row's project when all its discussion
  lines are about one: `_report(..., subjects=True)`, used by a project's report (so a space's, read by its owner)
  and never by the organisation's.

## S105-12 — documentation

- `docs/site/use/my-space.md`: what is in it, what runs in one's name and how to stop it, what it costs, what an
  administrator sees, what happens on leaving. The four pages that mention "personal space" link to it.

## Out of this stream

- Copying a space's automation or workflow into a team project (a later decision).
- Moving a space's content on an account merge (ADR 0325 is kept).
- A person owner of the rows that execute (ADR 0348, alternatives).
