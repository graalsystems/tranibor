---
title: Plugins, extensions and editions
description: Tell the core, a plugin, an extension and an edition apart, and know where the work of each trade lives.
sidebar_position: 6
---

# Plugins, extensions and editions

The core of Tranibor carries governed work for any trade, and names none. Everything that belongs to
one trade (software delivery, IT service management, documentation, HR, investment research) comes in
a **plugin**. There is one such unit, and no other: no "pack", no "module", no "trade kit".

**What you will be able to do:**

- tell the core, a plugin, an extension, an extension seam and an edition apart;
- decide whether what you build is a plugin with content only, or one that also needs an extension;
- know what moves out of the core for software delivery before 1.0.

## The words

| Term | What it is | Who ships it | How it gets in |
| :-- | :-- | :-- | :-- |
| **Core** | The platform: work items, workflows and their interpreter, gates, governed actions, decisions, agents and their runs, budgets, audit, and the five surfaces 1.0 freezes. It names no trade. | GRAAL.SYSTEMS, Apache 2.0 | The images and the chart |
| **Plugin** | The one unit a trade ships. Its **content** (`plugin.yaml`: agents, assistants, skills, templates with their workflows, evals, procedures, MCP servers) and, only when the trade needs code inside the platform, its **extension**. Both halves carry the plugin's name and version. | Anyone | Content: an organisation administrator installs it (**Plugins** in the sidebar). Extension: the operator installs it in the images. |
| **First-party plugin** | A plugin GRAAL.SYSTEMS publishes. Same formats, same entry point, same checks, same seams. It has no access another plugin lacks. | GRAAL.SYSTEMS | As any plugin |
| **Extension** | Python code loaded at start-up by the API and the workers, from the `tranibor.plugins` entry point (the former group is read too until 0.32.0). It is the code half of a plugin, or code that is no trade at all (an edition, an in-house connector). | The plugin's or edition's publisher | A distribution installed in the images |
| **Extension seam** | A named interface of the core that an extension calls when it loads, for example `tranibor_adapters.register` (a connector type), `effects.declare_effect` (an effect of a governed action), `extensions.declare_router` (routes), `edition.declare`. | The core | Part of the core; frozen at 1.0 |
| **Edition** | Which platform runs: community or enterprise. An edition changes what the platform allows (several organisations, sign-in, isolation), never what work it does. | Community: the core. Enterprise: GRAAL.SYSTEMS, from a separate repository | The enterprise edition is an extension that calls `edition.declare` |

So: the **enterprise edition is not a plugin**. It uses the same entry point and seams as a plugin's
extension, but it brings no trade. And a **first-party plugin is not part of the core**: if the core
needed something only a first-party plugin could reach, that would be a missing seam, and the fix is
the seam.

## What goes in which half

Most plugins are content only. A plugin needs an extension only when its trade must run code inside
the platform's own processes.

| A plugin declares | In its content | In its extension |
| :-- | :-- | :-- |
| Agents, assistants, skills, evals | yes | |
| Templates, with their workflows and knowledge bases | yes | |
| Setup procedures for its connectors | yes | |
| Tools of an outside system | an MCP server (an image pinned by digest), governed tool by tool | |
| A connector type (a tracker, a directory, a market data feed) | an MCP server that implements the tracker profile | a connector type, through `tranibor_adapters.register`; a kind every project's adapters hold (a source control, a CI), through `declare_adapter_slot` (ADR 0181, round D) |
| Effects of a governed action | | `effects.declare_effect`, `planned_effects.declare_planned_effect` |
| Its own tables, its own routes | | the `tranibor.migrations` entry point, `extensions.declare_router` |
| Gates and the facts they read | | `gates.gate` and `gates.context_provider`, with its `judged` hook ([ADR 0181](../../adr/0181-the-contracts-speak-no-trade.md), rounds C0 and C2) |
| Step effects for `does:` | | `step_effects.step_effect` (ADR 0181, round C0) |
| Inbound event types, finding types, memory kinds, stage roles | | `INBOUND_EVENT_TYPES`, `FINDING_TYPES`, `MEMORY_KINDS` of `tranibor_contracts`, `stage_roles.declare_stage_roles` (ADR 0181, round C0) |
| Durable code of its own (a release train) | | Temporal workflows, activities and provisioning steps, through `worker_parts.declare_worker_parts`, and the transitions it carries (`via:`), through `carriers.declare_carrier` (ADR 0181, round D) |
| Readiness items, and what follows an inbound event | | `extensions.declare_readiness_item`, `extensions.declare_inbound_hook` (ADR 0181, round D) |

A deterministic job step runs an image the operator allows (`TRANIBOR_JOB_IMAGES`); a plugin's template
names it.

## One example per trade

- **Software delivery**: `software-delivery`, a first-party plugin with both
  halves. Its content is published today: the delivery agents (triage to the production go/no-go) and
  the `madr-4` skill. Its extension, `tranibor-software-delivery` in `plugins/software-delivery/` of the
  core's repository, which the published images install, holds the twelve gates that read a diff or a
  CI (`ci_green`, `diff_size_max`, `scope_respected` …) and the context provider that reads the diff and
  the checks for them, the step effects `open_pr` and `merge_pr`, the `scm.*`, `ci.*` and `cd.*` event
  types, the finding types `bug`, `perf`, `tech-debt` and `flaky-test`, the source control, CI and CD
  connector types (GitHub, GitLab, Azure Repos; Tekton, GitLab CI, GitHub Actions, Jenkins, Azure
  Pipelines; Argo CD) and the activities that open and merge a pull request, the release train (its
  workflow, activities, routes, series and the DORA figures), the stage roles `fix_ci`,
  `address_review`, `release_notes` and `verify_prod` with their playbooks, the policy's and the
  organisation ceiling's diff bounds (`delivery.scope`), and `make demo`. By 1.0 it also holds the repository templates.
