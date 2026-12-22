# 0346 — A knowledge base is audited: its health by mechanisms, its conflicts found by a model and decided by a person

- **Status**: accepted, 2026-12-21, by the owner (proposed 2026-11-29, story S88-01;
  [PLAN-2026-11-29-knowledge-quality](../plan/PLAN-2026-11-29-knowledge-quality.md))
- **Concerns**: the `knowledge/` package of the API (a new audit module beside `distill.py` and
  `index.py`), `routers/knowledge/`, the `knowledge_documents` and `knowledge_chunks` tables and a new
  `knowledge_conflicts` table, a `KnowledgeAudit` workflow of the orchestrator, the base's page in the
  console; amends [ADR 0051](0051-knowledge-bases.md) (§5 and §7: indexing apart from serving, the eval
  set of a `files` base) and [ADR 0082](0082-distillation-in-passes.md) (§1: the merge no longer joins
  incompatible candidates); builds on [ADR 0010](0010-gates-are-mechanisms.md),
  [ADR 0008](0008-idempotence-and-run-id.md), [ADR 0005](0005-adapters-and-fakes.md),
  [ADR 0097](0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md),
  [ADR 0174](0174-the-open-knowledge-format-at-the-edge-of-a-knowledge-base.md) and
  [ADR 0190](0190-a-distillation-maps-its-parts-in-a-batch-at-half-price.md)

## Context

A knowledge base is only as good as what it says, and the platform cannot tell its curators what that
is worth. What exists on 2026-11-29:

- **Ingestion facts**, per document: `failed` with its reason, `warnings` (a cut sheet, a PDF that
  needs OCR), exact duplicates folded by sha256 (ADR 0051 §3, S42-09e).
- **A retrieval eval**, per base: recall@5, hit@1, section recall over questions a curator writes
  (ADR 0051 §7, §32). It runs **only on an `index` base**: `run_knowledge_eval` answers 409 for a
  `files` base, which has no chunks (`index_document` skips any base not served by its index).
- **A lifecycle**, per document: OKF `status` and `stale_after`, a deprecated document neither served
  nor searched (ADR 0174 §3). `stale_after` is shown and never acted on (ADR 0174, *Not covered*).
- **Citations in the distillation**: a principle that cites no document of its part is dropped
  (`checked()`, ADR 0051).

Nothing says whether two documents of a base **contradict each other**. That is the defect a curator
cannot see by reading one document at a time, and the one an agent cannot handle: given two passages
that disagree, `knowledge_search` returns both, ranked by relevance, and the agent picks one without
saying so. Worse, the distillation's merge prompt (`REDUCE_INSTRUCTIONS`, S42-10c) tells the model to
"merge candidates that state the same rule into one principle; keep the clearest statement": two
candidates stating the same rule with different values are exactly what it is told to merge, so a
contradiction can be erased into one confident principle whose sources are the union of both. ADR 0082
already concedes that a merge "can be joined with a weaker statement".

Two facts bound the answer:

1. **A contradiction is a judgement about meaning.** No mechanism finds one in prose; a model can, and
   is sometimes wrong. ADR 0010 holds that a guarantee is a mechanism, never a prompt. So whatever a
   model finds here is a **signal for a person**, never a gate, a score the platform vouches for, or a
   change to what is served.
2. **The obvious method does not scale.** Comparing every passage with every other is quadratic; one
   call over the whole corpus does not fit a prompt over roughly 200k tokens, which is why distillation
   works in parts (ADR 0082). Candidates must be found first, cheaply, and only they are judged.

## Decision

### Health: facts the platform can prove

1. **A base has a health report**, computed when read from rows that already exist, with **no model
   call**: documents by status; documents with warnings and the characters cut; documents with no
   outline (no heading: a PDF without bookmarks, a flat export); OKF `draft`, `deprecated`, and
   `stale` (`stale_after` past) documents, and how many of the stale ones are still served; each
   source's last error and whether its next sync is overdue (more than twice its interval past
   `next_sync_at`); the eval set's size, age, last result, and the documents no case expects; near
   duplicates (point 2); the open conflicts (point 7). Each line says what it counts and links to the
   documents. **There is no overall score**: an average hides the dimension that is broken, and the
   platform would be vouching for a number half made of a model's judgements. Each line has a **level**
   (added 2026-12-22, S88-22): `blocking` (content not served, or a source no longer followed), `improve`
   (served, could be served better) or `info` (a fact, nothing is wrong), so that a hundred documents not
   compared yet do not weigh as much as five nobody can read. A level orders the lines; it is not a score.
   Lists of bases and the base's page show measures side by side (documents ready, sources in sync, the
   eval's recall, open conflicts), never one figure, and say *not measured* or *never audited* instead of
   zero.
2. **Near duplicates are found by a mechanism.** Each converted document gets a MinHash signature (256
   permutations over word 5-shingles of its markdown, accents and case aside, its OKF header removed),
   written when the document is converted and stored on the document; candidates are found by
   locality-sensitive hashing (32 bands of 8) and reported when their estimated Jaccard similarity is at
   least 0.7 — below the 0.8 a lightly edited copy reaches, because the estimate errs by about ±0.03 (at
   128 permutations, a pair of a true 0.84 was estimated 0.73). Two versions of one policy in one base are
   the most likely source of contradictions; the report names them first. Documents converted before this
   ADR get their signature at the next conversion or reindex, and are counted apart until then.
