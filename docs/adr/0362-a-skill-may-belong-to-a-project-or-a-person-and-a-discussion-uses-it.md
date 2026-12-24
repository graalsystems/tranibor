# 0362 — A skill may belong to a project or a person, and a discussion uses it; `@` names every object and `/` every skill

- **Status**: accepted, 2026-12-25 (proposed on 2026-12-24, product owner's request of that day: "`/` must also offer
  the custom skills of the organisation, of the project and of the person, and `@` must be complete"); stories S109-01
  to S109-12
- **Concerns**: new tables `scoped_skills`, `scoped_skill_versions`, `skill_share_requests`; the tag `skills-of-ask` of
  the contract; `MentionKind`; the house assistant's tools `use_skill`, `find_skill`, `open_object`, `propose_skill`; the
  console's Ask box and its skill pages. Amends [ADR 0361](0361-the-box-of-a-discussion-shows-one-mode-and-names-its-objects.md)
  §4 (four kinds) and §5 (six gestures, no more); extends
  [ADR 0033](0033-agent-registry-and-skill-library.md) (skills are the organisation's) and
  [ADR 0050](0050-skill-supply-chain-gate.md) (the gate), and follows the scopes of
  [ADR 0061](0061-agent-ownership-scopes-and-forks.md)

## Context

A skill is a folder with a `SKILL.md`. Today it belongs to the organisation, only its administrators write one, and only
the agents of a run load it: a discussion knows none. A person who has a good way of doing something has no place to keep
it, and a project no way to share its own.

`@` offers four kinds of object while the console's search knows ten, and nothing before a letter is typed. It can offer
a work item the server then refuses (a restricted one), and Ask has no tool to open an artifact written in another
discussion: it is told the title and cannot read the text.

Other vendors' assistants let `@` name tables, notebooks, files and skills, list commands with `/`, and load by
themselves the skills whose description fits. Their skills belong to a workspace or a person; the documentation read on
2026-12-24 states no project level.

## Decision

1. **Three owners.** A skill belongs to the organisation (the library, unchanged), to a project, or to a person.
   Every member writes their own; a `project_owner` writes their project's; an `org_admin` the organisation's. A
   personal skill is read by its owner alone: an administrator sees that some exist, by number, never what they hold.
   A project's skill is read by whoever reads the project.
2. **Kept apart from the library.** Skills of a project and of a person live in tables of their own, not in `skills`
   with a scope column. An agent binds `{slug, version}` and the runner, the catalogue, the plugins and the importers find
   it by organisation and slug: in one table, a single lookup without its scope would hand a run a person's private
   text. Apart, no existing lookup can. So an agent does not carry a project's or a person's skill: it is shared to the
   organisation first.
3. **Same checks, no new queue.** A version is immutable, has a digest and goes through the same gate and scanner. A
   version of a project or a person found `high` is **refused**, with what was found, instead of waiting for a
   reviewer; an administrator may still publish it in the library, where a second reviewer reads it.
4. **Sharing copies.** A skill is shared to a project or to the organisation by copying one version, checked again. Who
   holds the right there does it at once; anybody else asks, and who holds it accepts or refuses with a reason. The
   original stays its owner's.
5. **Ask uses skills in two ways.** *Named*: `/name`, or `@`, adds a mention of kind `skill` whose `SKILL.md` goes with
   that message, bounded, and the message keeps the version. *By itself*: the house assistant is told the names and
   descriptions it may use (the person's, the organisation's, and those of the project the discussion is about), and
   loads one with `use_skill` when it fits; the step says which. Beyond thirty, `find_skill` searches the rest.
   Only the house assistant does so; an installed assistant keeps what its version declares.
6. **A skill is text, not a power.** It gives no tool, no right and no network. Its scripts are read, never executed by
   the platform's own process. Every write is still proposed and confirmed by the person (ADR 0361 §6). A skill cannot
   change these rules, and the model is told so where the skill is given.
7. **The organisation decides.** Two switches for its administrators: whether projects and people may have their own
   skills, and whether Ask picks one by itself. Both are on by default. Off, what exists is kept and no longer offered.
8. **`@` names every object the person may open**: project, work item, run, workflow, artifact, knowledge base, document,
   agent, assistant, skill, connector, member, group, discussion, automation, decision, finding, plugin, and a file of a
   project's repository. One module per kind holds how it is found, read and described, so that what is offered is what
   the message accepts: **`@` never offers an object the server would refuse.**
9. **`@` works before a letter is typed.** It lists what changed last, filters by kind, and opens a project, a
   base or a work item to list what is in it. A name that begins with the words comes before one that contains them,
   and the discussion's project first. Repository files are read from the connector only inside a project, never in the
   general list.
10. **What is named can be opened.** `open_object` returns, as data and bounded, any named object that has no reader of
    its own. As before, the message carries the reference and the title, never the content; a skill is the exception
    (§5), because a person who names one asks for it to be followed.
11. **`/` lists gestures and skills**, in groups: mine, the project's, the organisation's, then the gestures. The
    sign alone shows a few of each, so that the gestures hide no skill, and a row of filters keeps one group whole; once
    letters are typed, the gestures they begin come first. A gesture still writes a visible sentence and spends nothing by itself. A skill
    stays in the text as `/name`, and what follows is its request. `/` opens at the start of the message and, for skills,
    after a space.
12. **A skill is written with Ask or by hand.** Ask proposes one from the discussion on a card that shows its text; the
    person confirms, and it is theirs. The console also has an editor and an upload. A discussion that read
    restricted content keeps none: a skill holds no mark of its source, so it would carry that content out unsaid.

## Alternatives rejected

- *One table with a scope.* Eighteen lookups by slug to correct, and the nineteenth to come would leak (§2).
- *Loading every skill's text into the prompt.* Its cost is paid at each question; names and descriptions are enough.
- *Running a skill's scripts in Ask.* The API is not a sandbox. A run in a sandbox already loads the library's skills.
- *Personal skills under review by an administrator.* The owner is the only reader and nothing is executed.

## Consequences

- `MentionKind` grows and `ConversationMention.ref` accepts 512 characters. A client that does not know a kind shows its
  title without a link.
- A departing person's skills are deleted thirty days after their last membership of the organisation ends. Until then
  nobody reads them, an administrator included, and what they asked to share is withdrawn; back within the delay, they
  find their skills. A project's go with the project. A copy already shared stays.
- A discussion's cost rises by the names and descriptions told, at most thirty lines, in the part the cache keeps.
- Not taken: instructions a person writes once for every discussion, and a side question asked during an answer.
  Another vendor has both; they are separate decisions.
