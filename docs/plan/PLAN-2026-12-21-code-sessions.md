# Plan 2026-12-21 — code sessions: a person's coding CLI on a project, and a work item handed back

Stream **S104**. Decision: [ADR 0344](../adr/0344-a-code-session-opens-a-person-s-coding-cli-on-a-project-under-a-key-of-its-own-and-hands-a-work-item-back.md).
Origin: the product owner's request of 2026-12-20 ("open the door Code beside Ask") and his answers of 2026-12-21:
the purpose is commercial, carried by control of the cost, `tranibor code --item FON-123` to unblock a developer, and
control of the sessions (no personal use); the credential is the organisation's by default, the person's lent AI
account when they declared one.

This page is the implementation's frame: the contract in full (S104-01), then one section per story with the files to
touch, the functions to reuse, the tests that prove it and what stays out. Where this page and the code disagree, the
code wins and this page is fixed in the same pull request.

## What the person sees

```text
$ tranibor code --item FON-123
FON-123 · Fix the totals rounding · held by you · workflow paused
  repository   git@github.com:acme/billing-api.git  (feat/fon-123-rounding, 3 commits ahead of main)
  last run     test · failed · 2 gates refused: tests, coverage
  credential   your Claude account (lent, serves billing-api)          ← or: the organisation's key · 20 USD · 8 h
  worktree     ../billing-api-FON-123
Starting claude… (the context is in .tranibor/code-session.md)
… the person works …
Session ended · 42 min · 3 commits · 5 files · —  (spend unknown: your own account)
Push feat/fon-123-rounding and hand FON-123 back? [rerun / resume / keep] rerun
Pushed. FON-123 runs its `test` step again.
```

`tranibor code --project billing-api` opens a session with no work item, in the current clone. `tranibor code list`
lists the person's sessions. In the console, Activity shows open sessions (kind *Code session*), the work item's
timeline says who held it and what they handed back, Costs groups by person, and **Administration › Code sessions**
holds the setting, the defaults and the open sessions with a **Revoke** button.

## The contract (S104-01, ADR 0001)

All of it lands in one contract pull request so the stories after it work in parallel against frozen types. Each
route it adds that no implementation serves yet is listed in `apps/api/tests/test_contract_conformance.py`
`CONTRACT_ONLY` (and `CONTRACT_ONLY_INPUTS` where it applies) with the story that serves it, and in
`tests/web/test_api_routes_have_a_client.py` `NO_CLIENT_YET` with the story that calls it; each implementation story
removes its own entries.

### Routes

| Method and path | operationId | Who | Answers |
|:--|:--|:--|:--|
| `POST /me/code-sessions?org=` | `openMyCodeSession` | a person's session (never an API token), `item:control` on the project | 201 `CodeSessionOpened` |
| `GET /me/code-sessions?org=&status=&cursor=&limit=` | `listMyCodeSessions` | the person | 200 `CodeSessionPage` (server-paged, ADR 0206) |
| `GET /me/code-sessions/{session_id}` | `getMyCodeSession` | the person | 200 `CodeSessionDto` |
| `POST /me/code-sessions/{session_id}/heartbeat` | `beatMyCodeSession` | the person | 200 `CodeSessionBeat` |
| `POST /me/code-sessions/{session_id}/close` | `closeMyCodeSession` | the person | 200 `CodeSessionClosed` |
| `GET /orgs/{org}/code-sessions?project=&person=&status=&cursor=&limit=` | `listOrgCodeSessions` | an organisation administrator (all), a project maintainer (their projects) | 200 `CodeSessionPage` |
| `POST /orgs/{org}/code-sessions/{session_id}/revoke` | `revokeCodeSession` | the same | 200 `CodeSessionDto` |
| `GET /work-items/{id}/handoff` | `getWorkItemHandoff` | `item:control` on the item's project | 200 `WorkItemHandoff` |

### Schemas

- `CodeSessionTool`: `claude-code`, `opencode`. `CodeSessionPlace`: `local`, `platform`.
  `CodeSessionCredential`: `gateway`, `subscription`. `CodeSessionStatus`: `open`, `closed`, `expired`, `revoked`,
  `failed`. `CodeSessionThen`: `rerun`, `resume`, `keep`.
