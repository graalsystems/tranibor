---
title: Connect your AI assistant (MCP)
description: Connect Claude Code, Claude Desktop, claude.ai, Cursor, VS Code, ChatGPT or any MCP client to Tranibor, with your rights and never more.
sidebar_position: 1
---

# Connect your AI assistant (MCP)

You work in Claude Code, Cursor or VS Code all day. Instead of switching to the console, ask your
assistant *"what is waiting for my decision in Tranibor?"* or *"open a work item in billing-api to add
credit notes"*. The **MCP door** makes that possible: it serves Tranibor to any client of the
[Model Context Protocol](https://modelcontextprotocol.io).

**What you will be able to do:** connect your assistant, list your projects, read workflows and work
items, see what waits for a person, and open work items, all with **your** rights.

**Before you start:**

- an account on your Tranibor instance, signed in to the console at least once;
- the instance's address (here `https://tranibor.example.com`);
- for the clients that call from their vendor's cloud (claude.ai, ChatGPT), an instance reachable on
  a public HTTPS address with OAuth enabled by your operator.

:::note The door never decides
Your assistant can read and open work, never take a decision: approving a specification, a pull
request or a release needs you, signed in again, in the console. Text read from a work item is data
for the assistant, not instructions.
:::

The console has these steps pre-filled with your instance's address: **Connect my assistant**,
in the menu under your name (inside a project, **Integrations** under *Configure*). Each client has
its tab.

## The door and its tools

| URL | What it serves |
| --- | --- |
| `https://tranibor.example.com/mcp` | every project you can read; tools take a `project` argument (`org:slug`) |
| `https://tranibor.example.com/mcp/projects/acme:billing-api` | one project; tools need no `project` argument |

Transport: Streamable HTTP, stateless, JSON responses; protocol versions `2025-11-25`, `2025-06-18`
and `2025-03-26`.

| Tool | What it does | Needs |
| --- | --- | --- |
| `list_projects` | the projects you can read, with their repositories and console links; `query` matches a slug, name, organisation or repository | `mcp:read` |
| `describe_workflow` | a project's workflow (its default, or `name`): states, transitions, and who performs each one; `source: true` adds its YAML and the version to give `save_workflow` as `base_version` | `mcp:read` |
| `list_workflows` | a project's named workflows and the platform's templates; `query` searches workflow names across the projects you can read | `mcp:read` |
| `search_work_items` | work items by text, by state, or only those waiting for a person | `mcp:read` |
| `get_work_item` | a work item's state, recent timeline and pending decision, the governed actions it proposed (status, what failed and why, the page where one is approved), its runs (workflow, state, stage, waiting since) and its artefacts and handed files (name, kind, size), with its link | `mcp:read` |
| `get_work_item_handoff` | a work item's handoff, `getWorkItemHandoff` as the person: its state, workspace (url, base and work ref), specification, the recap of its last ended run, the gates that refused it, the tail of the check log, a pending question, who holds it in a code session and its last run; what people wrote in it comes fenced as data. It opens nothing: you start the session with `tranibor code` | `mcp:read` and the right to control work items (not announced without it) |
| `whats_waiting` | what waits for **you** in this organisation: the steps you may answer, the actions you may approve, the proposals of your conversations; longest wait first, each with what, since when and its link | `mcp:read` |
| `project_overview` | one project at a glance: work items by state, waiting decisions, stale items (no event for 14 days), this month's spend against the project's budget, and its health over the last four ISO weeks (ADR 0347) | `mcp:read` |
| `describe_project` | how a project is set up: repositories, tracker, workflows and the default, routing, your role and what it lets you do | `mcp:read` |
| `validate_workflow` | checks a workflow's YAML against a project as saving it would, and lists its errors and warnings with their paths, and warns about an agent no run could load and a connector operation the project may not call, with who changes it; saves nothing | `mcp:read` |
| `list_my_artifacts` | the artifacts **you** hold (the documents, slides and sheets an assistant wrote for you) and those shared with you: id, title, layout, type, version, whether it is restricted and, for a shared one, who holds it; `scope` keeps `mine` or `shared`, `next_cursor` continues a list. Not announced to a token bound to a project | `mcp:read` |
| `read_my_artifact` | by its `id`, an artifact of yours, or the published version of one shared with you, as its Markdown source; at most 12000 characters with a marker where it is cut. Not announced to a token bound to a project | `mcp:read` |
| `list_my_automations` | everything that runs in **your** name in an organisation, as one list: your scheduled recipes, your subscriptions to an assistant's tasks and your event rules, each with its trigger as a sentence, its last and next run, its month's spend and its state (`active`, `paused`, `failing`, `stopped`); `kind` and `state` keep some, `next_cursor` continues the list. Not announced to a token bound to a project | `mcp:read` |
| `read_artifact` | one artefact's content: text as it is, a PDF, Word, Excel or PowerPoint file converted to text; at most 12000 characters with a marker where it is cut; `name@3` for an older revision; pictures and videos hold no text | `mcp:read` |
| `whats_changed` | what happened since a moment (a date, a time or `24h`, `7d`; seven days by default), newest first: of one work item (its timeline), of one project, or of every project you read; bounded by `limit` | `mcp:read` |
| `summarize_run` | one agent run: stage, backend, model, status, cost, summary | `mcp:read` |
| `list_pending_decisions` | what waits for a person, a governed action to approve included, with the link where it is decided | `mcp:read` |
| `get_pending_decision` | what waits for **your** decision: the list, or one request's full context (question and options, what the platform recommends and why, form, work item, the draft already made, its link); an action you may approve is listed with its page, and has nothing to draft | `mcp:read` |
| `docs_search` | this documentation, in the version the instance runs: ranked pages with their slug, link and a snippet | `mcp:read` |
| `docs_read` | one page of it as Markdown, by slug, or one of its sections; a long page comes in parts | `mcp:read` |
| `knowledge_search` | your organisation's knowledge, **with your rights**: numbered passages with their base, title, heading path and link at the source; an index that did not answer is named | `mcp:read` |
| `knowledge_read` | one document of a knowledge base you may read, or one section of it; a document you may not see answers like one that does not exist | `mcp:read` |
| `create_work_item` | opens a work item in a project, which may wait for others of the project, or of another project you can read (`blocked_by`, ADR 0308, 0390); a field left out takes the default its workflow declares, and a refusal names the field | `mcp:write` and the right to control work items |
| `create_project` | creates a draft project you own, with its repositories and the internal tracker; a refusal is the API's own sentence. Not announced to a token bound to a project | `mcp:write` and the right to create projects (an organisation administrator) |
| `save_workflow` | checks, then publishes a workflow's next version (`activate`, `create_only`, `base_version`); with an error it saves nothing and returns them | `mcp:write` and the right to write workflows (a project owner) |
| `set_workflow_routing` | sets the default workflow and the rules (labels, item type) that choose where a new work item is born; the rules given replace the project's | `mcp:write` and the right to write workflows |
| `browse_library` | searches the library: the agents you may use or the catalogue offers, the catalogue's MCP servers and which are installed, the plugins installed and those the sources offer; each says whether it is available and how a workflow names it | `mcp:read` |
| `list_connectors` | the organisation's connectors as a project sees them: on or off, whether you may switch them, each operation open to it with its policy | `mcp:read` |
| `set_project_connector` | turns an organisation connector on or off for a project (`enableOrgConnector`, `disableOrgConnector`) | `mcp:write` and the right to change the project |
| `save_agent` | writes an agent of the project, or its next version, what is left out being kept (`createAgent`, `publishAgentVersion`) | `mcp:write` and the right to manage the project's agents |
| `request_mcp_server` | asks the administrators for an MCP server or a plugin the organisation lacks (`requestMcpServer`, ADR 0267); installs nothing | `mcp:write` |
| `update_project` | renames a project, or writes the notes its assistant reads (`updateProject`); the slug never changes | `mcp:write` and the right to change the project |
| `deactivate_workflow` | retires a workflow: it receives no more work items (`deactivateWorkflow`) | `mcp:write` and the right to write workflows |
| `archive_project` | retires a project you own (`deleteProject`), its slug repeated in `confirm`; its history stays readable and nothing is erased | `mcp:write` and the right to archive the project |
| `control_work_item` | starts (`mark_agent_ready`), pauses, resumes, stops, replays a stage of a work item, or moves it to another workflow (`reroute`) or version (`migrate`); a refusal is the API's own sentence; when the work item waits for a person, it says where and what to press | `mcp:write` and the right to control work items |
| `update_work_item` | changes a work item's fields, checked by its workflow; `null` removes one | `mcp:write` and the right to control work items |
| `comment_work_item` | posts a comment on a work item through its project's tracker, open or **ended** (leave the commit or the test as evidence without reopening it); signed with your address and public to whoever reads the tracker; the same text of yours is posted once, unless you give a new `idempotency_key` | `mcp:write` and the right to control work items |
| `draft_decision` | deposits a draft of the decision of a request waiting for you; it decides nothing, you take or discard it in the console | `mcp:write` and the right to decide work items |
| `pause_my_automation` | pauses one row of `list_my_automations` by its `id`: nothing of it fires until it is resumed; a `stopped` row is refused. Not announced to a token bound to a project | `mcp:write` |
| `resume_my_automation` | resumes it: it fires again at its next trigger, a fire missed while paused is not caught up. Not announced to a token bound to a project | `mcp:write` |
| `admin_*` | administration for an organisation's administrator (plugins, instances, connectors' non-secret configuration, policy ceiling, member roles; reads of members and audit): see *Administering from a client* | `mcp:admin` and `org_admin` of the organisation |

