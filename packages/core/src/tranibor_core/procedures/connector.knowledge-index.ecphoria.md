---
id: connector.knowledge-index.ecphoria
title: Connect an external knowledge index (Ecphoria)
applies_to: {connector: knowledge-index/ecphoria}
audience: operator
version: 1
reviewed: 2026-12-12
egress: []
fields:
  base_url: "the index's address, reachable from the platform's API, for example http://index.<namespace>.svc:8432"
  tenant: "the index's tenant that holds the documents; empty: the key's own"
  token: "a key of role service of that tenant, typed once"
---

## Before you start

- A corpus too large for a built-in knowledge base, or one whose permissions differ document by document,
  lives in an index that another system fills. The platform only **reads** that index: a document
  pipeline you run extracts, cleans, resolves each document's permissions and loads it.
- You need a running Ecphoria that already holds the documents, its address as the platform's API sees it,
  and a key of role `service`.
- A small corpus does not need any of this: a built-in base with its own sources is enough.

## At Ecphoria

Create a key of role **`service`** for the tenant that holds the documents. Only that role may state, on each
request, which person the request is made for; the index refuses a search or a read made with a key of
another role. Ecphoria's own documentation is the reference for creating keys.

## Permissions

The key reads documents and nothing else. Because it can read **as any person**, treat it as a high-value
secret: give it to this connector alone, rotate it like any service credential, and do not reuse a key that
can also write.

## In Tranibor

Connectors, **Add**, family **Knowledge indexes**, type **Ecphoria**: `base_url`, `tenant`, and `token` in
the password field. Then create a knowledge base whose index is **external**, choose this connector, and
give the project of the index the base is a window on.

## Test it

Open the base's page: it shows the index's counts (documents, sections, restricted documents, last load).
Then search for a phrase you know is in a document you may read, and for one in a document you may not: the
second must return nothing.

## When it fails

- The page says the index cannot be reached: the address does not resolve or is not allowed from the API's
  namespace, or, with `https` behind a private certificate authority, that authority is not in the API's
  trust store.
- `403` from the index: the key is not of role `service`.
- A search returns only public documents: the person's principals match nothing the pipeline loaded. Check
  that the person's email and directory groups are the ones the pipeline resolved.
- A document is missing for everyone: the pipeline could not resolve its permissions, and an unresolved
  permission matches nobody.