- `CodeSessionOpen` (body): `project` (string, the project's slug; required), `work_item` (string or null: an id or a
  key such as `FON-123`), `tool` (default `claude-code`), `place` (default `local`), `credential` (`organisation`,
  `personal` or null for the rule), `model` (string or null: an alias the organisation allows), `workspace_url` (string
  or null: the remote URL of the clone the CLI runs in, declared, for the record), `client` (object or null:
  `cli_version`, `tool_version`, strings of at most 64 characters).
- `CodeSessionDto`: `id`, `org` (slug), `project` (slug), `project_id`, `work_item_id` (nullable), `work_item_key`
  (nullable), `user_id`, `user_display` (nullable), `tool`, `place`, `credential`, `provider` (nullable, `anthropic`
  for a subscription), `model` (nullable), `status`, `reason` (nullable: `closed`, `expired`, `no_heartbeat`,
  `revoked`, `budget_exceeded`, `failed`), `budget_usd` (nullable: null for a subscription), `spent_usd` (nullable:
  unknown is null, never 0), `tokens` (nullable `{input, output, cache_read, cache_write}`), `opened_at`,
  `expires_at`, `last_seen_at`, `closed_at` (nullable), `workspace_url` (nullable), `final_head` (nullable), `revisions`
  (nullable integer), `files_changed` (nullable integer), `pushed` (nullable boolean), `then` (nullable
  `CodeSessionThen`), `no_change` (boolean), `revoked_by` (nullable display), `revoke_reason` (nullable).
- `CodeSessionAccess`: `model_door_url` (nullable), `model_key` (nullable; present once, in the answer that opens a
  gateway session; null on a subscription), `model` (nullable), `mcp_url`, `mcp_token`, `expires_at`,
  `heartbeat_seconds` (300).
- `CodeSessionOpened`: `session` (`CodeSessionDto`), `access` (`CodeSessionAccess`), `handoff` (`WorkItemHandoff` or
  null).
- `CodeSessionBeat`: `status`, `expires_at`, `reason` (nullable), `revoke_reason` (nullable), `spent_usd`
  (nullable). A beat on a session that is no longer `open` answers 200 with its status, so the CLI can stop the tool
  and say why; it never answers 404 for the owner.
- `CodeSessionClose` (body): `final_head` (nullable, 40 hex), `revisions` (integer ≥ 0, the commits made), `files_changed` (integer ≥ 0),
  `pushed` (boolean), `then` (`CodeSessionThen`, required when the session holds a work item, refused otherwise).
- `CodeSessionClosed`: `session` (`CodeSessionDto`), `handed_back` (nullable `CodeSessionThen`), `work_item_action`
  (nullable string: the action applied, `rerun_stage`, `resume`, or null for `keep`).
- `CodeSessionRevoke` (body): `reason` (string, 1 to 500 characters, required).
- `CodeSessionPage`: the convention of the other server-paged lists (`items`, `next_cursor`).
- `WorkItemHandoff`: `work_item_id`, `key` (nullable), `title`, `state`, `state_display`, `paused`, `fields` (object),
  `workspace` (nullable `HandoffWorkspace` `{url, name, base_ref, work_ref, head}`; `work_ref` and `head` nullable),
  `specification` (nullable markdown), `recap` (nullable `{run_id, stage, text, truncated, withheld}`),
  `refused_gates` (array of `{name, detail, annotations}`), `check_log` (nullable `HandoffCheckLog` `{lines, truncated, ref}`: the last CI log),
  `pending_question` (nullable `{request_id, kind, text}`), `held_by` (nullable `{code_session_id, user_display,
  since}`), `last_run` (nullable `{id, stage, status, ended_at}`).
- `OrgDto` and `OrgUpdate` gain `code_sessions` (`on` or `off`, default `off`), `code_session_budget_usd` (number,
  default 20, `> 0`, `≤ 500`) and `code_session_max_hours` (integer, default 8, 1 to 12).
- The activity's kind enum (its four places in `openapi.yaml`) gains `code_session`; `ActivityEntry` gains what an
  entry of that kind shows and the others do not have (optional: `tool`, `credential`, `person`); read the schema and
  add only what is missing.
