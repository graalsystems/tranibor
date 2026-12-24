# 0295 — An artifact belongs to a work item or to a person, keeps its source, and is shared by grant

> **Amended (S91-36, product owner 2026-12-22)**: the panel that previews an artifact (§4, the Ask panel and the
> Artifacts page of §6) lies over the page instead of beside it, and a press anywhere else closes it: the
> console's one side panel, as recorded in [ADR 0293](0293-ask-writes-files-the-core-renders-from-markdown.md)'s
> amendment. On the Artifacts page the list keeps its width while a preview is open, and another title of the list
> shows that artifact in the same panel.
>
> **Amended (S91-38, product owner 2026-12-23)**: a row of the Artifacts page (§6) opens the artifact's own page,
> `/artifacts/{id}`, in both lists; the panel is no longer used there, and stays beside a discussion. The page opens
> on the version its address names (`?version=N`, as the links Ask writes do), on the latest otherwise.

- **Status**: proposed, 2026-12-13 (product owner's request of the same day: "artifacts that can be shared,
  produced by an agent or by Ask, as Claude and Onyx offer", and the five arbitrations recorded under
  "Arbitrations"; story S95-01; accepted when the owner merges it)
- **Concerns**: the `artifacts` table and two new ones (`artifact_heads`, `artifact_grants`), the object store's
  keys, new routes under `/me/artifacts` and `/artifacts/{id}`, the house assistant's tools, the additive
  `messages[].artifacts`, the console's Ask panel and a new Artifacts page, a new kind of personal notice, the
  retention and the erasure by user; amends [ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md) §1 and §3;
  replaces §4 and §5 of ADR 0293 (pull request #3096, not merged) before any release carries them; builds on
  [ADR 0081](0081-knowledge-base-rights.md) (grants),
  [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md) (the restricted mark),
  [ADR 0129](0129-an-artifact-says-how-it-is-shown.md),
  [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md),
  [ADR 0230](0230-a-discussion-is-about-something-everything-a-project-or-a-work-item.md) §7,
  [ADR 0237](0237-a-file-dropped-into-a-discussion-is-that-discussions-private-source.md) and
  [ADR 0246](0246-a-person-is-told-in-person-by-a-link.md)

## Context

What the code holds on 2026-12-13:

- **A ticket's artifacts are the right foundation.** ADR 0049 and ADR 0129 give a revision its type, its
  version, a sha256 checked on every read, its producer and its bytes in the object store. But every row of
  `artifacts` belongs to a work item, and only the members of its project read it.
- **Nothing is shared.** No grant on an artifact, no link, no page of its own, no way to send something to a
  colleague. A discussion is its owner's alone (ADR 0230 §7).
- **Ask's first files went elsewhere.** Pull request #3096 (ADR 0293, S63-137) lets Ask lay out a pptx, docx or
  xlsx from Markdown, and keeps the file as a discussion file (ADR 0237): a `KnowledgeDocument` with its bytes
  in PostgreSQL, six exclusions so that it does not behave like a source, a digest salted with the discussion
  and not checked when served, versions rebuilt in the browser by matching file names, a type read from the
  extension. It is its owner's only, and is erased with the discussion after 90 days. Meanwhile the research
  report of the same assistant is already an `ArtifactRecord` (ADR 0239). That makes five kinds of files on two
  storage backends, and the newest one cannot be shared without moving its data.
- **The file is kept, its source is not.** The Markdown Ask wrote survives only as a tool-call argument in the
  model's history. Once the discussion is compressed, a revision starts from nothing; a person cannot export
  the same content to another format.

What the two products the owner named do, as read on 2026-12-13 (Onyx in its source, tags `v5.2.4` and `main`;
Claude in its public documentation):

- **Onyx Craft (5.2)** runs a coding agent in one sandbox per user and shares a live development server, relayed
  on the product's own origin, with "only me" or "the whole organisation" as the two scopes. The shared
  application stops when its author's sandbox sleeps, has no versions, and its generated script runs on the
  product's origin in the reader's browser. Its `main` branch removes that design: files written from the chat,
  with numbered versions, readable by whoever reads the chat.
- **Claude** renders a page from a separate origin with no network, starts every artifact private, and shares
  it with people, the organisation or a link, under an administrator's settings.
- **Both give the reader what the author's rights put into the artifact.** Neither says so when sharing.

## Decision

1. **One concept, not two.** An artifact stays what ADR 0049 says: a revision of a named output. The named
   output is held by **a work item** (unchanged) or by **a person** (new). No "document", "page" or "canvas"
   is added beside it: one vocabulary of types, one set of viewers, one storage.
2. **A person's output has a head.** A new table `artifact_heads` (`id`, `org_id`, `owner_user_id`, `name`,
   `title`, `layout`, `origin`, `published_version`, `kept_at`) names the output; `origin` is the identifier of
   the discussion that first wrote it, kept as text so that it outlives the discussion, and a head is unique
   on owner, origin and name. Its revisions are rows of `artifacts` with `head_id` set and no work item (a
   check holds exactly one of the two), unique on head and version. An inline value stays in the row and a
   file's bytes go to the object store under `orgs/<org>/people/<user>/artifacts/<head>/<sha256>`, as ADR 0049
   §3 says for a work item. Everything else of ADR 0049 holds unchanged: the
   plain sha256 recomputed on every read, a version is a distinct content, a row never changes, the type is a
   key of the contract's vocabulary, the producer is `assistant:<conversation>`. A work item's output has no
   head until it is shared (point 14). As amended by ADR 0341 §4 (S102-19): a kept tool whose discussion was
   erased, or is no longer its owner's, is moved by its owner to a new discussion of theirs, and `origin` names
   that one from then on (`artifact.moved_to_discussion`, the one that was first in the audit row).