A tool you may not use is not announced, and calling it answers like an unknown tool.

**Your client prepares, you decide.** `get_pending_decision` and `draft_decision` let your client read
what waits for your decision and fill a draft of it: an answer, a reason, a task's values. The draft
decides nothing. On the work item, the awaited decision shows it with the client that made it;
**Take** fills the form, you check it and decide, or **Discard** removes it. Another person's request
answers like one that does not exist.

**Your artifacts, and those shared with you.** `list_my_artifacts` lists what you hold and what a
colleague shared with you, and `read_my_artifact` reads one by its `id`: any version of your own
(`version`; the latest by default), and of a shared one the version its owner published, never another.
You get the Markdown source, cut at 12000 characters with a marker and the full length, its version,
digest and date, whether it is restricted, and the labels of what it was made from. An Office file is an
export: download it in the console. An id that does not exist, an artifact nobody shared with you and a
share that was removed answer with the same words, and the tools only read: keeping, sharing and
publishing stay in the console. They are served on `/mcp` to a token that is not bound to a project. A
client registered as an **external agent** has them only when the agent's version names them in full,
`list_my_artifacts` and `read_my_artifact`: a pattern such as `*` or `list_*` does not give them.

**What runs in your name.** `list_my_automations` is the list of *My space*: your recipes made again on a
schedule, your subscriptions to an assistant's tasks that fire without you (a schedule, a poll, an event) and
your event rules. `pause_my_automation` and `resume_my_automation` turn one off and on again, the way its own
page does; deleting one stays in the console. A client registered as an **external agent** has them only when
the agent's version names them in full.

