---
id: connector.chat_account.slack-oidc
title: Let members link their Slack account
applies_to: {connector: chat_account/slack-oidc}
audience: org_admin
version: 1
reviewed: 2026-12-05
vendor_docs:
  - {title: "Sign in with Slack", url: "https://docs.slack.dev/authentication/sign-in-with-slack/"}
  - {title: "openid.connect.token", url: "https://docs.slack.dev/reference/methods/openid.connect.token/"}
  - {title: "openid.connect.userInfo", url: "https://docs.slack.dev/reference/methods/openid.connect.userInfo/"}
egress: [slack.com]
values: ["oauth_callback:linked-accounts"]
fields:
  client_id: "the Slack application's Client ID"
  allowed_tenants: "the Slack team ids (T0123...) whose accounts may be linked; never empty"
  client_secret: "the Slack application's Client Secret, typed once"
---

## Before you start

- A Slack workspace owner, or a person who may create a Slack application for it.
- What it is for: each member signs in with Slack once from **My account** and the platform records their Slack
  user id within the team as a **verified** link. The link only tells the platform which member an event of that
  Slack account is for. It opens no session and grants no right.
- The platform reads the member once, at the link, and keeps neither the access token nor anything else than the
  user id, the team id, the display name and the avatar address.
- An account can only be proven by signing in: an administrator cannot type one in.
- A personal installation: you are its only member, so you link your own account. Slack asks for an https redirect:
  set the installation's relay hostname as its public address first, or the sign-in cannot come back.

## At Slack

1. **api.slack.com/apps**, **Create New App**, **From scratch**.
2. **OAuth & Permissions**, **Redirect URLs**: `{{oauth_callback:linked-accounts}}`.
3. **User Token Scopes**: `openid` and `profile`, nothing else.
4. **Basic Information**: copy the **Client ID** and the **Client Secret**.
5. Your team id is in the workspace URL or under **About this workspace** (it starts with `T`).

## Permissions

The platform asks for the `openid` and `profile` scopes and nothing else: it can read who the member is (user id,
team, name, avatar), not their messages, channels or e-mail address.

## In Tranibor

1. Administration, **Connectors**, **Declare**: capability **Member accounts**, type **Sign in with Slack**.
2. `client_id`: the Client ID. `client_secret`: the Client Secret, in the password field.
3. `allowed_tenants`: the team ids whose accounts may be linked. An account of any other team is refused.
4. Tick **open the hosts in the egress allowlist** (or open `slack.com` yourself).

## Test it

Open **My account**, **Linked accounts**, **Link** next to Slack. After signing in at Slack you come back to the
page and the account shows with a **Verified** badge.

## When it fails

- `link_error=foreign_workspace`: the account belongs to a team that is not in `allowed_tenants`, or to a Slack
  Enterprise Grid organisation, which is not supported yet.
- `link_error=forge_refused`: the redirect URL at Slack differs from `{{oauth_callback:linked-accounts}}`, or the
  client secret is wrong or was regenerated.
- `link_error=instance_unusable`: the connector's secret cannot be read; type it again.
- `link_error=taken`: that Slack account is already linked to another member of the organisation.
- A timeout, or `egress_refused` in the logs: open `slack.com` in the egress allowlist.
