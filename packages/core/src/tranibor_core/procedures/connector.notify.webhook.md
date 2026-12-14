---
id: connector.notify.webhook
title: Post notices to a webhook of your own
applies_to: {connector: notify/webhook}
audience: project_owner
version: 1
reviewed: 2026-12-13
vendor_docs:
  - {title: "HMAC (RFC 2104)", url: "https://www.rfc-editor.org/rfc/rfc2104"}
egress: []
values: []
fields:
  url: "the https address that receives the notices; whoever reads the connector reads it, so it holds no secret"
  signing_key: "the key the receiver checks the signature with, 32 characters or more: `openssl rand -hex 32`"
---

## Before you start

- A receiver that answers an `https` `POST` with a 2xx: your own service, or a relay (n8n, a function) that
  passes the notice on.
- Its host, open in the organisation's egress list (an administrator opens it in **Administration**,
  **Network**).

## At your receiver

1. Read the raw body, before any parsing, and the header `X-Tranibor-Signature: t=<unix>,v1=<hex>`.
2. Compute HMAC-SHA256 of `<t>.<body>` with the signing key, compare it with `v1` in constant time, and
   refuse a `t` older than five minutes.
3. Keep the `Idempotency-Key` header: a second call with the same one is the same notice.
4. Answer 2xx within ten seconds. Any other answer, a redirect included, is tried again, five times at most.

## Permissions

- A notice holds references, one title and a link: no evidence, no question, no log. The title reads
  `Withheld` when the work item is restricted.
- The receiver decides nothing: a decision is taken in the console.

## In Tranibor

1. For the whole organisation, an administrator adds a connector of type **Webhook** in **Connectors**, with
   its `url` and a `signing_key` they generate. Projects then name it in a destination.
2. For one project, its owner adds a destination in Project settings, **Notifications**, chooses **A webhook
   of this project** and gives its URL. Its host must already be open in the egress list, and must not be at a
   private address: a receiver on the internal network goes through a connector.
3. Save, then **Create the signing key**: it is shown once. Nothing leaves before it exists.

The document is `notice-webhook.schema.json`, version 1:

```json
{"version": 1, "id": "01a2...", "event": "finding.recorded", "organisation": "northwind",
 "project": "billing-api", "severity": "error", "finding_severity": "critical",
 "title": "Critical finding recorded", "line": "A token is written to the log",
 "refs": {"work_item_id": "01a2..."}, "url": "https://...", "created_at": "2026-12-13T10:00:00+00:00"}
```

## Test it

Press **Send a test** beside the destination: the receiver gets a document whose `event` is `notice.test`.

## When it fails

- `egress refused`: the host is not open in the egress list.
- `the host resolves to a private address`: declare the receiver as a connector of the organisation.
- `this webhook has no signing key`: create it beside the destination.
- `the receiver answered 401`: the receiver holds another key. Replace the key and copy it there.
- `unreachable`: the receiver took more than ten seconds, or its certificate is not trusted.
