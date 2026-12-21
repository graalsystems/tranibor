# Plan — 2026-11-29: a knowledge base is audited, its health by mechanisms, its conflicts by a model and a person (stream S88)

Two questions asked of a real base on 2026-11-29: **how good is what this knowledge base says, and which
of its passages contradict each other?** The platform answers neither. It knows facts about each
document (converted or failed, cut, deprecated) and, for an `index` base only, how well a curator's
questions find their documents. It does not put those facts together, and nothing in it looks at two
documents at once. Meanwhile the distillation's merge is told to fold candidates that "state the same
rule" into one: two candidates stating the same rule with different values are folded too.

Checked against `main` at `b88c3e3`. This page changes no code. ADR: **0346** (written as 0230, renumbered: 0230 and 0246 were taken), written in wave 0
(story S88-01). When this page and the code disagree, the code wins and the page is a bug.

Status words: **exists** (in the code), **missing**, **unknown** (only a run on a real base can say).

---

## 0. What the code does

| Question | Status | Where |
|:--|:--|:--|
| Which documents failed, were cut, need OCR | exists, per document | `knowledge_documents.status`, `error`, `warnings` (S42-09e) |
| Exact duplicates | exists: the same bytes are one document | sha256 digest (ADR 0051 §3) |
| Near duplicates (two versions of one policy) | **missing** | — |
| Retrieval quality | exists, `index` bases only (409 on a `files` base) | `knowledge/index.py` `evaluate()`; `routers/knowledge/search.py` |
| Lifecycle | exists, shown; `stale_after` never acted on | `knowledge/okf.py` (ADR 0174) |
| Sources failing or late | exists per source, not summarised | `knowledge_sources` last sync, last error, `next_sync_at` |
| One view of the base's health | **missing** | — |
| Contradictions between passages | **missing** | — |
| The distillation's merge keeps a contradiction apart | **missing**: told to merge "the same rule" | `knowledge/distill.py` `REDUCE_INSTRUCTIONS` |
| An agent told that two hits disagree | **missing** | `knowledge_search`, `knowledge_get` |

## 1. What could not be decided from the code

1. **Whether contradictions are frequent enough in a real base to be worth a model's time.** A curated
   base may suffer more from staleness and duplicates than from contradictions. Unknown until a probe
   runs on a real base's export (S88-05).
2. **The judge's precision on real text**, in French and in English, with the gateway's models. A
   detector whose findings are mostly wrong is worse than none: people stop reading the register.
3. **The recall of embedding neighbours** as candidates: two conflicting sentences worded very
   differently may never be paired.
