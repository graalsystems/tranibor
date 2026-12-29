# Plan: a model may be enabled for some projects only, and a member may ask for one (S106-40 to S106-44)

Date: 2026-12-25. Stream S106, after `PLAN-2026-12-21-models-and-data-classes.md` (ADR 0350, ADR 0351).
One story = one PR. S106-40 lands first; S106-41 to S106-44 are stacked on its branch and run in parallel.

## 1. Where the product stands

| Subject | Today |
|:--|:--|
| Activation | `model_catalogue.enabled` is one boolean per organisation: a model is usable by every project or by none. |
| What a member sees | `GET /orgs/{org}/models` is already readable by every member (the whole catalogue). The Library (`/library/models`) lists only `GET /orgs/{org}/models/usable`, so a member never sees a model they could ask for. |
| Asking | Nothing. A member who wants a model writes to an administrator outside the product. |
| Precedent | An outbound host is asked for and decided in the product: `POST /orgs/{org}/egress/requests`, `…/approve`, `…/refuse` (`routers/egress.py`). Administrators are told through the personal notices (ADR 0364). |
| Data classes | ADR 0351: a model answers to the data a run can reach (`services/data_class_check.py`, `data_reach.py`), modes `off`, `report`, `enforce`. |

## 2. Decisions (fixed for the stories)

- **D1. Seeing is not using.** The Library shows every entry of the catalogue with one state for the
  context asked: `usable`, `on_request`, `refused_by_data`, `unavailable`. Its default filter is
  `usable`: the whole catalogue is one filter away, never the first screen.
- **D2. A grant is to a project.** `enabled` keeps its meaning (usable by the whole organisation).
  A new table `model_catalogue_grants` holds (entry, project): an entry that is not enabled is usable
  in the projects it is granted to, and nowhere else. No grant to a person: the project already
  carries the budget and the data class. A context with no project (a conversation outside any
  project) sees only the enabled entries.
