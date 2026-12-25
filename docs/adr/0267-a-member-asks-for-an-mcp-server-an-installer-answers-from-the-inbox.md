# 0267 — A member asks for an MCP server, and an installer answers from the inbox

- **Status**: accepted, 2026-12-05, by the product owner's redesign of the MCP servers library (PR 3b)
- **Concerns**: `POST/GET /orgs/{org}/mcp-requests`, `POST /orgs/{org}/mcp-requests/{id}/approve|refuse`
  (`routers/mcp_requests.py`, `services/mcp_requests.py`, table `mcp_server_requests`), the library page
  (`apps/web/src/app/connectors/mcp-servers/page.tsx`) and the inbox (`lib/a-decider.ts`); modelled on the
  network access requests (ADR 0066)

## Context

A member who cannot install a server (ADR 0074: `CatalogueAction.INSTALL`) saw a disabled button and a reason,
and had no way to say what they needed except by leaving the console. Network access already has the right
shape: a member asks, those who can decide see the request in their inbox, one gesture answers it.

## Decision

1. **A request names a library entry or an address**, never both (`entry_id` or an `https://` `url`), with an
   optional reason of 500 characters at most. Nothing is installed by asking and no secret is typed in the form.
2. **Who may ask**: anyone who may see the library (`SEE`). **Who answers**: whoever holds `tools:grant` and a
   person session (ADR 0154 §7: a token or a machine never decides).
3. **One waiting request per target**: asking again for a server already waiting returns the existing request
   (200, same id). A person may have 20 waiting at once; the 21st is refused with 429.
4. **Answering**: approve and refuse are 409 once answered; asking for an entry already installed, or by someone who may install, is
   409. Approving records the connector's name when the installer finishes the install, so the request reads
   "approved" only once the server exists. Every step is audited (`mcp.request.create|approve|refuse`).
5. **The console**: a member's drawer shows **Request** (then **Requested**) in place of Install, and a
   "Request a server" button takes an unlisted address. A "Requests (n)" tab lists them; the inbox of
   installers shows the waiting ones with **Approve** (opens the install drawer, prefilled) and **Refuse**.
6. **Row-level security**: the table is forced under the organisation policy like every tenant table.
7. **The list is paged** `{items, meta}` (ADR 0206) with `can_decide` for the caller.

## Consequences

- A refusal carries an optional note shown to the member; there is no notification outside the inbox and the tab.
- Requests are never deleted; the tab shows answered ones after the waiting ones.
- Not decided here: notifying the requester by mail, and a request for a change of scope of an installed server.

## Addition, 2026-12-24: a plugin is asked for the same way (S100-12)

A member met the same wall on a plugin: its page showed a disabled Install. The request takes a third target.

- `plugin`, the name of a plugin one of the deployment's sources offers, in place of `entry_id` or `url`. The
  source and the version stay the administrator's choice. 404 when no source offers it (or its source cannot be
  read), 409 when it is installed or when none of its versions runs on this core. No new table: the target is
  `plugin:<name>`.
- Installing the plugin, by whatever route, approves the waiting request, in the installer's name and audited: an
  install that needs a second administrator answers it when the second one approves.
- The plugin's page carries the gesture (a member asks, an administrator reads who asked and why, installs below
  or refuses); the inbox's Approve opens that page. On the MCP door, `browse_library` lists the plugins the
  sources offer and `request_mcp_server` takes `plugin`.
