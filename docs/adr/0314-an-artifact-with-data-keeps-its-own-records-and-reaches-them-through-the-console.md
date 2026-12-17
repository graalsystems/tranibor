# 0314 — An artifact with data keeps its own records, and reaches them through the console

- **Status**: accepted, 2026-12-17 (the product owner's decision of 2026-12-17, with two changes: no live changes
  in the first delivery, and the setting turned on in production only after the hostile-page suite; story S97-09,
  asked for by
  [ADR 0309](0309-an-artifact-is-made-at-four-levels-dressed-by-the-design-system-and-checked-before-it-is-delivered.md)
  §7: "its own record before any code")
- **Concerns**: a page that declares records, a new table of records, the `editor` role of an artifact's grants, a
  relay in the console between a page and the API, the routes of an artifact's records, a kit library the page
  loads, a house-assistant tool that writes records, a console export of records, a new organisation setting
  `artifacts.records`; amends [ADR 0301](0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md)
  §9 (the console listens to one channel of one page) and
  [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md) §7
  (a second role, `editor`); builds on [ADR 0010](0010-gates-are-mechanisms.md) (a guarantee is a mechanism),
  [ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md) (a revision's bytes and digest),
  [ADR 0293](0293-ask-writes-files-the-core-renders-from-markdown.md) (exports are values) and
  [ADR 0238](0238-the-house-assistant-reads-what-its-person-may-read-and-the-web-when-allowed.md) §5 (the taint of
  a discussion)

## Context

ADR 0309 §1 names four levels of artifact; the third, an artifact with data, is the one people build today with a
general assistant and cannot build in Tranibor. Its corpus (S97-02) holds two such deliverables, read on
2026-12-17, and measured the gap the same day: asked for a board where steps are ticked (C05), for a tool to enter
hours (C15) or for assumptions some may edit and others only read (C06), Ask writes a page that keeps nothing, or
nothing at all, and offers nothing in its place (C06 scored 0.47, C15 0.65, against 0.85 for the rest).

What those deliverables do, in the general assistant that hosts them:

- records in **collections**, each **shared** by every reader or **private** to each reader;
- a reader who **may write** and one who **may only read**, the page told which, and a write refused by the host
  when the page tries anyway;
- a change **seen live** by the other readers;
- the **model** writing records from a discussion ("load the tickets");
- a **file** the reader picks, read in the page and turned into records;
- an **export** the reader downloads.

Under ADR 0301 a page can do none of it: no storage, no network, no download, and the console listens to nothing
the page says (§9). That last point is the wall this record opens, by one door, and only for this.

The risk that shapes it is ADR 0301's finding 5, still open: a page can send what it holds out through a WebRTC data
channel with no signalling, which `webrtc 'block'` names and no engine enforces yet. A page of today holds what its
author wrote; a page with data holds what its readers wrote, which may be salaries, margins or a customer's
figures. The page's code is written by a model; a discussion that read untrusted text could have planted a leak in
it. ADR 0301 §2 already keeps a page written after a restricted read from running; it is not enough when the data
arrives after the code.

## Decision

1. **A page declares its records.** A page artifact may carry a manifest of collections beside its HTML (in the
   revision, so that its digest covers it, ADR 0049 §5): for each collection a name, a scope (`shared` or
   `private`), and a schema in a closed subset of JSON Schema (an object of at most 50 properties of type string,
   number, integer, boolean, date or a closed enum, with `required`, `maxLength`, `minimum`, `maximum`). Nothing
   else is a record: no file, no nested object, no free JSON. A revision that changes the manifest is a new
   revision as any other; records that no longer match their collection's schema are kept and shown to the owner
   as not matching, never dropped.
   As built (S97-09a): the manifest travels **in the page's HTML**, as the JSON content of one
   `<script type="application/tranibor-records+json">` element. A browser runs no script of a type it does not
   know, so the element is inert data the page itself can read; the revision's bytes stay the HTML as written,
   so the digest every read recomputes covers the manifest with no rule of its own, a copy of the revision (ADR
   0295 §14) carries it, and changing it is editing the page. A separate field of the revision was discarded:
   it would sit outside the bytes the digest is computed over (ADR 0049 §5), or change what a digest is, and
   every door that writes or copies a revision would carry it beside the bytes. The contract is
   `packages/contracts/schemas/artifact-records.schema.json` (`{"collections": [{"name", "scope", "schema"}]}`);
   a collection's name is what its routes name (lower-case letters, digits, `-` and `_`), a date is
   `{"type": "string", "format": "date"}` and a closed enum `{"enum": [...]}` of strings (100 values at most),
   and `additionalProperties`, when written, is `false`: a record is always closed. The platform reads it with
   `tranibor_core.artifact_records` (`manifest_in_page`, `read_manifest`), which also checks what the schema
   cannot say (`required` names declared properties, `minimum` is not above `maximum`, no collection is named
   twice). Every person's revision of type `html` is read for one when it is written
   (`person_artifacts.write_revision`, so a discussion's write and a ticket's copy alike): a page that holds two
   such elements, one never closed, one that is not JSON, or one outside the subset is refused (`records`),
   with a sentence that names the collection and the property ("the records manifest, collection "steps",
   property \`due\`: the only \`format\` is "date", ..."), and never becomes a version. A page without the
   element declares no records.
2. **Records are the artifact's, not the revision's.** A new table `artifact_records` (`head_id`, `collection`,
   `scope`, `owner_user_id` for a private record, `record_id`, `data`, `version`, `updated_by`, `updated_at`) holds
   them under the head's row-level security. They are not part of a revision's bytes or digest: a new revision of
   the page runs on the same records. Limits: 5,000 records a collection, 16 KiB a record, 20 collections a page;
   past them a write is refused with a sentence that says which.
3. **Two roles.** ADR 0295 §7's grants gain the role `editor`. A **viewer** reads the shared records and reads and
   writes **its own** private ones (a reader's scratch harms nobody); an **editor** also writes the shared ones; the
   owner is an editor. The page is told which (`can('write')`), and the API refuses a write the role does not allow
   whatever the page does.

   As built (S97-09c): `artifact_grants.role` takes `editor` beside `viewer` (`ArtifactGrant.role`,
   `ArtifactGrantCreate.role` in the contract). `artifact_access.edits(principal, head, shared)` is the owner, or
   a reader `readable` lets read whom a grant of role `editor` names, in person, through a group, a project or
   the organisation; the door hands it over as `Opened.editor`, and `artifact_records.rights_of` reads it. A
   share without a role makes a viewer and leaves the role of a grant that exists as it is; a share with the
   other role changes it, audited as `artifact.share` with `role` and `role_was`. On PostgreSQL the table's
   policy refuses a shared write to a session no `editor` grant names (S97-09b). A record listing answers the
   caller's `role` (`owner`, `editor` or `viewer`) and `writes_shared`, which the relay of (d) will hand to the
   page as `can('write')`.
4. **One channel, opened by the console, for the page it framed** (amends ADR 0301 §9). The page loads the kit's
   `records` library from `/libs/` (versioned as the kit is, ADR 0309 §4) and asks for a channel. The console answers
   a request only when its source is the page of the frame it made (`event.source` is that frame's window, reached
   through the shell), and only once per frame: it transfers one end of a `MessageChannel` and then reads nothing
   else the page posts. A page that navigates loses the port; a new frame is a new channel. Over the port, five
   messages and no other: `list`, `get`, `put`, `delete`, each on a collection of the manifest; the
   console checks the shape, relays it to the API **as the reader** with the reader's session, and answers on the
   port. The page still reaches no network, no API route and no connector: the console is the only party that
   talks to the API, and only these routes.

   As built (S97-09d): **four** messages, as the owner accepted it (`subscribe` is not one: see "Not decided
   here"). The page's side is `/libs/records-1.0.0.js` (sha256 `ea460a31ff8f774b…`, pinned in
   `test_content_host.py`'s `SERVED_RECORDS`), the platform's own source `apps/web/scripts/page-libs/records.js`
   bundled by `pnpm page:kit` as the kit is, with the same drift test; it sets a frozen `Records`: `ready` (a
   promise of the console's answer), `list(collection, {cursor, limit})`, `get`, `put(collection, id, data,
   version)` (no version creates), `delete(collection, id, version)`, `can('write'[, collection])`,
   `collections()`, and every refusal is a `RecordsError` whose `code` is the API's or the relay's. Where no
   channel is given it says so in a sentence ("Records are not available here: ..."), on `ready`, on each call
   (`unavailable`) and once in the console of the browser; a page that no console answers within four seconds is
   told the same. The console's side is `apps/web/src/lib/records-relay.ts`, used by the one frame
   (`page-frame.tsx`): the request is `{tranibor: "records", ask: "channel"}` posted to `window.top`; the console
   answers when `event.source` is `frame.contentWindow[0]` (the shell holds one frame) and that window was never
   answered (a `WeakSet` of windows, so a re-render offers nothing more), then removes its listener. The answer
   names the reader's `role`, `writes_shared` and the collections, and goes to that window with `"*"`, since an
   opaque origin cannot be named. What the console relays it learns from the API when it asks for the page's
   address: `ArtifactPageAddress.records` (`state` `open` or `none`, the collections the revision in the frame
   declares, `role`, `writes_shared`), absent for a work item's output, which never reaches records. On the port,
   each message is checked before the API is asked: a plain object of JSON values, one of the four kinds with the
   keys of its kind, a declared collection, a record id the API accepts, no transferred port, at most 20 KiB as
   JSON; a refusal is answered on the port (`undeclared_collection`, `unknown_kind`, `too_large`, `malformed`,
   `ports`), and ten close the channel. A message waits 25 ms before it is relayed and one is relayed at a time;
   more than eight waiting, or 120 in a minute, close the channel and drop what waited, so a burst reaches
   nothing, and the console says so above the frame. Stopping the page, or a new run, closes the console's end.
   The library is served and not yet named in `write_artifact`'s description: the model is taught the manifest
   with the corpus's cases (h).
5. **The routes.** `GET`, `PUT` and `DELETE` on `/artifacts/{head}/records/{collection}[/{record}]`, behind the reader's rights on the head (ADR 0295 §8) and point 3, validated against the
   revision's manifest, with a version on each record so that two writers do not overwrite each other silently (a
   stale write is refused and the page told). Writes are rate-limited per reader and artifact (60 a minute) and
   audited (`artifact.record.write`, `artifact.record.delete`: who, which head, collection and record, never the
   data). There is no stream of changes: a reader sees another's change when the page lists again or is opened
   again, and a stale write tells the page to list again (see "Not decided here").

   As built (S97-09b): the table also carries `org_id`, under the organisation's isolation, and `updated_by` is a
   user id with no foreign key, so that `former-reader:<random>` can replace it. A shared record is unique by
   head, collection and id, a private one by head, collection, reader and id. On PostgreSQL, restrictive
   policies per command keep a record to whoever selects its head, and among them a private record to its
   reader alone (the owner included); a shared record is written only by the head's owner or a session an
   `editor` grant names, a private one only by its reader. The routes are `listArtifactRecords` (paginated, oldest
   first), `getArtifactRecord`, `putArtifactRecord` (`{"data", "version"}`: no version creates the record and
   answers 201, a version must be the current one) and `deleteArtifactRecord` (`?version=`, required). Each
   record answers `matches`: whether it still fits its collection's schema. The manifest a request is checked
   against is the caller's revision's: the published one for a reader, the latest for the owner. A collection
   the manifest no longer declares is answered to the owner alone, who may delete from it and nobody writes to
   it; to anybody else it is 404 `unknown_collection`. The refusals are an `ArtifactRecordRefused` problem whose
   `code` says which: `read_only` (403), `record_invalid` (422, the sentence of
   `tranibor_core.artifact_records.record_problem`), `record_too_large` (413, counted as canonical JSON),
   `too_many_records` (409; a private collection counts each reader's own), `too_many_writes` (429, with
   `retry_after`), `stale_version` (409, with `current_version`), `record_id`, `manifest_unreadable`. A write
   holds its collection for the count (a transaction lock on PostgreSQL). The rate limit is in memory, per
   replica, as the platform's others are. The functions the relay, the assistant's tool and the setting build
   on are `services/artifact_records.py`'s `list_records`, `get_record`, `put_record`, `delete_record`,
   `rights_of` and `manifest_of`; `forget_member` is what a membership that ends calls
   (`artifact_grants.forget_member`).
6. **It runs only where the organisation turned it on, and never after a restricted read.** A new organisation
   setting `artifacts.records`, `off` by default, says whether a page may open a channel at all; its description
   says plainly what finding 5 leaves open. It is turned on for an organisation that serves people's work only once
   (d)'s hostile-page suite below is green in the three engines; until then, only on a development organisation. With
   it off, a page with a manifest runs as a page of today and the
   library says that records are not available here. A revision written after a restricted or file read (ADR 0301
   §2) never runs, as today; and a page with records runs only once its **owner** has opened that revision once,
   so that no new code reaches existing records without the person who owns them seeing it first.

   As built (S97-09e): the setting is the key `artifacts.records` of `Organization.settings`, `on` or `off`,
   absent meaning `off` and any value but `on` read as `off`; `tranibor_core.artifact_records_setting.records_enabled_of`
   is its one reader. `PATCH /orgs/{org}` (`artifacts_records`, its administrator only, audited in `org.update`)
   writes it, `GET /orgs` shows it, and the card "Records of pages" on `/admin/artifacts` says what finding 5
   leaves open. The page's address answers `records.state`: `none` (no manifest), `off`, `owner_not_opened` or
   `open`, and the console hands over a port only for `open`; the library then says why records are not available
   here. The owner's opening is a row of `artifact_page_openings` (migration `20261217_2000`: one per revision,
   unique, under the organisation's isolation; inserted only by the head's owner, selected by whoever reads the
   head, never changed or removed but by the platform), written when the owner is given the address of a revision
   that declares records, whatever the setting; a reader's address of that revision is `owner_not_opened` until
   the row exists, so each new published version waits for its owner again. A revision that does not run
   (restricted, tainted, a file read) is refused before any of this: no address, no `records`, no opening.
7. **The model writes records as the person.** The house assistant gains `write_records`: a collection of one of the
   person's artifacts and records to add or change, validated as point 5 validates, with the person's role, offered
   only where `artifacts.records` is on; it is how "load the tickets" works. It cannot read records it was not
   given: a record enters a discussion only when the person asks for it, as a tool result, and taints it as a
   file read does (ADR 0238 §5).

   As built (S97-09f): `write_records` sits beside `write_artifact` and `edit_artifact` in
   `services/conversation_documents.py` (`TOOLS`, `TOOL_NAMES`), offered, dispatched and booked as they are. It
   takes `artifact` (the name of one of the discussion's artifacts, or the id of any artifact the person reads,
   which the door decides), `collection`, `records` (at most 50 a call, under the 60 writes a minute of §5, each an
   `id` and its `data`) and `read`. It writes through `artifact_records.put_record` as the person (`person_of`),
   so every check of the routes holds: the door, the role (a viewer's shared write is `read_only`), the schema,
   the version, the limits, the audit. A record whose id exists is changed, not replaced: the properties given
   replace those of its current version, `null` removes one, and it is written at that version, so the model
   never reads a record to change it and a writer in between makes the write stale, not lost. One call writes all
   its records or none (a savepoint), and a refusal names the record and the sentence. Its answer holds ids and
   counts only, never a record it was not given. `read: true` answers the collection (100 records and 20,000
   characters at most), introduced as data typed by readers, and taints the discussion with the reason of a file
   of the person's (`conversation_web.FILE_REASON`): the web is withdrawn and a page written afterwards does not
   run. That the person asked to see them is the description's instruction to the model, not a mechanism: the
   taint is what bounds a read nobody asked for. After a restricted read (ADR 0114) it writes no shared record,
   which every reader of the artifact reads; private ones it still writes. It is offered, and answered, only where
   `conversation_documents.records_enabled(organisation)` says yes, which answers no until (e) makes it read
   `artifacts.records`. Its description teaches the manifest (the script element, the two scopes, the kinds of a
   property): it is offered only where records work, so a page written where they do not never declares any.
   That description is 262 of the 820 tokens the document tools may take (560 before it). A conversation suite
   names it (`conversation_evals.ARTIFACT_TOOLS`, the tool pattern of `conversation-evals.schema.json`), and a
   case that does not script it is played against the manifest of the page the case wrote.

   As built (S97-09 join, the pull request that joins (d) and (e) with (f), (g) and (h)): the setting decides in
   three places, all through `records_enabled_of`. `conversation_documents.records_enabled` reads it, so
   `write_records` is offered and answered where the organisation turned records on and nowhere else. The records
   themselves refuse a write where it is off: `artifact_records.put_record` and `delete_record`, after the door and
   the collection, answer 403 `records_off` ("this organisation has not turned an artifact's records on, so they
   are read and exported but not written: ..."), whoever asks, the console's relay, a person's own client or
   `write_records`; until then (e) closed the page's channel and nothing else, so a person's own client still
   wrote. Listing a collection, reading a record and the export (`exportArtifactRecords`) do not ask: an owner who
   turns records off still reads what was kept and takes it away. The erasures (`forget_member`, `forget_reader`,
   a head's) do not go through `delete_record` and do not ask either. `write_artifact` has two definitions:
   where records are off it says nothing of them, and where they are on it also names `/libs/records-1.0.0.js`
   and its calls (`await Records.ready`, `available()`, `can('write', c)`, `list`, `get`, `put`, `delete`) and the
   manifest's element with its closed subset in one sentence; `write_records` now only points to it. There is no
   guide the model reads as a resource (ADR 0309 §4's kit guide is not built), so the sentence is in the
   description: the definitions measure 958 tokens where records are on (ceiling 960, from 870 for the join of
   S97-03's 607 and (f)'s 262, itself from 820 and 610 on the two stacks) and 607 where they are off (under
   S97-03's 610). A case of a suite states no organisation, so the players play every case as an organisation
   with records on (`conversation_player.suite_tools`, `conversation_documents.TOOLS`): C05, C06 and C15 get the
   library and the manifest as the chat would give them there; a case of an organisation with records off would
   need a field the suite's contract does not have.
8. **Files in, exports out.** A page may read a file the reader picks (an `<input type="file">` read in the page; the
   browser test proves it in each engine before the story ships), and only to turn it into records through the
   channel: nothing else leaves. A page cannot download (ADR 0301 §5); the console offers the export instead, from the
   records and not from the page: a collection as CSV or xlsx, values only (ADR 0293).

   As built (S97-09g): `exportArtifactRecords`, `GET /artifacts/{id}/record-exports/{collection}?format=csv|xlsx`
   (a segment of its own, so that no record id can be read as it), served by `services/artifact_record_exports.py`
   from `artifact_records.every_record`: the door and the records of a listing, all of them, oldest first, the
   shared ones and the caller's own private ones. The columns are `record id` (a name no property can take), the
   properties the collection declares in its order, then any other a record still holds. Values only, as
   `documents/xlsx.py` writes them: in the workbook (one sheet named after the collection) a text is a text cell
   and one that starts with `=`, `+`, `-` or `@` carries the quote prefix, a number is a number, a boolean a
   boolean, a date a date; a CSV (RFC 4180, UTF-8 with a byte order mark) writes a text a spreadsheet would read as
   a formula (`=`, `+`, `-`, `@`, a tab or a carriage return first) after a `'`, and numbers as they are. Always an
   attachment, named after the artifact and the collection. The console's client is
   `artifactRecordsApi.exportUrl` and `exportFile` (`lib/artifact-records.ts`); no screen of the console shows an
   artifact's records yet (the page does, through (d)'s relay), so no button calls it in this pull request.
9. **Personal data.** Records are personal data the moment a reader types a name. A private record is erased with its
   reader's membership; `updated_by` of a shared record is pseudonymised then; an artifact's records go with its head
   (ADR 0295's erasure); and the export carries no reader's identity unless the collection holds it as data.

   As built (S97-09g): the erasure by user (`person_artifacts.erase_of_person`) does on the artifacts of the
   installation it is asked of what the end of a membership does in the organisation
   (`artifact_records.forget_reader`, beside `forget_member`): the person's private records on other people's
   artifacts go, and the shared records they wrote last there name `former-reader:<random>`; the receipt counts
   both (`artifact_records`, `artifact_records_pseudonymised`). A head no discussion of the installation wrote is
   not reached, as its grants are not (ADR 0295 §12). The export names nobody: who wrote a record, whose private
   record it is, when and at which version are not columns.

## Consequences

- C05, C06 and C15 of the corpus get a level that answers them, and the corpus measures it: a case asserts that the
  page declares its collections and that Ask says where the records live.

  As built (S97-09h): in `plugins/ask/evals/artifact-corpus.yaml`, C05, C06 and C15 assert a page whose content
  holds the manifest's script element (`type="application/tranibor-records+json"`), and their rubric that Ask says
  where the records live (with the artifact, not in the page nor in the browser). C06 asserts the scope the request
  asks for: the assumptions every reader reads and the finance team changes are a `shared` collection, never a
  `private` one, and the answer says that the person sets who changes them by sharing the artifact (editors and
  viewers) without claiming to have done it. A played case offers `write_records` with its chat definition whatever
  the organisation's setting, so the corpus measures the level before an organisation turns it on; a right run's
  manifest is read by `manifest_in_page` and its records are accepted by the same checks as the platform's
  (`tests/plugins/test_ask_artifact_corpus.py`).
- The console carries a relay it did not have: a small one, of five message kinds, tested against a hostile page
  in the three engines as ADR 0301's walls are (S95-15's suite gains a page that floods, forges a source, navigates
  away, posts after its port, and asks for a collection it did not declare).
- Finding 5 is not closed; it is bounded by a setting an administrator turns on knowingly, by the taint rule, and by
  the owner's first opening of each revision. The day the engines enforce `webrtc 'block'`, the setting's warning
  goes and the rule stays.
- An editor can be given without sharing anything else: the grant's role is the only change.

## The work (S97-09, after this record is accepted)

Each its own pull request, with a test that fails without it: (a) the manifest in a revision and its validation;
(b) `artifact_records`, its policy and the routes; (c) the `editor` role in the grants and the
console's share dialog; (d) the kit's `records` library and the console's relay, with the hostile-page tests in
three engines; (e) `artifacts.records` and the owner's first opening; (f) `write_records`; (g) the export; (h) the
corpus cases.

## Not decided here

Changes seen live by the other readers (a fifth message, `subscribe`, and a stream of a collection's changes to the
console of every reader who has the page open): left out of the first delivery by the owner's decision, since a
checklist or a table of hours reads well enough on the next listing; added when a case of the corpus needs it, under
the same port and the same checks.
A page that reads a connector as its reader; records shared across artifacts or joined between collections; a page
that works offline; records holding files. Each needs its own record.

## Alternatives discarded

- **Storage in the page** (`localStorage`, `indexedDB`): an opaque origin has none, and giving it `allow-same-origin`
  would give a model-written script the content host's origin (ADR 0301 §5).
- **A token in the page and `connect-src` to the API**: the page would hold a bearer it can leak by finding 5, and
  every API route would face model-written code. The console's relay holds no token the page can read.
- **Records in the revision**: every tick would be a new revision of the page, its digest would change with each
  write, and two readers would conflict on bytes instead of records.
- **An application for every such need**: ADR 0309 §8 keeps applications for several related tables, writes to
  another system or readers outside the organisation; a checklist or a table of hours is not that.
