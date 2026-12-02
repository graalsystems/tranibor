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
| A conversation | the select above the Ask composer; `PATCH /me/conversations/{id}` | the version's, for that conversation |

`auto` sends nothing: the provider decides. The platform maps the level to each provider's own parameter. A
model that does not reason runs at `auto`, and the run records that. The reservation of the step's budget
grows with the level, so a budget too small for the effort is refused before the step starts. The run keeps
the effort it applied (`GET /runs/{id}`, field `effort`) and shows it as a four-bar gauge.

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

Enforced today when a run lists its tools, when it calls one directly, and at the egress proxy. The runner's
own shell, read and write checks still use the older `scope.deny_paths` and `sandbox.deny_commands`, which
compile into the same rules and keep applying.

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
the field. Content checks for personal data, moderation, denied topics and grounding are part of the contract
but are not enforced yet.

## Capability requests

The frame tool `request_capability(kind, name, reason, arguments?)`, with `kind` one of `tool`, `operation`,
`host` or `scope`. A `deny` of the ceiling or the project refuses first. Otherwise a person approves or
rejects it, like any request that waits for a person; an approval is a grant for that run only. At most 10 requests per run, 3
waiting. `GET /orgs/{org}/agents/{slug}/capability-requests` lists what an agent asked for, by kind and name,
as granted, pending or refused. `POST /orgs/{org}/agents/{slug}/capability-requests/propose` appends a
granted request to the latest version as a saved, unreleased version (**Add it to the agent**); a second
proposal for the same request is `409 already_proposed`.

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
the levels an organisation sees (`409 provider_name_taken`). An organisation's provider needs its host opened
in **Network** (`egress_required`). Page: `/admin/models/providers`.

## Import

`POST /orgs/{org}/agent-imports/preview` pins a repository reference to a commit (or reads an uploaded
document) and returns each item with its gate; it writes nothing. `POST /orgs/{org}/agent-imports/apply`
names the commit and the digest, reads again, answers `409` if the source moved, and creates the declarative
agent, audited as `agent.import`. Command: `tranibor agent import` ([CLI reference](../cli/reference.md)).

| Shape found | Created by the import | Gate |
| :-- | :-- | :-- |
| a declarative agent (`kind: AgentExport`) | yes | one administrator |
| an A2A card | no, listed | one administrator |
| a skill rated low or medium | no, listed | one administrator |
| a skill rated high (a script or a URL) | no, listed | a second person |
| a plugin | no, listed | a second person |
| hosted sources | no, listed | a second person |

An import reads the declared parts only (identity, purpose, instructions, model, limits, budget, the tools it
names). What an export computes is ignored and named. Every tool it names stays closed.

## Not yet

- Start from a template, and a multi-turn trial of a draft: in progress, not on the current release.
- Content checks for personal data, moderation, denied topics and grounding.
- Importing several items at once, and installing a plugin found in a repository, from the import page.
