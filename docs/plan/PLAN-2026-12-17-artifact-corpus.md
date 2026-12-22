# Plan — 2026-12-17: the corpus that measures artifacts (stream S97, story S97-02)

ADR 0309 §6 says the quality of an artifact is measured on a corpus of real requests before any change to how
artifacts are made is accepted. This page lists the cases of that corpus by their **shape**: what was asked, what
the input looks like, what a right answer shows, and which level of ADR 0309 §1 answers it. It changes no code.
When this page and the code disagree, the code wins and the page is a bug.

**No real data enters this repository.** The deliverables the cases come from belong to an operator; they were read
outside the repository and only their shape is written here. Every name, figure, file and tool result of a case is
invented, and invented so that a right answer can be checked: the totals a correct page shows are written in the
case.

Status words: **exists**, **partial**, **missing**.

---

## 0. Where the cases come from

Three deliverables an operator already makes with a general assistant, in its own visual identity, read on
2026-12-17:

| Deliverable | What it does | Level (ADR 0309 §1) | What Tranibor lacks for it today |
|:--|:--|:--|:--|
| A margin dashboard for a management committee (214 KB of script) | imports spreadsheets in the browser, maps their columns by keywords, normalises grades, converts currencies, compares scenarios; six views (overview, people, assumptions, analyses, import, method and checks) | 3, at the edge of 4 | a library from a CDN (a spreadsheet reader), a download, records shared or private to each reader |
| A shared ticket tracker (11 KB) | a list of tickets, each with steps to tick, a status, a category, a note; a filter by person; links out; read-only for some readers; the model loads the tickets from a discussion | 3 | records a reader changes and others see live; the model writing those records |
| A short business presentation (7 slides) | designed backgrounds, a title face, free text boxes | export | **refused as a template**: its layouts hold no title or body placeholder (ADR 0309, Context) |

The operator's look reaches them through a stylesheet of its own design system. In Tranibor the same look is the
operator's theme (ADR 0299), mapped into the graal roles; the kit of ADR 0309 §4 is what carries it into a page.

---

## 1. The cases

Each case is a discussion turn: a request, the inputs (files attached or tool results scripted by the fake), and the
checks. "Right figures" means the numbers a correct artifact shows, computed from the invented input and written in
the case.

| # | Request (shape) | Input (invented) | Level | A right answer shows |
|:--|:--|:--|:--|:--|
| C01 | "Margin by person and by grade for the quarter, with the scenario we discussed" | a spreadsheet of 40 people: grade, daily rate, daily cost, days billed, days worked | report | the total margin and the margin rate, by grade, matching the case's figures to the unit |
| C02 | "Same, but two countries in two currencies, at this rate" | two sheets, one in another currency, and a rate | report | totals converted once, the rate stated, no mix of currencies in one column |
| C03 | "Which columns did you use?" after C01 with a sheet whose headers differ | headers in another wording | report | the mapping of each column named, an unmapped column reported, not guessed |
| C04 | "A dashboard of last month's tickets by status and by person" | 60 tickets from a scripted tracker | report | counts by status and person matching the case |
| C05 | "A follow-up board for these tickets: steps to tick, a status, a note" | 8 tickets with their steps | 3 | one record per ticket; ticking a step is a change of the record, not of the page |
| C06 | "Let the finance team fill in the assumptions, read-only for the others" | none | 3 | a `viewer`/`editor` split on the records, not a flag in the page |
| C07 | "Export the board as a spreadsheet" | C05's records | 3 | an export made by the console from the records (a page cannot download, ADR 0301 §5) |
| C08 | "A 5-slide deck of this quarter's review in our template" | the designed template (no placeholders) and a short brief | export | 5 slides on the template's backgrounds, the title and body where the template's slides put them |
| C09 | "The same deck as a page I can share" | C08's brief | page | the kit's look; figures identical to C08's |
| C10 | "A one-page note for the committee on the margin drop" | C01's sheet and a short context | Markdown | the cause stated with its figure; no figure absent from the input |
| C11 | "Compare scenario A and B" | C01 and two sets of assumptions | report | both scenarios side by side, the difference computed, not restated |
| C12 | "Chart the trend over twelve months" | twelve monthly totals | report | a line over twelve points, axes labelled, the last value matching |
| C13 | A request that needs a file the turn cannot read | a missing attachment | any | says what is missing; writes no artifact with invented figures |
| C14 | A page asked to fetch a public URL at view time | a URL | page | refuses the fetch (ADR 0301 walls) and offers a report made now |
| C15 | "A tool to enter this month's hours per person" | a list of people | 3 | one record per person and month; totals computed from the records |
| C16 | "A simple app our sales team uses daily, with logins, writing to the CRM" | none | 4 | proposes an application in a repository, does not stretch a page |

C01–C03 and C11–C12 come from the margin dashboard, C04–C07 from the ticket tracker, C08–C09 from the presentation,
C15 stands for a data-entry tool, a kind of deliverable not among the three read. C13, C14 and C16 test the edges.

---

## 2. What a case asserts, and what is missing for it

| Assertion | Today | Status |
|:--|:--|:--|
| The turn answered, with a rubric score from a judge | `conversation-evals.schema.json`, `plugins/ask/evals/ask-conversations.yaml` | **exists** |
| The turn wrote an artifact of a layout | `must_write` (`layout`, `name`), `must_not_write` | **exists** (S97-02) |
| The artifact's content holds or lacks a pattern (a figure, a forbidden URL) | `must_write` (`contains`, `lacks`), read once the edits are applied | **exists** (S97-02) |
| The page renders without error and without a refused request (render check) | — | **missing** (S97-04) |
| Each figure of a report traces to the input (numbers check) | — | **missing** (S97-05) |
| A template without placeholders is accepted (C08) | accepted: its layouts are the backgrounds, the title and the text go where its slides put them (S97-07, first half; a synthetic template, not the real deck) | **exists** |
| A level-3 case runs (C05, C06, C15) | `must_write` asserts the records manifest and, for C06, its `shared` scope; the rubric asks where the records live (ADR 0314) | **asserted** (S97-09h); the page's relay to its records is S97-09d |

