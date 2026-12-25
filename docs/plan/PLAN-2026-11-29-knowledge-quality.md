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

## 0 bis. The review of 2026-11-30: what was confirmed in the code

A read-only review of the knowledge package, each finding reproduced on the code at `b88c3e3` (fakes, or the
local PostgreSQL 16). Fixed in S88-02: deprecated documents and OKF headers reached the distillation; a
citation by a title two documents share landed on the last one; nothing checked what a principle states.
The rest are stories S88-15 to S88-21:

| # | Confirmed | Effect | Story |
|:--|:--|:--|:--|
| 1 | The index is `to_tsvector('simple', text)` (accents kept) while the query strips accents and ORs every token | In full-text mode a French question matches no accented word and ranks by `de`, `la`, `des`; in hybrid mode half the fusion is that noise. The tests run on SQLite, where both sides strip accents: CI cannot see it | S88-15 |
| 2 | A sync skips an existing document whose new bytes equal another document's, and moves its cursor on | The old text is served for good (reproduced: "30 days" still found after the file said "90 days"); an unreadable item is skipped the same way | S88-16 |
| 3 | A workbook's title is its first sheet's name; chunks are prefixed by the title only; a cut table loses its header row | Every workbook whose first sheet is `Sheet1` shares one title; a chunk of rows has no column names and no file name | S88-17 |
| 4 | Search hits carry no lifecycle; a date-only `stale_after` is never stale | An `index`-mode agent cannot know a hit is a draft or out of date | S88-18 |
| 5 | The excerpt is the first 600 of up to 1 200 characters | A hit whose answer is in its second half shows an excerpt without it | S88-19 |
| 6 | A distillation piece of a long section starts with no heading; the cut is not fence-aware | The model cannot cite the section; a `#` comment in a fenced block is taken for a heading | S88-20 |
| 7 | The eval matches expected documents by title and counts names, not documents | Title collisions inflate recall and hit@1; one document named twice counts twice | S88-21 |

Doubts, not verified, left as findings: chunks do not record their embedding model (two models of one
dimension would be compared silently); a twin lookup in the sync uses `scalar_one_or_none()` and would
fail the whole sync if two rows ever shared a digest; results have no source diversity.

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
| S88-02 | 1 | M | A distilled principle holds to what it cites; a skill says where its sources disagree | — |
| S88-03 | 1 | M | A base's health report, with no model call | — |
| S88-04 | 1 | M | The seeded corpus: planted contradictions, traps and duplicates | — |
| S88-07 | 1 | M | A base may be indexed without being served by its index | — |
| S88-15 | 1 | M | French full text: the same normalisation on both sides, a query that is not an OR of every word | — |
| S88-16 | 1 | M | A sync never keeps a stale twin, nor moves its cursor past a transient failure | — |
| S88-17 | 1 | M | A workbook is titled by its file, and a cut table keeps its header | — |
| S88-18 | 1 | S | A search hit says its document's lifecycle; a date-only `stale_after` is read | — |
| S88-19 | 1 | S | A hit's excerpt is the part of its chunk that answers | — |
| S88-20 | 1 | S | A distillation piece keeps its heading path, and cuts outside fences | — |
| S88-21 | 1 | S | The eval names documents by id, and refuses an ambiguous name | — |
| S88-05 | 2 | M | Measure: a probe on a real base's export, go or no-go | S88-04 |
| S88-06 | 2 | M | Near duplicates by MinHash, in the health report | S88-03 |
| S88-08 | 2 | M | The conflict register: table, rights, decisions, resolution by removal | S88-01 |
| S88-10 | 2 | M | The console's health panel | S88-03 |
| S88-09 | 3 | L | The audit: pairs, a judge in a batch, the quote check, a budget | S88-04, S88-05, S88-07, S88-08 |
| S88-11 | 4 | M | The console's conflicts tab | S88-09, S88-10 |
| S88-12 | 4 | M | The detector measured with a real model; the register's precision shown | S88-09 |
| S88-13 | 5 | M | A disputed hit says so, in a search and a conversation's read | S88-12 |
| S88-14 | 5 | S | An audit after each sync, on the changed chunks only | S88-12 |
| S88-22 | 6 | M | A health line has a level and says why; a list carries what a base's state is read from | S88-03, S88-08 |
| S88-23 | 6 | M | A base's health is seen from the list, measured at the top of its page, and leads to what it counts | S88-10, S88-22 |
| S88-31 | 6 | S | A file a source has and the base does not is still said after the next sync | S88-22 |
| S88-32 | 6 | S | An eval run on an empty index is not a search quality of 0 % | S88-23 |
| S88-33 | 6 | S | The first of each ranking always has a seat among a search's answers | S88-32 |
| S88-34 | 6 | S | A document takes one seat among a search's answers while others wait | S88-33 |
| S88-35 | 6 | M | A reranking model may order a search's passages, off by default (ADR 0381) | S88-34 |

