# Concepts

Seven ideas carry the whole platform. Everything else is plumbing.

## Project

A project is a unit of work with its own connectors, workflow, policy and budgets. It lives
in an organisation. Its configuration (`ProjectConfig`) names the repository, the model
profiles and the labels; its **connectors** say which outside systems it talks to.
Its **readiness** (`GET /projects/{id}/readiness`) lists, from stored state, what it still lacks to run and who can fix each item.

Connectors ship for: trackers (`github-issues`, `jira`, `gitlab-issues`, `internal`), source
control (`github`, `gitlab`, `azure-repos`), CI (`tekton`, `gitlab`, `azure-pipelines`), CD (`argocd`), execution (`agent_sandbox`, the deployment's default; `tekton`, `k8s_job`, `aca`,
`local_docker`, each chosen by name), model gateway (`litellm`, `direct`), memory (`ecphoria`, `lexical`) and
notification (`slack`). Each one has a `fake` twin used by the test suite.

A **catalogue** is what the platform *offers*; a **connector** is what an organisation has
*installed* (the console shows them under *Installed connectors*); a **connector type** is one entry of the connector catalogue, the kind of system a connector can be an instance of (a directory, a tracker, a CI). Each project uses only what is enabled for it (ADR 0074). The image ships a catalogue of well-known MCP servers (and one of skills): listing an
entry enables nothing, and installing one goes through the same governance as declaring it by hand
([ADR 0065](adr/0065-catalogues-of-mcp-servers-and-skills.md)).

`tracker: internal` means there is no outside tracker: Tranibor's own database holds the
tickets, assigns their keys and discovers them. Use it for work that exists nowhere else —
an HR request, a file to process — or for a bench. A work item filed from the console or MCP on
a project with an external tracker is created in that tracker first, then mirrored (ADR 0059).

## Workflow

A YAML state machine, versioned, pinned to a ticket when it starts. States have a `kind`
(`wait` for a state that expects a human) and may be `terminal`. Transitions declare who
performs them (`by`), what they consume and produce (`inputs`, `outputs`), which guarantees
must hold (`gates`), and what happens when they fail (`on_fail`, with `max_attempts` and
`escalate_to`).

The DSL is validated statically. A workflow that cannot be satisfied is rejected **when it
is written**, not when a ticket is halfway through it: unreachable states, unbounded retry
loops, unknown gates, and gates that would have nothing to check.

## Artifact

What a step leaves for the next one (ADR 0049): one revision of a named output of a ticket — a
specification, a list of profiles, a SARIF report, a slide deck. Each revision has a type, a media
type, a size, the sha256 of its bytes and the run that produced it (stage, attempt, agent and
version). Markdown and JSON values stay in the platform's database; files go to the object store.
The digest is checked again on every read: content altered behind the platform is not served. The
same content produced again makes no new version.

An artifact belongs to a work item or to a person, never to both (ADR 0295). A person's artifact
has a head (`artifact_heads`: its name, its title, its layout, the discussion it was made in) and
revisions stored the same way, files under `orgs/<org>/people/<user>/artifacts/<head>/<sha256>`.
It is its owner's, and its readers' once it is shared (below): another member and an organisation
administrator get 404 on `GET /me/artifacts`, `GET /artifacts/{id}` and its versions, the database
refuses the rows to any session that names neither the owner nor a reader, and every route asks one
function (`artifact_access.readable`). A person holds at most 50 artifacts per discussion and a revision at
most 10 MiB. Deleting the discussion, by hand, by retention or by an erasure, erases the artifacts
nobody kept and their bytes; when the object store refuses, nothing is erased and the discussion
stays. The retention leaves a discussion whose artifact has a schedule that is on, or that its
owner, still a member, paused (ADR 0356 §7).

A person **keeps** an artifact (ADR 0295 §6): `PUT /artifacts/{id}/keep` sets `kept_at`, once, and
`DELETE /artifacts/{id}/keep` clears it; each real change leaves one audit row (`artifact.keep`,
`artifact.unkeep`) that names the head and no content. A kept artifact outlives its discussion: it
is still read, exported and listed, with what it was made from, until its owner erases it
(`DELETE /artifacts/{id}`); `origin` then names a discussion that no longer exists, which
`origin_exists` says. Stopping to keep it at that point is refused (409): it would belong to
nothing, and nothing would ever erase it. `GET /me/artifacts?kept=true` is what the console's
Artifacts page lists, and `?scheduled=true` its Automations tab, kept or not (ADR 0356 §5). Keeping is the owner's alone and stays so when an artifact is shared: a
reader reads, and decides nothing about how long it lives (`artifact_access.owns`).

A revision an assistant writes in a discussion records what it was made from (ADR 0295 §10): its
`provenance` lists, once each and in the order first read, the references of what the discussion had
read by then — a knowledge document (its base, its id, its version), a connector's operation, a file
or an image of the discussion (its id), a web page (its host) or a web search, a work item, run or
work item's artifact the platform showed — with the name a person reads, and never a passage, an
argument or a result. It names at most 100 sources (`truncated` says the list was cut) and `tainted`
says whether the discussion was marked (ADR 0238). The revision is `restricted` when the discussion
had read a passage of a restricted base or a work item marked by one (ADR 0114); a file of the
person's marks the discussion without restricting what it writes. Both are taken once, when the
revision is written: an earlier revision of the same artifact keeps what it had, and the same content
written again changes nothing. An organisation's administrator chooses what its members may share of
their artifacts with `artifacts_sharing` on `PATCH /orgs/{org}`: `all` (the default), `not_restricted`
or `off`; `null` returns to the default, anyone else gets `403`, and the change is audited as
`org.update`.