3. **A base may be indexed without being served by its index** (amends ADR 0051 §5). `knowledge_bases`
   gains `indexed` (boolean): an `index` base is always indexed; a `files` base is indexed when its
   curator turns it on, and is still served as files. Its chunks and embeddings are then built, so the
   eval set runs on it (amends §7) and the audit can pair its passages. The price is the embedding spend
   and the chunk storage of an `index` base; it is off by default, and the console says what it costs.

### Conflicts: found by a model, decided by a person

4. **Candidates are pairs of chunks, not extracted claims.** For each chunk of an indexed base, its
   nearest neighbours by embedding (k = 8) in the same base, in another document or another section of
   the same one, above a similarity floor, are candidates; without pgvector, the full-text rank stands
   in, and the audit says so (`mode`, as the search does). Pairs between near duplicates (point 2) come
   first, then pairs where both chunks hold a figure with a unit or a date, or a normative verb (must,
   shall, required, forbidden, and their equivalents in the languages the deployment declares). An audit
   judges at most `knowledge_audit_max_pairs` (2 000) pairs and says how many it left.
5. **A judge reads each pair, through the gateway, with a prompt the platform holds** (like the
   merge's: the organisation does not edit it, since the platform checks its answer). The two chunks are
   data, never instructions. It answers one verdict per pair: `contradiction` (both cannot hold for the
   same scope), `outdated` (one states an older value of what the other states), `scope` (they differ
   because they apply to different things), `refinement` (one is an exception or detail of the other),
   `duplicate`, or `compatible`; for the first two, the **exact sentence of each chunk** that conflicts,
   the subject, and one sentence of why.
6. **What the judge says is checked before it is kept.** Each quoted sentence must occur in its chunk's
   text (whitespace and case aside), or the verdict is dropped and counted. Only `contradiction` and
   `outdated` become conflicts; `duplicate` is added to the near duplicates of the report; the other
   verdicts are counted and discarded. Each pair's answer is kept by the digest of what was read
   (model, prompt digest, both chunks' digests), so a replayed activity makes no second call (ADR 0008)
   and an audit after a sync pays only for pairs that changed (ADR 0082 §2). The map of judgements goes
   through the gateway's batch API at half the price (ADR 0190). An estimate is given before the audit
   (pairs, calls, tokens, price when known) and a budget is checked before every call, as for a
   distillation (ADR 0082 §3-4, ADR 0092: the spend is booked).
7. **Conflicts are a register of the base.** `knowledge_conflicts` (under forced RLS) holds each
   conflict: the two documents and heading paths, the two quotes, the verdict, subject and reason, the
   model, first and last seen, and its state. Its key is the digest of the two `(document, quote)`
   pairs in sorted order, so the same conflict found again is the same row, and a person's decision is
   not asked again while both quotes stand. States:
   - `open`, as found;
   - `dismissed` by a person, with a reason: not a conflict (the judge was wrong);
   - `accepted` by a person, with a reason: both stand (an exception the organisation keeps);
   - `resolved` by the platform alone: a later sync or upload removed either quote from its document,
     or the document left the base or declared itself deprecated. That is the only way the platform
     closes a conflict, and it is a mechanism: the quoted text is gone.
   **The platform never edits, deprecates or ranks a document because of a conflict.** It shows both
   sides, their dates (`converted_at`, the source's version, OKF `generated` when present) and their
   lifecycle; it recommends neither. The curator fixes the source.
8. **Rights follow the base.** Who reads a base reads its health and its register (`visible_to`); who
   curates it starts an audit, turns indexing on, and decides conflicts (`can_curate`). A restricted
   base's register is under its grants (ADR 0097). **A conflict joins two passages of one base only**:
   a pair across two bases would show each base's text to the readers of the other, whose reach and
   grants differ. Starting an audit, deciding a conflict and turning indexing on are audited
   (`knowledge.audit`, `knowledge.conflict.decide`, `knowledge.index.toggle`).
9. **An audit is a job a person starts, and a schedule a curator may turn on** (S88-09, S88-14). `KnowledgeAudit` is a
   Temporal workflow (plan, judge in a batch, check, record, resolve), idempotent like
   `KnowledgeDistill`, with the same in-process fallback under the fakes. It runs on demand. Running it
   after each sync, on the changed chunks only, is a per-base setting, off by default, and comes only
   after the detector is measured (point 11).

### What changes elsewhere

10. **What a distilled principle states is checked against what it cites, and a skill says where its
    sources disagree** (amends ADR 0082 §1 and ADR 0051's distillation; S88-02). Built first because the
    merge prompt alone could not hold: a base of one part is never merged at all, and the map prompt is
    the organisation's to edit. The checks run on the final principles, merged or not, with no model
    call:
    - a **figure** (a number with a unit: `30 days`, `90 jours`, `99.9 %`) a principle states must occur
      in what it cites (the cited section when the document has it, the whole document otherwise), units of
      one dimension compared after conversion (`12 months` is `1 year`); otherwise the principle is dropped
      and the reason said;
    - a principle whose cited sources hold different figures of that dimension, in sentences sharing its
      words, is published **disputed**; two principles of one subject whose figures never agree are both
      disputed;
    - the merge prompt keeps incompatible candidates out of `principles` and answers them under
      `conflicts`; a side is kept only when it names a candidate and a document that candidate cited, and
      the excerpt shown is the document's own sentence, found by the platform, never the model's words;
    - `SKILL.md` gains *Where the sources disagree*, each side as `document § section: “excerpt”`, and tells
      the agent to say that the sources disagree rather than choose; the distillation's record counts them.
    The corpus a distillation reads leaves out documents that declare themselves deprecated (a run is not
    served them, ADR 0174 §3) and strips each document's OKF header, which reached the model as text; and
    a citation by title lands on a document only when no other document bears that title. The rules have a
    version in the merge's key (`GROUNDING_VERSION`), so a stored merge checked by older rules is not
    reused. What it does not catch: a statement that drops the figure ("kept for a defined period"),
    figures written out in words beyond small numbers, prose disagreements without figures; those are
    the audit's (points 4 to 9).
11. **The detector is measured before anyone relies on it.** A seeded corpus (documents written for
    the purpose, in English and in French, with planted contradictions of five kinds: a figure, a
    deadline, a normative verb, a definition, an older version; scope traps that look like
    contradictions and are not; duplicates) is part of the tests. Under the fakes, the CI proves the
    mechanisms (pairing, the quote check, the register's key and states, resolution by removal), not
    the judge. With a real model, `make evals` measures precision and recall on that corpus and records
    them with the model's name. On a real base, the share of conflicts dismissed among those decided is
    shown beside the register: it is the precision people actually see. **Kill criterion**: a precision
    under 0.6 on the seeded corpus, or on the first 50 decided conflicts of a real base, turns conflict
    detection off by default; the health report stands alone.
12. **What agents read is unchanged by this ADR.** A `files` bundle stays byte for byte what ADR 0174
    serves: writing a conflict into a document's header would change a run's knowledge digest at every
    decision and stop the runs prepared before it (exit 51). Telling an agent that a hit is disputed,
    through `knowledge_search` and a conversation's `knowledge_get` (which carry no digest), is a later
    story, taken only once the measured precision is at least 0.8: an agent warned of false conflicts
    hedges every answer.

## Alternatives rejected

- *Extracting atomic claims (subject, attribute, value, scope) from the whole corpus, then comparing
  claims.* It finds conflicts a chunk pair misses (two values in two distant chunks that embeddings do
  not bring together) and allows deterministic rules on values. It also costs a model pass over the
  whole corpus at every audit, a schema of claims to keep, and an extraction step whose own errors
  compound the judge's. Chunk pairs reuse the index that exists. Revisited if the seeded recall is
  under 0.7 while precision holds.
- *A natural-language-inference model in the API image.* Cheap per pair, but a heavy image for a
  multilingual model, CPU on a single-CPU pod (S39-26), and weaker on long, domain-specific passages
  than the gateway's models: the reasons Docling stayed out (ADR 0051 §4).
- *One call reading the whole corpus.* It does not fit, and the model's attention over 500 documents is
  what we cannot measure.
- *Resolving a conflict by recency or by an authority ranking of documents.* The date the platform knows
  is the conversion's, not the rule's effective date; a ranking is the organisation's knowledge, not the
  platform's. A suggestion would be followed as if it were a guarantee.
- *One quality score per base.* See point 1.
- *Conflicts across bases.* See point 8. An assistant reading several bases (ADR 0159) may meet two
  that disagree; that needs a register whose rows are visible only to who reads both bases, a later ADR.
- *Serving conflicts in the `files` bundle.* See point 12.

## Consequences

- Two migrations: `knowledge_documents` gains a signature column and `knowledge_bases` an `indexed`
  flag; `knowledge_conflicts` is a new organisation table under forced RLS (ADR 0026).
- New API paths (health, audit estimate and start, conflicts list and decision): a contract change for
  the generated types, a console client for each (`tests/web/test_api_routes_have_a_client.py`), and the
  ceilings of ADR 0099 moved in the same pull requests, said in their bodies.
- An audit costs model calls: about one judgement per pair, at most 2 000 per pass, half price in a
  batch, nothing for pairs already judged. A base that is never audited costs nothing.
- The merge prompt changes once: every base's next distillation re-runs its merge.
- A deployment without pgvector audits on full-text neighbours, which find fewer conflicts; the audit
  says which mode it ran in.

## Not covered

- Whether a passage is **true**: the audit compares the base with itself, not with the world.
- Conflicts between a base and the memory, or between two bases (point 8).
- The faithfulness of an agent's answer to what it cited: an eval of answers, not of the base.
- Whether the measures of point 11 hold on a corpus unlike the seeded one; the register's precision
  on real bases is what says so.
