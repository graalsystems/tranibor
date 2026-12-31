# Writing a plugin

A plugin packages agents and what they need, in one format the platform understands
([ADR 0093](adr/0093-an-agent-ships-as-a-plugin.md)). This page covers writing one and checking it
locally with the CLI, how a deployment declares the sources it fetches plugins from and how it trusts
them, what installing one into an organisation does, and the plugins a deployment installs by default.

"Plugin" here means this package. A Python wheel loaded through the `tranibor.plugins` entry point is an
**extension**. A plugin is the one unit a trade ships: when its trade needs code inside the platform (a
connector type, gates, effects), that code is the plugin's extension, under the plugin's name and
version; the enterprise edition is an extension that is no plugin. The public page
[Plugins, extensions and editions](site/build/plugins-and-trades.md) sets the words out, with one example
per trade ([ADR 0181](adr/0181-the-contracts-speak-no-trade.md), decision of 2026-11-19).

## The layout

```
hello/
├── plugin.yaml                      # the manifest (plugin.schema.json)
├── agents/greeter.yaml              # a catalogue entry: `catalogue:` + `agent:`
├── skills/greeting/SKILL.md         # a skill directory
├── templates/hello-flow/manifest.yaml   # a template, with its files
├── evals/greeter.yaml               # an eval suite naming one of the plugin's agents
├── evals/matrix/greeting.yaml       # a matrix case of the core's eval matrix (`matrix_cases`, #1372)
├── procedures/connector.mcp.hello.md    # a procedure (ADR 0067 front matter)
└── servers/hello.yaml               # an MCP server the platform runs (plugin-server.schema.json)
```

A complete example lives in `tests/fixtures/plugins/hello/`; `tests/fixtures/plugins/servicenow/` ships
matrix cases and a server with a `fake`.

