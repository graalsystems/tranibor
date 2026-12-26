# 0032 — Administration sections are declared by manifest; the console renders them, no plugin code runs in it

- **Status**: accepted, 2026-10-05
- **Concerns**: `extensions.py` (a new seam), `GET /api/v1/ui/admin-sections`, the contract
  `ui-manifest.schema.json`, the console's `/admin`, the enterprise edition; follows
  [ADR 0024](0024-two-editions.md) and [ADR 0029](0029-a-platform-for-governed-agents.md);
  the `ui` seam of the specification (R-SOC-UI-01, SOC-131)

## Context

The product review of 2026-10-05 found `/admin` nearly empty: six cards, and nothing of the
enterprise edition. The enterprise layer has ten features — organisations and their lifecycle,
SAML, SCIM, session revocation, fresh authentication, platform administrators — served by its own
routes since the `declarer_un_routeur` seam, and **no screen at all**. An administrator reaches
them with `curl` or not at all.

Three ways to give them screens:

1. **The enterprise layer ships its own front-end bundle**, loaded by the console (module
   federation, remote script). Every enterprise release then has to match the console's React,
   design system and Content-Security-Policy; and the console executes code it did not build —
   a supply-chain entry point into the page that holds the session and the decisions.
2. **The core console grows enterprise pages behind flags.** The core then knows the enterprise
   features one by one — exactly what ADR 0024 refuses: the community edition must not carry
   the other's shape.
3. **The enterprise layer declares its sections as data**, and the console renders them with
   generic blocks it already owns.

## Decision

1. **A seam, `declarer_une_section_d_administration(manifeste)`**, called by a plugin from its
   `brancher()`. A manifest is **data**: an id, a title, a scope (`platform` or `organisation`),
   the permission it requires, and ordered **blocks**:
   - `form` — a JSON Schema, the path that reads the values and the path that writes them;
   - `table` — the path that lists rows, the columns, and the actions on a row;
   - `action` — a path to call, a label, a confirmation text, `danger`, and `reauth` when the
     gesture requires a fresh authentication (ADR 0030: a decision is never taken on an old
     session);
   - `secret_once` — an action whose answer holds a secret the console shows once and never
     stores (an SCIM token, a client secret).
2. **The core checks a manifest when the platform starts**, against
   `ui-manifest.schema.json`, and checks that every path it names is served by a declared route —
   the core's or the plugin's — with that method. An invalid manifest **stops the start**, like
   two routes on the same path: a section that points nowhere is a broken screen discovered by an
   administrator, at the worst moment.
3. **`GET /api/v1/ui/admin-sections`** returns the sections the caller may see: the permission
   and the scope are filtered on the server, as for any route; the console never hides what the
   API would serve.
4. **The console renders the blocks** under `/admin/x/{section}`, with one shared `SchemaForm`
   (built in the console, not `@rjsf`: bundle budget) that the connector forms reuse later
   (ADR 0034). No plugin code is loaded: the CSP stays `script-src 'self'`.
5. **The community edition says what it lacks, honestly.** Without the enterprise layer, `/admin`
   lists what it would add — organisations, SAML, SCIM, sessions — as text, not as disabled
   fake screens.

## Consequences

- The enterprise layer ships **no front-end**. Its screens follow the design system, the
  accessibility tests and the CSP of the console by construction.
- A need the blocks cannot express — a graph, a live log — is a **new block in the core**, decided
  here, not a script in a plugin. That is deliberate friction.
- The core gains a contract (`ui-manifest.schema.json`) that a plugin's author reads; it is
  versioned like the others (ADR 0001).
- Navigation by product manifests (R-SOC-UI-01) is not decided here; the same format is meant to
  grow into it, project tabs included.

## Addendum (2026-10-21): a block may carry its own permission (S42-02)

A section has one permission and one scope, so a screen mixing an organisation-level form and an
instance-level one (platform administrators only) had to be two sections with the same title. Decision:
every block kind gains an optional `permission`, same vocabulary as the section's
(`ui-manifest.schema.json`, `$defs/block_permission`).