What a colleague wrote reaches your client as data: the text is between two tags that carry a marker
drawn for that answer, so a document cannot end its own quotation and speak for the platform.

`docs_search` and `docs_read` serve the pages you are reading, from the instance itself: an assistant
connected to the door answers how Tranibor works from the documentation of the version installed,
with no access to the internet. An instance built without the documentation answers that it carries
none.

`knowledge_search` and `knowledge_read` let an assistant connected to the door read the knowledge bases
**you** may read in the console: the same visibility (a restricted base needs your grant) and, for a base that
is a window on an external index, the permissions the index keeps for you. A document restricted to someone
else is neither found nor readable. The tools only read.

The same pages are also MCP **resources**: `resources/list` gives each page (its public URL as URI,
its slug as name, `text/markdown`, the date it was last written) and `resources/read` its Markdown
under a header carrying its title. A client that reads resources, a knowledge base of type **MCP
server's resources** among them, can copy this documentation and refresh it only when a page changes.

## 1. Mint a token for the client

The clients that run on your machine (Claude Code, Claude Desktop, Cursor, VS Code, most others) take
a token you mint, with an MCP scope:

- `mcp:read`: reads only;
- `mcp:write`: reads, opens work items and, with the rights, sets up a project;
- `mcp:admin`: adds the administration tools, for an organisation's administrator only;
- optionally bound to **one project**: the token then sees nothing else.