- **D3. One rule, one place.** `admits(entry, project)` = `entry.enabled or project in entry.grants`.
  It is evaluated wherever `enabled` is read for a run today (the model policy of `tranibor_core.models`
  and its callers: the run key, agent sessions, code sessions, conversation models, usable models).
  A tier (`platform/*` profiles, the organisation's tiers) may only point at an enabled entry: a grant
  never makes a model a default.
- **D4. A grant never passes the data policy.** The data-class check runs after `admits` and is not
  changed. In `enforce` mode a request for a model the project's data forbids is refused when it is
  made (409, with the sentence of `data_classes.refusal`), and no administrator is disturbed. In
  `report` and `off` modes the request is taken and carries `data_warning` (the same sentence).
- **D5. A request is small.** `model_requests`: entry, project, who asks, a reason (required, 500
  characters), status `pending | approved | refused | withdrawn`, who decided, when, the decision's
  reason. One pending request per (entry, project): asking again answers with the one waiting. At
  most 20 pending per person (429), as for hosts. An administrator approves **for the project**
  (writes a grant) or **for the organisation** (sets `enabled`), or refuses with a reason. The asker
  may withdraw. Everything is audited (`model.request.created|approved|refused|withdrawn`,
  `model.grant.added|removed`); the reason is in the audit line, never a key.
- **D6. Who.** Asking: a member of the project (the same right that lets them start a run there).
  Deciding and editing grants: `model:catalogue:manage`. Reading one's own requests: the asker;
  reading all: `model:catalogue:manage`.
- **D7. What cannot be asked for.** An entry that could not run even if granted (`unavailable`:
  provider disabled or in error, no price, missing since) is not requestable; the state says why.
- **D8. Nothing changes at upgrade.** No grant and no request exist; every entry behaves as before.

Not in this plan (written as limits in the ADR): a spending cap per grant (the project's budget and
the entry's `max_usd_per_minute` remain the bounds), a grant to a person, an expiry date on a grant,
a "recommended" mark.

## 3. Contract (S106-40 only)

Schemas:
- `ModelCatalogueEntry` += `granted_projects: string[]` (project slugs, sorted; empty by default).
- `ModelCataloguePatch` += `granted_projects?: string[]` (replaces the list; unknown slug = 422).
- `ModelAvailability`: enum `usable | on_request | refused_by_data | unavailable`.
- `UsableModel` += `availability`, `availability_reason` (sentence, nullable), `requestable` (bool),
  `pending_request_id` (nullable), `granted` (bool: usable here through a grant).
- `ModelRequestStatus`: enum `pending | approved | refused | withdrawn`.
- `ModelRequest`: `id, entry_id, model_name, display_name, project, requested_by, reason, status,
  data_warning (nullable), created_at, decided_by (nullable), decided_at (nullable),
  decision_reason (nullable), decision_scope (nullable: project | organisation)`.
- `ModelRequestCreate`: `entry_id, project, reason`.
- `ModelRequestApprove`: `scope: project | organisation`. `ModelRequestRefuse`: `reason` (required).
- `ModelRequestPage`: `items, meta`.

Routes:
- `GET /orgs/{org}/models/usable` gains `include` (`usable` default, `all`). With `all` every entry
  that runs an agent or a conversation is returned with its `availability` for `project`/`agent`.
- `POST /orgs/{org}/models/requests` (201; 200 with the waiting one; 403; 409 refused by data or not
  requestable; 422; 429).
- `GET /orgs/{org}/models/requests` (`status`, `project`, `mine`, cursor).
- `POST /orgs/{org}/models/requests/{request_id}/approve`, `…/refuse`, `…/withdraw` (200, 403, 404,
  409 when it is no longer pending).

## 4. Stories

### S106-40 · contract(api), feat(api): grants and requests, the foundation

Size M. Base `origin/main`.
- `docs/adr/<n>-a-model-may-be-enabled-for-some-projects-and-asked-for.md` (D1 to D8, the limits, the
  alternatives rejected: a grant to a person, visibility as a setting, a request as a workflow
  decision). Index of the ADRs, `docs/plan/08-backlog.yaml`, rows S106-40..44 in
  `docs/plan/status/S106.md` (40 ✅ with what it proves; the others as planned).
- `packages/contracts/openapi.yaml` (section 3), `make contracts`, `make contracts-check`, the path
  ratchets (`tests/web/test_api_routes_have_a_client.py` and the like; a route with no client yet goes
  to the list the guard provides for that, lowered by S106-43/44).
- One migration: `model_catalogue_grants` (`id, org_id, entry_id` FK cascade, `project_id` FK cascade,
  `granted_by, granted_at, request_id` nullable, unique `(entry_id, project_id)`), `model_requests`
  (section D5; index `(org_id, status)`). ORM models beside `ModelCatalogueRow`
  (`apps/api/src/tranibor_api/db/models/gateway.py`).
- `apps/api/src/tranibor_api/services/model_grants.py`: `grants_of(session, org) -> dict[entry_id,
  list[slug]]`, `grant(session, entry, project, by, request_id=None)` (idempotent), `revoke(...)`,
  `replace(session, entry, slugs, by)`, each writing its audit line. Pydantic schemas in
  `schemas/definitions.py`. **No route behaviour yet**: the new routes are not mounted in this story.
- Proof: service tests (idempotence, cascade when a project or an entry is deleted, audit), migration
  up and down, contract tests.

### S106-41 · feat(core,api,orchestrator): a model granted to a project runs there and nowhere else

Size L. Base S106-40.
- `packages/core/src/tranibor_core/models.py`: `CatalogueEntry` carries `granted_projects`;
  `ModelPolicy.check` takes the project and applies D3; the refusal sentence says the model is enabled
  for other projects only and that it can be asked for. Tiers refuse a non-enabled entry.
- Callers pass the project: `apps/orchestrator/.../activities/run_key.py`,
  `services/agent_sessions.py`, `services/code_sessions.py`, `services/conversation_models.py`,
  `services/model_catalogue.py` (`usable_names`, policy building with `model_grants.grants_of`).
- `routers/model_catalogue.py`: `_dto` returns `granted_projects`; `PATCH` accepts it
  (`model_grants.replace`); `GET …/models/usable` implements `include=all`, `availability`,
  `availability_reason`, `requestable`, `granted` (`pending_request_id` is filled by reading
  `model_requests`, no dependency on S106-42's code).
- Proof: resolver table (enabled; granted here; granted elsewhere; no project); one test per caller;
  an orchestrator test "no key is minted when the model is granted to another project"; usable with
  `include=all` in the three policy modes. A test that fails if a caller forgets the project.

### S106-42 · feat(api): a member asks for a model, an administrator decides

Size M. Base S106-40. New file `apps/api/src/tranibor_api/routers/model_requests.py` (mounted where
the catalogue router is), service `services/model_requests.py`.
- Create (D4, D5, D6, D7), list, approve (`project` → `model_grants.grant` with `request_id`;
  `organisation` → `enabled = True`), refuse, withdraw. Requestability is computed here from the row
  and its provider (a small pure function, shared later with S106-41 if both exist at merge time).
- The administrators are told through the personal notices (ADR 0364) when a request arrives, the
  asker when it is decided. **Adding a kind of personal notice is coordinated**: say so in the PR body
  and do not merge before the owner of that work is told.
- Proof: tests per transition and per right; the 409 in `enforce`; `data_warning` in `report`;
  deduplication; the 429; audit lines; a decided request cannot be decided again.

### S106-45 · feat(api): a discussion about a project uses the models granted to that project

Size S. Base S106-41 and S106-42. The owner's decision of 2026-12-27.
- `services/conversation_models.py`: the list of models, the choice and the check before each turn load the
  policy with the project the discussion is about (`scope_kind` `project`), when its person may start a run
  there. `services/data_reach.py`: that project's floor counts in the discussion's data class.
- No contract change, no migration.
- Proof: offered, chosen and called about the project; refused with no subject, about another project and to a
  reader; the next turn refused once the grant, the subject or the right is gone.

### S106-43 · feat(web): the administrator grants a model to projects and answers the requests

Size M. Base S106-40. Mocks first (`src/mocks/data.ts`, handlers).
- `components/model-entry.tsx`: "Enabled for" = everyone, or a list of projects (a multi-select of
  the organisation's projects), saved through `PATCH`. `components/model-catalogue.tsx`: a column and a
  filter "Enabled for" (everyone, some projects, nobody).
- A "Requests" tab on `/admin/models`: a `DataTable` (ADR 0265; search, pagination, bulk actions on
  top) of the pending requests with model, project, who, reason, the data warning; approve for the
  project, approve for everyone, refuse (reason required). History behind a status filter.
- `lib/api.ts`, messages en/fr (`// lang: fr-ok` on French lines), `lib/docs.ts`, `docs/usage.md`.
- Proof: component tests (each action, each state, the data warning), `make web-ci`; the bundle
  measure is reported in the PR, and the budget is **not** raised without the owner's word.

### S106-44 · feat(web): the Library shows every model and lets a member ask for one

Size M. Base S106-40. Mocks first.
- `app/library/models/page.tsx`: reads `usable?include=all`; a state column and a state filter
  (default `usable`); a project picker (the member's projects) that sets the context.
  `components/library-model-detail.tsx`: the state band (reuse the verdict band), "Ask for this model"
  opening a dialog (project, reason), the waiting request with "Withdraw", the reason when it cannot
  be asked for.
- "My requests" on the Library's models page (a filter or a small section): status and the decision's
  reason.
- Same lists of files to update as S106-16 and S106-17 (messages, docs links, e2e accessibility and
  letter case, `docs/usage.md`).
- Proof: page and component tests (each state, the dialog, withdraw, errors 409 and 429 said in
  words), `make web-ci`; bundle measure reported, budget not raised without the owner's word.

## 5. Order and merge

S106-40 first. S106-41, 42, 43, 44 in parallel on its branch. S106-43 and S106-44 both add messages,
API client functions and mocks: each keeps its additions in its own block so the second rebase is
mechanical. Merge order: 40, 41, 42, then 43 and 44.

## 6. End-to-end check (one deployment, then the next)

1. An entry disabled and granted to project A: a run of A with it goes through; the same agent in
   project B is refused before any key, with the sentence.
2. A member of B sees it `on_request` in the Library, asks with a reason; an administrator sees the
   request and approves for the project; the run of B goes through.
3. Policy in `enforce`, project with a `secret` connector, a `public` model: the request is refused
   when made, nobody is notified.
4. Refuse with a reason: the member reads it under "My requests".
5. Screens captured in light and dark.
