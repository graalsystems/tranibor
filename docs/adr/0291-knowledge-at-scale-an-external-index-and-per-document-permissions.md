# 0291 — Knowledge at scale: an external index, and per-document permissions on that path only

- **Status**: proposed, 2026-12-12; story S93-01
- **Concerns**: a knowledge base (`index_backend`, `index_connector`, `index_config`), a `KnowledgeIndexBackend`
  port in the API (a built-in and an external implementation), the `knowledge_search` and `knowledge_read` tools,
  a new organisation connector kind `knowledge-index` (type `ecphoria`), the adapter family
  `tranibor_adapters.knowledge_index`, the principals of a person; amends
  [ADR 0238](0238-the-house-assistant-reads-what-its-person-may-read-and-the-web-when-allowed.md)
  §3 (permissions per base) for external bases only, and builds on
  [ADR 0051](0051-knowledge-bases.md) (the knowledge index) and
  [ADR 0005](0005-adapters-and-fakes.md) (every integration has its fake)

## Context

A knowledge base today is filled by Tranibor (an upload, or a source it syncs), converted to Markdown and indexed
in its own Postgres tables: exact vector search, full text, one permission set per base (ADR 0238 §3 states the
limit: a broad site indexed in one base is exposed to every reader of that base, so bases are configured per
audience). That is right for a few bases of a few hundred documents. It does not hold for a customer whose
Confluence and SharePoint estates hold tens of thousands of pages with permissions that differ page by page:
"one base per audience" becomes thousands of bases, and resolving a source's permissions is pipeline work that the
platform should not duplicate in its own source adapters.

Another system can do that work: it extracts, cleans, resolves each document's permissions and loads an index.
Ecphoria, already a memory backend of the platform, is able to hold such an index and to answer a search for a
set of principals. What the platform keeps is what it is already good at: the governed entry point for agents, for
the assistant and for external clients.

## Decision

1. **Two regimes.** A **small corpus** is served by Tranibor alone: its own sync, its Postgres index, permissions
   per base (ADR 0238 §3 unchanged). That stays tenable because there are few bases. A **large corpus** is served
   from an **external index** that another system fills; Tranibor only queries it and shows citations. It never
   writes to that index and does not know, or name, the platform that fills it.
2. **A base chooses its backend.** A knowledge base gains `index_backend` (`builtin` | `external`, default
   `builtin`), `index_connector` (the name of an organisation connector) and `index_config` (the project in the
   index, optional source and container filters, and an optional `everyone_principal`). It keeps
   `serving_mode: index`: agents use the same `knowledge_search` and `knowledge_read` tools and the stage contract
   does not change.
3. **A `KnowledgeIndexBackend` port in the API.** One interface (search, read, stats), with a built-in
   implementation that wraps the existing index unchanged and an external one that calls the adapter. A search over
   several bases fans out per backend and fuses the lists by reciprocal rank, as the built-in fan-out already does.
4. **Per-document permissions exist only on the external path.** The index stores an ACL per document. Tranibor
   passes the principals of the person on whose behalf it reads: `user:<lowercased email>`;
   `group:<external_id>` for each organisation group of the person that has an `external_id`;
   `atlassian:<subject>` when the person connected an Atlassian account; the base's `everyone_principal` when set.
   **No person means no principals, and no principals means only unrestricted documents** (fail closed). A document
   whose ACL the person does not meet is answered like an absent one. This amends ADR 0238 §3 for external bases
   only: a built-in base stays per base.
5. **The first external index type is Ecphoria**, reached through an organisation connector of kind
   `knowledge-index`, type `ecphoria` (`base_url`, optional `tenant`, secret `token`, a read-only key that is
   allowed to assert principals). Any platform may operate and fill the index; the adapter speaks the documents
   API of the index and nothing else.
6. **Not done, and why.**
   - No approximate-nearest-neighbour index in the built-in path: exact search is enough at this size. The per-base
     document ceiling becomes a setting (default 5 000) and the refusal names the external index.
   - No per-document ACL in the built-in sources: resolving a source's permissions is the other system's job;
     duplicating it in the adapters would double the riskiest code.
   - No distillation and no sources on an external base: the index is filled elsewhere and
     a compiled skill would flatten permissions.
7. **Consequences and stated limits.** Nothing of this has run against a real tenant. A principal the index cannot
   match hides the document (an unresolved source principal matches nobody). The freshness of permissions is the
   index's: a permission changed at the source is visible here only once the platform that fills the index has
   refreshed it, and the base's page says who refreshes it. The adapter's contract is written once, tested against
   a fake that applies the same visibility rule (`None` visible to everyone, a list visible on intersection, an
   empty list visible to nobody), and every later story tests against that fake.

## Consequences

- A person sees in a citation a document the index says they may read, and nothing else; an agent run on behalf of
  nobody (a schedule, a webhook) reads unrestricted documents only.
- The organisation's administrator creates the connector once, then bases that point at it; a base is either
  built in or external, never both.
- A new connector kind and type join the registry (and its pinned fixture); the plugin seam is unchanged.
- The API contract grows (the base's three fields, a stats read) in story S93-03, with the code that serves it.
- If the index is unreachable, a search answers a named error for that base and the other bases still answer.

## Alternatives discarded

- **One built-in base per audience at scale**: thousands of bases, each synced; ADR 0238 §3 was already a stated
  limit and this multiplies it.
- **Per-document ACL in the built-in index**: needs a permission resolver per source in Tranibor, which is the
  pipeline's work and the riskiest part.
- **An approximate index (HNSW) in Postgres**: moves the ceiling without removing the permission problem.