A person **shares** an artifact by grant (ADR 0295 §7 to §11): `POST /artifacts/{id}/grants` names
a member of the organisation (their id or their address), a group (one of the organisation's own, or
one the owner carries; stored under its bare name), a project the owner reads (neither archived nor
a personal space) or the organisation itself; the only role is `viewer`, and an artifact has at most
100 grants. A subject that does not exist and one the owner may not see are refused with the same
422 (`unknown_subject`), before any confirmation is asked. The first share **publishes** a version,
the latest unless the request names one, and keeps the artifact; a later share adds a reader of the
version already published. `DELETE /artifacts/{id}/grants/{grant_id}` removes a grant (the last one
removed clears `published_version`), `GET /artifacts/{id}/grants` lists them for the owner alone,
and `POST /artifacts/{id}/publish` moves `published_version`: a version written after sharing, by
the assistant's tools or otherwise, is its owner's alone until then.

A **reader** is a person a grant names now: in person, through a group they carry, as a member of
the named project, or as a member of the organisation at any level; never a machine account, and
never someone who left the organisation. `GET /artifacts/{id}` answers them the reader's view
(`access: reader`): the title, the layout, the owner's name, the published version with its type,
digest, date, provenance and *restricted* mark, and nothing else — not the discussion that wrote it,
not the other versions nor whether there are any, not who else reads it, not whether it is kept.
They read that one version's metadata, content and exports; any other version, and every route that
decides something (the grants, publishing, keeping, erasing), answers 404, as for an artifact that
does not exist. The title and the layout they are shown, and their exports are named and laid out
by, are those the artifact had when that version was published: a later write changes the owner's
only. An artifact whose owner left the organisation is still read for a week (below).
`GET /me/artifacts/shared` lists what is shared with the caller, the last published first. The
organisation's search (`POST /orgs/{org}/search`, ADR 0266) finds an artifact under the same rule: the
caller's own kept ones by their title, and those shared with them by the title they were published under.
Membership, the grant and the organisation's setting are read at every request, before any cached
export: a removed grant answers 404 at the next one. A person's own client reads the same through the
MCP door (`list_my_artifacts`, `read_my_artifact`; `docs/integrations.md`): the owner any
version, a reader the published one, and nothing is decided there.

The organisation's setting decides what is shared, on a share, on a publish and on every read: under
`off` nothing is (403 `sharing_off`, and readers are answered 404 while it lasts); under
`not_restricted` a restricted version is not (403 `restricted_not_shared`); under `all` a restricted
version takes a second confirmation (`confirm_restricted: true`; without it 409
`restricted_confirmation_required`, with the labels of the restricted sources its provenance names),
asked again for every new reader and given for a version the request names (`version`; 422 without
one). Sharing with a person queues one personal notice (`artifact_shared`, ADR 0246): a fixed
sentence and a link, never the title, the owner or the content; a share asked again queues none,
shared again after an unshare tells them once, a person who no longer reads it when the notice would
leave is told nothing, and a group, a project or the organisation is not told member by member. When a
task's run writes a later version of a task's artifact others read (ADR 0335), its **owner** is told once per
version (`artifact_version_ready`): "Version N of <task output> is ready; its readers still read version P",
with the link to the artifact, where *Publish version N* publishes it; the notice is dropped at delivery
when the version was published, the artifact unshared or erased, or a newer version written. A run an
automation's **schedule** started that wrote a new version tells its owner with the same kind, once per version,
readers or not (ADR 0356 §6), after its render check has settled: "Version N of <file> is ready", followed by
"its readers still read version P" when someone reads it, and by a sentence when the check found problems. A run
by hand or from a discussion, a run that failed (it has its own notice) and a run that changed nothing tell of no
version; a batch of writes the run proposed keeps its own notice. That notice is dropped when the version was
published, the artifact erased or a newer version written, not when nobody reads it. A reader sees when the
version they read was made. Each
gesture leaves one audit row without content (`artifact.share`, `artifact.unshare`,
`artifact.publish`, beside `artifact.keep` and `artifact.erase`), and so does a reader's **first**
read of a version (`artifact.read`); the owner's own reads are not audited. Erasing the artifact
removes its grants, and deleting one of the organisation's groups removes the grants that named it.
A shared artifact stays kept (409 `shared`): the owner stops sharing it first.
When a person leaves the organisation (they hold no role on it any more), nothing they shared changes for
**seven days**: its readers go on reading, and back within that time the person finds it as it was. They have
no access meanwhile, and the schedules of their artifacts stop at once. After seven days, what they shared is
handed to someone who could already read it, so that a team's dashboard does not go dark (ADR 0295 §7,
amended). The new owner gets the **published version only**, at the same address and with the same readers,
and is told which artifact and why; the audit log records it (`artifact.hand_over`). An artifact written in
a confidential project goes to a member of that project. The person keeps an artifact of their own with
everything they wrote, drafts included, shared with nobody: they find it if they come back, and the erasure
of their data removes it, without touching the one handed over. An erasure asked for within the seven days
hands over first. When nobody can hold it, it stops being shared. When the store cannot copy its file, the
hand-over is tried again for a week more: its readers stop reading meanwhile, and read again once it is
handed over. What they shared with nobody stays theirs.
Administrators cannot choose the new owner yet.

A person's artifacts are **erased with them** (ADR 0295 §12). A head remembers the assistant
installation whose discussion wrote it (`artifact_heads.installation_id`), so the erasures find it
once the discussion is gone. The erasure by user (`DELETE /me/assistants/{org}/{slug}`) erases every
artifact that installation's discussions wrote for the person, kept or not, shared or not, then the
grants that name them on other people's artifacts and their first-read marks. The copies of tickets'
outputs a person shares belong to no assistant: the erasure by user of any of them takes them all.
Someone removed from the organisation may still ask it. The erasure by subject erases the revisions a discussion wrote
once it had read about the subject (the reads journal says when), and the copies of the outputs of
the task runs that read about it; an artifact left with no revision
goes, and one whose published version went is published to nobody until its owner publishes another.
One that stays loses its title and its layout, which a later write may have given it, and is called by
its name. The retention erases an artifact nobody kept whose discussion is gone, thirty days after its last
write. Always the files' bytes first and the rows after: a store that refuses one fails the erasure
(502) with no row deleted, and it is asked again. An export is never stored, so there is none to
erase.

