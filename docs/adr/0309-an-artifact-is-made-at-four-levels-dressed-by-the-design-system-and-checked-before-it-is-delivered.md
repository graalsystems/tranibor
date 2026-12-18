# 0309 — An artifact is made at four levels, dressed by the design system, and checked before it is delivered

- **Status**: proposed, 2026-12-17 (product owner's request of the same day: "artifacts in the defined style, but
  complex ones", then "both": deliverables a person reads and filters, and tools a person enters data into;
  story S97-01; accepted when the owner merges it)
- **Concerns**: a new artifact type `report` (a contract change, S97-05), the page kit served by the content host
  (`content/libs/`, `content/look.py`, the page's `font-src`), a render check run in a sandbox, a new task of the
  house assistant that makes an artifact in a run, the Ask artifact tools' descriptions, the conversation evals;
  amends [ADR 0301](0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md) §1 (a chart
  grammar), §2 (for a report only), §5 (`font-src`) and §12 (a page opened by the platform, in a sandbox), and
  [ADR 0293](0293-ask-writes-files-the-core-renders-from-markdown.md) §8 (charts in an export); builds on
  [ADR 0010](0010-gates-are-mechanisms.md), [ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md),
  [ADR 0202](0202-procurement-is-a-plugin-whose-code-half-is-a-job-image.md) (a job image FROM the runner's),
  [ADR 0239](0239-research-is-a-background-job-of-the-discussion.md) (a task of the discussion is a run),
  [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md)
  and [ADR 0299](0299-the-console-s-look-comes-from-the-graal-design-system.md)

## Context

What the code holds on 2026-12-17 (0.32.9):

- **Storage, versions, sharing and provenance are sound** (ADR 0295), and a page runs behind walls measured in three
  engines (ADR 0301). What is weak is what an artifact can be, and how good it is.
- **The most useful page does not run.** A page written after a file was read never runs, whatever the setting
  (`tainted`); one written from a connector, a knowledge base, the web or a run does not run by default
  (`not_sourced`). A dashboard of a spreadsheet a person dropped is exactly the first case.
- **The model types the data.** `write_artifact` takes one text of at most 100,000 characters; a chart's figures are
  copied by the model into it, and nothing computes them. Ask runs no code (ADR 0295 §13); the only task of the house
  assistant is `research`.
- **The style is a suggestion.** A page receives 16 colours as `--theme-*` variables (S95-19) and the tool's
  description asks the model to use them; no font reaches a page (`font-src data:`). An export is text, lists and
  tables in the organisation's accent, or in a template the enterprise layer holds (one `.pptx`, one `.docx`); it has
  no chart and no image, and the console's preview of a deck does not draw charts.
- **Nothing looks at the result.** The console listens to nothing a page says (ADR 0301 §9), and no step opens a
  revision before a person does: a page that throws, overflows or draws an empty chart is delivered as it is.
- **The console's look already comes from one source** (ADR 0299): the graal design system, whose
  `@graalsystems/outputs` builds a standalone stylesheet for places without Tailwind: its `--g-*` variables, a small
  base and the `.g-*` classes (`.g-card`, `.g-stat`, `.g-table`, `.g-badge`, `.g-timeline`…), 24 KB.

What others do (read on 2026-12-17):

- **Onyx** (`main` of 2026-12-16, after 5.2) removed Craft's live applications, a development server per author
  relayed to readers: they stopped with their author's sandbox, had no versions, and ran generated script with the
  reader's session until a fix isolated them. Its chat now runs Python in a per-person microVM and publishes
  versioned files. What it does well: a layout lint, a render to images and a review loop for decks; a visual guide
  the model loads by module instead of carrying it in every turn. What it does not: its published HTML is shown
  without script, so a chart does not draw; its style is guidance; its deck skill is marked proprietary.

**Measured on 2026-12-17** (a console that frames the shell that frames the page, with the headers of
`content/headers.py` word for word, Playwright 1.58.2, Chromium, Firefox and WebKit):

| What the page does | Today's headers | `font-src` also names `<content origin>/libs/` |
| :-- | :-- | :-- |
| Loads React 19.3.1 and `htm` 3 bundled as one script from `/libs/` (219 KB, 70 KB compressed, no `eval`), renders a component with state and an effect | runs, three engines | runs |
| Carries the design system's standalone stylesheet inline, and reads `--g-*` | applies (`.g-card` radius and hairline, `--g-primary`) | applies |
| Loads Geist from `/libs/` | **refused**, three engines | loads |
| Carries Geist as a `data:` URL | loads | loads |
| A stylesheet linked from `/libs/` | refused by `style-src 'unsafe-inline'` (not tried: the policy names no source) | refused |

`@graalsystems/react`'s components are Tailwind classes on Radix: a page cannot use them without the design system's
compiled Tailwind, which it does not publish as a file.

**Read from three of the owner's deliverables** (2026-12-17; their content stays out of this repository, their shape
is in [the corpus plan](../plan/PLAN-2026-12-17-artifact-corpus.md)):

- **A margin dashboard for a management committee**, a Claude artifact of 214 KB of script: it imports spreadsheets
  in the reader's browser, maps their columns by keywords, normalises grades, converts currencies, holds scenarios,
  and keeps its data in the host's storage, **shared** (read-only for whoever may not write) or **private** to each
  reader. It loads Chart.js and SheetJS from a CDN and exports by download: three things a page cannot do under
  ADR 0301. It is an artifact with data (level 3), at the edge of an application.
- **A shared ticket tracker**, a Claude artifact of 11 KB: records of a collection that readers change (a step ticked,
  a status), updated live for every reader, read-only for some, and written by the model too ("ask Claude to load the
  tickets"). Its look is the operator's own design system, a buildless stylesheet and a licensed title face, which
  the operator's Tranibor theme already carries into the graal roles (colours, fonts, logo): the theme is the bridge,
  and the title face reaches a page only through `/libs/` or inline (§4).
- **A short business presentation**, a 7-slide deck of 14 layouts, the same title face and Geist in its theme, fonts
  embedded. **Tranibor refuses it as an enterprise template**: its layouts hold no title and no body placeholder
  (the slides are free text boxes over designed backgrounds), and the export writes only into placeholders. Most
  designed corporate decks are built that way.

## Decision

1. **Four levels, one concept.** An artifact stays what ADR 0049 and ADR 0295 say. What changes is what it can be,
   chosen by what the person needs:

   | Level | For | Written by the model as | Script of the model runs |
   | :-- | :-- | :-- | :-- |
   | **Report** (the default for anything with figures) | a dashboard, a note, a deck, a table to filter and sort | data: blocks and datasets (point 2) | none |
   | **Page** (ADR 0301) | a visual the report's blocks do not have | HTML, or React through the kit (point 4) | yes, behind ADR 0301's walls |
   | **Artifact with data** | a small tool people enter data into: a tracker, an inventory, a shared form | a page and a declared schema | yes, with a bridge to its own records only (point 7) |
   | **Application** | several related tables, writes to another system, readers outside the organisation, uptime | a repository | not an artifact (point 8) |

   The Markdown layouts (`document`, `slides`, `sheet`) and the `diagram` stay: they are the quick path for text.

2. **A report is data the platform draws.** A new artifact type `report` (S97-05, a contract change): one JSON
   document, `{layout, title, datasets, blocks}`. `layout` is `document` or `slides` (a section is a slide).
   `datasets` are named tables (columns with a type and a unit, rows), inline up to a bound or, from a run, files of
   the same run. `blocks` come from a closed catalogue, versioned with the type: heading, text (Markdown), a row of
   figures, chart (bar, line, area, stacked, doughnut, scatter; every chart can be shown as its table), table (sorted,
   filtered and paged by the reader), callout, timeline, columns, divider. A block **names** a dataset and its
   columns, and a figure is an aggregate the renderer computes (sum, mean, count, minimum, maximum, grouped by a
   column): the model never types a number a dataset holds. A catalogue that lacks a block is answered by a page,
   and its lack is counted (point 6).
   One revision gives every format: the page (point 3), a `pptx` with native, editable charts, a `docx`, an `xlsx`
   (one sheet per dataset, values and never a formula, as ADR 0293 §3 says) and its Markdown. Their look comes from the theme
   (point 4), dressed by the enterprise template when there is one.

3. **A report runs whatever it was made from** (amends ADR 0301 §2, for this type only). Its page is the platform's,
   as a diagram's is: a script served from `/libs/`, and the report's JSON in an inert element. The page's policy has
   no `'unsafe-inline'` in `script-src`: nothing the model wrote executes, so finding 5 of ADR 0301 (a script that
   sends out what it sees) has no script to come from. The renderer writes text as text, draws no image and no
   address from the data, and opens no link a reader did not click (a click is held by the shell's `frame-src`).
   So `artifacts.pages` does not apply to a report, and a report built from a dropped file or a restricted base runs
   for those who may read it (ADR 0295 §8 still decides who that is). **This point waits for a security review of
   the built renderer before its story (S97-06) is done**, as S95-15 did.

4. **One kit dresses everything the platform shows, from the design system** (amends ADR 0301 §5).
   - **Style**: the content host writes the design system's standalone stylesheet and the organisation's theme, as
     `--g-*` variables, after the doctype of every page, report and diagram, as `look.py` writes colours today; a
     page cannot link a stylesheet, so it is written, never linked. `--theme-*` stays as an alias of the roles it
     named: a page written once is opened for years.
   - **Fonts**: served from `<content origin>/libs/`, Geist and the theme's own; the page's `font-src` becomes
     `data: <content origin>/libs/`. A font holds no script and reaches nothing.
   - **Behaviour**: a kit script in the closed list of `/libs/`: React and `htm` (JSX without a compiler), the chart
     library with the theme applied, and the report's renderer. A page uses `.g-*` classes and the kit; it does not
     use `@graalsystems/react` until the design system publishes a stylesheet for its components.
   - **Versioned**: `/libs/kit-<version>.js`. A version, once served, is served as long as a revision names it; the
     tool tells the model the current one, and a page names the version it was written for. A class or a variable of
     the kit is added, never renamed.
   - **Office**: the theme's colours and fonts become the export's theme; the enterprise template, when there is
     one, wins. A template whose layouts hold no placeholder is accepted: its layouts are used as designed
     backgrounds, and the title and the body are placed where the template's own slides place them (S97-07).

5. **Python makes, it never serves.** A new task of the house assistant, `make` (ADR 0239's pattern: a run in the
   person's space, started by their gesture or a confirmed proposal), takes the discussion's files and the person's
   request, and writes a report and its datasets, a page, Office files, or a repository (point 8). It runs in a job
   image built FROM the release's runner image (ADR 0202's pattern) with pandas, openpyxl, python-pptx,
   python-docx, LibreOffice, Poppler and the headless browser of point 6, under a run's isolation, egress and cost
   cap. The script it ran is kept beside what it made, as the artifact's **recipe**: running the recipe again on the
   same inputs, by hand or on a schedule, makes the next version (S97-11). No artifact is a Python process a reader
   reaches: no served notebook or dashboard server (a process per artifact, a session channel ADR 0301 closes, no
   version, and the question of whose rights it reads with), and no Python in the reader's browser (Pyodide asks for
   `wasm-unsafe-eval` and a runtime download, for little that the kit cannot do).

6. **Quality is a mechanism, not a prompt** (ADR 0010). Four nets, from the cheapest:
   - **By construction**: a report is checked against its schema when it is written, and the refusal says what to
     correct; most of its quality is the renderer's, tested once. A page is parsed, bounded, refused when it names an
     address outside `/libs/` or a kit version that does not exist, and warned when it writes a colour instead of a
     variable.
   - **The render check** (amends ADR 0301 §12): every revision of a page or a report, and every Office export a
     model asked for, is opened before it is delivered by a headless browser (LibreOffice then Poppler for Office)
     in a sandbox with no network, a run's pod, never the API's process. It opens it in light and dark mode, at a
     desktop and a phone width, and records script errors, policy refusals, overflow, a chart with no mark, text
     under the contrast budget, overlapping shapes on a slide, and three images. The findings are recorded on the
     revision (`checks`), shown to the person, and handed back to the model, which writes again at most twice. A
     revision that fails is delivered with its findings, never hidden.
   - **The figures**: a report's text that states a number no dataset yields is a finding, as the gate
     `numbers_measured` refuses one in a run.
   - **Measured, not promised**: a corpus of real requests (S97-02), each with its inputs and its checks, scored on
     every change of model, prompt, tool or kit: renders without finding, figures right, the kit used, a rubric. A
     story of this stream that claims better artifacts states its score before and after. A person's report of a bad
     artifact proposes a case for the corpus.

7. **An artifact with data has a bridge to its own records, and to nothing else** (decided in principle; its own
   record before any code, S97-09). An artifact declares a schema of records; its readers with a new role, `editor`,
   add and change them through the console, which relays a page's request to the API (amending ADR 0301 §9): only
   that artifact's records, validated against its schema, as the reader, rate-limited and audited. The page still
   reaches no network, no API route and no connector. A page that reads a connector as its reader is not decided here.
   What that record must also answer, from the owner's deliverables: records **shared** by every reader or
   **private** to each; changes seen live by the other readers; the model writing records from a discussion; a file
   the reader imports into the records (read in the page, never sent anywhere but the bridge); and an export, which a
   page cannot download (ADR 0301 §5) and the console makes from the records instead.

8. **An application is software.** Past point 7 (several related tables, a write to another system, readers outside
   the organisation, an uptime someone answers for), the person gets a repository started from the design system's
   starter and delivered by a software-delivery workflow onto a platform that runs applications (S97-10). Tranibor
   keeps its output as an artifact that links to it; it does not host it.

## Consequences

- The page's policy gains one source in `font-src`, and the content host writes the kit's stylesheet into what it
  serves, never into what is kept: a revision's bytes and digest do not change (S95-19's rule).
- `content/libs/` grows by the kit (about 220 KB for React and `htm`, more with the renderer); the console's bundle
  budget is unchanged, as for Chart.js (ADR 0301 §7).
- The job image of point 5 is large (LibreOffice and a browser) and runs only for `make` and the render check.
- The render check costs a sandbox per checked revision. Its time is bounded, and a deployment without the
  `agent_sandbox` executor runs it as a Job.
- The definitions of `write_artifact` grow; the kit's guide is a resource the model reads when it needs it, by
  module, not text carried in every turn (the ceiling of S95-19 is measured again in S97-03).
- `@graalsystems/react` in pages waits for the design system: a request to that repository, not a story here.

## Alternatives discarded

- **React only, no HTML.** React is code the model writes, as HTML is: it guarantees neither the style nor the
  result. The report is what guarantees them; the page stays as its escape hatch.
- **The report as a page the model writes from a template.** Its figures would still be typed, its script still the
  model's, and it would still not run from a file.
- **A live application per artifact** (Craft 5.2, a Streamlit or Dash server). See point 5; its authors removed it.
- **Linking the stylesheet from `/libs/`.** It needs a source in `style-src`; writing it costs 24 KB per page and
  changes no policy.
- **Fonts as `data:` URLs in each page.** It works today (measured), but every page carries every weight again.
- **Shipping `@graalsystems/react` now.** It needs the design system's Tailwind build, which is not a file a page can
  receive.
- **A screenshot or a PDF as the export of a page.** Point 6 opens a page in a sandbox to check it, and keeps its
  images as evidence; a page's export stays its HTML (ADR 0301 §12).

## Notes

### 2026-12-17, S97-05: how a report says a derived value without typing it

Point 2 says a figure is an aggregate the renderer computes. The corpus (C01, C02, C11, C12 of
[the corpus plan](../plan/PLAN-2026-12-17-artifact-corpus.md)) needs more than an aggregate of a column a file holds:
a margin rate (a ratio of two sums, not a mean of rates), amounts converted at a rate the person gave, a scenario's
margin and its difference with another, the change between the first and the last month. The contract
(`packages/contracts/schemas/report.schema.json`, version 1 of the catalogue) settles it this way:

- **A computed column** is an expression over the columns of one row, the computed columns before it and the
  parameters: `(day_rate - daily_cost) * days_billed`, `day_rate_gbp * days_billed * gbp_eur`,
  `if(grade in ('Junior', 'Confirmed'), day_rate * (1 + uplift_b), day_rate)`. It must name a column: a value that is
  the same for every row is a parameter.
- **A measure** is a named expression over aggregates of its dataset and the parameters: `sum(margin) / sum(revenue)`,
  `last(margin) - first(margin)`. It names a column only inside an aggregate, and **types no number**: a constant it
  needs is a parameter. A block shows an aggregate, a measure or a parameter, computed over all the rows or each group;
  it holds no number of its own.
- **A parameter** is a constant the person stated (`1 GBP = 1.17 EUR`, `+5 % for Junior and Confirmed`), named once
  with its label and unit, so the rate used is said wherever it is shown.
- **A union** is a dataset made of the rows of others, in the columns they share with the same type and **the same
  unit**: two files in two currencies are converted in their own datasets, then united, and a union that would put
  pounds and euros in one column is refused. An expression that adds or subtracts two different units is refused
  too.
- The aggregates are point 2's (sum, mean, count, minimum, maximum) and **first and last**, in the rows' order, which
  a trend's change needs.
- The grammar is tiny and parsed by hand (`tranibor_core/report/expression.py`): numbers, texts, names, `+ - * /`,
  comparisons, `in (…)`, `and`, `or`, `not`, parentheses, and the functions `if`, `abs` and `round`. Nothing is
  evaluated as code: no attribute, no import, no call but these, and a nesting depth of 32 at most.

What a report names is checked when it is read (`tranibor_core.report.check_report`): a dataset, a column, a measure
or a parameter that does not exist, mismatched types or units, and cells that do not hold what their column declares
are refused with a sentence that says which and where (point 6, "by construction"). Every figure is computed by one
pure function, `tranibor_core.report.resolve_report`, which the page (S97-06) and the exports (S97-07) both draw from,
so a figure is the same in every format. Numbers are decimals read from the JSON's text, never floats.

### 2026-12-17, S97-06: the report's page, and the review point 3 waits for

The page is built as point 3 says: `content/report.py` writes the resolved report as inert JSON and loads
`/libs/report-1.0.0.js`, the renderer built from `apps/web/page-report/`, under a policy whose `script-src` names that
file and nothing else. Two choices the point left open:

- **The API writes every figure's text.** Each value reaches the page as its exact decimal and the text a person reads
  (thousands separator, half-up rounding, a percent times a hundred, a change signed), so the page and the exports
  (S97-07) can say the same figure the same way; the renderer computes only where to draw.
- **A report is weighed before it is resolved.** The schema bounds each part, not their product: a few kilobytes of
  united datasets tabled many times resolved to tens of megabytes. Above 250,000 values the page is refused with a
  sentence, and the resolution runs off the API's event loop.

`write_artifact` does not make a report yet: Ask would need a `report` layout, a guide resource read by module (point 4)
and the measurement of S97-02. The security review is in [security.md](../security.md) ("A report's page").

### 2026-12-18, S97-06: the independent review, and what it changed

Point 3's review is done: the author's, an independent review of 2026-12-18 that played repros against the built
renderer, the content host and the core, and the owner's go. Its findings are fixed in the same pull request and listed
with their tests in [security.md](../security.md); three of them change what this ADR says:

- **The bound is the core's, not the page's.** `tranibor_core.report.resolve_report` weighs a report before it computes
  anything (a computed column by the nodes of its expression on every row, a measure by its aggregates, the text a
  block writes) and stops one past a budget of operations while it computes, so the page and the exports of point 2
  are bounded by the same rule. The page is also refused past 8 MiB, made in two threads of its own, once per revision.
- **A text cell is at most 1,000 characters** (`report.schema.json`): a cell is a value a table shows, not a document.
- **A report is a run's declared output or a person's revision, never a stranger's file**: a file an A2A caller sends
  with the report's media type takes its extension's type.

## As built (S97-04): the render check

Point 6's render check is built as written, with these choices and limits.

- **Where it runs.** In a pod of the platform that is no run, as the account check's (ADR 0306): the API marks the
  revision's `checks` as `running`, commits, and starts the `RenderCheck` workflow, whose activity `check_render`
  (executor queue) starts one pod with the project's executor and runtime class, a run token for `render-{id}`
  alone, no gateway key, no subscription, 2 CPU and 3 GiB, and removes it once the check has an answer or after
  `WAIT` (3 minutes). The pod's network is empty (`GET /internal/runs/render-{id}/network`: nothing allowed). Its
  image is the job image named `render-check` in `TRANIBOR_JOB_IMAGES`, built FROM the release's runner
  (`packages/render-check/Dockerfile`, ADR 0202's pattern: its own environment in `/opt/render-check`, the
  runner's unchanged byte for byte, which the build proves). Without that image nothing is started and the
  revision is `not_checked`. The release publishes it (`release.yml`, `render-check-job-image`, since 2026-12-18).
- **The checker.** `tranibor-render-check INPUT OUTPUT` (`packages/render-check`): files in, `findings.json` and its
  images out. The runner's `render-check` command fetches the input
  (`GET /internal/render-checks/render-{id}`), runs the checker with an environment cut to what it needs, and
  posts its document once (`POST`, `already_over` after). A page is answered by the checker itself at
  `https://content.render-check.invalid/p/page`, with the document the content host serves for each mode
  (`artifact_pages.served`: the kit, the fonts and the theme) and the page's own headers; `/libs/` answers from
  the platform's files; any other request is aborted and recorded as a policy refusal, and Chromium resolves no
  name. Playwright 1.65.3 drives Chromium's headless shell; LibreOffice draws an Office file into a PDF and
  Poppler's `pdftoppm` its first pages.
- **The findings.** A script error (`pageerror`, console errors), a policy refusal, an overflow over 2 px with its
  widest element, an empty chart (a Chart.js chart with no data point, a blank canvas, an SVG of at least 100 by
  60 px with no mark), text under WCAG AA's budget from computed colours composited over the chain of
  backgrounds, overlapping shapes on a slide from the deck's geometry (python-pptx; at least 5 % of the smaller
  box and 0.05 inch each way, a shape over 80 % of the slide being a background), and a file that could not be
  drawn (`render_failed`). The same finding in several renders is kept once, its mode or width null for
  "everywhere"; at most 50. A colour given as `oklch()` or `color()` after the browser computed it, and text over
  an image or a gradient, are not judged. A Word or Excel file is drawn and its drawing failures reported; its
  layout is not otherwise judged.
- **What is recorded.** `artifacts.checks` (`render-check.schema.json`): the status, the findings, `attempt`,
  `turn`, `checked_at`, and three images by name, digest and size. The images' bytes stay in the pod: they are
  evidence of a check, not something the console shows yet.
- **The model.** `write_artifact` and `edit_artifact` wait for the check (at most `ANSWER`, 2 minutes, then
  `not_checked`) and append what it showed to their answer. `attempt` counts the rewrites asked in the same
  response (`turn`): after the second, the model is told the revision is delivered with its findings and not to
  write it again for them. A revision that fails is always delivered; the console lists its findings in the
  version's preview.
- **Not covered.** The report (S97-05, S97-06): its page and exports are checked when they exist. A font that did
  not load is not a finding.

## As built (S97-08): the `make` task

Point 5's task is built with these choices and limits.

- **Who writes the script.** The house assistant, in the discussion, before anything runs: it reads the files,
  writes the Python, and proposes the task with `run_task` (`inputs: {question, script}`); the run itself is ONE job
  step (ADR 0056, `plugins/ask/workflows/make.yaml`) and has no model. A model inside the job was discarded: an
  `agent` actor names no image (a contract change), and it would need the gateway's host, a key and a budget that
  can be spent. So the job holds no gateway key, reaches no host, and the task's cap (`max_cost_usd: 1`, the
  workflow's `ticket_usd: 1`, `max_minutes: 10`) holds because nothing in the run can spend; what the discussion's
  turns cost is the discussion's. The script the person confirmed is the recipe; nobody rewrites it in between.
- **How it starts.** As research does (ADR 0239 point 3): the person's gesture, `POST /me/conversations/{id}/jobs`
  `{task: "make", question, script}` with their session (an API token is refused; a discussion opened with a
  restricted token starts nothing), or the assistant's proposal, which stores a `launch` card and starts nothing
  until the person confirms it (`confirm: proposal`). Both go through `assistant_tasks.run_now`: a work item in the
  person's own space, charged to it, with no delegation. The card shows the request; the script is kept on the
  stored proposal and runs as it is, byte for byte.
- **What it reads.** The discussion's ready documents (all, or the ones the proposal names; a file that is not one
  of this discussion's is refused before any card is shown), with the bytes the person gave
  (`KnowledgeDocument.content`), handed to the work item as files (ADR 0201) before it starts, each under its
  slugged name (`Sales Q3.xlsx` is `inputs/Sales-Q3.xlsx`); `item.documents.make.inputs` maps each back to its
  discussion file. Only the job step reads them (`inputs: [attachments]`). A file of the person's, or a discussion
  that already read restricted content, makes the run `restricted` (ADR 0238 §5, ADR 0301 §2). A discussion takes
  no CSV file today (`knowledge/formats.py`): a table comes in as a workbook.
- **Where it runs.** The job image `make` (`TRANIBOR_JOB_IMAGES`), `packages/make/Dockerfile`, built FROM the
  render check's image, itself FROM the release's runner: it adds pandas, openpyxl, python-pptx, python-docx and
  XlsxWriter in its own environment (`/opt/make`, hash-pinned from `uv.lock`), and the build proves both the
  runner's `/app/.venv` and the render check's `/opt/render-check` unchanged. The command `tranibor-make` runs the
  script with `python -I` in a directory of its own, with an environment that names no token and no address of
  the platform, under a time limit inside the step's; it keeps at most 10 files of `out/` whose type a person's
  revision takes (`html`, `pptx`, `docx`, `xlsx`, `csv`, `pdf`) and writes the `made` output: what it made, what
  it read, each by digest, and the tail of the output when the script failed. The pod has 2 CPU and 3 GiB, the
  run's token for its own run, and **no network**: the orchestrator writes an empty allowlist into its
  `Permissions`, without the repository's host or a host the organisation opened for its runners, and the API's
  view for the egress proxy is the same (`network.made_by_a_script`); every deny list still holds. The release
  publishes the image FROM its own `render-check` (`release.yml`, `make-job-image`, since 2026-12-18).
- **How it is delivered.** The `conversation` channel of the task (`task_delivery`, `make_jobs.deliver`), from
  the work item's own records, never from the job's word: each file the `made` output names, found with the digest
  the job gave, becomes a revision of the person's artifact of that name in the discussion (ADR 0295), a page laid
  out as one. Its provenance is the discussion's snapshot plus one `file` source per input, so a revision made
  from a person's file is tainted and a page of it never runs (`artifact_pages`); it is restricted when the
  discussion read restricted content or the work item is marked. A page and an Office file are each opened by the
  render check (point 6) before the discussion is told: the first pass writes and marks them `running` and is
  committed, the next starts their sandboxes, and the discussion is told once every check answered or `LOST` plus
  `WAIT` passed (then `not_checked`). While it waits the delivery is `waiting` and spends no attempt. The notice
  calls no model: a trusted frame that says, per revision, what its check showed and whether the assistant may
  propose the make again (point 6's two rewrites, counted by request: the revision before, when a make wrote it
  and its check failed, plus one), and, when the script failed, its output quoted as untrusted data.
- **The recipe.** `artifacts.recipe` (a new column, outside the digest; `tranibor_core.make.Recipe`): the request,
  the script and its digest, each input by discussion file, name, digest and size, the job image's reference and
  the digest it pins, the work item and run that held them, and the output's name. It is written once, on the
  revision the make wrote; a revision written again with the same content keeps the recipe of the first. It is
  read by the platform only and not shown in any API document (no contract change); S97-11 runs it again from
  it (superseded by "As built (S97-11)": the inputs are the discussion's files as they are now). Nothing here
  runs it again or schedules it.
- **Not covered.** A report (S97-05, S97-06): `report` is not among the types a make delivers until S97-06's
  `write_artifact` makes one; then the seam is one type in `tranibor_core.make.MADE_TYPES` and the job's own
  check, with the report page's bound on a report's weight before it is resolved. A repository (point 8). The
  console's control for the gesture (the route is there, no button calls it yet). A real job's run in a cluster
  and a live model writing a script that runs.

## As built (S97-10): an application

Point 8 is built with these choices and limits.

- **A proposal, not a new kind.** The platform offers the house assistant `propose_application(project, workflow,
  name, criteria, because, requirements)` (`conversation_applications`); a suite names it as the chat does
  (`tranibor_core.applications.APPLICATION_TOOL`). Calling it starts nothing: it stores a `ConversationAction` of
  kind `launch` with the reserved need `tranibor` and the operation `start_application` (ADR 0168), whose summary
  the platform writes, never the model: "An application rather than an artifact, because it needs X and Y: what the
  person said." `criteria` is a closed list of point 8's four reasons (`CRITERIA`); a proposal that names none, or
  another, is refused. The card shows the reason first, the project, the starter, the repository and the
  requirements; the person confirms it with their session (`POST /me/conversations/{id}/actions/{action}/confirm`).
- **When it is offered.** Only where the installation names a starter (`application_starter`, the one key of Ask's
  `config_schema`: a plugin setting, no contract change), the organisation lets a person start work
  (`start_workflows: person`), and the person holds `item:control` on a project with an active, requestable
  workflow that delivers code (an agent of it `needs: [scm]`) and asks for no field at its start. A discussion opened
  with a restricted token is offered no platform tool, this one included. Otherwise Ask says in words that an
  application is warranted. Ask's instructions also say when NOT to propose one: one table, a checklist, a board of
  steps, a tool to enter hours, a dashboard, a report or a deck stay artifacts (ADR 0314's level).
- **Confirming reads it all again** from the confirming person's request: the project, their `item:control` (403),
  the switch, the workflow, the starter (each 409 when it moved), and nothing is started on a refusal. Then, in
  order: the repository is started from the starter through a `RepositoryStarter` keyed by the action (ADR 0008; a
  forge that refuses is a 502 and nothing else is written); a work item of that workflow is filed in the project
  (`canal: assistant`), its body naming the reason, the repository, the starter and the requirements, and
  `documents.application` holding them; the person's link artifact is written; the discussion follows the work item.
- **The link holds no code.** A Markdown artifact of the person (`application-<name>`, layout `document`, from the
  discussion): links to the repository, the starter and the work item, the reason and the requirements as plain
  prose (no code span). Tranibor keeps nothing of the application but where it lives.
- **The starter is not provided.** No template repository of the design system exists; the platform names none and
  creates none. `docs/deployment.md` ("Ask's applications: the starter") says what one must hold. The repository
  starter has only its fake (`FakeRepositoryStarter`, ADR 0005), which answers a sibling of the starter under the
  same owner; outside fakes the work item and the link say the repository is to be started from the starter by a
  person, and no forge is written to. Superseded on GitHub by the note of 2026-12-18 below.
- **Not covered.** Adding the new repository to the project's repositories, so that the work item can target it
  (`fields.repository`, ADR 0124): that changes the project's configuration, a `project:write` gesture the
  confirming person (`item:control`) does not hold, so a project administrator still adds it; the platform that
  runs applications; a live model measured on the corpus's two cases (c17, an application; c18, a checklist that
  is not one); a card of its own in the console, which shows the generic preview lines.
- **2026-12-18: a starter exists, and GitHub starts the repository.** The example starter is
  `graalsystems/tranibor-app-starter` (public, Apache-2.0, a template repository): a page in the design system's
  published packages, an API with OpenID Connect sign-in configured by environment variables, SQLite with
  migrations run at start, a Helm chart with readiness and liveness probes, a Dockerfile, an `AGENTS.md` naming
  the build, test, lint and type-check commands, and a CI that runs them on pull requests. It is an example, not
  a default: the installation still names its own starter. GitHub's repository starter
  (`tranibor_adapters.github.repository_starter`) calls `POST /repos/{owner}/{starter}/generate` under the
  starter's owner, private, the default branch only. Idempotence (ADR 0008): GitHub keeps no key, so the name the
  proposal fixed is the key; a repository of that name generated from the same template (`template_repository` of
  `GET /repos/{owner}/{name}`) is answered as started (`created` false), one that was not is refused
  (`repository_name_taken`), and two starts racing on the name end on the same repository. **The credential**
  is the platform's GitHub App, through the installation the organisation claimed on the starter's owner (ADR
  0073): the one whose tokens the delivery's runs clone and push with (`git_grants`), never discovered and never
  another organisation's. It is used only when the project's own source control is that App (its `scm`
  connector is GitHub's on github.com), so the delivery reaches the repository it starts. Its token is narrowed to
  `STARTER_PERMISSIONS` (`administration: write`, `contents: read`, `metadata: read`) and names no repository
  (the new one has no name to list yet), so it is issued for one start and revoked right after
  (`DELETE /installation/token`); it is never logged nor carried by a refusal. Administration is not added to
  `APP_PERMISSIONS`: an administrator grants it where Ask's applications are started. A person's lent
  subscription is never a credential here. A start the credential cannot make is a 502 whose `code` says why
  (`starter_forge_not_connected`, `starter_owner_unclaimed`, `starter_not_permitted`, `starter_unreadable`,
  `repository_name_taken`, `forge_unreachable`), and nothing is created. A starter on another forge, or a
  deployment without an App, keeps the earlier path: no forge is written to, and the work item says a person
  starts it. Not proven: a start against GitHub itself (the tests script GitHub's answers); whether a token that
  names no repository may create one on an installation limited to selected repositories, and whether GitHub then
  adds the new repository to that installation (the documentation does not say).

## As built (S97-11): a recipe made again

Point 5's rerun is built with these choices and limits. The owner accepted its two choices on 2026-12-18: the
inputs as they are now, and the release's current `make` image rather than the digest the recipe names.

- **What runs.** The recipe of the artifact's newest revision a make wrote: the same request and the same script,
  byte for byte, as a make of its own (`services/make_again.py`), started by `assistant_tasks.start_run` in the
  owner's personal space with the task's cost cap as its budget (`max_cost_usd: 1`, set on each run). It runs in
  the release's **current** `make` image, not the digest the recipe names. Pinning was preferred if the image was
  still there, and it is not chosen: the platform closes a pod's network because its image IS the one
  `TRANIBOR_JOB_IMAGES` maps `make` to (`closed_job`), so running an older digest would either open that pod to
  the organisation's hosts or widen `closed_job` to every digest ever named, and the API cannot tell whether a
  registry still holds an old digest without asking it. The current image also carries the release's fixes to the
  browser and LibreOffice the render check shares. The new revision's recipe names the image that ran, so a
  change of image is visible from one version to the next.
- **On which files.** "The same inputs" are the same input documents **as they are now**: for each file the recipe
  read, the newest ready document of the artifact's discussion that bears its name
  (`discussion_files.documents_now`), so that giving a file again under its name is its next version, read with
  the owner's rights at that moment (`knowledge.access.visible_to` on their base of discussion files). The S97-08
  note that a rerun would read the first work item's copies and refuse a moved digest is superseded: that would
  make the same bytes forever. A run is refused with a sentence, never run with fewer files: 409 `input_gone` (no
  ready document bears the name any more), 403 `input_unreadable` (the owner no longer reads it), 409
  `discussion_gone` (the discussion, and its files with it, was erased; a kept artifact outlives it), 409
  `no_recipe` (no make wrote any version). The assistant's rules hold as for any run: 409 `assistant_gone`,
  `assistant_not_ready`, `over_budget`, 403 `not_in_audience`.
- **Where it goes.** The work item keeps `make.again` (the artifact, the file of `out/` it is, by hand or on a
  schedule, the window): its delivery (`make_jobs.deliver`) writes that ONE file as the artifact's next version,
  on the same head (its discussion, its owner and its name), and lists any other file the script wrote as not
  made again. The title the owner sees is kept. Its provenance is a make's (the discussion's snapshot and its
  input files, so tainted: a page of it never runs), it is render-checked as any other, and its check may be
  proposed again twice, as a new request's (`attempt` starts at 0). Content equal to the latest version makes no
  version, and the notice says so. The discussion is told without a model call.
- **By hand.** `POST /artifacts/{id}/again`, the owner's gesture from their session (403
  `decision_requires_session` for a token, as the make itself), 404 for anyone else (`owned_head`). One audit row,
  `artifact.make_again`. The console has no button for it yet.
- **On a schedule.** `PUT|GET|DELETE /artifacts/{id}/schedule`, one schedule per artifact in the new table
  `artifact_schedules` (its owner's alone under RLS, gone with the artifact and with its owner): a five-field cron
  in an IANA time zone, at most once an hour (`tranibor_core.cron.min_gap`), set by the owner from their session
  and refused as running it now would be. No new scheduler: the API's task loop, which already runs a person's
  task subscriptions (ADR 0137), runs `make_again.run_due` each minute with the same clock (`latest_window`,
  `CATCH_UP`). A new or changed schedule starts at the window after the gesture. Each window runs as the owner
  with their rights at that moment (`deps.principal_for_user`), with `subscriber:<email>` as the run's initiator
  (ADR 0273 §12). The schedule is the owner's standing confirmation of a script they confirmed once and nobody
  rewrites, so the task's `confirm: proposal` is met by it, which a task subscription's trigger is not. An owner
  who left the organisation or the assistant's audience, an input gone or no longer readable, or an assistant
  that no longer declares the task **stops** the schedule: `enabled` false, `stopped` says why, and the
  discussion is told when the owner still holds the artifact; setting it again clears it. A budget spent or an
  assistant not ready skips that window only (`last_refusal`).
- **Idempotence** (ADR 0008). A window is claimed by one conditional update of `last_window`, so two passes or two
  replicas never both start it; the work item's key carries the artifact and the window, so a pass that missed
  the claim finds the work item already opened; its delivery is the make's, once per `made` version. One window,
  one run, at most one version.
- **Publication** (ADR 0295 §9, as written). A version made again, by hand or on a schedule, is its owner's alone
  until they publish it: nothing here publishes, a share never moves the published version, and the readers keep
  reading the version published, with its title. The notice to the owner says so ("Its readers still read
  version N until you publish this one"). A schedule that published by itself was discarded: §9 says no tool
  publishes, and §10 asks the second confirmation of a restricted version for a version the owner names, never
  for whatever happens to be the latest.
- **Not covered.** A make in a real cluster, as for S97-08; the console's controls (the routes and their web
  client exist, no screen calls them); a recipe whose script wrote a report (S97-06); telling the owner by a
  personal notice rather than in the discussion when a schedule stops or makes a version; a schedule of an
  artifact copied from a work item's output, which no make wrote.