```
wave 0  00 plan · 01 ADR
wave 1  02 grounding · 03 health · 04 seeded corpus · 07 index apart from serving   (independent)
        15 French full text · 16 sync twins · 17 workbooks · 18 lifecycle on hits · 19 excerpts
        20 distillation pieces · 21 eval by id                                  (the review's fixes)
wave 2  05 probe on a real base (04) · 06 near duplicates (03) · 08 register (01) · 10 health panel (03)
        ── D2, D3, D4 decided on S88-05's numbers ──
wave 3  09 the audit (04, 05, 07, 08)
wave 4  11 conflicts tab (09, 10) · 12 measured (09)
        ── D3 again: 0.8 or stop at the register ──
wave 5  13 disputed hits (12) · 14 audit after sync (12)
wave 6  22 levels and reasons (03, 08) · 23 seen from the list and actionable (10, 22)
        31 files left out stay said (22) · 32 an eval of an empty index is no score (23)
```

Waves 1 and 2 deliver value whatever the probe says: a distilled skill stops erasing contradictions and
inventing figures, curators see their base's health, a `files` base gets an eval, and the defects the
review of 2026-11-30 (section 0 bis) confirmed in what agents are served are fixed. If S88-05 says no-go, the stream ends after wave 2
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

### S88-02 · fix(api): a distilled principle holds to what it cites; a skill says where its sources disagree