A workflow also says, from its YAML alone, how documents travel between its steps (the artifact
flow, `graph.artifacts`): for each name, the transitions that output it, the ones that list it in
`inputs`, and where it comes from. `step`: some transition outputs it; `feedback`: `human_feedback`,
written by a person's rejection; `field`: a property of the work item's fields
(`metadata.inputs`); `attached`: `attachments`, the files handed to the work item (ADR 0201), never
`missing`; `missing`: read, but nothing produces it. A transition that lists `attachments` in `inputs`
gets every handed file mounted, the latest revision of each name; no transition may output it, a
workflow with neither `metadata.attachments` nor an `a2a:` block cannot read it, and `artifacts:`
cannot describe it. It also marks the document the
platform hands every agent stage (`allowed_paths`) and those the pull request body carries. Only
declared outputs and inputs count: `spec_markdown` and `plan_markdown` reach a step's prompt, and
`get_ticket`, only when its transition declares them in `inputs` (#909, ADR 0077 §4); a work item
whose interpreter started before 0.32.10 keeps them in every step's prompt to its end.

## Actor

Three kinds:

- **`agent`** — a role and a playbook, a model profile, and budgets in turns and minutes. A
  registry agent version has a **runtime**: `acp` (the default — a coding agent the runner ships,
  chosen by `backend`) or `code` (an ACP agent written in code, in an image the operator named and
  built from the runner image, [ADR 0063](adr/0063-agents-written-in-code.md)).
- **`human`** — a group, an SLA in hours, a reminder and an escalation.
- **`system`** — a transition the platform performs itself, with no agent and no cost.

A **backend** is the coding agent CLI (`claude-code`, `gemini-cli`, `opencode`, …) that the runner
image ships and that executes an agent stage. An **executor** is where that stage runs
(`agent_sandbox`, `k8s_job`, `tekton`, `aca`, `local_docker`). Both are chosen by the deployment;
*Administration → Platform* shows them (backends can be flagged enabled or disabled there, which
readiness counts but the orchestrator does not enforce). `claude-code` runs on Claude models and
`gemini-cli` on Gemini models only (a stage pairing them with another family is refused); the platform
holds the other backends to no family.

## Agent scope

An agent is a registered, versioned object ([ADR 0033](adr/0033-agent-registry-and-skill-library.md))
with an **owner**, its scope ([ADR 0061](adr/0061-agent-ownership-scopes-and-forks.md)):

- **common** (`platform`) — installed from the built-in catalogue; only an organisation administrator
  changes it. To extend it, **fork** it;
- **organisation** (`org`) — shared by every project, written by the organisation;
- **project** — one project's; its project owner changes it, and it runs only in that project;
- **personal** — one person's drafts and experiments; nobody else sees it.

A **personal agent never runs in a workflow**: a process a whole team runs must not depend on an agent
one person can change at will or take away when they leave. It runs in trials, and is promoted to a
project (or forked into one) to reach a workflow. A **fork** is a new agent whose first version copies
one version of its source and which remembers where it came from; it never follows the source on its
own — it tells you when the source moved on. An agent also carries **tags**, labels people find it by;
they are metadata outside its versions, so editing them publishes nothing. A version carries a
**message**, and going back to an older one **appends** a copy of it (ADR 0076): nothing is rewritten.

## What an agent reaches

An agent version is a **closed set** ([ADR 0127](adr/0127-an-agent-is-a-closed-set.md)). A list the
version names (`tools.catalogue`, `tools.extensions`, `tools.web`) closes its source: the run is offered
what the version names **and** what its project and the deployment allow, `group:<name>` standing for the
tools of a group. A list the version leaves out keeps the project's behaviour, so a version published
before the ADR runs as it did. The project only tightens; it never widens a version. A tool named but not
allowed is not offered, and calling it answers 404 like an unknown tool. The platform's own tools (the
frame) are always there. `GET /orgs/{org}/agents/{slug}/access?project=` shows the result with an origin
for each item (`agent`, `project`, `frame`, `refused` and why), and which parts the version still
inherits. The run and that page read the same function. A tool that lives at an outpost also says where:
the outpost, the alias, and whether it is online now, so that a tool that will not answer is seen before a
run ([ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) §10).

## Agent kinds and runtimes

An agent of the registry has a **kind**: `internal` (the platform runs it), `external` (a client of the
MCP door, ADR 0033) or `remote` (the platform calls it over A2A, ADR 0062 — for example Atlassian's
Rovo). A version's **runtime** says how it runs: `acp` (a coding agent the runner ships), `code` (an
agent written in code, ADR 0063) or `a2a` (a remote agent: the runner pod calls it, a declared cost
is booked, the same gates read its outputs).

