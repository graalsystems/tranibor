---
title: Package agents as a plugin
description: Bundle agents, skills, templates and their checks in one versioned package, validate it with the CLI, and install it in an organisation.
sidebar_position: 3
---

# Package agents as a plugin

Your release-notes agent works well in `billing-api`; the payments team wants it too, in its own
organisation. A **plugin** packages agents and what they need (skills, project templates, evals,
setup procedures, MCP servers) in one versioned, digest-identified package that any Tranibor
organisation can install.

**What you will be able to do:** lay out a plugin, validate and pack it with the CLI, publish it in a
source your instance trusts, and install, upgrade or uninstall it in an organisation.

**Before you start:**

- the [CLI](../cli/install.md); `tranibor plugin` works offline, no instance needed;
- an agent and a skill you want to share ([Build an agent](agents.md), [Write a skill](skills.md));
- to install: an organisation administrator, and a plugin source your operator declared.

## 1. Lay it out

```text
billing-team/
├── plugin.yaml
├── agents/release-notes.yaml
└── skills/release-notes-style/SKILL.md
```

The manifest says what the plugin is and exactly which files it ships. Nothing else in the folder is
read, validated or packed:

```yaml title="billing-team/plugin.yaml"
apiVersion: tranibor/v1
kind: Plugin
metadata:
  name: billing-team
  version: 1.0.0
  publisher: ACME billing team
  license: Apache-2.0
  description: The billing team's release-notes writer and its style guide.
  core: ">=0.25.0"
requires:
  plugins: []
  connectors: {}
contents:
  agents: [agents/release-notes.yaml]
  skills: [skills/release-notes-style]
```

`metadata.version` is semver and a published version never changes; `core` is the range of Tranibor
versions the plugin was checked against. `contents` may also list `templates`, `evals`, `procedures`,
`servers` and `matrix_cases`.

A setup procedure for a server applies to `connector: mcp/<plugin>` or `mcp/<server>`: the console shows
it on that server's connector, and the site publishes it under [Connector setup](../connectors/index.md).

A plugin whose trade needs code inside the platform (its gates, its step effects, its connector types)
names that code's extension in `requires.extensions`, by the name of its `tranibor.plugins` entry point:
`requires: { extensions: [software-delivery] }` for the `software-delivery` plugin. A deployment that has
not installed the extension refuses the plugin, naming it ([Plugins, extensions and
editions](plugins-and-trades.md)).

