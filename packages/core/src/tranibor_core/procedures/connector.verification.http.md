---
id: connector.verification.http
title: Let the deployment check sign in to your application
applies_to: {connector: verification/http}
audience: project_owner
version: 1
reviewed: 2026-12-17
egress: []
values: []
fields:
  base_url: "the application the check reads, as you type it in the browser: https://app.dev.example.com (a path is allowed, and then only the addresses below it are read)"
  auth: "bearer for a token, basic for a user name and a password, header for a key sent in a header you name"
  username: "the test account's user name, for basic only"
  header: "the header that carries the key, for header only: X-Api-Key"
  roles: "leave it blank for the production check (verify_prod); otherwise the roles of the steps that may sign in"
  secret: "the token, the password or the key of the test account, typed once: it is sealed and never shown again"
---

## Before you start

**Is this the connector you need?** It serves one thing: the step that checks your application once it is
deployed, when the page or the API it must read is behind your application's sign-in. Without it, that step
reports the page as "not observed" and falls back on what it can see from outside.

The step never receives the secret. It calls the platform's tool `verification_fetch`, and the platform signs
in for it, reads the address, and gives back the answer with the secret replaced by `[REDACTED]`.

**What you need at hand:**

- A **test account** of your application, made for this check alone, with the rights to read what the check
  reads and nothing more. Never a person's account, never an administrator.
- Its token, its password or its key.
- The right to edit the connectors of the project in Tranibor.

## At the application

Create the test account in your application, the way you create any user or API key. Give it read rights only.
If your application signs in through an identity provider in a browser (OpenID Connect, SAML), this connector
cannot follow that sign-in: give the account an API token or a key your application accepts in a header instead.

## Permissions

The account reads what the check reads. The platform only sends `GET` and `HEAD` requests, so an account with
write rights would not be used to write, but keep it read-only anyway: it is the smallest account that works.

## In Tranibor

1. Open the project, then **Connectors**, and add a **Verification account** (kind `verification`, type `http`).
2. Fill **Application address** (`base_url`) and **How to sign in** (`auth`), and, for `basic`, the **User
   name**; for `header`, the **Header**.
3. Leave **Steps that may use it** (`roles`) blank: the production check (`verify_prod`) uses it. Name other
   roles only if your workflow has another check step.
4. Type the secret in the **secret** field and save. It is sealed in Tranibor's secret store; nobody reads it
   back, the API included.

From the command line, the same with the API:

```sh
curl -X PUT "$TRANIBOR/api/v1/projects/$PROJECT/connectors/verification" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"type": "http", "config": {"base_url": "https://app.dev.example.com", "auth": "bearer"},
       "secret_values": {"secret": "..."}}'
```

To replace the secret later: `PUT .../connectors/verification/secrets/secret` with `{"value": "..."}`; to
remove it, `DELETE` the same address. Both are written in the audit log, without the value.

## Test it

**Test** checks the configuration only: the address, the sign-in mode and its user name or header. It does not
call your application.

The first real use is the next check step. Each use writes `verification.credential.used` in the
organisation's audit log, with the run, its role, the method, the address and the status your application
answered, never the secret. A `401` or `403` there means the account was refused.

## When it fails

- **The check step does not have `verification_fetch`.** The step's role is not in `roles`, or the secret was
  never typed. Another step of the project never gets the tool: that is by design.
- **`outside_base_url`.** The step asked for an address on another host, scheme or port, or outside the path
  of `base_url`. The account is only ever sent to the application you named.
- **A `302` to your identity provider.** The account signs in through a browser. Redirects are not followed, so
  the account is never sent there: use a token or a header key.
- **`unreachable`.** The platform cannot resolve or reach the address. The API makes the request, from the
  platform's own network, not from the step's sandbox.