4. **The cost on the largest base an organisation holds** (ADR 0082's base held 2.2 M characters).
5. **Who decides a conflict** when the base mirrors a SharePoint site its curators do not own.

## 2. Decisions

| # | Decision | Recommendation | Who |
|:--|:--|:--|:--|
| D1 | What the audit compares | **Passages of one base only.** A pair across two bases would show each base's text to the other's readers (ADR 0346 §8) | ADR 0346 |
| D2 | How candidates are found | **Chunk pairs by embedding neighbours**, prioritised by near duplicates, figures and normative verbs; claim extraction only if the seeded recall is under 0.7 | project lead, after S88-05 |
| D3 | Go, no-go | Conflicts are built (S88-09) only if the probe's precision is **at least 0.6** on the hand-labelled top 50 of a real base; agents are told (S88-13) only at **0.8** measured | project lead, after S88-05 and S88-12 |
| D4 | The judge's model | Measure `platform/standard` and one cheaper alias in S88-05; take the cheaper one if its precision is within 0.05 | project lead, after S88-05 |
| D5 | Who decides a conflict | **The base's curators** (`can_curate`): no new role | ADR 0346 |
| D6 | Languages of the normative lexicon | **English and French first**; a deployment declares more | ADR 0346 |

---

## 3. Stories and order

| Story | Wave | Size | Title | Depends on |
|:--|:-:|:-:|:--|:--|
| S88-00 | 0 | S | This plan, the backlog and the status rows | — |
| S88-01 | 0 | S | ADR 0346: a knowledge base is audited | — |
| S88-02 | 1 | S | The distillation's merge keeps incompatible candidates apart | — |
| S88-03 | 1 | M | A base's health report, with no model call | — |
| S88-04 | 1 | M | The seeded corpus: planted contradictions, traps and duplicates | — |
| S88-07 | 1 | M | A base may be indexed without being served by its index | — |
| S88-05 | 2 | M | Measure: a probe on a real base's export, go or no-go | S88-04 |
| S88-06 | 2 | M | Near duplicates by MinHash, in the health report | S88-03 |
| S88-08 | 2 | M | The conflict register: table, rights, decisions, resolution by removal | S88-01 |
| S88-10 | 2 | M | The console's health panel | S88-03 |
| S88-09 | 3 | L | The audit: pairs, a judge in a batch, the quote check, a budget | S88-04, S88-05, S88-07, S88-08 |
| S88-11 | 4 | M | The console's conflicts tab | S88-09, S88-10 |
| S88-12 | 4 | M | The detector measured with a real model; the register's precision shown | S88-09 |
| S88-13 | 5 | M | A disputed hit says so, in a search and a conversation's read | S88-12 |
| S88-14 | 5 | S | An audit after each sync, on the changed chunks only | S88-12 |

```
wave 0  00 plan · 01 ADR
wave 1  02 merge fix · 03 health · 04 seeded corpus · 07 index apart from serving   (independent)
wave 2  05 probe on a real base (04) · 06 near duplicates (03) · 08 register (01) · 10 health panel (03)
        ── D2, D3, D4 decided on S88-05's numbers ──
wave 3  09 the audit (04, 05, 07, 08)
wave 4  11 conflicts tab (09, 10) · 12 measured (09)
        ── D3 again: 0.8 or stop at the register ──
wave 5  13 disputed hits (12) · 14 audit after sync (12)
```

Waves 1 and 2 deliver value whatever the probe says: the merge stops erasing contradictions, curators
see their base's health, a `files` base gets an eval. If S88-05 says no-go, the stream ends after wave 2
minus S88-08, and ADR 0346 is amended to keep its health half only.

### S88-00 · docs(plan): a knowledge base is audited

- This page, stream S88 in `08-backlog.yaml` with one entry per story heading below, a status row per
  story in `status/S88.md`, the index line in `STATUS.md` and `00-index.md`.
- **Accepted when**: `tests/docs/test_plan_s88_in_backlog.py` finds every `### S88-NN ·` heading in
  the backlog, no S88 story the page lacks, and every dependency before its story; red with one
  backlog entry removed.

### S88-01 · docs(adr): 0346, a knowledge base is audited

- Records D1, D5 and D6, and the shape of D2 and D3 with their thresholds; amends ADR 0051 §5 and §7
  and ADR 0082 §1. Status `proposed` until the project lead merges it.
- **Accepted when**: the ADR is indexed (`tests/docs/test_adr_index.py`) and its links resolve
  (`tests/docs/test_links.py`).

### S88-02 · fix(api): the distillation's merge keeps incompatible candidates apart

- `REDUCE_INSTRUCTIONS` gains one rule: candidates that state the same rule with incompatible values
  are not merged; they are answered under `conflicts: [{subject, statements: [{statement, sources}]}]`.
  The platform checks each statement's sources as it checks a principle's (a source not cited by the
  candidates is dropped), and `render()` lists the conflicts in `references/sources.md` under their own
  heading, for the person who approves the version. The fake distiller's merge answers a conflict when
  two candidates share a title and differ in their statement.
- No contract change: the conflicts live in the skill's files, not in the API's answer.
- **Accepted when**: a merge test with two candidates "logs are kept 30 days" and "logs are kept one
  year" publishes no principle carrying either value alone, and a `references/sources.md` naming both,
  red with the rule's handling removed; the merge digest changes with the prompt (one test).
- **Does not prove**: that a real model follows the rule; S88-12 measures it on the seeded corpus.

### S88-03 · feat(api): a base's health report, with no model call

- `GET /orgs/{org}/knowledge/{slug}/health` (reader of the base): the lines of ADR 0346 §1 except near
  duplicates (S88-06) and conflicts (S88-08), each with its count and the document ids it counts. Read
  from existing rows; the OKF fields from the head of each document only (`okf.HEAD_CHARS`), as the
  listing does, so a large base is not loaded whole. A source is overdue when `now` is past
  `next_sync_at` by twice its interval; a `manual` source is never overdue.
- A contract change (the generated types), a console client (`tests/web/test_api_routes_have_a_client.py`),
  and ADR 0099's ceilings moved in the same PR, said in its body.
- **Accepted when**: one test per line, each on a base built to have exactly that defect, red with the
  line's computation removed; a base of 2 000 documents answers in under a second on SQLite with the
  markdown column never loaded (a query count or a deferred-column assertion).

### S88-04 · test(knowledge): the seeded corpus

- A fixture base of about 30 short documents in English and French: 20 planted contradictions (4 each:
  a figure, a deadline, a normative verb, a definition, an older version), 10 scope traps (the same
  figure differing between production and development, a rule and its written exception), 6 near
  duplicates, and a labels file naming each planted pair by document and sentence, with its kind.
  French text carries `lang: fr-ok` where `tools/check_english.py` requires it.
- A loader for tests and for `make evals` (S88-12), and a fake judge that answers from the labels file,
  so the pipeline's mechanisms are tested on a corpus whose truth is known.
- **Accepted when**: a test checks that every labelled sentence occurs verbatim in its document (the
  labels cannot drift from the text), red with one sentence edited.
- **Does not prove**: that real bases look like this one. It is written by the people who build the
  detector, and measures what they imagined; S88-05 and the register's own precision (S88-12) are the
  checks against that bias.

### S88-05 · measure(knowledge): a probe on a real base's export, go or no-go

- A script under `tools/` that reads an OKF export (ADR 0174 §6), chunks it with the API's own
  chunker, embeds through the gateway, builds the candidate pairs of ADR 0346 §4, judges them with the
  prompt S88-09 will ship, applies the quote check, and writes a CSV of the top 50 verdicts for hand
  labelling, plus the spend. Run on the seeded corpus first, then on a real base whose owner hands over
  the export and labels the 50 rows.
- Records in this story's status row: pairs per document, the share of verdicts dropped by the quote
  check, precision on the labelled 50 for two models (D4), the time and the spend, and how many of the
  true conflicts sit between near duplicates.
- **Accepted when**: the numbers are in the status row with the model names and the base's size (not
  its name or content), and D2, D3 and D4 are answered from them in this page's table.
