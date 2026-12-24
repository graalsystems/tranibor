# 0350 — A declared provider can be served through the deployment's gateway, and a model states what it does with data

- **Status**: proposed, 2026-12-21, by the product owner's request of that day (plan
  [PLAN-2026-12-21-models-and-data-classes](../plan/PLAN-2026-12-21-models-and-data-classes.md), stream S106,
  decisions D1, D2, D3, D4, D8 and D9, story S106-00)
- **Concerns**: `apps/api/src/tranibor_api/services/model_providers.py` (`build_gateway`, `run_test`),
  `schemas/providers.py` (`ProviderKind`), `services/model_catalogue.py` (`sync`, `facts_of`, `price_from`),
  `routers/model_catalogue.py`, `services/agent_sessions.py` (`session_gateway`), `services/conversation_models.py`,
  `services/code_sessions.py`, `packages/core/src/tranibor_core/models.py` (`ModelResolver`), `domain.py`
  (`GatewayModel`), `packages/adapters/src/tranibor_adapters/gateway/` (`openrouter.py`, `litellm.py`),
  `charts/tranibor/charts/litellm` (provider routes), `openapi.yaml` (through a `contract-change` PR, S106-02) and the
  console's Models pages; **amends** [ADR 0258](0258-model-providers-are-declared-in-the-console-several-of-them.md)
  (§3, §5 and §6) and [ADR 0060](0060-a-gateway-agnostic-model-catalogue.md) (the facts a catalogue entry carries);
  builds on [ADR 0084](0084-guardrails-outside-the-agent.md) (the guard at the gateway),
  [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md) (what a plugin may carry),
  [ADR 0083](0083-web-search-is-a-governed-tool-whose-backend-declares-what-it-keeps.md) and
  [ADR 0324](0324-a-search-provider-in-the-mcp-catalogue-declares-what-it-keeps-and-the-ceiling-bounds-its-install.md)
  (the `data_handling` vocabulary); read by [ADR 0351](0351-data-classes-bound-the-model-a-run-may-use.md)

## Context

An organisation asked to connect an aggregator of models (OpenRouter) with two inference keys, to see every model it
lists in the administration, to show the usable ones to members in the Library with their price, vendor, modalities
and what they do with data, and to offer free models by default. ADR 0258 already describes providers; the question
was whether a run can use one. Checked on `main` at `2f5491425`:

- **A declared provider is a catalogue and a test, not a route.** `ProviderKind` is a closed list,
  `Literal["litellm", "openai-compatible", "openrouter", "direct"]` (`schemas/providers.py`), and `build_gateway`
  (`services/model_providers.py`) picks the adapter by an `if` on the kind. ADR 0258 §3 says "a kind is a plugin
  registering `register("gateway", "<kind>", spec)`": that is not true of the code. `openrouter` is not in the
  adapters' registry at all (`builtins.py` registers `fake`, `direct`, `litellm` and `openai-compatible` for the
  `gateway` family).
- **The orchestrator never reads `model_providers`.** A run's key is minted at the deployment's gateway
  (`activities/run_key.py`, `mint_key`), whatever providers an organisation declared.
- **The catalogue sync reads only the deployment's gateway** (`services/model_catalogue.py`, `sync`: it upserts the
  models one gateway listed, creates them enabled in `open` mode and marks `missing_since` every `gateway` row
  that gateway no longer lists, whichever provider a row names).
- **Ask mints at the provider and posts to the gateway.** `services/agent_sessions.py` (`session_gateway`) builds the
  adapter of the model's provider to mint the session key, while the session's calls go to the deployment's gateway
  URL: a key minted in one place and used in another.
- **The guard lives in the embedded gateway.** The masking of secrets (`tranibor_core/llm_guardrail.py`, ADR 0084)
  and the personal-data floor act in the gateway, for a key whose metadata the platform wrote when it minted it
  (`mint_key` in `run_key.py`); the gateway also gives the spans, the token counts and the per-key model allowlist
  (`models=[…]`). A call that does not go through it is not guarded: `mint_key` already logs
  `llm_guard_unavailable` for a gateway that cannot mask.
