# 0133 — A plugin ships an assistant; an organisation installs it and publishes it to an audience

> **Amended by [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)** (2026-12-09): §2, the house assistant's turn is also offered the read operations of the MCP connectors an administrator opened to Ask, with no need declared.

> **Amended by [ADR 0236](0236-every-member-can-ask-a-house-assistant-installed-started.md)** (2026-11-30): §5 (an audience may be the reserved `@members`) and §7 (the core ships one bundled house assistant, still with no business vocabulary).

> **Enforced (S63-39, 2026-11-30)**: point 6 holds for every tool call of a discussion, not only connector
> calls: one booking path writes the `assistant_reads` line ([ADR 0235](0235-a-discussion-starts-somewhere-and-every-tool-it-calls-is-booked.md), point 4).

- **Status**: accepted, 2026-11-11 (product owner's review of the same day; proposed 2026-11-10)
- **Concerns**: `packages/contracts/schemas/plugin.schema.json` (`contents.assistants`), a new
  `assistant.schema.json`, `choregos_core.plugins` (`load_directory`, `_declared_refs`), the plugin
  installer (`services/plugin_installer.py`), new tables `assistant_installations` and
  `assistant_tool_bindings`, the permission matrix (`rbac.py`), the routes `/orgs/{org}/assistants/*` and
  `/me/assistants`; amends [ADR 0093](0093-an-agent-ships-as-a-plugin.md) (a new kind of plugin content);
  builds on [ADR 0033](0033-agent-registry-and-skill-library.md), [ADR 0061](0061-agent-ownership-scopes-and-forks.md),
  [ADR 0071](0071-an-agent-version-reaches-production-through-channels.md),
  [ADR 0080](0080-hosted-prompt-and-voice-agents.md), [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md)
  and [ADR 0107](0107-an-agent-acts-under-an-identity.md); plan `docs/plan/PLAN-2026-11-10-assistants.md`
  (stream S63)

## Context

The product owner asked on 2026-11-10 for a conversational assistant that prepares a meeting with a
colleague, reads several internal sources with the user's own identity, remembers what the user asked it
to remember about each colleague, and is reached from claude.ai and from an internal web application. The
same request, written as a design test, describes a personal investment assistant. Neither fits what the
platform has:

- **An agent is a workflow's actor.** A prompt agent can be called directly (`POST
  /orgs/{org}/agents/{slug}/responses`, ADR 0080 §10), but only by someone holding `item:control` in a
  project, inside that project, for one hour, with the read tools of its grant, no knowledge and no memory.
- **Who may talk to it is a project membership.** Making every manager a `developer` of a project to let
  them ask a question gives them that project's work items and decisions too.
- **What it needs is implicit.** An agent's version names MCP connectors by the organisation's connector
  slugs. Nothing says, before a conversation, that a required source is missing, under which identity a
  source must be read, or which memory the agent keeps.

## Decision

1. **An assistant is a plugin content, not a second agent registry.** `contents.assistants` lists files of
   `kind: Assistant` (`apiVersion: choregos/v1`), validated by `assistant.schema.json`. An assistant names an
   agent of the same plugin (`agent:`), whose runtime is `prompt` or `hosted`; the agent keeps its versions,
   channels and evals. The assistant adds what an agent does not have: a configuration schema, an audience,
   the tools it requires and the identity each is called under (ADR 0135), its memory spaces (ADR 0136), the
   knowledge it offers (ADR 0138), its background tasks (ADR 0137), its surfaces (ADR 0139) and a policy
   (budgets, conversation retention, data classification and erasure).
2. **A tool is a need, bound at install.** `tools: [{need, operations, access, identity, required,
   approval?, subject_resolver?, satisfied_by?}]`. The agent sees `<need>__<operation>`, never a
   connector's slug: changing the provider of a need changes neither the instructions nor the evals.
   The binding goes through the broker as today (operation policy, schema, injection guard, ledger line).
3. **Checked at validation, then at install.** `choregos plugin validate` refuses, with the JSON path of
   the field: an agent that is not in the plugin or whose runtime is not `prompt` or `hosted`; a `{{
   config.x }}` of the instructions missing from `config_schema`; a tool the agent calls that no need
   declares; a write need with `approval: none`; an `inline` approval under the `service` identity; a
   `user_subject` memory without a subject or without a resolver (unless the subject declares
   `resolver: none`); personal data without a conversation retention and an erasure mode; a delegated task
   that calls a write need; a name that is not English `snake_case`. At install, each required need is
   bound to a connector that serves its operations and supports its identity mode; otherwise the
   installation is `incomplete`, with one readiness item per gap, and no conversation opens on it.
4. **An installation is an organisation object.** `assistant_installations` (org, slug, plugin and version,
   assistant name, `config`, `owner_groups`, `audience_groups`, the agent channel it follows, `status`
   `incomplete | ready | suspended`, policy overrides) and `assistant_tool_bindings` (need, connector,
   operations, identity, approval, enabled). Both are under the organisation's forced RLS. Uninstalling the
   plugin suspends its installations; it does not delete what belongs to users (ADR 0134).
5. **Three permissions, granted by IdP groups, not by project roles.** `assistant:manage` for the owners'
   groups (configure, bind, edit the knowledge, choose the channel, set the audience and budgets),
   `assistant:use` for the audience's groups (converse, subscribe to tasks, manage one's own memory and
   accounts), `assistant:audit` for the owners and an organisation role `privacy_officer` (the reads
   journal, erasure and export by subject). Installing, uninstalling and changing the owners stay the
   organisation administrator's, through the plugin install of ADR 0093. The audience is re-read from the
   token's groups **at every turn**: leaving a group cuts the next turn, suspends the person's delegations
   and deletes nothing.
6. **Personal data is governed by code, not by a runbook.** An assistant that declares
   `audience.personal_data: true` must declare a conversation retention and an erasure mode. A daily
   purge deletes expired conversations with their events, task artifacts and expired memory facts. Every
   tool call of an assistant writes a line of `assistant_reads` (who, which installation, need and
   operation, the resolved subject, the delegation if any, when; never the content read). Erasure
   `by_user` removes what belongs to a person in an installation (conversations, memories, connected
   accounts, delegations, artifacts); erasure and export `by_subject` (by `assistant:audit`, journaled)
   remove a subject's memories across every user and redact or delete the conversations it was resolved
   in. The platform does not decide whether a use is high-risk under the AI Act and replaces neither a
   data protection impact assessment nor a works council's consultation: it gives them evidence (journal,
   retention, versions, evals).
7. **No business vocabulary in the core.** The core knows needs, operations, subjects as `{type, key}` and
   memory spaces; it never knows what a relationship, a coach or an instrument is. A fixture plugin that is
   not the first use (`investment-assistant`, on fakes) installs and converses with no code of its own in
   the core, and CI plays it (S63-19).

## Departures from the specification of 2026-11-10

- **Numbers.** The specification proposed ADRs 0126-0133; 0126-0132 were taken on `main` or by open pull
  requests on that day, so the eight records are 0133-0140, in the same order.
- **Task workflows and knowledge seeds are files the assistant names**, not new `contents` keys: the
  plugin schema has no `workflows` key, and a template already ships knowledge bases (ADR 0117). The
  loader adds every path an assistant names (`agent` aside) to the plugin's declared files, so they are
  packed, digested and checked like a template's files.

## Alternatives rejected

- **A shared project per assistant.** Every user becomes a `developer` of it; memory and budget mix; a
  person's tokens have no place.
- **A project per user, created explicitly.** N projects to configure and upgrade, noise in every project
  list, and still no place for a person's tokens and memory. ADR 0134 keeps the project machinery but makes
  the personal space implicit.
- **An assistant as a new kind of agent.** Two registries with versions, channels and evals to keep in step.

## Consequences

- A contract change (S63-01): `assistant.schema.json`, `contents.assistants`, `make contracts`.
- The install path grows a readiness check that the console and `GET
  /orgs/{org}/assistants/{slug}/readiness` show, with who may fix each item.
- What a source lets a person read is still decided by the source (ADR 0135): the installation decides who
  may talk to the assistant, never what it may read about someone.

## Amendment (2026-11-14, S63-28): the instructions are rendered for the conversation

Found on the pilot of a one-on-one assistant (issue #1737): point 3 checked `{{ config.<key> }}` at
validation, but nothing rendered it at conversation time; the template reached the model with its braces.
Hence:

- A conversation of an installation sends its agent's instructions **rendered**, in a sandbox, with two
  variables only: `config`, the installation's values over the `default` of each top-level property of
  `config_schema`; and `preferences`, the caller's profile memory of the assistant (the active documents of
  its `scope: user, kind: profile` spaces, merged in the manifest's order; ADR 0136 point 2). `preferences`
  is empty when there is none, and when the personal space's policy says `memory.enabled: false` (ADR 0136
  point 5).
- A conversation hands the agent no work item: the work item's context that a plugin's internal agent carries
  before its own instructions (`agent_catalogue/_context.md`) is left out, and a run's variables (`ticket`,
  `inputs`, ...) are empty there.
- No sample reaches a conversation: a key with no value renders empty, the publication samples are never used
  there, and `{{ config.items }}` reads the key `items`, never a method.
- Rendered when the conversation opens, and again when an idle conversation is resumed: a config (or a
  profile) changed meanwhile reaches the conversations already open at their next resume, journaled
  `conversation.instructions_rendered`. Between two turns of an open conversation the instructions stay as
  they were: the model is not handed a changing system message mid-exchange.
- Instructions that do not render refuse the conversation (409 `Assistant unavailable`): the template is
  never sent instead.
- `preferences` is a variable of a published version's check (`SAMPLE_VARIABLES`): any key reads as a
  sample, as `config` does. `choregos plugin validate` does not check a `preferences.<key>` against the
  profile's schema.

## Amendment (2026-11-16, S63-30): a task run renders the same values

A task of the installation (its workflow's agent step, run by the orchestrator) rendered the agent's
instructions with the run's variables only, so `config` and `preferences` were the publication samples:
its model read `<hr_contact>` (#1784). The stage now asks for the work item's values
(`services.task_instruction_values`: the installation's config over the schema's defaults, the profile
memory of the personal space's owner, empty under `memory.enabled: false`) and renders with them and the
run's variables (`choregos_core.instructions.render_task_instructions`). A key with no value renders empty;
a run variable that does not exist is still an error. Any other work item renders as before.

## Amendment (2026-12-04, S63-89): readiness sees what leaves a bound need without tools

A binding the connector fits can still offer no tool in a conversation. On a real deployment an installation
read `ready` while its needs offered nothing (#2671): the bound connectors were `selected_projects` and not
turned on for the person's personal space, where a conversation runs (ADR 0134), and a rediscovery had left
the required operations `forbidden`. Readiness now reads both (`services/assistant_reach.py`):

- **A closed required operation is a readiness item** (`need_closed`, fixed by the organisation
  administrator): the organisation keeps a `required` operation of a bound need `forbidden`, or under
  `approval` for a `read` need. The broker drops both from a conversation's read tools, for every person
  alike, so the installation is `incomplete`. On an optional need it is a warning.
- **Reach is a warning, never an item** (`need_unreachable`, in `AssistantReadiness.warnings`). The warning
  names the audience members whose personal space a `selected_projects` connector is not turned on for, and
  counts those who have no space yet. Readiness belongs to the organisation, and `incomplete` refuses every
  new conversation: one person's missing connector must not lock the whole audience out, and a person who
  never conversed has no space to turn it on for yet. Warnings never change `status`.
- Not decided here (follow-up): whether a binding should make its connector reachable from the installation's
  conversations whatever the connector's availability (option 1 of #2671). The broker's reach rule (ADR 0074)
  is unchanged.

## Amendment (2026-12-04, S63-89, second part): an administrator's binding reaches its connector from the installation's discussions and tasks

This settles the follow-up the amendment above left open (option 1 of #2671). A connector of
`availability: selected_projects` (ADR 0074) reaches only the projects an administrator turned it on for,
and nobody turns it on for a personal space ahead of time (a person who never signed in has none). A
discussion runs in the person's personal space, and so does a step of one of the installation's tasks (the
subscriber's space, `assistant_tasks`); both resolve a need's tools the same way
(`conversation_needs._reached_needs`, then the broker), so the broker dropped every bound need on such a
connector from both: the agent was offered none of its tools and said so. Where a task did use them (#2671),
the connector had been turned on for the subscriber's space by hand. The binding is the gesture that gives a
connector to an installation: a need an administrator binds while its connector is `selected_projects` now
reaches the connector from the installation's discussions and task steps whatever the projects it is turned
on for. Nothing else is lifted: the organisation's operation policy, the personal space's narrowing, the
operation's groups and the binding's identity mode still apply, and the connector stays out of reach of every
other project and run (a run or an agent that names the connector itself, not the need).

- **Only an administrator's binding lifts `selected_projects`, and the binding records it**: making a
  restricted connector available beyond its projects is SET_AVAILABILITY (ADR 0074), an administrator's
  right. A new lift takes the same right: an owner group's member binding an enabled need to a
  `selected_projects` connector it is not bound to yet is refused 403. The administrator's binding to a
  restricted connector sets `assistant_tool_bindings.lifts_availability`. Saving the same connector again
  keeps what is stored, so the owners still raise an approval and switch an optional need off and on, and
  the lift (or its absence) stays. Only a lifting binding lifts the restriction. A binding made while the
  connector was open to every project, by an owner or by the administrator, lifts nothing: when the
  administrator restricts the connector later, the restriction holds against it as against any project, the
  need's discussions and tasks reach the connector only from the spaces it is turned on for, and the
  installation's readiness carries a `need_unreachable` warning naming the audience members left out
  (`assistant_reach.unlifted_item`, `rebind: true`) until the administrator binds the need again, which
  records the lift; the installation page puts that gesture beside the warning ("Give `X` to the
  assistant", the same connector, approval and switch sent again). Rows that existed before the column are
  `false`, whenever their connector was restricted: after the release that adds it, an administrator gives
  each restricted connector to the installations that need it again. Neither the connector's page nor the
  binding's view lists which bindings lift a restriction; the installation's readiness names those that do
  not. Since a lift reaches the installation's audience, who that audience is decides who reaches the
  connector: while an enabled lifting binding to a still `selected_projects` connector stands, a change of
  the installation's `audience_groups` is the administrator's too (SET_AVAILABILITY), and an owner group's
  member who changes it is refused 403; a stored lift counts while its need is switched off or its
  connector reopened for a while, since either comes back with it; the owners keep every other setting,
  and saving the same audience (in any order) is not a change.
- **Reach is no longer a reason for a lifting binding's reads and inline writes**. It stays one for a write approved in the
  console under the connector's own identity (`approval: console`, `identity: service`): the discussion
  proposes it as a governed action of the person's space (ADR 0035), judged against that space when proposed
  (`actions.action_policy`) and when run (`effects._decided`), where the binding is not known. Lifting it for
  the proposal only made the model's call a 422 that failed the whole turn, so such a write is offered only
  where the connector is turned on for the person's space, and `need_unreachable` (a warning) names the
  audience members whose space lacks it and counts those who have none yet.
- **A closed operation also covers groups**: an operation restricted to `groups` is closed to a discussion,
  since a personal space carries none; the connector type's own approval floor counts as `approval`.
- **Two more warnings** beside the optional need's closed operations: `web_not_offered`, the web the agent
  names when the organisation's governed search does not serve a personal space with no policy of its own,
  and `knowledge_not_offered`, a house assistant whose manifest does not declare
  `knowledge: [{reach: person}]` (the reconcile never upgrades an installed plugin, so the warning names the
  version to take).
- A discussion is a conversation, and a conversation needs a `prompt` agent (`open_session`): a discussion of
  an assistant that wraps a hosted agent is refused, so the prompt loop is the one discussion path a bound
  need must reach.