- **Does not prove**: recall on the real base (nobody knows its true conflicts); only precision.

### S88-06 · feat(api): near duplicates by MinHash, in the health report

- A signature column on `knowledge_documents` (128 integers), written at conversion (in the
  conversion's child process or the offload worker, never on the event loop: S39-26), for the markdown
  without its OKF header. Banding finds candidates; the report lists pairs whose estimated similarity
  is at least 0.8, with the estimate. Documents without a signature are counted as such until their
  next conversion or reindex.
- **Accepted when**: the seeded corpus's 6 near duplicates are found and none of its distinct documents
  is paired (a test, red with the banding removed); a reindex fills missing signatures; the migration
  is reversible.

### S88-07 · feat(api): a base may be indexed without being served by its index

- `knowledge_bases.indexed`: always true for an `index` base; a curator may turn it on for a `files`
  base, which then gets chunks and embeddings and is still served as files. `run_knowledge_eval`
  accepts an indexed `files` base. `knowledge_search` keeps serving `index` bases only: serving does
  not change. Turning it on is audited and the console states the embedding cost.
- **Accepted when**: a `files` base with `indexed` gets chunks after a conversion and runs its eval,
  red without the flag's branch in `index_document`; a run's `files` bundle and knowledge digest are
  byte for byte unchanged by the flag (a test).

### S88-08 · feat(api): the conflict register

- `knowledge_conflicts` under forced RLS (ADR 0026): documents, heading paths, quotes, verdict, subject,
  reason, model, `first_seen`, `last_seen`, `state`, `decided_by`, `decided_at`, `decision_reason`; a
  unique key per base on the digest of the two sorted `(document, quote)` pairs. Routes: list (reader of
  the base; filter by state), decide (`dismissed` or `accepted`, a reason required; curator). Resolution
  by removal: after a document's conversion or removal, its open conflicts whose quote no longer occurs
  in its markdown, or whose document declares itself deprecated, become `resolved`.
- A contract change, a console client, ADR 0099's ceilings, `knowledge.conflict.decide` in the audit.
- **Accepted when**: a person without the base's reading gets 404 on its register (the base's rule);
  re-inserting the same pair updates `last_seen` and keeps a `dismissed` state; editing a quoted
  sentence out of a document resolves its conflict at the next conversion; each red with its branch
  removed. The RLS test of every organisation table covers the new one.

### S88-09 · feat(orchestrator): the audit

- `KnowledgeAudit` (Temporal; the same steps in-process under the fakes): plan the pairs (ADR 0346 §4,
  `knowledge_audit_max_pairs`), estimate (`GET …/audit/estimate`), judge through the gateway's batch
  adapter (ADR 0190) with the platform-held prompt, check the quotes, upsert the register, record the
  counts (pairs judged, verdicts per kind, dropped by the quote check, left over the cap) and the spend
  in the ledger (ADR 0092). Each pair's answer is kept by digest; a replay makes no call. A budget is
  checked before each call; over it, the audit stops and records nothing it has not checked.
- **Accepted when**: on the seeded corpus with the fake judge, the 20 planted conflicts land in the
  register and the 10 traps do not; a verdict quoting a sentence that is not in its chunk is dropped and
  counted; a second audit with no change makes no call; an audit after one document changed judges only
  that document's pairs; an audit over budget publishes nothing. Each red with its mechanism removed.
