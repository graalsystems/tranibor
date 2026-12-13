# 0294 — Notices go through open providers, and each project routes its own

- **Status**: proposed, 2026-12-13; stream S94. The product owner decided on 2026-12-13 that the system is
  extensible to other providers (webhook, WhatsApp, custom), is configured per project, and that a project chooses
  among the organisation's connectors (§4)
- **Concerns**: `ConnectorTypeSpec` (`packages/adapters/src/tranibor_adapters/registry.py`), the offer and the order of
  [ADR 0246](0246-a-person-is-told-in-person-by-a-link.md) §4 as amended on 2026-12-13 (`services/personal_notices.py`,
  `routers/notice_channels.py`), `NotifyConfig` and `project.schema.json`, `send_courtesy` and `notification_target`
  (`apps/orchestrator/src/tranibor_orchestrator/activities/base.py`) and their callers, the webhook of
  `services/task_delivery.py`, `plugin-server.schema.json`. Builds on
  [ADR 0034](0034-connectors-by-capability.md),
  [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md) and
  [ADR 0224](0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md)

## Context

Three paths tell people something, and none can be extended without changing the core.

- **A person** is told through an outbox with retries (ADR 0246). Its channels are a closed list: `web_push`,
  `teams`, `slack`, `email`, written in the service, the contract and the console.
- **A project** is announced by `send_courtesy`: one attempt, a log line when it fails, nothing recorded. A project has
  one `notify` connector, because `connectors` is unique on (project, kind), and one target: `notify.emails`, or
  `notify.slack_channel`, or the literal `#choregos`. Every event goes there. Two of them are not the project's: an
  agent's monthly budget goes to whichever project ended a stage, and the memory report to the first one of its list.
  A finding's message carries up to 500 characters of its evidence to that channel.
- **An assistant's task** has its own closed list, with the only webhook of the platform, signed and retried.

An organisation that uses another tool waits for a release of the core, and a team cannot send its failures to one place
and its decisions to another.

## Decision

### 1. A provider is a connector type that says whom it can reach

`ConnectorTypeSpec` gains `notifies`, absent for a type that sends no notice:

| Field | Meaning |
|:--|:--|
| `person` | how a person is addressed: `email` (the address they sign in with), `account:<provider>` (their verified linked account) or `phone` (a verified number, §7); absent when it reaches no one person |
| `place` | the JSON schema of a target that is not a person: a Slack channel, a list of addresses; absent when there is none |
| `needs` | the secret without which it cannot send |

The notifier answers `sent`, or raises `NotReachable` (the next channel at once) or any other error (a retry).
`TeamsBotNotInstalledError` becomes the first `NotReachable`. Settings, secrets, egress and the check stay what
ADR 0034 made them, and the console draws its forms from them: it names no provider.

### 2. A channel is one of the organisation's connectors, not a word of the core

The offer becomes an ordered list of connector names, each of a type with `notifies.person`, and the platform's own
`web_push`. A member orders those names. Two relays or two bots can be offered side by side. The order by default is the
organisation's order. The migration turns a stored `teams`, `slack` or `email` into the connector that carried it; one
that nothing carried is dropped, since it reached nobody.

A project neither reorders nor mutes a member's channels: that notice is the person's.

### 3. A project declares destinations, and rules that choose among them

```yaml
notify:
  destinations:
    - { name: team,    connector: slack-acme, target: { channel: "#billing" } }
    - { name: on-call, connector: pager,      target: {} }
  rules:
    - { events: [work_item.decision_needed], to: [team] }
    - { events: ["finding.*"], min_severity: critical, to: [team, on-call] }
```

- The events are an open list that the core and the plugins declare: `work_item.decision_needed`,
  `work_item.decision_reminder`, `finding.recorded`, `finding.false_positives` from the core, the release train's
  from its plugin. A rule that names an event nobody declares is refused when it is saved.
- Every rule that matches applies; a destination receives one notice once, however many rules name it.
- An event no rule matches is sent nowhere and recorded as `unrouted`, which the project's page shows.
- `policy.findings.notify_severities` still decides whether a finding is an event at all; a rule only narrows.
- **The organisation's events are the organisation's.** `agent.budget` and `memory.report` follow the same destinations
  and rules, kept in the organisation's settings. They stop going through a project.

A project without `destinations` keeps today's behaviour: its `notify` connector and `slack_channel` or `emails` are read as
one destination, `default`, that takes every event. `#choregos` goes: a project that named no channel has no destination and
its page says so.