- The cost report's `group_by` (its four operations) gains `person` and `code_session`.
- **Neutral names** (ADR 0181, guarded by `tests/architecture/test_contracts_speak_no_trade.py`): a repository is a
  `workspace`, a branch a `ref`, a commit a `revision`, the CI's log a `check_log`. The prose may say repository and
  branch; the names may not.

### Problem codes

`code_sessions_off` (403), `code_session_requires_session` (403), `place_not_offered` (422),
`subscription_not_for_tool` (422), `model_not_allowed` (422), `model_door_not_configured` (409), `budget_spent`
(409), `work_item_closed` (409), `work_item_run_in_flight` (409), `work_item_held` (409), `then_required` (422),
`then_without_work_item` (422), `code_session_not_open` (409, close or revoke of a session that ended), and, from
the lent accounts' obstacles, `project_subscriptions_off`, `no_lent_subscription`, `lent_not_for_this_project`,
`lent_at_rest`, `masking_required` (422 when the person asked `credential: personal`).

## Waves

| Wave | Stories, in parallel | Base branch |
|:--|:--|:--|
| 0 | S104-00 (this page, the ADR, the backlog, the status) | `main` |
| 1 | S104-01 (the contract) | S104-00 |
| 2 | S104-02 (sessions in the API), S104-03 (the handoff), S104-04 (the launch module), S104-05 (the model door), S104-08 (the console) | S104-01 |
| 3 | S104-06 (spend, expiry, activity, costs), after S104-02; S104-07 (the CLI), after S104-02, -03, -04 | their parents |
| later | S104-09 to S104-13 | — |

Each story is one pull request, stacked on its base, squashed when merged; a child is rebased by cherry-picking its own
commits after its parent's squash. Only S104-02 adds a migration (it carries the ledger's column too), so the
migration chain has one new head. Rows of `docs/plan/status/S104.md` are adjacent: a conflict there is resolved by
taking both rows.

## Stories

### S104-00 · docs(adr, plan): a code session opens a person's coding CLI on a project, under a key of its own, and hands a work item back

ADR 0344, this page, the backlog's stories, the stream's status file and its line in `STATUS.md`, the amendment
notes at the head of ADR 0154 and ADR 0262.

### S104-01 · contract(api): code sessions, a work item's handoff, the organisation's setting, the activity's kind and the cost groupings

Only `packages/contracts/openapi.yaml` and what is generated from it (`make contracts`: `packages/contracts/ts/api.ts`),
the two guards' entries named above, and the API's schemas only where the conformance test needs the setting's fields
(`OrgDto`, `OrgUpdate` in `apps/api/src/tranibor_api/schemas/identity.py` with defaults; the router writes them in
S104-02). Copy the shape of `/me/runners` (contract at the path `listMyRunners`) and of the automations setting (S102-10:
`automations` in `OrgDto`, `OrgUpdate`). **Proves**: `make contracts-check`, `test_contract_conformance.py`,
`test_api_routes_have_a_client.py`, the examples validate. **Does not prove** any behaviour.

### S104-02 · feat(api): a code session opens on a person's session, beats, closes and is revoked, under the organisation's key or the person's lent account

The heart of the stream. Files:

- **Switch**: `Settings.code_sessions: bool = False` (`TRANIBOR_CODE_SESSIONS`) and `Settings.model_door_url: str = ""`
  (`TRANIBOR_MODEL_DOOR_URL`) in `apps/api/src/tranibor_api/config.py`, beside `lent_subscriptions`; off: every route
  of the stream answers 404 (copy `lent_subscriptions.served` / `require_served`).
- **Setting**: `packages/core/src/tranibor_core/code_sessions_setting.py` (copy `automations_setting.py`:
  `ORG_SETTING = "code_sessions"`, `code_sessions_enabled_of`, the two numbers with their defaults and bounds); the
  organisation router (`routers/projects.py`: `_display_fields`, `_refuse_admin_switches`, the write loop of
  `update_org`, `_audited`).