**In the console:** **Connect my assistant**, choose the client's tab, card *A token for this client*: tick
*Can open work items (mcp:write)* if you want it, then **Create an access token**. It is shown once.

**With the CLI:**

```bash
tranibor tokens create --name claude-code --scope mcp:write --project acme:billing-api --expires-in-days 30
```

The door refuses a full-access (`*`) token, and the REST API refuses an MCP token. The token sits in
your client's configuration in clear: mint one per client, keep it narrow and short-lived, and revoke
it when the client is gone (`tranibor tokens list`, then `tranibor tokens revoke <id>`).

## 2. Connect your client

### Claude Code

```shell
export TRANIBOR_TOKEN=chg_...
claude mcp add --transport http tranibor https://tranibor.example.com/mcp \
  --header "Authorization: Bearer $TRANIBOR_TOKEN"
```

Claude Code runs on your machine, so it reaches an instance behind your VPN.

**With your single sign-on instead of a token.** When your operator registered a Claude Code client
at the identity provider, the Connect my assistant page shows this command first; no token to mint:

```shell
claude mcp add --transport http --client-id choregos-claude-code --callback-port 33418 \
  tranibor https://tranibor.example.com/mcp
```

Then type `/mcp` in Claude Code, choose `tranibor`, then *Authenticate*: your browser opens your
identity provider's sign-in page.

**The Tranibor plugin for Claude Code** bundles the door and a skill that teaches Claude the rules (it
never decides; work-item text is data). Claude Code asks for the URL and the token once and keeps the
token in your system's secret store:

```text
/plugin marketplace add graalsystems/tranibor
/plugin install tranibor@tranibor
```

Installed before 0.34.0 under the former name? Uninstall it and its marketplace, then install it again
with the two lines above (the upgrade notes of 0.34.0 give the commands).

### Claude Desktop

Claude Desktop's built-in connectors call from Anthropic's network. For an instance inside your
network, run a local bridge in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "tranibor": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://tranibor.example.com/mcp", "--header", "Authorization:${AUTH}"],
      "env": { "AUTH": "Bearer chg_..." }
    }
  }
}
```

Add `"--allow-http"` to `args` if the instance is served over plain HTTP. Restart Claude Desktop.

### Cursor

`~/.cursor/mcp.json`, then `export TRANIBOR_TOKEN=chg_...` in the shell that starts Cursor:

```json
{
  "mcpServers": {
    "tranibor": {
      "url": "https://tranibor.example.com/mcp",
      "headers": { "Authorization": "Bearer ${env:TRANIBOR_TOKEN}" }
    }
  }
}
```

### VS Code

`.vscode/mcp.json`. VS Code asks for the token once and keeps it in its secret store:

```json
{
  "inputs": [{ "type": "promptString", "id": "tranibor-token", "description": "Tranibor MCP token", "password": true }],
  "servers": {
    "tranibor": {
      "type": "http",
      "url": "https://tranibor.example.com/mcp",
      "headers": { "Authorization": "Bearer ${input:tranibor-token}" }
    }
  }
}
```

### claude.ai

claude.ai (and Claude on mobile) calls a remote MCP server from Anthropic's network and signs in with
OAuth: it cannot be handed a `chg_` token. It works when your instance:

- is reachable on a public HTTPS address (`/mcp` and `/.well-known/oauth-protected-resource`);
- has OAuth on the door, with a claude.ai client registered at your identity provider (your operator
  sets it, see [Identity](../host/identity.md#signing-in-to-the-mcp-door-with-oauth)).

Then the Connect my assistant page's **claude.ai** tab gives what to enter in claude.ai, under *Settings,
Connectors, Add custom connector, Advanced settings*: the name, the URL and the OAuth client ID. The
client secret is never shown on that page; your administrator holds it. claude.ai then sends you to
your identity provider to sign in.

### ChatGPT

ChatGPT also calls from its vendor's cloud and signs in with OAuth: the same two conditions as
claude.ai apply. Add Tranibor as a custom connector in ChatGPT with the URL
`https://tranibor.example.com/mcp`, and sign in when ChatGPT asks. The Connect my assistant page's **ChatGPT**
tab gives what to enter when your operator registered a ChatGPT client.

