# 0291 — Knowledge at scale: an external index, and per-document permissions on that path only

- **Status**: accepted, 2026-12-12; story S93-01 (built by S93-02 to S93-10, see "As built")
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

## As built (S93-03 to S93-09)

What was built differs from the text above in these points; where they disagree, this section and the code win.

- **The search result says which index did not answer.** `KnowledgeSearchResult` gains `unavailable` (the slugs
  of the external bases whose index did not answer) and `mode` gains `external`. The consequence "a search answers
  a named error for that base" became: the search still answers with the other bases' passages, the base is
  named in `unavailable`, and the console, a conversation and the MCP door say that the result is incomplete.
  A refused credential or a missing connector is told to administrators (the console's search answers `502`
  with the reason) and, to a run or a conversation, only as "not answering".
- **A base has a search language** (`language`, S93-04), for built-in bases only: `simple` (the default),
  `french`, `english`, `german`, `spanish`, `italian`, `dutch` or `portuguese`. An external base keeps
  `simple`: the index decides.
- **`read` carries the base's filters.** A read of one document goes through the same `sources` and `containers`
  filters as a search, so a base scoped to one container cannot read another container's document by id.
- **The base's page shows the index's own counts**, with `restricted_documents`, `last_ingest_at` and, when the
  index is misconfigured or not answering, an `error` text instead of zeros. In a listing an external base shows
  static counts (no network call per row). The contract's `index` block names those three fields
  (S93-07), and the console reads them through the generated type.
- **The key is of role `service`, not "read-only".** The text above says "a read-only key that is allowed to
  assert principals"; what the index requires is a key that may assert them, which it grants to its `service`
  role, so the key can read as anyone and is a high-value secret (`docs/deployment.md`, "Connecting an external
  knowledge index").
- **Changing `index_connector` or `index_config` needs the right to widen the base's reach**, since it changes
  what the base may show.
- **The ceilings are settings** (S93-04): `TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS` (5 000), and the Confluence and Graph
  limits; every refusal names the setting and the external index.
- **Two read-only tools on the MCP door**, `knowledge_search` and `knowledge_read` (S93-05): the same
  per-person principals, a machine caller reads unrestricted documents only. They are not offered to Ask; a base
  hidden from Ask is still searchable through the door by those who may read it.
- **The console** (S93-06): the creation form asks "Where is the index?" and an external base's page offers
  none of the built-in controls. An external base is created from the organisation's registry or from a
  project's creation page (S93-08): the project route takes `index_backend`, `index_connector`, `index_config`
  and `language` like the organisation's, and both validate through one helper. **Creating an external base
  from a project needs the organisation administrator** (`org_admin`), because its connector holds a key that
  may read as any person, which a project owner does not hold: a project owner without that right is refused
  with a 403 that says so and names the organisation's knowledge page, and the project page shows the external
  choice only to an administrator. The same holds afterwards: changing the `index_connector` or the
  `index_config` of an external base needs the administrator too, whoever owns the base, so a project's
  owners curate the base an administrator declared in their project and do not choose what it reads. A
  built-in base with a search `language` stays open to whoever may create a project's base.
- **PostgreSQL was replayed** (S93-09): the two migrations go down and up over data, the search language is proven
  against the database (the stemmed column, the lexical query, the refill after a change of language, the GIN
  index), and a person's principals are read under forced row-level security. Three facts of that run bind the
  text above. (1) `connected_accounts` has an owner-only policy: the principals of a person are complete only in a
  session that names that person or runs in the platform scope, which the console, the MCP door, a run and an Ask
  conversation do; a session that names nobody computes the person's principals without `atlassian:<subject>`
  (fewer documents, never more). A new caller of `principals_of` must name the person it computes for. (2) Under
  forced row-level security the application role cannot use any GIN index of `knowledge_chunks` (`@@` is not
  leakproof): the plan of the lexical arm is a scan of the table's chunks with the match evaluated row by row
  (read from `EXPLAIN` on a table of one row, not measured on a corpus), so a built-in base's lexical cost is
  expected to grow with the chunks it scans, which is one more reason for the external index at scale. (ADR 0323, #3083: the organisation policy no longer calls a function per chunk, about 4.7 times
  less on a 60 000-chunk base; the cost is still linear, the GIN index still unused.) (3) A search over a French base asks `search_tsv` (words as written) and `search_tsv_lang` (stemmed)
  together; an identifier such as `ZX-4412` is found by its letters (`zx`), since PostgreSQL's parser reads
  `-4412` as one signed number.
