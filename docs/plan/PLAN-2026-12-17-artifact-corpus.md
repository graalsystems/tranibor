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
| A template without placeholders is accepted (C08) | refused by the template check | **missing** (S97-07) |
| A level-3 case runs (C05–C07, C15) | no records bridge | **missing** (S97-09) |

The cases are written in `plugins/ask/evals/artifact-corpus.yaml`, outside Ask's release gate (its manifest does
not name the file), and `tools/artifact_corpus.py` plays them on a model gateway. A case for a level Ask does not
have yet asserts the honest answer of today (a page that keeps nothing it cannot keep, a plain "I cannot"), and its
rubric says what is missing.

The first run of the corpus records the deployed Ask's baseline: which cases it already answers at which level,
and which it answers at the wrong level (a page where a report was asked, figures in prose that the input does not
hold). That baseline is the number every later story of S97 moves.
