# 0240 — A card or a row never grows with the organisation's projects

- **Status**: accepted, 2026-11-30, by the product owner ("the more projects we have, the less
  readable this page is: propose something better", on *Library → Connector types*)
- **Concerns**: `apps/web` — `lib/format.ts` (`someOf`), `lib/catalogue.ts` (`matchesProject`,
  `projectsLabel`), `components/catalogue/project-filter.tsx`, `project-connector-drawer.tsx`,
  `enablement-drawer.tsx`, and the organisation pages that name projects (connector types, MCP
  servers, installed connectors, knowledge, memories, an agent's history, network activity)

## Context

The organisation's pages were drawn with two or three projects. On the first operator's tenant, with
eight, *Library → Connector types* showed a "Configure in <project>" button per project on each of
its forty-one cards — about three hundred buttons — and a "Configured in a, b, c, …" line that grew
with them. The same habit sat elsewhere: "on in a, b, c, …" on an installed MCP server and on an
installed connector, "Pinned by a, b, c, …" on a badge that does not wrap, a link per project in the
knowledge table, "projects a, b, c, …" in a memory's row and in a menu option. Nothing breaks at
three projects; every one of them is unreadable at thirty.

## Decision

1. **A card, a row, a badge or a menu option names three projects at most.** Past three it names
   two and how many more: `someOf(names)` → "a, b and 6 more". The full list is one gesture away:
   a panel the card opens, the entry's own page (a link "and 6 more"), or the element's `title`
   when there is neither. An entry's own page names them all.
2. **A card holds a bounded number of controls, whatever the number of projects.** A gesture that
   could be made in each project is one button opening a panel of projects, not a button per
   project. With a single project to act in, the card links to it directly. A page opened for a
   project (`?project=<slug>`) may offer that project in one click beside the panel ("Configure in
   <slug>", "Other projects…"): two controls, never more.
3. **A panel that lists projects sorts them, says how many are concerned, and offers a filter from
   six projects on** (`ProjectFilter`, `FILTER_FROM`). It splits what is done from what is not
   ("Configured" / "Not configured") or counts it ("On in 4 of the 9 projects you can switch").
4. **Words said of every card are said once**, by the page or by a badge's title, not repeated on
   each card.
5. **Two buttons never read the same.** An entry with several installations names each
   installation on its button ("Projects of github-eu…").
6. **A catalogue may offer a dense view** (`?view=list`): the same entries and the same actions as
   the cards, one row each, the columns aligned across groups.

## Consequences

- Every rule has a test that fails without it: `connector-catalogue.test.tsx` (twelve projects, one
  button; the panel; `?project=`; the list view), `mcp-catalogue.test.tsx`, `org-connectors.test.tsx`,
  `knowledge.test.tsx`, `memories-pages.test.tsx`, `agent-history.test.tsx`,
  `network-activity.test.tsx`, `agent-builder.test.tsx`.
- A new organisation page that names projects uses `someOf` and, if it acts per project, a panel;
  a reviewer refuses a `projects.join(", ")` or a `.map` of buttons over projects on a card.
- Not covered: lists that are not about projects (an agent's tags, a workflow's gates) keep their
  own rules; a `title` is not read by every assistive technology, which is why a panel or a page
  holds the full list wherever the caller can act.