- **What ADR 0258 §6 found about a direct path.** The key an administrator would enter is OpenRouter's
  management key; a run's key read-back gives its cost and **no tokens**; a key has **no model allowlist** and no
  metadata (S91-22).
- **A catalogue entry knows little about a model.** `GatewayModel` carries a name, a vendor, prices, a window and
  capabilities. It has no output modality, no description, no maximum output, no notion of a free model, and nothing
  about retention, training or hosting. The search engines already show the precedent to copy: `data_handling`
  (ADR 0083, ADR 0324), bounded by a ceiling, "an unknown value fails every bound that reads it".
- **Free models are not what they look like.** An aggregator's free tier is a shared daily request quota for the
  whole account, with endpoints whose availability is not stated and no retention guarantee. A run of an agent makes
  tens to hundreds of calls. A model's retention and training are properties of an **endpoint** (a model at one
  host), not of the model.

## Decision

1. **A declared provider of the platform may be served through the deployment's gateway** (`served_through:
   gateway`, the other value being `direct`, today's behaviour). The deployment's operator adds a wildcard route
   (`<prefix>/*`, for OpenRouter `openrouter/*`) to the embedded gateway, with the provider's key as an environment
   variable of the gateway (a chart value `providerRoutes`: prefix, model, name of the variable). A catalogue entry
   synced from such a provider is named `<prefix>/<id>`. A run's key stays a key of the embedded gateway
   (`models=[…]`, budget, guard metadata): the orchestrator, Ask, the conversations and the code sessions do not
   change path. A route without a key variable is refused when the chart renders.

2. **Two copies of the key, each with one use.** The gateway's route holds the provider's key as a deployment secret
   of the operator (the operator's secret manager, a reference, never git, a pull request or a log). The provider
   declared in the console holds the same key, sealed (ADR 0258 §4), for **discovery only**: the model list, the
   prices and the account's standing. A rotation is made in both places; the console says so.

3. **Amendment of ADR 0258 §3: the kinds are a closed list in the code.** A kind is not a plugin. LiteLLM is
   already the abstraction of the call; what varies between providers is how the catalogue is read, and that is
   one adapter per kind in the platform's own code. A new kind is a change of the platform, bound by the gateway
   conformance suite (ADR 0060). The sentence "A kind is a plugin registering…" is withdrawn.

4. **Amendment of ADR 0258 §5: resolution.** A model whose provider is served through the gateway resolves to the
   deployment's gateway, not to an adapter built from the provider's own key: `session_gateway` (and the same
   reading in the conversations and code sessions) returns the deployment's gateway for it, so the key is minted and
   used at one place. The rule of §5 is otherwise unchanged: a provider that is disabled, in error or without a key
   makes its models unusable, and a run that resolves to one is refused before anything is minted, naming the
   provider.

5. **Amendment of ADR 0258 §6: the direct path stays written and is not wired.** Minting a key at the provider for
   each run is not built by this stream, and is not offered for `openrouter`. The gateway path is preferred because
   what the platform promises about a run's model calls lives in the embedded gateway:
   - the guard that masks secrets and personal data (`llm_guardrail.py`, activated by the key's metadata that
     `mint_key` writes), which a direct call bypasses;
   - the spans, and the token counts, which the provider's key read-back does not give (S91-22);
   - the per-key model allowlist, which the provider's keys do not have, so a run's key could call any model;
   - the sandboxes' network: a direct path opens the aggregator's host to every sandbox, where today the only way
     out for a model call is the gateway.
   The code of §6 is kept, with its tests, for a later decision.

6. **Amendment of ADR 0060: the facts a catalogue entry carries.** `GatewayModel` and the catalogue's facts gain
   `vendor`, `description`, `input_modalities` and `output_modalities`, `max_output_tokens`, `free`, `expires_at` and
   `tags` (set by an administrator), and a `data_handling` block: `retention_days`, `training_use`, `hosting`
   (`on_premise`, `vendor` or `aggregator`), `region`, `assurance` (`contract` or `declared`) and `terms_ref`.
   `null` means unknown, as in ADR 0324. **The provider declares, an administrator attests**: the effective value
   is the administrator's override when there is one, else the provider's, and the entry says who set it
   (`provider` or `administrator`), as a `price_override` does. An adapter never invents a guarantee: a model listed
   by an aggregator is `hosting: aggregator` and the rest, `assurance` included, unknown (a plain route guarantees
   nothing), until a route that
   enforces a guarantee exists and the guarantee is checked.

7. **The catalogue is synced per provider.** `POST /orgs/{org}/models/sync` takes an optional provider. An entry
   created from a declared provider is **always created disabled**, whatever the organisation's mode: `open` mode
   keeps its meaning for the deployment's own gateway. `missing_since` is set only on the rows of the same provider
   (rows without a provider belong to the deployment's gateway). A daily refresh of every healthy provider may be
   switched on (a chart `CronJob`, off by default); it **enables nothing**, and records the models added, gone and
   repriced.

8. **A model without a price is not a free model.** A model whose price is unknown (`priced_by: none`) is unusable
   for a run, with a sentence that says to set a price; a price of `0` read from the provider is `free`. Free models
   are never enabled by a sync and never in a default tier. Whether a free model is "as good as" a paid one is
   measured with the product's evaluations, not decided here.

9. **Providers are not plugins** (ADR 0096: the registry is per process and per image, and an organisation's
   plugin carries no code in the platform's processes). What plugins do is declare the **data class** of their
   servers (ADR 0351). A third real provider reopens this question.

10. **The agent engines keep their constraint.** A model of the aggregator is served in the OpenAI protocol; an
    engine that only speaks another protocol refuses it with the sentence of the resolver, which proposes an engine
    that can.

## Alternatives rejected

- **Finish the direct path now (ADR 0258 §6).** It needs a management key, opens the internet to the sandboxes,
  bypasses the masking of secrets and personal data and the spans, counts no tokens, and its run key can call any
  model. It would also make each run's identity at the provider a second thing to secure.
- **Put the aggregator behind the operator's own upstream gateway.** It hides the aggregator's endpoint details and
  adds a hop, and the platform would not see what the aggregator does with data; the facts of an entry could not be
  declared by the provider that holds them.
- **Providers as organisation plugins.** A plugin of an organisation does not run code in the platform's processes
  (ADR 0096), and a provider is on the path of every prompt; installing it is not a decision for an organisation's
  administrator. The cost of the closed list is a platform release per new kind, which is acceptable at two kinds.
- **A "zero data retention" badge without enforced routing.** Zero retention is a property of an endpoint, not of a
  model: a badge that the platform does not enforce is false for the calls that go elsewhere. A badge is shown only
  for a guarantee the platform enforces or an administrator attested, with who says so.
- **Free models by default, "at the level of" a paid model.** The quota is shared by the account, the availability
  varies, there is no retention guarantee, and the level is not measurable from a name.

## Consequences

- A deployment that declares no provider, or none served through the gateway, behaves as today.
- The contract changes in S106-02 (model facts, `served_through`, the optional provider of a sync); the chart in
  S106-03; the adapter in S106-04; the sync in S106-05; the resolution in S106-06; the attestation in S106-07; the
  daily refresh in S106-08; the price rule in S106-09. None is in this pull request.
- The deployment's network must allow the gateway to reach the provider's host; the platform does not change a
  cluster's policy (ADR 0258 §8).
- Limits, stated: a free model has no per-run cap, so a provider's rate limit fails the step; the availability of
  a model is not shown (it costs one call per model); an organisation-level provider and the direct mode are not
  wired; the two copies of the key are rotated by hand.

## The zero-retention route, as built (S106-21)

Decided by the spike and built in S106-21:

- **The guard decides, not the caller.** For a model under `openrouter-zdr/`, the guard (`llm_guardrail.py`, the
  chart's copy identical) deletes a client's `provider` at the top level and in `extra_body`, then sets
  `extra_body["provider"] = {"zdr": true, "data_collection": "deny"}`: the whole object, so no `order`, `only`,
  `ignore` or `allow_fallbacks` of the caller's. A client `extra_body` that is not an object is replaced. For a model
  under `openrouter/`, a client's `provider` (both spots) is removed. This is not a per-key option: it happens
  before the key's metadata is read, for every request the guard sees. **With the guard off, none of it is enforced**,
  which is why the chart refuses to render an `openrouter-zdr` route while `guardrail.enabled` is false.
- **The caller chooses the model through the model name only.** On both routes the guard also removes the request
  fields by which the aggregator lets a caller pick another model, route or third party (`models`, `route`,
  `preset`, `plugins`, `transforms`, `service_tier`, `debug`, `trace`, `deferred_tools`, `stop_server_tools_when`
  and server tools such as `openrouter:web_search`), keeps in `extra_body` only `reasoning`, `usage` and
  `cache_control`, and refuses the routing suffixes `:online`, `:nitro` and `:floor`; the adapter never lists an
  id with one. The gateway's per-key allowlist checks only `model`, so without this a key restricted to one model
  could reach others through `models` or `preset`.
- **The list of endpoints that keep nothing** is the provider's public, unauthenticated `GET /api/v1/endpoints/zdr`
  (one row per endpoint: `model_id`, `pricing`, `safety_retention`), read on 2026-12-21 with no key and linked from
  the provider's page on zero data retention. A model gets a twin `openrouter-zdr/<id>` when at least one of its rows
  is not `safety_retention`. The provider's documentation says `zdr: true` on a request follows the account's
  choice about safety retention: an account must be set to zero retention only for the demand to exclude those
  endpoints. The twin's price is the dearest of the headline and the zero-retention endpoints' (they differ widely:
  121 of the 414 listed models have endpoints at different prices), so a run is never under-priced.
- **A twin is usable only where the gateway serves its route.** The provider records which of its prefixes the
  gateway listed; `provider_refusal` refuses an entry under a prefix that is not listed, naming the route.

## The top level of a provider-route request is an allowlist (#3592)

A denylist of routing fields lets through the next one, so on both routes the guard removes every top-level field that
is not in `PROVIDER_REQUEST_FIELDS` (what a caller may send) or `GATEWAY_REQUEST_FIELDS` (what LiteLLM adds to the
request it hands to the hook). A field is removed, not refused, as the routing fields were; its name is logged, never
its value. Requests for other models are not touched.

- **Evidence for the lists** (2026-12-23): codex-acp 0.16.0, goose 1.9.0 and opencode 1.18.31 run through the
  embedded gateway (1.108.12) with the chart's guard against a stand-in upstream, the hook's keys recorded; the
  platform's own calls; and the provider's public schema, `https://openrouter.ai/openapi.json`.
- **The gateway's own fields are decided too.** A field of LiteLLM's that is in neither list is removed on these
  routes like the provider's. The fallback lists of a request are removed for every model (`FALLBACK_FIELDS`).
- **The nightly** runs `tools/check_provider_request_schema.py`, which fails when the public schema holds a request
  field of `/chat/completions`, `/responses`, `/messages` or `/embeddings` that is in neither list, or can no longer
  be read.
- **Limits**: a caller's option missing from the list is lost on these routes until it is added. The check
  reads the schema the provider publishes, not what its servers accept.

## A paid model counted at nothing is said (#3593)

The gateway counts 0 for a model it has no price for when the provider sends no cost, and the run key's budget is then
not consumed. Until the real provider is checked, the activity that settles the key's spend compares what the gateway
logged with the catalogue: tokens, no cost, a model under a provider route, and a catalogue price that is neither free
nor zero raise a `tranibor.cost.alert` event (`reason: provider_zero_spend`), a `run.provider_zero_spend` warning and
the organisation's notice `model.zero_spend`, once per run. It alerts; it stops nothing.

- **Limits**: it looks at a run's total, so a run where only some calls were priced is silent; a spend the gateway had
  not written when it was read is silent too; agent sessions, conversations and code sessions settle elsewhere and are
  not compared.
- `tests/live/test_provider_route_spend_live.py` asks the real provider, for one paid and one free model. It has not
  run: no key was available.

## Checked against a live gateway

To be filled by S106-01 (the spike), with the request and the answer for each:

- (a) a route `openrouter/*` of the embedded gateway serves a free model of the aggregator;
- (b) a virtual key restricted to one model calls it and is refused on any other model of the aggregator;
- (c) a pre-call guard can write the provider-routing field of the body, a field sent by the client does not win,
  and a request for zero-retention routing on a model without such an endpoint is refused by the aggregator;
- (d) after a paid call the key's spend is above zero and tokens are counted, and after a free call the cost is zero
  and tokens are counted;
- (e) a second route (`openrouter-zdr/*`) mapped onto the first works;
- (f) streaming and a tool call go through.

If (b) or (d) is no, the stream stops and the plan is discussed again.

## Checked on 2026-12-21, against a stand-in upstream

No real provider key was used or exists for this check. The embedded gateway of `compose.yaml` (image
`ghcr.io/berriai/litellm-database:v1.108.12`, its own throwaway PostgreSQL) ran with the chart's real guardrail file
(`choregos_guardrail.ChoregosGuardrail`, on for every request) and a trial hook, and every upstream call went to a
small stand-in that speaks the chat-completions wire format, records each request it receives (path, headers
without the authorization, full JSON body) and answers a plain completion, a stream, a tool call, an optional
`usage.cost`, or an OpenAI-style 404 when the body carries `provider.zdr == true` for a model whose name holds
`nozdr`. The provider's key was a made-up value in the gateway's environment. What the stand-in proves is what the
**gateway** does with a wildcard route; what only the real provider can answer is listed under "Not checked".

**Headline: (b) is safe.** A key restricted to one model is refused (HTTP 403, `key_model_access_denied`, nothing
reaches the upstream) on every other model, including the second prefix, an unrelated alias, a case or path
variation of the allowed name, and the other endpoints (`/v1/completions`, `/v1/messages`). Leading and trailing
whitespace is stripped before the check, so it is not a way round it.

| Point | Answer | Evidence |
|:--|:--|:--|
| (a) wildcard serves `openrouter/google/gemma-4-31b-it:free` | **Yes** | Client `model: openrouter/google/gemma-4-31b-it:free`; the upstream received `POST /api/v1/chat/completions` with `"model": "google/gemma-4-31b-it:free"` (the route's prefix is stripped, the `api_base` path is kept) and an added `"usage": {"include": true}`. The gateway answered 200 and echoed `openrouter/google/gemma-4-31b-it:free`. |
| (b) a key restricted to one model | **Yes, safe** | `models: ["openrouter/google/gemma-4-31b-it:free"]`: that model 200; `openrouter/other/model-x` 403, upstream untouched. `models: ["openrouter/*"]`: any `openrouter/…` model 200 (prefix match), `openrouter-zdr/…` 403. `models: ["openrouter/google/*"]`: `openrouter/google/…` 200, `openrouter/other/…` 403. `models: ["platform/standard"]`: 403 on every `openrouter/…` model. `models: ["openrouter-zdr/*"]`: zdr 200, plain 403. The rule: an exact string, or a trailing `*` on a prefix, compared with the name the client asked for. |
| (c) a `pre_call` hook writes `provider` into the upstream body | **Yes, with one trap** | Trial hook setting `data["provider"] = {"zdr": True, "data_collection": "deny"}` for `openrouter-zdr/…`: the upstream body carried `"provider": {"zdr": true, "data_collection": "deny"}`. A client-sent top-level `provider` is overwritten. **A client-sent `extra_body.provider` is not**: it overwrote the hook's value and the upstream received `{"order": ["evil"], "zdr": false}`. See the hook below. |
| (c) client `provider` on a plain `openrouter/…` model | **Reaches the upstream untouched** | `provider: {"order": ["x"], "data_collection": "allow"}` and `extra_body: {"provider": {"order": ["y"]}}` were both forwarded as sent; nothing in the gateway or the repo's guard looks at them. |
| (c) refusal when no endpoint keeps nothing (stand-in) | **Yes, as the stand-in answers it** | `openrouter-zdr/acme/nozdr-1`: the upstream got `provider.zdr: true`, answered 404; the gateway returned HTTP 404 `NotFoundError … No endpoints found matching your data policy (Zero data retention)`. This is the stand-in's imitation, not the provider's. |
| (d) spend and tokens | **Yes: `usage.cost` wins, then the price map, else 0** | Response with `usage.cost: 0.00042`: `/key/info` spend `0.00042` (`0.5` gave `0.5`; `0` gave `0.0`). Response without cost: a model of LiteLLM's own map (`openrouter/cloudflare/clef`, 11 prompt tokens) gave `2.112e-06` (11 × the map's input price); a model absent from the map (the free model, `openrouter/openai/gpt-4o`) gave `0.0`. Same figures for a stream. Spend appears after about a minute (batched write). Tokens are recorded either way (`LiteLLM_SpendLogs`: 11 prompt, 7 completion, 18 total). |
| (e) second prefix `openrouter-zdr/…` | **Yes** | `openrouter-zdr/google/gemma-4-31b-it:free` 200; the upstream received `"model": "google/gemma-4-31b-it:free"`, the same string as through the first prefix. |
| (f) streaming and tool call | **Yes** | Stream: SSE chunks and the final usage chunk came back; the upstream got `"stream": true`, plus `"stream_options": {"include_usage": true}` and `"usage": {"include": true}` added by the gateway. Tools: `tools` and `tool_choice` reached the upstream unchanged and `tool_calls` (`get_weather`, `finish_reason: tool_calls`) came back. |
| (g) `/model/info`, `/v1/models` | **The wildcard is not listed as a wildcard** | With the master key, `GET /model/info` has no `openrouter/*` entry: it expands each prefix into the `openrouter/…` ids of LiteLLM's built-in price map (21 entries per prefix in this image, with the map's prices, `openrouter-zdr/…` likewise), and not the free model. `GET /v1/models` lists the same. A key restricted to one model sees exactly that model in `/v1/models` (even one absent from the map) and `{"data": []}` in `/model/info`; a key with `openrouter/*` sees the expansion. |
| (h) the guard on a wildcard-routed model | **Yes** | A key whose metadata is `{"choregos_llm_guard": "redact"}`, prompt `use token <a token-shaped value> please`: the upstream received `use token [REDACTED] please` on both prefixes; the stand-in's answer, holding another token-shaped value, reached the client as `[REDACTED]`. The same key without the metadata: both values passed in clear. |

### The configuration used

```yaml
model_list:
  - model_name: "openrouter/*"
    litellm_params:
      model: "openrouter/*"
      api_key: os.environ/OPENROUTER_API_KEY   # the deployment's key, never in the file
      api_base: http://<stand-in>:47801/api/v1  # omitted for the real provider (not checked)
  - model_name: "openrouter-zdr/*"
    litellm_params:
      model: "openrouter/*"
      api_key: os.environ/OPENROUTER_API_KEY
      api_base: http://<stand-in>:47801/api/v1
litellm_settings:
  drop_params: true
general_settings:
  master_key: os.environ/LITELLM_MASTER_KEY
  database_url: os.environ/DATABASE_URL
  store_model_in_db: false
  disable_budget_reservation: true
guardrails:
  - guardrail_name: choregos-secrets
    litellm_params:
      guardrail: choregos_guardrail.ChoregosGuardrail
      mode: [pre_call, post_call]
      default_on: true
  - guardrail_name: trial-provider
    litellm_params:
      guardrail: trial_hook.TrialProvider
      mode: pre_call
      default_on: true
```

### The hook that makes `provider` arrive

A top-level `data["provider"]` arrives, but loses to a client's `extra_body.provider`. Writing into `extra_body`
wins over both client spots (checked: top-level and nested client values were replaced); clearing the client's
nested value and writing the top level also works (checked, "both"):

```python
async def async_pre_call_hook(self, user_api_key_dict, cache, data, call_type):
    if str(data.get("model", "")).startswith("openrouter-zdr/"):
        data.setdefault("extra_body", {})["provider"] = {"zdr": True, "data_collection": "deny"}
    return data
```

A client that sends `extra_body` as something other than an object was not tried; the real hook must replace it.

### Not checked

Everything only the real provider can answer:

- the free tier's daily quota, its rate limits, and whether the free model is available at any given moment;
- the provider's own refusal when no endpoint keeps nothing (the 404 above is the stand-in's imitation of it), the
  exact name and meaning of its routing fields (`zdr`, `data_collection`) and whether it honours them;
- the provider's cost figures: whether it returns `usage.cost`, in which unit, for a free model and for a paid one.
  Everything in (d) is what the gateway does with a field the stand-in chose to send;
- the provider's model list, prices and endpoints (discovery goes to the provider, not the gateway: see (g));
- the real endpoint's URL and path with no `api_base` set, and that its key is accepted;
- availability, latency, quotas and the behaviour of a model the provider has retired.

### What the next stories must do differently

- **S106-21 (and any use of the second prefix)**: the guard must write the routing field into
  `extra_body["provider"]`, not only `data["provider"]`, or clear a client's `extra_body.provider`; a client's
  top-level `provider` is already replaced when the hook writes `extra_body`. On a plain `openrouter/…` model a
  client's `provider` and `extra_body.provider` reach the provider untouched (data collection, ordering, fallbacks):
  the guard must remove or pin them for every `openrouter…/` model, as the plan says. The prefix `openrouter-zdr/`
  is only a name: it guarantees nothing when the guard is off, so the route must be refused or the key not minted
  for it when the guard is not loaded.
- **S106-03 (chart)**: render the route exactly as in the configuration above; `api_base` only when the operator
  sets one. Both prefixes can share one key variable. The guard's `default_on: true` entry must stay on the path of
  every route.
- **S106-05 and S106-06 (sync, provider test)**: the gateway does not list the wildcard route as a wildcard and does
  not know the provider's real catalogue. The catalogue of a gateway-served provider is read from the provider (the
  sealed key of ADR 0350 §2). The provider test and the scheduled refresh recognise that the gateway serves a provider
  when its listing holds the literal `<prefix>/*` **or** at least one model named `<prefix>/…` (what a real gateway
  shows: the names of its own price map); a gateway whose listing shows nothing under the prefix is read as not
  serving it, and a route whose prefix has no id in the price map is therefore not recognised, which is the
  conservative answer. The gateway's own listing of a provider's models is **ignored on purpose** (S106-27): the
  deployment-gateway sync neither creates, updates nor marks missing a name under a provider's route prefix, because
  those names carry the price map's prices and would be enabled at once in `open` mode. The prefixes of each
  provider kind are one table (`tranibor_core.provider_routes`), which the adapter's naming also reads. A row named
  under a prefix with no provider, left by a gateway sync that predates S106-27, is not deleted and not marked
  missing; a provider's sync reports its name as a conflict and leaves it alone. `mint_key` with
  `models=["<prefix>/<id>"]` is enough to restrict a run to one model, as in (b), so nothing changes there.
- **S106-09 (price rule)**: a paid model that is absent from LiteLLM's price map and whose response carries no
  `usage.cost` is priced **0** by the gateway, silently, and a run's budget is then never consumed. Budget
  enforcement on such a model depends on the provider returning `usage.cost` (not checked), or on a price set in the
  gateway (`model_info` per model, which a wildcard route cannot hold). The plan's rule that a model without a
  price is unusable must therefore be enforced by the platform before the call, not left to the gateway.
- Keep the stand-in's lesson for any test with a fake upstream: a constant response `id` makes LiteLLM drop every
  spend-log row after the first (the id is the row's key), while the key's spend still moves. Give each answer a
  distinct id.
- A model name with a trailing space passes the allowlist check (whitespace is stripped) and the gateway then drops the
  connection while building the response header; no other model is reachable that way.
