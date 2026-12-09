# 0236 — Every member can Ask: one house assistant, installed started, for every member of an organisation

> **Amended by [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)** (2026-12-09): the house assistant still declares no business vocabulary; the connectors an administrator opens to Ask reach it by a platform rule.

- **Status**: accepted, 2026-11-30 (product owner's decisions of 2026-11-30, after the chat redesign
  review; stories S63-39 onwards)
- **Concerns**: a new bundled plugin `plugins/ask` (offline archive and `plugins.lock`),
  `assistant_access.holds`, `assistant_installations.audience_groups`, organisation creation and a data
  migration, `POST /me/conversations`, the console (`/ask`, a side panel, a message catalogue), the
  ratchet `tools/check_english.py`; amends [ADR 0133](0133-a-plugin-ships-an-assistant-an-organisation-installs-it-for-an-audience.md)
  §5 and §7, [ADR 0230](0230-a-discussion-is-about-something-everything-a-project-or-a-work-item.md)
  §5, §6 and §9, [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md)
  §5 and §8, and narrowly [ADR 0046](0046-english-everywhere.md) and
  [ADR 0098](0098-english-everywhere-finished.md) (the Ask message catalogue only)

## Context

ADR 0133 lets an organisation install an assistant for an audience of IdP groups, and ADR 0230 gives a
discussion a scope. Both leave the first step to an administrator: nothing exists until someone installs
an assistant, binds its needs and names an audience. In production the product owner could not find the
chat at all. A feature that waits for a configuration gesture is not found by the people it is for, and
the person who asks a question on a work item should not have to know what an "installation" is.

## Decision

1. **The core ships one bundled house assistant**, the plugin `plugins/ask`, as an offline archive pinned
   in `plugins.lock`. It is plugin content like any other (ADR 0133 §1): the same schema, the same
   install path, no code of its own in the core, and **no business vocabulary** (ADR 0133 §7 holds). It
   is stoppable: it is an installation an administrator can stop and start, not a built-in.
2. **A reserved audience `@members`.** `assistant_access.holds` grants `assistant:use` when `@members` is
   in the installation's `audience_groups` and the principal holds a role in the organisation,
   administrators included. `rbac.py` is not touched: the reserved value is read where the audience is
   read. It is validated where audiences are accepted (the install and update routes): `@members` is
   the only value that begins with `@`, and it is refused for `assistant:manage` and `assistant:audit`,
   which stay named groups.
3. **Installed started.** The house assistant is installed and **started** at organisation creation, and
   by a **data migration on existing organisations**. This is the product owner's decision of
   2026-11-30 and overrides the design synthesis, which stopped it by migration. It is installed
   **stopped** only under the `regulated` preset, and an administrator can stop it at any time.
   Consequence, stated: this is a personal data protection matter. The reads journal records subjects,
   never content (ADR 0133 §6), the retention is shown to the person (point 6), and the data
   protection impact assessment must be updated by the controller **before the assistant is enabled in
   production**. That is an operator gesture, not code.
4. **The house assistant is the default assistant of the three scopes** (everything, a project, a work
   item). The resolution order of `POST /me/conversations` is: the per-scope default of an
   administrator (ADR 0230 §5, #2453) if its installation is ready and the person is in its audience;
   then the house assistant; then the first ready assistant of the person's audience; then an honest
   empty state that says there is none. The existing `latest_open` reuse stays: the same focus and the
   same assistant, active in the last 24 hours.
5. **Knowledge breadth is not decided here.** Which knowledge bases the house assistant may read, and
   any administrator opt-out, is decided by ADR 0238 (which amends ADR 0138 §4).
6. **`/ask` lists the person's discussions**: server-side search of titles and text, pin, rename,
   filters, and the retention shown (90 days by default for the house assistant). A **banned-words
   list** for end-user surfaces (installation, agent, slug, model, turn, token, USD, need, operation,
   binding, launch, scope, workflow version, raw JSON) is enforced by a test over the Ask catalogue and
   the rendered screens.
7. **A non-modal side panel** hosts the discussion and persists across navigation. It does not take the
   page away. **The question never travels in a URL**: it is in the request body, never in a query
   string, a path or a referrer.
8. **Ask screens in English and French from the start.** A typed message catalogue; the locale is the
   person's choice, else the browser's, with English as the fallback. This **narrowly amends ADR 0046
   and ADR 0098**, for the user-facing strings of the Ask catalogue only: French lives **only in the
   French catalogue**, each line marked with the repository's existing exemption (`lang: fr-ok`, read
   by `tools/check_english.py`), never in code, identifiers, comments or documentation, which stay in
   English. The ratchet stays at zero outside that file. Ask **answers in the language of the question**.

## Amendments to earlier records

- **ADR 0133 §5** (permissions): the audience may be the reserved `@members`, point 2. **§7** (no
  business vocabulary): holds, and the core now ships one assistant of its own, which has none.
- **ADR 0230 §5** (default per scope): the house assistant is the fallback before the first ready
  assistant, point 4. **§6** (Discussions): the entry is `/ask`, with search, pin, rename and retention,
  and the banned words of point 6 make "no installation jargon" a test. **§9** (the launcher): the
  surface is the persistent non-modal side panel of point 7, not a drawer that navigates away.
- **ADR 0134 §5** (listed, titled, resumable): the list is searchable on text, a title can be renamed,
  a discussion pinned. **§8** (retention): the retention date is shown to the person.

Each amended record carries an `Amended by` banner naming this record at the top of the file
(ADR 0046 and ADR 0098: limited to the Ask message catalogue); the amended sections are named in the
banner of ADR 0133, 0134 and 0230 and in the list above.

## Amendment (2026-12-04, S63-87): the details of an answer, on demand

Point 6 bans `model`, `token` and `USD` on end-user surfaces. The first person who used an installed
assistant on a real deployment asked, for each answer, which model answered, how many tokens it used and
which tools it called: they could not judge an answer, nor its cost, without them. S63-87 shows them in a
details popover that each answer opens on demand (`apps/web/src/components/ask/answer-details.tsx`), never in
the thread itself: the model, the tokens in and out, the tools called, the cost and the duration.

- The exception is the popover's three labels only (the model, the tokens, the cost), in English and French.
  The banned-words test lets exactly those through (`ALLOWED_DETAILS` in
  `apps/web/tests/ask-banned-words.test.tsx`); every other end-user string is still checked against the list.
- The thread, the composer, the discussions and the launcher stay free of the banned words.
- A person is still never asked to choose a model (Rejected alternatives).

## Rejected alternatives

- **Installed stopped everywhere**: nobody finds it. The product owner could not find the chat in
  production; a switch to flip is the problem, not the answer.
- **A model picker**: an agent is a closed set (ADR 0127), and a person is not asked about models.
- **A modal drawer that navigates away** (#2455, #2456): it loses the page the question is about.
  The panel is non-modal and persists.
- **French in the code or comments for the French screens**: it would reopen the ratchet of ADR 0098.
  Only the catalogue, line by line, carries it.

## Consequences

- Every member of every organisation can ask a first question without any administrator step.
- An organisation that does not want it stops it once, or never starts it (`regulated`).
- The core ships a second kind of bundled asset to keep current (the archive and its lock entry).
- Open pull requests that open a launcher as a modal drawer (#2455, #2456) are reworked onto the
  side panel; that is each story's decision, not this record's.

## What this does not prove

- This is a decision record: no code, no migration and no screen exists yet. Whether the 90-day
  retention, the audience rule or the started state hold is proven by the stories that build them.
- The data protection impact assessment is not updated by this record; the controller does it before
  production use.