3. **Only its owner reads it, and the database says so.** `artifact_heads` and the revisions it holds carry a
   restrictive row-level policy keyed on the request's user, like a personal space (ADR 0134 §1). An
   administrator, whatever their role, gets 404. A test fails if a route or a listing reads a person's
   artifact without the function of point 8.
4. **The source is the artifact; an Office file is an export.** Ask writes Markdown, and the revision is that
   Markdown (type `markdown`, inline). `layout` (`document`, `slides` or `sheet`) says how it is laid out: a
   fact of display, not a type (ADR 0129 §1). `GET /artifacts/{id}/versions/{n}/export?format=` renders a
   `pptx`, `docx`, `xlsx` or `md` with ADR 0293's renderer (a child process, nothing fetched, never a formula).
   An export is a pure function of the revision's digest, the format, the artifact's title and the theme's
   accent: it is rendered on demand, kept in the API's memory for a short while and never stored, so it has no
   row, no version and nothing left to erase (amended by story S95-03: the object store has no listing, and a
   key that holds the accent could not be enumerated when the artifact is erased). The panel previews the
   export with the Office viewers a ticket already uses, and shows the source beside it. As built (S95-20,
   owner review of 2026-12-17: "it is not in the colours"): the plain document also draws a table's header in
   the accent, its text in the ink that reads on it, as the deck and the workbook do; a template's tables keep
   their own design. The console's Word viewer reads a colour a paragraph style gives (through `basedOn`) and
   a cell's shading, so the headings it previews are in the accent the file holds.
5. **Two tools, whatever the format.** `write_artifact(name, layout, content)` creates an output or replaces
   its content; `edit_artifact(name, old, new)` replaces one passage and makes the next version. A refused edit
   answers with the current text, bounded, so that revising no longer depends on what the model's history
   kept. They are offered as ADR 0293 §7 says (the house assistant, in a discussion that may write) and need
   no confirmation card (its §6). Both definitions join the prefix of every turn: the story that adds them
   records `tranibor_ask_tool_definition_tokens` before and after. `messages[].artifacts` (head, name, version)
   replaces `messages[].files` of pull request #3096.