- **Model**: `apps/api/src/tranibor_api/db/models/code_sessions.py` (`CodeSession(Base, PkMixin, TimestampMixin)`,
  columns of `CodeSessionDto` plus `gateway_key_id`, `mcp_token_id`, `spend_collected` (bool), `item_paused_by_session`
  (bool); check constraints on `tool`, `place`, `credential`, `status`); imported in `db/models/__init__.py`; added to
  `tests/architecture/fixtures/model_metadata.json` (and `model_public_names.json` if the guard asks).
- **Migration** `migrations/versions/20261221_HHMM_code_sessions.py`, chained on the head of `origin/main` when the
  branch is cut (check `test_the_core_has_one_head`): the table, `ENABLE` and `FORCE ROW LEVEL SECURITY`, the
  organisation isolation policy of `automation_grants`; `cost_ledger.code_session_id` (nullable, FK `code_sessions.id`
  `ON DELETE SET NULL`, indexed). A test of the migration on PostgreSQL under RLS (`test_<name>_migration.py` pattern).
- **Service** `apps/api/src/tranibor_api/services/code_sessions.py`:
  - `open_session(...)`: refuse `place == platform` (`place_not_offered`); refuse an API token
    (`decision_session.holds_a_person_session`: the console's cookie, a frame token or a surface session, as a decision does; the principal's `credential`, not its `kind`, says it); `item:control` on the
    project; the organisation's setting; resolve the credential (below); for a work item, the refusals of ADR 0344
    point 8 and the pause through `services/work_item_controls.apply_control` (action `pause`, the reason), then
    `item_paused_by_session = True`; mint the key (below); mint the MCP token (below); write the row; audit
    `code_session.opened`; a timeline event on the item (`tranibor.workitem.code_session`, added to `EventType`; the timeline shows it as a `comment` entry). All in one transaction; a failure after the mint revokes the
    key (idempotent, ADR 0008).
  - **Credential**: a function `code_session_credential(...)` that reuses `tranibor_core.placement._lent_obstacles`
    (make a public wrapper in `placement.py` rather than importing a private name; keep run-only obstacles out:
    `NO_WORK_OWNER`, `NOT_FOR_A_RUNNER`, `LENT_RESERVED`, `LENT_MODEL_NOT_SERVED`, `PROVIDER_HOST_DENIED`) with
    `LentAccounts(await lent_choices(...), project.id)` and the switch `org_project_subscriptions`. `opencode` is always
    `gateway` (`credential: personal` on `opencode` is `subscription_not_for_tool`). Unit-test the function alone, as
    `packages/core/tests/test_placement*.py` do.
  - **Key**: like `agent_sessions.mint_key` (`services/agent_sessions.py` ~362): reserve with `services/budgets`
    (`lock_budget_scopes`, `reserve`, the project day and organisation month caps) capped by the organisation's
    `code_session_budget_usd`; `gateway.ensure_team(project team)`; `gateway.mint_key(metadata={project, work_item,
    code_session, user, tool}, budget_usd, ttl_s=max_hours*3600, models=[model])`; `GatewayKeyRow(run_id=
    f"code:{id}")`; the key goes into the answer only, never into the secret store or a log. The model: the
    organisation's default for the backend of the tool, or `model` when the organisation allows it (find how a
    conversation's `model_choice` is checked, S63-92, ADR 0327, and reuse it); `model_not_allowed` otherwise.
  - **MCP token**: find how `tranibor tokens create --scope mcp:write --project` mints a token (the tokens router and
    service) and call that service with an expiry at the session's, bound to the project; keep its id; the token in
    the answer only. `mcp_url` = `tenant_host.org_base_url(org)` + `/mcp/projects/{org}:{slug}` (no new `public_url` read). The token is minted inline as `POST /me/tokens` does: no token service exists.
  - `beat(...)`: owner only; updates `last_seen_at`; answers the status of a session that ended (never 404 to its
    owner).
  - `close(...)`: owner only, `open` only; `then` rules; revoke the key and the MCP token; for a work item:
    `rerun` → the `rerun_stage` control on the last run that did not succeed, `resume` → `resume`, `keep` → nothing,
    and in every case the hold is released; audit, timeline. Spend booking is S104-06's: leave `spend_collected`
    false and call a hook S104-06 fills (a function that does nothing yet is acceptable if a test names it).
  - `revoke(...)`: organisation administrator, or maintainer of the project; reason required; revoke key and token;
    release the item paused; audit `code_session.revoked`; timeline.
  - `list_mine`, `list_org` (server-paged; filters), `get_mine`.
