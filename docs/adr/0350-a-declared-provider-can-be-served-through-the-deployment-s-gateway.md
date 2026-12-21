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
