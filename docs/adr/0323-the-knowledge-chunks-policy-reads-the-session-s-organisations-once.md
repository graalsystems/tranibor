# 0323 — The knowledge chunks' policy reads the session's organisations once

- **Status**: accepted, 2026-12-17 (the product owner's decision on finding #3083); the GIN index's option
  (a) decided 2026-12-18
- **Concerns**: `apps/api` (the migration `f73e5c0d252f`, the policy `knowledge_chunks_org_isolation`)
- **Amends**: [0291](0291-knowledge-at-scale-an-external-index-and-per-document-permissions.md) (its fact (2) of
  S93-09: what the lexical arm costs under forced row-level security)

## Context

Under forced row-level security the application role's lexical knowledge search read every chunk of the bases
it asks, through `knowledge_base_id`'s B-tree, and filtered them by the table's two policies and the match
(#3083). The organisation policy was the shape most tables have:
`'*' = ANY(choregos_current_orgs()) OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())`.
`choregos_org_slug` is a SQL function whose body has a `FROM`: PostgreSQL does not inline it, so it ran once per
chunk, a sub-select of `organizations` under that table's own policy each time.

Measured on PostgreSQL 16 (one machine shared with other work, 5 organisations, one base each, 60 000 chunks per
base, 300 000 in all; the lexical query of `knowledge.index._full_text` for a word in 60 chunks of one base; the
application role `choregos_app`, scope `org1`; median of 9 runs): **554 ms** (483 ms without JIT). The same
query as the superuser, which row-level security does not apply to: **2 ms**, through the GIN index of
`search_tsv`.

Two causes add up. (1) The per-row function: most of the time. (2) The GIN index is not used: `@@`
(`ts_match_vq`) is not leakproof, so PostgreSQL never evaluates it before the policies' filter, and an index
condition would. That holds for any policy shape: as long as the table has a policy, a non-leakproof operator of
the query cannot become an index condition.

## Decision

1. **The policy compares `org_id` with the ids the scope names**, read once per statement:
   `'*' = ANY(choregos_current_orgs()) OR org_id = ANY(ARRAY(SELECT o.id FROM organizations o WHERE o.slug =
   ANY(choregos_current_orgs())))`. The uncorrelated `ARRAY(...)` is an InitPlan, evaluated once; the scan
   compares each row's `org_id` with an array. The semantics are the old ones: the sub-select reads
   `organizations` under its own policy, as the function did, so it keeps the organisations whose current slug
   the scope names; `*` lets everything through; an empty or absent scope reads nothing; a write is checked by the
   same expression (no `WITH CHECK` of its own, as before). The restrictive `knowledge_chunks_personal` policy is
   unchanged (its sub-select is already hashed, once per statement).
2. **Only `knowledge_chunks`.** It is the table whose rows a search reads by the tens of thousands; the other
   knowledge tables are read a few rows at a time (a search reads at most 20 documents, by id). The other
   tables keep the common shape; a table found to read many rows under a policy takes this one, with a migration.
3. **Result**, same bench: **118 ms** median (88 ms without JIT), about 4.7 times less. The GIN index is still
   not used by the application role: the cost of the lexical arm stays linear in the chunks of the bases asked
   (cause (2)), now without a function per row.
4. The downgrade puts the per-row function back.

## The GIN index under row-level security: option (a), decided 2026-12-18

Using the GIN index as the application role needs one of these, each a security choice of its own:

- (a) **Accept** the linear cost; large corpora go to an external index (ADR 0291). Nothing more to do.
- (b) **Mark `ts_match_vq` (and `ts_match_qv`) `LEAKPROOF`.** Only a superuser may; the migration runs as the
  application role, so it would be the cluster's bootstrap (`postInitApplicationSQL`, as pgvector) and a step of
  every self-managed install, lost on a major-version upgrade that recreates the catalog. On the same bench the
  plan becomes a `BitmapAnd` of the GIN index and `knowledge_base_id`'s B-tree: **about 4 ms**. It asserts that
  the match leaks nothing of a row it rejects through an error or its timing, which PostgreSQL's authors did not
  assert.
- (c) **A `SECURITY DEFINER` search function** owned by a role with `BYPASSRLS`, which applies the organisation
  and base filters itself: a second database role for every install, and a guard that must be reviewed as one.

**Decided (product owner, 2026-12-18): (a).** The application role's lexical arm keeps its linear cost
(118 ms on the bench above); nothing marks an operator `LEAKPROOF` and no second database role is added. A
corpus too large for that cost goes to an external index (ADR 0291). Reopening it takes a deployment's
measurement of a built-in base where the cost matters, and a new ADR for (b), proven on the chart.

## Consequences

- `apps/api/tests/test_knowledge_chunks_rls_postgres.py` proves, as the application role on a real PostgreSQL,
  the same isolation (one organisation, several, `*`, none, a renamed organisation, a refused write into another)
  and that the plan of the lexical query reads the organisations in an InitPlan and calls no function in the
  chunks' scan; it fails with the old policy.
- The measurement is a bench, not a corpus: the numbers are recorded in the `finding-3083` row of
  `docs/plan/status/outside-backlog.md`.
