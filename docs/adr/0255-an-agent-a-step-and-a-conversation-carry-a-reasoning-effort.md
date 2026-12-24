# 0255 — An agent, a step and a conversation carry a reasoning effort

- **Status**: proposed, 2026-12-02, by the product owner's decision D2 of that day (plan
  [PLAN-2026-12-02-agents-at-work](../plan/PLAN-2026-12-02-agents-at-work.md), stream S91)
- **Concerns**: `AgentSpec` (`tranibor_api.schemas.agents`), `workflow.schema.json` (the agent step and the
  decision step), the conversation's settings (stream S63), `ModelRef.params`
  (`tranibor_contracts.stage`), `tranibor_core.models` (profiles), the runner backends
  (`tranibor_runner.backends`), the LiteLLM gateway and its chart, `GatewayModel.supports_reasoning`,
  the cost ledger and the run record; builds on [ADR 0060](0060-a-gateway-agnostic-model-catalogue.md)
  (the model catalogue) and [ADR 0047](0047-a-budget-is-a-reservation.md) (a budget is a reservation)

> **Amended by [ADR 0361](0361-the-box-of-a-discussion-shows-one-mode-and-names-its-objects.md)** (2026-12-23): the screen of §2 — the Ask box shows one mode in place of the effort; the exact level stays one step away, in the same menu. The API is unchanged.

## Context

How hard a model thinks is the biggest lever on the quality, the latency and the cost of a run, and the
platform gives nobody the control (checked on `main` at `dbf2795`):