- **Routers**: `routers/me_code_sessions.py`, `routers/org_code_sessions.py` (organisation lookup through
  `services.organisations.organisation_by_slug`, never a router-private helper), mounted in `main.py`; remove the
  `CONTRACT_ONLY` entries of these routes.
- **Tests** (`apps/api/tests/test_code_sessions.py`, with `FakeGateway`): opened with the organisation's key (the key
  minted with the budget and TTL, the row, the audit); refused for an API token, setting off, switch off (404), no
  `item:control`, `place: platform`; the lent account serves when it covers the project and not otherwise (one test
  per obstacle code); `opencode` never on a subscription; a subscription session mints no key and returns
  `model_key: null`; budget spent → 409 and nothing minted; the item paused and held, `work_item_run_in_flight`,
  `work_item_held`, `work_item_closed`; close with `rerun`, `resume`, `keep` applies the right control and revokes key
  and token; revoke by a maintainer and by an administrator, refused to another member; a beat after a revoke tells
  the status; RLS: another organisation's session is invisible (PostgreSQL suite). **Does not prove**: a real LiteLLM,
  a real Claude Code.

### S104-03 · feat(api): a work item's handoff says what a person needs to take it over

`GET /work-items/{id}/handoff`, `item:control`. A service `services/work_item_handoff.py`:

- **Repository**: the item's lead repository (`services/work_item_repository.repository_view`), the work branch from
  the `ChangeRequest` row when there is one (`db/models/change_requests.py`: `branch`, `head`), else from the last
  run's stage input `delivery.repo.work_branch` (and `base_branch`), else null.
- **Specification**: the item's specification artifact when it has one (the content route
  `/work-items/{id}/artifacts/spec_markdown/content` exists; reuse its reader), else null.
- **Recap**: the last ended run's journal (`GET /runs/{id}/events`'s reader) through
  `tranibor_core.recap.parse_journal` and `build_recap(events, stage=..., task=..., max_chars=8000)`.
- **Refused gates**: move or wrap `gate_failures_of` (orchestrator, `activities/gates.py`) so the API reads the same
  verdicts from the run's `gate.outcome` events without importing the orchestrator (respect the layering guards; a
  pure reducer in `tranibor_core` both import is the expected shape). Done: `tranibor_core.gate_verdicts.refusals`; `annotations` is the list of points the verdict
  names, as the platform keeps them. `recap.withheld` is true, and its text empty, when
  the project's `sandbox.prompt_injection` is `block` (the default) and the recap holds an excerpt the guard flags;
  under `warn` or `ignore` the flagged excerpt alone is replaced.
- **CI log**: the last 200 lines of `item.documents["ci_logs"]`, through the platform's redaction
  (`tranibor_core.redaction`), with `ci_ref`.
