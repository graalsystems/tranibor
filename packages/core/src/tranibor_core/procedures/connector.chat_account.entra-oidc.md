---
id: connector.chat_account.entra-oidc
title: Let members link their Microsoft Entra account
applies_to: {connector: chat_account/entra-oidc}
audience: org_admin
version: 1
reviewed: 2026-12-05
vendor_docs:
  - {title: "OpenID Connect on the Microsoft identity platform", url: "https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc"}
  - {title: "OAuth 2.0 authorization code flow", url: "https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow"}
  - {title: "Register an application", url: "https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app"}
egress: [login.microsoftonline.com]
values: ["oauth_callback:linked-accounts"]
fields:
  client_id: "the application's (client) ID"
  allowed_tenants: "the directory (tenant) IDs, as GUIDs, whose accounts may be linked; never empty"
  client_secret: "a client secret of the application, typed once"
---

## Before you start

- A Microsoft Entra administrator, or a person who may register an application in the directory.
- What it is for: each member signs in with Microsoft once from **My account** and the platform records their
  object id (`oid`) within their directory (`tid`) as a **verified** link. The link only tells the platform which
  member a Teams message or event is for. It opens no session and grants no right.
- The platform reads the sign-in once, at the link, and keeps neither a token nor anything else than the object
  id, the directory id and the display name.
- An account can only be proven by signing in: an administrator cannot type one in.
- A personal installation: you are its only member, so you link your own account. The redirect address is the
  installation's public address: a relay hostname when one is set, otherwise Microsoft accepts `http://localhost`
  for a web redirect.

## At Microsoft Entra

1. **Microsoft Entra admin center**, **App registrations**, **New registration**. Supported account types: the
   directories you name below (a multitenant application is fine: the platform checks the directory itself).
2. **Redirect URI**, platform **Web**: `{{oauth_callback:linked-accounts}}`.
3. **Certificates & secrets**, **New client secret**: copy its **Value** now.
4. **Overview**: copy the **Application (client) ID** and the **Directory (tenant) ID**.
5. **API permissions**: `openid` and `profile` only (delegated, no admin consent needed).

## Permissions

The platform asks for the `openid` and `profile` scopes and nothing else, with PKCE: it can read who the member is
(object id, directory, name), not their mail, files or calendar.

## In Tranibor

1. Administration, **Connectors**, **Declare**: capability **Member accounts**, type **Sign in with Microsoft Entra ID**.
2. `client_id`: the Application (client) ID. `client_secret`: the secret's Value, in the password field.
3. `allowed_tenants`: the Directory (tenant) IDs whose accounts may be linked. An account of any other directory is refused.
4. Tick **open the hosts in the egress allowlist** (or open `login.microsoftonline.com` yourself).

## Test it

Open **My account**, **Linked accounts**, **Link** next to Microsoft Entra. After signing in you come back to the
page and the account shows with a **Verified** badge.

## When it fails

- `link_error=foreign_workspace`: the account belongs to a directory that is not in `allowed_tenants`.
- `link_error=forge_refused`: the redirect URI at Microsoft differs from `{{oauth_callback:linked-accounts}}`, or the
  client secret is wrong or expired.
- `link_error=instance_unusable`: the connector's secret cannot be read; type it again.
- `link_error=taken`: that account is already linked to another member of the organisation.
- A timeout, or `egress_refused` in the logs: open `login.microsoftonline.com` in the egress allowlist.
