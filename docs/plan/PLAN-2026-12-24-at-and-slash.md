# Plan 2026-12-24 — `@` names every object, `/` every skill

Stream **S109**. Decision: [ADR 0362](../adr/0362-a-skill-may-belong-to-a-project-or-a-person-and-a-discussion-uses-it.md).
Origin: the product owner's request of 2026-12-24, after ADR 0361 gave the box of a discussion a first `@` (four kinds)
and a first `/` (six gestures).

Where this page and the code disagree, the code wins and this page is fixed in the same pull request.

## Order

```text
S109-01 docs ── S109-02 contract ─┬─ S109-03 scoped skills ─┬─ S109-04 sharing
                                  │                         ├─ S109-05 Ask uses skills ── S109-11 Ask proposes one
                                  ├─ S109-06 kinds, `@` route ── S109-07 the other kinds, `open_object`
                                  ├─ S109-08 console `@` ── S109-09 console `/`
                                  └─ S109-10 console skill pages
S109-12 docs, evals, demo (last)
```

## S109-02 — contract: the skills a discussion uses, and every object a message may name

`packages/contracts/openapi.yaml`, `ts/api.ts`; `CONTRACT_ONLY` in `test_contract_conformance.py`. Alone in its pull request, read by a person.

- The sixteen operations and `MentionKind`'s nineteen kinds are in `openapi.yaml` and its types.
- A client that sends or reads the four former kinds sees no change.

## S109-03 — feat(api): skills of a project and of a person

`db/models/skills.py`, migration `4c7e2a9d5b18`, `schemas/skills_of_ask.py`, `services/scoped_skills.py`, `routers/scoped_skills.py`, `services/memberships.py`, `services/project_erasure.py`.

- A member writes their own; nobody else reads it, an administrator included, and gets the 404 of a missing one.
- A project's needs `project_owner` to write and the project's read to read.
- A version found `high` is refused with what was found and nothing is stored.
- No lookup of the library, an agent, a run or a plugin returns one of these skills.
- A membership that ends deletes the person's; an erased project deletes its own.

## S109-04 — feat(api): a skill is shared by copying one version

`services/skill_shares.py`, `routers/scoped_skills.py`.

- Whoever may write at the destination shares at once; anybody else asks, and one request waits at most.
- Accepting checks the copy again; a name already taken there is a 409.
- Only whoever may decide reads the files asked for, while the request is pending.

## S109-05 — feat(api): Ask uses the skills of the person, the project and the organisation

`services/usable_skills.py` (the only place that joins the library and the two others), `services/conversation_skills.py` (`use_skill`, `find_skill`, the note of a named skill), `services/conversation_extras.py`, `routers/ask_skills.py`.

- A named skill's `SKILL.md` goes with the message, bounded, with its version kept on the message.
- Ask is told names and descriptions only, and loads one with `use_skill`; the step names it.
- A project's skill is told only in a discussion about that project.
- Neither switch off, nor an archived, unapproved or unreadable skill is told, loaded or accepted.
- A skill adds no tool, runs no script, and every write is still a proposal.

## S109-06 — feat(api): `@` lists every object the person may name

`services/named_objects/` (`base.py`, then a module per kind: project, work_item, run, workflow, automation, decision, finding, discussion, file), `registry.py`, `routers/mentionables.py`, `services/discussion_mentions.py` (its four readers move to the registry).

- Every choice listed is accepted as a mention by the same person, for each of the nineteen kinds.
- Without a letter, what was used last; with some, names that begin with them first.
- `within` lists a project's, a base's and a work item's objects; repository files only there.
- A restricted work item is neither offered nor told to exist.

## S109-07 — feat(api): Ask opens what a message names

`services/named_objects/` (artifact, knowledge_base, document, agent, assistant, skill, connector, member, group, plugin), `services/conversation_open_object.py`.

- An artifact written in another discussion, named with `@`, is read by Ask.
- `open_object` answers for each kind without a reader, bounded, as data, under the person's rights.
- An unreadable and a missing object give one answer.

## S109-08 — feat(web): `@` lists, filters and opens every kind

`components/ask/assist/` (`composer-assist.tsx` splits into the list and its two sources), `lib/mentions.ts`, `lib/mentionables-api.ts`.

- `@` alone shows what was used last; typing ranks the server's answer without reordering it.
- Tab or the arrow opens a project, a base or a work item; Escape or the way back returns.
- Each kind has its icon, its word in two languages, and a link in the person's message.
- The keyboard and a screen reader follow each step; nothing is sent by a choice.

## S109-09 — feat(web): `/` lists gestures and skills

`components/ask/assist/slash.ts`, `lib/usable-skills-api.ts`, the six gestures' words.

- Groups: mine, the project's, the organisation's, the gestures; the sign alone shows a few of each, a row of filters
  keeps one. Each skill has its description.
- A skill stays in the text as `/name` and is sent by its id; what follows is its request.
- A name shared by two owners is shown with its owner and never mixed up.
- `/` in a path or an address opens nothing.

## S109-10 — feat(web): write, read and share a skill

`app/skills/`, `components/skills/`, `app/admin/ask/`, `lib/scoped-skills-api.ts`.

- The skills page has the person's, each project's and the organisation's.
- An editor and a zip publish a version; what the gate refuses is shown at its line.
- Sharing says whether it is done or asked; who decides reads the text before accepting.
- An administrator has the two switches, with what each one stops.

## S109-11 — feat: Ask proposes a skill, the person keeps it

`services/conversation_skill_proposals.py`, `components/ask/proposal-card.tsx`.

- Ask proposes a skill on a card that shows its whole text; nothing exists before the confirmation.
- The card keeps it for the person, or for the project when they may write there.
- A proposal the gate refuses says why on the card.

## S109-12 — docs, evals and demo: `@`, `/` and skills

`docs/site/use/`, `docs/site/build/skills.md`, `plugins/ask/evals/`, `apps/web/e2e-assistants/`.

- Two pages of the site say how to name an object and how to write, use and share a skill.
- The Ask suite holds cases where a skill fits, does not fit, and tries to give itself a right.
- The demo's browser suite names an object and uses a skill of each owner.

## Out of this plan

- An agent or a run carrying a project's or a person's skill (ADR 0362 §2).
- Running a skill's scripts in a discussion (§6).
- Instructions a person writes once for every discussion, and a side question during an answer.
