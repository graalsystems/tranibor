# Plan — 2026-12-02: agents that ask for what they lack, think as hard as asked, and show what they are (stream S91)

On 2026-12-01 the product owner asked eight questions about agents at work, and answered the open calls on
2026-12-02:

1. An agent may lack a tool or a privilege. Claude Code asks the person and goes on; what does the platform
   do, and what should it do?
2. Should an agent, a step and a conversation carry a reasoning **effort**, as Claude's apps do?
3. What guardrails do agents have, in what form, and can a person read them?
4. The model behind an agent is still unclear: the providers' **real marks** everywhere a model appears.
5. **OpenRouter** must work as a model provider.
6. The left navigation looks dull and its icon colours do not help.
7. A workflow's diagram shows a plain circle per step: it must say at a glance whether a step is an agent
   (and how hard it thinks, with which model), a decision model or a person.
8. Creating an agent must be as easy as a visual agent builder, and a developer must be able to point at a
   repository to import one.

Checked against `main` at `dbf2795`. This page changes no code. ADRs **0255** to **0260** are written in wave
0 (stories S91-01 to S91-06); ADR 0231 is accepted there. When this page and the code disagree, the code wins
and the page is a bug.

Status words: **exists** (in the code), **partial**, **missing**.

Neighbouring work this plan builds on and does not redo: stream S90
([PLAN-2026-11-29-agent-definition-and-approvals](PLAN-2026-11-29-agent-definition-and-approvals.md)) — the
export of an agent's definition (ADR 0249) and `approval_when`, approvals that depend on a call's arguments
(ADR 0250); story S57-12, tools disclosed on demand (`search_tools`, `describe_tool`).

---

## 0. What the audit found

Paths are under `apps/api/src/tranibor_api/` unless they start elsewhere.

### 1. A missing tool or privilege — **refused, never asked for**

| What | Where | Today |
|:--|:--|:--|
| A tool outside the version's closed set | `routers/internal.py:1210-1218`, `packages/tools-mcp/src/tranibor_tools_mcp/server.py:109` | **Exists** as a refusal: `404` (unknown and not allowed answer alike), `unknown tool: X` to the model. Nothing the agent can ask |
| A wider file scope | `routers/internal.py:438-491`, `packages/core/src/tranibor_core/policy_ceiling.py` | **Exists**: `request_scope_change`, granted under a threshold, else a person (`human_requests`, kind `scope_change`) |
| A connector write | `services/broker.py:381-389`, ADR 0035, ADR 0196 | **Exists**: `approval` operations become proposed actions a person approves |
| A host | `routers/egress.py:240-290`, ADR 0066 | **Partial**: a member asks, an administrator approves; an agent cannot ask, the runner refuses (`packages/runner/src/tranibor_runner/guardrails.py:275-309`) |
| Tool discovery | `server.py:67` (`listChanged: False`) | **Missing**: S57-12 is open, never started |
| What an agent wanted and lacked | `metrics.py:159`, `components/agents/access-view.tsx:22` | **Partial**: a denial counter and the access tab's "named but not reached"; an API `404` is only a trace span; `hosted.mcp_refused` is not shown |

### 2. Reasoning effort — **missing**

| What | Where | Today |
|:--|:--|:--|
| On the agent, the step, the conversation | `schemas/agents.py:533-534`, `packages/contracts/schemas/workflow.schema.json:259-263` | **Missing**: a `model` string only |
| Parameters reaching the provider | `packages/contracts/src/tranibor_contracts/stage.py:123-127`, `packages/runner/src/tranibor_runner/backends/base.py:136-153` | **Missing**: `ModelRef.params` exists, holds only `temperature: 0`, and no runner backend reads it |
| The gateway | `charts/tranibor/charts/litellm/templates/deployment.yaml:71` | `drop_params: true`: a parameter a provider does not take is dropped **silently** |
| Is the model a reasoning model | `packages/core/src/tranibor_core/domain.py:426-427`, `components/agents/composition.tsx:79` | **Exists**, display only (a badge) |

### 3. Guardrails — **exist, scattered, lax defaults, not readable**

