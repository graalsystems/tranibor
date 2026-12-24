# 0373 — A read of a `secret` connector marks what read it

- **Status**: proposed, 2026-12-24
- **Concerns**: `services/secret_reads.py`, `tranibor_core.restricted`, `services/artifact_provenance.py`,
  `knowledge/marked.py`; amends [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)
  point 8 (a source read does not taint the discussion) and
  [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md) (what a work item's mark holds)

## Context

The data class of a connector or an operation ([ADR 0351](0351-data-classes-bound-the-model-a-run-may-use.md))
bounds the model a run may use. ADR 0277 point 8 left open whether a read of a source should also mark the
discussion, as a restricted passage does. For a source classified `secret`, it should.

## Decision

A read that answers, of an operation whose **effective** class is `secret` (the administrator's, else the
plugin's declaration, else the organisation's default), sets the restricted mark that already exists:

1. **A discussion** is tainted (ADR 0238 §5) as after a restricted passage: web tools refused, `exports_data`
   writes refused, proposals marked, the revisions written afterwards restricted, and the connector source of
   their provenance flagged, so that sharing names it and asks for the second confirmation.
2. **A run's work item** gets `connector:<name>` in `restricted_knowledge`, and so does a work item opened from
   a marked discussion. Its outputs, what it sends to an external tracker and its exports follow ADR 0114.
3. **Readers do not change.** A base names its readers; a connector names none, so the entry closes the work
   item to nobody: the project's role decides who reads it, as before. A base slug cannot hold a colon, so
   the two kinds of entry cannot be confused.
4. The mark is only ever added. Lowering a connector's class changes what later reads mark, never what is
   already marked.

It does not depend on the data policy's `mode`, which governs the refusal of models. An organisation where no
source is `secret`, by its own word, a plugin's or its default class, sees no change.

## Limits

- Writes are not reads: what a write answers marks nothing.
- A catalogue or extension tool carries no class.
- A read a scheduled poll makes to find its objects marks nothing; the run it starts is marked by its own reads.
- What was made before this decision is not marked again.

## Alternatives rejected

- A second flag beside the restricted mark: every consequence would have to be written twice.
- Restricting the readers of the work item: a connector has no list of readers to apply.
