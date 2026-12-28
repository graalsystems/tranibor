---
title: Build an agent
description: From nothing to a published, governed agent used in a workflow, as a prompt agent, a coding agent, or a Python program with the agent SDK.
sidebar_position: 2
---

# Build an agent

An agent is an entry of your organisation's **agent registry**: a name, and versions that say what it
is told (instructions), what it runs on (a model, a backend or your own code), what it may use
(skills, tools, knowledge, network) and what it may spend (limits and budget). A workflow step names
the agent; the platform runs it in a sandbox, journals every call, and checks its result before the
work item moves on.

**What you will be able to do:** create an agent, publish it, use it in a workflow, publish its next
version, and know where to go for a program of your own, written with the agent SDK.

**Before you start:**

- the right to manage your organisation's agents (an organisation administrator);
- a project with a workflow you can publish (here `acme:billing-api`).

## Which agent do you need?

| You have | Build | Runs |
| --- | --- | --- |
| a judgement that instructions and a model can carry (write release notes, triage a ticket) | a **prompt agent**: instructions and a model, run by the platform's own tool loop | a workflow step |
| work in a repository (implement a change, fix a test) | a **coding agent**: instructions and a coding-agent backend such as `claude-code` | a workflow step, in a sandbox with the repository |
| a program of your own: a pipeline with a few model calls, a LangGraph graph, existing Python | a **code agent**, written with the [Python agent SDK](code-agents.md) | a workflow step, in your image |
| an agent built for Azure AI Foundry's hosted contract | a **hosted agent**: your container, unchanged | a workflow step, a session |
| a spoken assistant | a **voice agent**: a realtime model and a voice | a session only |
| a fixed computation with no model | not an agent: a `job` step of the workflow ([reference](../reference/workflow-yaml.md#actors)) | a workflow step |

## Part 1: a prompt agent, from nothing to a workflow step

Here: an agent that drafts the release notes of a change, following the
[`release-notes-style` skill](skills.md).

### 1. Create the agent

**In the console:** sidebar **Agents**, **New agent**, then *Or a prompt agent*. Fill card *1. The
agent* (name, identifier, instructions, model) and card *2. How it answers* (text or a JSON object, and
how it uses tools), then **Publish the agent**. Skills, tools and knowledge are added afterwards on the
agent's page (sections **Skills**, **Tools (MCP servers)**, **Knowledge**).

**By API**, the same agent in one call:

```shell
curl -s "$TRANIBOR_API_URL/api/v1/orgs/acme/agents" -H "Authorization: Bearer $TRANIBOR_TOKEN" \
  -H 'Content-Type: application/json' -d '{
  "slug": "release-notes",
  "display_name": "Release notes writer",
  "description": "Drafts the release notes of a change from its ticket.",
  "spec": {
    "instructions": "Write the release notes of {{ ticket.title }}. Follow the release-notes-style skill. Write them to release_notes.",
    "model": "profile:standard",
    "runtime": { "kind": "prompt" },
    "limits": { "max_turns": 20, "max_minutes": 10 },
    "budget": { "run_usd": 0.5, "daily_usd": 5.0 },
    "skills": [{ "slug": "release-notes-style" }]
  }
}'
```

| In `spec` | What it says |
| --- | --- |
| `instructions` | what the agent is told; `{{ ticket.title }}` and the like are filled from the work item |
| `model` | a profile of your instance (`profile:standard`, `profile:strong`, `profile:cheap`) or a model id; it wins over the model a workflow step names, except `profile:by_size` (the size rule), which yields to it as an absent model does |
| `runtime` | `{"kind": "prompt"}` here; absent for a coding agent, which names a `backend` instead |
| `limits` | `max_turns` (model and tool calls) and `max_minutes` per run |
| `budget` | what a run, a day and a month may spend, in USD |
| `skills` | the skills it carries ([Write a skill](skills.md)) |
| `mcp_servers` | the tools it may call, by server and tool name ([Tools](tools.md)) |
| `knowledge` | the knowledge bases it reads |
| `network` | hosts it needs, which can only narrow what the project allows |

**What you should see:** HTTP `201`, the agent at version 1, `active`. Use `"lifecycle": "draft"` to
keep it out of workflows until you activate it.

**A coding agent** is the same entry with a backend instead of a runtime, for steps that change the
repository:

```json
{
  "slug": "implementer",
  "display_name": "Implementer",
  "spec": {
    "instructions": "Implement the approved specification. Keep the change inside the allowed paths and add tests.",
    "backend": "claude-code",
    "model": "profile:strong",
    "limits": { "max_turns": 120, "max_minutes": 60 },
    "budget": { "run_usd": 5.0, "daily_usd": 50.0 }
  }
}
```

### 2. Use it in a workflow

A step names the agent with `agent:`. Here a short workflow: the agent drafts, a person approves.

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: release-notes
  version: 1
  description: An agent drafts the release notes of a change, a person approves them.
  inputs:
    type: object
    required: [ticket]
    properties:
      ticket: { type: string }
actors:
  writer: { type: agent, role: release_notes, agent: release-notes }
  owner: { type: human, group: product-owners, sla_hours: 24 }
states:
  inbox: { display: To write, kind: wait }
  review: { display: To approve, kind: wait }
  published: { display: Published, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
  dropped: { display: Dropped, terminal: true, outcome: cancelled }
transitions:
  - id: t-draft
    from: inbox
    to: review
    by: writer
    outputs: [release_notes]
    gates: [outputs_present]
    on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }
  - id: t-approve
    from: review
    to: published
    by: owner
    on_reject: inbox
  - id: t-drop
    from: needs_human
    to: dropped
    by: owner
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
    on_timeout: needs_human
  needs_human:
    on_answer: resume
    on_abandon: dropped
```

The gate `outputs_present` checks that the agent really wrote `release_notes` before the work item
moves on; `on_fail` retries twice, then hands it to a person. Publish it:

```bash
tranibor workflow validate release-notes.yaml
tranibor workflow push acme:billing-api release-notes.yaml
```

`agent: release-notes` runs the project's pinned version of the agent, or else its latest; write
`agent: release-notes@1` to pin a version in the workflow itself. A project pins a version for all its
workflows in its **Agents** page.

**What you should see:** open a work item in this workflow, from the console's board or with the CLI:

```bash
tranibor items create acme:billing-api --workflow release-notes --title "Release 2.4" --field ticket=FIN-42
```

The run appears on the work item with its model, its cost and its journal, and the
work item stops at *To approve* with the draft attached.

### 3. Publish the next version

Every change is a new version; the running work items finish on theirs. Change the definition on the
agent's page and publish it with a message, or by API, giving the version you read so that a
concurrent change is not overwritten:

```shell
curl -s "$TRANIBOR_API_URL/api/v1/orgs/acme/agents/release-notes/versions/publish" \
  -H "Authorization: Bearer $TRANIBOR_TOKEN" -H 'Content-Type: application/json' -d '{
  "message": "Breaking changes first",
  "base_version": 1,
  "spec": {
    "instructions": "Write the release notes of {{ ticket.title }}. Breaking changes first. Follow the release-notes-style skill. Write them to release_notes.",
    "model": "profile:standard",
    "runtime": { "kind": "prompt" },
    "limits": { "max_turns": 20, "max_minutes": 10 },
    "budget": { "run_usd": 0.5, "daily_usd": 5.0 },
    "skills": [{ "slug": "release-notes-style" }]
  }
}'
```

A `409` with `code: stale_base` means someone published in between: read the latest version and try
again; `no_change` means the spec is the same. The agent's **History** shows each version, and an older
one can be restored as the next.

## Part 2: an agent written in Python, with the agent SDK

When the behaviour is a program rather than instructions, write it in Python with
`tranibor-agent-sdk`, the agent SDK published on GitHub with every release: your program, written with
any framework or none, runs under the same guarantees as any agent. The whole path, from installing
the SDK to using the agent in a workflow, is its own page:
[Write an agent in code (Python SDK)](code-agents.md).

## Voice and hosted agents

- A **voice agent** is a prompt agent that speaks: a realtime model, a voice, a greeting, the longest
  call. It runs in sessions, never as a workflow step. Console: **New agent**, *Or a voice agent*.
- A **hosted agent** is your own container serving Azure AI Foundry's hosted contract on port 8088
  (`responses` or `invocations`). Give an image reference (from a registry your operator allows; its
  digest is resolved and pinned at publication) or upload a zip the platform builds. The runner gives
  the container the run's model, its tools and the network on loopback addresses, never a credential.
  Console: **New agent**, *Or a hosted agent (image or zip)*. See the
  [hosted agents reference](../../hosted-agents.md).

## Share a personal agent

A personal agent is yours: others do not run it, and an organisation administrator reads it only for
audit, each read recorded. To share it, ask for its promotion from its page (**Promotion**,
*Promote to*): to the organisation, or to a project, with a message for whoever decides. The request
is for its latest version.

An organisation administrator decides a promotion to the organisation or to any project; a project's
owner decides one to their project. The request waits on the agent's page, and the agents registry
lists the ones that wait for you. Whoever decides reads the agent first, accepts (the agent moves) or
refuses with a reason the owner sees on the page. A new version published while the request waits makes
it stale: accepting it is refused, ask again. Until it is decided, you may withdraw it.

Both sides are told in person, on the channels their notices take (Slack, e-mail): a request to a project
tells the project's owners, or the organisation's administrators when the project has none; a request to
the organisation tells its administrators. Whoever asked is never told of their own request. Once it is
accepted or refused, its owner is told (`agent_promotion_asked`, `agent_promotion_accepted`,
`agent_promotion_refused`). Each notice is a fixed sentence and a link to the agent's **Promotion** card:
never the agent's description, your message or the refusal's reason, which are read on the page. A request
withdrawn, or decided by someone else, before its notice leaves is not told of; a withdrawal tells nobody.

Who read your personal agent is on its page, under **Who read it**: each read by someone else (an
administrator's audit, or whoever decides your promotion), with who, what and when. Your own reads are
not listed. Only you see this list; older reads stay in the organisation's audit log.

## What can go wrong

| Symptom | Why | Fix |
| --- | --- | --- |
| `422` when creating | a key the API does not know, a `backend` with a `prompt` runtime, a reserved slug (`new`) | read `errors`: each names the key |
| the workflow is saved, and its first run fails | the actor names an agent that does not exist, is a draft or is retired: the check warned about it (`actor.agent_unavailable`) without refusing | create or activate the agent, then replay the step |
| the workflow is refused on publication | the actor names a personal agent or another project's agent, or names both `agent:` and a `backend:` the agent does not allow | use an agent of the project or of the organisation; let the agent decide its backend |
| the step fails `max_turns` | the agent needed more calls than `limits.max_turns` | raise the limit in a new version, or narrow the task |
| the step fails `budget` | the run spent `budget.run_usd`, or the day's budget is spent | raise it in a new version, or wait for the next day |
| a tool call answers `404` | the agent's version does not grant the tool, or the tool is closed | grant it ([Tools](tools.md)) |
| the step stops with a host refused | the project's network does not allow a host the agent needs | allow it in the project ([Tools](tools.md#network)) |

## Go further

- [Agents at work, end to end](agents-at-work.md): model, effort, permissions, import and capability requests.
- [Tools and network](tools.md): what an agent may call and reach.
- [Package agents as a plugin](plugins.md), to install them in other organisations.
- [Workflow YAML reference](../reference/workflow-yaml.md): every key of a step.
