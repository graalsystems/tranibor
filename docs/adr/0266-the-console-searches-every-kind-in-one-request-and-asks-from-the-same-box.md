# 0266 — The console searches every kind in one request, and asks the assistant from the same box

- **Status**: accepted, 2026-12-04, by the product owner's review of the production console that day (item 23)
- **Concerns**: `POST /orgs/{org}/search` (`searchOrganisation`, `apps/api/src/tranibor_api/routers/search.py`,
  `services/global_search.py`), `apps/web/src/components/search/global-search.tsx`, the top bar's field
  (`components/ask/ask-field.tsx`); amends ADR 0236 (its persistent non-modal side panel, S63-56, is replaced by
  this dialog; the question is still never in a URL)

## Context

The top bar's **Ask** field opened a side panel on the right that padded the page to make room for itself:
the whole page moved. The owner expected "a real Confluence-like search with a big modal: it searches
everywhere in the app and brings back results". The console had no search across kinds: each list
(`listProjects`, `listAgents`, `listSkills`, `listKnowledgeBases`, `listOrgConnectors`, `listMembers`…) takes
its own `q`, and work items and workflows are listed per project, with no organisation-wide list at all.

Searching from the browser by calling each list would cost nine or more requests per keystroke (and one per
project for work items and workflows), each answering whole DTOs the search does not show, and would leave
the per-project kinds unsearchable for an organisation with many projects.

## Decision

1. **One endpoint.** `POST /orgs/{org}/search` with `{q, limit}` in the body (a `GET` with `q` in the query
   string up to 0.34.6: the box searches while the person types, a question for the assistant included, and
   an ingress or a proxy logs the query string of every request) answers the kinds the caller may read whose names
   contain `q` (case ignored), grouped by kind in a fixed order (projects, work items, agents, assistants,
   workflows, skills, knowledge bases, connectors, members), each cut to `limit` (5 by default, at most 20)
   with `more` when others match. A hit carries only what names it and opens its page: `kind`, `key`,
   `title`, `detail`, `project`. The console builds the link; the API does not know the console's routes.
2. **The rule of each list, not a new one.** Each kind is read under the rule of its own list route: the
   projects of `listProjects` (personal spaces excluded), the work items (not a trial's) and active
   workflows of those projects, the agents of `visible_clause`, the assistants of the caller's audience
   (`listMyAssistants`), skills and connectors for the organisation's readers, knowledge bases
   `visible_to` the caller (a personal base to its holder alone), members for who reads them
   organisation-wide (`member:read` at the organisation, never a machine account). A kind the caller may
   not read is absent, not refused; a stranger to the organisation gets 403 before the lookup. The rows are
   read under the session's row-level security like every route. Amended by S95-16: a tenth kind, the artifacts
   of a person (ADR 0295), comes after the work items, and finds what the console's Artifacts page lists, the
   caller's own that they kept by their title and those shared with them by the title they were published
   under, through a door of `services/person_artifacts.py`.
3. **The console's pages are found by the console.** Its navigation entries, and the administration's for
   an organisation administrator, are matched in the browser: they are the console's, not data.
4. **A dialog over the page.** The top bar's field, Ctrl+K (Cmd+K) and "/" outside a field open a large
   dialog centred over the page; nothing of the page moves. Arrows move, Enter opens, Escape closes and
   gives the focus back.
5. **Asking stays in the box.** Its first line is "Ask the assistant: '<words>'" (Ctrl+Enter from anywhere
   in the list, Enter when nothing is found): it opens a NEW discussion about the page the search was opened
   on (`POST /me/conversations`, `about` from the route, no `reuse`), hands the words to the discussion's
   page in memory (`lib/ask-handoff.ts`, as the Ask home of S63-90 does) and goes to `/ask/<id>`, whose
   thread sends them once as its first turn. The question is never in a URL (S63-56). On the Ask pages the
   shortcut puts the cursor in the page's own box, as S63-90 decided; the top bar's field opens the search
   there too. The side panel and its host are removed; "Your discussions about this" opens a discussion on
   its Ask page.
   Amended 2026-12-23 (S63-168, ADR 0361): the shortcuts open the search on the Ask pages too; none puts
   the cursor in the box any more.

## Consequences

- A new kind the console lists joins the search in `services/global_search.py` with the rule of its list,
  and its test in `apps/api/tests/test_global_search.py`.
- The match is a substring (`ILIKE`) on names, not a relevance ranking nor a full-text index: a document's
  content is found by Ask and the knowledge search, not here. If an organisation's volume makes the
  substring scan slow, a trigram index is the next step, not a different endpoint.
- Assistants and knowledge bases are filtered in Python (their rules are not SQL): at most 200 matching
  rows of each are read before the cut.
- A discussion asked from the search is about the page it was opened on, and is a new one: the reuse of the
  latest open discussion (S63-56) belonged to the panel and goes with it.