- **Does not prove**: the judge's quality (S88-12); the batch API on a real gateway beyond what ADR 0190
  proved.

### S88-10 · feat(web): the console's health panel

- On the base's page, the health report as lines with counts, each opening the documents it counts.
  No score, no colour for "good": a line is neutral at zero and shown otherwise.
- **Accepted when**: vitest renders each line from a recorded answer and the documents link; the web
  coverage floor holds.

### S88-11 · feat(web): the console's conflicts tab

- The register, open first, each conflict as its two quotes side by side with their documents,
  sections, dates and lifecycle; dismiss and accept with a reason, for curators; the audit's estimate
  and start, its counts and its mode. The tab says what a conflict is not: a verdict on which document
  is right.
- **Accepted when**: vitest covers a decision, the estimate's confirmation, and a reader who cannot
  decide; the web coverage floor holds.

### S88-12 · evals: the detector measured with a real model

- `make evals` runs the audit on the seeded corpus with the deployment's judge and records precision and
  recall per kind of contradiction, with the model's name and date. The base's page shows, beside its
  register, the share dismissed among conflicts decided (the precision its curators see) once at least
  20 are decided.
- **Accepted when**: the eval's numbers are recorded in this story's status row for the model D4 chose;
  a unit test computes the register's precision from decided rows, red with dismissed rows counted as
  confirmed. D3's second threshold is answered here.

### S88-13 · feat(api): a disputed hit says so

- Only if S88-12 measured precision at least 0.8. A `knowledge_search` hit and a conversation's
  `knowledge_get` section carry the open conflicts that quote it: the other document, its section, the
  subject. The prompt tells the agent to say that sources disagree and cite both. Neither carries a
  digest, so no run stops. A `files` bundle stays unchanged (ADR 0346 §12).
- A contract change (the citation's shape) and the sidecar's tool text.
- **Accepted when**: a search over the seeded corpus returns the planted conflict on its hit, red
  without the join; a dismissed conflict is not carried; an evals case asks a question whose answer is a
  planted conflict and checks that the answer cites both documents (by its citations, not by a judge).

### S88-14 · feat(orchestrator): an audit after each sync

- A per-base setting, off by default: after a sync or an upload that changed documents, an audit of
  the changed chunks' pairs only, under the base's budget.
- **Accepted when**: a sync that changed one document starts an audit judging only its pairs, and a sync
  that changed nothing starts none; red with the trigger removed.

## 4. What every story must keep true

| Invariant | Held by |
|:--|:--|
| What a run is served (bundle, digest) does not change before S88-13, and a `files` bundle never | S88-07's and S88-13's tests |
| The health report makes no model call | S88-03 (no gateway in its test's fakes) |
| Every conflict kept quotes its two sentences verbatim | S88-09 |
| The platform never edits, deprecates or ranks a document because of a conflict | S88-08, S88-09 (no write to `knowledge_documents` from the audit) |
| A conflict is read only by who reads its base, and joins one base | S88-08 |
| Every model call is estimated, budgeted and booked | S88-09 |
| Every API path has a console client and moves ADR 0099's ceilings | S88-03, S88-08, S88-09 |

## 5. Effort and where this plan may be wrong

About 21 agent-days (S ≈ ½ d, M ≈ 1½ d, L ≈ 4 d); the critical path is S88-04, S88-05, S88-09,
S88-12, S88-13, about 10 agent-days, plus the time a base's owner takes to label 50 rows. Waves 1 and 2
are worth taking even if the rest is never built.

What could make this plan wrong:

- **Contradictions may be the minor problem.** If the probe finds few true conflicts and many near
  duplicates and stale documents, the right product is the health report and a way to retire old
  versions, not a detector. S88-05 is placed before any register code for that reason.
- **False positives decide adoption.** A register that is 50 % wrong is ignored within a week, and then
  so is every true conflict in it. Hence the thresholds of D3 and the precision shown to curators.
- **Embedding neighbours miss some conflicts**, and nobody will know which: recall on a real base is
  unmeasurable without a labelled real base. The seeded recall is an optimistic bound.
- **The seeded corpus measures our own imagination** (S88-04). It proves the mechanisms; only real
  decisions prove the judge.
- **The register can become a backlog no one empties.** It shows the age of open conflicts; if the
  oldest grow past a quarter, the stream has produced work, not quality.
- **Assistants that read several bases** meet contradictions across bases, which D1 leaves out.

## 6. Not decided here

- Conflicts across bases, and between a base and the memory (a later ADR, ADR 0346 §8).
- Whether a passage is true: the audit compares the base with itself.
- An eval of an agent's answers beyond S88-13's citation check.
