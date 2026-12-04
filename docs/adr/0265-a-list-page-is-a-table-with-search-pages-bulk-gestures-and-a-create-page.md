# 0265 — A list page is a table with search, pages, bulk gestures and a creation page

- **Status**: accepted, 2026-12-04, by the product owner's review of the production console that day
  (rule A)
- **Concerns**: `apps/web/src/components/data-table.tsx` and every page of the console that lists items
  (members, egress rules, installed connectors, knowledge bases, skills, agents, assistants, outposts…)

## Context

The product owner's review of 2026-12-04 went through the production console page by page. Its lists do
not look alike: some are cards (installed connectors, knowledge bases), some tables with an inline form
(members, egress rules), some tables with no search; a list of fifty MCP servers is a long scroll of
cards, and acting on several items means one gesture per item. Creating an item happens in a form folded
into the list, which competes with the list for the page.

## Decision

1. **A list is a table.** Every page whose purpose is to list items of one kind shows them as a table:
   one row per item, one column per fact worth comparing (an id, a name, a state, a date, a count).
   Cards stay for dashboards and for a page that shows one item.
2. **Search and pages.** The table has a search box (every word of the query, in any case, across the
   columns the page names) and pages (25 rows by default); a column whose values compare sorts on a
   click of its header.
3. **Bulk gestures at the top.** A page whose items can be acted on shows a tick per row, and above the
   table, on the right, the gestures that apply to the ticked rows (delete, revoke, suspend…), disabled
   while nothing is ticked. A destructive gesture still asks for its confirmation (ADR 0034).
4. **Create opens its own page.** A list that can grow has a Create button at the top right that opens a
   dedicated page (`…/new`); no creation form folds into the list.
5. **A row opens its item.** A click on a row, outside its controls, opens the item's page; the keyboard
   reaches it through the link of the first cell.
6. **One component.** `DataTable` implements the rule; a page passes its rows, columns, the text a row is
   found by, the page a row opens, its bulk gestures and its creation page. It works on the rows it is
   given: a list the API pages (members) loads them before, or passes a filtered page.

## Consequences

- The pages named in the review move to `DataTable` one by one, each in its own pull request; a list not
  moved yet is not a defect of this ADR, a page that adds a new list without it is.
- The search is client-side on the rows the page loaded; a list too long to load whole needs a server
  search, which the API adds for it when one gets there.