ADR 0084 places six guard points outside the agent. In force: the injection check on inputs and tool results
(`warn` by default, `packages/contracts/src/tranibor_contracts/policy.py:99`), secret masking at the gateway
(off by default, `policy.py:89`), tool policies (broker, ADR 0128; `deny_commands`, `deny_paths`), the egress
proxy (ADR 0070, 0145), budgets reserved at the gateway (ADR 0047), the tool-call cap, loop detection, output
validation, suspension. **Missing**: personal data (PII) detection, moderation, denied topics, grounding checks
(ADR 0084 §7 leaves them undecided), trajectory evals (ADR 0020). **Form**: a project's policy YAML
(`components/project-settings/guardrails-section.tsx:30-40`) with one list per mechanism (`deny_paths`,
`allow_domains`/`deny_domains`, `deny_commands`, `builtin_web_tools`, an operation's
`allowed`/`approval`/`forbidden`); MCP servers cannot be denied by rule; the agent's page shows no guardrail.

### 4. The model and its provider on screen — **partial**

`components/provider-logo.tsx:17-26` draws a **letter on a tile**, deliberately (`:4-8`: the console's content
policy refuses outside images; marks are trademarks), and only the agent's Composition card uses it. The
builder's model select, `/admin/models`, the workflow step panel (`components/workflows/step-details.tsx:192-202`)
and the run view (`components/journey/step-panel.tsx:172-175`) show text; the agent list shows nothing.
OpenRouter is not among the known providers.

### 5. OpenRouter — **partial**

No adapter. It works through the generic `openai-compatible` gateway connector
(`packages/adapters/src/tranibor_adapters/gateway/openai_compatible.py`), which lists models only: no per-run
key, no cap, no measured cost (`:7-12`, `:98-99`). ADR 0060 (`:91-94`) foresaw an OpenRouter adapter with
provisioned keys. ADR 0109: an organisation declares **at most one** gateway (`409` for a second), from
Installed connectors; the platform's own models come from the chart's LiteLLM values, not from the console.

### 6. The navigation — **exists, coloured by group**

`components/shell/sidebar.tsx`, `components/shell/navigation.tsx`: lucide icons, each group in its hue
(`GROUP_HUES`, `:94`: Work indigo, Library teal, Organisation orange; ADR 0120, S55-01, S55-11), the active row
on `accent-soft`, a rail when folded. An operator's theme (ADR 0064) changes colours only, never the layout.

### 7. The workflow diagram — **a circle that says nothing of the actor**

`components/journey/journey-map.tsx:604-700`: an agent is a 13 px circle (`map/layout.ts:31`), a person a
silhouette, a decision a diamond. `journey/model.ts:158-184` keeps the agent reference and **drops
`step.model`**; `use-agent-resolution.ts` gives the side panel a version and a name, never the nodes. No
contract carries a provider or an effort. `lib/model-resolution.ts:22-61` can resolve a provider from the
catalogue; only the Composition card uses it.

### 8. Creating and importing an agent — **close, two gaps**

