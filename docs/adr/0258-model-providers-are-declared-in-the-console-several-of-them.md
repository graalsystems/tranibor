# 0258 — Model providers are declared in the console, several of them

> **Amended by [ADR 0350](0350-a-declared-provider-can-be-served-through-the-deployment-s-gateway.md)** (2026-12-21): a
> kind is not a plugin but a closed list in the code (§3); a model of a provider served through the deployment's gateway
> resolves to that gateway (§5); the direct per-run-key path (§6) stays written and is not wired.

- **Status**: proposed, 2026-12-02, by the product owner's decision D6 of that day (plan
  [PLAN-2026-12-02-agents-at-work](../plan/PLAN-2026-12-02-agents-at-work.md), stream S91, story S91-04)
- **Concerns**: `routers/org_connectors.py` (`_check_org_gateway`), `services/gateway.py` (`org_gateway`),
  `secret_store.py`, `services/egress.py`, the model catalogue (`GatewayModel`, `/admin/models`), the
  orchestrator's `load_project` and `prepare_stage`, `packages/adapters/src/tranibor_adapters/gateway/`
  (a new `openrouter.py`), `openapi.yaml` (through a `contract-change` PR, S91-11) and the console's Models
  page; amends [ADR 0109](0109-an-organisation-brings-its-own-model-gateway.md) (at most one gateway per
  organisation) and [ADR 0060](0060-a-gateway-agnostic-model-catalogue.md) (the OpenRouter adapter it
  foresaw); builds on [ADR 0058](0058-connector-secrets-are-write-only-values.md) (sealed write-only
  secrets), [ADR 0088](0088-a-deployment-reference-is-the-operator-s.md), [ADR 0066](0066-the-organisation-egress-allowlist.md)
  and [ADR 0070](0070-network-access-is-bounded-and-enforced-per-run.md) (egress); read by
  [ADR 0259](0259-the-console-s-navigation-is-tiles-with-one-accent-and-providers-show-their-marks.md)
  (the marks)

## Context

OpenRouter must work as a model provider, and an organisation must be able to use several providers at
once. Checked on `main` at `44f9fc12b`:

- **One gateway per organisation.** An organisation declares its gateway as an organisation connector of
  kind `gateway` (`litellm` or `openai-compatible`), and a second is refused with a `409`
  (`org_connectors.py:221-245`, ADR 0109 §1). The rule was meant to keep the choice from falling to the
  alphabetical order of two names; it also forbids using two providers side by side.
- **Declared as a connector, not as a provider.** `gateway` is a connector kind: it is created from
  Installed connectors, next to a Jira or a SharePoint, and the Models page only links there. Nothing
  tells an administrator that this is where a model provider is added.
- **OpenRouter has no adapter.** It works through the generic `openai-compatible` connector
  (`gateway/openai_compatible.py`), which lists models only: no key minted per run, no cap, no cost read
  back (its capabilities are `list_models` alone, ADR 0060). ADR 0060 foresaw "OpenRouter (provisioned keys
  with a credit limit)" and nothing built it.
- **Where the key lives.** The sealed, write-only value of ADR 0058 already exists for an organisation
  connector. The product owner's decision is that a provider's key is **typed in the console and sealed
  there**, never placed in the operator's secret manager: the operator must not be the one who knows an
  organisation's OpenRouter key, and an organisation must not wait for a deployment to add a provider.