- **Question**: the item's `pending_request` (its payload's question text).
- **Held by**: an open code session that holds the item, read from `code_sessions` if the table exists on the branch,
  else null (S104-02 lands the table; if this story merges first, `held_by` is filled by S104-02's pull request).
- **Tests** (`apps/api/tests/test_work_item_handoff.py`): each section filled from fixtures and empty when absent; a
  secret in the CI log is redacted; an injection-flagged message is withheld from the recap; a person without
  `item:control` is refused; another organisation's item is 404. **Does not prove** a real CI log from a real forge.

### S104-04 · feat(core): a code session's launch is planned in one pure module

`packages/core/src/tranibor_core/code_launch.py`, no I/O: from a session (tool, credential, model, model door URL,
key, MCP URL, MCP token, the context file's path, the platform's version) return a `CodeLaunch(command, env, unset,
files)`:

- **claude-code, gateway**: `command = ["claude", "--mcp-config", <file>, "--settings", <file>, <first prompt>]`
  (check the flags against the Claude Code version the runner pins in `packages/runner/.../backends/versions.lock`);
  `env`: `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, the model pins exactly as `ClaudeCodeBackend.model_env` does
  (`ANTHROPIC_DEFAULT_*_MODEL`, `ANTHROPIC_SMALL_FAST_MODEL`, `CLAUDE_CODE_SUBAGENT_MODEL`), and the quiet variables
  that make sense for a person (no `CLAUDE_CODE_MAX_OUTPUT_TOKENS` override); `unset`: `ANTHROPIC_API_KEY` and any
  other model variable the person's shell may carry.
- **claude-code, subscription**: no model variable; `unset` removes `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`,
  `ANTHROPIC_API_KEY` so the person's own sign-in is used; the MCP configuration as above.
- **opencode, gateway**: a configuration file (`OPENCODE_CONFIG` if the pinned opencode reads it, else an
  `XDG_CONFIG_HOME` of the session, as `backends/others.py` does) with the provider pointing at the model door, the
  model named so that prompt caching works (the S4-14 lesson: the model id carries `claude` or `anthropic`; read how
  the runner's opencode configuration fixed it), and the MCP server as `{"type": "remote", "url", "enabled": true,
  "headers": {"Authorization": "Bearer …"}}`.
- **The first prompt**: a fixed English sentence asking the tool to read `.tranibor/code-session.md` first, then to
  wait for the person; nothing from the work item is interpolated into the command line.
- The CLI cannot import the runner (`tools/cli_binary/build.py` `FORBIDDEN_MODULES`): this module copies the few
  constants it needs and a test pins them equal to the runner's (`packages/runner/tests/`, which may import both).
- **Tests** (`packages/core/tests/test_code_launch.py`): each of the three plans; the key never appears in `command`;
  `unset` holds the provider variables; the pins equal `ClaudeCodeBackend.model_env`'s. **Does not prove**: a real
  `claude` or `opencode` starts with them.

### S104-05 · feat(chart): the model door routes a hostname of its own to the gateway's inference paths only

`charts/tranibor/values.yaml`: `global.codeSessions.enabled` (false), `global.codeSessions.modelDoor.hostnames` ([]),
`.url` (""). Templates: a route of its own (`tranibor-model-door`) of the same kind, class and gateway as the API's
(`httproute` or `ingress`, as `door.hostnames` does for `/outposts`), to the LiteLLM service, with **exact or prefix
matches only for** `/v1/messages`, `/v1/messages/count_tokens`, `/v1/chat/completions`, `/v1/models`; the API and the
workers get `TRANIBOR_CODE_SESSIONS` and `TRANIBOR_MODEL_DOOR_URL` (default `https://<first hostname>`); a hostname
that is also the console's, the API's, a run door's or the outposts' door's fails the render (copy that check). The
gateway's network policy admits the ingress controller to its port when the door is on. **Tests**:
`tests/charts/test_model_door.py` (rendered routes match only those paths; `/key/generate`, `/spend/logs`, `/ui` are
not routed; a duplicate hostname fails; off renders nothing), `make charts-lint`. `docs/deployment.md`: a section
"The model door" (what it exposes, TLS, the egress of the developers' machines, the rate limit to set at the edge).
**Does not prove**: a real ingress (S104-10).

### S104-06 · feat(api): a code session's spend reaches the ledger, a silent session expires, and both are seen in Activity and Costs

After S104-02.

- **Spend**: `book_code_session_spend(session)` reads `gateway.spend(gateway_key_id)` (with the read-back of
  `outcome._read_back`, ADR 0289: LiteLLM writes spend in batches), prices it like a run (`priced_spend`, the
  organisation's overrides), writes one `CostLedger` line `kind="model"`, `code_session_id`, `user_id`, `project_id`,
  `work_item_id`, `model`, `backend=tool`, tokens; sets `spend_collected`, `spent_usd`, `tokens`. Idempotent. Called by
  close and revoke, and by the sweep.
- **Sweep**: a periodic task of the API's workers (find how an `agent_sessions` conversation is closed on inactivity,
  `idle_close_minutes`, and use the same scheduler) that expires sessions with no beat for 20 minutes or past
  `expires_at`: revoke key and token, release the item (paused), timeline, a personal notice to the owner, book the
  spend. A beat between two sweeps keeps it open.
- **Spend while open**: the beat's `spent_usd` reads the gateway's current spend (cached for a minute), so the CLI and
  Activity show it live; `budget_exceeded` closes the session when the gateway refuses on the cap.
- **`no_change`**: true for a closed session with `spent_usd > 0` and `commits == 0`.
- **Activity**: `services/activity.py` gains `_code_session_entries` and `_code_session_of_event`, `ActivityFilters`
  and the stream; an entry names the person, the project, the item, the tool, the credential, the elapsed time and the
  spend (null for a subscription: "—").
- **Costs**: `routers/costs.py` `GROUPS` gains `person` (`CostLedger.user_id`) and `code_session`
  (`CostLedger.code_session_id`), `GROUP_PATTERN`, `_readable_keys` (a person's display name, a session's
  `tool · project · opened_at`).
- **Tests**: spend booked once at close (twice called, one line); revoked and expired sessions booked by the sweep;
  a session that beats is not expired; `no_change`; the activity lists an open session and not another organisation's;
  the cost report groups by person and by session. **Does not prove**: LiteLLM's real batching delay.

### S104-07 · feat(cli): `tranibor code` opens a session, starts the person's coding CLI on it, and hands a work item back

After S104-02, -03 and -04. A new module `packages/cli/src/tranibor_cli/code.py`, registered as a Typer sub-app
`code` with a callback that runs when no sub-command is given (`invoke_without_command=True`), and `code list`:

1. **Arguments**: `--item KEY|ID`, `--project SLUG` (default: the project whose repository matches the clone's
   `origin`, else refused with the list), `--tool claude-code|opencode` (default `claude-code`), `--credential
   organisation|personal`, `--model`, `--dir PATH` (the clone; default the current directory), `--no-worktree`,
   `--then rerun|resume|keep` (skips the question), `--org`.
2. **Checks before opening**: the tool's binary is on `PATH` (`claude` or `opencode`; else a sentence and its install
   link); a person's session (a token profile is refused locally with the same sentence as `decision_requires_session`);
   the clone is a git repository whose `origin` names the project's repository (normalise SSH and HTTPS); a dirty
   tree is refused for `--item` without `--no-worktree`.
3. **Open**: `POST /me/code-sessions?org=` with the clone's remote and the versions (`claude --version`).
4. **For `--item`**: from the handoff, `git fetch origin <work_branch>`, `git worktree add ../<repo>-<KEY>
   <work_branch>` (or a switch with `--no-worktree`), write `.tranibor/code-session.md` (the handoff as markdown:
   title, state, question, refused gates, CI log tail, recap, specification, fields) and add `/.tranibor/` to
   `.git/info/exclude`.
5. **Start**: the plan of `tranibor_core.code_launch`; files written under a private directory of the session
   (`$XDG_RUNTIME_DIR` or the user cache, mode 0700, removed at exit); the tool started as a child in the foreground,
   its terminal inherited; a background thread beats every `heartbeat_seconds`, and on a beat that says the session
   ended (revoked, expired) it prints why and ends the child (SIGTERM, then SIGKILL after 10 s).
6. **End**: counts commits ahead of the base and files changed (`git rev-list --count`, `git diff --stat`); for
   `--item`, asks push and `rerun` / `resume` / `keep` (or `--then`); pushes with `git push origin <branch>` (the
   person's own credentials; a refused push is said and the session is closed with `pushed: false` and `keep`);
   `POST .../close`; prints duration, commits, files, spend ("—" when unknown). Ctrl-C reaches the child first; a
   second Ctrl-C closes the session with `keep`.
7. **`tranibor code list`**: the person's sessions (status, project, item, tool, credential, duration, spend), `--json`.
8. **Docs**: `make docs-cli`; a page `docs/site/use/code.md` (what a session is, the two credentials, `--item`, what a
   local session does not guarantee — ADR 0344 point 10 word for word in substance —, troubleshooting) and its test
   in `tests/docs/` if the site's guards ask; the terminal page links to it.
9. **Tests** (`packages/cli/tests/test_code.py`, respx for the API, a fake `claude` script on `PATH` that records its
   arguments and environment, a real temporary git repository with a bare remote): a free session starts the tool with
   the plan's variables and no key on its command line; a subscription session starts it without any model variable;
   `--item` checks out the branch, writes the excluded context, pushes, closes with the chosen `then`; a revoke seen at
   a beat ends the child; a token profile is refused; no binary is refused; the files of the session are removed at
   exit. **Does not prove**: a real Claude Code or opencode against a real model door.

### S104-08 · feat(web): the console shows code sessions in Activity, holds their setting, and lets the people who govern a project revoke one

Against the contract of S104-01 and the mocks (`apps/web/src/mocks/`), so it runs beside S104-02:

- **Administration › Code sessions** (`/admin/code-sessions`, copy `/admin/automations`): the setting `code_sessions`,
  the session budget and the maximum hours (`PATCH /orgs/{org}`), a sentence of what a local session guarantees and
  does not (ADR 0344 point 10), the open sessions (`listOrgCodeSessions`) with **Revoke** asking for a reason.
- **Activity**: the kind `code_session` in the filter and its rendering (person, project, item, tool, credential,
  elapsed, spend or "—"); a session's pane links to its work item.
- **A work item's page**: "Held by <person>'s code session since …" is **not built** here (S104-13 builds it). `WorkItemDto` carries no
  `held_by`; only `getWorkItemHandoff` does, and reading it would add one call to every item page. It waits for the API to
  put `held_by` on the item (or for a page that already loads the handoff, such as the one `tranibor code --item` reads).
- **Costs**: the groupings `person` and `code_session` in its selector.
- i18n in `admin.en.ts` and `admin.fr.ts` (and the other message modules touched), English in code.
- **Tests** (`apps/web/tests/code-sessions-admin.test.tsx`, `activity-code-sessions.test.tsx`): the setting saves; a
  revoke without a reason sends nothing; the list renders a subscription session's spend as "—"; the activity filter.
  `make web-ci` (bundle budget). **Does not prove**: the pages against a live API.

### Later (not in the first waves)

- **S104-09 · feat(api, cli): a subscription session declares its tokens** from the vendor CLI's own report, labelled
  as the person's declaration (ADR 0344, alternatives: only as a declaration).
- **S104-10 · deploy: the model door on the operator's instances** (outside this repository: the hostname, its
  certificate, the values, the egress of the developers' machines; proof: a real `tranibor code` on dev, then prod).
- **S104-11 · docs(adr): the hosted place** (ADR 0344 point 11), before any code: written as
  [ADR 0349](../adr/0349-a-code-session-may-run-in-a-sandbox-of-the-platform-reached-through-a-relay-where-no-personal-use-is-prevented-not-observed.md),
  proposed; it opens S104-14 to S104-22 (the contract, the runner's terminal and push, the pod and its caps, the relay,
  the CLI's attach, the console's terminal, the chart's egress identity, the subscription, the page of what is kept).
- **S104-12 · feat(vscode, mcp): the editor and the MCP door read a work item's handoff** (`getWorkItemHandoff` as a
  tool; the editor opens a session).
- **S104-13 · contract(api), feat(api,web): a work item says which code session holds it.** `WorkItem` gains an
  optional, nullable `held_by` (`HandoffHeldBy`), left out of the answer while no open, unexpired session holds the
  item; it is read for a whole page in two queries (`services/code_session_holds.py`, shared with the handoff), so it
  is on the list items too. The item page shows "Held by … in a code session since …" and why it is paused;
  `tranibor items show` prints the holder. This builds the line S104-08 left out.

## Checks every story runs before its pull request

- `uv run ruff check` and `ruff format --check` on the touched paths (and `tests/`), `uv run mypy` on the touched
  packages, the touched tests with at most `-n 4`; `make contracts-check` when the contract moved; `make docs-cli` when
  the CLI moved; `make web-ci` for the console; `make charts-lint` for the chart.
- `tools/check_english.py` (no French outside `lang: fr-ok`), `uv run python tools/check_commit_identity.py
  origin/main HEAD` (DCO, the single identity, no session link, no model name).
- The story's row in `docs/plan/status/S104.md`, saying what it proves and what it does not.
- No secret-shaped literal without `gitleaks:allow`.