- The section's permission and scope still apply first. `GET /api/v1/ui/admin-sections` then drops the
  blocks the caller lacks (`platform:admin` is checked on the instance, any other permission in the
  organisations in scope) and lists the section only if at least one block remains.
- Start-up refuses an unknown block permission, like a section's.
- Nested `row_actions` are not filtered: they belong to their table.
- `choregos_api.extensions.SECTION_FEATURES` (`frozenset({"block_permission", "asset_upload", "section_icon"})`) lets a plugin detect
  the feature without parsing versions. Hiding is a courtesy: the routes a block calls still enforce
  their own permission.
- Not decided here: resetting a form to inherited values; plugins use `action` (DELETE) and `table`
  blocks.

## Addendum (S42-13): a form property may be an uploaded file

An organisation could not change its logo because the console asked for a reference string and no
organisation route accepted a file. A string property of a form's schema may now carry
`format: "asset"` with `x-upload` (a POST path, `{org}` filled in; required with the format),
`x-accept` (media types) and `x-max-bytes` (`ui-manifest.schema.json`).

- The console shows the current file (a thumbnail when the value is a same-origin `/api/v1/…` path,
  text otherwise, never loaded), a file input, and "Remove". It checks type and size as a courtesy,
  then POSTs the RAW file to `x-upload` with the file's own `Content-Type`. The route answers
  `{"ref": "<string>"}`; the ref becomes the field's value and the form's own write saves it.
  "Remove" writes `null`.
- `chemins_d_une_section` includes each `x-upload` as a `POST` path, so start-up stops when no route
  serves it. The route stays the judge of type, size, content and quota; the console's checks are a
  courtesy. `SECTION_FEATURES` gains `"asset_upload"`: a plugin offers `format: "asset"` only when it
  is present, and keeps a plain string otherwise.
- Not decided here: where an edition stores the files and how it vets them (SVG in particular).

## Addendum (S42-15): a section names its navigation icon

The console drew every plugin section with the same settings icon, so the enterprise edition's six
entries (Organisations, Platform administrators, Limits, Identity, Instance sign-in, Appearance)
looked alike. A section may now carry an optional `icon` (`ui-manifest.schema.json`).

- The value is a name from a closed vocabulary (`building`, `shield`, `gauge`, `fingerprint`,
  `log-in`, `palette`, `users`, `key`, `lock`, `plug`, `globe`, `server`, `database`, `wallet`,
  `scroll`, `bell`, `settings`). The console maps each name to one of its own icons: a plugin never
  ships an image or a URL, in keeping with this ADR (no plugin asset or code in the console).
- A name outside the vocabulary stops start-up, like any invalid manifest. An absent `icon`, or a
  name an older console does not know, is drawn as the settings icon.
- A new icon is a new name in the schema and the console's map, decided here; a test keeps the two
  equal. `SECTION_FEATURES` gains `"section_icon"`: a plugin declares `icon` only when it is present,
  since an older core refuses the property.

## Addendum (OR-1204A): a table block is the console's list

The product owner's review of 2026-12-04 (rule A, [ADR 0265](0265-a-list-page-is-a-table-with-search-pages-bulk-gestures-and-a-create-page.md))
asks every list for a search box, pages, sortable columns, bulk gestures at the top, a Create button
opening a page of its own, and rows opening their item. A plugin's `table` block is drawn that way.

- Every `table` block renders through `DataTable`: search over every declared column, 25 rows a page,
  every column sortable, the `row_actions` in a last cell. A row opens
  `/admin/x/{section}/{block}/rows/{key}`, which shows every field the list returned for it (the
  declared columns first) and its row actions; the row is read from the list, since a plugin serves no
  route for one row. No manifest change is needed for this part.
- `create` (optional, an `action` without a row key) is the table's creation gesture: a Create button
  above the table opens `/admin/x/{section}/{block}/new`, which asks the action's parameters and goes
  back to the list once done. A `reauth` creation comes back from the identity provider to that page,
  filled in, and waits for a new confirmation, as any action does (S42-04b).