A version also declares the **workspace** its runs need ([ADR 0119](adr/0119-an-agent-declares-the-workspace-it-needs.md)):
`none` (nothing cloned, the repository's host not on its network), `read` (a clone it cannot change)
or `write` (the default). The repository is never the agent's: it is the project's, and each project
that runs the agent supplies its own, or none.

Its **language** ([ADR 0126](adr/0126-an-agent-may-write-for-people-in-another-language.md)) is the
one a person reads its output in: English unless the author names another (`fr`, `pt-BR`). Only what
the agent writes follows it; the platform's own words and a result's machine fields stay English.

## Knowledge bases

A knowledge base is a corpus a human curates and agents read. Its **reach** (`scope`) says which runs are
served it; its **grants** give people a role on it (`viewer`, `editor`, `owner`); `restricted` hides it
from people who hold no grant. One server function decides every gesture
([ADR 0081](adr/0081-knowledge-base-rights.md)).

## Memory

What agents learn from work is kept in **memories** ([ADR 0075](adr/0075-an-agent-reads-several-memories.md)),
apart from knowledge bases (a corpus a human curates, read-only):

- every project has two **implicit** memories: **shared** (what the project knows) and **own** (what one
  agent learnt in that project, read by that agent only);
- a project owner may add **named project memories** (`decisions`), read by that project's runs only;
- an organisation administrator may add **global memories** (`security-lessons`), with a **reach**: every
  project, or a listed few. They are filed under the organisation's **memory key** (its first slug), so renaming
  the organisation's slug does not hide them (`docs/usage.md`, *Administration*).

An agent version **binds** up to eight of them, in order, each read or read-and-write
(`"memories": [{"scope": "global", "slug": "security-lessons"}, {"scope": "project", "slug": "shared",
"mode": "write"}]`). A `project` reference means "of whichever project the run is in", so an organisation
agent works in many projects without ever reading another one's memory. **Earlier wins**: when two
memories hold the same subject, the first is kept, and what fits the token budget is taken from each
memory in turn. At most one binding **writes**: the run's lessons and the agent's proposals go there; for
a **global** memory they are only ever **proposals**, accepted by an administrator. A version that
says nothing keeps its legacy `memory` field (`project`, `agent`, `none`), which means the same
bindings as before; nothing already published changes. The project's **policy** has the last word:
with `memory.enabled: false`, a run binds no memory at all, whatever its agent asks for.

## Knowledge bases

A **knowledge base** is a corpus a human curates and agents only read ([ADR 0051](adr/0051-knowledge-bases.md)):
decks, spreadsheets, policies, pages of a wiki, a few web pages. Documents are converted to markdown,
whatever they came from (uploaded, or synced from a SharePoint folder, a Confluence space or page tree,
a web site or a git repository), and a document deleted at the source leaves the base at the next sync.

- **Reach** says who may use it: the whole organisation, a list of projects, or people of some IdP groups
  (never a run). An agent version names the bases it reads; a run whose project is not served a named
  base does not start.
- **Files or index.** Served as **files**, the ready documents are laid read-only in the run's workspace
  and the agent reads them like any file: simple, exact, and bounded by the model's context. Served as an
  **index**, they are cut into chunks and the agent searches them and cites the passage: it scales past
  what fits in a context (use it above roughly 200k tokens of text) and costs a retrieval step.
- **Distillation** turns a base into a reviewed skill of principles, each citing the document it came from.
- **Not the memory.** Memory holds what agents learn from work, proposed and accepted. For a handful of
  facts that only one run needs, give the run the document as an input, or let it fetch the page at run
  time (a tool), rather than keeping a base that must be synced and kept current.

## Agent revisions and channels

A **revision** is one numbered, immutable version of an agent
([ADR 0071](adr/0071-an-agent-version-reaches-production-through-channels.md)). An agent has two
**channels**, each a pointer to a revision:

- **production** — what every project that pins nothing runs;
- **testing** — served to the projects that chose to follow testing, and to a **canary share** (a
  percentage of the work items of the other projects), picked by a hash of the work item so that all
  its stages and retries run one revision.

*Publish* saves a revision; *release* moves a channel. What saving does is the agent's policy (production,
testing or nothing; production by default, as before). Reaching production checks the eval suite again,
what testing measured (runs, success rate, time), and takes a person with a recent sign-in; a
**rollback** to a revision that was in production before skips the measurements, not the person. Every
move is kept in a history, and the run records the revision it used.

## Stage and run