### 4. The organisation holds the connectors; a project chooses

A destination names an organisation connector available to the project (`all_projects`, or `selected_projects` with this
one). A project does not declare a provider, its host or its secret. **One exception: a webhook** (§5), whose URL a project
owner may give when its host is already on the organisation's egress allowlist. The platform mints its signing key and shows it once.

### 5. `notify/webhook`: one signed document

A `POST` of `notice-webhook.schema.json`, version 1: the notice's id, the event, the organisation, the project, the
severity, a title, the references and the link. The signature and its key are those of `task_delivery.py`, moved to one
module that both use: `X-Tranibor-Signature: t=<unix>,v1=<HMAC-SHA256 of "<t>.<body>">`, `Idempotency-Key` the notice's id.
The egress guard applies, a redirect is not followed, and only a 2xx is `sent`. It has a `place` and no `person`.

### 6. `notify`, a profile of the core that a plugin's server implements

A plugin server may declare `implements: [notify]`, beside `tracker`. ADR 0224 §1 refuses profiles in the core for trades
the core does not know; this one the core itself calls, as it calls `tracker`. Its tools are `notify_describe` (what §1's
`notifies` says), `notify_check` (the settings, without sending) and `notify_send` (a target and the notice, answering
`sent` or `not_reachable`). Instances, secrets, egress and review are a plugin's as they stand. No agent and no
conversation is offered these tools. A conformance suite, a fake and an example plugin ship with it.

### 7. WhatsApp is the first provider shipped as a plugin

It speaks to Meta's Cloud API directly. A third party in between is another plugin. It needs what the platform lacks: a **phone
number the member has proven** with a code sent to it, and their consent, both withdrawn from My account. That mechanism is
the core's, with its own ADR. A typed and unproven number is refused, for the reason ADR 0246 refuses a typed address.

### 8. One outbox, and the same promises

Project and organisation notices are rows written in the transaction of the act, delivered by the API's loop with the retries of
ADR 0246, one row per destination, with their state on the project's page. `send_courtesy` goes once its callers have moved.
An assistant's task deliveries move last, to the same providers and loop: they carry an artifact the person asked for, so
the content rule below does not apply to them. The approvals of
[ADR 0269](0269-a-pending-decision-reaches-the-person-where-they-work-and-is-never-decided-there.md) use these providers too.

What ADR 0246 promises a person holds for every notice: **references, a title and a link**, no evidence and no question;
`Withheld` in place of the title of a restricted item; no decision from a message; and a notice that cannot leave never fails the
act. A finding's message therefore loses its excerpt of evidence.

## Alternatives

| Alternative | For | Against | Verdict |
|:--|:--|:--|:--|
| Add each provider to the closed list | the least code now | a release and a contract change per tool, and no custom one | **Refused** |
| The webhook only, everything else behind it | covers most tools through a relay | it reaches a place and not a person, and each customer runs a relay | Kept as **one** provider, shipped first |
| A project declares its own connectors | a team is autonomous | secrets and hosts spread over projects, out of the administrator's sight | **Refused**, except the webhook of §4 |
| A Python entry point for providers | no server to run | third-party code inside the API process, with its secrets (ADR 0096) | **Refused** |
| A profile declared by a plugin (ADR 0224 §1) | no contract change | the core never reads what such a profile means, and here it is the caller | **Refused** |
| The first matching rule wins | simple to read | adding a rule above silences the one below | **Refused**: all that match, each destination once |
| Keep the evidence in project messages | more useful at a glance | it outlives the reader's access, in a third party's store | **Refused** (ADR 0246, ADR 0114 §6) |

## Consequences

- Contract changes under ADR 0001: the offer's shape, `NotifyConfig`, two schemas (the webhook, the `notify` profile), the
  project's notices. One table with row-level security, and a migration of the offers and orders: security paths, owed a human review.
- **What an upgrade changes for a project**: the finding's excerpt, the `#choregos` fallback, and the two organisation events,
  which go nowhere until an administrator gives them a destination. The release notes say the three.
- More can fail visibly: an `unrouted` or failed notice that was a log line is now on a page.
- A provider in a plugin costs a running server. The webhook needs none.

## Not proved

This record proves nothing; each story of S94 names its test. Unknown: whether Meta approves a message template that
says no more than "something waits for you"; its price per message; how many notices an hour an organisation's rules produce,
and so whether a destination needs a digest, which this record leaves out.
