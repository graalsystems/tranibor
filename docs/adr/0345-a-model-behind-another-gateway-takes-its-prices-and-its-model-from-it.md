# 0345 — A model behind another gateway takes its prices and its model from it

- **Status**: accepted, 2026-12-22 (the product owner's request of 2026-12-20: "can I configure all this easily
  as the administrator who deploys the platform?"; measured the same night against an operator's gateway; proposed on
  2026-12-21, released in 0.34.2, and in service on the product owner's development and production instances since
  2026-12-22)
- **Concerns**: the embedded gateway's chart (`charts/tranibor/charts/litellm`: `templates/deployment.yaml`,
  `values.yaml`, `files/fill_from_upstream.py`), `docs/deployment.md` ("Price sheets"); builds on
  [ADR 0004](0004-cost-counted-at-the-gateway.md) (a run's budget is a virtual key's cap, its cost
  read at the gateway) and [ADR 0060](0060-a-gateway-agnostic-model-catalogue.md) (the catalogue's sync reads the
  gateway's `/model/info`), and on core #2712 (`provider_model`)

## Context

An operator may send the embedded gateway's models to another LiteLLM: a production instance may send
`platform/strong` to `example-claude-opus` on its organisation's own gateway, which calls Anthropic's
`claude-opus-5-5`. The embedded gateway has to know each model's price, since it counts a run's spend against
its key's cap (ADR 0004), and the console has to know the provider's model, which the embedded gateway cannot
see past the alias (`modelInfo.provider_model`, #2712). Both were written by hand in the deployment's values,
while the platform's gateway already holds them for the same alias:

- **Two copies of every price.** On 2026-12-21 the ten models of the operator's development instance carried
  their price sheet in both places. The copies agreed on every key written by hand, but one copy had fewer
  keys: the decision model's sheet had no cache price on the embedded side. LiteLLM therefore charged a run its
  cached tokens at the full input price, 0.006 dollars where the platform's gateway charged 0.0024 for the same
  call (50,000 tokens in, 40,000 of them cached).
- **Two changes for one.** Moving an alias to a model's next version, or changing a price, meant a pull request
  on the platform's gateway and another on the deployment, and a `provider_model` forgotten in the second shows
  the wrong model in the console.
- **The upstream already says it all.** The platform's gateway answers `GET /model/info` to the embedded
  gateway's own virtual key, for the aliases that key may call: the provider's model (`litellm_params.model`),
  the operator's prices and the price sheet LiteLLM merged in (cache, batch, above-threshold and tiered prices),
  the context window and the capabilities. It returns no provider key.

## Decision

1. **`fromUpstream: true` on a model of `tranibor-litellm.models`.** Such an entry names its alias upstream
   (its `model`, after the provider prefix), its `apiBase` and its key, and **no price**: the render refuses
   `inputCostPerToken`, `outputCostPerToken`, a `*cost*` key or `tiered_pricing` in its `modelInfo`, and an entry
   without an `apiBase`. Its `model_info` carries a mark.
2. **An init container fills the config at each start.** When one model is marked, the pod runs
   `files/fill_from_upstream.py` in the LiteLLM image before LiteLLM: it asks each upstream once per key for
   `/model/info`, and replaces each mark with the alias's price sheet (every `*cost*` key and `tiered_pricing`,
   a price written as a string turned into a number, #2150), its `max_*` and `supports_*` keys, and
   `provider_model`. A key the entry writes in `modelInfo` wins: an OpenAI model hosted by Azure keeps
   `provider_model: openai/…`. LiteLLM loads the filled copy from an emptyDir; the callbacks are copied beside
   it.
3. **It fails closed.** An upstream that does not answer after five tries, that does not list the alias, or
   that gives it no input or output price, stops the pod from starting. A model without a price counts nothing
   against a run's cap, and a wrong counter is worse than none. With one replica, the rolling update keeps the
   running pod until the new one is ready.
4. **A change upstream applies at the next start.** Each upgrade of the chart restarts the gateway; an operator
   who wants it at once restarts the Deployment. Nothing watches the upstream between two starts.
5. **Nothing else changes.** An entry without `fromUpstream` renders as before, the catalogue's sync still
   reads the embedded gateway's `/model/info`, and no contract changes.

## Consequences

- The deployment's values hold only the routing (alias, alias upstream, endpoint, key); the prices and the
  provider's model are written once, on the gateway that pays the provider.
- The embedded gateway counts what the upstream counts, with the same sheet: measured on the development
  instance's ten models, every cost LiteLLM computed (Haiku over its 100,000-token tier, Opus with cached
  tokens, the embeddings) is equal with the filled config and the hand-written one, except the decision
  model's cached tokens, where the filled one equals the upstream's.
- A start of the embedded gateway now needs its upstream to answer. When the upstream is down, the models
  behind it fail anyway; the models that do not read their upstream (Laya's `platform/decide`, a provider
  reached directly) are held up with them until it answers.
- Between a change upstream and the next restart, the embedded gateway counts with the former sheet. The
  difference is bounded by the restart the operator chooses; before this decision it lasted until someone
  edited the values.
- The console's "Vendor" of a model hosted by another company than its maker follows the upstream's model
  (`azure/…`) unless the entry names `provider_model`.
- Not done: refreshing the sheet without a restart (LiteLLM loads its config at start, and models stored in
  its database would be a second source); a check that the deployment's values and the upstream agree for the
  entries that keep their own prices.