- **A model names a vendor, not a route.** `GatewayModel.provider` is the vendor's name as the gateway
  says it (`owned_by`), and a catalogue entry has a `model_name` (the alias agents use) and a
  `litellm_model` (what the gateway routes). Which gateway a run reaches is decided elsewhere
  (ADR 0109 §2: the project's own, else the organisation's, else the deployment's). Two providers serving
  the same vendor's model, or the same alias, have no way to be told apart.

## Decision

1. **A model provider is a resource of its own, declared in the console.** It has a **kind**, a unique
   **name** (a slug), a **base URL** where its kind needs one, a **sealed key** and a **level**. It is
   created, edited, tested and removed from **Models > Providers**, not from Installed connectors. It is
   not a connector: a connector extends what an agent can do, a provider is where the agent's thinking
   happens, and the two have different approvals, budgets and audits.

2. **Two levels, several providers at each.** A **platform** provider is declared by a platform
   administrator and is seen by every organisation, which may use it and never edit it, nor read what is
   behind it. An **organisation** provider is declared by an organisation administrator (the permission of
   `model:catalogue:manage`, ADR 0060) and is seen by that organisation only. There is no limit of one:
   the `409` of ADR 0109 §1 goes. A name is unique across the levels an organisation sees: an
   organisation cannot declare a name a platform provider holds, so a model's provider is never
   ambiguous.

3. **The kinds.**

   | Kind | What it is | Key per run, cap, cost read back |
   |:--|:--|:--|
   | `litellm` | A LiteLLM gateway, today's adapter | yes (virtual keys, teams, hard budget) |
   | `openai-compatible` | Any gateway speaking the OpenAI protocol | no: Tranibor's own budgets only (ADR 0060) |
   | `openrouter` | OpenRouter, its own adapter (6) | yes (a key per run with a credit limit) |
   | `direct` | A vendor's own API, no intermediary | no; refused in staging and production, as ADR 0109 §1 already refuses it |

   The direct vendors (Anthropic, OpenAI, Google, Mistral, and so on) are reached **through** a `litellm`
   provider or through `openrouter`, as today: this decision adds no adapter per vendor. A kind is a
   plugin registering `register("gateway", "<kind>", spec)` bound by the gateway conformance suite
   (ADR 0060); Portkey, Kong and the others listed there remain future kinds.

4. **The key is a sealed write-only value, in the console.** It is sent once (`PUT …/providers/{name}/key`),
   sealed under ADR 0058's envelope encryption with the name `provider/<name>/key`, and **never returned,
   never logged, never in an audit line, never in a screenshot of the form**: the field is never
   pre-filled, and the page shows only that a key is set and when it was last set. Replacing it is a new
   write; clearing it disables the provider. Several keys for one provider (ADR 0089) are **not** offered:
   model keys are left out of ADR 0089 on purpose, the gateway routes and falls back. A platform
   provider's key is sealed under the platform's own scope, written by a platform administrator only
   (ADR 0088's reasoning: an organisation's administrator never reaches another's, nor the platform's).
   An operator may still give a reference (`env:`, a vault scheme) for a platform provider, as ADR 0058
   allows; the console never asks for it, and an organisation administrator cannot write one. **No key in
   Infisical, in a chart value or in a pod's environment is needed to add a provider**; a deployment
   without `CHOREGOS_SECRETS_KEKS` refuses the write with the `409` of ADR 0058 §4.

5. **A model names its provider.** A catalogue entry gains a `provider_name`: the declared provider that
   serves it, set when the entry is synced from that provider or added by hand. It is distinct from the
   **vendor** (`GatewayModel.provider` today, derived from the model's own identifier, such as
   `anthropic` in `anthropic/claude-…`), which stays what the marks of ADR 0259 draw: a model shows its
   **vendor's** mark, and the route (the declared provider's name, with its kind) beside it where it
   matters. A provider itself, on Models > Providers, shows the mark of its **kind** (ADR 0259, Consequences). An alias (`model_name`) is unique per organisation, so an agent's `model` still names one
   catalogue entry and therefore one provider; an agent never writes the provider's name. A run uses:
   1. the project's own `gateway` connector, if it has one (ADR 0109 §2, unchanged);
   2. otherwise the provider of the model's catalogue entry;
   3. otherwise, for an entry without one (the entries that exist today), the organisation's single
      declared provider, else the platform's default, else the deployment's gateway.

      **Amended (S91-17c): until the catalogue is synced from a declared provider, step 3 is the
      deployment's gateway only.** Every entry that exists today was synced from that gateway, and nothing
      yet records which provider lists a model. Sending such an entry to "the single declared provider"
      would route a model to a provider that may not serve it, and change where the data goes and what it
      costs on the day an administrator declares a first provider, which §7 forbids. An administrator
      names the provider of an entry (`PATCH` of the entry, or at creation); the single-provider default
      comes with the per-provider sync.

   A provider that is disabled, in error or without a key makes its models **unusable**, listed as such on
   the Models page, and a run that resolves to one is refused before anything is minted, naming the
   provider; it never falls to another provider, which could change where the data goes and what it costs.