A transition performed by an agent becomes a **run**: one disposable sandbox, one workspace,
one short-lived token, one model key with a hard cap. The runner speaks
**ACP** (Agent Client Protocol, from Zed — not IBM's Agent Communication Protocol, which merged into A2A; JSON-RPC over stdio) to the agent, records every message, applies the
guardrails (scope, forbidden commands, network, sensitive files), loops on the definition of
done, and publishes a `StageResult`.

Runs are idempotent: a replayed run does not pay twice and does not act twice.

**Cross-backend review.** With the policy `review.cross_backend`, a review stage whose backend is the
one that implemented the work item is given another backend (one the project allows, in its order of
preference). The swap applies only to review stages of coding agents: a fixed runtime (`code`,
`prompt`, `hosted`) and a remote agent keep their own. `GET /projects/{id}/metrics/cross-backend`
measures whether it pays, with the same definitions (`tranibor_core.cross_review`): it counts the
reviews by coding agents, not verify runs and not fixed-runtime or remote reviewers; a review is
*caught* when it filed a finding or ended with a result other than `done`; each review is compared
with the implementer at the time of that review, not with the latest one; and each side (the same
backend as the implementer, another backend) needs at least 5 reviews before the report compares
them. Earlier reports also counted verify runs and remote reviewers: the numbers of a project that has
some change.

## Gate

A gate is a **mechanism**, not an instruction. `evidence_present` requires tests that were
actually executed; `scope_respected` compares the diff to the declared scope;
`outputs_present` checks that the step produced what the transition declares;
`evidence_facts` reads facts the business named (`profils_retenus: 3`) and can require a
minimum. Gates shipped today:

```
action_succeeded · evidence_facts · evidence_present · external · flag_present
numbers_measured · output_schema · output_sections · outputs_in · outputs_present · tool_called
```

`output_sections` is `markdown_sections` for an output rather than a file: it needs no repository, and
requires each named output (`outputs: {memo_markdown: [Summary, Risks]}`) to carry those headings, in
that order with `ordered: true`; the validator refuses an output the transition does not declare.

The gates that read a diff, a pipeline or a pull request are the `software-delivery` plugin's
(ADR 0181, round C2), under the same names, and the published images install its extension
(`plugins/software-delivery/`):

```
adr_number_free · already_fixed_proven · ci_green · coverage_delta_min · diff_size_max · docs_updated
markdown_sections · no_secrets · provenance_signed · review_approved · scans_ok · scope_respected
```

and one that reads a GitOps provider, `applications_healthy`: what the transition's `gitops.sync` deployed
runs the approved revision and is healthy ([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)).

A workflow that names one of them where the extension is not installed is refused when it is
published, naming the plugin; `tranibor workflow validate` offline reports it as a warning, since only
the deployment knows what it installed.

`output_schema` checks each named output against a JSON Schema (2020-12) written in the workflow
(`schemas: {strategies: {...}}`); the validator refuses a schema that is not one, or one for an
output the transition does not declare. `evidence_facts` with `measured_only: true` refuses a fact
the platform did not measure (a job's facts, `dod.facts`): a threshold on a number the agent merely
wrote is not a guarantee. `numbers_measured` reads the numbers an agent writes in its outputs and
requires each to be found in the `sources:` documents an earlier step produced — rounding, a
percentage for a fraction and a dropped sign are tolerated; years, integers below `ignore_below`
(default 10) and an explicit `allow:` list are skipped; with `identifiers: skip` (off by default), so
are identifiers (`FA-0012`, `CTR_17`, `v2.3.1`), references and not amounts, a hole a workflow opens
knowingly since `EUR-99999` is one too. The source `fields` is the work item's own
fields, which a person can edit; a child opened by a fan-out reads `parent.<doc>[.<key>...]` instead,
the parent's measured document (a key `$name` is the child's own field `name`); a work item with no
parent has no such source and is refused. `must_quote:` names sources whose every number must also
be written in the outputs (and are sources themselves): a product memo must state the thresholds the
backtest applied (`parent.metrics.thresholds`), so a product that passed a lowered bar does not read
as one that passed the usual one (#824). A number of such a source counts as quoted when it is written
exactly (`0.95`, `35%`), wherever in the text: a `10` elsewhere quotes `min_trades: 10` — the gate
checks the numbers are there, not that the text names them as the bar.

`adr_number_free` guards numbered records: when the branch adds `docs/adr/NNNN-*.md` (the path
pattern is the `pattern` parameter), it lists the records already on the default branch and refuses
a number that one of them carries — two studies running together both pick "the highest plus
one", and the second to merge is sent back to renumber. The refusal names the files in question.
It is evaluated when the merge transition starts, alongside the other synchronous gates.

`docs_updated` guards documentation: the work item's **whole** branch diff must update a
documentation file whenever it changes anything else. Documentation is the `docs` parameter
(default `docs/**`, `*.md`, `*.mdx`, `*.rst`, `*.adoc`, `CHANGELOG*`); the `ignore` parameter lists
what needs none (default: tests, lockfiles, CI files); `min_files` (default 1) sets how many
documentation files must be updated. A documentation file counts when the diff adds text to it (or
changes it with no patch, which GitHub does for big files); a file that is only deleted does not. A
changelog line is enough. A change that touches nothing but tests, lockfiles and CI passes. It reads
the branch, not the writer's report, so a developer who already documented lets the writer change
nothing and still pass; it never takes an agent's word that nothing needed saying, and says so to the
agent (#3252). The `dev-complex` workflow of the `github-software-delivery` template (version 2) uses it on its
documentation step.

**Every step is told its gates.** The agent's task (`.tranibor/task.md`) lists, under "Guarantees checked after
this step", each gate of the step's transition with its `summary` and `detail` (the sentences the process
view reads; a gate that says nothing of itself is left out), so that a writer knows "a changelog line is
enough" before it ends. When a step ended `done` and a gate refused it, the next attempt's task carries the
verdict's `detail` and annotations under "Your previous run" (`previous_run.gate_failures`), instead of a
blind retry.

**`fresh_context: true` is a fresh context.** A step whose actor declares it is given none of its former outputs,
no commit to diff from and no advice to start from its earlier conclusion (only the verdicts above and what a
person refused); any other step that runs again is also told which of its declared inputs changed since its
previous run (`previous_run.changed_inputs`, [ADR TRANIBOR-18](adr/TRANIBOR-18-fresh-context-true-means-a-fresh-context.md)).

`already_fixed_proven` closes a ticket whose fix is already on the default branch, on measured
evidence only. It guards a `system` transition from the state an agent step starts from — the
platform's "already fixed" exit — and the interpreter takes that exit only after the step **measured
no change**: `diff_files` and `diff_lines` measured by git, both 0, no commit. The guarantee then
requires that no branch was pushed (read from the SCM) and that the runner ran the tests on that
unchanged checkout — the default branch — with at least one run and none failed (`tests_run`,
`tests_failed` in `evidence.measured`). Proven, the work item ends in the exit's terminal state, with
no test, review or pull request, and its issue is closed as completed with a comment citing the
evidence. Unproven, the step escalates at once: "the implementation changed nothing and the evidence
does not prove the fix already exists", followed by what is missing. The default selection never
takes such an exit, and the validator refuses one placed anywhere else
(`gate.already_fixed_not_an_exit`). The `dev-simple` workflow of the `github-software-delivery`
template (version 2) declares it as `t-already-fixed`.

**A gate that cannot see what it must check refuses.** If the SCM connector cannot produce a
diff, `scope_respected` does not pass — it declines. A guarantee that passes blindly is worse
than no guarantee, because it reassures.

**A gate judges a commit, and the merge names it** (ADR 0171). An evaluation reads the head of the
work item's branch once: the diff and the run's scope are compared at that commit, the pull request's
checks, review and scans count only when its head is that commit (otherwise they stay pending and are
read again), and each verdict is journaled with it (`head_sha`); `tranibor/scope` and
`tranibor/evidence` are published on it. `does: merge_pr` then merges the pull request **at the commit
its transition's gates judged**: a head that has moved since is refused by the forge, nothing is
merged, and the work item escalates with that reason (`head_moved`; `merge_unpinned` when no commit can be
named, [ADR TRANIBOR-11](adr/TRANIBOR-11-a-refused-merge-escalates-the-work-item.md)) — a person replays the stage
(`rerun_stage`, not `mark_agent_ready`) and its gates judge the new head. A merge transition without gates names the head it reads when it
merges. A guarantee therefore
holds on what is merged when the merge transition carries it: one judged at an earlier step holds on
the commit it judged, and a commit may land before the merge transition is entered. The guarantees
that read the work item's whole diff — `no_secrets`, `diff_size_max`, `docs_updated`,
`markdown_sections`, `adr_number_free` — are held to the merge by declaring them there too, with the
same parameters: they are then judged on the commit that is merged, with or without a run. Every
workflow the platform ships that merges does so, `no_secrets` on each (a size limit therefore counts
what the later steps added), and the validator warns about a merge transition that reads no diff
(`workflow.no_diff_gate_at_merge`). A refusal there follows the transition's `on_fail`, as a red CI
does.

**`scope_respected` has two readings, and its declaration says which.** Without `over`, it judges
what a run wrote since the commit where it began, against `paths` or else that run's allowed paths:
the reading of a step that writes. On a transition the platform takes — opening or merging the pull
request — no run is the transition's own: the run is the last step's, or none once the interpreter
was started again, so the validator warns (`workflow.run_scope_on_system_step`). With
`params: { over: work_item }` it judges the work item's **whole** diff at the judged commit and
nothing of a run. It refuses any file under a path the policy forbids (`scope.deny_paths`), always,
and any file outside `paths` when the declaration gives them; it does not read the work item's own
allowed paths, which a step's result sets and a later one may narrow, and without `paths` it holds
the forbidden paths alone. `work_item` is the only value of `over`; another is refused
(`gate.scope_over_unknown`). The shipped workflows declare it on their merge transition: what they
merge holds no forbidden file, whenever it landed, and a decision record merges nothing but the
record (`paths: ["docs/adr/**"]`). What is not held to the merge is the work item's allow-list: a
file outside it, and not forbidden, that lands between two steps is judged by no step's scope.

## Evidence

What a step leaves behind, in the result: tests run and passed, lint, typing, coverage delta,
diff size — and `facts`, a flat map named by the business for work that has none of those.
Evidence is what gates read and what the UI shows; it is not prose.

The tests the project's declared command found and did not run are evidence too
([ADR 0312](adr/0312-a-step-says-which-tests-it-could-not-run-its-sandbox-starts-the-services-they-need-and-a-deployment-check-signs-in-with-a-sealed-account.md)):
`tests_skipped` (what the test runner reports as skipped) and `tests_not_run` (those plus the deselected
ones), measured by the runner beside `tests_run` and absent when there are none. A step with integration
tests that skipped for want of a database reads "◐ 43 run, 66 not runnable here" on the map, not "✓".

Once the change request is open, such a step's verdict waits for its CI, in a workflow that holds `ci_green`:
green lets it count, red refuses it like any guarantee, and the map says which (ADR 0312, amendment of
2026-12-23). Only the project's own checks answer. Without a pull request, without a check within an hour or
without an answer within the `ci_green` transition's timeout, the verdict counts and stays partial.

At the merge too, `ci_green` reads the project's own checks, never the verdicts the platform posts on the pull
request. With none after an hour, the work item goes to a person: a project without a CI removes the gate
([ADR 0171](adr/0171-what-is-merged-is-what-was-judged.md), amendment of 2026-12-24).

A drafted agent is a proposal: a model can write a first version from a description, and a person
reads it, edits it and creates the agent.

## Tools

An agent's own tools are whatever its backend ships. The **platform's** tools reach it over
MCP on localhost: reporting a finding, asking a human, requesting a scope extension — and the
**catalogue**, a short, deliberately chosen list of third-party APIs and MCP servers that the
platform calls on the agent's behalf.

The agent never holds a provider credential, never chooses a URL, and never sees the remote
tool's real name. Your run token never reaches a third party. Each tool opens to groups, and
a project both declares what it uses and belongs to the groups that entitle it.

The list is written and reviewed like code. Tranibor does not ask a remote server what it
offers: an inventory that updates itself is not an access control.

## Network access

What a run may reach is bounded in three scopes that only ever narrow one another
([ADR 0070](adr/0070-network-access-is-bounded-and-enforced-per-run.md)): the **organisation**
(`network` in its policy ceiling: the widest allowed set, a deny list, rate caps), the **project**
(`sandbox.network` in its policy) and the **agent** (`network` in each published version). The
network of a run is their intersection, plus the host of the project's repository, minus every deny
list. Egress is always closed: an empty list means no internet. A host pattern `example.com` covers
that host and its subdomains, `*.example.com` only its subdomains, `*` any public host name; IP
addresses are never allowed. An agent that asks for a host its project or organisation does not allow
is refused when published, and its run is refused at admission. What each layer can and cannot stop is
in [security](security.md).

## Outposts

A connector's tools may live in a network the platform cannot connect to. An **outpost** is a place
of one organisation, enrolled by a person, where a daemon runs that **only dials out**
([ADR 0147](adr/0147-an-outpost-only-dials-out.md)): it polls the platform for the tool calls routed
to it, makes them against servers of its own network, and answers. The platform holds an alias,
never an address or a credential of that side. The outpost holds a policy file the platform cannot
write, and makes only the calls that file allows and the platform signed.

Where a tool lives changes nothing of what governs its call: the platform decides it before anything
leaves, and bounds and books the result when it comes back. What moves to the outpost is the tool
call, not the agent: no prompt, no model key and no run reaches it. An outpost does not give data
residency, since a tool's result still travels to the platform; and an organisation that already
exposes its tools through an MCP gateway of its own needs none. Outposts are off unless the
deployment turns them on, and deliver a write at most once, which may leave its action in doubt
until a person settles it (made, or not made): see [Outposts](outposts.md).

## Findings

An agent that spots a problem **outside its scope** does not fix it: it reports a *finding*,
which is deduplicated, triaged and turned into a linked ticket. A finding has a type: the platform's
(`security`, `docs`, `ux`), a plugin's, or one the workflow declares for itself in
`metadata.finding_types` (`duplicate-claim`, with the title the console shows); a type the workflow does
not allow is refused with a 422 naming the workflow and the allowed ones
([ADR 0217](adr/0217-a-workflow-declares-its-own-finding-types.md)).

## Labels and the former release train

A ticket keeps the labels it was born with and follows its tracker when they are added or removed.

A workflow deploys by [a governed action](usage.md#deploy-with-argo-cd)
([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)). Until then it
could hand its work item to a *release train*, a batch that left on a schedule. The train was removed: no
workflow is published with one, and a ticket pinned to a version that names one goes to a person when it
reaches the step. What its trains did before stays readable on the ticket's journey and in the DORA figures.

## Which model a stage uses

A stage asks for `profile:<tier>`, `profile:by_size` or a model name: its registry agent's version's
model when it names one, else the workflow step's; a version's `profile:by_size` names none and yields to
the step's ([ADR 0127](adr/0127-an-agent-is-a-closed-set.md), amended 2026-12-17). The resolver looks in this order:
the **project's** profiles, the **organisation's tier** (`/admin/models`), the **platform** aliases
(`platform/<tier>`); then it checks the result against the gateway's list, the backend, the eval
matrix and, last, the **organisation's model catalogue** for the stage's role (a disabled model, or a
model without an entry in `curated` mode, is refused, and `allow_unvalidated` does not bypass it; a model
that is not enabled serves the projects it is granted to and no other, and never behind a tier,
[ADR 0384](adr/0384-a-model-may-be-enabled-for-some-projects-and-asked-for.md)). See
[ADR 0060](adr/0060-a-gateway-agnostic-model-catalogue.md). `/admin/models` shows, for each name, the
provider's model behind it ("Claude Opus 5.5", with the name as its alias), who makes that model (the
Provider column: Anthropic, OpenAI), and what serves it (the organisation's gateway or a declared
provider, and the name it is called upstream when that is another gateway's alias), as the gateway and
its operator's `model_info.provider_model` declare them at the last sync; it does not show what the
provider actually served.

## Where the money goes

Every model call is minted against a per-run virtual key with a hard cap, and lands in a cost
ledger with its project, ticket, stage and model. Tool calls from the catalogue land in the
same ledger under `kind: tool`. Budgets are declared in the policy: per ticket, per stage, in
turns, in minutes, in tool calls.

A budget is a reservation ([ADR 0047](adr/0047-a-budget-is-a-reservation.md)). When the gateway
refuses a run's key because it is spent, the runner ends the run with `reason: budget`, and the
work item goes to `on_budget_exceeded` (else `on_question`, else the retry policy's `escalate_to`):
a person decides. A stage stopped on budget is **never retried** — a retry would mint a fresh key.

A run's key is minted at what is **left**: the smallest of the stage budget, the agent's run and day
budgets, the ticket budget, the project's day budget (`daily_project_usd`) and the organisation's
month budget (`monthly_org_usd` in its policy ceiling), each minus what the cost ledger says was
spent (models and tools) and minus the keys still open at that scope (an agent's open keys count
against its day and month). Stages that reserve from the same scope are serialized (a PostgreSQL
advisory lock), so two stages preparing at once cannot both take the same remainder. Below
`TRANIBOR_MIN_RUN_RESERVATION_USD` (default 0.01 $) the stage does not start: no key, no run, and
the work item goes to a person the same way.

What a work item has spent is read from the cost ledger, models and tools alike, not kept in the
interpreter's memory: an interpreter started again for the same work item starts from what was
already spent.

A run's `tokens` (`GET /runs/{id}`) also carry `requests`, its round trips: the model calls the
gateway's spend logs counted for its key, both segments of a run resumed after a person's answer
included; a work item's `totals.requests` sums its runs'. It is `null`, never zero, when it cannot be
told: a run booked before S57-01, a remote agent, a gateway that cannot read a spend back, or a work
item one such run belongs to. `tools/report_round_trips.py` reports them per agent and backend over a
window, beside the platform and agent tool calls, tokens, cost and wall time, through the API with an
operator token, or as one read-only SQL query (`--sql`) ([ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md)).
A run on a subscription its person lent has no gateway: its `requests` are the round trips its vendor's CLI
counted for each turn (`num_turns`), and its tokens those the CLI totalled, both journaled by the runner
(`model.usage`, ADR 0304 §1); its cost stays 0. A run whose CLI said neither keeps them unknown
([ADR 0326](adr/0326-a-run-s-phases-are-measured.md)).

**A run's phases** ([ADR 0326](adr/0326-a-run-s-phases-are-measured.md)). `GET /runs/{id}`, the lists of runs and
the timeline's run entries tell where a run's time went, because a run's `started_at` is its creation, before an
executor with a queue (`max_active`) gives it a slot:

| Instant | Written when | By |
|:--|:--|:--|
| `queued_at` | the run is created (the same instant as `started_at`, which keeps that meaning) | the orchestrator, preparing the stage |
| `admitted_at` | the executor gives it a slot: its claim made (`agent_sandbox`), its Job started or resumed (`k8s_job`), its offer claimed (a person's runner); `queued_at` for an executor without a queue | the orchestrator, from the executor's status |
| `ready_at` | its runner first calls the platform (its egress token, or its input) | the API |
| `ended_at` | the run ends | the orchestrator or the result |
| `settled_at` | its outcome is applied to its work item: the state it moved it to, the next attempt that replaced it, or the interpreter's failure recorded | the orchestrator |

`phases` gives the durations between them, in seconds: `waited_s` (a slot), `start_s` (sandbox, image, the
runner's start), `work_s` (the agent's or the job's own time), `settle_s` (the interpreter applying the outcome).
Each is `null` when one of its two instants is unknown: a run from before S101-01, an imported one, or an
instant not reached yet. The run's page and the work item's timeline say them in a line ("waited 12 min for a
runner slot · started in 20 s · worked 3 min · settled in 45 s"). A work item's `totals.duration_s` still sums
`started_at` → `ended_at`, the wait included.

**Why a run is queued** (finding #3299). While a run is `queued`, the orchestrator keeps its executor's latest
waiting message on the run, `queued_reason` ("waiting for a slot (3 of 3 runner slots taken in the namespace; 2
queued before it)", [ADR 0332](adr/0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md),
[ADR 0333](adr/0333-one-project-holds-at-most-its-share-of-a-shared-namespace-s-agent-slots.md)). It is written
at the start and then at each poll of the wait, only when the message changes, and cleared when the run starts or
ends. `GET /runs/{id}`, the lists of runs, the work item's runs and the activity list and stream serve it as an
optional field, `null` for a run that is not queued; the runs page, the work item's runs and the Activity screen
show it beside "Queued", so a full namespace is told from a stuck executor. A run queued before this field existed
has none until its next poll. A run beyond its organisation's limit of agents at work, where the deployment sets
one, waits too, before anything of it is prepared: no budget is reserved, no attempt is counted, and its reason
is "waiting for a place in its organisation (5 of 5 agents at work; 2 queued before it)"
([ADR 0379](adr/0379-a-run-beyond-its-organisation-s-limit-of-agents-waits-for-a-place.md)).

A work item can be given its own budget, which only **tightens** the others: `budget_usd` when it
is created (API, MCP door, the board's form), or a workflow's `budget: {ticket_usd, on_exceeded}`
block. Wider than the workflow's or the policy's ticket budget is refused (422). `on_exceeded` names
where a work item of that workflow goes when its budget is spent.

The policy also bounds how long a work item may keep trying. `attempts.by_role` caps an agent
transition's `max_attempts` for the roles it names (it only lowers what the workflow says), and
`attempts.max_stages_per_ticket` (default 50) caps the agent stages a work item runs, retries
included: the next stage is refused and the work item goes to a person. `attempts.default_max` is
accepted but not enforced, and saying so is logged.

The project's day (`budgets.daily_project_usd`) is enforced twice. The reservation counts what the
project already spent today (and its open keys); and with a LiteLLM gateway the project has a
**team**, created at provisioning with that budget per day (`1d`), that every run key of the
project joins: the gateway itself refuses calls once the day is spent, whichever run makes them.

More money is a decision. "Replay the stage" on a work item whose budget is spent is refused (409)
unless it carries a top-up: the console then asks for the amount, in the same confirmation, and the
API and the CLI take it as `top_up_usd` (`tranibor items action <id> rerun_stage --top-up 5`). The
top-up adds to the work item's budget and the audit log records who granted it
(`workitem.budget_top_up`).

"Replay the stage" does not give a stage a fresh attempts allowance either: it leaves it one attempt
before its cap (`max_attempts`, lowered by the policy's `attempts.by_role`), so each rerun plays one more
run and escalates again if it fails.
An answer to a question that parked the work item resumes the stage the same way: one more
attempt, not a new allowance.

A run the platform itself failed before its agent started is not an attempt (#3233). The runner tries
its start-up calls to the internal API (the egress token, the step's input, the git token, the
skills, the context) again while the API answers 5xx or cannot be reached: five tries over about a
minute, the time a database restart takes. If the API still does not answer the egress token or
the input, the runner exits 35 (`PLATFORM_UNAVAILABLE`), the orchestrator records the run `platform_error` ("platform error, retried"
on the journey map), gives the attempt back and runs the stage again, at most three times per stage.
Past that, the next such run counts as an attempt, so a platform that stays down ends in the stage's
own escalation, not in a loop of runs.

What the agent reads when it goes on (ADR 0223): the answer first, with the question, who answered and
when, then (when its conversation cannot be reloaded) a bounded recap of its own earlier work. A run
resumed in its kept sandbox reloads the conversation when the agent announces ACP `session/load` and
gets no recap; with an agent that does not, the runner builds the recap from the workspace's transcript.
A stage replayed in a new run (the sandbox was deleted past `suspend_max_hours`, or the executor cannot
suspend) has no conversation to reload: the orchestrator builds the recap from the journal of the run
that asked. The answer is third-party text: it goes through the injection guard before the run goes on.
A resumed run reads its network again: a host opened to answer its question is reachable, and one closed
during the wait no longer is.

A run resumed in its kept sandbox starts from its work branch as the remote has it then, which may have
moved while it waited (a branch never pushed starts from `main`, which merged other work meanwhile). The
runner carries the kept tree onto that head (ADR 0315 §8): the run's own changes stay, every file the
branch changed is taken from it, and a file both changed is merged as text. A file git cannot merge fails
the run's preparation, and the stage runs again from the branch as it is; a kept tree whose start the
runner cannot tell is dropped, and the run goes on from the branch. The run's commit never puts back a file
as it was when the run started, nor carries a backend file an earlier attempt left.

## Core, plugins and editions

The core names no trade (ADR 0029, [ADR 0181](adr/0181-the-contracts-speak-no-trade.md)). What one
trade needs comes in a **plugin**, the one unit a trade ships: its content (agents, assistants, skills,
templates, procedures, MCP servers; [Writing a plugin](plugins.md)) and, when the trade needs code inside
the platform (a connector type, gates and the facts they read, effects, event types), its **extension**,
a Python distribution on the `tranibor.plugins` entry point that calls the core's **extension seams**. A
**first-party plugin** (`software-delivery`, `servicenow`) is published by GRAAL.SYSTEMS through the same
formats and seams. An **edition** (community or enterprise, ADR 0024) changes what the platform allows,
never what work it does; the enterprise edition is an extension and no plugin. The public page
[Plugins, extensions and editions](site/build/plugins-and-trades.md) has the table and one example per
trade.
