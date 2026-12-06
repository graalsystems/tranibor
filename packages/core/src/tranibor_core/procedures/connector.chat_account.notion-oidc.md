---
id: connector.chat_account.notion-oidc
title: Let members link their Notion account
applies_to: {connector: chat_account/notion-oidc}
audience: org_admin
version: 1
reviewed: 2026-12-05
vendor_docs:
  - {title: "Authorization", url: "https://developers.notion.com/docs/authorization"}
  - {title: "Create a token", url: "https://developers.notion.com/reference/create-a-token"}
egress: [api.notion.com]
values: ["oauth_callback:linked-accounts"]
fields:
  client_id: "the public integration's OAuth client ID"
  allowed_tenants: "the Notion workspace IDs (GUIDs) whose accounts may be linked; never empty"
  client_secret: "the public integration's OAuth client secret, typed once"
---

## Before you start

- A Notion workspace owner, or a person who may create an integration for it.
- What it is for: each member connects Notion once from **My account** and the platform records their Notion user
  id within the workspace as a **verified** link. The link only tells the platform which member an event of that
  Notion account is for. It opens no session and grants no right.
- The platform asks Notion for a token that stands for the person (`owner=user`), reads who they are from the
  answer, and drops the token: it keeps neither it nor the e-mail address, only the user id, the workspace id,
  the name and the avatar address.
- An account can only be proven by connecting: an administrator cannot type one in.
- A personal installation: you are its only member, so you link your own account. The redirect address is the
  installation's public address: set its relay hostname first if Notion refuses a loopback one.

## At Notion

1. **notion.so/profile/integrations**, **New integration**, type **Public**.
2. **Redirect URIs**: `{{oauth_callback:linked-accounts}}`.
3. Copy the **OAuth client ID** and the **OAuth client secret**.
4. The workspace id is in **Settings**, **General**, or in the answer of the first sign-in (`workspace_id`).

## Permissions

Notion has no scopes: the consent page lists what the integration may reach. The platform never calls Notion with
the token, so grant it no page.

## In Tranibor

1. Administration, **Connectors**, **Declare**: capability **Member accounts**, type **Connect with Notion**.
2. `client_id`: the OAuth client ID. `client_secret`: the OAuth client secret, in the password field.
3. `allowed_tenants`: the workspace ids whose accounts may be linked. An account of any other workspace is refused.
4. Tick **open the hosts in the egress allowlist** (or open `api.notion.com` yourself).

## Test it

Open **My account**, **Linked accounts**, **Link** next to Notion. After granting access at Notion you come back to
the page and the account shows with a **Verified** badge.

## When it fails

- `link_error=foreign_workspace`: the account belongs to a workspace that is not in `allowed_tenants`.
- `link_error=forge_refused`: the redirect URI at Notion differs from `{{oauth_callback:linked-accounts}}`, the
  client secret is wrong, or Notion answered a token that is not a person's.
- `link_error=instance_unusable`: the connector's secret cannot be read; type it again.
- `link_error=taken`: that account is already linked to another member of the organisation.
- A timeout, or `egress_refused` in the logs: open `api.notion.com` in the egress allowlist.