6. **OpenRouter has its own adapter.** The key the administrator enters is OpenRouter's management (provisioning)
   key. The adapter lists the catalogue with its prices (`pricing`), mints **a key per run with a credit
   limit** (`virtual_keys`, `hard_budget`: the run's reservation, ADR 0047), reads the spend back from that key
   (`spend_readback`) and deletes it when the run ends. It has no `teams`. Its host is fixed by its kind:
   an `openrouter` provider has no base URL to type. A provider whose management key cannot mint keys falls
   back to the `openai-compatible` behaviour and says so on the page. Which of OpenRouter's endpoints and
   fields the adapter relies on is checked against the service's current documentation and a live call
   (S91-22), not assumed here.
   S91-22 checked them against the documentation of 2026-12-02 (no live key yet): keys are `POST/GET/DELETE
   /api/v1/keys[/{hash}]` with a management key, `limit` in USD and `expires_at`; the secret is returned once;
   a key's read-back gives its USD `usage` and **no tokens**, a key has **no model allowlist** and no metadata
   (the run is named in its `name`); prices are per-token strings on `GET /api/v1/models`, `-1` meaning a
   dynamic router. The adapter's `spend` therefore carries the cost alone.

7. **Existing gateways are not lost.** An organisation connector of kind `gateway` keeps working and appears
   in Models > Providers as a provider of the same kind, named after the connector, read through to its
   sealed secrets; it is edited where it is declared until S91-17 moves it. No run changes route on the
   day of the change: the rule of 5.3 reads the organisation's single provider exactly as ADR 0109 §2
   read its single gateway.

8. **Egress is recorded when a provider is declared.** Declaring or editing a provider goes through the
   same gate as a connector (`egress_gate_for_connector`, ADR 0066): its host joins the organisation's
   egress allowlist, or the declaration is refused naming the host when the organisation's ceiling forbids
   it. A platform provider's host is listed on the Network page for the operator to open, as ADR 0109 says
   of a gateway (the platform does not change the cluster's policy). An `openrouter` provider's host
   is fixed, so the entry is the same for everyone. The model call itself is not a runner's own egress
   (the agent calls the provider's gateway with the run's key, ADR 0070); a runner never receives a
   provider's management key, only the run's key.

9. **Every change is audited, none carries the key.** `model.provider.create`, `.update`, `.delete`,
   `.test`, `.key.set` and `.key.clear` are written with the provider's name, kind, level, base URL host and
   the actor; a platform provider's changes are written to the platform's log and shown to every organisation
   that uses it as a change of availability. A test that asserts no audit line, log line or response of
   these routes contains the key is part of S91-17.

## Alternatives rejected

- **Keep the key in the operator's secret manager (Infisical).** The product owner decided against it: the
  platform's operator would hold every organisation's key and every new provider would need a deployment.
- **Keep one gateway and add OpenRouter as the gateway's backend.** LiteLLM can route to OpenRouter, and
  that stays possible through a `litellm` provider; it gives no per-run key at OpenRouter, no cost read
  back from it, and still forbids a second route.
- **The agent names its provider.** It would make an agent version depend on how an organisation wired its
  providers, and break when one is renamed; the catalogue entry carries the route instead.
- **A provider is a connector kind.** It is today's arrangement, and what hides it from the administrator.
- **Fall back to another provider when one fails.** It silently changes where the data goes and what it
  costs; the gateway already falls back among its own deployments, which is the right place.
- **Several keys per provider (ADR 0089).** Left out for the same reason ADR 0089 left model keys out.

## Consequences

- A migration adds the provider table (under forced RLS like the registry, `org_id` null for the platform
  level) and `provider_name` on catalogue entries; the `409` and `_check_org_gateway`'s uniqueness go
  with S91-17, the `direct` refusal stays.
- The contract changes in S91-11 (a provider resource, the `provider_name` on a model entry,
  `openapi.yaml`), the routes in S91-17, the adapter in S91-22 and the page in S91-23; none is in this PR.
- A deployment that never declares a provider behaves as today: the deployment's gateway serves the runs.
- Limits, stated: a platform provider's key cannot be rotated by an organisation, and one provider's outage
  is not covered by another (5); the `openrouter` kind trusts OpenRouter with the prompts of the models
  routed there, which an organisation's data-residency rules (a later decision) may forbid per provider.