An agent is a catalogue entry: what the catalogue shows (`catalogue`) and the agent itself (`agent`,
the same keys as when you [create one](agents.md#1-create-the-agent)):

```yaml title="billing-team/agents/release-notes.yaml"
catalogue:
  version: 1
  role: release_notes
  summary: Drafts the release notes of a change in the team's style.
agent:
  slug: release-notes
  display_name: Release notes writer
  description: Drafts the release notes of a change from its ticket.
  spec:
    instructions: |
      Write the release notes of {{ ticket.title }}. Follow the release-notes-style skill.
      Write them to release_notes.
    model: profile:standard
    runtime: { kind: prompt }
    limits: { max_turns: 20, max_minutes: 10 }
    skills:
      - { slug: release-notes-style }
```

A skill is a folder with its `SKILL.md`, as in [Write a skill](skills.md):

```markdown title="billing-team/skills/release-notes-style/SKILL.md"
---
name: release-notes-style
description: How the billing team writes release notes. Use it whenever you write or review release notes.
---

# Release notes, the billing team's way

- One line per change, in the imperative: "Add credit notes", not "Added".
- The ticket in brackets at the end: `(FIN-42)`.
- Breaking changes first, under a "Breaking" heading.
```

### Schedules and triggers a template brings

A template may also ship what opens work items by itself. A project born of it has them without anyone
writing its configuration; this is how an app with many customers gets its weekly pass and reads each
customer's mailbox. In the template's `manifest.yaml`:

```yaml
defaults:
  workflows: [./workflows/request.yaml, ./workflows/invoice-check.yaml]
  schedules:
    - name: invoices
      cron: "0 8 * * mon"          # written in the customer's time zone when an app is installed
      title: "Unpaid invoices, {window}"
      workflow: invoice-check
      skip_while_open: true
  triggers:
    - name: mail
      connector: mailbox           # the name the workflows call it
      title: "Mail · {/from/name}"
      fields: { name: /from/name, email: /from/email, subject: /subject, text: /text }
      workflow: request
      when_open: append            # an answer joins the work item still open
```

Each entry has the fields the project's configuration gives it. The differences:

- a trigger names a `connector`. One with a URL has a token made for one project, so a template cannot
  ship it, and `auth` and `responsible` are not said;
- a `workflow` is one the template ships;
- a mailbox is read only when its connector is **reserved to the project**: each customer reads its own.
  In the project of an app's customer, a chat connector's events are taken only from a connector reserved
  to that project;
- a request that creates a project with its own `schedules` or `triggers` keeps its own.

An update of an app moves them with the version, by name: added, changed and removed as the new version
says, and put back when you go back. One you changed or removed by hand in a customer's project stops that
customer's update, named `schedule:<name>` or `trigger:<name>`, before anything is written. One you added
under another name is left. This holds too for one you added by hand under the same name before the
template shipped it: remove yours, or make it say the same, then update.

`validate` refuses a workflow the template does not ship, a cron the scheduler cannot read (a step is
written `*/n`, only days have names, Sunday is `0`), two entries of one name, and warns of a trigger that
says no `when_open`. It also refuses, in a workflow, an app or a template, a key with nothing after it:
`{ title: When, and why }` is two keys for YAML.

## 2. Validate and pack it

```bash
tranibor plugin validate billing-team/
tranibor plugin pack billing-team/ -o billing-team-1.0.0.tar.gz
```

**What you should see:** `✓ billing-team 1.0.0 sha256:…`. The **content digest** identifies the plugin:
the same declared files always give the same digest and the same archive, whatever their dates or
permissions on disk.

`validate` reports every problem with its file: a path that leaves the folder or goes through a
symbolic link, a manifest key it does not know, an agent without `catalogue.role`, a skill folder with
no `SKILL.md`, a template, eval or server that does not match its schema. It also warns, without
refusing, about an agent that reads a knowledge base the plugin does not ship.

## 3. Publish it in a source

Your instance installs plugins only from the **sources** its operator declared, each with how it is
trusted (a signature identity, a key, or an offline directory). A source is an index of plugins,
published in an OCI registry or a git repository pinned to a commit. Write the index for a folder of
plugins:

```bash
tranibor plugin index plugins/ -o index.yaml --oci-repository ghcr.io/acme/tranibor-plugins
```

or, for plugins read from a git repository at an exact commit (a branch or a tag is refused, it can
move):

```bash
tranibor plugin index plugins/ -o index.yaml --git-url https://github.com/acme/agents \
  --git-commit 0123456789abcdef0123456789abcdef01234567 --git-path plugins
```

Declaring the source and its trust is your operator's part:
[plugin sources](../../plugins.md#sources-and-trust).

## 4. Install it in an organisation

**In the console:** sidebar **Plugins** lists every plugin: what is installed, what each source offers,
and the requests waiting for a second administrator (a filter shows them). Open a plugin to install it at
a version; several ticked plugins can also be installed, upgraded or uninstalled together.

**By API:**

```bash
curl -s "$TRANIBOR_API_URL/api/v1/orgs/acme/plugins/install" -H "Authorization: Bearer $TRANIBOR_TOKEN" \
  -H 'Content-Type: application/json' -d '{"source": "acme", "name": "billing-team", "version": "^1"}'
```

Before anything is written, every agent is validated as if created by hand, every skill passes the
skill checks, every eval suite is played and must pass. Any refusal leaves the organisation unchanged
(a `422` naming the check).

**What you should see:** the agent `release-notes` and the skill `release-notes-style` in the
organisation's library, marked as installed by the plugin; a project can now use the agent in a
workflow.

A plugin that brings an MCP server, or a skill rated high risk, **waits for a second administrator**:
the answer is `202` with `"status": "pending_approval"` and the reasons; another administrator approves
it in **Plugins**.

## Upgrade and uninstall

- **Upgrade** publishes the next version of an agent or a skill only when its text changed. One your
  organisation changed since is offered the update, never overwritten. Project pins do not move.
- **Uninstall** removes what the plugin installed and nobody changed or pins; the rest stays as the
  organisation's own, and the answer lists what was removed and what was kept.

## Profiles and providers

Some agents should not care which product sits behind their tools: a DNS steward works the same whether
the zone is hosted at OVHcloud or GoDaddy. Such a trade ships as several plugins:

- a **profile plugin**, for example `dns`: a **profile** (`dns/dns@1`, a named contract of tools such as
  `list_records`, `plan_changes` and `create_record`, with their schemas and the approvals they need at
  least), and everything that does not depend on the provider: the `dns-steward` agent, its skill, its
  template and its evals. It brings no server;
- one **provider plugin** per product, for example `dns-ovh` and `dns-godaddy`: an MCP server that
  implements the profile for that product, and the setup procedure of its credentials. It requires the
  profile plugin, and the platform checks at install that its server keeps the profile.

**To use them**, install the profile plugin, then one or more provider plugins. Each provider brings a
server, so its install waits for a second administrator. In the organisation:

- **Connectors › Plugins** shows each plugin's profiles and servers, and each server's **instances** with
  their state (`unconfigured`, `starting`, `ready`, `failing`). A profile's page
  (`/library/plugins/profile?name=dns/dns@1`) lists the servers that implement it and their instances.
- Each instance is an organisation connector: its page draws the form of the provider's settings, and the
  secrets are sealed when typed. An instance stays `unconfigured` until its form is complete.
- **Add instance** runs the same server again under another name, for a second account at the same
  provider (`dns-ovh-customer-b`); a second provider is another plugin's instance. Each instance has its
  own credentials, its own tool policies and approvals, and its own network access.
- An agent of the profile plugin names the profile, not a connector. In a run it sees the profile's tools
  on every instance the project may use, under the instance's name (`dns-ovh__list_records`,
  `dns-godaddy__list_records`), and each call is governed and journaled as a call to that instance. With
  no instance for the project, the run starts and its journal says `profile.unbound`.

Profiles need core 0.30.0 or later, named instances and their console pages 0.30.1 or later. To write a
profile or a provider of your own: [Write a generic MCP server](generic-mcp-servers.md).

## Go further

- Write a profile, or a provider's server for one: [Write a generic MCP server](generic-mcp-servers.md).
- A plugin can also ship a conversational assistant: [Ship an assistant in a plugin](assistants.md).
- A plugin can ship an app for the people of a customer: [your first app](../../apps.md).
- What a plugin is beside the core, an extension and an edition, and what each trade ships:
  [Plugins, extensions and editions](plugins-and-trades.md).
- The full plugin format, servers and trust:
  [plugins reference](../../plugins.md).
- [CLI reference](../cli/reference.md#tranibor-plugin) for every option of `tranibor plugin`.