6. **It lives as long as its discussion, unless it is kept.** An output nobody kept is erased with its
   discussion and by its retention, as a dropped file is (ADR 0237 §6). **Keep** is the person's gesture, and
   sharing keeps: `kept_at` is set, and the output then lives until its owner erases it or is erased (point
   12). As built (S95-06): a shared artifact stays kept while a grant exists (409 `shared`). Erasing
   the discussion leaves what was kept; `origin` then names nothing a route can read. A discussion holds at
   most 50 outputs, a revision at most 10 MiB (ADR 0293's bounds). The console lists a person's kept
   artifacts, and those shared with them, on one page. As amended by story S63-154: what a make writes (ADR 0334)
   is kept as it is written, since the person confirmed the make on its card; one `artifact.keep` audit row
   by the platform, `why: made`. Its owner may unkeep it as any other.
7. **Shared by grant, inside the organisation.** `artifact_grants` (`head_id`, `subject_type`, `subject`,
   `role`) has the shape of `knowledge_grants` (ADR 0081): the subject is a person, a group (ADR 0160), a
   project or the organisation; the only role of this record is `viewer`. A reader is a signed-in member:
   there is no address that works without a session, and nothing is served to anyone outside the organisation.
   As built (S95-06): a grant also carries `owner_user_id`, the head's owner, so that the policy of the grants
   names the owner without reading `artifact_heads`, whose policy reads the grants; a person is named by their
   id (an address given to the route is resolved to a member, and never stored), the organisation by its id,
   and an artifact has at most 100 grants. A machine account is neither a subject nor a reader. Deleting one
   of the organisation's own groups removes the grants that name it; a group that comes from the identity
   provider's claim is a name the platform does not own. A group is stored under one spelling, its bare name,
   so that deleting it, or renaming it from the identity provider, removes every grant of it. A membership
   that ends removes the grants on what the person shared there, which nobody else could unshare, and those
   that name them; an artifact left with no grant publishes nothing. The artifacts themselves wait for point
   12.
   **Amended 2026-12-28:** a membership that ends takes nothing from the readers for a week, and what was
   shared is then handed over rather than unshared.
   - **The week.** When a person holds no role on the organisation any more, whatever ended it (an
     administrator, a sign-in whose identity provider maps the organisation no more, a directory), nothing
     changes hands and nothing is unshared. Readers go on reading the published version, under every rule of
     any reading (the organisation's setting, groups, confidential projects). The person has no access.
     Their artifacts' schedules and delegations stop at once, since they run in their name, and the grants
     that name them as a reader go at once. Back within the week, they find their artifacts and their shares
     as they were; what was stopped stays stopped. A directory that is wrong for an hour must not move
     anything for good, which a hand-over made at the removal would.
   - **The date** is `artifact_heads.owner_left_at`, written each time the organisation's role ends (a role
     in a project that ends later does not move it). The retention pass forgets it when the owner is back,
     and dates a shared artifact whose owner is gone without one. `person_artifacts.owner_stands` is the one
     place that says whether readers still read: seven days (`HELD_FOR_DAYS`), and one more for the daily
     pass to reach it, so that there is no gap, and an end should no pass run.
   - **Past it**, the retention pass (`artifact_grants.settle_departures`) applies the rules below, as they
     stand at that moment. One transaction per owner; the heads are held before they are read, so two passes
     settle each once. A file copied by a transaction that does not commit is deleted when it ends.
   - **An erasure within the week** (by user, or of the frozen space) hands over first, then erases what is
     the person's alone. The erasure of someone who is still a member is unchanged.
   - **Who.** Someone who reads the published version at that moment, asked of `artifact_access.readable`,
     never anyone else. Asked in this order, the oldest member first: a person named by a grant (an editor
     first), an owner then a member of a project named, an administrator when the organisation is named,
     anyone else. They hold a role on the organisation itself, are not a machine account, are not being
     removed at the same moment, and hold no artifact of the same name from the same discussion. An artifact
     written in a confidential project (ADR 0372) goes to a member of that project only. Once the discussion
     is gone its project is unknown, and the rule of the reader alone applies.
   - **What.** The head, its address, its grants and its shared records, with the published version alone: a
     new revision row holding what a reader is told (no recipe, no render check, no discussion id), and for a
     file, a copy of its bytes under the holder's own key. The leaver keeps a second head, shared with nobody,
     with every revision they wrote, the title and the recipe's values: it is theirs on their return, and
     erased with their data. Nothing of the holder's goes with that erasure.
   - **The holder** is told once (`artifact_handed_over`: the title the readers are shown, withheld for a
     restricted version). One `artifact.hand_over` audit row.
   - **Not handed over**, and unshared at the end of the week: what no reader can hold, a copy of a work
     item's output and a copy of an offered tool. What was shared with nobody stays as it was.
   - **A file the store cannot copy** is tried again at each pass for seven more days (`RETRIED_FOR_DAYS`),
     its shares kept and read by nobody once the readers' last day is over; a hand-over that succeeds gives
     them their reading back. After that it is unshared: an outage ends, a file that is lost does not come
     back.
   - An administrator does not choose the holder: that takes a change of contract, left for later.
   Amended by [ADR 0314](0314-an-artifact-with-data-keeps-its-own-records-and-reaches-them-through-the-console.md)
   §3 (S97-09c): a grant's role is `viewer` or `editor`. Both read the published version and decide nothing; an
   editor also writes the shared records of an artifact with data, and the owner is an editor. The owner
   chooses the role in the share dialog; sharing again with the same subject under the other role changes it,
   and leaves an `artifact.share` audit row naming the role it replaces (`role_was`). Who writes is
   `artifact_access.edits`, asked beside `readable`.
8. **One function decides.** `artifact_access.readable(principal, head)` is the owner, or a grant that names
   the person, one of their groups, a project they read or the organisation. Every route, MCP tool, listing
   and search result goes through it. Removing a grant answers 404 at the next request: nothing is cached
   between the grant and the read. As built (S95-06): the function answers what the caller is, `owner` or
   `reader`, because a reader sees less, and `artifact_access.owns` stays the question for every gesture that
   decides something. A project grant covers the **members of the project**, as a knowledge grant does (ADR
   0081), not everyone whose organisation-wide role reads every project: sharing with a project names a team,
   and sharing with everyone is the organisation's grant. A reader is a member of the organisation now, at any
   level. The owner holds a role in the organisation, or lost it less than a week ago (point 7, amended). The
   organisation's setting (point 10) is read at every read as well: turning it down stops what was shared
   before. On PostgreSQL the policies of point 3 widen to match: a session whose stated subjects
   (`app.current_subjects`, set by the reader's doors as `app.current_user` is) name a grant selects that
   grant, its head while a version is published, and the one revision that is published. The database trusts
   the stated subjects as it trusts the stated user; the setting and which columns of the head a reader is
   answered are the application's. As built (S95-09): the MCP door lists and reads through the same functions,
   with two tools of their own, `list_my_artifacts` and `read_my_artifact` (the door's `read_artifact` stays
   the work item's), on the root door and for a token that is not bound to a project. They need the door's
   read scope and no scope of their own, answer everyone who may not read with the words they have for an id
   that does not exist, and write nothing. An external agent (ADR 0033) has them only when its version names
   each in full: its patterns were written for the organisation's work, not for its person's documents. What
   others wrote is handed over inside a fence whose tags carry a marker drawn for the answer, so that a
   shared document cannot close it and speak for the platform to its reader's agent.
   As built (S95-16): the organisation's search (ADR 0266) finds a reader's
   artifacts by `published_title`, never by the title the head has now.
9. **A reader sees the published version.** Sharing publishes one version (`published_version`). The versions
   the owner writes afterwards are theirs alone until they publish again. A reader gets that revision (its
   content, its exports, its digest), its producer and its provenance, and nothing else: not the discussion,
   not the other versions, not the sources. As built (S95-06): `published_at` says when `published_version`
   last moved, and is what the listing of what is shared with a person sorts on, since the date of the last
   write would tell a reader that a later version exists. The title and the layout belong to the artifact and
   move with every write, so `published_title` and `published_layout` keep what they were when the version was
   published: a reader is shown those, and their exports are named and laid out by them. They are the
   artifact's at that moment, not the version's: an owner who shares an older version shares it under the
   title the artifact has now. The producer a reader is told is `assistant`, without the discussion's id, with
   the owner's name. A reader who asks for another version is answered as for an artifact that does not exist,
   whether the artifact has that version or not. The first share publishes the latest version unless it names
   one; a later share adds a reader and never moves the published version (409 `already_published`); removing
   the last grant clears it, and the artifact stays kept. No tool publishes: `write_artifact` and
   `edit_artifact` make versions only.
10. **What it was made from is recorded, and shown before it is shared.** Each revision snapshots its
    `provenance`: the references, never the content, of what the discussion had read when it was written
    (knowledge bases, connectors called as the person, dropped files, the web), taken from the journal ADR
    0235 §4 already keeps, and `restricted` when the discussion carried the restricted mark (ADR 0114). The
    share dialog names them and says the plain fact: a reader gets what the artifact says, whatever their own
    rights at the source. A restricted revision is shared only after a second confirmation that names the
    restricted sources. An organisation setting `artifacts.sharing` (`all`, the default; `not_restricted`;
    `off`) lets an administrator refuse more. As built (S95-05): the snapshot reads the rows the discussion
    keeps of its own calls (`knowledge.cited`, `turn.source`, `turn.step`, `input.images`; ADR 0235 §5 and
    §6), because the reads journal of §4 names neither the base nor the document of a knowledge search, and
    asks that journal only whether a web search was booked; `restricted` is a restricted read in the sense of
    ADR 0114, not the discussion's mark, which a file of the person's sets too (ADR 0238 §5): the mark names
    its first reason only, so it now also remembers a restricted read made after a file, and it is itself kept
    in the provenance as `tainted`. As built (S95-06): the setting and the confirmation apply to a share and
    to a publish alike, and the confirmation is asked for every share of a restricted version, not once per
    artifact: it is given for a reader, and for a version the owner names (422 for a confirmation without
    `version`), never for whatever happens to be the latest. A stored setting that is not one of the three,
    and an organisation that cannot be read, count as `off`. The refusals carry a `code` (`sharing_off`,
    `restricted_not_shared`, `restricted_confirmation_required` with the restricted sources' labels). A reader
    is shown the provenance of the published version: labels and references, which are identifiers and open
    nothing, but do say that a source exists.
11. **Told by a link, and audited.** Sharing with a person queues a personal notice of a new kind,
    `artifact_shared` (ADR 0246: a reference and a link, never the content). A group, a project or the
    organisation is not notified member by member. `artifact.keep`, `artifact.share`, `artifact.unshare`,
    `artifact.publish` and `artifact.erase` each leave one audit row, and so does the first read of a version
    by each reader (`artifact.read`): who, which head and version, never the content. As built (S95-06): the
    notice's reference is the artifact's id, so a share asked again queues nothing and sharing, unsharing and
    sharing again tells a person once, and its line is one fixed sentence: the title and the owner's name are
    not in it either. The delivery asks the reader's door: a person who would not be handed the artifact at
    that moment is told nothing. A first read is one row of `artifact_reads` per head, version and reader,
    which is what makes the audit row a first read's only; the owner's own reads are not audited.
12. **Erased with its owner.** The erasure by user (ADR 0133 §6) deletes the person's heads, revisions
    and grants (an export is never stored, point 4), bytes first and rows after, as task artifacts are; their readers then get 404. Grants
    that name an erased person go with them. The erasure by subject deletes the revisions whose provenance
    names the subject. As built (S95-08): the erasures of ADR 0133 §6 are an installation's, so a head
    remembers the installation whose discussion wrote it (`artifact_heads.installation_id`), and each erasure
    reaches that installation's artifacts and no other installation's. A copy of a work item's output (point 14)
    belongs to no installation: what the erasures do with it is said there, and what the retention does once its
    owner left. A person removed from the
    organisation still asks theirs. The snapshot of §10 holds references and never a subject, so a revision names the subject when its
    discussion had read about it by the time it was written, which the reads journal says. A head left with no
    revision goes; one whose published revision went is published to nobody, and no other version is published
    in its place. A head that stays loses its title and its layout, the published ones too: a revision records
    neither, so nothing says what an earlier one was called, and what a later write said must not stay. It is
    then called by its name, which its first version gave it, before the read. The retention erases a head nobody kept whose discussion is gone, thirty days after its last
    write.
13. **Ask still runs no code.** A deliverable that needs data crunched, a chart computed or an existing file
    edited is the work of a run (`run_task`, ADR 0239's pattern): the run writes its files in
    `.tranibor/outputs/`, they are artifacts of its work item, and the same panel shows them.
14. **A work item's output is shared the same way, later.** It gets a head when a person who reads the work
    item shares it (story S95-11); until then the project's rights are the only door. A workflow may then
    declare that an output is published to an audience when its step ends (S95-12, a contract change). As
    built (S95-11): the head is the **sharer's own**, and its revision is a **copy** of the work item's at the
    version they chose, with the same content, type and digest, its bytes under the head's own key. The work
    item's artifact does not move: its project goes on reading it under the project's rights, and nothing of
    the work item is reachable from the copy, so points 3, 8 and 9 hold unchanged. The head remembers where it
    came from (`source_work_item_id`, and `source_version` on each revision): one head per person, work item
    and output, and publishing a later version of the work item copies it as the head's next revision.
    - **Who shares**: a person, never a machine account, who reads the work item **now**, by the function that
      serves its content (its project's rights and the mark of ADR 0114), asked at every share and at every
      publication, not only at the first; whoever may not gets that route's own answer. They also hold a role in
      the organisation, as every owner of a head does. An owner who no longer reads the work item keeps the copy,
      and it stays shared: its readers got what the owner could give, and the owner's right to withdraw it does
      not depend on the work item. Nothing more is shared or published from it.
    - **What a reader is told**: what point 9 says, and "an output of a ticket" with the output's name as the
      provenance: never the work item's id, key, title, project or run. The owner is told which work item, with
      a link, while they read it.
    - **Restricted**: the copy is restricted when a restricted base marks the work item at that moment, and
      point 10 applies. The mark of ADR 0114 covers what was written before it and is read as it is now, so a
      work item marked **after** the share stops the reads at the next request, until its owner confirms again:
      what they confirm is published as a restricted revision of the same content.
    - **What is not shared**: a file a caller handed to the work item, which is no output of it; a level, a
      metric, a key-value and a diff, which are read on the work item; more than 10 MiB; more than 50 outputs of
      one work item per person.
    - **Erased with its work item**: deleting the work item or its project takes the copies with it, by foreign
      key; the erasures that start from a work item call `person_artifacts.erase_copies`, which deletes the
      copies' bytes first. A share and an erasure of the same work item happen one after the other: each
      holds the work item's row before anything else of it, so the erasure sees the copy or the share finds
      nothing to copy. The order is one everywhere: the work items, then every head, at once and by id, then
      what hangs from them. A retention that clears a work item's old artifacts does not: a shared copy is kept
      (point 6).
    - **Erased with its owner, whichever assistant is asked.** The erasure by user is an installation's, and a
      copy is nobody's but the person's: no discussion wrote it. So the erasure by user of **any** assistant of
      the organisation also takes **every** copy the person holds there, and what names them on other people's
      copies; what another assistant's discussions wrote waits for that assistant's own erasure. Left to "the
      right one", a copy would be left by all, and a person who has several assistants would be told that
      everything went while what they shared went on being read. It is the larger of the two readings, and loses
      nothing: the work item keeps the original. The question says it before, and the answer counts the copies
      apart (`artifact_copies`, beside `artifacts`).
    - **Once the owner left the organisation**, they are answered 404 on their copies, whose readers go on
      reading for a week and then none (points 7 and 8). They erase them like the rest, through an assistant; the retention erases them in any case
      **thirty days after** the owner lost their role, since an organisation may have no assistant, and nobody
      could then ever do it. What a discussion wrote may be the only one, and waits for its owner; a copy is not.
      The thirty days are for a membership that ended by mistake (a wrong click, an identity provider that for a
      day maps nobody): back within them, the owner finds their copies, published to nobody, and shares again.
      The day is written on the copy by the end of the organisation's role (`artifact_heads.owner_left_at`),
      each time it ends; a role in a project that ends later does not move it, and neither does anything else.
      `updated_at` could not be that day: it says when the artifact was last written, and an old copy would go at
      once. A copy whose owner is gone and that holds no day is given the day of the first pass that sees it.
    - **Erased with a subject**: the copies of the outputs of the task runs whose reads were about the subject,
      whoever holds them, before those outputs. The export counts them with the other revisions
      (`person_artifact_revisions`). A copy has no title and no layout of its own, so none is left to say what
      an erased version said.
    - **Never an orphan**: the retention of a head nobody kept whose discussion is gone (point 12) leaves copies
      alone. The audit rows of an erasure name a copy by its id, with its work item's id and the output's name
      (no name for an erasure by subject), never the work item's key or title.

    As built (S95-12): a transition declares `publish: { report: { to: [project, organisation, { group: <name> }] } }`,
    an optional key of the workflow contract. It is the share above, made by the workflow in a person's name.
    - **When**: once the step's result is accepted and its gates pass, or, on a person's transition, once they
      approved. The interpreter alone knows that, so it calls, behind the marker `publish-outputs` asked only where
      a transition declares the key, one activity per output after the state is written. A failure is recorded on
      the ticket and never fails the step.
    - **Who is acting**: the copy's owner is a person, with a role in the organisation, who reads the ticket now. In
      order: the owner the workflow already publishes this output through; the responsible person once they
      **accepted** (ADR 0247: an offer is no consent); the person who started the work item, as ADR 0097's rule
      names them (a child's is its parent's); nobody, and then nothing is published. Never a machine account, the
      workflow's author or the platform. So a responsible person who changes moves nothing while the first owner
      qualifies: the readers keep one address. Once the owner no longer does (they left, or no longer read the
      work item), the next person gets a copy of their own, **at a new address**; the former copy stays as its
      owner left it and no longer moves. Publishing through somebody else's head was refused: the new person
      would share what they do not own, or the former owner would answer for what they no longer read.
    - **Whom**: the project, a group, or the organisation; the contract has no word for a person. Whoever saves the
      workflow names a group or the organisation only as they could share with it by hand, so a machine account and
      a template name the project alone; `artifacts.sharing: off` refuses them all. Every step asks again, of the
      person it acts for.
    - **Which version**: the one that was accepted, named at the acceptance and kept in the interpreter's
      history, never read when the activity runs: what the step's run produced (`record_run_outcome` returns it),
      or what the work item held when the person approved (the API reads it with the decision and sends it in
      `HumanDecision.outputs`). So neither a later version nor a retry publishes content nobody accepted. Gone or
      restricted, it is not replaced by another, and the timeline says why. Readers keep a newer accepted
      version; a version the owner chose by hand, which no step published, is given to no other audience.
    - **What waits for a person**: restricted content. Nothing confirms it for them.
    - **The owner's gesture wins**: `output_publications`, one row per work item, output and owner, remembers the
      subjects they stopped sharing with, or that they stopped altogether (the last reader removed, or the copy
      erased, alone or by the erasure of their data, which leaves this row and no content), even before the workflow ever published. The workflow does not share with those again, nor go
      round them through another person while they qualify, until they share again by hand; nor does it publish
      again a version they went back from. A group that ends is not their gesture.
    - **Once**: the row of the work item is locked, and an output already copied, published and granted is left as
      it is, with no second event, audit row or notice.
15. **Editions.** Everything above is in the core, for its one organisation. The enterprise layer may add,
    through the existing seams and with no licence check: a retention for kept artifacts, who may share with
    the whole organisation, corporate templates for exports, and any door that reaches outside the
    organisation. The seams (S95-17): the gesture check `artifact.share`, asked of every share and of the
    audience a saved workflow names, which can only refuse more than the core; a template provider, whose
    file dresses an export and costs only the design when it fails; a retention provider, which says a number
    of days (30 at least) and erases nothing itself. A refusal does not reach back: what was shared before
    the check stays shared.
    Amended (S95-22): the template provider is also asked for `xlsx`, and the core announces the formats it
    may be asked for in `extensions.EXPORT_TEMPLATE_FORMATS` (`docx`, `pptx`, `xlsx`), so that an extension
    detects it without a version. A workbook template is a `.xlsx` saved by Excel; it is refused, beside what
    is refused of the others (10 MiB, the same check in a child process), for a macro (`vbaProject.bin`, a
    macro-enabled content type), an embedded object, another workbook it links to (`externalLinks/`) or a
    picture its header names outside the file. Its theme, fonts, named styles and cell styles are kept, its
    sheets are not: the export's sheets replace them. Its first worksheet lends the style (font, fill,
    border, alignment) of cell A1, or of row 1 styled whole, to every table's header row, and that of A2 to
    every body cell (without one: the header's style without its fill; without either, a bold header and the
    plain body); and its page setup, margins, print options, orientation and header and footer, with the
    pictures the header shows, to every sheet. The columns keep the export's widths, and the accent is not
    applied. Without a template the workbook is the plain one, unchanged.

## Not decided here

Each of these needs its own record before any code:

- **Running a page.** HTML with scripts, Mermaid and charts need a frame that cannot reach the network, a
  short-lived address for one revision, libraries served by the platform, and a separate origin for the
  content. Story S95-10 writes that record after a security review. Until then nothing changes: an `html`
  artifact is downloaded, never rendered.
- **A link that works without a session.** Refused until the separate origin exists, and then an enterprise
  setting, off by default.
- **Editing by hand, comments, several authors.** The `viewer` role is the only one.
- **Sharing a discussion.** ADR 0230 §7 stands: this record shares an output, never the discussion that wrote
  it.
- **Other assistants.** An installed assistant that writes artifacts needs a declaration in its manifest (a
  contract change).
- **Writing back** to a document connector (SharePoint, Confluence, a drive).

## Arbitrations

Decided by the product owner on 2026-12-13, on the author's recommendations:

1. Pull request #3096 is reworked before it is merged, rather than merged and migrated.
2. A kept or shared artifact outlives its discussion; one that is neither follows the discussion's retention.
3. Sharing with members, groups, projects and the organisation is in the core; point 15 lists what is not.
4. No public link in this record.
5. The word stays *artifact*, extended, rather than a second concept.

## Consequences

- **Pull request #3096 changes before it merges.** Its renderer, its child process, its rules on what is
  never fetched, its panel and its shared viewer stay. Its storage (§4) and its versions by file name (§5)
  are replaced by points 2 to 6. Nothing was released, so no data moves.
- One migration adds the two tables, `artifacts.head_id`, the nullable work item with its check, and the
  policies; it is replayed down and up on PostgreSQL.
- PostgreSQL holds no rendered file. The object store now holds what people decided to keep: the chart's
  `backup.objectStore` is off by default ("backed up by whoever runs it"), and the upgrade notes say that a
  deployment which lets people keep artifacts turns it on, or backs the bucket up itself, and sizes it.
- The command line, the mobile screens and the embedded component show an artifact's name and a link until
  they read `messages[].artifacts`.
- Two more tool definitions in every Ask turn; their measured cost is in the story's row.
- This record proves nothing by itself. Each story of stream S95 says what it proves and what it does not.

## Alternatives discarded

- **Keeping Ask's files as discussion files** (pull request #3096 as written). A table built for sources to
  read, bent by six exclusions; a second digest, a second versioning and a second authorisation beside ADR
  0049's; and a file that dies with its discussion cannot be shared.
- **A work item per discussion in the personal space**, as the research report has one. A report comes out of
  a run, which has a workflow and a state; a discussion has neither, and an invented work item would appear in
  every count, board and purge that reads work items.
- **A second concept with its own table.** Two vocabularies of types, two viewers, two erasures, and a ticket's
  output that could never be shared like a discussion's.
- **The rendered file as the artifact.** See the Context: the source is lost, and a change of format is a new
  generation by the model.
- **A live application served from a sandbox** (Onyx Craft 5.2). Its availability is its author's sandbox, it
  has no versions, and it runs generated script on the product's origin. Its authors are removing it.
- **A public link from the first version** (Claude). Without a separate origin and an administrator's setting
  it would be the platform's first unauthenticated read of content.
- **An interpreter inside the discussion's loop.** A second place where code runs, beside the runs that already
  have a sandbox, an egress proxy and a cost cap.
- **Readers always see the latest version.** The owner keeps working with Ask after sharing; a half-written
  version would reach every reader as it is written.
- **A grant on a revision.** A reader's address would change at every version, and a grant per version is a
  list nobody reads.