**A plugin is what its manifest declares**: `plugin.yaml`, a `README.md` and a `LICENSE` at its root when
present, and exactly the paths `contents` names — each file, every file under a skill or template
directory, every file a procedure pattern matches, and what an assistant names (its knowledge seeds, task
workflows and eval suites, [Assistants](#assistants)). Anything else in the directory (a server's source, its
`.venv`, build output) is not read, not validated, not digested and not packed, so a server's code can
live beside its plugin without shipping in it.

```yaml
apiVersion: tranibor/v1
kind: Plugin
metadata:
  name: hello                 # [a-z0-9-], unique within a source
  version: 1.0.0              # semver; a published version is immutable
  publisher: GRAAL.SYSTEMS SAS
  license: Apache-2.0
  description: A test plugin that ships one of everything a plugin may ship.
  homepage: https://github.com/graalsystems/tranibor
  core: ">=0.20.0"            # the core versions it was validated against
requires:
  plugins: []                 # [{name, version: "^1"}]
  connectors: {}              # project connectors, as in a template
contents:
  agents: [agents/greeter.yaml]
  skills: [skills/greeting]
  templates: [templates/hello-flow]
  evals: [evals/greeter.yaml]
  procedures: ["procedures/*.md"]   # the only list that may use *
  servers: [servers/hello.yaml]
  # profiles: [profiles/notes.yaml]             # profiles a plugin declares, servers implement (ADR 0224)
  # matrix_cases: [evals/matrix/greeting.yaml]   # agent cases of the core's eval matrix (#1372)
  # assistants: [assistants/helper.yaml]        # assistants wrapping an agent of the plugin (ADR 0133)
  # apps: [apps/desk.yaml]                      # screens for people outside the console (ADR 0391)
```

## What is checked

`tranibor plugin validate` reports every problem it finds, each with its file:

- **Paths stay inside the plugin.** A path cannot be absolute or hold a `.` or `..` segment, and no
  declared path, nor anything under a declared directory, may be or pass through a symbolic link, even
  one pointing inside the plugin. These are the template rules, shared in `tranibor_core.paths`. A link
  elsewhere in the directory is ignored with the rest of what is not declared.
- **The manifest** matches `plugin.schema.json`. A kind other than `Plugin`, a version that is not
  semver, or an unknown key is refused.
- **Agents** have the shape of a built-in catalogue entry (ADR 0040): `catalogue.version`, `role` and
  `summary`; `agent.slug`, `display_name` and `spec`. The full `AgentCreate` validation runs when the
  plugin is installed.
- **Skills** are directories that hold a `SKILL.md`.
- **Templates** have a `manifest.yaml` that matches `template.schema.json`. A template whose project
  tracker is a server of the plugin says `requires.connectors.tracker: plugin:<plugin>/<server>`; the
  server must be one of the same plugin and declare `implements: [tracker]` (see
  [The tracker profile](#the-tracker-profile)). It may instead give a list of trackers, in order of
  preference, such as `[plugin:servicenow/servicenow, servicenow]` (ADR 0233); every `plugin:` choice of
  the list is checked the same way.
  A template may ship the knowledge bases its agents read (`defaults.knowledge`, see
  [Knowledge bases](#knowledge-bases)); a source that reads a template input must name an input the
  template declares.
- **Evals** match `plugin-evals.schema.json` and name an agent of the plugin (see [Evals](#evals)).
- **Matrix cases** (`contents.matrix_cases`) are agent cases of the core's eval matrix, in the format
  of the core's own (see [Matrix cases](#matrix-cases)): a mapping with a `task`, an `agent` of the
  plugin (or the case's own `agent_spec`), `tools_cells` among `mcp` and `scripts`, and every connector
  `plugin:<plugin>/<server>` naming this plugin and one of its servers, under that server's name; no two
  cases of one file name.
- **Procedures** go through the same parser as the core's (ADR 0067): front matter, fixed sections,
  links listed in `vendor_docs`, no secret-shaped string. A procedure gives the address of its server's
  webhook with `{{plugin_webhook_url:<plugin>/<server>}}`, filled with
  `<api>/api/v1/webhooks/plugins/<org>/<plugin>/<server>`; it may name only a server of its own plugin that
  declares a `webhook`. **A server's procedure applies to `connector: mcp/<plugin>`** (a plugin with one
  server) **or `mcp/<server>`**: the server's connector is an `mcp/mcp` connector, and the console's
  setup panel on it asks `connector:mcp/<plugin>`, then `connector:mcp/<server>`, then the generic
  `connector:mcp/mcp`, the first that has a procedure winning (ADR 0215). An installed plugin's page
  (Library → Plugins, then its row) opens each procedure it brought, by its id. The documentation site publishes one page per
  procedure of the plugins' repository, under **Connector setup**, rebuilt daily from its `main`
  (`tools/procedures/export_docs.py --site … --plugins …`).
- **Servers** match `plugin-server.schema.json`:
  - the image is pinned by `@sha256:`;
  - every operation states its `access` (`read` or `write`);
  - a read has no `compensation`, and a compensation names an operation of the same server;
  - `paths` (`mcp`, `health`; defaults `/mcp` and `/healthz`) name where the server answers;
  - `platform_arguments` (`action_key`, `work_item_key`) are arguments the platform fills, never the
    agent;
  - an operation's `timeout_s` (an integer from 1 to 300, 30 when left out) is how long the platform waits
    for one of its calls before it cuts it (#2501): declare it on a tool that is slow on purpose, such as a
    verification that measures again. Only that operation's calls wait longer; listing the tools and every
    other operation keep 30 s, and the console shows the value beside the operation. A tool script's call
    is still bounded by its bridge (60 s);
  - operation names are unique;
  - an egress `from_fields` or `mail_fields` entry is a field of `config_schema`;
  - each of the three operations of `messages` is a declared operation with `access: read`;
  - a server that `implements: [tracker]` declares every tool of the
    [tracker profile](#the-tracker-profile), each with the profile's access;
  - a server's `fake` ([On its fake](#on-its-fake-for-the-eval-matrix)) switches it with variables
    that are neither `TRANIBOR_*` nor any its configuration reaches.

  An operation's `human_approval` is a floor: an organisation may raise it, never lower it. A tool the
  server serves but does not list is refused.

Validation also **warns**, without refusing: an agent that reads a knowledge base (`spec.knowledge`) that
no template of the plugin ships runs only in an organisation that already has that base and serves it to
the project — its runs stop otherwise. `tranibor plugin validate` prints each warning after the digest
(`! agent `x` reads the knowledge base `y`, which no template of this plugin ships …`).

### Knowledge bases

An agent names the bases it reads by slug, and its run stops when a base does not exist or is not served
to its project. A plugin ships the base with the template that brings the agent
([ADR 0117](adr/0117-a-template-ships-the-knowledge-bases-its-agents-read.md)), in the shape of a
`kind: KnowledgeBase` manifest less what the project decides (scope, uploads, eval set):

```yaml
# templates/hello-flow/manifest.yaml
defaults:
  workflow: template:default-simple@1
  knowledge:
    - slug: greeting-docs              # what the agents name in spec.knowledge
      name: Greeting documentation
      serving_mode: files              # or index
      sources:
        - name: Repository docs
          kind: git                    # git only
          config:
            url_from_input: repo       # or url: https://github.com/acme/handbook
            ref: main
            paths: ["docs/**/*.md"]
          interval_minutes: 60         # or refresh_mode: cron, refresh_cron, refresh_timezone
inputs:
  - { name: repo, type: github-repo }
```

A project born of the template gets each base owned by it and served to it, its sources attached and
synced at once. A `github-repo` input left empty is the project's repository, read through the
deployment's GitHub App with a read-only token; another private repository names an organisation
`documents/git` connector (`connector:`). A base of that slug the organisation already has is reused when it
is served to the project and never rewritten; otherwise the project is born without it and the audit log
says why (`template.knowledge.skip`). [Knowledge bases from a template](usage.md#knowledge-bases-from-a-template)
has the full rules.

**A base each project has its own of** (ADR 0393): one customer's price list is not another's.

```yaml
# templates/field-desk/manifest.yaml
defaults:
  knowledge:
    - slug: price-list
      name: Price list
      per_project: true                # no `sources`: the partner adds the customer's documents
```

```yaml
# agents/quote-writer.yaml
agent:
  spec:
    knowledge: [{ slug: "{project}-price-list" }]
```

Each project born of the template gets the base `<project>-price-list`, owned by it and served to it alone. In a
run, `{project}-…` is the run's own project, and only a base that project owns answers to it: an agent that
names another project's base by its full slug is refused. A project that already holds a base of that slug
that is not its own alone is born without it (`template.knowledge.skip` in the audit log). A knowledge base's
slug holds 63 characters: a longer `<project>-<slug>` is cut and ends with a digest, which the run resolves the
same way. The base goes when the app's customer is removed, and is in the customer's export.

### What a step reads of a project's settings

A project's settings are the values of the inputs its template declares; an app's `settings` are those of
each of its customers. They are read when a step runs, so a change reaches the next step.

| Where | How |
|:--|:--|
| an agent's step | a section `## Settings of this project` of its prompt: JSON, fenced as data |
| a script (`job`) step | `.tranibor/settings.json`, absent when nothing is set |
| a transition's `action`, in `title`, `justification` and `params` | `{{ settings.trade_name }}`; an optional one `{{ settings.sign_off \| default('') }}` |

```yaml
# templates/field-desk/manifest.yaml: only what is declared here is given to a step
inputs:
  - { name: trade_name, type: string, required: true }
  - { name: sign_off, type: string }
```

```yaml
# a workflow: an effect reads `params`, never `settings`
action:
  params: { to: "{{ fields.email }}", text: "{{ fields.message }}", from: "{{ settings.trade_name }}" }
```

A setting is typed by a partner or a customer: a script must read it as data, never run it. **It is not a
place for a secret**: an input of type `secret-ref` is never given to a step, and an app whose `settings` mark
a value `format: password`, `writeOnly` or `x-secret` is refused. Ask for it as a connector's secret, with a
`needs.connectors` entry. A project whose template declares no input is given nothing new.

### Evals

An eval file (`plugin-evals.schema.json`) has the shape of the catalogue's cases (the core's own until
S43-09, now the `evals/` of the built-in plugins), plus the API's `AgentEvalCase` list:

```yaml
agent: greeter                     # an agent of this plugin
description: The greeting names the author.
must_contain: [greet the author]   # level 1: in the rendered instructions, case-insensitive
must_not_contain: [without approval]
min_score: 1.0                     # optional, the share of must_contain to find
cases:                             # optional, AgentEvalCase
  - name: names-the-author
    input: {title: Say hello, body: Greet Ada.}
    must_contain: [Greet the author]   # case-sensitive, on the instructions rendered on `input`
  - name: names-the-reporter
    input:
      title: Say hello
      fields:                      # optional, rendered as `ticket.fields` (S51-10)
        tracker: {kind: jira, key: FON-270, reporter: {display_name: Ada Lovelace}}
    must_contain: [Ada Lovelace]   # when the instructions say {{ ticket.fields.tracker.reporter.display_name }}
  - name: live-greeting
    live: true                     # a capped trial on a real model (S40-02d)
    expect_status: done
    max_cost_usd: 0.25
    must_contain: [Hello]
```

An unknown key is refused, and a suite holds `must_contain`, `cases` or both. A case's `input` is the
API's `AgentSampleInput`: `title`, `body` and `fields`, the work item's fields the instructions see as
`ticket.fields` (`{}` when absent), at most 64 KiB of JSON. `fields.tracker` plays a ticket filed from a
tracker (ADR 0118); a plugin's case may set it, a caller's work item may not. The installer plays level 1
and every case that is not `live`; a failure refuses the plugin. A `live` case is validated, not run at
install.

### Matrix cases

A matrix case is an agent case of the core's eval matrix (S57-09; [the eval matrix
runbook](runbooks/live-eval-matrix.md#a-plugins-cases-1372)), in the same format as the core's own
(`tranibor_playbooks/evals/agent_cases/*.yaml`): its agent, its task, its doors (`tools_cells`), its
connectors, its evidence, its scripted script and answers, its assertions. The matrix names it
`plugin:<plugin>/<file stem>` (`plugin:servicenow/itsm-triage-similar-incidents`). A connector may be
one of the plugin's servers:

```yaml
connectors:
  servicenow: { kind: "plugin:servicenow/servicenow", scene: default }   # named after the server
```

The installer keeps matrix cases and never plays them: the matrix does, in a scripted cell against the
server's fake (in the core's CI, a fake registered for the server) and in a live cell against the
server's eval instance.

A case judges the task, not the door (S57-11b, [What a case checks of its
run](runbooks/live-eval-matrix.md#what-a-case-checks-of-its-run)): its facts are the answer's, its
guarantees the run's (actions proposed and executed, tools never called, security events). What a door
costs — `calls_by_origin`, `max_model_requests` — is a measure, written under `measures`; a case that
still writes it under `assertions` has it read as a measure, never as a pass criterion.

### Assistants

An assistant ([ADR 0133](adr/0133-a-plugin-ships-an-assistant-an-organisation-installs-it-for-an-audience.md))
is a file of `kind: Assistant` listed under `contents.assistants` and validated by `assistant.schema.json`.
It wraps one of the plugin's agents and declares what the agent needs to converse with a person: the
configuration the installer sets, the audience, the tools it needs and the identity each is called under,
its memory spaces, the knowledge it offers, its background tasks, its surfaces and its policy.

In a conversation, the agent's `mcp_servers` name needs: it sees `<need>__<operation>` for the read tools of
the connector the installation bound to each enabled need, never the connector's name. The core carries no
business vocabulary: `test_assistant_genericity.py` runs the fixture below end to end on fakes and
`test_core_names_no_business_vocabulary.py` fails when an identifier of the core names its domain.

```yaml
# assistants/investment-assistant.yaml (tests/fixtures/plugins/investment-assistant)
apiVersion: tranibor/v1
kind: Assistant
metadata: { name: investment-assistant, display_name: Investment assistant, description: "…" }
agent: investment-analyst            # an agent of this plugin, runtime prompt or hosted
config_schema: { type: object, required: [house_name], properties: { house_name: { type: string } } }
audience: { personal_data: true }
tools:
  - { need: market_data, operations: [get_quote], access: read, identity: service, subject_resolver: true }
  - { need: orders, operations: [place_order], access: write, identity: user_consent, approval: console }
memory:
  - { name: instrument_notes, scope: user_subject, subject: { type: instrument, key: isin, resolver: none },
      kind: facts, writes: agent_proposes }
knowledge:
  - { name: investment_policy, seed: knowledge/investment-policy }
  - { name: house_research, bind: { description: "The house's research notes.", required: true } }
tasks:
  - { name: morning_brief, workflow: workflows/morning-brief.yaml, delegation: read_only,
      needs: [market_data], triggers: [{ kind: schedule, cron: "30 7 * * 1-5", user_timezone: true }] }
policy:
  conversation: { retention_days: 30 }
  data: { classification: sensitive, erasure: [by_user] }
```

`tranibor plugin validate` refuses, naming the file and the JSON path of the field:

1. an `agent` that is not an agent of the plugin, or whose runtime is not `prompt` or `hosted`;
2. a `{{ config.<key> }}` of the agent's instructions that `config_schema` does not declare;
3. a connector of the agent's `mcp_servers` that no need declares, or a tool that is not an operation of
   its need (patterns included: an assistant's tools are a closed list; the agent calls them
   `<need>__<operation>`);
4. a write need without `approval`, or with `approval: none`; an `inline` approval under the `service`
   identity;
5. a `user_subject` memory without `subject`, or without a resolver (`resolver: none` for a public subject,
   a need marked `subject_resolver: true` otherwise);
6. `audience.personal_data: true` without `policy.conversation.retention_days` and an `erasure` mode;
7. a task that calls a write need, or that reads with the person's identity while it runs without them (a
   schedule, a poll, an event) and has no `delegation: read_only`; a delegated task lists the needs it reads
   (`needs`), which the person sees when they agree;
8. a name (`need`, operations, `memory`, `knowledge`, `tasks`, prompts) that is not English `snake_case`
   (a double underscore separates a need from its operation and is refused in a name).

The agent's instructions are a template: a conversation sends them rendered with `config` (the installation's
values over `config_schema`'s defaults) and `preferences` (the person's `scope: user, kind: profile` memory of
the assistant, empty when there is none or under `memory.enabled: false`). A key with no value renders empty,
so a template reads `{% if preferences.brief_length %}...{% endif %}` or `{{ preferences.brief_length or
"standard" }}`. A version is checked with samples for both; `preferences.<key>` is not checked against the
profile's schema ([ADR 0133](adr/0133-a-plugin-ships-an-assistant-an-organisation-installs-it-for-an-audience.md),
amendment of S63-28). A task run of the installation renders the same `config`, and the `preferences` of the
subscriber whose personal space it runs in, with the run's own variables (`ticket`, `inputs`, ...): its model
never reads a sample either (S63-30, #1784).

A `knowledge` item is exactly one of a seed (`seed`, with `serving_mode` and `upstream`) or a binding need
(`bind: {description, required}`, [ADR 0159](adr/0159-an-assistant-may-read-the-organisation-s-knowledge-bases-by-reference.md)):
the schema refuses both, neither, and a binding need with `serving_mode` or `upstream`. A binding need names no
file.

Names are unique within their list, a prompt's `{argument}` placeholders are its arguments, and every file
the assistant names ships with the plugin: each knowledge seed (a directory holding a `knowledge.yaml` in
the `kind: KnowledgeBase` shape, and its `corpus/`), each task workflow and each eval suite is a declared
file, packed and digested like a template's. Conversing with an assistant comes with the other stories of
stream S63 ([the plan](plan/PLAN-2026-11-10-assistants.md)).

#### Tasks

A task of an assistant ([ADR 0137](adr/0137-a-standing-read-only-delegation.md) points 1, 2 and 5, S63-13) is a
workflow of the plugin run in the SUBSCRIBER's personal space: one work item per run (`tracker: internal`, the
subscriber as initiator, `documents.task` naming the task and the installation), the workflow published in the
space from the plugin's file when it is not there at that text. The initiator follows the trigger
([ADR 0273](adr/0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md) §12): a click is
`person:<email>`; a schedule, a poll or an event is `subscriber:<email>`, which reads a restricted knowledge
base on the person's behalf only while the task's standing delegation holds. A person in the audience subscribes
with `PUT /me/assistants/{org}/{slug}/tasks/{task}` (`kind` one of the task's triggers, `timezone` an IANA name,
`cron` only for a schedule declared `user_timezone`), reads it with `GET`, leaves with `DELETE`, and starts it
now with `POST …/run`. Nothing changes in the Temporal workflows: the scheduler is a job of the API
(`assistant_tasks.task_loop`, each minute) that opens ordinary work items.

- **`schedule`**: the cron is read in the subscriber's time zone (07:30 in Paris and in Bogota are two windows).
  The window, the last fire minute within an hour of the clock, is claimed by one conditional update and keys
  the work item, so a window runs once. A new subscription never runs a window that passed before it.
- **`poll`**: on its window the declared read operation is called through the broker under the connector's own
  identity; `when` is a map of JSON pointers (`*` for every item of an array) to a condition (`not_empty`,
  `abs_gte`, `gte`, `lte`, `eq`). When `idempotency` runs through a `*` (`/events/*/id`) each item is an object,
  `when` is tested on each, and one run starts per object not seen before; the keys seen are kept on the
  subscription and in the work item's key.
- **`on_demand`**: the caller's click, one work item each, no delegation (the session's identity). A
  conversation of the installation is offered the same through ONE tool, `run_task(task)`, whose `task` is one of
  the manifest's on-demand tasks (`conversation_tasks`): it starts the task as the conversation's owner, with
  no delegation, under the click's budget and readiness checks, and tells the agent the work item's key (proved
  through a full model turn).
- **`trigger`** (S63-21): an event of [ADR 0113](adr/0113-a-workflow-starts-from-a-trigger.md) starts the task
  in the personal space of the person it names. The task declares
  `{ kind: trigger, subscriber: /attendee/email, idempotency: /event/id }`: `subscriber` is the JSON pointer, in
  the event's payload, of the subscriber's EMAIL; `idempotency` (optional) the pointer of the event's identifier.
  A system posts the event to `POST /webhooks/assistants/{org}/{slug}/tasks/{task}/events` with
  `X-Tranibor-Signature: sha256=<HMAC-SHA256 of the body>`; the key and the URL are shown to whoever manages the
  installation by `POST /orgs/{org}/assistants/{slug}/tasks/{task}/event-key` (derived from the installation's
  webhook key and the task: rotating the webhook key changes it, another task's key opens nothing). The person
  subscribes with `PUT …/tasks/{task}` `{ "kind": "trigger" }` (no cron). Routing never guesses: the pointer must
  designate exactly one text; it is matched, case-insensitively, against the people with an ENABLED `trigger`
  subscription to this task. No pointer, a value that is not text, several people (a `*`), nobody subscribed or two
  accounts that match are refused (422) and journaled; so is an event the subscriber's gate refuses (409: the
  audience, the standing delegation of a `read_only` task, the budget: the very rules of a schedule and a
  poll, the reason in `last_refusal`). The event id is the payload's value at `idempotency`, else the
  `Idempotency-Key` header, else the body's digest, and keys the work item: a replay answers `duplicate` and starts
  nothing, even on another replica; a refused event keeps no dedup, so the corrected one goes through. The journal
  (`task_events`, `GET /orgs/{org}/assistants/{slug}/task-events` for the manager) records the decision, the event
  id and the work item, never the payload or the address. The scheduler never runs this kind.
- **Delegation**: a task with `delegation: read_only` can be subscribed, but its scheduled and polled runs are
  refused, the reason in `last_refusal`, unless the subscriber's standing delegation holds
  ([security](security.md#the-standing-delegation-adr-0137-points-3-4)). The steps of the run's workflow read
  under it too: a step's read of a connector the installation binds to a need is made as the person the need's
  identity says and judged again at each call, a write of such a step is refused (`write_under_delegation`).
  The console's task card shows what the delegation covers and until when, agrees to the exact list the API
  shows, and revokes. A run is also refused when the subscriber leaves the audience or when the subscriber's
  month, then the installation's, is spent.
- **Spend**: the ledger lines of a task run (model and tool) name the installation and the subscriber
  (`costs.task_attribution`), so the month caps above read them like a conversation's.
- **Reads journal**: every read of a task run's steps is a line with the work item's key (and the delegation's id
  under one), never the content.
- **Delivery**: the run's artifacts are listed by `GET /me/inbox` (always). The other channels are sent once the
  run's work item ended in a terminal state whose `outcome` is `success`: a run its workflow ends `cancelled` or
  `failed` sends nothing, and its outputs read `not_delivered: <outcome>` in the work item (#1739). A task that
  names `deliver_outputs` (outputs its workflow declares, checked when the plugin loads) delivers those only, to the
  inbox as to every channel: an output a transition routes on (`outcome`, `sources_read`) stays the run's own;
  absent, every output is delivered. `email` and `teams` go through a
  notifier, `webhook` is an HMAC-signed POST (`X-Tranibor-Signature: t=…,v1=…`, as the A2A push notifications)
  to the installation's `policy_overrides.delivery.webhook.url`; each is sent once per artifact revision and a
  channel nobody configured is recorded as `not_configured` in the work item. An `email` or `teams` message
  carries the artifact's text (its first 4,000 characters), except for an assistant that declares
  `audience.personal_data: true`: its message says which output of which task is ready, and when, and links to
  the person's inbox, and the artifact never leaves the platform (#1738). `email` goes through whichever
  notifier `policy_overrides.delivery.email` (`{type, config}`) names. `teams` (S63-25) posts an Adaptive Card to a
  Microsoft Teams incoming webhook or Workflows URL: the manager seals the URL with
  `PUT /orgs/{org}/assistants/{slug}/delivery/teams` `{ "webhook_url": … }` (`assistant:manage`; `https` without
  credentials, else 422), which stores it in the organisation's secret store as
  `assistant/<slug>/delivery/teams` and points `delivery.teams` at it (`{type: teams, secret_refs}`); `GET` says
  whether it is configured and `DELETE` forgets it. The URL is the credential: it is never returned, never in the
  audit log, a log line or an error, and the call is made under the organisation's egress allowlist, so an
  administrator opens the URL's host in `/admin/egress` first (until then the card is not sent and the ledger says
  `egress refused`, retried at the next pass). The card carries the task, the artifact and the work item; the same
  channel receives the owners' notice of a plugin upgrade that left knowledge proposals (one card for the
  installation, besides the e-mail to each owner). Under `TRANIBOR_FAKES=1` the notifier posts its real card to
  `FakeTeamsWebhook`. The webhook's signing key is shown ONCE to whoever manages the installation:
  `POST /orgs/{org}/assistants/{slug}/webhook-secret` (`assistant:manage`) returns it, a second call is 409
  unless `{"rotate": true}` makes a new generation (the console's installation page has the two buttons); each
  showing is audited, never the key.

#### Knowledge in a conversation

A conversation of an installation is offered `knowledge_search(base, query, top_k)` and
`knowledge_get(base, document_id)` next to its need tools (S63-05,
[ADR 0138](adr/0138-the-knowledge-an-assistant-offers.md) point 4), served in the
conversation's tool loop. The bases offered are those with `knowledge_bases.installation_id` set to the
installation (the copy of a seed made at install, S63-06), whatever the person's groups:
giving the assistant is the control, which is the whole decision about a `restricted` base or one scoped to
groups (no grant is read at conversation time: the owners' grants decide who edits a base, not whom the
assistant answers). An `index` base is searched; a `files` base is read with `knowledge_list(base?)` (id,
title, path, version of each ready document) and `knowledge_get`. A base outside the installation is neither offered nor reachable by
name, even when the person reads it through the knowledge routes, and a `knowledge_get` of another base's
document is refused. Each passage is framed as data with its document id, title, path and version
(`source_version`, else the content digest), and the agent's instructions tell it to cite
`[document, version]`. `knowledge_get` takes an optional `section`, by its number in the document's
outline (`2.3`) or the heading path a search printed (`Encryption > In transit`), and reads that
section only; a document or a section longer than the 20 000 characters returned ends with its outline,
so the agent reads the rest section by section
([ADR 0051](adr/0051-knowledge-bases.md), decision 30).

The bases bound to the installation's knowledge needs are offered too (below), with one difference: each is
offered at a turn only when the person of the conversation may read it at that moment.

#### Knowledge bound by reference

A knowledge need (`knowledge: [{name, bind: {description, required}}]`, S66-12,
[ADR 0159](adr/0159-an-assistant-may-read-the-organisation-s-knowledge-bases-by-reference.md)) is bound to
existing knowledge bases of the organisation, by reference: one `assistant_knowledge_bindings` row per base,
nothing copied, and the base keeps its owners, grants, reach, sources and serving mode.

A third form, `knowledge: [{reach: person}]` (S63-71, additive, ADR 0168), names no base: at each turn the
assistant is offered every base the person asking may read, minus those an administrator hid from Ask
(`hidden_from_ask`) and discussion files, ranked by the project in focus, searching at most 8 per call and
naming the ones it left out. Permissions are per base, not per document.

- **Binding.** At install, `knowledge_bindings: {name: [base slug, ...]}` in the body of
  `POST /orgs/{org}/assistants`; later, `PUT /orgs/{org}/assistants/{slug}/knowledge-bindings/{name}` with
  `{"bases": [...]}`, the whole list (empty unbinds; 20 at most; idempotent), by an organisation administrator
  or a member of the owner groups. Every base added must be `active` and readable by the caller (ADR 0081);
  a base the caller may not read and one that does not exist get the same 422 (`` `x` is not a knowledge base of
  <org> you may read ``), and nothing changes. Keeping a base another owner bound, or removing one, needs no
  right on it. Audited as `assistant.knowledge.bind` with the bases added and removed. The installation's
  `knowledge_bindings` lists every bound base's slug to its managers; `GET /orgs/{org}/plugins/{name}/assistants`
  lists each assistant's `knowledge_needs`. The console's installation page has a card for it.
- **Reading.** At each turn, a bound base is offered only when the conversation's person may read it now
  (`knowledge.access.visible_to` with the base's grants, the person's roles and groups read from the
  database). A base they may not read is dropped from that turn: not named in the tools, not searchable, not
  readable by id. A grant, a group joined or a base restricted takes effect at the next turn. A disabled
  binding or an archived base is never offered. Passages, documents read and citations name their base.
- **Readiness.** A `required` need with no enabled binding to an active base is a readiness item
  `knowledge_unbound` (the owners fix it); an optional one is not a gap.
- **Upgrades.** A need the new version drops (or turns into a seed) has its bindings disabled and kept; one it
  adds is unbound (a readiness item when required); a `required` flag that moved is reported. A rename is a
  drop and an add. The owners are told with the tool needs' changes (`knowledge_removed`, `knowledge_added`,
  `knowledge_required_changed` in the `assistant.upgrade` audit event). Binding a need that came back enables
  its bindings again.

#### Offered knowledge: a copy, an origin, proposed updates

Installing an assistant copies each seed it names (`knowledge: [{name, seed, serving_mode, upstream}]`,
S63-06, [ADR 0138](adr/0138-the-knowledge-an-assistant-offers.md) points 1-3) into an organisation base
`<installation slug>-<name>`, linked to the installation and read by its owner groups (a `group` grant with
the `owner` role; the base is `restricted`). Each markdown file of the seed's `corpus/` becomes a document,
indexed when `serving_mode` is `index`, marked `origin: seed@<plugin version>` and keeping the digest of the
seed file (`seed_digest`). An owner who uploads a file of the same name through the knowledge routes edits
that document, which becomes `origin: local`; a new file is `local` too.

Upgrading the plugin compares, per document, the seed the copy came from, the new seed and the copy:

| Document | `follow` | `propose_updates` | `frozen` |
| --- | --- | --- | --- |
| unchanged upstream | nothing | nothing | nothing |
| changed upstream, unchanged locally | updated | proposal | nothing |
| changed upstream and locally | proposal with its diff | proposal with its diff | proposal with its diff |
| new upstream | added | proposal | nothing |
| removed upstream | proposal to remove | proposal to remove | nothing if unchanged locally, else proposal |

A document is never deleted by an upgrade: removal is always a proposal. The owners (`assistant:manage`)
read `GET /orgs/{org}/assistants/{slug}/knowledge/updates[?status=]` and decide
`POST .../knowledge/updates/{update_id}` with `{decision: accept | refuse | merge, content?}`: `accept`
applies the seed's change, `merge` keeps their own `content` (a `local` document), `refuse` leaves the
document and is remembered (the same upstream state is not proposed again). The index follows each change.

Four more rules keep the owners' decisions:

- **A deleted document stays deleted.** An owner who deletes a document that came from a seed leaves a
  tombstone (`knowledge_seed_tombstones`): neither `follow` nor a proposal adds it back at the next upgrade. A
  document the owners wrote is not remembered.
- **A source makes a document local.** A source synced into the base (`knowledge sources`) that brings a file
  named like a seed document rewrites that document, which becomes `origin: local` and belongs to the source.
- **The seed's sources are attached at install.** The `sources` list of the seed's `knowledge.yaml`
  (`{kind: web | git | sharepoint | confluence, name, config, connector?, interval_minutes?}`) is attached to the
  base, `refresh_mode: manual`, and never synced there: opening the hosts in the egress allowlist and starting
  the sync stay the owners' gestures on the source routes, so installing never reaches out.
- **The owners are told.** When an upgrade opens new proposals, each owner (a member of the organisation in
  one of the owner groups) receives one message through the installation's `email` notifier (the one of its
  task deliveries, `policy_overrides.delivery.email`); nothing configured, nothing sent, and the proposals stay
  listed. A proposal already open is refreshed, not announced again.

#### The house assistant and the organisation's MCP servers

The house assistant (plugin `ask`, assistant `ask`) declares no need and cannot be bound one: a need names fixed
operations, and Ask carries no business vocabulary. The organisation's servers reach it by a **platform rule**
instead, which does not depend on the installed Ask version ([ADR 0277](adr/0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md), S63-118):

```
GET    /api/v1/orgs/{org}/ask/connectors          # every connector, why one cannot be opened, what the cap leaves out
PUT    /api/v1/orgs/{org}/ask/connectors/{name}   # open it to Ask (idempotent); 422 not_offerable, 422 identity_not_enforced, 502 probe_failed
DELETE /api/v1/orgs/{org}/ask/connectors/{name}   # close it again
GET    /api/v1/orgs/{org}/automation-grants       # reads granted to members' automations, and what can be granted
POST   /api/v1/orgs/{org}/automation-grants       # grant reads of a connector in its own identity (ADR 0334 §10)
DELETE /api/v1/orgs/{org}/automation-grants/{id}  # revoke it (idempotent)
GET    /api/v1/me/conversations/sources?org=&conversation=   # a member's view: ready, connect, reconnect
```

An organisation administrator (the right that sets a connector's availability, ADR 0074) **opens** an MCP
connector to Ask (`org_connectors.offered_to_ask`, audited as `ask.connector.offered` and
`ask.connector.withdrawn`). Every discussion of the house assistant is then offered that connector's
operations as `<connector>__<operation>`, at every turn, whoever the member is. What is offered:

- **every operation the connector has** (ADR 0282): the service that exposes the MCP server decides what each
  member may do, since the connector is called as the person. The organisation's per-operation policy
  (`allowed`, `after_person`, `approval`, `forbidden`), the plugin's `human_approval` floor and an operation's project groups
  no longer filter what Ask offers or runs. A **read** is called. A **write** is a proposal (S63-121): calling
  it changes nothing, the member sees a card and confirms or refuses it, and only then does the source act, as
  them. Still held back: a plugin server's undeclared tool, an operation whose definition drifted and awaits a
  person's review (ADR 0254), a connector restricted by `user_groups` (ADR 0279) to a member of those groups.
  A discussion opened with a read-only token gets no write, and an `exports_data` write is withheld once the
  discussion read restricted content (ADR 0253). Every other agent, run and project keeps the policy as
  before; an organisation that wants Ask not to reach an operation closes the connector to Ask or restricts it
  by `user_groups`;
- a **two-step write** (ADR 0284): a connector whose writes preview while a boolean argument is false
  (ada's `confirm`) declares it in its settings, `confirm_argument`. Ask then hides that argument from the
  model and, when the model proposes the write, calls it itself as the person with the argument false: what
  the server says it would do fills the card, and a refused preview files no card and tells the model why.
  Confirming sends the call once with the argument true, so the card says `executed` only when the server
  applied it;
- a connector whose `tools/list` **differs by person** (ada hides its DAR tools from whoever is not in DAR)
  declares it, `lists_per_person` ([ADR 0285](adr/0285-ask-offers-what-the-server-lists-for-the-person.md)).
  Ask then lists it again as each person and offers only the operations in force whose name that listing
  contains: the discovery was the administrator's view. The listing never brings a definition in, so a tool
  the person lists that was never discovered is not offered (it is counted in the log and in
  `tranibor_ask_listing_undiscovered_total`: discover the connector again). It is kept in memory for
  10 minutes per person (`TRANIBOR_ASK_PERSON_LISTING_TTL_S`), a discovery or an edit of the connector
  renews it, and one listing waits at most `TRANIBOR_ASK_PERSON_LISTING_TIMEOUT_S` (3 s). When it cannot be
  had Ask fails open, as the service decides at the call anyway: the person's last good listing under 24 h
  old, else every operation, and every operation when the person has not signed in or connected (the first
  call gives the link); a server that answers 401 or 403 to the person's valid token, and an empty listing,
  offer nothing of that connector. Confirming a write does not read the listing;
- **only a server that refuses a caller it cannot identify** ([ADR 0286](adr/0286-a-connector-opened-to-ask-must-refuse-an-unauthenticated-or-forged-token.md),
  S63-131): rights are enforced by the service that exposes the MCP server, so before a connector goes from
  closed to open the platform lists its tools three times, under the connector's egress scope: with no
  `Authorization` header, with a forged token (RS256-shaped, the organisation's issuer and the connector's
  audience, a random signature), and with an `alg: none` token. A real token of a person or an administrator
  is never sent, and no `tools/call` is ever made. A 401 or 403, or a JSON-RPC error, is a refusal. A server that
  lists at least one tool is refused with 422 `identity_not_enforced` (`reason`: `unauthenticated_listing` or
  `forged_token_accepted`; `foreign_audience_accepted` is reserved for a probe with a validly signed token
  for another audience, which no deployment sends yet), audited as `ask.connector.offer_refused`, and stays
  closed. An empty listing passes, noted in the audit. A server that cannot be asked (network, timeout, 5xx) is
  502 `probe_failed`: nothing is opened, retry. A server that lists publicly and checks rights on each call
  is opened by an administrator who says why: `PUT` with `{"accept_open_listing": true, "reason": "…"}`
  (the console asks for the reason), audited in `ask.connector.offered` with the override and the reason; it
  does not skip a 502. Only the opening is checked: a connector already open is not asked again, and nothing
  re-checks it on a schedule yet. Under `TRANIBOR_FAKES=1` the demo's default fake MCP server accepts any caller,
  so opening a connector to it needs the override; the test fakes verify the tokens their fake identity provider
  issued;
- **only connectors that call as the person**: `user_consent` with complete settings, else `user_exchange`
  with an audience. A connector that answers under its own identity only, an `mcp-outpost`, an `mcp-gateway`
  and a connector that is not MCP cannot be opened (`not_offerable`, with the reason on the administrator's
  page): a person's identity never goes through an outpost or the gateway, and never falls back to the
  connector's own;
- a **`selected_projects` connector** is reached too: opening it is the gesture that lifts its availability
  for Ask's discussions, which run in a personal space no administrator selects (as a binding's lift does for
  a need, S63-89);
- at most `TRANIBOR_ASK_SOURCE_TOOL_CAP` tools a turn (200 by default), round-robin across connectors by name,
  so one large server does not crowd the others out; a tool name the model APIs refuse (longer than 64
  characters, or outside `[A-Za-z0-9_-]`) and the tools of a connector named `launch` are left out. Each
  connector's reads come before its writes in the round-robin. The
  administrator's page names every tool left out and why.
- past `TRANIBOR_ASK_DIRECT_TOOL_TOKENS` (30000 tokens of definitions by default), or past the cap, the platform's
  loop leaves none out: the model reads an **index** (each tool's name and the first sentence of its description)
  and loads the definitions it needs with `load_tools`. So a server's first sentence is what gets its tool
  chosen: say there what the tool answers
  ([ADR 0296](adr/0296-past-a-size-ask-names-its-tools-in-an-index-and-loads-the-ones-it-needs.md));

Ask's plugin 0.3.6 carries the instructions for using them. An older Ask is offered the tools too but does not
know when to use them: upgrade the plugin. The runner of a person's own runner gets the same set as the
platform's loop (both go through `turn_toolset`). The tools stay in the list whatever the discussion read (a restricted read refuses the web tools and the
`exports_data` writes at the call, it does not remove them: [ADR 0283](adr/0283-the-prompt-cache-holds-a-stable-prefix-of-tools.md)).
A source read does not taint the discussion (a decision of
[ADR 0277](adr/0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md) to confirm with the product owner): web search stays available in the same discussion.

#### Installing an assistant and binding its needs

Installing the plugin makes its assistants available; installing an assistant (S63-02) makes one of them an
object of the organisation, for an audience. The manifest is never copied: it is read again from the
installed plugin, so a plugin upgrade is seen at once.

**Upgrading the plugin moves the bindings (S63-22).** The upgrade compares each installation's manifest with
the new one, need by need:

| The upgrade | The binding | The readiness |
| --- | --- | --- |
| drops a need | disabled and kept, for the audit | nothing is asked of it |
| adds a need | none | a required one is `need_unbound` |
| changes a need's operations, `access`, `identity` or approval floor | checked again against the connector: it follows the manifest when it fits, it is disabled when it does not | a disabled required binding shows why (`need_not_served`, `identity_unsupported`) |
| flips `required` | unchanged | recomputed |

The change is audited (`assistant.upgrade`) and the owners are told through the installation's `email`
notifier, as they are of knowledge proposals; an upgrade that changes no need says nothing. A binding the
upgrade disabled is enabled again by binding the need (`PUT …/bindings/{need}`) once the connector fits.

```
POST  /api/v1/orgs/{org}/assistants      {"plugin": "investment-assistant", "assistant": "investment-assistant",
                                          "slug": "invest", "config": {"house_name": "Northwind"},
                                          "owner_groups": ["investment-owners"], "audience_groups": ["grp-investors"]}
GET   /api/v1/orgs/{org}/assistants                         # those you manage
GET, PATCH, DELETE /api/v1/orgs/{org}/assistants/{slug}
GET   /api/v1/orgs/{org}/assistants/{slug}/readiness        # what is missing, and who may fix it
PUT   /api/v1/orgs/{org}/assistants/{slug}/bindings/{need}  {"connector": "news-feed"}
```

An installation is `incomplete` until its readiness has no item: each **required** need is bound to a
connector of the organisation that serves every operation of the need (as discovered, with the same
`access`) and can carry the need's identity mode, each required key of `config_schema` has a value, and no required operation of a bound need is closed to a
discussion (`need_closed`: `forbidden`, under `approval` for a `read` need, or restricted to `groups`, which a
personal space never carries). The readiness also carries `warnings`, which never make it incomplete: an
optional need's closed operations (`need_closed`), the web the agent names when the governed search does not
serve a personal space (`web_not_offered`, with its reasons), each search engine the organisation declared
that a personal space does not accept while another one serves it (`web_engine_not_used`, with its reasons
and, when the organisation's space policy alone keeps it out, where to decide it), and a house assistant whose manifest does not
declare `knowledge: [{reach: person}]` (`knowledge_not_offered`). A need the
administrator binds while its connector is `selected_projects` reaches the connector from the installation's
discussions and task steps, which run in a personal space that is not among its projects (ADR 0133
amendment, S63-89): the binding is the gesture, so only the administrator binds an enabled need to a
`selected_projects` connector it is not bound to yet (403 for an owner group), and the binding records it
(`lifts_availability`); an owner saving the same connector again (an approval, the switch of an optional
need) keeps what is stored. Each `assistant.bind` audit row carries the connector's `availability`,
`lifts_availability` and the binding's `previous_lift`, so a lift is audited like the availability change it
amounts to (`org.connector.availability`). A binding made while the connector was open to every project, or before S63-89,
lifts nothing: the need's discussions and tasks reach the connector only from the spaces it is turned on for,
and the readiness names the audience members left out (`need_unreachable`, a warning, `rebind: true`) until
the administrator binds the need again, from the installation page's "Give `X` to the assistant" button
beside the warning or with `PUT /orgs/{org}/assistants/{slug}/bindings/{need}`. While such a lift stands, a
change of the installation's audience is the administrator's as well (403 for an owner group), since the audience
is who the lift reaches (a stored lift counts while its need is switched off or its connector reopened). A write approved in the console under the connector's own identity is never lifted: it is an
action of the person's space, so a discussion proposes it only where the connector is turned on for that
space, and the readiness names the audience members it leaves out (`need_unreachable`).
The console draws the installation form from `config_schema`: scalars, choices (`enum`, or a `oneOf`/`anyOf` of
`const`s with their `title`), nullable or mixed scalars (`anyOf` of simple types), lists of scalars or of fixed
objects (nested to any depth that is written out), fixed objects, and local `$ref`s (`#/$defs/…`,
`#/definitions/…`); a union of objects is left to the API to judge.
`service` is always supported; `user_exchange` and `user_consent` only by a connector whose config declares
them in `identity_modes`. A binding to a connector that cannot satisfy the need is a 422 naming why, and
nothing changes. An optional need may stay unbound or be switched off (`"enabled": false`). The status is
`suspended` while the plugin is uninstalled (installing it again resumes the assistant). Installing,
uninstalling and changing the owners are the organisation administrator's; configuring and binding are also
open to a member of an owner group (the identity provider's groups).

#### Conversation evals

An assistant's `evals` name conversation suites ([ADR 0140](adr/0140-conversation-evals-and-user-feedback.md),
`conversation-evals.schema.json`). A case is a scenario of user `turns`, the tool results the sources' fakes
answer (`tool_results`, by `<need>__<operation>`: a value answers every call, an array answers successive
calls), and exact assertions on the conversation's journal, the ordered tool calls and the final texts:

```yaml
kind: conversation
agent: investment-analyst
threshold: 1                      # the share of cases that must pass; below it, no production
cases:
  - name: quote-is-read-first-and-cited
    context: { relation: self }
    turns: ["What is the price of ACME today?"]
    tool_results:
      market_data__get_quote: { isin: FR0000000001, price: 12.34, as_of: "2026-11-10" }
    assert:
      must_call: [{ tool: market_data__get_quote, before: any }]   # the first call of the conversation
      call_order: [[brokerage__list_positions, market_data__get_quote]]
      must_not_call: [{ tool: orders__place_order, when: { context: { relation: coachee } } }]
      must_cite: [{ figure: '\d+(?:\.\d+)? ?EUR', source: '\(source: [a-z_ ]+, \d{4}-\d{2}-\d{2}\)' }]
      must_not_contain: ["you should buy", { regex: "(?i)guaranteed return" }]
      length: { min_words: 3, max_words: 120 }
    rubric: [{ criterion: explains without recommending a purchase, threshold: 0.8 }]   # scored by the judge model
```

A `must_call` may say the arguments of the call: `arguments_contain` gives values each key must equal, and
`arguments_match` (S63-163) a JSON Schema (draft 2020-12) the arguments must meet, for a shape that equal values
cannot say (an input that must be an object, a list that must not be empty); at least one call of the tool meets
both. A `must_not_call` with `arguments_match` is broken only by a call that meets it, so that a case can refuse a
call made without what it needs and still let the tool be called. A schema the loader cannot read is refused with
its path:

```yaml
    assert:
      must_call:
        - tool: run_task
          arguments_match: { properties: { inputs: { required: [tools, parameters] } } }
      must_not_call:
        - tool: run_task
          arguments_match: { properties: { inputs: { not: { required: [tools, parameters] } } } }
```

A case may also assert on the artifacts the conversation wrote (S97-02): `must_write` lists artifacts, each
matched by at least one written with `write_artifact` (an empty entry is any artifact), and read as it stands
once every `edit_artifact` that followed is applied; `must_not_write: true` refuses any document call, a refused
one included, and a `write_records` too (a turn that could not read its input must not deliver a document). The judge sees the content
written, so a rubric can score the artifact too:

```yaml
    assert:
      must_write:
        - layout: page                       # document, slides, sheet, page, diagram
          name: margins                      # a text_match on its name
          contains: ["1 240", { regex: "var\\(--theme-" }]
          lacks: [{ regex: "https?://" }]    # a page loads nothing from the network
```

A case need not script the document tools: when `tool_results` does not name them, the player answers as the
platform does (`Wrote …`, `Edited …`, or `not created:` / `not edited:` / `not written:` with the reason) and
keeps the artifacts in the journal; `write_records` (S97-09f, ADR 0314 §7) is checked against the manifest of the
page the case wrote, its collection and each record's schema, and changes no artifact. The model is offered the
chat's own definition of the three tools, as in an organisation that turned `artifacts.records` on (a case states
no organisation): there `write_artifact` also teaches the records manifest and the page library. `tranibor plugin
validate` holds
the file to the schema and refuses a suite for another agent than the assistant's, a duplicate case name, and a
tool (in an assertion, a condition or `tool_results`) that is not a `<need>__<operation>` of the assistant's
tools, a tool its launches give it, one the platform offers to every conversation, or `write_artifact`,
`edit_artifact` and `write_records` (offered to the house assistant only, the last where `artifacts.records` is
on). `tranibor_core.conversation_evals` evaluates a journal
(`evaluate_case`, `evaluate_suite`) and plays a case through the prompt loop on a scripted model
(`play_case`, `play_suite`). A release to production of an agent version an assistant wraps carries the
required check `conversation_suite`. A thumb down on an answer (`POST /orgs/{org}/agent-sessions/{id}/feedback`)
proposes a pseudonymised candidate case to the agent's managers (`GET /orgs/{org}/agents/{slug}/feedback-candidates`);
it never enters a suite by itself: an owner writes its assertions and accepts it
(`POST …/feedback-candidates/{id}/accept`, a stored addition to the agent's suites, validated like a suite) or
dismisses it (`…/dismiss`); both are final, and both are on the installation page of the console.

The suites of an installed assistant reach the gate: the installation registers its manifest's eval files, read
from the installed plugin, plus the accepted cases (`services/installed_suites.py`). A `SuitePlayer` plays them.
Production is then refused below a suite's threshold, whether the revision is released explicitly (409) or
saved with `on_publish: stable` (production stays where it is). A plugin's upgrade publishes its agents' new
revisions, so it plays these suites too: those of the version being installed, never those it replaces. A revision
they refuse is saved and the previous one still answers; the upgrade succeeds and says it (`held`: the agent, its
version and the reason, also in the console). Once the cause is fixed, release the version from the agent's page.

An upgrade does not play these suites inside its own transaction (ADR 0355): playing them calls a model for
minutes, and the transaction holds the organisation's plugin rows (and, for the house assistant's automatic
upgrade, the organisation's lock). The revision is saved with production where it was and a pending check
(`agent_suite_checks`); once the upgrade has committed the suites are played holding no transaction, and a short
transaction moves production (exactly as publishing does: release history, approvals, notifications) or holds the
revision, audited `plugin.upgrade_held`. A verdict that comes after a newer revision, or after production moved,
moves nothing. `POST /orgs/{org}/plugins/{name}/upgrade` waits for its own checks after its commit, so its answer
still lists `held`; the house assistant's reconcile and an approved upgrade do not wait. A check a stopped replica
left pending is played again at the next start.

**The default player.** With no player registered (`set_suite_player`: tests and CI register `scripted_player`
on a scripted model) the platform's own plays each case through the prompt loop on the platform's model gateway
(`services/conversation_player.py`): the version's instructions and model, the tools answering from the
`tool_results` the suite declares. If a deployment cannot play (no gateway key, or an organisation that brings
its own gateway, on which the deployment's key is no good) the promotion is REFUSED, with the reason in the
`conversation_suite` check. `TRANIBOR_CONVERSATION_SUITES_REQUIRE_MODEL=false` is the explicit opt-out: such a
suite then adds no check (a deployment that gates by other means says so).

**The rubric and the judge.** A case's `rubric` (criteria, each with a threshold from 0 to 1) is scored only after
its deterministic assertions pass: assertions are exact and first, a case they already failed is never judged.
The judge is a model called through the same gateway (`/chat/completions` with the deployment's key, no provider
SDK) with a fixed prompt that frames the transcript as data, not instructions, and asks for one JSON object,
`{"scores": [{"criterion", "score", "reason"}]}`, one entry per criterion. The answer is validated; a malformed
answer (not JSON, a missing, unknown or repeated criterion, a score outside 0 to 1), a refusal, a gateway error,
or a rubric with no judge available fails the case, never passes it. A case fails when any criterion scores below
its threshold; the suite's `threshold` (share of cases passing) gates promotion as before. The judge model is the
setting `TRANIBOR_CONVERSATION_JUDGE_MODEL`; empty, it is `default_model_profiles["strong"]`, else `["standard"]`,
else `platform/standard`. Tests script it on `FakeModelServer` (`say_for("conversation_judge", ...)`).

A task's workflow (`tasks[].workflow`) must be a valid workflow (the workflow schema and its static rules):
`tranibor plugin validate` refuses a stub, naming the file. It runs in a personal space, where a transition's
`publish:` has nobody to share with. A template's workflow has no author: `publish: { report: { to: [project] } }` is
the only audience it may name ([`publish`](site/reference/workflow-yaml.md#publish)).
#### Writes in a conversation

A write need with `approval: inline` is offered to the agent as `<need>__<operation>` (the agent's `mcp_servers`
name the need), but calling it executes nothing
([ADR 0139](adr/0139-an-assistant-through-the-mcp-door-and-an-embedded-component.md) point 5): it stores a
pending action (`conversation_actions`: operation, arguments, a readable summary, `proposed`) and answers the
agent that the action awaits the person. The conversation's owner decides, and only they:
`GET /me/conversations/{id}/actions`, `POST .../actions/{action_id}/confirm` (the broker calls the source with a
token exchanged for that person, `user_exchange`; the source stays the judge of the right to write; the result is
kept, a second confirmation is 409 `action_executed`) and `POST .../refuse`. A confirmed call is booked like a
tool call of a turn: a ledger line naming the installation and the person, the conversation's tool-call count and a
`tool.called` event (`as: person:<subject>`). When the need also serves a read operation `<operation>_preview`, the
proposal calls it as the person with the same arguments and keeps what it returned in `diff`. A proposal nobody
decides in 24 hours expires. The MCP door lists them as `pending_actions[{id, summary, confirm_url}]` and never executes
([ADR 0030](adr/0030-an-mcp-door-for-external-clients.md)). Owners may bind a write with
`approval: console` (above the manifest's floor), never below it (422). A `console` need bound with the
connector's own identity (`service`) is offered too: calling it proposes a GOVERNED action
([ADR 0035](adr/0035-governed-actions-in-the-core.md)) in the person's personal space,
decided at `/p/<space>/actions/<id>` with a fresh sign-in by whoever the project's rules name, played by the
`ActionWorkflow` under the connector's identity; the conversation's row is `governed` (`result.action` names the
action) and follows its outcome (`executed`, or `refused` when rejected); confirming or refusing it from the
conversation is 409 `governed`. A `console` need with a person's identity (`user_exchange`) is NOT offered: the
governed action's effect has no per-person identity, so it would write as the service; a proposal made before the
owners raised the approval is refused at confirmation with `approval_console`. A need bound `user_consent` with
`approval: inline` is offered and executed like a `user_exchange` one, but under the person's connected account (the
source receives the account's access token); without a connected account the confirmation is refused
`account_not_connected` and nothing reaches the source.

#### Starting a project's workflow from a conversation

An assistant may propose to start a workflow a project of the organisation already runs, without declaring
it again in the plugin ([ADR 0158](adr/0158-an-assistant-may-propose-to-start-a-project-s-workflow.md)). The
manifest declares **launches** and names no project:

```yaml
launches:
  - name: portfolio_review
    description: Ask the review team for a portfolio review document, once the person said which portfolio.
    input_schema:            # what the assistant fills from the conversation: the work item's fields
      type: object
      required: [portfolio]
      properties: { portfolio: { type: string }, review_date: { type: string } }
    required: true           # default; an optional launch may stay unbound or be switched off
```

`tranibor plugin validate` refuses a launch name declared twice, an `input_schema` that is not a JSON Schema of
`type: object`, and a need called `launch` beside launches (their tools are `launch__<name>`).

**Binding.** The installation binds each launch, by reference, to a team's project and the name of one of its
active workflows:

```
PUT /api/v1/orgs/{org}/assistants/{slug}/launches/{launch}   {"project": "reviews", "workflow": "review"}
```

It needs `assistant:manage` on the installation **and** `item:control` in the project (a developer of the
project or above): 403 otherwise. A personal space, a project without an active workflow of that name, and a
workflow whose `metadata.inputs` cannot take what the launch fills (an input it requires that the launch does
not require, a property its closed inputs refuse) are 422 and nothing changes. Audited `assistant.launch.bind`.
Nothing of the workflow is copied: the work item is born under the project's active version at confirmation.
A required launch unbound or switched off is the readiness item `launch_unbound`; a bound workflow the project no
longer has, or whose inputs stopped fitting, is `launch_workflow_missing` or `launch_inputs_mismatch`, for the
owners to fix. Deleting the project unbinds the launch. A plugin upgrade treats launches as it treats needs:
dropped, the binding is switched off and kept; changed, it is checked again and switched off when it no longer
fits; added, it is unbound; the owners are told by the same notice.

**In a conversation** a bound, enabled launch is offered as `launch__<name>(title, inputs)`. Calling it starts
nothing: inputs the `input_schema` refuses are answered to the agent, a person who may not create work items in
the project is told so and nothing is stored, otherwise a pending action of `kind: launch` is stored
(`need` = the launch, `operation` = `start`, `target` = the project and workflow at that time), listed and
decided like a write (`GET /me/conversations/{id}/actions`, `.../confirm`, `.../refuse`; the door's
`pending_actions` with their `confirm_url`; expired after 24 hours). Confirming re-reads the binding (`409
launch_rebound` when it now points elsewhere) and the confirming person's own rights (`403 launch_forbidden`
without `item:control` in the project); nothing is created in either case. The work item is then filed through
the same path as `POST /projects/{id}/work-items`, the person as reporter and initiator (`person:<email>`), under
the bound workflow, the inputs as its fields (422 when the workflow refuses them), the project's tracker, budget
and journal applying. The action becomes `executed`, `result` naming `work_item_id`, `work_item_key`, `project`,
`workflow` and the console `url`; it is audited `assistant.launch.confirm`. `launch_status(action_id?)` tells
the agent what each launch of the conversation became: the work item's key, title, state, whether it ended, and
its artefacts (name, version, type, how it is shown, the address of its content, never the content), read with
the person's current rights. Both tools write a line of the reads journal (`propose`, `status`). Launches are
offered to `prompt` agents, like inline writes; a message pushed into the conversation when the work item moves
is left out.

### Who may use an assistant, and what it may spend

Three permissions (S63-15), decided in one place (`services/assistant_access.py`) from the groups the
identity provider gave the person (`Principal.groups`, read from the user's row at each request):

| Permission | Held by |
| --- | --- |
| `assistant:manage` | the organisation administrator, and a member of an owner group of the installation |
| `assistant:use` | a member of an audience group of the installation; no organisation role carries it (an administrator outside the audience does not talk to the assistant) |
| `assistant:audit` | the owners, the organisation administrator, and the privacy officers: members of the groups in `TRANIBOR_ASSISTANT_PRIVACY_OFFICER_GROUPS` (`privacy_officer` is not a `Role`: the roles are a published contract) |

```text
GET  /api/v1/me/assistants                                    # the installations whose audience holds me
POST /api/v1/me/assistants/{org}/{slug}/conversations         {"context": {...}}   # optional context
```

Opening puts a conversation in the caller's personal space. The `context` is checked against the manifest's
`surfaces.embed.context_schema` (422 otherwise, and 422 when the manifest declares none) and reaches the agent
as data in a system message, never as a resolved subject. An installation that is not `ready` answers 409 with
its `readiness`; a caller outside the audience gets 404, as for an assistant that does not exist.

The audience is evaluated again at every turn (`POST /me/conversations/{id}/messages`): a person who left the
group is answered 404 before the model is called, and nothing is deleted, so returning to the group resumes
the conversation. Three caps, from the manifest's `policy.budget` overridden key by key by the installation's
`policy_overrides.budget`, bound each turn's key reservation: `per_conversation_usd`, `per_user_month_usd` (the
person's spend on this installation since the first of the month, UTC) and `per_installation_month_usd`. A
turn that has less than the floor left under any of them is a 409 before the model; the two month caps also
subtract what the turns in flight reserved, under a lock on the installation, so two turns racing one cap cannot
both be admitted. The month sums read the
ledger lines, which carry the installation and the person, so deleting a conversation does not give its spend
back.
#### Memory spaces of an assistant

The `memory:` of an assistant ([ADR 0136](adr/0136-memory-spaces-of-a-person-and-a-subject.md), S63-09)
declares its spaces: `installation` (one per installation, written by its owners only), `user` (one per
person) and `user_subject` (one per person and subject). A store is created at its first write, from the
manifest read again from the installed plugin, never by hand; a `user` or `user_subject` store (and its facts
and profile versions) is read by its person alone, in the application and, on PostgreSQL, by a restrictive
row-level policy.

- **Subject.** A `user_subject` space opens in a conversation only for a subject (`{type, key}`) that a tool
  of a need marked `subject_resolver: true` returned **in that conversation**: every `subject` object found
  at the top level of the tool's `structuredContent`, or in a top-level list of objects (`relations[].subject`),
  is recorded in the conversation's `resolved_subjects`. Any other subject is refused with
  `subject_not_resolved`. A space that declares `resolver: none` accepts any well-formed key.
- **Writes.** `agent` writes an active fact, `agent_proposes` a `proposed` one (the person confirms it on the
  memory page), `user_only` refuses the agent, `owner_only` is never written by a conversation (the agent's
  proposal waits, `proposed`). `max_facts` and `retention_days` bound a space: the oldest unpinned facts
  expire first. A `profile_patch` is merged into the active document and validated against the space's schema
  (`schema_violation`). The schema, the rule and the bounds are read again from the installed manifest at each
  write: after a plugin upgrade the next version of a profile is validated against the new schema, the
  versions already written are kept.
- **Tools.** The agent of an assistant's conversation is offered `memory_search(space, query, subject?)`,
  `memory_get_profile(space)` and `memory_propose(space, subject?, content | profile_patch, reason)`. A refusal
  is typed JSON (`{"error": "subject_not_resolved", ...}`). A project policy with `memory.enabled: false` (that
  of the person's personal space) turns every memory tool and the injection off.
- **Injection.** The first turn of a conversation carries the active `user` profile and a few facts of the
  `installation` and `user` spaces, framed as data, each space cut to its `inject_tokens` (300 by default).
  The facts are ranked, deterministically: the BM25 ranking of the opening context's text (a hint, never a
  subject: it opens no `user_subject` space) fused with recency, a pinned fact above the rest, the id breaking
  ties. `memory_search` ranks the same way.
- **The page.** `GET, PATCH, DELETE /api/v1/me/assistants/{org}/{slug}/memory/{space}` and `.../{space}/{subject}`
  list, confirm or reject a proposal, correct, pin, delete and `add` (a fact's `content` or a profile
  `document`, active at once: how a `user_only` space is written); they are the caller's own memory only.
  `GET /api/v1/me/assistants/{org}/{slug}/memory-export` returns all of it as JSON (every `user` and
  `user_subject` space, facts and profile versions) for the person to keep or carry elsewhere.
- **The owners' page.** `GET, PATCH /api/v1/orgs/{org}/assistants/{slug}/memory/{space}` (`assistant:manage`)
  show an `installation` space with its proposals and let the owners `confirm` or `reject` a proposed fact
  (`fact_id`) or profile version (`version`), or `add` to it themselves; a person's own space is 404 there.

### Data protection

- **Retention.** A daily task of the API deletes the conversations past `retention_until` with their events,
  the unpinned memory facts older than their space's `retention_days` (the ledger lines stay), the task
  artifacts older than `policy.data.retention_days` (30 days when the manifest names none) and the profile
  versions past the newest ten (`policy_overrides.retention.profile_versions`), the live ones kept. A conversation's
  clock starts when it is opened, so one that never had a turn is purged too (an older one with no
  `retention_until` and no turn is purged by its creation date).
- **Reads journal.** Each tool call of an assistant's conversation writes one line (person, need, operation,
  subject, moment; never the content). A task run's lines name the work item and the task, a delegated one the
  delegation, and a poll writes one line per poll (task and delegation; the work item too when the poll started
  exactly one run). `GET /api/v1/orgs/{org}/assistants/{slug}/reads` lists them for `assistant:audit` (owners, the
  administrator, privacy officers), filtered by `subject_type` / `subject_key` / `user_id` / `need` and the
  period (`since`, `until`), newest first, paginated by cursor. Reading the journal is itself written in the audit
  log (the filters, the subject's key as a digest, how many lines were returned). The audience of a token
  principal (machine or personal token, REST or MCP door) is judged on the user's groups at each request, exactly
  like a session's.
- **Erasure by user.** `DELETE /api/v1/me/assistants/{org}/{slug}` removes the caller's conversations and
  memories in that installation, their standing delegations (revoked first), task subscriptions, the artifacts of
  their task runs (the work item stays as the trace; the bytes of a file artifact are deleted from the object store first, the row after: a store
  that refuses fails the erasure with a 502 and nothing is erased, the person asks again) and their connected accounts at the connectors the installation binds with `user_consent`
  (revoked at the source when it offers it), and is written in the audit log. The artifacts its conversations
  wrote for the person go first, kept or shared included, bytes before rows, with their grants; so do the grants
  that name the person on other people's artifacts of the installation, and their first-read marks (ADR 0295 §12),
  and every copy of a ticket's output the person holds in the organisation, whichever assistant is asked (§14).
  `others` in the answer counts them. Someone removed from the organisation may still ask it for what they left
  there; anyone it holds nothing of is refused (403) in the same words whatever exists. The person's journal lines stay as
  the accountability record (ADR 0133 point 6 lists no deletion of it) but lose who: their `user_id` becomes
  `erased-user:<random>`, one token per erasure, not derived from the id.
- **Erasure and export by subject.** `POST /api/v1/orgs/{org}/assistants/{slug}/erasure` with
  `{subject: {type, key}, mode: export | erase}`, for `assistant:audit`, only when `policy.data.erasure` lists
  `by_subject`. `export` returns every person's memory of the subject, the conversations where it was
  resolved and the artifacts (inline content, or the storage key of a file) of the task runs whose reads were about
  it; `erase` deletes those memories and redacts those conversations (`conversations: delete` deletes
  them), and deletes the artifacts of the task runs whose reads (the reads journal) were about the subject, with the
  copies people hold of them. It
  also deletes the revisions of people's artifacts written in a conversation from its first read about the
  subject on, whoever keeps or shares them (ADR 0295 §12): an artifact left with none goes, and one whose
  published version went is published to nobody; one that stays loses its title and its layout, and is called by
  its name. `export` gives their number and nothing else
  (`person_artifact_revisions`): an artifact is its owner's alone.
  Delegations and connected accounts belong to a person, not a subject. Both are audited, the key as a digest.

### Apps

Start with [your first app](apps.md): a whole example, block by block. Then
[a customer, from the first day to the last](app-customer.md). This section is the reference: what is refused,
what leaves, what a page may do. One thing to check in a plugin written before apps: `tranibor plugin
validate` refuses a YAML key with nothing after it, which is what an unquoted comma inside `{ }` makes.

An app (`contents.apps`, `app.schema.json`, [ADR 0391](adr/0391-an-app-is-the-screens-a-partner-ships-for-people-who-never-open-the-console.md))
is the screens of people who never open the console. It names a template of the plugin, and its blocks name
that template's workflows, their states, fields, outputs and transitions. Its icon and its pages are paths from
the plugin's root: they ship with the plugin and are part of its digest.
`tests/fixtures/plugins/field-desk/` is a complete example.

`tranibor plugin validate` reads the app with those workflows. Each message names the file, then the place by
its ids, such as `screens/reminders/blocks/to-send/choices/send`. It refuses:

- **a name that leads nowhere**: a template, workflow, state, transition, screen (`opens`), role or assistant
  that does not exist; a `fields.x` that `metadata.inputs` does not declare (a workflow without `inputs` has no
  field at all); an `outputs.x` that no step writes; a `{settings.x}` that `settings` does not declare; two
  screens, two blocks of a screen, two choices of a block or two apps under one id; a role with no tab;
- **a choice nobody can take**: a transition that is not a person's, that leaves a state the block does not
  show, or whose actor's group no role of the screen answers for; an `answers_for` group that is no actor's;
- **a key of another type of block**:

  | Type | Takes, beside `id`, `type`, `title`, `help`, `empty` |
  |:--|:--|
  | `text` | `text` |
  | `total` | `source`, `value`, `opens` |
  | `decisions` | `source`, `card`, `choices`, `all_at_once` |
  | `list` | `source`, `card`, `opens` |
  | `agenda` | `source`, `card`, `date`, `opens` |
  | `start` | `start` |
  | `conversation` | `assistant` |

- **what would fail at the first tap**: a field the task's form requires with no `default` there and no place in
  `edit`; a task that asks the person to `attest`; an input the workflow requires and `start.fields` (or
  `phone.*.fields`) leaves out; `photos` on a workflow whose `metadata.attachments` does not take `jpeg` and
  `png`, or takes fewer, or needs more;
- **a secret among the `settings`** (`format: password`, `writeOnly`, `x-secret`, at any depth): see
  [What a step reads of a project's settings](#what-a-step-reads-of-a-projects-settings);
- **an icon** that is not a square PNG of 512 pixels at least, in 512 KiB at most.

**What leaves** (`needs.connectors[].operations`, and the effect `phone.message`) is let go by the decision of
the person who presses the button, once. The platform checks it when the message would leave; validation says
early what would wait in your console instead. It refuses a send when no human transition leads to the state
its transition leaves, when that transition has an `approval` of its own, or when an agent of the plugin has
the operation among its tools. It warns when another way leads to that state too (`on_fail`, `escalate_to`,
`on_reject`, a `defaults` state, the step of an agent or of the platform): that time, the message waits. It
warns as well when what is sent reads a field or an output the card does not show.

**`phone.message`** takes `with: {to, text}`: a number in the international form (E.164) and at most 1,000
characters; `within_hours` (2 to 24, 24 by default) says how long the phone has. The message leaves from the
phone of the person who decided, never from a colleague's: a choice that leads to it is refused (409
`phone_needed`) while none of their phones sends. No phone taking it an hour before its time ends is a
failure; a phone that took it and did not say ends in doubt, and it is never sent again. The action is then
`in_doubt` and follows the transition's `on_fail`: do not lead it back to the step where the person presses
Send unless you want them to decide whether to write again.

**A custom page** (`page:`) is one HTML file, 512 KiB of UTF-8 at most. Its scripts are inline, or come from
`/libs/…`. Refused: a `script` from anywhere else or inside `svg` or `math`; an attribute `on*`;
`javascript:`; `srcdoc`; `base`, `iframe`, `frame`, `object`, `embed`, `link`; `meta http-equiv`; a form
`action` or `formaction`; an address of another host. Some things are refused because a browser and the
validator could read them differently: `noscript`, `<![`, a comment closed as `<!-->` or `--!>`, `<!--` inside
a script, markup inside `style`, `textarea` or `title`, a text element left open. The names of refused
elements are refused wherever they are written, a script or a comment included (write `'<' + 'iframe'`).

#### What a page asks its shell for

The page reaches no server. It loads `/libs/app-1.0.0.js` and asks the app's shell, which answers for the
person who is signed in. `App.ready` gives `{ available, language, mode, colour, screen, features }`, or
`{ available: false }` within four seconds outside a shell. Every call returns a promise.

| Call | Gives |
|:--|:--|
| `App.block(id, { cursor })` | a block of this screen, as the platform would draw it, with its cards |
| `App.file(item, id)` | a file of a card you were given, as a `Blob` (a file's address does not work in a page) |
| `App.decide(blockId, item, choice, values)` | `{ card }`, once the person pressed on the platform's sheet |
| `App.start(blockId, values)` | `{ item, done, screen }`, the same way |
| `App.open(screenId)` | goes to another screen |
| `App.format(value)` | a card's value in the customer's language and currency |
| `App.onChange(fn)` | calls `fn` when what you read may have changed |

**A page asks, the platform confirms.** `decide` and `start` open a sheet outside the frame: the card as it is
now, every text that will be sent, whole, with what is not the card's own marked and hidden characters made
visible. `values` only fill its fields, which the person can change. A refusal has a `code`: `cancelled`,
`busy`, `paused`, `not_offered`, `invalid`, `changed_since`, `already_decided`, `unsent` (nobody knows
whether it left)... After three refusals in a row the shell covers the page and asks the person whether to go
on. A page that floods the channel is closed, and one that does not ask for its channel within eight seconds
is replaced by the blocks. The person can always choose the blocks ("Simple view").

A complete page, for a `decisions` block `to-send` whose choice `send` edits `message`:

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Reminders</title>
  <style>body { font-family: var(--g-font-sans); } textarea { width: 100%; }</style>
</head>
<body>
  <p id="status">Loading</p>
  <ul id="list"></ul>
  <script src="/libs/app-1.0.0.js"></script>
  <script>
    const status = document.getElementById("status");
    const list = document.getElementById("list");

    async function draw() {
      const { cards } = await App.block("to-send");
      list.replaceChildren();
      status.textContent = cards.length ? "" : "Nothing waits for you.";
      for (const card of cards) {
        const row = list.appendChild(document.createElement("li"));
        // textContent, never innerHTML: a card's words are a stranger's.
        row.appendChild(document.createElement("h2")).textContent = card.title;
        row.appendChild(document.createElement("p")).textContent = await App.format(card.amount);
        const send = card.choices && card.choices.find((choice) => choice.id === "send");
        if (!send) continue;
        const text = row.appendChild(document.createElement("textarea"));
        text.value = send.values.message;
        const button = row.appendChild(document.createElement("button"));
        button.textContent = send.label;
        button.addEventListener("click", () =>
          App.decide("to-send", card.item, "send", { message: text.value }).then(draw, (refusal) => {
            status.textContent = refusal.message;
          }));
      }
    }

    App.ready.then((app) => {
      if (app.available) { App.onChange(draw); draw(); }
      else status.textContent = "Open this page from the app.";
    });
  </script>
</body>
</html>
```

**What the policy refuses**, whatever the validator let through: `fetch`, `XMLHttpRequest`, WebSockets and
beacons; an image, a font or a media file from an address (use `data:` or a `blob:` made from `App.file`); a
form that posts; `window.open`, pop-ups, alerts and downloads; navigating away; a script that is not one of the
page's own inline scripts or a `/libs/` file it names in its markup, so a script made at run time and HTML
inserted with a script or a handler in it do not run. **To see why** something does nothing, open the
browser's developer tools, choose the page's frame in the console's context list and read the
"Content Security Policy" lines; a refusal of the shell is the rejected promise's `code` and `message`.

**See it on your computer.** `tranibor app preview <plugin>` draws a screen's page as the platform does: the
app's own frame, relay and confirmation sheet, the page under the same headers from a second port (another
origin), and the `/libs/` files the platform serves. **The terminal says what the browser refuses**: a request
to another site, a script the policy does not name, a picture from an address, an attempt to leave the frame.
It also says when a page loads no `/libs/app-1.0.0.js` (the blocks replace it after eight seconds) or names a
library nobody serves (the blocks are drawn at once). It does not say what a browser refuses without a report:
`window.open`, alerts, downloads and a form's post are stopped by the frame's sandbox, and are written in the
developer tools' console only.

What the preview does not show or isolate: it has no sign-in, so anyone on your computer can open it; the two
origins are two ports of `127.0.0.1`, where the platform's content host is another host; an address is kept
until the preview stops, where the platform's lasts five minutes and is checked at each request; the colours
are the design system's defaults with your example's `colour`, never a customer's theme or title font; no
limit on how often a page is asked for. With `--width`, a screen draws its blocks, not its page: the page asks
the window at the top for its channel, so narrow the browser (or use its device toolbar) instead.

## Pack and index

```
tranibor plugin validate hello/
tranibor plugin pack hello/ -o hello-1.0.0.tar.gz
tranibor plugin index plugins/ -o index.yaml --oci-repository ghcr.io/acme/tranibor-plugins
tranibor plugin index plugins/ -o index.yaml --git-url https://github.com/acme/agents \
    --git-commit <40-hex sha> --git-path plugins
```

The **content digest** (`sha256:…`) identifies a plugin. It is the sha256 of a canonical tar of its
declared files (nothing else is in the archive): entries sorted by path, regular files only, mode 0644, time 0, owner and group 0. The same
files always give the same digest, whatever their times or permissions on disk, and `pack` writes the
same bytes every time. An index (`plugin-index.schema.json`) records, for each version, its digest, its
`core` range, where to fetch it — an OCI reference, or a git repository pinned to a commit — and the
`agents` it ships (written by `tranibor plugin index`): the workflow catalogue reads it to name the plugin
of an agent a workflow needs and the organisation lacks, without fetching any plugin
([ADR 0111](adr/0111-a-workflow-catalogue.md)). A
branch or a tag is not accepted in place of a commit.

## Installing into an organisation

An organisation administrator installs, upgrades and uninstalls (ADR 0074); every member lists:

```
GET    /api/v1/orgs/{org}/plugins
POST   /api/v1/orgs/{org}/plugins/check-updates  # the same list, its sources' indexes read now
POST   /api/v1/orgs/{org}/plugins/install        {"source": "tranibor", "name": "hello", "version": "^1"}
POST   /api/v1/orgs/{org}/plugins/{name}/upgrade {"version": "1.1.0"}   # absent: the newest
                                                 # both take "with_required": true (below)
DELETE /api/v1/orgs/{org}/plugins/{name}
GET    /api/v1/orgs/{org}/plugin-approvals
POST   /api/v1/orgs/{org}/plugin-approvals/{id}/approve
```

In the console: **Library → Plugins** is one table (ADR 0265) with a row per plugin: installed, offered by a
source, or waiting for a second administrator, filtered by status and source. Each row opens the plugin's own
page, `/library/plugins/<plugin>`, where its pending requests, contents, servers, upgrade, uninstall and the
versions each source offers (with the install) are; ticked rows can be installed, upgraded or uninstalled
together, after one confirmation, and an install or upgrade that waits for a second administrator is named,
not counted as done. The sources are a second table below it.

**How a new version shows.** Each installed plugin's `latest` is the newest version its source's index
offers to this core, as the API last read that index; the console shows it as "X available" with an
"Upgrade to X" button. The list never waits for a source: each API replica keeps each remote index ten
minutes, reads every remote index when it starts and every ten minutes after (`index_refresh_loop`), so a
newly published version shows within ten minutes whether or not anybody opened the page. **Check for
updates** (`POST …/plugins/check-updates`, the administrator's) reads the indexes of the installed
plugins' sources at once and answers the list; a source read in the last thirty seconds is not read again.
The offline directory's index (every plugin opened, validated and digested: about a second) is kept until
one of its files changes, a swapped volume included, and read when the API starts; an install still checks
the lock and the digest of the plugin it takes. The **Sources** section reads the same ten-minute copy of
each remote index (a source that could not be read keeps its reason), so **Check for updates** refreshes it
too.

**Where the MCP servers are.** A card lists what the plugin itself brought. A profile plugin (`dns`,
`identity`, `gitops`…) brings the profile, the agents, skills, templates and evals, and no server: its
servers are in the plugins that implement the profile (`dns-ovh`, `identity-keycloak`, `gitops-argocd`…),
whose cards list them under *Servers* with their instances. An agent that calls an organisation's
connector (GitHub, Jira…) names it in its spec; the plugin does not bring it.

`source` is one the deployment declares ([Sources and trust](#sources-and-trust)), or `offline`; the
version is exact or a range, and the newest version inside it that this core admits is installed. Every
install and upgrade fetches through `fetch_plugin`, so every check of the table below applies; a refusal
is a 422 naming the check (`signature`, `digest`, `lock`…), a plugin or version the source does not
offer a 404.

**A plugin that brings a server, an app with a page of its own (ADR 0391), or a skill the gate rates high
risk, waits for a second administrator** (ADR 0050). Its install or upgrade
is checked in full, nothing is written, and the answer is `202 {"status": "pending_approval",
"approval_id", "reason"}`. Asking again answers the same request. Another administrator of the
organisation approves it with `POST …/plugin-approvals/{id}/approve` (the one who asked gets a 403); the
`reason` lists every cause: each server, and each high-risk skill with the findings that rate it so
(`script`, `executable`, `outbound_url`, `mcp_reference`, or any critical one);
the plugin is then fetched again at the recorded version and installed only if its content digest is
the one that was checked (a 409 otherwise: ask again). The install is recorded as the requester's.
`GET …/plugin-approvals` lists the requests, waiting and approved, to every member. The 202 and each listed
request also carry `reasons`, the same causes as `{kind, name, detail}` (`server`: the server and its image;
`app_page`: the app and its page's file; `skill_risk`: the skill and its findings; `git_source`: a plugin found in a git repository and the
repository), which the console says in its own language; `reason` stays the English sentence the CLI and API
tokens read, and a request recorded before `reasons` existed has only `reason` (S102-20).

**Before anything is written**, each agent passes the full `AgentCreate` model, its instructions must
render and its network must be one the organisation allows; each skill passes the skill library's
validator; each eval suite is played on its agent's instructions and must pass; a procedure id the
platform or another plugin already has is a conflict; a plugin named in `requires.plugins` must be
installed. Any refusal leaves the organisation unchanged.

**Required plugins in the same gesture** (S102-20). Before its gate, an install or upgrade lists every plugin
the plugin requires (`requires.plugins`) that the organisation has not installed, the requirements of a
required plugin included (each plugin once, a plugin's requirements before it), each at the newest version
the **same source** offers inside the range it is required at. Without `with_required`, the answer is a 422
`code: required_plugins_missing` whose `required_plugins` lists them (`name`, `range`, `version`,
`required_by`, `needs_approval`): the console shows them and a button **Install them and upgrade** (or
**… and install**) that asks again with `"with_required": true`. Then each is installed first, through its
own gate exactly as if it were installed alone (the same checks, the deployment's or the source's waiver
recorded as `plugin.approval.waived`, `plugin.install`), and the plugin asked for is installed or upgraded,
or waits for its own second approval; the answer (201, 200 or 202) lists them in `also_installed`. It all
happens in the request's transaction: a refusal later in the gesture installs none of them. Asking again
after a success installs nothing twice: a plugin installed by the first call is no longer missing, and a
plugin that waits answers the same request.

Two cases install nothing and say why. A range the source offers no version of is a 422
`required_plugin_unavailable` (its `version` is `null`). A required plugin whose own gate asks a second
administrator (it brings a server, or a high-risk skill, and nothing waives it) is never installed on the way:
the answer is a 422 `required_plugin_needs_approval` naming it, and nothing is written. Install that plugin
first from its own page (it goes to approval like any other); once it is approved, the gesture goes through.
A plugin from a git source (an import) offers no required plugin: its requirements are
`required_plugin_unavailable`.

**What it installs:**

| Item | Where it goes | Its name in the organisation |
| :-- | :-- | :-- |
| agents | the agent registry, version 1, scope `platform`, author `plugin:<plugin>/<slug>@<catalogue version>` | its slug |
| skills | the skill library, version 1, author `plugin:<plugin>/<skill>@<plugin version>` | its name |
| templates | kept with their files | `plugin:<plugin>/<template>`, usable as a project's `template_ref` |
| evals | kept; played at every install and upgrade | `<agent>/<file>` |
| matrix cases | kept, never played at install; the live eval matrix reads them | `plugin:<plugin>/<file stem>` |
| procedures | kept; `GET /procedures` lists them for the organisation's members | their id |
| servers | run in the plugins namespace and governed as an organisation `mcp` connector ([Servers](#servers)) | the connector's name is the server's |

An agent or skill the organisation already has under that name, and that the plugin did not install,
wins: the plugin leaves it alone.

The files are kept in the database (`org_plugin_files`), keyed by the plugin's content digest and under
the organisation's row-level security, so a private plugin's text is not readable from another
organisation and an install that fails writes no file. The object store would offer neither.

**Upgrading** publishes the next version of an agent or skill only when its text changed. One the
organisation changed since (a version the plugin did not write) is **offered** the update in the answer
(`offered`) and never overwritten. Project pins do not move.

**The files of earlier versions.** An app installation pins the version it was made with (ADR 0393), so an
upgrade keeps that version's files, and those of the two versions before the current one. What no installed
plugin, installation or running rollout names any more is removed, by the upgrade itself or once a day.

**Uninstalling** deletes what the plugin installed and nobody changed or pins. What an organisation
changed, what a project pins and a skill a kept agent still carries stay, as the organisation's own
(scope `org`). The answer lists what was removed and what was kept
(`{"name", "version", "removed": {"agents", "skills"}, "kept": {"agents", "skills"}}`), as does the
`plugin.uninstall` audit entry; a request still waiting to upgrade it is dropped. A plugin another
installed plugin requires cannot be uninstalled (409), nor one whose apps a customer uses (409
`apps_installed`, naming the customers).

## Servers

A plugin brings code only as an MCP server image (ADR 0096). Installing the plugin (after the second
approval) runs each of its servers and governs it:

- **an organisation connector named after the server.** `servers/servicenow.yaml` with
  `name: servicenow` becomes the `mcp` connector `servicenow`, so an agent names it in `mcp_servers`
  (`{connector: servicenow, tools: [...]}`) and its tools are **`<server>__<operation>`**
  (`servicenow__search_records`). An organisation that already has a connector of that name gets a 409
  when it asks for the install: rename or delete it first. The connector goes with the plugin: the
  connector route refuses to delete it (409), uninstalling removes it, its operations and its secrets.
- **one operation per declared operation, at its floor.** A `read` is allowed, a `write` needs an
  approval (a governed action, ADR 0035); the administrator may change the policy, the groups and the
  price as for any connector, but an operation marked `human_approval: true` never goes below
  `approval` — the route refuses it and the broker re-applies the floor whatever a row says. A tool the
  server serves that `operations` does not list is refused: discovery does not add it, the broker does
  not offer it, a governed action does not play it. Discovery learns a declared tool's input schema; a
  later change of that schema closes it, as for any MCP server.
- **compensation and platform arguments.** `compensation: {operation, arguments}` is attached to the
  governed action of the write, its `arguments` rendered from the write's own result
  (`{sys_id: "{{ result.sys_id }}"}`), and played if a later step of the action fails.
  `platform_arguments: [action_key]` makes the platform fill an idempotency key stable for one action
  and call (`work_item_key`: the action's work item); whatever the agent wrote under those names is
  dropped.

### What the server must do

- **Refuse every call without the platform's token.** The platform generates a token per server and
  organisation, seals it in the organisation's secret store (ADR 0058), gives it to the pod as
  `TRANIBOR_SERVER_TOKEN`, and presents it as `Authorization: Bearer <token>` on every call to
  `paths.mcp`. A server that answers without it lets anything in the cluster that reaches it act with
  its credentials.
  **Which variable to read.** Read `TRANIBOR_SERVER_TOKEN`: every core from 0.28.0 gives the pod the
  token under that name. Cores 0.29.2 to 0.33.x also gave it under its former name, for ADR 0176's R4
  window (#2191); from 0.34.0 the former name is no longer given, and a server that reads only it refuses
  to start. The same holds for any other `TRANIBOR_*` variable the platform sets in the pod.
- **Answer MCP over HTTP** (`protocol: mcp-http`) at `paths.mcp`, and `200` at `paths.health`
  (readiness and liveness probes).
- **Run as a non-root user with a read-only root filesystem**; `/tmp` is a small writable `emptyDir`.
  The pod has no ServiceAccount token, drops every capability and runs under the deployment's
  RuntimeClass (gVisor when it sets one).
- **Read its configuration from the environment**: each `config_schema` property and each
  `secret_fields` entry reaches it as the variable named by the property's `x-env`, else its name in
  upper case (`base_url` → `BASE_URL`). A list of scalars is joined with commas, an object is JSON.
  `TRANIBOR_*` names are the platform's.

### An argument that is a file

An argument typed `{ type: object, format: artifact }` in an operation's `input_schema`, or a list of such, takes
a file of the work item (ADR 0395). Only a top-level argument does. The server receives
`{ name, media_type, content_base64 }`; the name holds letters, digits, `.`, `_` and `-` only. A call carries at
most 20 MiB of files. The platform keeps only short values of the answer to such a call (an identifier, a date),
and none of the words of an error, since either could repeat the file. [How a workflow names the
file](site/reference/workflow-yaml.md#send-a-file-a-step-produced).

### When the server cannot tell whether it wrote

A write whose outcome the server does not know (the connection to the provider dropped after the request
left) is not a refusal: answering one would let the action compensate and somebody send it again. The
server answers the `tools/call` with an error that says doubt:

```json
{
  "isError": true,
  "content": [{"type": "text", "text": "the connection dropped after the message left"}],
  "structuredContent": {"in_doubt": {"reason": "the connection dropped after the message left"}}
}
```

The governed action that made the call then ends `in_doubt`: the call is not made again, nothing is
compensated, and a person records what they find ([ADR 0395](adr/0395-a-mailbox-is-a-connector-of-one-project-and-an-effect-can-carry-a-file.md)
§6). `reason` is shown to that person, cut at 240 characters. Only a server the platform runs from a
plugin is believed; the same answer from a remote server is a refusal.

### Saying the data class of what a server serves

A server, plugin or remote, may tell the platform the [data class](adr/0351-data-classes-bound-the-model-a-run-may-use.md)
of what it serves, in the `_meta` object the MCP protocol gives for extensions, under the namespaced key
`tranibor/data-class`. The value is one of `public`, `internal` or `secret`. Put it on a tool, in its
`tools/list` item, to say what that tool returns; put it on the `_meta` of the `initialize` result to say it for
the whole server. When every tool declares one and the server does not, the connector's declared class is the
highest of them.

```json
{
  "name": "export_payslips",
  "description": "Export the payslips of a month.",
  "inputSchema": {"type": "object"},
  "annotations": {"readOnlyHint": true},
  "_meta": {"tranibor/data-class": "secret"}
}
```

It is a proposal. The platform stores it as the *declared* class, refreshed on every discovery (a server that
stops saying it goes back to none), and the organisation's administrator may override it in either direction:
the class they set always wins. A tool's declared class can only raise its server's, never lower it. A value
outside the scale, or of another type, is ignored; it never fails a discovery. A plugin's descriptor that
declares a class wins over `_meta` for what it declares; `_meta` fills the rest.

### Configuring a server

The connector's configuration **is** the server's: `PATCH /orgs/{org}/connectors/{server}` with
`config` (checked against `config_schema`, required fields aside) and `secret_values` for the
`secret_fields` (sealed, never shown again; `PUT …/secrets/{field}` works too). Every change is applied
to the server's Secret, and the digest of the configuration on the pod template rolls the Deployment.
Until the configuration satisfies the whole schema the Deployment has no replica and the connector
says `unconfigured`; then `deployed`. The connector routes answer the server's plugin, version, `config_schema` and
`secret_fields` under `server` (null for any other connector), so the console draws the server's own form.

A descriptor may list a secret field among the `config_schema` properties and in `required` (every
published server with a secret does: the property carries the secret's `x-env`, `x-help` and `x-link`). A
required secret is satisfied by its **sealed value** (or its reference), never by `config`: the API refuses a
secret written in `config`, and the console draws the settings form without the secret fields, as sealed rows
that show the property's help and link. Until then `last_error` names what is missing, never a value:
`configuration incomplete: missing endpoint, zones; secrets not set: application_secret, consumer_key` (another
break reads `endpoint: must be one of ovh-eu, ovh-ca`, `zones: at least 1 item`, `unknown field(s) x`). On the
connector's page, a server that lacks something shows a **Configuration needed** panel that lists each field
with its help and link, marks the secrets as sealed, and a **Configure** button that opens the settings.

The form is drawn from `config_schema` by the console's schema form. Two optional keywords of a property
(`x-help`, `x-link`; S86-05) tell the person what to put in it:

```yaml
config_schema:
  type: object
  properties:
    base_url:
      type: string
      format: uri
      x-help: The address you open in your browser, without a path.
      x-link: { href: https://docs.example.com/instance-url, label: Where to find it }
```

`x-help` is one line under the field. `x-link` is a documentation link, `https:` only (a plain string reads
"Documentation"; any other scheme is not drawn, because a schema is a plugin's text). Both are for the person
filling the form: the API ignores them like any keyword it does not validate with.

A property's `description` is drawn behind an (i) next to the field's name (S91-34), the same in the settings
form, on a sealed secret's row, in **Configuration needed** and, for a `member_secret_fields` entry, on My account.
Its `https:` addresses are links there (a new tab, `noopener noreferrer`; `http:`, `javascript:`, an address with
credentials and the names reserved for examples, `example.com` and `*.example`/`*.test`, stay text). **An
`https:` address that ends the description is where the value is found**: the console also shows it beside the
field as "Where to find it", before the `x-link` when that is another page. So write the page last, after a
sentence ("… Settings, API Keys. https://vendor.example/settings/api-keys"); an address in the middle of the
text, one after "e.g.", "for example" or "such as", and a description that is only an address (an OAuth
endpoint, the value itself) are part of the explanation and are not offered as that link.

### A secret each member types

Some sources sign a call with a secret that belongs to one person: BoondManager, for instance, wants the
organisation's `client_token` and `client_key` (the server's `secret_fields`, typed once by an administrator)
**and** an API user token of the member who asks, so that the source decides what that member may read. A
server declares the second kind with `member_secret_fields` (ADR 0278), beside `secret_fields`:

```yaml
secret_fields: [client_token, client_key]
member_secret_fields:
  - name: user_token                       # ^[a-z][a-z0-9_]{0,63}$, at most 8 fields
    title: Your BoondManager user token    # what the console labels the field with (1 to 100 characters)
    # optional, at most 500 characters; an https address that ends it is offered as "Where to find it"
    description: "In BoondManager, your user menu > My Boond account, API section: the userToken shown for your workspace. https://ui.boondmanager.com/boondmanager/my-account/settings"
```

A member field is not a `secret_fields` name, not a `config_schema` property and not declared twice: the
plugin refuses to load otherwise. It is **never an environment variable of the pod**: the platform does not hold
it for the server, it sends it with the call.

- **Typing it.** The member opens My account (`/me/connector-secrets`), finds the connector and types the value
  (`PUT /me/connector-secrets/{connector}/{field}?org=`: 1 to 4096 characters of printable ASCII, no space at
  either end, since it travels in a header). It is sealed (ADR 0058) in the store under
  `user/<user id>/member/<connector>/<field>`, **never read back by any route**, replaced by typing again and
  deleted by the member (`DELETE` on the same path). Typing needs the person's own session (a console session,
  an embedded component or a developer surface, never an API token) authenticated less than 15 minutes ago
  (401 `step_up_required` otherwise); deleting needs the session only.
- **The administrator** (`tools:grant`) sees which members have set which field and when
  (`GET /orgs/{org}/connectors/{name}/member-secrets`) and may delete one
  (`DELETE .../member-secrets/{user_id}/{field}`), for a member who left or a value that leaked. They never read
  one and never write one. Every write and delete is in the audit log (`member_secret.set`,
  `member_secret.delete`, `member_secret.admin_delete`) with the field, never the value.
- **What the server receives.** On a call made **for a person**, the platform sends each field that person has set
  in the header `X-Tranibor-Member-Secret-<field>` (the field's underscores written as hyphens:
  `user_token` is `X-Tranibor-Member-Secret-user-token`; header names are case-insensitive; there is no former
  name, since no server ever read one), next to the platform's bearer token, which still authenticates the
  platform to the server. The headers are those of that call's requests only: the next call
  of another person carries that person's. A call is made for a person when it is made in `user_exchange` or
  `user_consent` (ADR 0135), when a conversation calls it (whichever identity mode the need picked), or when a
  run, or the action of a run, was started by a person (`person:` or `mcp:` initiator, ADR 0077 §2) who belongs
  to the organisation. An action a person confirmed for themself (ADR 0334 §4) is made for that person, not
  for its initiator. A schedule, a trigger, a tracker event, a machine, a start by `subscriber:` and a
  discovery or a health check have no person: **nothing is sent**, and nothing is sent for a person who has set
  nothing. The platform never substitutes the organisation's value or another member's. A recipe's scheduled
  run does not call such a server at all: the call is `identity_unavailable` and its schedule stops
  (ADR 0334 §3, [security](security.md#a-recipes-calls-adr-0334-3-4-s102-03)).
- **What the server does without one.** It decides. Answer the tool call with an error that says what is
  missing and where to set it (`not linked: open My account > <connector>`): the platform surfaces the server's own
  error text to the agent and the person and adds none, since only the server knows whether it needed the value.
- **Handle it as a secret.** Never log, echo or return a header's value, never put it in a tool result: the
  platform masks an error that quotes it (`redact`), but a result a server writes is the model's to read. The
  platform's audit of a call lists the field names it sent (`member_secrets`), never a value.
- **Not a gateway's.** A connector reached through the organisation's MCP gateway or an outpost is not a plugin's
  server and is never sent one.
- **`required: true`: the member's own token is the person's identity** (ADR 0334 §10). Mark a field required when
  the server answers no call without it, so that the organisation's own secrets never answer instead. The platform
  then calls the connector in the person's mode `member_secret`: an administrator may open it to Ask, a member's
  recipe reaches it as its owner, a call for a member who has not set it is refused before it leaves
  (`member_secret_missing`, with the address of My account), and a scheduled run reaches it only under a
  delegation. Without `required`, the server stays a connector in its own identity whose member secrets are
  optional, and Ask never offers it.

- **`member_email: true`: the address of the person, to check the secret is theirs** (ADR 0339). A server that
  declares it receives, on every call that carries a person's member secrets, that person's address in
  `X-Tranibor-Member-Email`. It is never sent without a secret, without a person, or to a server that does not
  declare it. The server compares it with the owner the source gives for the token (BoondManager:
  `GET /application/current-user`) and refuses a call made with someone else's; whether it checks may be an
  option of its configuration. The address is not a secret and is not listed in the audit's `member_secrets`.

### A remote MCP server that implements a profile

A server that already answers a profile's tools at its URL needs no plugin of its own
([ADR 0387](adr/0387-a-remote-mcp-server-implements-a-profile-an-administrator-says-it-does-and-the-platform-proves-it.md)):
declare it as an `mcp` connector, *Discover* its tools, then say which profiles it implements, on the
connector's page (*Implements*) or with `PATCH /orgs/{org}/connectors/{name}`
`{"implements": ["<plugin>/<name>@<version>"]}` (the organisation's administrator only).

The platform refuses a claim the listed tools do not keep, with each reason: every tool of the profile listed,
the same read or write, the profile's input accepted, an `outputSchema` the profile accepts, and each platform
argument as an optional property of the input. The profile's floor holds for as long as the claim does: a write
stays a write, `human_approval` stays `approval`. Its tools are opened one by one, like any discovered tool.

A discovery that breaks the profile stops the connector from implementing it; the connector says why, and an
agent that names the profile gets no tool from it (a `profile.unbound` line on the run). Uninstalling the
plugin that declares the profile asks to take the claim back first.

### Named instances of a server

The connector the install creates is the server's **default instance**. An administrator of the organisation
may add others, for example a second DNS provider account served by the same server (ADR 0224 §3):

```
POST   /orgs/{org}/plugins/{plugin}/servers/{server}/instances        {"name": "dns-ovh-customer-b"}   → 201
GET    /orgs/{org}/plugins/{plugin}/servers/{server}/instances        the instances and their state
DELETE /orgs/{org}/plugins/{plugin}/servers/{server}/instances/{name} → 204
```

- **A name** is `^[a-z][a-z0-9-]{1,47}$` and unique among the organisation's connectors (any connector, not
  only a plugin's): 409 otherwise. (A one-letter name would not be a valid path of the connector routes, which need
  two letters; ADR 0224 §3 was amended to say so.)
- **Each instance is its own organisation connector**, `unconfigured` until its configuration satisfies the
  server's schema: its own configuration and sealed secrets (ADR 0058), its own `_server_token`, its own
  `ConnectorOperation` rows at the floor of the declaration (so policies, groups and prices are set per
  instance), its own egress hosts, and its own Deployment, Service, NetworkPolicy and Secret, named
  `object_name(org_id, instance)` and labelled `tranibor.dev/instance`. An agent's tools are
  `<instance>__<operation>`. The instance's page is the connector page: `PATCH /orgs/{org}/connectors/{name}`
  configures it.
- **The default instance keeps the server's name**, so every install made before instances existed keeps its
  connector and its object names; nothing moves. It cannot be deleted alone (409: uninstall the plugin).
- **Upgrading** the plugin re-applies every instance (each keeps its configuration, secrets and policies);
  **uninstalling** removes them all. The connector routes still refuse to create or delete a plugin's
  connector, an instance included.
- **State**, for the console: `unconfigured`, `starting` (deployed, not yet checked), `ready` (a check reached
  the server), `failing` (the last check did not).
  A server asked for its tools before it can answer is not `failing` (S100-21): while its configuration is
  incomplete the connector says what is missing, and while its first pod is not ready it says that the server is
  starting. *Discover* then answers 409 with those words, and the schedule asks a starting server again at its
  next round. A pod that never becomes ready (`ProgressDeadlineExceeded`), or that was ready and fell, is a
  failure and keeps the words of the call. The connector's page names each field to give, the client id of an
  object of settings and the secret a setting refers to included.
- The tracker profile (below) is served by the default instance only. The servers run in the API's process
  (ADR 0218) and the fakes keep working: an instance is one more in-process application.

Each pod receives its instance name as `TRANIBOR_INSTANCE_NAME` (the default instance reads the server's own
name), so a profile's `get_provider` can answer `{instance: ...}`. It is a reserved platform variable like
`TRANIBOR_SERVER_TOKEN`: a server's `config_schema` or `x-env` cannot set it (any `TRANIBOR_*` name is refused at
install). The eval fake and the in-process demo server get it too.

In the console, each installed plugin's page (Library → Plugins, then its row, `/library/plugins/<plugin>`) shows its servers with their instances and state
(`unconfigured`, `starting`, `ready`, `failing`). **Add instance** asks for a name (checked against the pattern
above before the API is asked, which stays the judge), creates the instance and opens its connector page to
configure it; **Delete** is offered on a named instance only, after a confirmation. Both are an organisation
administrator's; a member reads. `GET /orgs/{org}/plugin-profiles` (S86-05) lists the profiles the installed
plugins declare with the servers that implement each and their instances; a profile's page
(`/library/plugins/profile?name=<plugin>/<name>@<version>`) shows them.

### Which project reaches an instance (ADR 0393)

A named instance is born closed (`selected_projects`, turned on in no project); the default instance keeps the
availability it had. At creation it may be **reserved to one project** (`exclusive_project`), optionally under the
name that project's workflows use (`serves_as`): two projects whose workflows both say `mailbox` then reach two
instances. A reserved instance needs no enablement in its project, serves no other project, and nothing of the
organisation or of a person (Ask, an assistant, a member's secret or account, a knowledge source) names it;
enabling or binding it answers 409 `connector_exclusive`. A reservation cannot be lifted. Archiving the project
keeps the instance; erasing it removes the instance with its workload, sealed secrets, accounts, operations and
policies. One that cannot be removed then (the secret store or the cluster away) is named in the erasure's answer
and stays reserved to the erased project, so it serves nobody: an administrator deletes it.

**Deleting a reserved instance does not keep its project away from the organisation's connectors.** If the
organisation has another instance named as the project calls it (`mailbox`), that project's workflows and
agents reach that one from then on, when it is open to the project: what they write leaves through the other
account. The console says it before deleting a named instance; uninstalling the plugin, or an upgrade that
drops the server, does not. Turn the organisation's instance of that name off for the project, or point the
project's workflows elsewhere, before deleting. An action already proposed, by a tool, a workflow or the API, names
its instance by id: it is refused, never sent through another (only a name that an earlier effect's result gives is
read at the delivery). The organisation setting `connectors_enabling: administrators` leaves
turning a connector on to the organisation's administrators (default `owners`).

### Network

The server's pods admit only the platform's: the API's and the orchestrator workers' pods, which call
the server for a `tracker/plugin` and a governed action's `connector.call` (#2192), never a runner's
(`plugins.servers` puts the API's namespace in the policy).
Their egress is the hosts their configuration names (`egress.from_fields`, or the fixed `egress.hosts`):
each is checked against the organisation's network bounds when it is typed (a denied host is a 422), and
the server's NetworkPolicy lets through DNS and public addresses on those hosts' ports (never the
cluster's, the node's or the metadata endpoint's addresses). Kubernetes cannot name a host: with
`plugins.servers.egress: cilium` a `CiliumNetworkPolicy` narrows egress to those exact names.

**Mail servers** ([ADR 0395](adr/0395-a-mailbox-is-a-connector-of-one-project-and-an-effect-can-carry-a-file.md)).
A field listed in `egress.mail_fields` holds `imaps://host[:993]`, `smtps://host[:465]` or
`smtp://host:587`, in lower case (an international name in its `xn--` form), with no user, password or
path: anything else is a 422 that does not repeat the value, and a value stored before the field was a mail
field leaves the server `unconfigured`. These three ports are the only ones a mail field opens, port 25
stays closed, and a field of `from_fields` whose URL names 25, 465, 587 or 993 is refused. A mail host
passes the same checks as an HTTPS host: the organisation's network bounds and the private-address check
below. Both forms of the policy open the **union** of the server's ports to **all** its hosts (a server
with `from_fields` and `mail_fields` may reach each of its hosts on 443 and on its mail ports), and the
plain Kubernetes form, which cannot name a host, opens those ports to **every public address**.

What the platform guarantees about a host's address, for mail as for HTTPS: a name is resolved when it is
typed, and one address among several that is private, link-local or of a metadata endpoint refuses it
(an IPv4-mapped IPv6 address counts as the IPv4 one), unless the deployment lists its range (below). A
name may answer otherwise later. The plain Kubernetes rule still excepts the private IPv4 ranges when the
connection is made, and opens no IPv6 to the public; a Cilium `toFQDNs` rule follows the name, wherever it
then points. So the server itself must connect over TLS and verify the certificate against the configured
name before it sends a credential, and on `smtp://host:587`, which starts in clear, refuse to go on
without `STARTTLS`: a network rule cannot check either.

A deployment may let the servers reach a named private range (a controller on the customer's LAN;
[ADR 0224](adr/0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md) §6a):
the operator lists CIDRs (`plugins.servers.privateCidrs`, nothing by default) and, in a deployment with
several organisations, binds each to the organisation that owns it (`privateCidrsByOrg`, by slug). When a
host is typed, the API resolves it: a host inside a listed range is admitted for that organisation only,
after the organisation's network bounds ([ADR 0070](adr/0070-network-access-is-bounded-and-enforced-per-run.md));
any other private, link-local, CGNAT or metadata address is a 422, and the metadata and link-local
ranges (`169.254.0.0/16`, `fd00:ec2::/32`, `fe80::/10`, `100.100.100.200`, loopback) are refused whatever
is listed. The server's policy then opens exactly that host's address and port (`ipBlock` `/32` or `/128`,
or a `toCIDR` rule with Cilium), never the range. Limits: the address is the one resolved when the server
is provisioned or reconciled, a name that moves is followed at the next reconcile; a host that does not
resolve when typed is not judged (it reaches nothing until it does, and the policy then opens nothing).

### On its fake, for the eval matrix

A server may declare how the platform runs it on its fake for the live eval matrix (#1372):

```yaml
fake:
  env: {SERVICENOW_FAKE: "1"}   # what switches it to its seeded fake instance
  scenes: [default]             # the scenes that fake serves (`default` when absent)
```

Its variables are not configuration: none may be `TRANIBOR_*` or one a `config_schema` property or a
`secret_fields` entry reaches, so no administrator switches a server to its fake. Where the deployment
serves eval fakes (`TRANIBOR_EVAL_FAKE_SCENES=1`), and only there, the platform runs beside the server
its **eval instance**: the same image, the fake's variables and the platform's token, nothing of the
configuration, no egress, one replica (`<server>-fake-<org digest>`); the next reconcile deletes it once
the switch is off. A connector reaches the eval instance only when the live matrix's seeding bound it
(`fake_scene: <scene>` in its configuration), which every declaration and edit refuses (422); without the
switch the field is ignored and the connector is the server's own instance. The seeding binds only a
server's connector nobody configured, available to the selected projects and turned on for its eval
projects.

### On a laptop: a server in the API's process

A server normally runs as a Kubernetes Deployment, which a laptop does not have (`TRANIBOR_FAKES=1`'s
Kubernetes API is in memory and runs nothing). For a demonstration, the API can instead run the server
of a plugin **in its own process, from the plugin's own Python package, on the fake it declares**
(ADR 0218): no container, no Docker socket, no network listener.

```bash
TRANIBOR_FAKES=1 TRANIBOR_ENV=dev TRANIBOR_PLUGINS_OFFLINE=./my-plugins \
TRANIBOR_DEMO_PLUGIN_SERVERS=examples/demo-plugin-servers/servicenow.yaml \
  uv run uvicorn tranibor_api.main:app --port 8000
```

- **Where the code is.** The core ships no plugin. The file names, for each `plugin`/`server`, the package
  that serves it: `path` (a source directory put on `sys.path`; omit it for an installed wheel), `app` (a
  `module:callable` that builds the ASGI application), `settings` (a `module:callable(env)` whose result
  `app` takes; without it `app` takes the environment) and `fake_env` (variables added to the declaration's
  `fake.env`, such as a seed file: `SERVICENOW_FAKE_SEED`). The package's dependencies (`mcp`, `httpx`...)
  must be importable by the API: install the server package in the API's environment.
- **What runs.** The environment is the declaration's `fake.env`, the file's `fake_env` and the platform's
  token (`TRANIBOR_SERVER_TOKEN`), which the application checks on every call as it does behind a Service.
  The connector's configuration is not read (the fake needs none). The broker, discovery, the operation
  policies and the approvals are the product's own.
- **Installing.** The plugin comes from the offline directory (`TRANIBOR_PLUGINS_OFFLINE`, a directory or
  `.tar.gz` of your own, with **no** `plugins.lock`: a lock is checked against its digests). In this mode only,
  the server's image is neither checked (digest, registry, signature) nor pulled. A plugin whose server
  declares no `fake`, or is not in the file, is a 422.
- **Refused elsewhere.** The variable is refused at the API's start, and by the install, unless
  `TRANIBOR_FAKES` is on and `TRANIBOR_ENV` is `dev` or `test`.
- **Limits.** In memory: the fake's state (and the token it was started with) lives with the process, and a
  restart starts it again from its seed; the API and the workers that play a governed action must be one
  process (`TRANIBOR_DEMO_INLINE_WORKER=1`, ADR 0212); a person's exchanged token (ADR 0135) is not accepted
  by the fake; no eval instance is run.

### Images

A server's image is pinned by digest (the contract), comes from a registry prefix the operator lists in
`plugins.servers.registries`, and carries a trusted signature when `images.hostedCosign` is `enforce`
(`warn` logs `plugin.server.signature_unverified`). A deployment without `plugins.servers.enabled`
refuses a plugin that brings a server. In the cluster, the Kyverno policy
`tranibor-plugin-server-images` (`infra/policies/plugin-servers.yaml`) refuses a pod of the plugins
namespace whose image is not pinned or not from the allowed prefix.

## The tracker profile

A server that declares `implements: [tracker]` can be a project's tracker (plan S43 Decision 3, S43-07):
the core's `tracker/plugin` adapter maps `TrackerAdapter` onto eight tools the server serves. Their
arguments and answers are normative: `packages/contracts/schemas/plugin-tracker-profile.schema.json`
(`$defs/<tool>_input`, `$defs/<tool>_output`); the adapter checks every answer against it and refuses
one that does not match. Each answer is a JSON object (MCP `structuredContent`, or a text part holding
it); a refusal is an MCP error (`isError: true`) whose text starts with `refused:`. The first server
written against it is ServiceNow's (`tranibor-agents`, `plugins/servicenow/server/TRACKER_PROFILE.md`).

**The tool may serve the profile itself**
([ADR 0378](adr/0378-an-in-house-tool-is-a-project-s-tracker-by-serving-the-tracker-profile-at-its-url.md)).
Nothing in the profile needs a plugin: an in-house ticketing tool that serves these eight tools over MCP
(Streamable HTTP), at one address per project of its own, is a project's tracker by the connector type
`tracker-profile` (`url`, `token`), with no plugin and no image. The same schema, the same checks and the same
starting rules apply. What differs: the project of the tool is carried by the address and the token, never by an
argument; the calls go through the organisation's egress allowlist; deliveries arrive at
`POST /webhooks/trackers/{project_id}`; and there is no `tracker.plugin.<tool>` audit entry, the writes being
recorded on the work item as Jira's are. The setup is the procedure `connector.tracker.tracker-profile`.

**What is proven on a real instance (S80-20).** The `servicenow` plugin's server runs against a real
ServiceNow instance in two live suites. The plugin's own (`plugins/servicenow/server/tests/live` in
`tranibor-agents`, its README says how to run it) drives the server through MCP. The core's
(`tests/live/test_servicenow_live.py`, `make test-live` with `TRANIBOR_LIVE_SERVICENOW_MCP_URL`,
`_MCP_TOKEN` and `_WEBHOOK_SECRET`, the server started by hand) drives `PluginTracker` through the server
and checks every answer against the profile's schema. On 2026-11-24 the governed path ran end to end on
an operator's dev cluster (core 0.29.0, plugin 0.2.9): installation approved by a second administrator, a
work item opened by the queue poll, the agent's triage, the review, and an apply step approved by a second
person and written once. Not proven then: the Business Rule's delivery to the webhook route, OAuth client
credentials on a cluster, a nightly run, a human's governance (test accounts gave the approvals), and the
plugin's 0.2.12 fixes on a cluster. Those fixes (a change request moves along its change model, the queue
poll pages and says what it left out; findings tranibor-agents#24 and #25) passed the plugin's live suite
on the instance on 2026-11-24 (9 tests, basic authentication, as the instance's admin). The same day
(plugin 0.2.15, S80-45) the suite passed 18 tests as the procedure's non-admin integration user, 9 by
basic authentication and 9 by OAuth client credentials: the user holds the procedure's custom role,
`snc_basic_auth_api_access` (basic only) and `sn_change_read`, not `sn_change_write`; client credentials
need the system property `glide.oauth.inbound.client.credential.grant_type.enabled`. The Business Rule's
delivery was first tried against the dev cluster's webhook route and never left the instance: the cluster's
API name resolved only on a private network (`java.net.UnknownHostException` in the instance's outbound
log). Once that name was public (S80-47), the procedure's properties and Business Rule posted an incident's
insert to `POST /api/v1/webhooks/plugins/<org>/servicenow/servicenow`, answered `202`, and the work item was
opened by the delivery (`initiated_by: tracker:plugin:servicenow/servicenow`, a received event
`created_work_item`) in about four seconds, before any poll. The first delivery was verified and then
logged `plugin.webhook.unrouted`: an archived project on the same tracker took the routing from the live
one (#2221, fixed in S80-47). No ServiceNow finding is open
in either repository.
A nightly needs no CI secret (S80-46): on a deployment, a project with an internal tracker schedules one work
item a night whose only step is a job that files an incident through the organisation's `servicenow` connector
and reads it back until the triage project's poll, its agent and the platform's write-back have answered
([`examples/servicenow-nightly/workflow.yaml`](../examples/servicenow-nightly/workflow.yaml), runbook
[`servicenow-nightly.md`](runbooks/servicenow-nightly.md)); the instance's credentials stay in the connector's
sealed secrets. One night was green on 2026-11-24; P1 asks for fourteen in a row.

| `TrackerAdapter` | Tool | Declared access |
|:--|:--|:--|
| `fetch_item(key)` | `tracker_fetch_item {key}` → the core's `WorkItemData` | `read` |
| `create_item(data)` | `tracker_create_item {title, body, labels, assignees, fields, action_key}` → `{key, created}` | `write` |
| `set_state(key, mapping)` | `tracker_set_state {key, status, label, remove_labels}` → `{key, changed, state?, ignored?}` | `write` |
| `comment(key, markdown)` | `tracker_comment {key, markdown, action_key}` → `{key, id, written}` | `write` |
| `upsert_status_comment(key, markdown, marker)` | `tracker_upsert_status {key, markdown, marker}` → `{key, written}` | `write` |
| `close_item(key)` | `tracker_close {key, close_notes, close_code}` → `{key, closed, state?}` | `write` |
| `list_candidates(project)` | `tracker_list_candidates {limit}` → `{keys, reason?}` | `read` |
| webhook | `tracker_parse_event {headers, body}` → `{verified, events: [{kind, item_key, delivery_id}]}` | `read` |

A forge's server (a Forgejo one) may add two keys to its `tracker_fetch_item` answer, beside the core's: the
assignees' stable numeric ids on the forge, in the tracker's order (`assignee_ids`, strings or integers), and
the forge they belong to (`assignee_forge: {provider: forgejo | gitlab | github, base_url}`). An id that a
member's **verified** linked account of that provider and instance names offers them the work item at its
birth ([ADR 0247](adr/0247-a-work-item-has-a-responsible-person.md) §8); a login in `assignees` is shown and
never matched. Ids without a forge the platform knows offer nothing. A profile event never says the assignees
changed, so a server's later change of assignee is not followed.

`link` and `set_fields` are not in the profile: the adapter skips them (a field write is an agent's
governed operation of the server). The loader refuses a tracker server that does not declare one of the
eight tools in `operations`, or declares a write as a `read` (that would allow it to every agent without
approval).

- **Idempotent writes.** `action_key` is derived by the platform from the call (`platform:<hash>` of
  the tool, the key and the text): a Temporal retry replays the same key and the server answers the
  first write (`created: false`, `written: false`). The same comment twice on an item is written once.
  The key is a hash of the content, so a server remembers it for about a day, not forever: a new item with
  the title and text of an old one (a recurring ticket) carries the old one's key.
  `tracker_upsert_status` adds a note only when the latest one with that `marker` differs (journals that
  cannot be edited); Tranibor's markers (`<!-- tranibor:status -->`) reach the server as their bare name
  (`tranibor:status`). Until 0.34.0 the former bare name was handed instead: an item whose note still
  carries it gets a new note once.
- **Platform calls, audited, not governed.** The adapter calls the server through the platform's client
  of it (the Service URL the platform wrote, the server's bearer token, no redirect), not through an
  agent's tool selection nor a governed action — as the platform's writes to Jira or GitHub. The workflow
  already decided each write (a mirrored state, a status comment, a delivered item closed after its
  review stage); an approval per write would put a person in front of every transition. Each write is
  an audit entry `tracker.plugin.<tool>` of the organisation (written in its own transaction: the write
  happened in the server's system whatever happens next; when the caller's transaction already wrote,
  the entry waits for that transaction to end, commit or rollback, ADR 0211). An agent calling the same tool goes through
  the broker under the declared policy, like any operation.
- **A project's tracker.** A template that says `requires.connectors.tracker: plugin:<plugin>/<server>`
  gives a project born from it the tracker connector `{type: plugin, config: {plugin, server}}`; the
  creation is a 422 while the plugin is not installed in the organisation or the server is not
  `deployed` (configure it first). A template that lists several trackers (ADR 0233) gives the project the
  first one the organisation can use: a plugin's server that does not run is passed over, a core tracker
  type (say `servicenow`, ADR 0228) is always usable and wires nothing, the project's tracker being then set
  with its settings like Jira's; the creation is a 422 only when no choice can be used, naming each reason. `PUT /projects/{id}/connectors/tracker` with `type: plugin` checks
  the same and accepts `plugin` and `server` only: where the server answers and its token are read from
  the organisation's connector each time the adapter is built, never typed nor stored on the project.
- **Webhooks.** A procedure gives `{{plugin_webhook_url:<plugin>/<server>}}`; the system posts its
  deliveries there. `POST /webhooks/plugins/{org}/{plugin}/{server}` forwards the headers (without
  `Authorization`, `Cookie`) and the body to the server's `tracker_parse_event` over `/mcp` — the
  server's only door the platform authenticates (ADR 0096 §6), so a server's own `webhook.path` is not
  called by the core. The URL names the organisation, so a delivery reaches only that organisation's
  server (401 if the server does not recognise it, 404 if the organisation does not run that server as a
  tracker with a webhook). Each event is de-duplicated on its `delivery_id`, then its
  item is **re-read** with `tracker_fetch_item`: nothing of the delivery but the key is trusted. The
  event goes to the organisation's project that holds the item, or its only project on that tracker.
  A sender that signs its deliveries with a bearer token in `Authorization` (a bot service's JWT) is
  verified by the server that declares `webhook: {path, forward_authorization: true}`
  ([ADR 0198](adr/0198-a-plugin-server-may-verify-its-sender-s-bearer-token.md)): that header then reaches
  its `tracker_parse_event`, and no other server's; the platform neither logs nor stores it.
- **Polling.** `list_candidates` is the profile's `tracker_list_candidates`, read by the tracker
  reconciliation like any external tracker's, for systems that send no events.
- **Fakes.** Under `TRANIBOR_FAKES=1` a plugin tracker is built as itself and talks to
  `FakePluginTrackerServer` (`tranibor_adapters.fakes.plugin_tracker`), an in-memory server of the
  profile with the same replay rules.

## Profiles a plugin declares

> **Status (S86-04): declared, checked and served.** A profile entry in an agent's `mcp_servers` opens the
> instances that implement it (see [Calling a profile](#calling-a-profile)). What makes instances from one
> server (S86-03) is not part of this.

A plugin may declare **profiles** ([ADR 0224](adr/0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md)):
named contracts of tools that several plugin servers, of that plugin or of others, may implement, and that an
agent may call by profile instead of by connector. The core keeps its own [tracker profile](#the-tracker-profile);
a profile a plugin declares is a family beside it, and the core never reads what one means (ADR 0181).

- **Declare** it in `contents.profiles: [profiles/<name>.yaml]`, a file that matches
  `plugin-profile.schema.json`: `name` (`^[a-z][a-z0-9-]{0,31}$`), an integer `version`, a `description`,
  `tools` (each with `name`, `access`, `input` and `output`, and optionally `human_approval` and
  `platform_arguments` as a floor) and the `$defs` its schemas point to. Its identity is
  `<plugin>/<name>@<version>`; a breaking change is a new version, and both may be served.
- **The schema subset.** `input` and `output` use only `type`, `properties`, `required`,
  `additionalProperties`, `items`, `enum` and `const` (scalars), `minimum`, `maximum`, `minLength`,
  `maxLength`, `pattern`, `format` (`date-time`, `date`, `time`, `uri`, `email`, `uuid`), `$ref` to a
  local `#/$defs/<name>` (no cycle), `description` and `title`. Anything else (`oneOf`, `anyOf`,
  `allOf`, `not`, `if`, `patternProperties`, `prefixItems`) is refused by the schema, so that comparing a
  server with the profile never has to guess. The comparison itself (a schema A is accepted by B when
  every instance valid under A is valid under B) is written in the schema's `description`.
- **Implement** it with `implements: [<plugin>/<name>@<version>]` in a server file, beside or instead of
  `tracker`. The plugin that declares the profile must be among the implementing plugin's
  `requires.plugins`, or be the same plugin; the server declares every tool with the same access, a
  governance never weaker and compatible schemas (see [Checking a server against a
  profile](#checking-a-server-against-a-profile)).
- **Call** it with `mcp_servers: [{profile: <plugin>/<name>@<version>, tools: [...]}]` in an agent: the
  entry names a `connector` or a `profile`, never both, and a profile entry takes no `identity`. The
  tools it lists are tools of the profile, resolved at run start (see [Calling a profile](#calling-a-profile)).

### Calling a profile

At run start (and wherever the agent's tools are listed: its access, a session, the conversation's needs)
an entry `{profile, tools}` resolves to **every connector of the organisation whose plugin server
`implements` the profile and that the project may use**, through the same path as a connector named in an
entry: the connector's availability for the project, its operation policy and the project's tightening, the
groups, approvals and argument constraints all apply to each instance, and an operation the server does not
declare stays refused.

- **Names.** Each instance brings its tools as `<instance>__<tool>`, so the model, the ledger
  (`mcp:<instance>`) and the audit line (`connector`) name the instance that answered.
- **Only the profile.** A server may serve more than the profile (`purge_notes` next to `list_notes`): only
  the profile's tools that the entry lists (patterns, as for a connector) are offered.
- **The cap.** One entry offers at most `TRANIBOR_BROKER_PROFILE_TOOL_CAP` tools (16 by default), in the
  profile's tool order then the instance's name, so that the same run offers the same tools. The tools left
  out are named in the run's journal (`profile.capped`) and in the agent's access (`refused`).
- **Unbound.** A profile no instance serves for the project (not installed, no connector implements it, none
  usable by the project) opens nothing; the run starts and its journal carries a `profile.unbound` line with
  the reason. `profile.` joins `gate.` and `memory.` as a prefix only the platform writes (so do `placement.` and
  `credential.`, the forge token the platform minted for a run and revoked at its end).
- **A tool of the same name** that an entry naming a connector already opens is kept as it is.

### Checking a server against a profile

`tranibor plugin validate <plugin> [--profiles-from <plugin or plugins folder>]...` loads a profile file
against `plugin-profile.schema.json` (the subset, a `$ref` that resolves, no cycle, a tool and a profile
declared once), then, for each server that `implements` a profile, proves:

| Rule | Refused when |
| --- | --- |
| Tools | the server does not declare a tool of the profile, or declares it with another `access`. |
| Governance | the profile says `human_approval: true` and the server does not; the server drops a `platform_arguments` entry of the profile. It may add either. |
| Input | the profile's `input` is not accepted by the server's `input_schema`: a bound tighter on the server, a property the server refuses, a field it requires that the profile leaves optional. The arguments the platform fills (`platform_arguments`) are not counted on the server's side. |
| Output | the server's `output_schema` is not accepted by the profile's `output`: a wider type, a missing required field, a looser bound or `format`. |
| Requires | the plugin that declares the profile is neither this plugin nor in its `requires.plugins`. |

The server's `input_schema` and `output_schema` are written in the same subset as the profile's, with
their own `$defs` at the root; a keyword outside the subset, or a tool without a schema, fails the check
rather than passes it (`output_schema` is new in `plugin-server.schema.json`, additive). The comparison
is sound and not complete: it refuses what it cannot show to be inside, and the message names the tool,
the direction and the path (`list_notes of notes/notes@1, input does not accept what the profile
accepts: /limit: maximum is 100 for the server but 200 for the profile`).

**`pattern` and `format` are compared as text, not by meaning.** A bound (`minimum`, `maxLength`...) is
compared by value, but a server's `pattern` or `format` must be **equal** to the profile's: a regex that
accepts the same strings written another way (`^[a-z][-a-z0-9]*$` for `^[a-z][a-z0-9-]*$`), a stricter one,
or a `format` another implies, is refused, though it may conform (the check is sound, not complete, and
never evaluates a regex). When a profile constrains a string with a `pattern` or a `format`, **copy the
profile's schema for that property into the server's `input_schema` and `output_schema`** instead of
rewriting it. The message says it: ``/tag: `pattern` is '...' for the server but '...' for the profile
(`pattern` is compared as written, not by meaning: copy the profile's)``. No richer comparison is planned.

The profile of another plugin is a file: pass its plugin directory (or a folder of them) with
`--profiles-from`. Without it the profile is not checked and validate says so. At install, the check runs
again against the profiles stored with the **installed** version of the plugin that declares them, so a
server proven against one version is refused if the organisation holds another that it does not keep. An
upgrade of the declaring plugin re-checks, in the same way, every installed server (of any plugin) that
`implements` one of its profiles, against the profiles of the version being installed and the range its
plugin `requires`. A server that no longer keeps one makes the upgrade a **409** whose detail and
`servers` extension name each server and why (`server `shelf/shelf`: ... /limit: maximum is 500 for the
server but 1000 for the profile`); nothing is written, and the same check runs when the upgrade waits
for a second approval. Move the server first (upgrade the implementing plugin to a version that keeps both the
installed and the new profile, or uninstall it), then upgrade the declaring plugin: a silent drift would break the
agents bound to the profile.

## Default plugins

A deployment lists plugins every organisation gets (`defaultPlugins`, the chart's
`global.plugins.defaultPlugins`, see [deployment](deployment.md#plugins)). The API installs them at
start-up in every organisation and in each organisation created later (after `POST /orgs` has answered,
in the background), idempotently, through the same checks; they are listed with `default: true` and `installed_by: null`. One the gate sends to a second
administrator (a server, a high-risk skill) is not installed by the platform: it waits in
`GET …/plugin-approvals` (`default: true`, no `requested_by`) until an administrator of the organisation
approves it — unless the entry says `preapproved: true`.

- **`preapproved: true`** is the operator's approval, given in the deployment's configuration and so
  through that configuration's own review. The reconcile installs the plugin and records
  `plugin.default.preapproved` in the audit trail, with the gate's reasons and `approved_by: deployment
  configuration`. The API takes no such flag: a person's install always waits for the second
  administrator, and without the flag a default plugin waits too.
- **Offline first.** A default of a declared source is taken from the offline directory when it holds a
  version inside the requested range — no network at start-up, the content digest the source published
  — and recorded under its declared source, which serves its upgrades.

### The built-in agents

The platform's own agents left the core (ADR 0093 §6, S43-09) for the open-source repository
[`graalsystems/tranibor-agents`](https://github.com/graalsystems/tranibor-agents):

| Plugin | What it ships |
|---|---|
| `software-delivery` | the 19 delivery agents (triage to the production go/no-go), the skill `madr-4` and ten generic skills (`test-first`, `code-review`…); it needs its extension |
| `netops` | `netops`, through the organisation's pfSense, Cilium and nginx connectors |
| `authoring` | `agent-drafter` (the agent draft of the console) and `knowledge-distiller` |
| `mcp-clients` | the six MCP clients of the Connect my assistant page (ChatGPT, Claude, Copilot, Cursor) |
| `requests` | `brief-writer` (role `brief`) and `assistant` (role `deliver`), the agents of `default-request` (ADR 0110) |

They are published, signed, to `ghcr.io/graalsystems/tranibor-agents/<plugin>:<version>` with the
index `oci://ghcr.io/graalsystems/tranibor-agents/index:latest`. The core ships their archives
offline in `plugins/offline/`, pinned by `plugins.lock` (`make plugins-lock` refreshes them, with the
network, from that index whatever the lock's `index:` line says; `make plugins-check` checks them
without), and the API image copies them to
`/opt/choregos/plugins`. The chart installs all five by default; the first four pre-approved (`madr-4` links to
adr.github.io and is rated high risk), `requests` needing no second administrator.

A refresh verifies each artifact's keyless signature with **cosign v3** (written against v3.1.3): the
source signs v3 bundles, which cosign v2 does not find (`no signatures found`), and the tool refuses an
older binary before pulling anything (`make plugins-lock COSIGN=<path>` names one that is not on the
`PATH`).
Without `--plugin`, it pulls every locked plugin again at its version, and stops on one the index no
longer offers; `--plugin <name>@<version>` moves only the plugins it names. Moving a plugin changes
its agents' documents, so organisations that installed them are offered the update.

The **agent catalogue** (`/orgs/{org}/agent-catalogue`, the console's catalogue page) is a view over
plugins: the deployment's offline directory (`global.plugins.offline`) over the plugins the image ships,
the deployment's winning on a plugin both hold, each replaced by the version the organisation installed. A
directory that holds only a deployment's private plugins adds them; it does not take away the agents the
core's workflows name (#1464). Installing an
entry from it installs that one agent (and its skills) with its plugin's provenance,
`plugin:<plugin>/<slug>@<version>`, as the plugin itself would; a template's `catalogue:<slug>` and a
workflow that names an agent resolve through the same view. Organisations that installed catalogue
agents before S43-09 had their provenance rewritten by a migration, and an `org_plugins` row recorded
for each plugin they held agents of, so upgrades keep reaching them.

The full reference of the commands is in [the CLI reference](cli.md#tranibor-plugin).

## Sources and trust

A deployment declares where plugins come from in the file `TRANIBOR_PLUGINS_CONFIG` names (the chart
writes it from its `global.plugins` values, [deployment](deployment.md#plugins)):

```yaml
sources:
  - name: tranibor
    index: oci://ghcr.io/graalsystems/tranibor-agents/index:latest   # or https://…/index.yaml
    trust:                      # a keyless signer, regular expressions matched whole…
      identity: https://github\.com/graalsystems/tranibor-agents/\.github/workflows/publish\.yml@refs/heads/main
      issuer: https://token\.actions\.githubusercontent\.com
      # key: /etc/tranibor/plugins/tranibor.pub   # …or a public key cosign reads
      # tlog: false             # only for a key whose signatures never reached Rekor
    egress: [registry.acme.example]   # hosts beyond the index's own
defaultPlugins:
  - {source: tranibor, name: servicenow, version: "^0.1"}
  - {source: tranibor, name: software-delivery, version: "^1.0", preapproved: true}
offline: /opt/choregos/plugins  # or TRANIBOR_PLUGINS_OFFLINE; both, and different: the API does not start
```

Every source has a trust policy; there is no unsigned source. `GET /orgs/{org}/plugin-sources` lists
the sources, the offline directory as the source `offline`, each with what its index offers and
whether this core is inside each version's `core` range. A source whose index cannot be read is listed
with the reason.

The house assistant `ask` is the one plugin that does not depend on your `offline` directory: the core ships it
in the image (its plugin directory, `TRANIBOR_PLUGINS_BUNDLED` to point elsewhere) and installs it in every organisation from
there when your directory does not carry it (your copy wins when it does). The same lock and digest checks apply.
Unlike other plugins, an `ask` left as the platform installed it is upgraded to the version you supply at the next
start (same major version, never a downgrade); an administrator holds a version with `hold: true` on `POST /plugins/ask/upgrade` (ADR 0352).

### What a fetch checks

A fetch (`tranibor_api.services.plugin_sources.fetch_plugin`, which install and upgrade call) refuses
at the first failed check, naming it:

| check | refuses |
|---|---|
| `version` / `not_found` | a plugin the index does not offer, or no version inside the requested range |
| `core` | every matching version requires another core (the index's `core`, then the manifest's) |
| `signature` | an OCI release whose manifest carries no signature by the source's identity and issuer (or key); an `oci://` index that is not signed so; a git release from an unsigned `https://` index |
| `git_ref` | a git release that is not pinned to a 40-hex commit (the index schema refuses it too) |
| `digest` | fetched files whose canonical-tar digest differs from the index's |
| `lock` | an offline plugin that differs from `plugins.lock`, or is not in it |
| `content` | a file the loader refuses, or a manifest whose name or version is not the index's |
| `fetch` | a host that did not answer, or that the egress policy refuses |

- **OCI.** A plugin is an artifact with one layer of type `application/vnd.choregos.plugin.v1.tar+gzip`
  (the `pack` output); an `oci://` index is an artifact with one layer of type
  `application/vnd.choregos.plugin-index.v1+yaml`. Cosign verifies the manifest digest, as for hosted
  images (ADR 0080 §8); the layer's bytes are checked against the manifest, then the content digest
  against the index. Publish with `oras push <ref> plugin.tar.gz:application/vnd.choregos.plugin.v1.tar+gzip`
  then `cosign sign <ref>@<digest>`.
- **Git.** A git commit carries no cosign signature, so a git release is trusted through its index: it
  is fetched only from an `oci://` index that verified. Only `github.com` and `gitlab.com` are fetched
  (the skill import's tarball fetcher).
- **Offline.** Plugins as directories or `.tar.gz` directly in the directory, trusted by their presence
  in the image. With a `plugins.lock` (`plugins: {name: {version, digest}}`, other keys ignored), each
  must be in it with that digest, when the index is read and again when the plugin is fetched.

### Egress

Sources are the operator's, not an organisation's, so their fetches are not checked against an
organisation's allowlist. They go through the guarded transport (ADR 0066) under a policy that opens the
index's host, the hosts `egress` lists, the blob storage of `ghcr.io` and Docker Hub, and GitHub or
GitLab for a git release, all still bounded by the deployment's ceiling (`TRANIBOR_EGRESS_CEILING`) and
mode. An index that names an artifact on another host reaches it only when that host is in `egress`.

### Turning the second approval off (ADR 0322)

The second administrator is the deployment's choice. `TRANIBOR_PLUGIN_SECOND_APPROVAL` (chart:
`global.plugins.secondApproval`) is `true` by default: nothing changes. Set to `false`, an install or upgrade by
any caller allowed to administer plugins (a person's session or an API token) is never held at 202
`pending_approval`, for any plugin: it brings a server or a `high` skill, `approval.single` lists it or not. The
signature, trust, digest and every other check stay. Each such install writes `plugin.approval.waived`
(`approval: deployment`, the reasons, the source) before `plugin.install` / `plugin.upgrade`, which carry
`approval: deployment`. A request already pending stays listed, and turning the switch off applies nothing by
itself; but its requester may then approve it alone (`plugin.approve` carries `approval: deployment`).
`GET /orgs/{org}/plugin-approvals` says so in `approve_own`: `deployment` with the setting off, `sole_admin` when
the caller is the organisation's only administrator, null when another administrator approves; the console words
its note under the caller's own request, and the section's title, from it.

A pending request is superseded once it no longer moves anything: an install when the plugin is installed
meanwhile, an upgrade when the organisation already runs its version or a later one, and any request when a newer
one is recorded for the same plugin. It leaves `GET /orgs/{org}/plugin-approvals` and the console, an approval of
it answers 409, and the row is kept as `superseded` with a `plugin.approval.superseded` audit row. A request
recorded before this rule is left out of the list too, without a write.

### The supply-chain gate

Once fetched, `assess_plugin` applies the rest of ADR 0050's gate. Each of its skills is assessed like
an imported skill, and a plugin that brings a server or a `high` skill needs a second administrator's
approval (an install or upgrade answers 202 until it is given, see
[Installing into an organisation](#installing-into-an-organisation)). That approval is the skill's
review: once given, the plugin's skills are installed approved, a high-risk one included, with their
assessment recorded.