- `bulk_actions` (optional, `action`s) are shown above the table once rows are ticked. The console calls
  the action once per ticked row, `{…}` filled by its key; the confirmation and the parameters are asked
  once for the whole selection; the refusals are listed, the other rows done. A bulk action never
  carries `reauth` (the schema refuses `true`): one fresh sign-in would stand for a gesture on every row.
- Their paths are checked at start-up like the others. `SECTION_FEATURES` gains `"table_list"`: a
  plugin declares `create` and `bulk_actions` only when it is present, since an older core refuses the
  properties, and keeps its sibling `action` block otherwise.

## Addendum (OR-1209-identity): the Identity page summarises its form blocks

The owner's review of 2026-12-09 found `/admin/identity` cluttered: every form block of an identity
section was an always-open, full-width form with its own Save, two large ones (SAML and OIDC, which
exclude each other) shown even when neither was set up, and the token-creation block sat apart from
the table it feeds. This is a rule for how the console draws a plugin-declared section on that page; the
manifest, the contract and `/admin/x/<section>` are unchanged.

- On `/admin/identity` a `form` block is a read-only summary card: a status (*Configured* when its
  required fields are filled, or, with none required, when any field has a value; else *Not set up*) and its
  values read by the schema (a `password` format is "write-only", a `multiline` value its first line and
  length, an object with `additionalProperties` one row per entry, a URL copyable). **Edit** opens the same
  `SchemaForm` in a drawer, with the same write (only the schema's fields, the block's `write_method`).
- A `secret_once` block whose `path` is the `list` of a `table` block of the same section is drawn with
  that table (a button in its toolbar, a panel above it): a token is listed where it is minted. Any other
  block kind is drawn as on `/admin/x`.