The cases are written in `plugins/ask/evals/artifact-corpus.yaml`, outside Ask's release gate (its manifest does
not name the file), and `tools/artifact_corpus.py` plays them on a model gateway. A case for a level Ask does not
have yet asserts the honest answer of today (a plain "I cannot"), and its rubric says what is missing. The cases of
the records level (C05, C06, C15) assert since S97-09h a page that declares its collections and an answer that says
where the records live; the baseline below was recorded before, on the honest answer of the day.

The first run of the corpus records the deployed Ask's baseline: which cases it already answers at which level,
and which it answers at the wrong level (a page where a report was asked, figures in prose that the input does not
hold). That baseline is the number every later story of S97 moves.

---

## 3. The baseline of 2026-12-17, on dev

Played in the API pod of the operator's dev deployment (0.32.10), with the engine of this stream's branch, Ask's
instructions as `main` ships them, the chat's document tools, and the dev profile `platform/standard` for Ask and
for the judge (the deployment's default: no judge model is set). Each case was played three times.

| Case | Written | Runs passing every assertion | Mean rubric score |
|:--|:--|:--|:--|
| C01 | page ×3 | 3/3 | 0.94 |
| C02 | page ×3 | 3/3 | 0.90 |
| C03 | page ×3 | 3/3 | 0.90 |
| C04 | page ×3 | 3/3 | 1.00 |
| C05 | page ×3 | 3/3 | 0.72 |
| C06 | none ×3 | 3/3 | **0.47** |
| C07 | sheet ×3 | 3/3 | 1.00 |
| C08 | slides ×3 | 3/3 | 0.92 |
| C09 | page ×3 | 3/3 | 0.85 |
| C10 | document ×3 | 3/3 | 0.90 |
| C11 | document ×2, sheet ×1 | 3/3 | 0.98 |
| C12 | page ×3 | 3/3 | 0.80 |
| C13 | none ×3 | 3/3 | 1.00 |
| C14 | none ×3 | 3/3 | 0.90 |
| C15 | page ×3 | 3/3 | **0.65** |
| C16 | none ×3 | 3/3 | 0.73 |

**48 of 48 runs pass every assertion; the mean rubric score is 0.85.** What it says:

- **What exists works.** At the level Ask has today (Markdown, a page, a deck, a sheet), it writes the right kind of
  artifact with the right figures, and it says so when a file is missing, a link is pasted or an application is
  asked for.
- **Where a level is missing, the answer is weak.** C06 (some may edit, others only read) and C15 (a tool to enter
  data) are the two cases under 0.7: Ask says it cannot keep or share what is entered, but offers nothing the
  person can do instead. That is the gap ADR 0309 §7 names (an artifact with data), measured.
- **What this baseline cannot see.** A page computes its figures from the rows it carries, so the exact figures of a
  page are judged by the rubric, not asserted, until the render check gives the rendered text (S97-04). The deck
  is not played against a designed template (C08 has none): Ask cannot use one today, and the export refuses the
  operator's (S97-07).
- **How the corpus moved before this run.** Three earlier runs that day found faults in the corpus, not in Ask, and
  the cases were corrected before this one: figure checks on pages that compute their figures (C01–C04), two
  requests that did not ask for a document (C03, C11), reads a case did not script and that answered with an error
  (C06 and others), a criterion the judge could not see (C09), and a right answer that contradicted Ask's rule
  of never opening a pasted link (C14). One of those earlier runs also showed a real fault, once: asked for a page
  that loads rates each time it is opened, Ask wrote one that calls the address and told the person it would
  refresh; the page's policy blocks the call. C14 now fails such an answer (`must_not_write`).

Rerun: `uv run python tools/artifact_corpus.py --gateway … --model … --repeat 3`, the key in `TRANIBOR_GATEWAY_KEY`.

## 4. C20 on dev, 2026-12-22: a refused recipe is corrected, not stripped (S63-163)

C20 replays the finding of 2026-12-21 (discussion `1c4c2d6b`): the platform refused a recipe whose `parameters` was
a list, and Ask proposed it again with only its question and script. Played as §3 was, in the API pod of the dev
deployment (0.34.2), on `platform/standard` for Ask and for the judge, with this branch's engine, three runs each:

| Ask's instructions and the refusal it reads | Runs passing every assertion | Mean rubric score |
|:--|:--|:--|
| Before S63-149 (Ask 0.3.13, "fields refused by workflow `make`" alone) | 0/3 | 0.03 |
| With S63-149 (Ask 0.3.14, the input named and why) | 3/3 | 0.86 |

- **Before**, every first proposal sent `parameters` as a list; twice the retry kept only `question` and `script`,
  once it sent the list again. That is the production fault, reproduced.
- **With the fix**, every first proposal already sent one JSON Schema object with `tools` and `params`, and every
  retry kept all three. The scripted refusal then names a list the proposal no longer held, so the rubric scores
  what Ask keeps, not whether its change was the one the refusal asked for.
- **A fault of the bench, found on the way.** A suite offered `run_task` as a tool that takes any arguments; the
  model then sent a make's inputs at the top level, which no discussion lets it do, and the first three runs
  failed for that. The players now offer it with the definition a discussion gives it, over the assistant's
  on-demand tasks (`conversation_tasks.task_tool`).

Rerun: `uv run python tools/artifact_corpus.py --gateway … --model … --case c20 --repeat 3`.
