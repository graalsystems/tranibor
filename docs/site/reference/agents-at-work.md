---
title: Agent features
description: Reasoning effort, permission rules, capability requests, model providers, agent import and the organisation's ceiling, one short section each, with the routes and commands.
sidebar_position: 2.5
---

# Agent features

Short reference for the features of [Agents at work, end to end](../build/agents-at-work.md). Routes are
under `/api/v1` ([API overview](api.md)).

## Reasoning effort

How hard the model thinks. One scale: `auto`, `low`, `medium`, `high`, `max`.

| Where it is set | How | Wins over |
| :-- | :-- | :-- |
| An agent version | `spec.effort`, or **Reasoning effort** in the builder | nothing |
| A workflow step | `effort` on an `agent` actor ([Workflow YAML](workflow-yaml.md#actors)) | the version's |
| A conversation | the mode of the Ask box (**Choose a precise model…** for the exact level); `PATCH /me/conversations/{id}` | the version's, for that conversation |

`auto` sends nothing: the provider decides. The platform maps the level to each provider's own parameter. A
model that does not reason runs at `auto`, and the run records that. The reservation of the step's budget
grows with the level, so a budget too small for the effort is refused before the step starts. The run keeps
the effort it applied (`GET /runs/{id}`, field `effort`) and shows it as a four-bar gauge, not the effort
the version configured.

## Permission rules

`permissions: {deny, ask, allow, default}` in the organisation's ceiling, a project's policy and an agent
version. A rule is one line in one of seven forms:

| Form | Example | Can be `ask` |
| :-- | :-- | :-- |
| `mcp:<server>/<tool>` | `mcp:github/delete_*` | yes |
| `connector:<type>.<operation>` with an optional condition | `connector:argocd.sync(application=*-prod)` | yes |
| `shell(<pattern>)` | `shell(terraform apply*)` | no |
| `read(<glob>)` | `read(secrets/**)` | no |
| `write(<glob>)` | `write(.github/workflows/**)` | yes |
| `egress(<host>)` | `egress(*.example.com)` | no |
| `model(<provider>/<id>)` | `model(openai/*)` | no |

`deny` beats `ask`, which beats `allow`, inside a level; across levels the strictest verdict wins; `default`
answers a call that matches no rule (`allow` unless a level says otherwise). A rule is refused when written
if it is malformed, if it is an `ask` on a form that cannot pause a run, or if it loosens the level above.
`POST /orgs/{org}/permissions/try` answers what the rules say of one call without writing anything; the
console's **Try a call** uses it. `GET /orgs/{org}/agents/{slug}/access` returns the guardrails the agent
ends up with, each with its level and whether it is locked.

Enforced when a run lists its tools, when it calls one directly, at the egress proxy, at the model gateway
and in the runner's shell, read and write checks (the orchestrator sends the rule levels with the step). The
older `scope.deny_paths` and `sandbox.deny_commands` compile into the same rules and keep applying apart, so
nothing loosens. Limits: a shell rule matches the command as written, before any wrapper, not inside a script
it runs; Claude Code's own shell hook and read tool are not wired to the rules; an `ask` is a refusal in the
runner, and the agent answers with `request_capability`. Saving a policy answers `warnings` (`silent_rules`)
for a rule that decides nothing.

## Content checks and the organisation ceiling

| Setting | Default | Meaning |
| :-- | :-- | :-- |
| `sandbox.prompt_injection` | `block` | the injection check stops the stage before any run (`warn` and `ignore` are looser) |
| `sandbox.llm_security_analyzer` | `true` | secret masking at the model gateway |

Only the LiteLLM gateway can mask: with another kind of provider, a policy that wrote the setting is refused
and one that left the default runs unmasked with a `llm_guard_unavailable` warning.

The organisation's ceiling can forbid a project to loosen them, with `guardrails.prompt_injection`
(`warn` or `block`: the loosest value a project may set) and `guardrails.secret_masking: required`, set
through `PUT /orgs/{org}/policy-ceiling`. A policy that would loosen either is refused and the error names
the field. `GET /orgs/{org}/policy-ceiling/presets/regulated` returns a ceiling to start from: no loosening
of either key, and personal data masked.

The `content` block, in the ceiling and in a project's policy, holds the content guardrails. Each key is a
floor: the strictest mode wins, lists are united, a moderation threshold only goes down and a grounding score
only up.

| Key | Modes | Checked |
| :-- | :-- | :-- |
| `content.pii` (`types`: `email`, `phone`, `iban`, `card`, `national_id`) | `off`, `mask`, `block` | at the model gateway and by the orchestrator, on what an agent reads and says |
| `content.moderation` (`categories`, `threshold`) | `off`, `warn`, `block` | by a content judge |
| `content.denied_topics` (`topics`, sentences) | `off`, `warn`, `block` | by a content judge |
| `content.grounding` (`min_score`) | `off`, `warn`, `block` | the answer against the passages the run's knowledge search returned |

A `block` stops the request or fails the step with `content_blocked` (not retried); a `mask` replaces the
value with `[PII:<type>]`. Each check that found something is the event `security.content_checked`, with the
guard and the counts, never the text. Limits that remain:

- moderation and denied topics need a judge service (`TRANIBOR_CONTENT_JUDGE=http` and
  `TRANIBOR_CONTENT_JUDGE_URL`, on the API and on the orchestrator; see
  [the content judge](../../security.md#a-content-judge-for-moderation-and-denied-topics)).
  Where none is configured, a policy, a ceiling or an agent version that asks for either is refused with the
  code `content.no_judge`. One stored earlier still fails closed under `block` and open under `warn`, and the
  event says so. No real judge service has been run against it;
- **a discussion with an assistant is not checked** for moderation, denied topics or grounding: these checks run
  on a workflow's runs. A discussion goes through the injection guard on what its tools return, and through the
  gateway's masking of secrets and personal data. An assistant's **Composition** card lists only these;
- the judge reads the first 8,000 characters of a text;
- `address` and `name` cannot be found by a pattern: they are not detected, and the event says so. A card
  number is found by its check digit, an IBAN by its key, so a number without a valid one is not a finding;
- grounding is lexical: it catches an answer no passage supports and misses a paraphrase;
- the gateway applies the organisation's and the project's personal-data floor; the orchestrator also reads
  what the agent is about to read and what it answers. Results of the API's own tools are not read.

## Capability requests

The frame tool `request_capability(kind, name, reason, arguments?)`, with `kind` one of `tool`, `operation`,
`host` or `scope`. A `deny` of the ceiling or the project refuses first. Otherwise a person approves or
rejects it, like any request that waits for a person; an approval is a grant for that run only. At most 10 requests per run, 3
waiting. `GET /orgs/{org}/agents/{slug}/capability-requests` lists what an agent asked for, by kind and name,
as granted, pending or refused. `POST /orgs/{org}/agents/{slug}/capability-requests/propose` appends a
granted request to the latest version as a saved, unreleased version (**Add it to the agent**); a second
proposal for the same request is `409 already_proposed`. A proposal above the ceiling is `422` when made. Each
asked host or operation the organisation has not opened carries `needs`: the egress request or the
operation's policy still to decide, with its console link. A run that ends with a request pending emits
`capability.expired`. A scope, or a connector the version does not use, cannot be proposed (`422`).

## Model providers

A provider is declared in the console, at two levels (an organisation's and the platform's), several per
level.

| Kind | Reached at |
| :-- | :-- |
| `litellm` | the base URL you give |
| `openai-compatible` | the base URL you give |
| `openrouter` | OpenRouter's fixed host; a key per run with its own spending limit |
| `direct` | refused in staging and production |

Routes: `/orgs/{org}/providers` and `/platform/providers` (list, create), with `/{name}`, `/{name}/key`
(write-only) and `/{name}/test`. The key is sealed, never returned and never audited. A name is unique across
the levels an organisation sees (`409 provider_name_taken`). A model of the catalogue names its provider
(`provider_name`, set on **Models**); an entry without one is not defaulted to the only declared provider. An organisation's provider needs its host opened
in **Network** (`egress_required`). Page: `/admin/models/providers`.

## Import

`POST /orgs/{org}/agent-imports/preview` pins a repository reference to a commit (or reads an uploaded
document) and returns each item with its gate; it writes nothing. `POST /orgs/{org}/agent-imports/apply`
names the commit and the digest, reads again, answers `409` if the source moved, and creates the declarative
agent, audited as `agent.import`. `POST /orgs/{org}/agent-imports/apply-items` applies several items of one
preview, each through its own gate, and answers `created`, `waiting` and `refused` with a reason per item;
one refusal does not undo the others. Command: `tranibor agent import` with a repeatable `--item`
([CLI reference](../cli/reference.md)); the console's import page ticks every item with a gate.

| Shape found | Created by the import | Gate |
| :-- | :-- | :-- |
| a declarative agent (`kind: AgentExport`) | yes | one administrator |
| an A2A card | yes, read live from its address; a card that asks for authentication is refused | one administrator |
| a skill rated low or medium | yes, approved | one administrator |
| a skill rated high (a script or a URL) | a version waiting for a reviewer | a second person |
| a plugin | an install request, nothing installed; the approval fetches the same commit again | a second administrator |
| a hosted agent's folder (`hosted.yaml` with an `entrypoint`) | yes, a hosted agent whose build starts pending | the release gate of its policy |

An import reads the declared parts only (identity, purpose, instructions, model, limits, budget, the tools it
names). What an export computes is ignored and named. Every tool it names stays closed. A skill with a
script, and hosted sources without a manifest, stay listed. Not exercised: a real github.com or gitlab.com
fetch, a private repository, the hosted build and its release approval.

## Templates and the trial

`/agents/new` offers **Start from a template**: three starters the console ships (instructions only) and the
catalogue's agents (name and summary only). A pick fills the builder and saves nothing.

`POST /orgs/{org}/agent-trials` takes an optional `conversation` id and the earlier `history`; each turn is
its own trial run. The cap of 0.50 USD holds across the turns, and an exhausted conversation is `409`.
`GET /orgs/{org}/agent-trials/{conversation}` returns the turns and what is left. The history is replayed as
text in the request, not as the model's own turns.
