---
id: connector.memory.ecphoria
title: Connect Ecphoria, the platform's memory
applies_to: {connector: memory/ecphoria}
audience: operator
version: 1
reviewed: 2026-10-16
egress: []
fields:
  base_url: "Ecphoria's address, for example http://ecphoria.<namespace>.svc:8432"
  tenant: "the Ecphoria tenant a project writes to"
  read_timeout_ms: "how long a read may take before the run goes on without memory"
  token: "Ecphoria's token, typed once"
---

## Before you start

- A running Ecphoria. The chart can deploy one (`global.memory.embedded: true`) or point at yours
  (`global.memory.url`, `global.memory.tokenSecret`).
- Memory is optional: without it the platform falls back to the `lexical` memory, with no service.
- Reads have a bounded timeout (2 s by default, `TRANIBOR_MEMORY_READ_TIMEOUT_MS` for the deployment's
  memory): a slow memory never blocks a stage, it gives an empty context pack. Ecphoria embeds the query
  through the model gateway before it searches, so a read takes about a second; a timeout under that
  leaves every run without memory. Writes are governed: the orchestrator writes, the agent proposes.
- A stage reads the kinds of its role first (`plan`: decisions and conventions; `review`: incidents,
  hotspots and decisions); a memory that holds none of them is read again without that filter, so a
  memory of findings and ticket summaries still feeds every stage.
- The memory loop (every 15 minutes) sends what changed since its previous pass: closed work items,
  open findings, ended deployments and failed runs touched since then. Its first pass, and a requested
  re-import, send everything again.

## At Ecphoria

Create or choose the **tenant** each project writes to, and a token if Ecphoria requires one. Ecphoria's
own documentation is the reference for that; this repository does not describe it.

## Permissions

The token must be able to read and write memories of the tenant and create tenants if the platform is to
create one per project.

## In Tranibor

Usually the chart's `global.memory.*` values. To declare it on a project: Connectors, **Memory**, type
**Ecphoria**, `base_url`, `tenant`, optionally `read_timeout_ms`, and `token` in the password field.

## Test it

Press **Test**: it calls Ecphoria's `/health` for the tenant and shows its status. Afterwards, the project's
**Memory** page says whether its runs read the memory: a failed read turns its health to failing with why
(a timeout names how long it waited), and the inbox lists it beside a memory loop whose last cycle failed.

## When it fails

- `ok: false` with an error: the address is unreachable from the API, or the token is refused.
- Runs start with an empty memory (the project's memory page counts the runs it fed): the read hit the
  timeout. A step waits for its memory at least 10 s (the policy's `memory.read_timeout_ms` x 10 when
  that is longer) and asks a second time before it goes on without it, so runs that start together and
  queue behind each other's reads still get theirs; a failure recorded after that is a slow or down
  Ecphoria, not a burst. The connection's `read_timeout_ms` (or `TRANIBOR_MEMORY_READ_TIMEOUT_MS`) bounds
  the other reads.
- `401` on writes: the token lacks write rights.