- `AgentSpec` has `model` and `backend` and nothing else about how the model runs
  (`schemas/agents.py:533-534`); a workflow's agent step has a `model` and no effort
  (`workflow.schema.json:259-263`, the decision step's `model` near line 1080).
- `ModelRef.params` is a free dictionary (`stage.py:123-135`), but the only value ever put in it is
  `temperature: 0` for the three platform profiles (`models.py:23-25`), and the runner backends never read
  it (`backends/base.py:136-153`): a parameter written there would go nowhere.
- The LiteLLM chart sets `drop_params: true` (`charts/tranibor/charts/litellm/templates/deployment.yaml:71`):
  a parameter the target model does not know is **removed without a trace**. Sending an effort through
  the gateway today would be silently ignored by every model that cannot honour it.
- The catalogue already knows which models reason (`GatewayModel.supports_reasoning`, `domain.py:426`), as
  the gateway says; nothing uses it to decide a call.

The providers do not agree on the control. OpenAI takes `reasoning_effort`; Anthropic takes
`output_config.effort` (`low`, `medium`, `high`, `xhigh`, `max`) with adaptive thinking, and the models
before the 4.6 generation still take a thinking token budget (`thinking.budget_tokens`, which the newest
models refuse with a `400`); Gemini takes a thinking budget (or a thinking level on the newest
generation); OpenRouter normalises it as a `reasoning` object. An author must not have to know any of
this, and must not be told "done" when the model ignored the request.

## Decision

1. **One scale: `effort` is `auto`, `low`, `medium`, `high` or `max`.** `auto` (the default, and what an
   absent field means) leaves the choice to the model and the provider's own default: nothing is sent.
   The four others are an ordered request for more thinking. The scale is the platform's, not a
   provider's: it names intent, and a table (3) turns it into each provider's parameter. A value outside
   the scale is refused when written, with its path (ADR 0101).

2. **Where it is set, and which wins.** `effort` is a field of **an agent version** (`AgentSpec`, immutable
   as the rest of the version), **a workflow's agent step** and its decision step, and **a conversation**.
   For a run, the step's value wins over the version's; an absent step value inherits the version's; an
   absent version value is `auto`. A conversation's choice applies to that conversation's turns only, over
   the agent's default, and is never written back to the agent version. A project or an organisation
   may **cap** the effort (a later decision), never raise it: nothing here lets a lower level force a
   higher one on another.

3. **The gateway translates; the author never writes a provider's parameter.** The resolved effort
   becomes `ModelRef.params["effort"]` for the run (the scale value, never a provider's), and the call
   path that reaches the provider turns it into the provider's parameter:

   | Provider family | Parameter sent | `low` / `medium` / `high` / `max` |
   |:--|:--|:--|
   | OpenAI (and compatible) | `reasoning_effort` | `low` / `medium` / `high` / the highest the model accepts (`xhigh` where it exists, else `high`) |
   | Anthropic, current models | `output_config.effort`, with adaptive thinking | `low` / `medium` / `high` / `max` |
   | Anthropic, models that still take a budget | `thinking: {type: enabled, budget_tokens}` | 1,024 / 4,096 / 16,384 / 32,768 tokens, always below `max_tokens` |
   | Gemini | thinking budget (or thinking level on the newest generation) | 1,024 / 8,192 / 24,576 / the model's maximum |
   | OpenRouter | `reasoning: {effort}` | `low` / `medium` / `high` / `high` |

   The numbers are starting points, held in one table in `tranibor_core` and tuned there, not in an
   ADR; a model the table does not know falls back to its provider family. `auto` sends nothing. A
   backend that cannot carry a parameter (an ACP backend with no such option) is told, per 4.

4. **A model that cannot reason says so; it is never dropped silently.** `drop_params` stays for what
   it was set for (model generations disagree on `temperature`), but an effort other than `auto` is
   checked **before** the call against `supports_reasoning`:
   - **When written**: an agent version, a step or a conversation that names an effort and a model the
     catalogue says does not reason is accepted with a **warning** (`effort_ignored_by_model`: the model,
     the effort), shown by the console and by `tranibor validate`, because the model may be changed
     later and the catalogue may be incomplete (`supports_reasoning` is `None` when the gateway does not
     say, which warns nothing).
   - **At run time**: the run resolves the effort to **`auto`** and **records why**
     (`effort_applied: auto`, `effort_requested`, `effort_note: model_without_reasoning`). It does not
     fail the run and it does not claim the effort was applied.
   - A backend that cannot pass the parameter is treated the same way (`effort_note: backend_without_effort`).

5. **The budget reservation scales with the effort (ADR 0047).** A thinking token is an output token and is
   billed as one. The reservation of a run's key is made from the stage's budget as today; for an
   effort other than `auto` the **estimate of output tokens per turn** that the reservation and the
   floor use is multiplied by a factor per level (`low` 1.0, `medium` 1.5, `high` 2.5, `max` 4.0,
   starting values held beside the table of 3), so that a stage asked to think harder is not started with
   a key that cannot pay for it. The caps do not change: a stage still stops at its budget, and a refusal
   is still `reason="budget"`. A budget too small for the requested effort at the floor is refused
   before the stage starts, with that reason, rather than run at a lower effort without saying so.

6. **The run records what was asked and what was applied.** Each model call of a run's trace and the
   run's record carry `effort_requested` (the resolved scale value), `effort_applied` (the value sent, or
   `auto`), the provider parameter actually sent (`reasoning_effort=high`, `budget_tokens=16384`) and
   `effort_note` when they differ; the cost ledger keeps the reasoning tokens apart when the provider
   reports them. The console and the export of an agent (ADR 0249) show the version's default.

## What this does not cover

- **A per-turn effort chosen by the model**, or an effort that rises on a retry: the effort is fixed for
  the stage.
- **Reasoning content display** (showing a summary of the thinking): a separate decision.
- **Caps by project or organisation**: named in 2, not decided.
- **The provider plumbing and the controls** are stories S91-14 (the gateway call, the runner backends,
  the record) and S91-15 (the builder, the step panel, the conversation); the contract is S91-10.

## Consequences

- An author asks for "high" once and it means the same on every provider; a model that cannot reason
  is named instead of quietly answering at its default.
- `ModelRef.params` becomes meaningful: the first runner backends read it (S91-14), and a replayed
  history that predates the field still resolves to `auto`.
- A higher effort costs more and is reserved as such: a run that used to fit a small budget may be
  refused at the floor until its budget is raised, which is the intended signal.
- The numbers of 3 and 5 are guesses to be corrected by the first measured runs (S91-14 records them);
  correcting a number is a code change, not a contract change.

## Alternatives rejected

- **Writing the provider's parameter in the agent** (`reasoning_effort: high`, `budget_tokens`). Each
  agent would then be tied to one provider, and a model change would silently turn the parameter into
  one the new model drops.
- **Only a thinking-token budget as the scale.** The newest Anthropic and OpenAI models take a level,
  not a count, and a count is meaningless to an author who has not read the provider's pricing.
- **Dropping the parameter for a model that cannot reason, as `drop_params` would.** It is the silent
  failure this decision exists to remove: a run recorded as "high" that ran at the default.
- **Failing the run when the model cannot reason.** A model may be swapped after the effort was
  written and the catalogue's `supports_reasoning` may be unknown; a warning when written and a recorded
  `auto` at run time keep work moving without lying.
- **One effort per organisation.** The need is per agent, per step and per conversation: a triage step
  and a design review do not think alike.