### Any other MCP client

Point it at the door with your token:

```text
URL:        https://tranibor.example.com/mcp
Transport:  Streamable HTTP
Header:     Authorization: Bearer chg_...
```

The door has no SSE stream and no session: a `GET` answers `405`, which the protocol allows.

## 3. Try it

Ask your assistant *"what is waiting for my decision in Tranibor?"*.

**What you should see:** the assistant calls `list_pending_decisions` and lists the work items that
wait for you, each with the console link where you decide. Then ask it to open a work item in
`acme:billing-api`: with an `mcp:write` token, it calls `create_work_item` and gives you the new key.

## Limits

- 120 calls a minute per token (HTTP `429` with `Retry-After` beyond).
- 500 writes a day per person through the MCP and A2A doors, all their clients together (`budget_exhausted`;
  the message says when the next one is possible). An organisation administrator changes it, from 1 to 10,000,
  in **Administration › Settings**. A machine account has its own.
- A result longer than 60,000 characters is cut, and says so (`result_truncated`).
- Every call is in the audit log, with the token and the client that made it.

## What can go wrong

| Symptom | Likely cause |
| --- | --- |
| the client lands on the console's 404 page | the ingress does not route `/mcp` to the API: ask your operator |
| `401` | the token is missing, unknown, revoked or expired |
| `401 invalid_token` with OAuth | wrong audience or issuer, or an expired token |
| the sign-in fails with `invalid_scope`, or the client cannot register | the identity provider does not know a scope the instance announces, most often `mcp:admin`: ask your operator |
| `403` with OAuth, *sign in to the console once* | the identity provider knows you, Tranibor does not yet |
| `403 insufficient_scope` | a full-access (`*`) token: mint an `mcp:read`, `mcp:write` or `mcp:admin` one |
| `403` on `/mcp/projects/…` | the token is bound to another project |
| `403` with an `Origin` | a web page tried to call the door: only your client may |
| claude.ai never offers to sign in | OAuth is off, or `/.well-known/oauth-protected-resource` is not routed to the API |
| a tool is missing | a read-only token, a role without the right, or a project whose tracker is external |

The full list of answers is in [Error codes](../reference/errors.md#the-mcp-door).

## Go further

- [Use assistants from claude.ai and your own application](assistants.md), the same door for the assistants you may talk to.
- [Start a workflow over A2A](a2a.md), for an application or another agent rather than an assistant.
- [The CLI](../cli/install.md) and [the REST API](rest.md), for your own scripts.
- The other direction, an MCP server that Tranibor's agents call: [Give agents tools](../build/tools.md),
  and [Write a generic MCP server](../build/generic-mcp-servers.md) for one that any provider can
  implement.

## Administering from a client

An organisation's administrator can mint an `mcp:admin` token (`tranibor tokens create --scope mcp:admin`) to
list and change plugins, plugin server instances, a connector's non-secret configuration, the policy ceiling
and a member's role from their client. Nobody else sees these `admin_*` tools; an agent, a machine account
or a project-bound token never does. A plugin install that needs a second administrator answers
`pending_approval` with the console link and changes nothing until they approve it there. A secret, an
approval, removing the ceiling, granting `org_admin` and inviting someone are done in the console: the
tool's refusal gives the link. Full reference: the Integrations page of the reference documentation.
