---
id: connector.tracker.tracker-profile
title: Use your own ticketing tool as the board
applies_to: {connector: tracker/tracker-profile}
audience: project_owner
version: 1
reviewed: 2026-12-24
vendor_docs:
  - {title: "Writing a plugin: the tracker profile", url: "https://github.com/graalsystems/tranibor/blob/main/docs/plugins.md"}
  - {title: "The profile's schema: every argument and every answer", url: "https://github.com/graalsystems/tranibor/blob/main/packages/contracts/schemas/plugin-tracker-profile.schema.json"}
  - {title: "MCP: Streamable HTTP", url: "https://modelcontextprotocol.io/specification/2025-06-18/basic/transports"}
egress: ["<the tool's host>"]
values: [tracker_webhook_url]
fields:
  url: "the MCP address of ONE project of the tool: https://tracker.example.com/api/projects/ACME/tracker/mcp"
  token: "the bearer token the tool gave for that project, typed once"
---

## Before you start

- A ticketing tool of your own that serves the **tracker profile** itself: eight tools over MCP, at one
  address per project. Nothing to install in Tranibor: no plugin, no server image. If the tool cannot be
  changed, write a plugin whose server speaks to it instead.
- The right to create a token in that tool, for the one project Tranibor follows.
- Your organisation's administrator, to open the tool's host in **Admin › Network**, on the port of the
  address, for **the API and the workers**: the API answers the webhook and the test, the workers poll
  and write each step's status.

## At your tool

1. **Serve the eight tools** at one MCP address (Streamable HTTP, `POST`) per project of the tool, so that the
   address alone says which project it is: `tracker_fetch_item`, `tracker_create_item`, `tracker_set_state`,
   `tracker_comment`, `tracker_upsert_status`, `tracker_close`, `tracker_list_candidates` and
   `tracker_parse_event`. Each answer is the JSON object of the profile's schema: one that does not match is
   refused. A refusal is an MCP error whose text starts with `refused:`.
2. **Answer at the final address.** A redirect is refused, never followed: it would hand the token to an
   address nobody declared.
3. **Check the token** on every call, `Authorization: Bearer <token>`, and answer `401` without it. Give it
   the rights of one project, and an account of its own, so that what Tranibor writes is told apart.
4. **Never write twice.** `tracker_create_item` and `tracker_comment` carry an `action_key`: the same key
   again answers the first write (`created: false`, `written: false`). Remember a key for about a day, not
   forever: it is a hash of the content, so a recurring ticket with the same text carries the same key.
   `tracker_upsert_status` replaces the note of its `marker`, or adds one when the text differs.
5. **Announce changes** by a `POST` to this project's webhook URL, `{{tracker_webhook_url}}`, at most 256 KiB,
   in whatever form the tool likes: Tranibor hands the headers and the body back to `tracker_parse_event`,
   which says whether the tool sent them (**its own signature**: Tranibor holds no webhook secret) and which
   items changed: `{kind, item_key, delivery_id}`. The kinds are `tracker.item.created`,
   `tracker.item.updated`, `tracker.item.commented` and `tracker.item.closed`. `Authorization` and cookies
   are not handed back: sign in another header. A `delivery_id` is handled once.
6. Do not announce what Tranibor itself wrote with the token.
7. Without a webhook, Tranibor polls `tracker_list_candidates` every minute: it answers the keys worth a
   look, the items labelled `agent-ready` first.

## Permissions

What the token needs, on that one project: read an item and its comments, create an item, comment, change its
state and labels, close it.

**What Tranibor writes, and as whom.** The workflow's bookkeeping goes through this connector, under the
token's account: the state and labels, the status comment, the questions to a person, the close-out. The
cost, size and risk Tranibor writes in other boards have no place in the profile: the status comment carries
them. An agent's own actions go through the MCP tools its version names, listed on its run.

## In Tranibor

1. Project settings, Connectors, **Tracker**, type **Custom tracker**.
2. `url`: the MCP address of the project of the tool. `https`, unless the tool runs in the same cluster:
   `http` is accepted, and the egress rule then names its port.
3. `token`: the bearer token, in the password field, sealed, shown once.
4. Copy this project's webhook URL into the tool. Two projects of the organisation follow two projects of
   the tool: each has its own address, its own token and its own webhook URL.
5. Label the items Tranibor takes on **`agent-ready`**, or set a start rule (project settings, **Triggers**):
   for example `[{"item_type": "bug", "states": ["To do"]}]`. An item with neither is left alone, even when
   `tracker_list_candidates` answers its key.

## Test it

1. Press **Test** on the connector: it checks that the egress rule covers the API and the workers, then that
   the address answers with the token and serves the eight tools.
2. In the tool, create an item labelled `agent-ready`: it appears on the project's board at once by the
   webhook, within a minute by the poll. A label added to an item later is seen by the poll.

## When it fails

- `egress refused`: the host is not open to the organisation, not on that port, or not for the workers
  (**Admin › Network**).
- `missing`: the address answers and does not serve the tools it names.
- `redirect … which is not followed`: give the address the tool finally answers at, often `https` instead of
  `http`, or a trailing slash.
- `answered outside the tracker profile`: the tool's answer breaks the schema; the message names the field.
- `refused by the server (401)` or `(403)`: the token is wrong, or is another project's.
- The webhook answers `404`: the URL's project does not exist, is archived, or has another tracker.
- `401` on the webhook: `tracker_parse_event` answered `verified: false`.
- `413`: the delivery is over 256 KiB. Send the keys of the items, not the items.
- `502`: the tool could not be asked, or an item could not be read. Send the delivery again; Tranibor's logs
  say `tracker_profile.webhook.failed` and why.
- `202` and nothing starts: the item, as the tool answers it now, carries no `agent-ready` and meets no start
  rule.