**Exists**: the two-step New agent page with "Draft it for me" (`app/agents/new/page.tsx`,
`services/agent_drafts.py`), the form builder (`components/agents/builder.tsx`), a one-shot trial capped at
$0.50 (`components/agents/trial.tsx`), immutable versions and gated releases (ADR 0071), hosted agents from an
image or an uploaded zip (ADR 0080), remote A2A agents by card URL (ADR 0062), signed plugins (ADR 0093).
**Missing**: importing an agent from a repository URL (only skills import from a URL, S32-05), a `tranibor
agent` CLI command to import, a multi-turn trial, a "start from a template" gallery. ADR 0231 (one
administrator for a trusted source's listed plugins) is **proposed**.

---

## 1. Decisions

Taken by the product owner on 2026-12-02; the ADRs of wave 0 write them down.

| # | Decision | Where |
|:--|:--|:--|
| D1 | An agent **asks** for what it lacks (`request_capability`: a tool, a connector operation, a host, a file scope). A grant is **for the run first**, to unblock it, and **then proposed for the agent** as a new version a person approves. Nothing is ever granted above the organisation's ceiling. Every request, grant, refusal and the version it leads to is in the audit log and in the agent's History | ADR 0256 |
| D2 | `effort: auto \| low \| medium \| high \| max` on an agent version, a workflow agent step and a conversation; translated per provider by the gateway (`reasoning_effort`, a thinking budget), reserved in the budget, recorded with the run. A model that cannot reason says so instead of dropping it silently | ADR 0255 |
| D3 | Guardrail defaults tighten: the injection check **blocks** and the gateway's secret masking is **on**, for new and existing projects alike (a project may still loosen within its organisation's ceiling) | S91-07 |
| D4 | Permissions are written as **rules** — `allow`, `ask`, `deny`, in the shape of Claude Code's settings — at the organisation (the ceiling), project and agent levels; a `deny` always wins; `ask` becomes an approval; rules can name MCP servers and their tools. Conditions on arguments are ADR 0250's `approval_when`; no Cedar or Rego engine (ADR 0250). Content guardrails beside them: personal data, moderation, denied topics, grounding. **Every rule reads as a sentence in the console**, and a person can try a call to see which rule decides it | ADR 0257 |
| D5 | The providers' **real marks**, bundled with the console (no outside image), wherever a model appears | ADR 0259 |
| D6 | **Several model providers**, declared **in the console** at the platform and the organisation levels; the key is a sealed write-only value (ADR 0058), never in the operator's secret manager. OpenRouter is a provider kind with its own adapter: per-run keys with a credit limit, cost read back, its catalogue and prices. Amends ADR 0109's single gateway | ADR 0258 |
| D7 | The navigation becomes the **tiles** variant: each icon in a neutral tile, the active one filled with the single accent, the menu a rounded panel; group hues leave the navigation | ADR 0259 |
| D8 | A workflow step is drawn as a **card** that names its kind: an agent with its model, its provider's mark and its effort; a person with their group and delay; a decision model with its question kind; a platform step | S91-16 |
| D9 | An agent is imported **from a repository URL** pinned to a commit: a declarative agent (no code) on one administrator's word, an agent that brings code through ADR 0050's gate. ADR 0231 is **accepted with option A** and its recommendations (a `high` skill is not waived, a git release is not waived, no organisation opt-out yet): it relieves the signed OCI catalogue, not a git import | ADR 0260, ADR 0231 |

---

## 2. Waves

Stories of one wave run in parallel; a story starts once everything it depends on is merged (in the backlog,
a dependency in the same wave has a lower priority). Each story follows the Definition of done: `make ci`
green, its row in [status/S91.md](status/S91.md) says what it proves and what it does not, and nothing is ✅
without a test that fails in its absence.

| Wave | Stories |
|:--|:--|
| 0 | S91-00, S91-01, S91-02, S91-03, S91-04, S91-05, S91-06 |
| 1 | S91-07, S91-08, S91-09, S91-10, S91-11, S91-12, S91-13 |
| 2 | S91-14, S91-15, S91-16, S91-17, S91-18, S91-19, S91-20 |
| 3 | S91-21, S91-22, S91-23, S91-24, S91-25, S91-26, S91-27 |
| 4 | S91-28, S91-29, S91-30 |

---

## 3. Stories

### S91-00 · docs(plan): agents at work, stream S91 and its backlog stories

- **What**: this page, the S91 stories in `docs/plan/08-backlog.yaml`, `docs/plan/status/S91.md`, the index row
  in `docs/plan/STATUS.md`, and `tests/docs/test_plan_s91_in_backlog.py`.
- **Accept**: every `### S91-NN ·` heading is a backlog story, the backlog holds no S91 story this page lacks,
  every dependency comes before its story (wave, then priority); the test is red when one of these breaks.

### S91-01 · docs(adr): 0255, an agent, a step and a conversation carry a reasoning effort

- **What**: D2. The scale and `auto`; where it is set (version, step, conversation) and which wins (the step
  over the version, a conversation's choice for that conversation); the translation table per provider family
  (OpenAI `reasoning_effort`, Anthropic effort and thinking budget, Gemini thinking budget, OpenRouter's
  `reasoning`); what a model without reasoning does (a warning when written, `auto` at run time); the budget
  reservation scaled by effort; what the run records.
- **Accept**: indexed `proposed`; ADR 0060 links to it.

### S91-02 · docs(adr): 0256, an agent asks for what it lacks; a grant is for the run, then for the agent

- **What**: D1. `request_capability` (kind, name, reason) beside `request_scope_change` and `ask_human`; who
  decides (a policy threshold, else the people who may edit the agent); the run-scoped grant, bounded by the
  ceiling and the project's rules, ended with the run; the follow-up proposal as a draft version; the audit
  events (`capability.requested`, `.granted`, `.refused`, `agent.version.proposed`); what the model is told
  while it waits; how it composes with S57-12's discovery (an agent finds a tool it may ask for, never one the
  ceiling forbids). Amends ADR 0127.
