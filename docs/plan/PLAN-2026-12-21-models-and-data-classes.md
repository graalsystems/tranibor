# Plan 2026-12-21 — models and data classes: providers served through the gateway, and what a model may see

Stream **S106**. Decisions: [ADR 0350](../adr/0350-a-declared-provider-can-be-served-through-the-deployment-s-gateway.md)
(a declared provider can be served through the deployment's gateway, and a model states what it does with data) and
[ADR 0351](../adr/0351-data-classes-bound-the-model-a-run-may-use.md) (data classes bound the model a run may use).
Origin: the product owner's request of 2026-12-21: connect an aggregator of models with two inference keys, show every
model in the administration, show the usable ones to members in the Library with price, vendor, modalities and what they
do with data, offer free models by default, and decide whether providers should be plugins.

This page is the implementation's frame: what was found, the decisions, then one section per story with the files to
touch, the proof and the order. Where this page and the code disagree, the code wins and this page is fixed in the
same pull request.

## What was found

Checked on `main` at `2f5491425`:

| Subject | State |
|:--|:--|
| Admin catalogue | **Exists** (ADR 0060): `/admin/models`, modes `open` and `curated`, enable and disable, roles, usages, a price override, tiers. One `model_catalogue` table per organisation. |
| Providers | **Exist** (ADR 0258, S91): the `model_providers` resource, platform and organisation levels, kinds `litellm`, `openai-compatible`, `openrouter` and `direct`, a sealed key, the Models › Providers page, an OpenRouter adapter. |
| …but | **No run goes through a declared provider.** The orchestrator never reads `model_providers`, `openrouter` is not in the adapters' registry, the catalogue sync reads only the deployment's gateway, and Ask mints a key at the provider and posts to the gateway. The adapter has never seen a real key. |
| Members' list | `GET /orgs/{org}/models/usable` exists, `/admin/models` is readable by any member. There is no Library page for models. |
| Metadata | No output modality, description, reliable vendor, nor any notion of free, retention or training. The precedent to copy is the search engines' `data_handling` (ADRs 0083, 0324), bounded by a ceiling, "unknown fails the bound". |
| Guards | The masking of secrets, the personal-data floor, the spans and the token counts all live in the **embedded gateway**, driven by the metadata of the run's key (`llm_guardrail.py`). A direct call to a provider bypasses them. |
| Network | A deployment's namespace may reach no model provider directly; the only way out for a model call is the gateway. |
| An aggregator's free tier | A shared daily request quota for the whole account, endpoints whose availability is not stated, no retention guarantee. A run of an agent makes tens to hundreds of calls. |
| Plugins | An organisation's plugin carries no code in the platform's processes (ADR 0096); `ProviderKind` is a closed list; no plugin touches model routing. |

## Decisions

Frozen for the stories; each is argued in the ADRs.

- **D1 · Routing.** A platform provider of kind `openrouter` is served by the deployment's gateway
  (`served_through: gateway`). The chart renders a wildcard route `openrouter/*` whose key is an environment variable.
  A catalogue entry from it is named `openrouter/<id>`. A run's key stays a key of the embedded gateway
  (`models=[…]`, budget, guard metadata). The orchestrator, Ask and the model gate keep their path. The direct mode of
  ADR 0258 §6 stays written, not wired, out of scope.
- **D2 · Secrets.** The gateway's key is a secret of the deployment, held by the operator. The provider declared in
  the console holds the same key, sealed, for discovery only (list, prices, standing of the account). No key in git,
  in a pull request, in a log.
- **D3 · Sync.** Per provider; an entry from a declared provider is born disabled whatever the mode; `missing_since`
  touches only the same provider's rows; the daily refresh enables nothing.
- **D4 · Facts of a model.** `vendor`, `description`, input and output modalities, `max_output_tokens`, `free`,
  `expires_at`, `tags` (administrator) and `data_handling = {retention_days, training_use, hosting, region, assurance,
  terms_ref}` (`null` is unknown). The provider declares, an administrator attests by an override, as for
  `price_override`.
- **D5 · Data classes.** A fixed scale `public < internal < secret`. Classified sources: connectors (and their
  operations), knowledge bases (`restricted` means at least `secret`), projects (a floor), web search (`public`), and
  anything undeclared takes the organisation's default class (`internal`). A rule per class is a list of alternatives
  (OR), each a conjunction of conditions on facts; **an unknown fact satisfies no condition**. Modes `off` (default,
  nothing changes on upgrade), `report`, `enforce`.
- **D6 · Application.** One computation, called beside every existing `model_refusal`. Selectors grey a model with the
  reason; a refusal names the source that raised the class and the guarantee that is missing.
- **D7 · Library.** `/library/models` is the member's view (usable models). `/admin/models` stays the management page.
- **D8 · Free models.** Never enabled by a sync, never in a default tier. A model without a price is not free.
- **D9 · Plugins.** No provider as a plugin. Plugins declare the **data class** of their servers.

Grammar of an alternative (every key optional, `{}` is any model): `tag`, `vendor`, `provider`, `model` (a glob on the
name), `max_retention_days`, `training_use: false`, `assurance: [contract|declared]`,
`hosting: [on_premise|vendor|aggregator]`, `region: [...]`. No comparison of versions.

The core's default rules: `public: [{}]`; `internal: [{max_retention_days: 0}, {hosting: [on_premise]}]`;
`secret: [{max_retention_days: 0, assurance: [contract]}, {hosting: [on_premise]}]`. An organisation's own rules are
written by its administrator through the API; none belongs in this repository.

## Waves

| Wave | Stories | Why this order |
|:--|:--|:--|
| 0 | S106-00, S106-01 | Decisions, then a real trial of the gateway path before any code depends on it. |
| 1 | S106-02 | The contract, once, so the rest work against frozen types. |
| 2 | S106-03 to S106-09 | The chart, the adapter, the per-provider sync, the resolution, the attestation, the refresh, the price rule. |
| 3 | S106-10 to S106-15 | The data classes: the pure module, the classes on sources, the policy, the check, the usable list, the report. |
| 4 | S106-16 to S106-20 | The console, mock data first (`src/mocks/data.ts`). |
| 5 | S106-21 | A route that reaches only endpoints that keep nothing. |
| 6 | S106-22, S106-24 | Plugins' descriptors and remote servers' hints. |
| 7 | S106-26, S106-27 | Corrections: a policy that is `off` changes nothing a member sees; the gateway's listing does not show a provider's route as a wildcard. |

## Stories

### S106-00 · docs: models served through the gateway, and data classes

**Goal.** Write the two decisions, this plan and the stream's registration. Size S.

**Files.** `docs/adr/0350-…`, `docs/adr/0351-…`, the "amended by" notes of ADRs 0258 and 0060, `docs/adr/README.md`,
this page, `docs/plan/08-backlog.yaml`, `docs/plan/status/S106.md`, `docs/plan/STATUS.md`.

**Proof.** `uv run pytest tests/docs -n 4`, `tools/check_english.py`, `tests/licences/test_no_operator_in_core.py`.
It proves the decisions are written, indexed and linked; it proves no behaviour.

### S106-01 · spike: an aggregator behind the embedded gateway (no code is merged)

**Goal.** Answer the six questions of ADR 0350's section "Checked against a live gateway" with a real request and
response for each. Size M. Depends on an account with purchased credit (a free account has a daily quota too small to
count costs).

**What to do.** Locally, run the embedded gateway of `compose.yaml` (pinned image) with a trial configuration and the
trial key read from the environment, and answer yes or no to:

- (a) the route `model_name: "openrouter/*"` → `model: "openrouter/*"` serves a free model of the aggregator;
- (b) a virtual key restricted to that model calls it and is **refused** on any other `openrouter/…` model;
- (c) a `pre_call` guard can write the provider-routing field of the body and a field sent by the client does not
  win; a request for zero-retention routing on a model without such an endpoint is refused by the aggregator;
- (d) after a paid call, the key's spend is above zero and tokens are counted; after a free call the cost is zero and
  tokens are counted;
- (e) a route `openrouter-zdr/*` mapped onto `openrouter/*` works;
- (f) streaming and a tool call go through.

**Deliverable.** A section "Checked on 2026-12-xx" in ADR 0350, in a docs pull request. If (b) or (d) is no, **stop**:
the plan is discussed again (do not improvise a database-backed model store).

### S106-02 · contract(api): model facts, providers served through the gateway, data classes

**Goal.** Freeze the types. Size M. Depends on S106-00.

**Files.** `packages/contracts/openapi.yaml` (then `make contracts`), `packages/contracts/schemas/plugin-server.schema.json`.

**What to do.**
- New schemas: `ModelDataHandling` (D4), `DataClass`, `ModelFilter`, `DataPolicy {mode, default_class, rules}`,
  `DataPolicyReport` (rows: project, agent or use, class reached, source that raised it, model, verdict).
- `ModelGatewayFacts` gains `vendor`, `description`, `input_modalities`, `output_modalities`, `max_output_tokens`,
  `free`, `expires_at`, `data_handling`.
- `ModelCatalogueEntry` gains `tags`, `data_handling_override`, `data_handling` (effective), `data_handling_set_by`
  (`provider` or `administrator`), `allowed_classes`.
- `UsableModel` gains the facts above, `max_input_tokens`, `supports_*`, `tags`, `allowed_classes`, `allowed` (for the
  requested context) and `refusal` (a sentence).
- `ModelProvider` gains `served_through` (`gateway` or `direct`) and `account` (`free_tier`, `free_requests_per_day`,
  `training_allowed_free`, `training_allowed_paid`, all optional).
- An optional body `{provider}` on `POST /orgs/{org}/models/sync`; parameters `project` and `agent` on
  `GET …/models/usable`.
- `data_class` (and a read-only `data_class_declared`) on the organisation's connector; `data_class` on a connector's
  operation, a knowledge base and a project's settings.
- Routes `GET` and `PUT /orgs/{org}/data-policy`, `GET /orgs/{org}/data-policy/report`.
- `plugin-server.schema.json`: `data_class` at the level of the server and of an operation.

**Proof.** `make contracts-check`, the contracts package's tests, the ratchets of paths: each route no implementation
serves yet is listed in `CONTRACT_ONLY` and in `NO_CLIENT_YET` with the story that serves or calls it. This is the only
story that touches `openapi.yaml`; the others stack on it.

### S106-03 · feat(chart): provider routes on the embedded gateway

**Goal.** Let an operator add a wildcard route to a provider. Size S. Depends on S106-01.

**Files.** `charts/tranibor/charts/litellm/values.yaml` (a list `providerRoutes: []` with `prefix`, `model`,
`apiKeyEnv`), `templates/deployment.yaml` (render after `model_list` an entry `model_name: "<prefix>/*"` per route;
**refuse at render** a route without `apiKeyEnv`), `docs/deployment.md`.

**Proof.** `tests/charts/` (a new render test, no route by default, a route without a key variable refused),
`make charts-lint`.

### S106-04 · feat(adapters): the OpenRouter adapter reads what a model is

**Goal.** Fill the facts of D4 from the aggregator's catalogue. Size M. Depends on S106-02.

**Files.** `packages/core/src/tranibor_core/domain.py` (`GatewayModel`: the D4 fields),
`packages/adapters/src/tranibor_adapters/gateway/openrouter.py`, `gateway/litellm.py`.

**What to do.**
- `list_models` reads the user's model list (falling back to the public list on 401 or 403): input and output
  modalities, description, maximum completion tokens, expiry, `free` (input and output prices both `"0"`), `vendor`
  (the first segment of the id, a leading `~` removed); `model_name = "openrouter/<id>"`.
- `data_handling`: `hosting: aggregator`, everything else `null`, `assurance` included (a plain route guarantees
  nothing, and nothing is guaranteed without an enforced route, S106-21).
- A method `account()` reads the key's own standing (free tier, quotas). Dynamic routers (price `-1`) and `~` aliases
  are excluded.
- `litellm.py` reads `model_info.data_handling` and `model_info.tags`.
- Fixtures: real responses cut to six models (the list is public), with no key.

**Proof.** Adapter tests by replay and the gateway conformance suite (ADR 0060).

### S106-05 · feat(api): the catalogue is synced per provider

**Goal.** Sync one provider without disturbing another. Size M. Depends on S106-02, S106-04.

**Files.** `apps/api/src/tranibor_api/services/model_catalogue.py` (`sync`, `facts_of`: a `provider_name`
parameter), `routers/model_catalogue.py` (`POST …/models/sync` with `{provider}` → `build_gateway` + `list_models`),
`services/model_providers.py` and a migration (`served_through`, default `direct`; `run_test` of a platform
`openrouter` provider sets it to `gateway` when the deployment's gateway lists the `openrouter/*` route, and records
`account`).

**What to do.** An entry from a declared provider is created `enabled=False` whatever the mode; `missing_since` is
set only on rows with the same `provider_name` (rows with none belong to the deployment's gateway). Existing audit
events; the key never appears.

**Proof.** API tests: two providers, syncing one does not mark the other's models missing; `open` mode does not enable
an entry of a declared provider.

### S106-06 · feat(core,api): a model of a gateway-served provider runs like any gateway model

**Goal.** One path for the key and the calls. Size M. Depends on S106-05.

**Files.** `packages/core/src/tranibor_core/models.py` (`ModelResolver._validate` accepts an enabled entry whose
provider is served through the gateway and healthy; `ResolvedModel.to_ref` fills `provider_name`; the engine
constraint stays, its sentence proposing an engine that can), `apps/api/src/tranibor_api/services/agent_sessions.py`
(`session_gateway` returns the deployment's gateway for such a provider), and the same reading in
`services/conversation_models.py` and `services/code_sessions.py`.

**What to do.** A disabled provider, one without a key or in error makes its models unusable (ADR 0258 §5,
unchanged).

**Proof.** Resolver tests; an orchestrator test with the fake gateway (the key is minted with
`models=["openrouter/…"]`); an Ask test (the URL is the gateway's).

### S106-07 · feat(api): an administrator attests what a model does with data, and tags it

**Goal.** Let an organisation state what it knows. Size S. Depends on S106-02.

**Files.** A migration (`model_catalogue.tags`, `data_handling_override`, JSON), `PATCH …/models/{id}` writes them
(`MODEL_CATALOGUE_MANAGE`), audit `model.catalogue.attested`; the effective value is the override, else the
provider's facts. `tests/architecture/fixtures/model_metadata.json` completed by hand.

**Proof.** API tests (precedence, rights, audit).

### S106-08 · feat(chart,api): the catalogue refreshes itself daily and enables nothing

**Goal.** Keep prices and the list fresh without opening anything. Size S. Depends on S106-05.

**Files.** An internal route or an API command that replays the sync of every healthy provider of every
organisation; a `CronJob` modelled on `charts/tranibor/charts/api/templates/trace-drift-cronjob.yaml` (off by
default); an event per sync: added, gone, repriced.

**Proof.** An API test (a new model stays disabled, a changed price is re-read) and a chart render test.

### S106-09 · fix(api): a model without a price is not a free model

**Goal.** Close a hole in the cost reading. Size S. Depends on S106-02.

**Files.** `services/model_catalogue.py` (`price_from`, `usable_names`): `priced_by: "none"` makes the model unusable
for a run, with the sentence that says to set a price; a price of `0` read from the provider is `free`.

**Proof.** An API test; check that no existing entry of the deployment's gateway becomes unusable (they have a price).

### S106-10 · feat(core): data classes and the rule that binds a model to them

**Goal.** One pure module. Size M. Depends on S106-02.

**Files.** A new `packages/core/src/tranibor_core/data_classes.py`: the order of classes, the validation of a rule
(an unknown key, an empty list, an invalid glob are refused when written), `satisfies(facts, tags, alternative)`,
`allowed_classes(entry, rules)`, `refusal(entry, klass, source, rules)` (a sentence), `sentence(alternative)`.

**Proof.** A table of cases, among them: an unknown fact is false; an entry without `retention_days` is refused for
`secret` even if its vendor fits; `{}` accepts everything; an aggregator-hosted model of a vendor does not satisfy
`{vendor: <v>, hosting: [vendor]}`.

### S106-11 · feat(api): connectors, knowledge bases and projects carry a data class

**Goal.** Put the class where the data is. Size M. Depends on S106-02.

**Files.** A migration (`org_connectors.data_class`, `data_class_declared`, `connector_operations.data_class`,
`knowledge_bases.data_class`, all nullable) and a `data_class` key in a project's configuration.

**What to do.** Installing a plugin server copies the descriptor's `data_class` into `data_class_declared` (server
and operations). Effective value: the administrator's, else the declared one, else the organisation's default; a
`restricted` base is at least `secret`. Written by the existing `PATCH` routes (an organisation administrator; a
project's owner for their floor, which can only go up). Audited on every change.

**Proof.** API tests: precedence, `restricted`, rights, audit.

### S106-12 · feat(api): an organisation's data policy

**Goal.** Hold the mode, the default class and the rules. Size S. Depends on S106-10.

**Files.** `Organization.settings["data_policy"]`; `GET` and `PUT /orgs/{org}/data-policy`; the core's defaults;
`mode: off` for every existing organisation; audit.

**Proof.** API tests: defaults, an invalid rule refused naming its key, rights.

### S106-13 · feat(api,orchestrator): a run's model answers to the data it can reach

**Goal.** The check itself. Size L. Depends on S106-06, S106-10, S106-11, S106-12.

**Files.** A service `data_reach`; the call sites of `model_refusal`: `apps/orchestrator/…/activities/run_key.py`
(`mint_run_key`), `services/agent_sessions.py`, `services/code_sessions.py` and `services/conversation_models.py`
(three places).

**What to do.**
- The class of an (agent, project) is the maximum of the project's floor (else the default), the connectors and
  operations the agent can call and the knowledge bases it can read, starting from the resolution that already serves
  `GET /agents/{slug}/access`; it returns the class **and** the source that raises it. Web search is `public`.
- Call `data_classes.refusal` beside each `model_refusal`. `off`: nothing; `report`: the event
  `tranibor.security.data_class_checked` (`would_refuse`); `enforce`: a refusal before any key is minted.
- An Ask conversation's class is the maximum of the default and what its assistant reaches, recomputed at each turn.

**Proof.** Tests per call site and per mode; an orchestrator test "no key is minted when refused".

### S106-14 · feat(api): the usable models say what data they may see

**Goal.** Let selectors explain themselves. Size S. Depends on S106-13.

**Files.** `GET …/models/usable` always returns `allowed_classes`; with `project` and `agent` it returns `allowed` and
`refusal`; `GET /me/conversations/models` returns the same for a discussion.

**Proof.** API tests.

### S106-15 · feat(api): the report of what the policy would refuse

**Goal.** Let an organisation see before it enforces. Size M. Depends on S106-13.

**Files.** `GET /orgs/{org}/data-policy/report`: one row per (project, agent) and per use outside an agent (`embed`,
`decide`, `distill`, `route`, `eval`), with class, source, model and verdict. Uses outside an agent are **reported and
never refused** in this stream (ADR 0351 §10).

**Proof.** API tests with a test organisation of three projects.

### S106-16 · feat(web): Library › Models, the list

**Goal.** Members see the usable models. Size M. Depends on S106-02 (S106-14 for real data).

**Files.** `apps/web/src/app/library/models/page.tsx`, modelled on the skills page and the shared data table
(ADR 0265); a navigation entry (`components/shell/navigation.tsx`). Columns: model, vendor, served by, input and output
price **per million tokens** with the currency, modalities, context, "usable for". Filters in the URL: vendor,
modality, free or paid, class.

**Also update.** Messages (`messages/*.{en,fr}.ts`), `lib/api.ts`, `lib/docs.ts`, the route and header tests, the
accessibility and letter-case end-to-end specs, `docs/usage.md`.

**Proof.** A page test (list, filters, empty, error) and `make web-ci`.

### S106-17 · feat(web): Library › Models, one model

**Goal.** One page that says what a model is and what it may see. Size M. Depends on S106-16.

**What to do.** Sections: Price (input, output, cache; "free: shared quota, availability not guaranteed"); Provider
(vendor, served by, kind); What it can do (modalities, context, maximum output, tools, vision, reasoning); Data and
security (one sentence per fact: retention, training, hosting, region, who says so; "unknown" said in words); Where
to use it (the three classes, yes or no and why). No raw code, no JSON.

**Proof.** Component tests (one case per state of each fact) and an end-to-end test in demo mode.

### S106-18 · feat(web): the administrator's models page shows and edits the facts

**Goal.** Manage what the Library shows. Size M. Depends on S106-02, S106-07.

**Files.** `components/model-catalogue.tsx` (columns and filters: provider, free, class, tags; sync per provider),
`components/model-entry.tsx` (an attestation form for `data_handling_override` and tags, saying who attests),
`components/model-provider.tsx` ("served through the gateway", the account's standing).

**Proof.** Component tests; `tests/admin-models.test.tsx` extended.

### S106-19 · feat(web): data classes, where an administrator sets them

**Goal.** The page for the policy. Size L. Depends on S106-02 (S106-12 and S106-15 for real data).

**What to do.** An administration page "Data classes": per class, the alternatives as sentences (one generator,
modelled on `lib/permission-rules.ts`) and a form; a mode selector; the report's table. A "Data class" field on a
connector's page (with the declared value and a warning when the administrator goes below it), on a knowledge base,
and a floor in a project's settings.

**Proof.** Component tests, i18n, accessibility.

### S106-20 · feat(web): a picker greys the models the data forbids, and vendors show their marks

**Goal.** Make the refusal visible before it happens. Size S. Depends on S106-14.

**Files.** The project's agents and models section, the agent builder and Ask's model chip: a disabled option with the
reason; the provider marks file gains the missing vendors, from the same licensed source as the existing ones, with
the notice updated.

**Proof.** Tests of the three pickers.

### S106-21 · feat(core,chart): a route that only reaches endpoints that keep nothing

**Goal.** Make the cheap paid models usable for `internal` by an enforced guarantee. Size M. Depends on S106-01 (c)
and (e), S106-04, S106-05.

**Files.** `packages/core/src/tranibor_core/llm_guardrail.py` (and its identical copy in the chart, kept by
`tests/charts/test_litellm_guardrail.py`): in `pre_call`, for a model `openrouter-zdr/…`, write the provider-routing
field with zero retention and data collection denied, **overwriting what the client sent**; for any `openrouter…/`
model, remove a client field that widens routing; fail closed if the guard is off. The adapter reads the list of
endpoints with zero retention and, for each model on it, adds a second entry `openrouter-zdr/<id>` with
`retention_days: 0`, `training_use: false`, `assurance: declared`.

**Proof.** Guard tests (overwrite, streaming) and a live test under `tests/live/` to run with a key.

### S106-22 · the plugins repository: `data_class` on every server descriptor

**Goal.** Declare the class of each server. Size S. After the release of the core that reads it.

**What to do.** In each plugin's server descriptors, add `data_class`; bump each touched plugin's version and its
`core:` range; move the pinned core reference. Defaults by nature of the data: HR, payroll, finance and recruitment
are `secret`; service-management, tickets, repositories and team messaging are `internal`; publication to social
networks and public DNS are `public`. An operation more sensitive than its server carries its own `data_class`.

**Proof.** The repository's own checks. A deployment's private plugins do the same in their own repository.

### S106-24 · feat(api): a remote MCP server may say its data class

**Goal.** Take a hint from a server that can give one. Size S. Depends on S106-11.

**What to do.** When a remote MCP connector is discovered, read `_meta["tranibor/data-class"]` on the server or a tool
and store it as `data_class_declared`. It is a suggestion: the administrator's value wins (ADR 0351 §3).

**Proof.** An API test (hint stored, never effective by itself, the administrator's value wins).

### S106-26 · fix(api,web): a data policy that is off changes nothing a member sees

**Goal.** A policy in `off` (every organisation's default) says nothing about which model suits which data; one in
`report` warns without blocking. Size M. Depends on S106-14, S106-16, S106-17 and S106-20.

**Why.** S106-14 filled `allowed` and `refusal` in every mode, `off` included; S106-20 disabled any model with
`allowed === false`, whatever the mode; and under the default rules a model with no attested facts is not allowed for
`internal` data, which is every class's default. Together, on a deployment that never wrote a policy every picker
would have disabled almost every model, and the Library would have shown "May be used for: public data" as a
restriction that does not exist (ADR 0351: `off` changes nothing).

**What to do.** The usable list and the conversation list leave `allowed` and `refusal` null, and compute no reach,
when the policy is `off` (`allowed_classes` is served in every mode: an administrator reads it while preparing a
policy); the contract's descriptions say so. One hook, `useDataPolicyMode`, reads the mode (`off` while it loads or
when it cannot be read, so a picker never blocks on it); the three pickers decide through it: `off` draws what they drew
before the stream, `report` leaves a model the rules would refuse selectable with a soft note, `enforce` disables it.
The Library list and the model's page drop the data-class column, its filter and the "Where to use it" card in `off`
(one sentence replaces the card), keep them in `report` and `enforce`, ask for every usage and show each model's
usages. The administrator's pages are unchanged.

**Proof.** API tests per mode (null and no reach computed in `off`, filled in `report` and `enforce`, on both lists);
component tests of the three pickers in each mode and with the policy unreadable; Library list and page tests; the
English and French catalogues agree.

### S106-27 · fix(api): the gateway does not list a provider's route as a wildcard

**Goal.** Recognise that the gateway serves a provider by what a real gateway lists, and keep the gateway's own
listing of a provider's models out of the catalogue. Size S. Depends on S106-01, S106-05 and S106-06.

**Why.** The spike (S106-01, ADR 0350, "Checked on 2026-12-21") found that a route `openrouter/*` works but is never
listed as a wildcard: `/model/info` and `/v1/models` expand it into the `openrouter/<id>` names of the gateway's
bundled price map, with that map's prices. S106-06 looked for the literal `openrouter/*`, so a provider would never
have been recognised as served; S106-05's gateway sync skipped only names holding `*`, so the expanded names would
have become the gateway's own entries, enabled at once in `open` mode, with the wrong prices and no facts.

**What to do.** One table of route prefixes per provider kind (`tranibor_core.provider_routes`, read by the
adapter's naming too). A provider is served when the gateway lists `<prefix>/*` or any `<prefix>/…`. The
deployment-gateway sync, by hand and scheduled, skips every name under any provider's prefix: neither created,
updated nor marked missing. A row an earlier sync left under a prefix with no provider is not deleted; a provider's
sync reports it as a conflict. No contract change: the count is in the audit row and the log.

**Proof.** The table of what a gateway may list; the provider test and the refresh on a gateway that lists only
expanded names; the gateway sync in `open` and `curated` mode and the refresh with such a listing; the provider's own
sync afterwards; the adapter's naming against the table.

### Later (not in the first waves)

One pull request per remote MCP server of an organisation to add the `_meta` hint to its tool listing, once S106-24 is
released; the list comes from the connectors actually installed, not from memory.

## Limits assumed

- Static classification: an agent that *can* read `secret` data needs a `secret` model even for a harmless task.
- Typed text and attachments are not classified; the personal-data floor of the guard remains the net.
- No cap of requests per run on a free model: a provider's rate limit fails the step.
- A model's availability is not shown (one call per model).
- An organisation-level provider and the direct mode are not wired.
- Two copies of the key (the gateway's and the console's): a rotation is made in both places.

## Checks every story runs before its pull request

- `uv run ruff check` and `ruff format --check` on the touched paths (and `tests/`), `uv run mypy` on the touched
  packages, the touched tests with at most `-n 4`; `make contracts-check` when the contract moved; `make web-ci` for the
  console; `make charts-lint` for the chart.
- `tools/check_english.py` (no French outside `lang: fr-ok`), `uv run python tools/check_commit_identity.py
  origin/main HEAD` (DCO, the single identity, no session link, no model name).
- `tests/licences/test_no_operator_in_core.py`: no operator, person, host or home path in the repository.
- The ratchets and allowlists the change trips (API paths, imports, `tests/web/test_api_routes_have_a_client.py`), in
  the same pull request.
- A migration at most per story, the Alembic head re-read before pushing.
- The story's row in `docs/plan/status/S106.md`, saying what it proves and what it does not.
- No secret-shaped literal without `gitleaks:allow`; never a key in a file, a log or a pull request.