- **IT service management**: `servicenow`. Content only: an ITSM triage agent, its skill, and an MCP
  server that implements the tracker profile, so a project's tickets live in ServiceNow and every write
  the agent makes is a governed operation of that server. Its governed path was run end to end on a real
  instance on the dev cluster (S80-20); `docs/plugins.md` says what that proves and what it does not.
- **Documentation**: a plugin with content only: a drafting agent, a skill with the house style, a
  template whose workflow goes draft, review, publish. It uses the core's own gates (`outputs_present`,
  `output_schema`) and a person's review. It would need an extension only to add a gate of its own.
- **HR**: the joiners and leavers workflows (today the core's `joiners-leavers` template). Content
  only: two coordinator agents, two skills, two workflows whose every write to the directory, the device
  fleet, the carrier or the badge readers is a governed action on the organisation's connectors.
- **Investment research**: `investment-research`, a first-party plugin with both halves. Content: the
  campaign template, two agents, two skills, their evals and the setup procedures of its connectors.
  Extension: the `marketdata` connector family, the distribution `tranibor-investment-research` in
  `plugins/investment-research/` of the core's repository, which the published images install. Its
  template's deterministic steps run `tranibor-quant` in the plugin's job image,
  `tranibor-investment-research`, which each release builds FROM its own runner image.
- **Procurement**: `procurement`, planned ([ADR 0202](../../adr/0202-procurement-is-a-plugin-whose-code-half-is-a-job-image.md),
  stream S85), a first-party plugin with a code half and no extension. Content: a template that compares
  the supplier offers a person hands a work item, two agents that never compute, their skills and
  evals, later an MCP server for the organisation's purchasing system. Code: the distribution
  `tranibor-procurement`, whose only product is the command its deterministic steps run, in the
  plugin's job image: it extracts the text of the files, computes every number a memo may quote, and
  registers nothing with the platform. It uses the core's own gates (`numbers_measured`,
  `evidence_facts`, `output_schema`). [A trade end to end](a-trade-end-to-end.md) walks its journey on the
  local install.

## What changes before 1.0

The project lead decided on 2026-11-19 ([ADR 0181](../../adr/0181-the-contracts-speak-no-trade.md),
option D) that the core's contracts and frozen surfaces speak no trade, and that software delivery is a
first-party plugin like any other, in its own distribution, before 1.0.

| Today in the core | By 1.0 |
| :-- | :-- |
| The roles `developer` and `release_captain` | `contributor` and `approver`, in the core: done (S83-03) |
| `pr_url` on a work item and a step's result, `repository` fields | `links`, with `rel: change_request`; `workspace`: done (S83-03) |
| The twelve gates that read a diff or a CI | `software-delivery`'s extension, under the same names: done (S83-04a, `plugins/software-delivery/`) |
| `does: open_pr` and `merge_pr` | `software-delivery`, under the same names: done (S83-04b) |
| The `scm.*`, `ci.*`, `cd.*` events, the finding types `bug`, `perf`, `tech-debt`, `flaky-test`, the memory kinds `flaky_test` and `hotspot`, the connector kinds `scm`, `ci`, `cd`, the release train's `tranibor.release.*` events and statuses | `software-delivery`, under the same names: done, only its extension declares them (S83-04c, S83-04f, S83-04r). A stored value is still read without it. Without it, the GitHub, GitLab and Azure DevOps webhooks deliver no pull request or pipeline event |
| The release train, its routes and the DORA figures | `software-delivery`: its routes are outside the frozen REST set (S83-04d), its code is the extension's: done (S83-05) |
| The source control, CI and CD connectors, their fakes and webhooks, the pull request's activities | `software-delivery`'s extension, under the same kinds, types, paths and activity names: done (S83-05i, S83-05j). The GitHub App and the GitHub and GitLab webhooks stay the core's: they serve its trackers too |
| The core's suite needs the plugin | the core runs without it (the `core-without-plugins` jobs); the software delivery tests are the plugin's, on a shared test kit: 91 core test files still drive a delivery workflow (S83-05l) |
| The repository templates | `software-delivery`'s content |
| `packages/ontology` | removed |
| The `quant` command and the investment template | `investment-research`: done (S83-07) |
| The `marketdata` connectors | `investment-research`'s extension: done (S83-08) |

Gate names, event types and effect names do not change: stored workflows and subscribers keep working
once the plugin is installed. The renamed names (the roles and role groups, the REST fields, the
`delivery` sections, the enumeration values the plugin now declares) left the core in 0.29.0, all at once:
the project lead closed every window early on 2026-11-23. A former name is refused where it is sent; the
platform still reads it only from what it recorded or stored and cannot rewrite (a stored workflow version,
a recorded history, a published plugin's policy), and writes it back under the new name.

## Go further

- [A trade end to end](a-trade-end-to-end.md): the purchasing journey, gate by gate, on the local install.
- [Package agents as a plugin](plugins.md): lay out, validate and install a plugin's content.
- [Writing a plugin](../../plugins.md), the reference of the format, and
  [Shipping a connector from outside this tree](../../development.md#shipping-a-connector-from-outside-this-tree)
  for an extension.
- [Concepts](../concepts.md#editions): the two editions.