- **Accept**: indexed `proposed`; ADR 0127 and ADR 0035 link to it.

### S91-03 · docs(adr): 0257, permissions are rules a person can read

- **What**: D4. The rule grammar (`mcp:<server>/<tool>`, `connector:<type>.<operation>`, `shell(<pattern>)`,
  `read(<glob>)`, `write(<glob>)`, `egress(<host>)`, `model(<id>)`, `*` wildcards), the three lists and their
  precedence, the levels and their intersection, `ask` → an approval with ADR 0250's `approval_when` for
  conditions; how the rules compile onto what exists (`deny_paths`, `deny_commands`, the egress lists, an
  operation's mode) so there is one decision function; the content guardrails (`pii`, `moderation`,
  `denied_topics` judged by a small model, `grounding`) and where each runs (ADR 0084's points); the sentence
  each rule renders as; refused when written where it would decide nothing (ADR 0101). Amends ADR 0084.
- **Accept**: indexed `proposed`; ADR 0084, ADR 0128 and ADR 0250 link to it.

### S91-04 · docs(adr): 0258, model providers are declared in the console, several of them

- **What**: D6. Providers at the platform level (a platform administrator) and the organisation level (an
  organisation administrator); several per level; the model's identifier names its provider; which provider
  a run uses; the key sealed (ADR 0058, ADR 0089); the provider kinds (`litellm`, `openai-compatible`,
  `openrouter`, and the direct vendors through the gateway); OpenRouter's per-run keys, credit limit and cost
  read back; egress recorded when declared (ADR 0109 §Consequences). Amends ADR 0109 and ADR 0060.
- **Accept**: indexed `proposed`; ADR 0109 and ADR 0060 link to it.

### S91-05 · docs(adr): 0259, the console's navigation is tiles with one accent, and providers show their marks

- **What**: D5 and D7. The tiles navigation (the mock-up of 2026-12-02 as reference), one accent from the
  theme, hues kept for the content (cards, pills, workflow families) and removed from the navigation; the
  providers' marks bundled as SVG, their notices, where they appear, the fallback for an unknown provider.
  Amends ADR 0120 and ADR 0043.
- **Accept**: indexed `proposed`; ADR 0120 links to it.

### S91-06 · docs(adr): 0260, an agent is imported from a repository; ADR 0231 accepted

- **What**: D9. What a repository may hold (`plugin.yaml`, `agents/*.yaml`, an A2A card, a hosted agent's
  sources); the pinned commit; the preview before anything is written; the gate (declarative → one
  administrator; code → ADR 0050, built by the platform as a hosted zip is); the source declared on the fly
  versus the operator's sources; private repositories through the organisation's forge account (ADR 0245).
  ADR 0231 → `accepted`, option A, with its recommendations 2-4.
- **Accept**: both indexed with their status; ADR 0093 and ADR 0231 link to 0260.

### S91-07 · contract(policy): the injection check blocks and secret masking is on by default

- **What**: D3. `SandboxPolicy.prompt_injection` defaults to `block`, `llm_security_analyzer` to `true`; the
  chart and the presets follow; a project that set a value keeps it; `docs/security.md` and the upgrade note.
- **Accept**: a test reads the defaults; a project without the keys gets `block` and masking; the replay suite
  holds; red with the old defaults.

### S91-08 · feat(web): the providers' marks, everywhere a model appears

- **What**: D5. `provider-logo.tsx` draws bundled SVG marks (OpenAI, Anthropic, Mistral, Google, Azure,
  Bedrock, Ollama, vLLM/local, OpenRouter), a neutral tile for an unknown one; used in the agent list, the
  builder's model select, `/admin/models`, the Composition card, the workflow step panel, the run view;
  `THIRD_PARTY_NOTICES.md` names each mark's source and licence.
- **Accept**: `make web-ci` green; a component test per place, red without the mark; no outside URL in the
  bundle (the content-policy test).

### S91-09 · feat(web): the navigation as tiles with one accent

- **What**: D7. `sidebar.tsx` and `navigation.tsx` per ADR 0259: the rounded panel, a neutral tile per icon,
  the active tile filled with the accent, the counts as accent pills, the folded rail keeping the tiles; dark
  and light; the operator's theme changes the accent only.
- **Accept**: `make web-ci` green; component tests of the active and folded states; screenshots dark and
  light in the PR.

### S91-10 · contract(schemas): effort on an agent version, a workflow step and a conversation

- **What**: D2. `effort` in the agent spec (`schemas/agents.py`), `workflow.schema.json` (agent step),
  the conversation's settings, `ModelRef.params` carrying it to the run; `make contracts`.
- **Accept**: `make contracts-check` green; a workflow with `effort: high` validates, `effort: huge` is
  refused with its path.

### S91-11 · contract(schemas): several model providers per level

- **What**: D6. A provider resource (kind, name, base URL, sealed key reference, level), the model identifier
  naming its provider, `openapi.yaml`; the single-gateway `409` removed.
- **Accept**: `make contracts-check` green; schema tests for each provider kind.

### S91-12 · contract(schemas): capability requests and permission rules

- **What**: D1 and D4. The `request_capability` tool's schema, the `capability` human request kind, the
  `permissions` block (`allow`, `ask`, `deny`) and the `content` block in the policy and the ceiling, the rule
  grammar's validator.
- **Accept**: `make contracts-check` green; the validator refuses a malformed rule with its position.

### S91-13 · feat(api): ADR 0231 option A — a trusted source's listed plugins install on one administrator's word

- **What**: `sources[].approval.single`, verified signed OCI releases only; the `plugin.approval.waived` audit
  entry; the console marks the plugin; `docs/plugins.md`, `docs/deployment.md`.
- **Accept**: the tests ADR 0231 lists, each red without the change.

### S91-14 · feat(gateway,runner): the effort reaches the provider and the run records it

- **What**: D2. The LiteLLM call and the runner backends (Claude Code, Codex, Gemini, opencode, Goose) pass
  the translated effort; `drop_params` no longer hides it (a warning event when a model ignores it); the
  budget reservation scales; the run and the step record the effort used.
- **Accept**: fake-gateway tests per provider family; a runner backend test per CLI; red without the change.

### S91-15 · feat(web): choosing the effort — the builder, the step panel, the conversation

- **What**: D2. An effort control beside the model in the builder and the workflow step panel, a selector in
  the Ask composer (as in Claude's apps), disabled with its reason for a model that cannot reason.
- **Accept**: `make web-ci` green; component tests, red without the control.

### S91-16 · feat(web,api): a workflow step is a card that says who acts and how

- **What**: D8. `journey-map.tsx`'s circle becomes a card per kind: an agent (provider mark, short model name,
  effort gauge once S91-21 lands), a person (group or person, the delay), a decision model (the model, the
  question kind), a platform step; a legend; `journey/model.ts` keeps `step.model`; the validate endpoint
  returns the resolved model and provider per agent step.
- **Accept**: `make web-ci` green; a component test per kind; an API test of the resolved model; screenshots.

### S91-17 · feat(api): providers declared at the platform and organisation levels

- **What**: D6. CRUD routes, the sealed key, the catalogue synced per provider, a run resolving its provider
  from the model identifier, egress recorded, audit entries; the chart's LiteLLM models still read.
- **Accept**: API tests (two providers in one organisation, a platform provider seen by every organisation,
  the key never returned); red without the change.

### S91-18 · feat(api,runner): request_capability — granted for the run, asked of a person, audited

- **What**: D1. The tool in the frame server; the threshold; the human request in the approvals inbox; the
  run-scoped grant honoured by the broker, the egress proxy and the runner; refusals above the ceiling; the
  audit events.
- **Accept**: tests for each kind (tool, operation, host, scope): granted, refused, above the ceiling; the
  grant ends with the run; red without the change.

### S91-19 · feat(api,orchestrator): permission rules compiled and enforced

- **What**: D4. One decision function over the rules and the existing lists; MCP servers and tools denied by
  rule disappear from the run's listing; `ask` creates an approval; `policy_warnings` for a rule that decides
  nothing.
- **Accept**: table-driven tests (rule × call → allow, ask, deny, with the rule that decided); red without
  the change.

### S91-20 · feat(api): import an agent from a repository URL

- **What**: D9. `POST /orgs/{org}/agent-imports` (URL, ref) → clone at the pinned commit, detection, a preview
  (what will be created, the gate it needs); `POST …/{id}/apply`; private repositories through the forge
  account; the audit.
- **Accept**: tests over a fixture repository per shape (plugin, agent YAML, A2A card, hosted sources); a
  moved ref is refused at apply; red without the change.

### S91-21 · feat(web): the effort on the workflow cards and in the run view

- **What**: D2 and D8. The effort gauge on an agent card, the effort used in the run view and the ticket's
  journey.
- **Accept**: `make web-ci` green; component tests.

### S91-22 · feat(adapters): an OpenRouter provider

- **What**: D6. `gateway/openrouter`: models and prices listed, a provisioned key per run with its credit
  limit, the cost read back, the `Fake` twin (ADR 0005); its mark and its procedure page.
- **Accept**: adapter tests against the fake; a live test behind `make test-live`; red without the adapter.

### S91-23 · feat(web): Models › Providers — add, test, remove a provider

- **What**: D6. The console page at both levels: the kind with its mark, the key typed once, a "test the
  connection" call, the models it brings.
- **Accept**: `make web-ci` green; component tests; the key field never pre-filled.

### S91-24 · feat(web,api): what the agent asked for, and "add it to the agent"

- **What**: D1. On the agent page and the run: what was asked, granted, refused, with the reason; "add to the
  agent" creates a draft version with the capability, shown as a change, published through the usual gates;
  every step in History and the audit log.
- **Accept**: component and API tests; the History entry names the request it came from.

### S91-25 · feat(web): permissions in plain words, and a call to try

- **What**: D4, readable. The policy editor lists each rule as a sentence ("Agents in this project may not
  call the delete tools of the GitHub server"), grouped by deny, ask, allow; an editor that builds a rule
  from pickers (server, tool, operation, host) with the YAML beside it; "try a call" answers allow, ask or
  deny and names the rule and the level that decided; the agent page shows its **effective** guardrails
  (rules, content checks, limits) with where each comes from.
- **Accept**: `make web-ci` green; a test per sentence form; the simulator's answer equals the API's
  decision function on a table of cases.

### S91-26 · feat(gateway,api): content guardrails — personal data, moderation, denied topics, grounding

- **What**: D4. At the gateway (ADR 0084's points): personal data masked or blocked by type, moderation,
  denied topics judged by a small model, a grounding check against the agent's knowledge; each a security
  event with its decision.
- **Accept**: fake-model tests per guardrail and mode; red without the change.

### S91-27 · feat(web,cli): import from a repository — the console and `tranibor agent import`

- **What**: D9. "Import from a repository" on the New agent page (URL, ref, the preview, apply); `tranibor
  agent import <url> [--ref]`; `make docs-cli`.
- **Accept**: `make web-ci` green; the CLI test against the fake API; `docs/cli.md` equal to the CLI.

### S91-28 · feat(web,api): a multi-turn trial of a draft

- **What**: the builder's Try panel becomes a conversation with the draft, under the trial cap, its tool calls
  and costs shown.
- **Accept**: component and API tests; the cap holds across turns.

### S91-29 · feat(web): start from a template

- **What**: a gallery of agent templates (the catalogue's agents and the examples) that opens the builder
  pre-filled instead of installing as is.
- **Accept**: `make web-ci` green; a component test per entry kind.

### S91-30 · docs: agents at work, end to end

- **What**: `docs/usage.md` (effort, providers, asking for capabilities, permissions, import),
  `docs/security.md` (rules, content guardrails, defaults), `docs/plugins.md` (import, ADR 0231), screenshots.
- **Accept**: `tests/docs/` green; every route and command named exists.

---

## 4. What this plan does not do

- **Tool discovery on demand** is S57-12's; D1 relies on it once merged and works without it (the agent names
  what it lacks).
- **A policy engine** (Cedar, Rego): rejected by ADR 0250 and not reopened; rules stay data.
- **Trajectory evals** (ADR 0020) stay proposed.
- **Brand themes**: the operator's theme still changes colours only (ADR 0064).