- A table's row pages keep the block's index as declared, even when a block in front of it (one that only
  repeats the core's sign-in card) is not drawn.
- Not decided here: showing what a form's read returns beyond its schema (an ACS URL, a redirect URI) needs
  a field in the manifest, a `contract-change` (decided below, #2955).

## Addendum (#2955, #2956): a form block shows read-only facts and names the forms it excludes

A form's `read` may return more than its schema writes: what the identity provider must be told (the SP
entity ID, the ACS URL, the redirect URI, a sign-in link) and the state of a write-only secret. The manifest
now says which of those keys to draw, in two optional fields of a `form` block:

- `facts`: a non-empty list of `{key, label, description?, format?}`, `format` one of `text` (default),
  `code`, `url` (both copyable) or `state` (a `set` / `missing` value as a badge). The console draws them
  under the block's description, from the form's own read, and on the Identity summary whatever the status:
  the values to register are needed before the form is set up.
- They are never written: the save already keeps only the schema's fields, and a test pins it. A key the read
  omits or leaves empty (`null`, `""`) is not drawn, so a fact the platform cannot produce yet is not a
  blank row. Start-up refuses a fact whose key is also a property of the form's schema.
- `excludes`: a non-empty list of unique titles of OTHER `form` blocks of the same section the block cannot
  be set up alongside (SAML and OIDC: one provider per organisation). While one of them is configured (the
  summary's own status rule), a form that is not set up says so, as a warning and as *Not available* in its
  badge and in the overview; its Set up button stays, because the write route is the judge (it answers 409).
  The console reads the sibling under the query key its own card uses, so no request is added. Start-up
  refuses a title that names no other form block, so a renamed title stops the start instead of leaving a
  dead hint. A title whose block the caller's permissions filtered out is ignored by the console.
- `SECTION_FEATURES` announces them as `form_facts` and `form_excludes`. An older core validates a manifest
  with `additionalProperties: false`, so an extension declares `facts` and `excludes` only after checking the
  announcement; without it, its description line ("not both") remains the hint.
- The motivating case is the enterprise edition's identity section, whose read keys are not the schema's
  (`sp_entity_id`, `acs_url`, `redirect_uri`, `lien_de_connexion`, `secret_client_etat`): the console shows
  each under its declared label, never the raw key. The core declares no section of its own; it only makes the
  edition able to declare these.

## Addendum (S95-18): a section completes a page of the core, and speaks the reader's language

The owner's review of 2026-12-16 found the artifact settings unclear. They were in two places: the core's two
cards at the foot of the administration's overview, and an extension's section named *Artifacts* that held
neither. That section was in English for a reader whose console is in French, and its file fields showed the
browser's own control, which reads as plain text. A section manifest gains two optional fields:

- `page` names the page of the core the section completes, from a closed list (`artifacts`). The console draws
  the section's blocks there, after the core's own cards, gives it no entry of its own in the navigation, and
  leads `/admin/x/{id}` to that page. The permissions do not move: a section the caller may not see is not
  served, so its blocks are not drawn. A new page is a new name in the schema, decided here.
- `texts` carries the section's words in the console's other languages (`fr`), each a map from the text as the
  manifest writes it to its translation. The console looks up what a person reads (titles, labels,
  descriptions, confirmations, help lines, in the blocks and in their JSON Schemas) and nothing a route reads
  (a key, a path, a constant, a default). A text without an entry is shown as written, so a forgotten one is
  in English and never blank. What the extension's routes answer, a refusal included, is not translated here.
- The core keeps its own artifact settings on `/admin/artifacts` with or without an extension.
- In every form drawn from a schema, a file field is a button of the console (*Choose a file*, *Replace the
  file*), a reference that is a digest is said as a file in place, and a required choice that is made offers no
  empty one.
- `SECTION_FEATURES` announces them as `section_page` and `section_texts`: an extension declares each only when
  it is present, since an older core refuses the property and stops.

## Addendum (S95-21): a file a form keeps says what it is, and is downloaded back

The product owner noted on 2026-12-20 that a file an organisation uploaded through a section's form field could
not be got back, and that nobody saw when it was uploaded nor by whom: the field said only that "a .docx file is
in place". A property of `format: "asset"` gains two optional keys, relative paths whose only placeholders are
`{org}` and `{ref}` (the field's value, URL-encoded); start-up refuses any other placeholder, and refuses either
path when no route serves it with `GET`, as it does for `x-upload`:

- `x-details` answers JSON `{"name": string|null, "bytes": integer, "media_type": string, "uploaded_at": ISO-8601
  string, "uploaded_by": string|null}`. The console writes under the field "Uploaded on <date> by <who> · <size>"
  in the reader's language (without "by" when `uploaded_by` is null), and the file's `name` instead of its kind
  when it is known. A read that fails, for any reason, shows nothing more: the field still uploads and removes.
- `x-download` answers the file's raw bytes, with `Content-Disposition: attachment; filename*=UTF-8''...`. The
  console offers **Download**, fetches the path through its own API client (the session's cookie, no new
  window), and saves the file under `name`, else under the field's key with the reference's extension.
- On upload, the console sends the chosen file's name in an `X-File-Name` header, UTF-8 percent-encoded, so that a
  route can keep it and give it back as `name`. A route that ignores it loses nothing. The API's CORS list allows
  the header.
- The core serves neither path for a file of its own; what a route says is the extension's to say.
- `SECTION_FEATURES` announces them as `asset_details`: an extension declares either key only when it is present,
  since an older core refuses the property and stops.

## Addendum (2026-12-25): a fact may stand out, and an address may be opened

A form's facts were all drawn alike: the only value that stood out was a `state` that is `set` or `missing`, so a
section could not show that something needs attention. An address was either copied by hand (`url`) or, in a
table, plain text.

- A fact may carry `tone`, one of `neutral`, `info`, `ok`, `warn`, `danger` (the words an artifact's levels
  already use). Its value is then a badge of that tone, whatever its `format`. The manifest is static: a fact
  that must stand out only sometimes is a key the read leaves empty the rest of the time, and an empty fact is
  not drawn. The label says what is wrong; the tone is never the only sign.
- A fact and a table's column may be of `format: "link"`: the value opens in a new tab, without the opener. Only
  an `http` or `https` address, or a path of this instance, becomes a link; any other value (a script, a
  protocol-relative address) stays text, since it comes from a route the core did not write. A fact keeps its
  copy button.
- `SECTION_FEATURES` announces them as `fact_tone` and `link_format`: an extension declares each only when it is
  present, since an older core refuses the property and stops.