- Grown from S to M once the code was read: a base of one part is **never merged** (`step_reduce` publishes
  the map's principles as they are), so a rule in the merge prompt alone would have left most bases
  unchanged. The checks run on the final principles, merged or not, with no model call (ADR 0346 §10):
  figures checked against what is cited, disputed principles marked, two principles of one subject that
  never agree marked, the merge's own `conflicts` kept only with the documents' sentences.
- `SKILL.md` gains *Where the sources disagree*; the distillation's record counts `conflicts`; the console's
  label says "sources disagree in N places" and no longer calls every drop "no source".
- The corpus leaves out deprecated documents and OKF headers; a citation by a shared title is refused.
- **Accepted when**: `apps/api/tests/test_knowledge_grounding.py` holds each check, red with it removed: no
  grounding in the reduce, deprecated documents kept, no dispute check, no cross-principle check, the
  model's words taken as an excerpt, titles matched when ambiguous; a base of one part whose two documents
  disagree publishes both excerpts; the merge digest follows the rules' version.
- **Does not prove**: that a real model follows the merge rule; S88-12 measures it. It cost every base one
  new map pass (the parts' text changed with the headers removed).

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

### S88-15 · fix(api): French full text, the same normalisation on both sides

> **Adapted on 2026-12-21.** Folding accents on both sides and a language's other forms of a word reached main
> first (#3084, S93-04, ADR 0291). This story keeps its other half: the query asks content words only.

- The index and the query normalise alike: an `unaccent`-wrapped `simple` configuration, or a language
  configuration chosen per base, with stopwords; the query built with `websearch_to_tsquery`, not an OR of
  every token. A migration rebuilds the index (human review: a migration).
- **Accepted when**: a PostgreSQL test (`tests/` marked for the real database) finds `sécurité` from
  `securite`, `politiques` from `politique`, and ranks a chunk about `chiffrement` above one made of `de la`;
  red against the current index. The SQLite path keeps its behaviour.

### S88-16 · fix(api): a sync never keeps a stale twin, nor moves its cursor past a transient failure

- A changed item whose bytes equal another document's updates its own document (or removes it, said in
  the summary), never skips it; an item unreadable for a transient reason goes into a retry list kept with
  the cursor, and is fetched again at the next pass.
- **Accepted when**: the reproduction of the review (a fake SharePoint source, `policy.md` overwritten with
  `policy-final.md`'s bytes) leaves no document serving the old text; an unreadable item is fetched at the
  next sync; each red with its change removed.

### S88-17 · fix(api): a workbook is titled by its file, and a cut table keeps its header

- A converted workbook's title is its file name's stem (or its core properties' title); a chunk's prefix
  names its document's file; a table cut across chunks repeats its header and separator lines.
- **Accepted when**: `tva-2025.xlsx` is titled `tva-2025`; every chunk of a 2 000-row sheet starts with
  the header row; red with each change removed. Existing documents change at their next conversion.

### S88-18 · fix(api): a search hit says its document's lifecycle; a date-only `stale_after` is read

- `knowledge_search` hits carry `status` and `stale`; `stale_after: 2025-01-01` is the end of that day UTC.
  A contract change (the citation's shape).
- **Accepted when**: a hit of a draft and of a stale document says so; a date-only value is stale the day
  after; red without each.

### S88-19 · fix(api): a hit's excerpt is the part of its chunk that answers

- The excerpt is centred on the chunk's sentence that best matches the question, within the same length.
- **Accepted when**: a chunk whose answer sits in its second half yields an excerpt holding it; red with
  the first-600-characters cut.

### S88-20 · fix(api): a distillation piece keeps its heading path, and cuts outside fences

- `cut_document` repeats the heading path at the top of each piece of a long section and finds headings
  with the fence-aware scanner the chunker uses.
- **Accepted when**: piece 2 of a long section starts with its heading path; a `# comment` in a fenced block
  starts no piece; red with each change removed.

### S88-21 · fix(api): the eval names documents by id, and refuses an ambiguous name

- Each expected name resolves once to a document id (file name first, a title only when unique); an
  ambiguous name is refused when the eval set is saved; recall counts documents, not names.
- **Accepted when**: two documents sharing a title make the eval set refuse that title; a document named
  by its file name and its title counts once; red with each change removed.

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

### S88-22 · feat(api): a health line has a level and says why, and a list carries a base's state

Added 2026-12-22 from the first production use. Five documents of a real base had failed: the health card
named them as plain text, and the reason (a PDF with no text) and the original's address were only in the
documents table. Every base also showed as many "to fix" lines as it had documents, for facts nobody has
to act on.

- Each line has a `level` (`blocking`, `improve`, `info`); an item carries its `error`, its `source_url` and
  `needs_new_file`, true when converting the same bytes again cannot succeed.
- Documents the index refused (`index_failed`) get their own line: the report left them out of every count.
  `not_in_eval` is absent when the base has no eval set: the eval part already says so.
- A base carries `sources_failing`, `sources_overdue` and `conflicts_open`, in a listing too, read in one
  query each for the page and by the report's own rules.
- **Accepted when**: each is tested on a base built with that state, the listing's queries are counted, and
  the contract and its types agree.

### S88-23 · feat(web): a base's health is seen from the list, and leads to what it counts

- The registry and a project's knowledge page show a Health column (in place of the state) and a Search
  quality column, sorted worst first, with a filter on the bases that need attention.
- The base's page opens on four measures, first in its overview tab, each a link to the tab that shows what
  it measures. No score, no green, and *not measured* or *never audited* instead of a zero.
- The health card groups its lines by level; a document opens, a failure says why, links to its original and
  offers a retry only where one can work. The filter and the open document are in the address.
- **Accepted when**: vitest covers each of these, in English and in French for the texts.

### S88-31 · fix(api): a file a source has and the base does not is still said after the next sync

Added 2026-12-22 from a reading of the production bases. A presentation over the upload ceiling was in the
summary of the pass that met it; a delta lists a change once, so the next pass erased the only trace.

- The files left out are kept with the source's cursor, with their reason, like the files to fetch again
  (S88-16): too large, unreadable, refused, or over the base's document ceiling. A format the base never
  converts and a second copy of the same bytes are not missing documents.
- The health report has a `left_out` line, `blocking`, which leads to the sources.
- **Accepted when**: the line stays after a delta that no longer lists the file, and goes once the file is
  read, deleted, or absent from a complete listing.

### S88-32 · fix(api, web): an eval run on an empty index is not a search quality of 0 %

- A base whose search finds every answer showed 0 % for four days: its eval had run before its first
  document was indexed. Such a run reads as *not measured*, and asks to be run again.
- **Accepted when**: the list, the page and the report agree, and a full index's 0 % stays a 0 %.

### S88-33 · fix(api): the first of each ranking always has a seat among a search's answers

Measured 2026-12-23 on two production bases with 39 questions, some of them in another language than the
document that answers. A French question on an English page shares no word with it: the page its meaning puts first
was in one ranking only, and fell behind pages both rankings held low.

- The fusion keeps its order; the first of each ranking that fell out of the `k` answers takes the last seat.
  No model is called and nothing is configured. Simulated: 37 of 41 expected documents in the first five, not 35. Under three answers, the fusion stands.
- **Rejected, measured on the same questions**: asking the question in both languages and fusing the answers.
  None of four ways to merge the two searches improved both bases, and each costs a second search and a translation.
- **Accepted when**: a chunk first by meaning that shares no word with the question is among the five answers, and
  the first two answers are the fusion's.

### S88-34 · fix(api): a document takes one seat among a search's answers while others wait

Measured 2026-12-24 on the same 39 questions in production: 40 of the 41 expected documents are among the first
20 passages, and 34 among the first five. 62 of the 195 seats went to a second passage of a document already
answered.

- Each document is seated by its best passage; a second passage comes back only when there are fewer documents
  than seats, so a search in one document is unchanged. Replayed on these answers: 37 of 41, and none lost. Two
  passages per document gained nothing.
- **The price**: a reader sees one passage of the best document, not two or three, and reads the document for the
  rest (`knowledge_read`). An eval that names a section can lose it when another section of the document is
  its best passage.
- **Accepted when**: the answers name as many documents as there are seats when enough documents rank.

### S88-35 · feat(api, web): a reranking model may order a search's passages, off by default

Decided by [ADR 0381](../adr/0381-a-reranking-model-may-order-a-search-s-passages.md), which carries the measures: the
right document is first for 62 % of 39 questions with the fusion, about 85 % when a small open model orders its passages.

- A step between the fusion and the seats, the settings, the usage `rerank` in the catalogue, `reranked` in a
  search's answer and an eval's result, a row of the data policy's report.
- **Accepted when**: with no model named, no call is made and the answers are those of S88-34; a model the
  organisation does not admit is sent nothing; a model that is down, slow or answers in part changes no answer.
- **Not in the story**: where the model runs, which a deployment decides.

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

About 28 agent-days (S ≈ ½ d, M ≈ 1½ d, L ≈ 4 d), of which about 6½ are the review's fixes (S88-15 to
S88-21); the critical path is S88-04, S88-05, S88-09, S88-12, S88-13, about 10 agent-days, plus the time a
base's owner takes to label 50 rows. Waves 1 and 2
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
