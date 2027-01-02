# Connecting Claude, or any MCP client

Tranibor has a door for the agent *you* use — Claude Code, Claude Desktop, Cursor, VS Code, or any
client that speaks the [Model Context Protocol](https://modelcontextprotocol.io). Through it, your
agent lists your projects, reads workflows, opens and follows work items, and tells you what waits
for a decision. It acts with **your** rights, never more, and it **never decides**: a decision needs
you, signed in again, in the console ([ADR 0030](adr/0030-an-mcp-door-for-external-clients.md)).

The console has the same instructions, pre-filled with your platform's address: **Connect my
assistant**, in the menu under your name (inside a project, *Configure → Integrations*).

## The door

| URL | What it serves |
| :-- | :-- |
| `https://<console-host>/mcp` | Every project you can read; tools take a `project` argument (`org:slug`) |
| `https://<console-host>/mcp/projects/<org>:<slug>` | One project; tools need no `project` argument |
| `https://<console-host>/mcp/assistants/<org>:<installation>` | One assistant as its own connector (see below) |

Transport: Streamable HTTP, stateless, JSON responses. Protocol versions `2025-11-25`, `2025-06-18`
and `2025-03-26`.

| Tool | What it does | Needs |
| :-- | :-- | :-- |
| `list_projects` | The projects you can read, with their repositories and console links; `query` matches a slug, name, organisation or repository | `mcp:read` |
| `describe_workflow` | A project's workflow (its default, or `name`): states, transitions, and who performs each one; `source: true` adds its YAML and the version to give `save_workflow` as `base_version` | `mcp:read` |
| `list_workflows` | A project's named workflows and the platform's templates; `query` searches workflow names across the projects you can read | `mcp:read` |
| `search_work_items` | Work items by text, by state, or only those waiting for a person | `mcp:read` |
| `get_work_item` | A work item's state, recent timeline and pending decision, the governed actions it proposed (status, what failed and why, the page where one is approved), its runs (workflow, state, stage, waiting since), its artefacts and handed files (name, kind, size), with its link | `mcp:read` |
| `get_work_item_handoff` | A work item's handoff, `getWorkItemHandoff` as the person: its state, workspace (url, base and work ref), specification, the recap of its last ended run, the gates that refused it, the tail of the check log, a pending question, who holds it in a code session and its last run; what people wrote in it comes fenced as data. Opens nothing (a person starts the session with `tranibor code`, ADR 0344) | `mcp:read` and the right to control work items (not announced without it) |
| `whats_waiting` | What waits for **you** in this organisation: the steps you may answer, the actions you may approve, the proposals of your conversations; longest wait first, each with what, since when and its link | `mcp:read` |
| `project_overview` | One project at a glance: work items by state, waiting decisions, stale items (no event for 14 days) this month's spend against the project's budget, and its health over the last four ISO weeks (work items born and from findings, delivered, declined or cancelled, spend per delivered work item, human decisions and how many people carried them, decisions the platform took by a `when`, what drifts; ADR 0347) | `mcp:read` |
| `describe_project` | How a project is set up ([ADR 0311](adr/0311-the-mcp-door-can-set-up-a-project-and-drive-its-work-items.md)): repositories, tracker, active workflows and their versions, the default, the routing, your role and what it lets you do, with the settings link | `mcp:read` |
| `validate_workflow` | A workflow's YAML checked against a project as saving it would (DSL, job images, publications, groups and people, memory policy): `valid`, errors and warnings with their paths, and warns about an agent no run could load and a connector operation the project may not call, with who changes it; saves nothing | `mcp:read` |
| `list_my_artifacts` | The artifacts **you** hold and those shared with you ([ADR 0295](adr/0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md)): id, title, layout, type, version (your latest; the published one of a shared artifact), whether it is restricted, who holds a shared one; of your own, the organisation (`org`), `kept` and `published_version`. `scope` keeps `mine` or `shared`; `limit` (50 at most) and `next_cursor` page each list. On `/mcp` only, for a token not bound to a project; an external agent has it only when its version names it in full (see below) | `mcp:read` |
| `read_my_artifact` | By its `id`, an artifact of yours (`version`; the latest by default) or the published version of one shared with you, as its Markdown source (`format`: `md` only), at most 12000 characters. Same conditions as `list_my_artifacts` | `mcp:read` |
| `list_my_automations` | Everything that runs in **your** name in an organisation ([ADR 0348](adr/0348-a-member-s-space-is-a-place-of-its-own-shown-to-its-owner-governed-by-the-organisation-never-a-project.md) §8): your scheduled recipes, task subscriptions that fire without you and event rules, as one list, each with its trigger as a sentence, last and next run, month's spend and state; `kind`, `state`, `limit` and `next_cursor`. `pause_my_automation` and `resume_my_automation` (`mcp:write`) turn one off and on by its `id`. On `/mcp` only, for a token not bound to a project; an external agent has them only when its version names them in full | `mcp:read` |
| `read_artifact` | One artefact's content: text as it is, a PDF, Word, Excel or PowerPoint file converted to text; at most 12000 characters with a marker where it is cut; `name@3` for an older revision; pictures and videos hold no text | `mcp:read` |
| `whats_changed` | What happened since a moment (a date, a time or `24h`, `7d`; seven days by default), newest first: of one work item (its timeline), of one project, or of every project you read; bounded by `limit` | `mcp:read` |
| `summarize_run` | One agent run: stage, backend, model, status, cost, summary | `mcp:read` |
| `list_pending_decisions` | What waits for a person, a governed action to approve included, with the link where it is decided | `mcp:read` |
| `get_pending_decision` | What waits for **your** decision: the list, or one request's full context (question and options, what the platform recommends and why, form, work item, existing draft, link); an action you may approve is listed with its page, and has nothing to draft | `mcp:read` |
| `create_work_item` | Opens a work item in a project (in its tracker first when external, ADR 0059), waiting for others of the project, or of another one the person can read, when `blocked_by` names them (ADR 0308, 0390); a field left out takes the default its workflow declares, and a refusal names the field | `mcp:write` and the right to control work items |
| `create_project` | Creates a draft project you own, with its repositories and the internal tracker (ADR 0311, see below); on `/mcp` only; an external agent has it only when its version names it in full | `mcp:write` and `project:create` in the organisation (its administrator) |
| `save_workflow` | Checks a workflow as `validate_workflow` does, then publishes it (`putNamedWorkflow`): `activate`, `create_only`, `base_version` (a version published since answers 409); with an error, nothing is saved and the errors are returned | `mcp:write` and the right to write workflows |
| `set_workflow_routing` | The default workflow and the rules that choose a new work item's workflow (`putWorkflowRouting`); the rules given replace the project's | `mcp:write` and the right to write workflows |
| `browse_library` | Searches the library: the agents you may use or the catalogue offers, the catalogue's MCP servers and which are installed, the plugins installed and those the sources offer; each says whether it is available and how a workflow names it | `mcp:read` |
| `list_connectors` | The organisation's connectors as a project sees them: on or off, whether you may switch them, each operation open to it with its policy | `mcp:read` |
| `set_project_connector` | Turns an organisation connector on or off for a project (`enableOrgConnector`, `disableOrgConnector`) | `mcp:write` and the right to change the project |
| `save_agent` | Writes an agent of the project, or its next version, what is left out being kept (`createAgent`, `publishAgentVersion`) | `mcp:write` and the right to manage the project's agents |
| `request_mcp_server` | Asks the administrators for an MCP server or a plugin the organisation lacks (`requestMcpServer`, ADR 0267); installs nothing | `mcp:write` |
| `update_project` | Renames a project, or writes the notes its assistant reads (`updateProject`); the slug never changes | `mcp:write` and the right to change the project |
| `deactivate_workflow` | Retires a workflow: it receives no more work items (`deactivateWorkflow`) | `mcp:write` and the right to write workflows |
| `archive_project` | Retires a project you own (`deleteProject`), its slug repeated in `confirm`; its history stays readable and nothing is erased | `mcp:write` and the right to archive the project |
| `control_work_item` | `postWorkItemAction`: `mark_agent_ready` (start), `pause`, `resume`, `stop`, `rerun_stage`, `reroute` (another workflow) and `migrate` (another version, by `workflow` and `version`); the route's refusals are relayed word for word; when the work item waits for a person, the answer gives the console link and the buttons to press | `mcp:write` and the right to control work items |
| `update_work_item` | `updateWorkItem`: replaces fields, `null` removes one; checked by the work item's workflow | `mcp:write` and the right to control work items |
| `comment_work_item` | `createWorkItemComment`: a markdown comment through the project's tracker, on an open or an **ended** work item (to leave evidence without reopening it), signed with your address, public to whoever reads the tracker, on the work item's timeline; with the internal tracker the timeline holds it. A line starting `/word` is refused for a tracker outside, which may run it as a command. The same text of yours on the same work item is posted once (`idempotency_key`, the text by default), so a call whose answer was lost is sent again as it was | `mcp:write` and the right to control work items |
| `draft_decision` | Deposits a draft of the decision of a request waiting for you; it decides nothing (see below) | `mcp:write` and the right to decide work items |
| `take_decision` | Takes the decision of a request waiting for you, through the decision route itself; offered only where the deployment's `TRANIBOR_LEGACY_DECISION_ROUTES` names `post_decision` (ADR 0336). A task's attestation is sent only when the client passes `attested`, on the person's word | `mcp:write` and the right to decide work items |
| `accept_work_item` | `acceptWorkItem`: accepts a work item offered to you, so that the subscription you lend may serve its next steps; neither your rights nor your machine until you accept it on its page. It starts nothing. Offered only where the deployment sets `tranibor-api.tokensMayAcceptWorkItems` ([ADR 0405](adr/0405-a-person-s-own-token-may-accept-what-they-are-offered-and-lends-their-subscription-only.md)) | `mcp:write` and the right to control work items |
| `admin_*` (16 tools) | Administration for an organisation's administrator: reads of plugins, connectors, members, policy ceiling and audit; plugin install/upgrade/uninstall, server instances, a connector's non-secret configuration, the policy ceiling and a member's role (see below, ADR 0271) | `mcp:admin` and `org_admin` of the organisation |
| `docs_search` | Searches this platform's user documentation: ranked pages with title, slug, public URL and a snippet | `mcp:read` |
| `docs_read` | One documentation page as Markdown, by slug, or one of its sections by heading anchor; a long page comes in parts (`offset`) | `mcp:read` |
| `knowledge_search` | Searches the organisation's knowledge bases **with your rights**: numbered passages with their base, document title, heading path, link at the source when there is one and the ids `knowledge_read` takes; `knowledge_bases` narrows to some bases, `organisation` names one when you belong to several. An index that did not answer is named | `mcp:read` |
| `knowledge_read` | One document of a knowledge base you may read, or one section of it (`section`: its number or heading path); a document you may not see answers as one that does not exist | `mcp:read` |

A tool you are not allowed to use is not announced, and calling it answers like an unknown tool.

**The documentation, from the platform itself** ([ADR 0150](adr/0150-the-instance-serves-its-own-documentation-over-mcp.md)).
The API image carries the Markdown of the user documentation (`docs/site/` in the repository) of its
own version, at `/opt/choregos/docs` (`TRANIBOR_DOCS_DIR` overrides). `docs_search` and `docs_read`
read it, so your assistant answers from the documentation of the version you run, behind your firewall,
without internet. The links they give point to the public site, `TRANIBOR_DOCS_URL` (default
`https://graal.systems/en/docs/agentic-platform`). Every token that opens the door may use them, bound to a
project or not; they are audited (`mcp.call`) and rate limited like the other reads. A build without
documentation answers so, with the public URL. Ask *"how do gates work in Tranibor?"*: the client
should call `docs_search`, then `docs_read`. The pages are in English and matched by words: the tool asks the
client for English keywords whatever the language of the question. A discussion with Ask reads the same pages, in
smaller parts.

The same two tools read the documentation of the **other products the deployment runs**, when its operator names them
([`tranibor-api.productDocs`](deployment.md#the-documentation-of-the-deployments-other-products)): a search then gives
the best pages of each documentation under its own name (`product` keeps to one), and a page of a product is named
`<id>:<slug>`. Every organisation of the deployment reads them.

**The organisation's knowledge, with your rights** ([ADR 0291](adr/0291-knowledge-at-scale-an-external-index-and-per-document-permissions.md)).
`knowledge_search` and `knowledge_read` let your own Claude read what you may read in the console's
*Knowledge*: the bases you see there (a restricted base needs your grant), searched by the same index,
cited with where each passage lives. A base that is a window on an external index is asked **as you**: the
platform sends the principals it knows you by (your address, your directory groups, your linked Atlassian
account) and the index shows only the documents your permissions allow; a document restricted to others is
neither found nor readable, and answers like one that does not exist. A machine account's token is nobody
there: it reaches the unrestricted documents only. A base an administrator hid from Ask is not hidden from
these tools (the flag opts a base out of the house assistant). The tools read, they write nothing.

**Your artifacts, and those shared with you** ([ADR 0295](adr/0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md) §8 and §9).
`list_my_artifacts` and `read_my_artifact` go through the functions the console's routes go through
(`services.person_artifacts`, which asks `artifact_access.readable`), as the person who minted the token:

- **the owner** lists their artifacts, the last written first, and reads any version (`version`; the latest
  by default);
- **a reader** lists what is shared with them, the last published first, and reads the **published version**
  and no other: the title and the layout it had when it was published, the content, its version, digest and
  date, whether it is restricted, the labels of what it was made from and the owner's name. Not the
  discussion that wrote it, not the other versions nor that they exist, not who else reads it. Their first
  read of a version leaves the audit row the console's leaves (`artifact.read`), once; a call that is
  refused leaves none;
- **everything else is one refusal**, ``artifact `<id>` not found``, word for word: an id that does not exist,
  another member's artifact nobody shared (an administrator's request included), another organisation's, a
  grant that was removed, a setting that no longer lets it be shared, and a reader's request for a version
  that is not the published one. Nothing is cached: a removed grant is refused at the next call;
- **the content is the Markdown source**, at most 12000 characters, cut with a marker, with `characters`
  (the full length) and `truncated`. A file that holds no text is not handed over: the refusal says what it
  is and its size. **No Office export through the door**: `format` is `md`;
- **what others wrote is data, in a fence it cannot close**: the content, the title, the owner's name and the
  sources' labels are between two tags that carry a marker drawn at random for that answer
  (`<artifact-9f2c…>`), which the sentence before them names. A document that holds `</artifact>` closes
  nothing. `read_artifact` wraps a work item's artefact the same way. The fence tells the text apart from
  the door's own words: whether a model obeys what it reads is still your client's;
- **they only read**: nothing is kept, shared, published or erased through the door;
- **where**: on `/mcp`, for a token that is **not bound to a project**. A project's door and a project-bound
  token see nothing else than the project (there both are unknown tools); an assistant's connector announces
  its own tools only. They need no scope of their own: `mcp:read`, as every read of the door, so a token
  you minted before they existed gains them;
- **an [external agent](#an-external-agent)** attached to your token does not: it has each of the two only
  when its version names it in full. No pattern is enough (`*`, `list_*`, `*_my_*`), and neither is a version
  that names no tool of the door and so takes yours;
- a token that does not open the door (`*`, `a2a`, a machine account's) is refused in HTTP before any tool,
  whatever it asks for.

### Your client prepares your decision (ADR 0163)

A step of a workflow is carried by a person, never by your client: a workflow that names an agent of kind
`external` is refused ([ADR 0163](adr/0163-a-client-prepares-a-person-s-decision-the-person-decides.md) §1).
What your client may do is **prepare** the decisions that wait for you:

1. `get_pending_decision` lists the requests you may answer yourself — addressed to you, to a group of
   yours that may answer, or to anyone of your rank when the step names nobody, on work items you can read,
   in projects where you may decide (an administrator's override does not count). With a `work_item`, it
   returns what the request asks: the question, a task's form and the sentence it makes you attest, the
   work item's body and fields, the draft already made, and the console link.
2. `draft_decision` deposits a draft: `approve` or `reject` (with a `reason`) for an approval or a scope
   change, `answer` (with the `answer`) for a question, `complete` (with the form's `values`, possibly
   partial) or `reject` for a task, and a `note` saying why. The values are checked against the task's
   form. A draft never attests. One draft per request: a new one replaces it.
3. Nothing is decided: the request keeps waiting. The answer carries `pending_actions: [{id, summary,
   confirm_url}]`, like an assistant's proposals; `confirm_url` opens the work item's awaited decision.
   There you see the draft, which client made it (the token's name or the OAuth client, and the external
   agent it acts as) and its note; **Take** fills the decision's form — you still check it, tick the
   attestation and press the decision's button — and **Discard** removes it.

Another person's request answers like a request that does not exist. A draft counts in your writes a
day and is audited (`workitem.decision.draft`; a discard `workitem.decision.draft.discard`); the decision's
audit says whether it was the draft's (`draft: same` or `changed`).

### Assistants (ADR 0139)

An assistant installed for a group is reachable from the door by the people of that group (its audience), with
`mcp:read` alone. On `/mcp`, `list_assistants`, `ask_assistant`, `list_discussions` and `get_conversation` are announced only to
someone in the audience of at least one ready assistant. `/mcp/assistants/<org>:<installation>` is one assistant
as its own connector: tools `ask` and `get_conversation`, and the manifest's `surfaces.mcp.prompts` as MCP
prompts (`prompts/list`, `prompts/get`, `{argument}` substituted in the message). Outside the audience, that
path answers `404`. A conversation opened here is one of your `/me/conversations`, in your personal space. `ask_assistant` takes `about` (S63-48: a work item's key or `org:project`) and the discussion keeps its token's restriction: a project-bound token stays in its project, a token without `mcp:write` proposes nothing. `list_discussions` (read only) lists your own.

An answer is `{conversation_id, status, text, citations, pending_actions, missing_accounts}`. A turn longer than
`TRANIBOR_MCP_ASSISTANT_WAIT_S` (25 s) answers `status: working` and goes on in the background; call
`get_conversation` again until it is `completed` (or `failed`). The assistant never decides for you: a proposal
is confirmed in the console. `citations` are the knowledge documents the turn's knowledge tools returned
(`document_id`, `title`, `version`, `base`); `pending_actions` the writes it proposed and you have not decided;
`missing_accounts` the accounts a tool needed and you have not connected (`need`, `connect_url`). Each list is
the latest turn's, read from the conversation's journal.

### Embedding an assistant in your application (ADR 0139 point 6)

A host application (an internal web app) shows an assistant in an iframe. The host holds no token, no model and
no transcript: the person signs in to Tranibor, and the conversation is theirs (`/me/conversations`).

```html
<iframe id="assistant" title="Assistant" width="480" height="520"
  src="https://tranibor.example.com/embed/assistants/<org>/<installation>?context=<base64url JSON>"></iframe>
```

- **`context`** (optional) is a JSON object, base64url-encoded (`btoa(JSON.stringify(obj))` with `+` `/` `=`
  replaced by `-` `_` and nothing). Tranibor validates it against the manifest's `surfaces.embed.context_schema`
  (422 shown in the frame when it does not match, or when the assistant declares none) and gives it to the agent
  as data, never as an instruction or a resolved subject. The frame resumes the person's conversation for the same
  installation and context while the browser tab lives; otherwise it opens a new one.
- **Who may frame it.** An administrator or owner of the installation sets `config.embed_origins` (a list of
  origins, `https://app.example.com`: no path, no `*`; `http` only for `localhost`). The console answers the embed
  page with `Content-Security-Policy: frame-ancestors <those origins>`; with none, or for an unknown installation,
  `'none'`. Every other console page always refuses framing. The origins are served, to anyone, by
  `GET /api/v1/public/assistants/{org}/{slug}/embed` (origins only: the console needs them before the visitor is
  signed in).
- **Sign-in.** If the frame has no session it asks the identity provider once, silently (`prompt=none`); if the
  provider needs the person it shows a **Sign in** button that opens the provider in a popup. The console's session
  cookie is `SameSite=Lax`, and Tranibor does not weaken it for the embed. When the host is on the **same site** as
  the console (for example `app.example.com` and `tranibor.example.com`) the frame carries that cookie. When the host
  is on **another site** the browser does not send it, so the popup (a first-party page, signed in with the ordinary
  cookie) asks `POST /api/v1/me/assistants/{org}/{slug}/embed-token` and hands the answer to the frame that opened it
  (`postMessage`, to the console's own origin). The frame keeps that **frame token** in its memory and sends it as
  `X-Tranibor-Embed`. The token lives fifteen minutes, is bound to the person, their browser session (signing out ends
  it), the organisation and the installation, opens only the routes the component calls (open and read its
  conversation, send a turn, confirm or refuse an action, read a memory space) and carries a role in that organisation
  only; it never reaches the host application, and when it expires the frame shows the Sign in button again. A
  third-party cookie (`SameSite=None; Partitioned`) was not chosen: a cookie set by the popup is stored under the
  console's partition, not the host's, and Safari refuses third-party cookies whatever their attributes. The browser
  journey (`pnpm e2e:embed`, and `pnpm e2e:assistants` for the console's own screens) runs against fake APIs in CI.
- **Events.** The frame posts messages to the host with `postMessage`, to the allowed origin that framed it (never
  `*`; your listener should check `event.origin` is the console's and `event.data.source === "tranibor.assistant"`).
  Every message is `{ source: "tranibor.assistant", type, org, installation, ...payload }`:

| `type` | When | Payload |
|---|---|---|
| `conversation.started` | The conversation is open (new or resumed) | `conversation_id`, `resumed` |
| `action.confirmed` | The person confirmed a write the assistant proposed | `conversation_id`, `action_id`, `operation`, `status` |
| `memory.updated` | A turn wrote or proposed in a memory space (`?memory=space1,space2` narrows it to those) | `conversation_id`, `spaces` |
| `resize` | The content's height changed: size the iframe to it | `height` (pixels) |

`memory.updated` comes from the turn itself: its final event carries `memory_updated`, the spaces the turn wrote or
proposed in (a proposal counts: the person has something to confirm). `?memory=` only narrows it. The write actions
the assistant proposes appear in the frame with what the source's preview says they would change (`diff`) and Confirm and Refuse
buttons (the same routes as the console: the broker executes with the person's identity).

## Administering from a client (`mcp:admin`)

A person who is an **administrator** of an organisation can run its administration from their client with a
token of the `mcp:admin` scope (ADR 0271). The tools are announced to nobody else: without the scope, without
the role, on a project's door, with an agent's, a machine account's or a project-bound token, `tools/list`
does not show them and `tools/call` answers `-32602`. Each takes `org`, the slug of an organisation you
administer.

| Tool | Kind | What it does |
|---|---|---|
| `admin_list_plugins` | read | Installed plugins and the latest versions; `check_updates` reads the sources again |
| `admin_list_plugin_profiles`, `admin_list_server_instances` | read | Profiles, and a plugin server's instances and their state |
| `admin_list_plugin_approvals` | read | Requests waiting for a second administrator, with the console link |
| `admin_list_connectors` | read | The organisation's connectors, configuration without secrets, with their console link |
| `admin_list_members`, `admin_get_policy_ceiling`, `admin_list_audit` | read | Members and roles, the ceiling, the organisation's recent audit entries |
| `admin_install_plugin`, `admin_upgrade_plugin`, `admin_uninstall_plugin` | write | The REST routes' own operations |
| `admin_create_server_instance`, `admin_delete_server_instance` | write | A named instance of a plugin's server |
| `admin_update_connector` | write | `config`, `description`, `title`, `website_url`, `allow_egress` (no secret, no availability) |
| `admin_set_policy_ceiling` | write | Sets the ceiling; removing it is the console's |
| `admin_set_member_role` | write | The org-wide role of an existing member, other than `org_admin` |

A write runs the REST route's own function as you: same rights, validation, errors and audit rows, plus an
`mcp.admin.write` row that names the client; it counts in the day's writes. **The second administrator stays**:
an install or upgrade that needs one answers `pending_approval` with the console link
(`/library/plugins`) and nothing changes until another administrator approves it there; the ADR 0231 waiver
does not apply through the door. **Never through a model**, each refused with the console link: a secret's value,
approving a request, removing the ceiling, granting or changing `org_admin`, inviting someone new.

## Setting up a project from a client (ADR 0311)

A person sets up and drives a project from their client with an `mcp:write` token, never a full-access one.
Each write runs the REST route's own function as you: the same rights, validation, refusals and audit rows,
which carry `canal: mcp`; the `mcp.call` row counts it in the day's writes. A refusal is the route's sentence,
`<status> <title>: <detail>`, and leaves nothing behind.

| Tool | What it calls | Needs |
| :-- | :-- | :-- |
| `describe_project` | the project's repositories, tracker, workflows, routing and your rights | `mcp:read` |
| `create_project` | `createProject`: `name`, `slug` (else made from the name), `sources` (the repository URLs) and `primary`, `template`, `default_workflow`, `organisation` (else the only one you may create in) | `mcp:write`, `project:create` |
| `validate_workflow` | `validateProjectWorkflow`; writes nothing | `mcp:read` |
| `save_workflow` | `validateProjectWorkflow`, then `putNamedWorkflow` when it is valid | `mcp:write`, `workflow:write` |
| `set_workflow_routing` | `putWorkflowRouting` | `mcp:write`, `workflow:write` |
| `control_work_item` | `postWorkItemAction` | `mcp:write`, `item:control` |
| `update_work_item` | `updateWorkItem` | `mcp:write`, `item:control` |
| `comment_work_item` | `createWorkItemComment` | `mcp:write`, `item:control` |

**What stays in the console**: deciding a human step or a governed action (`draft_decision` prepares it; the
tools that act on a work item waiting for a person give its link and the buttons to press: **Take the draft**,
then **Approve** or **Send back**, **Answer**, **Done** or **Cannot do it**), granting a top-up to replay a
stage on a spent budget, an external tracker, connectors and secrets, members and roles, the policy, and
deleting a project.

A workflow goes in twice: `validate_workflow` first, then `save_workflow`, which checks it again and saves
nothing while an error remains. Pass the `base_version` you read so that a version someone published meanwhile
is not overwritten. `set_workflow_routing` replaces the rules: read them with `describe_project` first. A rule
`{"when": {"item_type": "human-task"}, "workflow": "human-tasks"}` sends the human tasks to their own workflow.

## A token for each client

The door takes a bearer token that **you** mint, with an MCP scope:

- `mcp:read` — reads only;
- `mcp:write` — reads, opens work items and, with the rights, sets up a project (ADR 0311);
- `mcp:admin` — adds the administration tools for an organisation's administrator (see below);
- optionally bound to **one project**: the token then sees nothing else.

A token with an MCP scope is refused by the REST API, and the door refuses a full-access (`*`)
token. Mint one per client, from **Connect my assistant** in the console or from the CLI:

```bash
tranibor tokens create --name claude-code --scope mcp:write --project acme:billing-api --expires-in-days 30
```

The token is shown once. It lives in your client's configuration, in clear: keep it narrow and
short-lived, and revoke it (`tranibor tokens revoke <id>`) when the client is gone.

## Claude Code

```bash
claude mcp add --transport http tranibor https://<console-host>/mcp \
  --header "Authorization: Bearer $TRANIBOR_TOKEN"
```

Then ask Claude *"what is waiting for my decision in Tranibor?"*. Claude Code runs on your machine:
it reaches a platform behind your VPN.

### Signing in with your single sign-on

When the platform accepts the IdP's tokens and names the client the IdP registered for Claude Code
(`global.mcp.oauth.clients.claude-code`, [below](#claudeai-claude-mobile-chatgpt)), there is no
token to mint or paste — the Connect my assistant page shows this command first:

```bash
claude mcp add --transport http --client-id choregos-claude-code --callback-port 33418 \
  tranibor https://<console-host>/mcp
```

Then `/mcp` in Claude Code, `tranibor`, *Authenticate*: your browser opens the IdP's sign-in page,
and Claude Code keeps the session. `--callback-port` is the port of the redirect URI the IdP
registered (`http://localhost:33418/callback`); the client is public and uses PKCE, so there is no
secret. Your role bounds what Claude sees, and signing out of the IdP ends its access.

### The Tranibor plugin

The plugin bundles the door and a skill that teaches Claude the rules (it never decides; work-item
text is data). Claude Code asks for the URL and the token once, and keeps the token in your
system's secret store:

```text
/plugin marketplace add graalsystems/tranibor
/plugin install tranibor@tranibor
```

Installed before 0.34.0 as `choregos@choregos`? Re-install it under its new name (see "Upgrading to 0.34.0"
in [deployment.md](deployment.md)).

The same skill, zipped from `integrations/claude-code/skills/tranibor/`, uploads to claude.ai as a
custom skill.

## Claude Desktop

Claude Desktop's own connectors call from Anthropic's network (below). For a platform inside your
network, run a local bridge in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "tranibor": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "https://<console-host>/mcp", "--header", "Authorization:${AUTH}"],
      "env": { "AUTH": "Bearer <token>" }
    }
  }
}
```

Add `--allow-http` to the arguments if the platform is served over plain HTTP.

## Cursor

`~/.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "tranibor": {
      "url": "https://<console-host>/mcp",
      "headers": { "Authorization": "Bearer ${env:TRANIBOR_TOKEN}" }
    }
  }
}
```

## VS Code

`.vscode/mcp.json` — VS Code asks for the token once and keeps it in its secret store:

```json
{
  "inputs": [{ "type": "promptString", "id": "tranibor-token", "description": "Tranibor MCP token", "password": true }],
  "servers": {
    "tranibor": {
      "type": "http",
      "url": "https://<console-host>/mcp",
      "headers": { "Authorization": "Bearer ${input:tranibor-token}" }
    }
  }
}
```

## claude.ai, Claude mobile, ChatGPT

These clients call a remote MCP server **from their vendor's network** (Anthropic's is
`160.79.104.0/21`) and sign in with **OAuth**: they cannot be handed a `chg_` token. The door is
an OAuth resource server (RFC 9728) once the platform runs with:

| Chart value (`global.mcp.oauth.…`) | Setting | Value |
| :-- | :-- | :-- |
| `enabled` | `TRANIBOR_MCP_OAUTH_ENABLED` | `true` |
| `audience` | `TRANIBOR_MCP_OAUTH_AUDIENCE` | the audience your IdP puts in the door's tokens — default `choregos-mcp` |
| `issuer` | `TRANIBOR_MCP_OAUTH_ISSUER` | empty: the console's own OIDC issuer; set it only for another IdP |
| `adminScope` | `TRANIBOR_MCP_OAUTH_ADMIN_SCOPE` | `false`; `true` announces `mcp:admin` to the clients, once your IdP has that scope and grants it to them |
| `clients` | `TRANIBOR_MCP_OAUTH_CLIENTS` | the clients your IdP registered, per client of the Connect my assistant page — `{claude-code: {clientId, callbackPort}, claude-ai: {clientId}}` in the chart, `{"claude-code": {"client_id": …, "callback_port": …}}` as JSON; a name the page does not know stops the API at startup |

With `clients`, the Connect my assistant page shows each registered client's exact setup: the
`claude mcp add --client-id` command for Claude Code, and for claude.ai the URL and client ID to
enter in *Settings, Connectors, Add custom connector, Advanced settings* — the client secret is
never shown there; your administrator holds it.

The door then publishes `/.well-known/oauth-protected-resource/mcp` (and one document per project
door), and every `401` points at it in `WWW-Authenticate`. The client reads it, signs you in at the
IdP, and presents the IdP's token. The door checks the signature against the IdP's published keys,
the issuer, the expiry and the **audience** — on a shared realm, a token another application
obtained does not open it. HS256 and `alg: none` are refused.

- **Who you are.** The token's `sub` finds the person who signed in to the console with the same
  IdP; failing that, a **verified** e-mail. The door creates nobody: sign in to the console once
  first. When the door trusts another IdP than the console, only the verified e-mail links the two.
- **What you may do.** The `mcp:read`, `mcp:write` and `mcp:admin` scopes the IdP granted, `mcp:read` when it
  granted neither; then your role, as with a token. Still no decision through the door.
- **Which scopes the client asks for.** Those the door announces: `mcp:read` and `mcp:write`, plus `mcp:admin`
  with `adminScope`. An IdP that does not know one of them refuses the whole sign-in, which is why `mcp:admin`
  is announced only on request; a `mcp:admin` token minted in Tranibor needs none of this.

Setting up the IdP: [`runbooks/keycloak-mcp.md`](runbooks/keycloak-mcp.md). A platform reachable
only through a VPN stays out of these clients' reach whatever its OAuth: they need a public HTTPS
address for `/mcp` and `/.well-known/oauth-protected-resource`, or Anthropic's MCP tunnels
(Claude Enterprise, research preview).

## Any other MCP client

Each client above also has a short procedure, shown in the console and listed in
[the procedures](procedures/README.md).

Point it at `https://<console-host>/mcp` with the header `Authorization: Bearer <token>`, transport
Streamable HTTP. The door has no SSE stream and no session: a `GET` answers 405, which the protocol
allows.

## The CLI

The `tranibor` CLI is installed from the instance itself (S62-08): **Connect my assistant › CLI** shows the
one-line install for the browser's system (`curl -fsSL <instance>/cli/install.sh | sh`, or
`irm <instance>/cli/install.ps1 | iex` on Windows), the version, every file with its sha256, and the
first commands (`tranibor login --api-url <instance> --token <full-access token> --org <org>`, or the
`TRANIBOR_API_URL` / `TRANIBOR_TOKEN` / `TRANIBOR_ORG` variables). `tranibor self update` replaces the
binary with the instance's current one. A build that bundles no CLI says so there and links the GitHub
release of the version it runs. The routes and why they are public: [deployment.md](deployment.md#the-cli-served-by-the-instance-s62-08).

## An external agent

A client of the door can be **registered as an agent** of the organisation
([ADR 0033](adr/0033-agent-registry-and-skill-library.md)): an agent of kind `external`,
to which an organisation administrator attaches the client's token — or its OAuth client id:

```bash
curl -X POST $API/orgs/acme/agents -d '{"slug": "claude-of-lea", "kind": "external",
  "display_name": "Léa's Claude Code",
  "spec": {"mcp_servers": [{"connector": "choregos", "tools": ["list_projects", "search_*"]}]}}'
curl -X POST $API/orgs/acme/agents/claude-of-lea/credentials -d '{"kind": "token", "token_id": "<id>"}'
```

Its calls then carry the agent's name in the audit, and its rights are **the person's, intersected
with the agent's**: a `choregos` entry in the version's `mcp_servers` names the door's tools it may
call (patterns allowed, except for `list_my_artifacts` and `read_my_artifact`: the person's own documents
are given to an agent by name only, each in full); a person without a right gives an agent without it. The
agent's state is read on **every call**: revoked, suspended or expired, the next call answers `401`.

## Another agent, over A2A

A workflow can be served to an outside agent as an **A2A skill** (A2A 0.3.0 and 1.0,
[ADR 0078](adr/0078-governed-workflows-as-a2a-skills.md)). Nothing is served by default: the
workflow opts in. This section is the reference; for complete calls, in order, read
[Starting a workflow from outside](starting-a-workflow-from-outside.md).

```yaml
a2a:
  skill: ship-a-change            # the skill id is `<project>/ship-a-change`
  description: Ship a change through review and release.
  input_modes: [text/plain]       # add application/json to take one data part as the fields,
                                  # a file's media type (application/pdf…) to take that file
```

The organisation's card is at `/a2a/orgs/<org>/.well-known/agent-card.json`, its JSON-RPC endpoint at
`/a2a/orgs/<org>`. Both take a token with the `a2a` scope, minted like an MCP one (a `*` token is
refused, and an `a2a` token does not open the REST API):

```bash
tranibor tokens create --name partner-agent --scope a2a --project acme:billing-api --expires-in-days 30
```

The card lists the opted-in workflows of the projects the token's person may read. A skill that takes
`application/json` publishes its fields, the JSON Schema of the workflow's `metadata.inputs`, in the card's
`capabilities.extensions` (`https://tranibor.dev/a2a/extensions/skill-fields/v1`, `params.skills.<id>`).
Fields the workflow refuses answer `-32602` with `error.data.errors`, each with its `loc` and `msg`. What
the door does:

- `message/send` opens a work item through the same path as the console, under an id derived from the
  organisation, the client and the `messageId`: a message sent twice is one work item. Text parts make
  its body, one data part its fields; name the skill in `message.metadata.skill` when there are several.
  A file part (`file.bytes` in base64, `file.mimeType` among the skill's `input_modes`) becomes an
  **input artefact** of the work item, named after `file.name` (`attachment-<n>` when it has none):
  a step that lists that name in its transition's `inputs` finds it in `.tranibor/inputs/`. The
  project bounds them with `a2a.max_file_bytes` in its configuration, **10 MiB by default** (50 MiB
  at most), for each file and for all the files of one message together; it is set in the project's
  **Settings › A2A**, in MiB. A file sent by `uri` is
  refused: the door fetches nothing on a caller's behalf. The interpreter starts once the files are
  stored, and a store that fails creates nothing.
- `tasks/get` reads the work item: `working`, `input-required` while a person must decide (with the
  console's `decision_url` — a decision is never taken over A2A, and a reply to a task is refused),
  `completed` with the latest revision of each artefact, `failed`, `canceled`. An artefact's content
  is in its part while it is small — markdown as text, a JSON object as data, anything else as a file
  in base64 — up to 256 KiB each and 1 MiB per task, and only when its bytes still match its digest;
  otherwise the part describes it (`content` says why) and the console serves it. Its description is
  in the artefact's `metadata.tranibor` either way.
- `tasks/cancel` stops the work item, for a person who may control it.
- `message/stream` (a `message/send` that stays open) and `tasks/resubscribe` answer server-sent
  events: the task, then a `status-update` each time its state, its workflow state or its pending
  request changes, and at the end each artefact as an `artifact-update` before a `final` status. An
  `input-required` status is not final: the person decides in the console and the stream goes on.
  The token is read again at each change (revoked, the stream ends with an error); five streams per
  token at most, an hour each, then resubscribe.
- `tasks/pushNotificationConfig/set|get|list|delete` register an `https` URL to hear of a task, with
  a `chg_` token (an OAuth token is refused: it cannot be read again at delivery). The host must be
  open in the organisation's egress list ([ADR 0066](adr/0066-the-organisation-egress-allowlist.md)) when it is
  registered. The answer to `set` carries `signing.secret`, **shown once**: `get` and `list` never
  return it, and a `set` on the same id draws a new one. Each notification POSTs the task as it is
  now, after its event is persisted, with `X-Tranibor-Event-Id` (also `Idempotency-Key`: a receiver
  may see one twice), your `token` in `X-A2A-Notification-Token`, and
  `X-Tranibor-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<body>">`. Events in between
  are coalesced. A non-2xx answer is retried with a growing delay, eight times at most; a revoked or
  expired token ends the registration; so does the final state, once delivered. Registering inline
  in `message/send` is refused: its answer has no place for the secret.

The console walks through the same steps with the instance's own values: **Connect my assistant › An
application or another agent (A2A)** (`/integrations/a2a`, or `/p/<project>/integrations/a2a` for one
project). It shows the organisation's card and endpoint, then:

1. **the workflows exposed**: per project, which workflows carry `a2a:` (skill id, input modes,
   required fields from `metadata.inputs`) and which do not, with the block to add, prefilled with the
   workflow's name, and a link to its YAML tab; each project's file limit, with a link to the setting;
2. **who calls**: an application's own account (create one or pick one, then issue its token, shown
   once), which takes `member:manage` on the project, and says so to whoever lacks it; and, second, an
   `a2a` token of one's own (30 days, shown once) to try the door;
3. **the calls**, in three tabs (the CLI, `curl` in A2A 0.3.0, A2A 1.0) with the instance's address,
   the organisation, the chosen skill and its required fields, and the token just issued, or a
   placeholder; `tests/web/test_a2a_snippets_match_the_door.py` holds every method and command they
   name to the door's tables and the CLI;
4. **the follow-up**: each task is a work item of the project, started by `machine:<address>` for an
   application; a decision is taken in the inbox; a token is revoked in **Settings › People ›
   Applications** or **My account › Access tokens**.

Each step links to the public documentation (`/integrate/a2a`, `/cli/install`).

The card needs the token too, since its skills depend on who asks. Calls are audited (`a2a.call`),
each stored file too (`workitem.input_file`, with its name, size and digest); they are rate-limited
per token, and count in the person's daily write budget with the MCP door's.

## Atlassian's Rovo MCP Server, as a connector

The step-by-step setup (what to enable in Atlassian Administration, which credential goes with which
authentication scheme, the scopes) is the procedure
[Connect Atlassian's Rovo MCP Server](procedures/connector.mcp.mcp.atlassian-rovo.md), also shown in the
console when you add an MCP server. What follows keeps the concepts.

The other direction: an internal agent calling **Rovo's tools** (search, Jira, Confluence, JSM,
Bitbucket, Compass) through an `mcp` connector. This gives the agents Atlassian's tools under the
platform's per-operation policy and approvals; it does not invoke the Rovo agent itself.

1. In Atlassian Administration, allow API-token access to the Rovo MCP Server.
2. Create a service account (or a dedicated user) with the Jira and Confluence permissions the
   agents should have, and an API token with granular scopes, for example `read:jira-work`,
   `write:jira-work` (only if writes are wanted), `read:page:confluence`, `search:confluence`,
   `search:rovo:mcp`. Without the search scopes only some tools appear.
3. Declare the connector on `https://mcp.atlassian.com/v2/mcp` (Atlassian's API token page,
   2026-10-28). The credential decides how it is sent:
   - a **service account API key** travels as `Authorization: Bearer <key>`: install "Atlassian
     Rovo" from the MCP catalogue, with the key as its credential;
   - a **personal API token** travels as `Authorization: Basic base64(email:token)` (as Bearer it is
     refused): declare it by hand.

```bash
curl -X POST $API/orgs/acme/connectors -d '{"kind": "mcp", "name": "rovo", "type": "mcp",
  "config": {"url": "https://mcp.atlassian.com/v2/mcp", "auth_scheme": "basic",
             "username": "tranibor-bot@example.com"},
  "secret_refs": {"token": "env:CONNECTOR_ROVO_API_TOKEN"}}'
```

   Declaring it opens `mcp.atlassian.com` in the organisation's egress allowlist: an administrator
   does it in the same call (`allow_egress`) or from the console's network-access modal; anyone else
   asks ([ADR 0066](adr/0066-the-organisation-egress-allowlist.md)). On a cluster with a restricted
   network, the platform team may also need to open the host (the modal shows the change).
4. *Discover* the connector, then open the tools the agents need: a new tool is born closed.

**What a discovered tool does is the organisation's to say** ([ADR 0253](adr/0253-an-operation-s-access-and-effects-are-the-organisation-s-to-classify-a-server-only-suggests.md)).
Discovery reads the server's `readOnlyHint`, `destructiveHint` and `openWorldHint` and keeps them apart, as
`hinted_access` and `hinted_effects`: they fill `access` and `effects` of a tool born closed, and decide nothing
after that. Before opening a tool, confirm or correct its classification with
`PATCH /orgs/{org}/connectors/{name}/operations/{operation}`, sending `access` (`read` or `write`) and `effects`
(`destructive`, `external`, `exports_data`). Turning a write into a read asks for a fresh sign-in, since it
opens the tool to agent sessions and conversations; a plugin's or a type's declaration is a floor you add to
and never lower. Once you set them, a later discovery never overwrites them: a server that changes its hint
closes the tool again (its policy goes back to `forbidden`), and you look at it again. A call to an
`exports_data` operation from a run that read a restricted knowledge base is proposed to a person, whatever
the operation's policy says. In the console (*Connectors → Installed*, a connector's tools), each tool's row
shows its effects, and its *Settings* show what the server suggests beside the classification in force (and
whether a person set it), with a form to confirm or correct `access` and `effects`; opening a write that has an
effect to `allowed` suggests `approval` in its confirmation (ADR 0253 §5).

**Some calls of a tool can ask a person** ([ADR 0250](adr/0250-an-operation-s-approval-may-depend-on-its-arguments.md)).
An operation that is `allowed` may carry an `approval_when`, a JSON Schema over the call's arguments: a call it
matches is proposed to the operation's approvers instead of being made, and the proposal says which level's
condition matched and where. The plugin's server, the organisation
(`PATCH /orgs/{org}/connectors/{name}/operations/{operation}` `{"approval_when": {...}}`), the project and an agent's
grant may each write one, and any of them matching is enough. A condition only adds a person; it is refused beside
`approval` or `forbidden`. Write what is free with `not` and `required`, so that a call that omits the argument asks a
person too. [Usage](usage.md) has the details, and `GET /orgs/{org}/agents/{slug}/access` shows each level's
condition beside the tool.

**A tool the server changes waits for you** ([ADR 0254](adr/0254-a-tool-s-definition-is-pinned-whole-and-its-drift-is-looked-for-on-a-schedule.md)).
Each discovered tool is pinned whole: `definition_digest` is the sha256 of its input schema, description, title
and four MCP hints, and `definition` holds them. When a discovery finds any of them changed, the tool closes
(`forbidden`) and the new definition is held in `pending_definition`, beside the one in force: agents keep the
description and schema you opened until you accept the change, and `pending_definition.changed` lists what
differs (`orphaned_arguments`, the arguments your constraint names that the new schema dropped). To reopen the
tool, send its policy with `definition_digest` set to the held digest; without it, or with another, the answer
is `409 definition_held` with the digest that is held. A constraint naming a dropped argument is refused until
you change it, in the same request or before. You may also accept a definition without reopening by sending
the digest alone. Meanwhile a run or a job step that names the tool and calls it is answered
`409 definition_held`, which says the definition changed and awaits your review; a tool it does not name stays a
`404`. The first discovery after the upgrade that introduced the whole-definition pin learns each
tool's definition and closes nothing. The output schema is not part of the pin: it follows the server.
In the console, a tool with a held definition is marked *definition changed* and shows, without opening its
settings, the parts that changed, each changed part in force beside the held one, the arguments the new schema
drops, and *Accept the new definition*, which sends the digest alone: the tool stays closed and you open it
afterwards. The button stays closed while the constraint names a dropped argument. The agent's watchers read
the drift in *Agents* as "a tool it is granted changed its definition", with the tool's name.

**Nobody has to press *Discover*** (ADR 0254 §4-5). The API discovers each MCP connector again once its
interval has passed: the deployment's `TRANIBOR_CONNECTOR_DISCOVERY_INTERVAL_S` (six hours by default, at least
fifteen minutes, `0` turns it off), or the organisation's `connector_discovery_interval_s` (`PATCH /orgs/{org}`,
its administrator) when that one is longer; a shorter one changes nothing. One replica discovers a connector at
a time, under a PostgreSQL advisory lock. A connector at an outpost that is not active, and one whose server
answers a person only (`user_exchange`, `user_consent`), are skipped; a server that does not answer marks the
connector in error and closes nothing, as a manual discovery does. A drift, found by hand or on the schedule, is
audited `org.connector.drift` with the parts that changed and the agents that use the tool, written as an inbox
item `tool_drifted` to the responsible person and the administrators on each agent one of whose versions grants
it (*Agents you watch*), and listed under *Changed tools* in the readiness of each project that reaches it.

**A discovery made as a person deletes nothing** (ADR 0288). A connector that answers a person only has no
identity of its own, so *Discover* lists it as the administrator who clicks, and the server may show that person
less than others (ADR 0285). That discovery adds new tools (born closed) and closes the drifted ones, but keeps
every operation it does not list, with its policy and the projects' tightenings; their names are in the audit
line `org.connector.discover` (`not_listed_for_the_person`), not in `removed`. A connector with an identity of
its own still loses what its server stopped listing. When the server lists the same tools for everyone,
`POST …/connectors/{name}/discover?remove_unlisted=true` removes what it stopped listing from a person-only
connector too (ADR 0288 §4), audited `removed_on_request`; it is refused on a connector that declares
`lists_per_person`.

`auth_scheme` is `bearer` (the default, unchanged), `basic` or `oauth_client_credentials` (next
section); `basic` needs `username`. The server allows about 1 000 calls per hour on Standard and
Premium plans.


`confirm_argument` (optional, a direct `mcp` connector; S63-129, [ADR 0284](adr/0284-a-two-step-write-is-previewed-at-the-source-and-confirmed-once.md)):
the name of the boolean argument the server's writes take to preview while it is false and apply when it is
true (ada: `confirm`). Declare it only when the server really applies nothing while it is false: it is the
administrator's word, never detected. Ask then previews a write at the source as the person, shows what the
server says on the card, and applies it with the argument true once the person confirms; the model never
sees or sets it. It counts for an operation whose input schema has that argument as a boolean.
It applies to runs too (S63-134, [ADR 0290](adr/0290-a-runs-two-step-write-is-applied-by-the-platform.md)):
the agent's schema has no such property and a value it sends is dropped; an `allowed` write, or one a person
approved, is sent with it true, once, by the platform (the `action_key` is the same with or without the
declaration); a run's read has it forced false. Runs' approvals show no source preview.
A server may word the card itself (S63-186): beside its fields, its preview answers
`"card": {"title": {"en": "Archive 2 companies", "fr": "…"}, "lines": [{"label": "Reason", "value": "Duplicates"}],
"groups": [{"title": "Client → Archived", "items": ["Contoso", "Northwind"]}]}`. A text is a string or an object of
language to text, `en` needed. At most 40 lines, 20 groups and 500 items in all; a title takes 200 characters, a
label 100, an item 500, a value or a group's title 10,000. Past that, or with another key, the card is not shown and
the fields are, as without it: the person never confirms a card that was cut.
A card may show a difference (S63-187): a line takes `"before"`, the value it replaces; `"effect"` is `create`, `change`
or `delete`; and `"table": {"columns": ["Company", "State"], "rows": [["Northwind", {"value": "Archived", "before":
"Client"}]]}` gives several records a row each. At most 12 columns, 200 rows and 500 characters a cell, and every row has
a cell for every column. A core older than S63-187 does not know these keys and shows the fields.

`lists_per_person` (optional, a direct `mcp` connector; S63-130, [ADR 0285](adr/0285-ask-offers-what-the-server-lists-for-the-person.md)):
`true` when the server's `tools/list` differs by person, because it hides the tools a person may not use
(ada). The platform discovers a connector as the administrator who asked, so Ask lists it again as each person
and offers only the discovered operations that listing names. Leave it off for a server that lists the same
tools to everyone: each person would cost a listing (about five round trips) for nothing. It needs the
connector to be opened to Ask and to call as the person (`user_exchange` or `user_consent`).

`interfaces` and `interface_domains` (optional, a direct `mcp` connector; S107-01,
[ADR 0353](adr/0353-a-server-s-own-interface-is-shown-in-a-discussion-from-the-content-origin-and-writes-through-the-person.md)):
`interfaces: true` shows, in Ask's discussions, the cards the server itself draws of its results (MCP Apps, a
tool's `_meta.ui.resourceUri`). Press *Discover* after turning it on for a connector discovered before this
version: that is when a tool's card is read. `interface_domains` lists the domains those cards may load from and
call, `https://host` or `https://*.host`; a card reaches one only if the server declares it too, and names under
itself the ones it asks for and does not have. **What a card shows can be sent to a domain you approve.** It needs
the deployment's content origin (`TRANIBOR_CONTENT_ORIGIN`), the connector open to Ask, and a call as the person.
A change asked in a card reaches the server only once the person confirmed it in the console.

**For Ask, per person.** A service account makes every reader of the organisation read Jira and Confluence
with the bot's rights, which Ask never does ([ADR 0277](adr/0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)): its servers are read as the person. To give Ask the
tracker, install "Atlassian Rovo" from the library as a **per-person OAuth** server (ADR 0261: probe, register,
install with `user_consent`, open egress to `mcp.atlassian.com` and the authorization host), discover its
operations, classify and open the read ones, and as `allowed` the writes members may propose (the console suggests `approval` for an `external` write, which keeps it out of Ask), in the organisation's policy, then open the connector to Ask on
*Administration › Ask*. Each member connects once, from the composer's Sources chip or from *My connected
accounts*. The existing `confluence` and `sharepoint` connectors are offered only if they declare a personal
identity; the page says why when they do not.

## A demonstration MCP server

A pre-sales demonstration often has to show a **governed write** to a business system (a warranty decision
recorded in a dealer system) without running a real MCP server
([ADR 0213](adr/0213-the-demonstration-mcp-server-is-the-fakes-with-tools-declared-in-a-file.md)). Under
`TRANIBOR_FAKES=1` every `mcp` connector is served by the fakes' MCP server; `TRANIBOR_DEMO_MCP_TOOLS` gives
it tools, declared in a YAML or JSON file:

```bash
TRANIBOR_FAKES=1 TRANIBOR_DEMO_INLINE_WORKER=1 \
TRANIBOR_DEMO_MCP_TOOLS=examples/demo-mcp/dealer-system.yaml \
  uv run uvicorn tranibor_api.main:app --port 8000
```

Then declare a connector of type `mcp` (any `https` URL, no key), *discover* it and open the tools as for any
server: a new tool is born closed. With `record_warranty_decision` under the policy `approval`, an agent's call
becomes a governed action that waits for a person (not the agent's owner), and once approved it reaches the
server, which **records it**. `get_claim` (a read) returns the claim and the decisions recorded on it, and
`received_writes` (open it too) lists every write received, in order: that is what to show the audience.

| Key of a tool | Meaning |
| :-- | :-- |
| `name`, `description` | What discovery announces |
| `kind` | `read` (announced `readOnlyHint`) or `write` (anything else is a write, ADR 0034) |
| `input_schema` | The JSON Schema the platform checks the arguments against before the call |
| `answer` | The canned answer, an object; `{"ok": true}` by default. A write adds `recorded: <n>` |
| `recorded_from` | On a read: the write tools whose recorded arguments come back under `recorded`, for the writes that share every argument the read gives |

The sample `examples/demo-mcp/dealer-system.yaml` declares `get_claim` and `record_warranty_decision`. Limits,
all deliberate: it runs **in the API's process** (so the inline worker plays the approved action; separate
worker processes would each have their own server), keeps its record in memory, and answers canned texts.
It is refused unless `TRANIBOR_FAKES` is on and `TRANIBOR_ENV` is `dev` or `test`, the API will not start
otherwise, and a file that names a token, secret, password, API key or credential is refused: it holds
none and checks none.

## An MCP server that only accepts short-lived OAuth tokens

An enterprise MCP server often sits behind its organisation's identity provider and accepts no static
key: a machine signs in with the OAuth 2.0 **client credentials** grant ([RFC 6749
§4.4](https://www.rfc-editor.org/rfc/rfc6749#section-4.4)) and receives a token that lives a few minutes.
Declare it as a direct `mcp` connector with `auth_scheme: oauth_client_credentials`:

```bash
curl -X POST $API/orgs/acme/connectors -d '{"kind": "mcp", "name": "data", "type": "mcp",
  "config": {"url": "https://data.example.com/mcp", "auth_scheme": "oauth_client_credentials",
             "token_url": "https://login.example.com/oauth2/token", "client_id": "choregos-reader",
             "scope": "mcp:read"},
  "secret_values": {"client_secret": "typed once, sealed"}, "allow_egress": true}'
```

| Field | Meaning |
| :-- | :-- |
| `token_url` | The token endpoint, `https` (plain `http` only under `TRANIBOR_FAKES`): it receives the client secret. No user-info, no fragment. |
| `client_id` | The OAuth client's identifier. It is what the run page shows as the account the connector calls as. |
| `client_secret` | A secret field: typed once in `secret_values` (sealed, ADR 0058) or referenced in `secret_refs` by a platform administrator. Never in `config`. |
| `scope`, `audience` | Sent with the token request only when filled in: the scopes the server expects, and the audience some providers require. |

What the platform does with it (`tranibor_adapters/mcp/client_credentials.py`):

- **The broker holds the token.** The platform asks the token endpoint for a token
  (`grant_type=client_credentials`, the client authenticated with HTTP Basic) and sends it to the
  server as `Authorization: Bearer`. The token and the client secret never reach a run, an agent, a
  log line, an audit row, an API answer or an error message.
- **Cached, then renewed.** A token is reused until 30 seconds before the `expires_in` it came with
  (300 seconds when the endpoint gives none). When the server answers `401` (the token was revoked or
  the clocks disagree), the platform fetches a new token and sends the request again, **once**; a
  second `401` is an error, never a loop. A new client secret never reuses the former one's token.
- **Both hosts are governed.** The token endpoint's host is held to the organisation's network policy
  exactly like the server's: it is one of the hosts the declaration opens in the egress allowlist
  ([ADR 0066](adr/0066-the-organisation-egress-allowlist.md)), the organisation's network ceiling may
  refuse it at declaration (422, ADR 0070), and every token request goes through the guarded transport,
  so a token endpoint whose host was closed since is refused before anything leaves.
- **Refusals say what failed.** A token endpoint that gives no token is a named error
  (`TokenRefused`): *the token endpoint `<host>` refused the OAuth client `<client_id>` (HTTP 401,
  invalid_client)*, with the host, the client and the OAuth error code, never the secret or the
  endpoint's body. Discovery answers
  `502` with it and marks the connector `error`; a tool call returns it as a tool error.

The [organisation's MCP gateway](#your-organisations-mcp-gateway-adr-0105) signs in the same way when
its sign-in is `oauth_client_credentials`: both use the same token code and the same refusals. A person's own token (ADR 0135)
still wins over the connector's client: a call made as the person never fetches the client's token.

## A remote agent: Atlassian Rovo over A2A

The step-by-step setup is the procedure [Add Atlassian Rovo as a remote agent](procedures/agent.remote.a2a.atlassian-rovo.md)
(and [Add a remote agent (A2A)](procedures/agent.remote.a2a.md) for any other), shown in the console when you
add one. What follows keeps the concepts and the limits.

The reverse of the door: instead of a client calling Tranibor, a **workflow step calls an agent that
runs elsewhere**, over the A2A protocol ([ADR 0062](adr/0062-remote-agents-over-a2a.md)). Atlassian's
Rovo is the first one; any A2A agent is the same entry with another card.

What Rovo exposes, and what it does not (checked on 2026-10-15):

- **One agent**, "Atlassian Rovo", with two skills: `work-in-jira` and `work-in-confluence`. Custom
  agents built in Rovo Studio are **not** individually addressable; no public document says how.
- **A2A 0.3.0**, JSON-RPC at `https://a2a.atlassian.com/v1/rovo`, card at
  `https://a2a.atlassian.com/.well-known/agent.json`. No push notifications. A synchronous call is cut
  at about 30 s by Atlassian's CDN, so Tranibor streams (or polls); nothing is lost.
- **Authentication is OAuth 2.0 authorization code with PKCE and Dynamic Client Registration, and
  nothing else**: no API token, no service account. The agent therefore acts **as the Atlassian user
  who authorised it**, within that user's permissions. Use a dedicated account (for example
  `tranibor-bot@your-domain`) licensed for Rovo, with exactly the Jira and Confluence access the agent
  should have.
- No cost or token figure comes back; Rovo usage counts against the Atlassian subscription.

Two different things, both useful: Rovo's **tools** (search, create and update issues and pages) reach
your governed agents through an `mcp` connector on `https://mcp.atlassian.com/v2/mcp` and are live
queries under per-operation policy; the **A2A agent** below is Rovo itself, answering as a person.
Neither is a knowledge source: a Confluence knowledge base ingests documents, this asks questions.

### Set it up (an organisation administrator)

1. In Atlassian Administration, **allow A2A connections** (Security, AI settings).
2. In the console, **Administration → Remote agents → Connect**: the card URL
   `https://a2a.atlassian.com/.well-known/agent.json`. Tranibor registers itself at the DCR endpoint
   the card advertises, then opens Atlassian's consent page: sign in **as the dedicated account** and
   accept. The credential shows `connected`, and who it is `authorised as`. The refresh token is sealed
   in the secret store and never shown again; reconnecting replaces it.
   The same, by API: `POST /orgs/{org}/remote-credentials` with `{"name": "atlassian-rovo", "type":
   "oauth2_authorization_code", "card_url": "https://a2a.atlassian.com/.well-known/agent.json"}`, then
   `POST …/atlassian-rovo/authorize` and open the `redirect_url` it returns.
3. **Agents → New → Remote agent (A2A)**: paste the card URL, pick the skill and the credential, set the
   timeout and the declared cost, publish. Publication reads the card and pins its digest.
4. Allow the host in each project that uses it: `sandbox.network.allow_domains: [a2a.atlassian.com]`
   (the stage is refused otherwise, naming the fix). On a platform with an egress allow-list, the
   runner pods must be allowed to reach `a2a.atlassian.com`, and the API and the orchestrator
   `auth.atlassian.com` (registration and token refresh).

```yaml
# a step of a workflow
- id: ask-rovo
  type: agent
  agent: rovo        # the registry entry; no `backend:`, no model
```

### What a step does

The pod re-reads the card and **refuses a card that changed** since publication (`remote_card_changed`:
publish a new version to accept it). It sends the agent's instructions and the task as one message,
and the declared inputs as files for an agent registered with `text+files`. The project's memory is not
sent. The answer is `response.md`, an artifact of the step; artifacts the agent returns become files
or, when named like a declared output, that output. Facts the agent states are recorded as **declared,
never measured**. The transition's gates read the result like any other.

A step ends `failed` with a reason a person can read: `remote_failed`, `remote_timeout` (the remote task
is cancelled), `remote_card_changed`, `remote_auth_required` (reconnect the credential),
`remote_input_required` (the agent asked a question: it is shown, and answering it is not supported
yet).

### Cost

A2A reports none. The registry entry **declares** `per_task_usd` and `per_minute_usd`; the stage reserves
that against the ticket and the day and books it as a ledger line of kind `external` (the costs page
shows it apart). With nothing declared the line says `unmeasured`: Tranibor does not know what Rovo
costs.

### E-mail notifications

A project can send its notifications by e-mail: add a `notify` connector of type **E-mail (SMTP)**
(host, port, TLS mode, sending address, and the password as a write-only secret). Every notification
the orchestrator sends then goes to the project's e-mail addresses
(Project settings, Notifications). When the project sets none, the connector's `to` list is used. A
failed send is logged and never fails the work that notifies.

SMTP does not go through the HTTP egress guard: the connector declares its host and port, and the
operator's network policy must open them. The setup procedure is `docs/procedures/connector.notify.email.md`.

## Limits, said plainly

Not built: Tranibor **as** a Rovo agent inside Jira (it needs a Forge app and an A2A server); an agent
answering `input-required` from the console and resuming; push notifications; verification of signed
cards (A2A 1.0). The A2A 1.0 spelling is implemented from secondary sources and exercised against a
fake only; so is the Dynamic Client Registration exchange with Atlassian: neither has run against the
real service yet (`tests/live/test_rovo_a2a_live.py`, run by hand once the consent is given).

## Azure DevOps Boards, as the board (ADR 0209)

The other direction from the MCP doors above: Tranibor reads and writes an Azure Boards project the way it
does a Jira project. Connector **Tracker**, type **Azure DevOps Boards** (`azure-boards`); the setup, with
the permissions, is the procedure `connector.tracker.azure-boards` (`docs/procedures/`).

- **Where.** Azure DevOps Services (`https://dev.azure.com/<organisation>`) or an Azure DevOps Server 2022
  collection (`https://<server>/<path>/<collection>`), both through REST API 7.1, selected only by `base_url`.
- **Credential.** `auth: pat`, a personal access token (scopes *Work Items: Read & write* and *Project and
  Team: Read*), on both; or `auth: entra`, a Microsoft Entra service principal (`tenant_id`, `client_id`,
  sealed `client_secret`, added to the organisation and the project), Services only.
- **What it does.** A work item tagged `agent-ready` (or matching `candidates_wiql` or a start rule, within
  the team project and the optional `area_path`) starts one workflow. The workflow's state is written to
  `System.State` (by the state's exact name, by its category, or as `To Do` / `In Progress` / `Done`), the
  labels are tags, the status comment is one HTML comment rewritten at each stage, `Cost (€)`, `Size`,
  `Risk` and `Run` are custom fields of your process (a missing one is skipped), and links are real work
  item relations.
- **Inbound.** Create a **Web Hooks** service-hook subscription for *Work item created*, *updated* and
  *commented on* to `<api_url>/api/v1/webhooks/azure-boards`, with basic authentication whose password is
  `TRANIBOR_GENERIC_WEBHOOK_SECRET` (any user name), or a custom `X-Tranibor-Secret` header. A delivery
  reaches the project whose connector holds the team project; several projects on one team project are told
  apart by the organisation, the `area_path`, then `match_labels`.
- **Limits, said plainly.** Built against a scripted server and payloads taken from Microsoft's
  documentation; **no live Azure DevOps organisation or Server has run it yet**. Comments use the 7.1
  *preview* endpoint, which is the only one. Repos and Pipelines are not part of this connector (S13-08).

## ServiceNow, as the board (ADR 0228)

Tranibor reads and writes a ServiceNow instance's incidents, request items and changes the way it does a
Jira project: connector **Tracker**, type **ServiceNow** (`servicenow`), chosen and configured in a project
like Jira and Azure Boards. The setup, with the roles and the Business Rule, is the procedure
`connector.tracker.servicenow` (`docs/procedures/`). It runs wherever Tranibor runs (Docker Compose, a
laptop, Kubernetes): the platform calls the instance itself. The `servicenow` plugin is a different thing
(an agent, its skills, its templates and its governed ITSM tools, through a server that runs on Kubernetes,
ADR 0093 and 0096); a project picks this tracker or the plugin's `tracker/plugin`, not both.

- **Where.** `instance_url`, `https://<instance>.service-now.com`, through the Table API, and the Change
  Management API for change requests.
- **Credential.** `auth: oauth` (the default), an OAuth client of the instance with the client credentials
  grant (`client_id`, sealed `client_secret`, its application user the integration user); or `auth: basic`,
  a dedicated integration user (`username`, sealed `password`). The user holds `itil`, the read of
  `sys_choice` and `sys_journal_field`, and `sn_change_read` for changes.
- **What it does.** An item's key is its number (`INC…`, `RITM…`, `CHG…`). The poll takes on the open items of
  the `assignment_groups` (names or sys_ids), newest first, at most 200, within the optional `tables`; a
  start rule (`item_type: incident`, `states: [New]`) decides which of them start, since a ServiceNow item has
  no label. The workflow's state is written by its label, matched without case against the table's states;
  a closing state is refused there, and the workflow's close step resolves an incident with its close code
  (a request item closes complete, a change closes through its model). A change request moves only through
  the Change Management API, to a state its model reaches. Every text is a **work note**, never a
  customer-visible comment; the status note is a new note each time its text changes (a journal cannot be
  edited); a link is a work note naming the other item; `priority` is never written. A request filed from
  the board is an incident, idempotent by `correlation_id = tranibor:<key>`.
- **Inbound.** A Business Rule on the table posts `{table, sys_id, number, sys_mod_count, operation, state,
  instance}` to `<api_url>/api/v1/webhooks/servicenow` with `X-Tranibor-Secret`: the connector's
  `webhook_secret` (the delivery then reaches that connector's projects only) or the platform's
  `TRANIBOR_GENERIC_WEBHOOK_SECRET` (any ServiceNow project, told apart by `instance`, then by the project that
  already holds the item; an ambiguity routes nothing). Each record is de-duplicated on
  `sys_id:sys_mod_count` and re-read through the connector before anything acts on it.
- **Limits, said plainly.** Built against a scripted instance; it runs against a live one (an Australia
  Personal Developer Instance) every night since 2026-11-30, by basic authentication and by OAuth client
  credentials, on incidents, changes and a request item ordered from the catalog
  (`docs/runbooks/servicenow-nightly.md`). In production, by hand and not by a test: the Business Rule's
  delivery answered `202`, a replay was a duplicate, a wrong secret `401`, and with the rule off the poll
  opened the incident within a minute; a project took an incident through the rule, its agent worked, and the
  incident carried the status work note, `In Progress` and the approval request (work notes only, `priority`
  untouched). On 0.30.7 (2026-12-05) the core's `default-request`, unchanged, carried an incident the same way:
  its board words became incident states (`Todo` → `New`, `Needs review` → `In Progress`, #2538) and the
  markers in the work notes were plain text (#2539). **Not proven**: an approval and a resolution written by a
  workflow's end on a live instance, and any of this by a test. Knowledge articles, configuration items, similar
  incidents and a reply the caller reads are not part of it: they stay the plugin's governed tools.

## Your own ticketing tool, as the board (ADR 0378)

A tool of your own is a project's tracker, like Jira, when it serves the **tracker profile** itself: eight
tools over MCP, whose arguments and answers are in
[plugins.md](plugins.md#the-tracker-profile). Connector **Tracker**, type **Custom tracker**
(`tracker-profile`). No plugin, no image to run. The setup is the procedure `connector.tracker.tracker-profile`
(`docs/procedures/`).

- **Where.** `url`, the MCP address of ONE project of the tool. Two projects of an organisation follow two
  projects of the tool with two addresses.
- **Credential.** `token`, sealed, sent as `Authorization: Bearer`. The work item's timeline says a write was
  made as the connector's credential: a bearer token names no account.
- **The network.** The tool's host and port must be open to the organisation, for the API **and** the workers
  (**Admin › Network**); **Test** checks both. `http` is accepted, for a tool in the same cluster. A redirect
  is refused.
- **Inbound.** The tool posts to `<api_url>/api/v1/webhooks/trackers/<project id>` whatever it likes, signed
  its own way: its `tracker_parse_event` says whether the delivery is its own and which items changed, and
  Tranibor re-reads each one. `401`: not recognised; `404`: no such project, an archived one, or another
  tracker; `413`: over 256 KiB; `502`: the tool could not be asked, deliver again.
- **What starts.** An item created with the label `agent-ready`, or that a start rule matches. The poll reads
  `tracker_list_candidates` every minute and asks the same of each key.
- **Limits, said plainly.** Proven against an in-memory server that speaks MCP; **no real tool has run it
  yet**. The profile has no link and no field to write: the cost, the size and the risk stay in the status
  comment. An item closed in the tool does not end its work item. One that comes back after its work item ended
  starts a new pass only when the tool announces it as `tracker.item.created`, with `agent-ready`.

## Your organisation's MCP gateway (ADR 0105)

Some MCP servers cannot be called directly: they need hosting, or OAuth, or their credential must
stay in one place. If your organisation already runs an **MCP gateway** in front of them, Tranibor
consumes it ([ADR 0105](adr/0105-choregos-consumes-an-mcp-gateway-it-never-is-one.md)): it calls the
gateway like any MCP server, and never is one. It does not route, aggregate or re-serve third-party
servers. Any gateway product can be that gateway; none is required or recommended here.

**What Tranibor needs from the gateway.**

- MCP over Streamable HTTP.
- A way to name the server: in the path (`{server}` in the endpoint) or in a header.
- One of four ways to sign in: `bearer`, `header`, `oauth_client_credentials`, or `jwt_assertion`
  (`services/mcp_gateway.py`).
- Optionally, that it accepts the identity assertion Tranibor signs for each call: an ES256 JWT of
  60 seconds, checked against the organisation's public JWKS URL
  (`services/mcp_gateway_identity.py`; the claims and their personal data are in
  [Security](security.md#mcp-gateway)).

**Steps** (an organisation administrator; the full walk-through is the procedure
[Connect an MCP server through your organisation's MCP gateway](procedures/connector.mcp.mcp-gateway.md)).

1. Register the server at the gateway, with its own credential or OAuth setup. Tranibor never holds it.
2. **Connectors → MCP servers**, tab **MCP gateway**: set the mode, the endpoint, the routing, the sign-in and its secret
   (sealed, write-only), then **Test the gateway**. Give the gateway the issuer and the JWKS URL the
   page shows. The issuer is stored with the first key, so renaming the organisation does not change it
   (ADR 0090; the former JWKS URL keeps resolving through `org_alias_middleware.py`).
3. **Connectors → MCP servers** (*Through your MCP gateway*) or **Connectors** (type
   `mcp-gateway`, with the server's name at the gateway).
4. Operators: the chart values and egress rules are in
   [Deployment](deployment.md#an-mcp-gateway-adr-0105); a local try-out with a fake gateway is in
   [Development](development.md#an-mcp-gateway-in-the-local-install-adr-0105); the console
   page is described in [Usage](usage.md).

**What changes for agents, and what does not.** An agent names the same tools as before. Policies,
the approval of a write, the per-tool permissions, the result cap and the injection guard apply as for
a direct connector (`services/broker.py`); the call is journaled in the cost ledger under the provider
`mcp:<connector>`. What changes is who holds the upstream credential (the gateway) and the extra hop
the gateway sees. In mode `required`, a direct `mcp` connector is refused with `gateway_required`
before anything is created: no action, no ledger line. The same goes for `gateway_not_configured`
(no gateway, or mode `off`) and `gateway_assertion_key_missing` (a lost key fails closed); removing a
gateway that connectors use is refused with `gateway_in_use`.

A plugin's server ([ADR 0096](adr/0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md): an
organisation connector with `plugin_server` set, run by the platform in-cluster in the plugins
namespace; `services/plugin_servers.py`) is not an upstream. It is never reached through the gateway
and `required` mode does not refuse it. See [Servers](plugins.md#servers) and
[Plugin servers](deployment.md#plugin-servers).

## A tool server at an outpost (ADR 0149)

Some servers live where nothing outside may connect: a production network, an internal tracker or
forge, a database behind a firewall whose rule is "no inbound". If your organisation already exposes
them through its own MCP gateway, use the section above: it needs nothing more. Otherwise an
**outpost** is installed inside that network ([ADR 0147](adr/0147-an-outpost-only-dials-out.md)): a
daemon that only dials out to Tranibor and makes the calls it is handed. A connector of type
`mcp-outpost` is how an organisation uses a server through one
([ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md)).

**What it is declared with.** An outpost's name, the alias of an endpoint in that outpost's policy
file, and a timeout (`McpOutpostConnectorConfig` in `packages/contracts/openapi.yaml`). No URL and no
secret: the address and the credential are the outpost's and exist in its file only. A declaration
that carries either is a 422, and so is the name of an outpost the organisation does not have. The
walk-through is the procedure
[Connect an MCP server that lives at an outpost](procedures/connector.mcp.mcp-outpost.md).

**What changes for agents, and what does not.** An agent names the same tools as before. The agent's
selection, the operation's policy and groups, its argument schema, the grants that bind its
arguments, the approval, the result cap and the injection guard apply as for a direct connector
(`services/broker.py`): they are decided before a call leaves, and what the platform refuses writes
nothing an outpost could claim. A call is booked in the cost ledger under `mcp:<connector>` and its
`tool.called` event carries the same digests. What changes is the transport: instead of an HTTP call,
the call waits in the platform's database until an instance of the outpost claims it at its next poll
(`services/outpost_route.py`), sealed to that instance and signed by the door. The outpost is told
who the call is made for, as names it may log and decides nothing on; it reads from its own server
whether a tool writes. Each call is a line of the network activity under `outpost:<name>/<alias>`:
the platform opened no connection, so the organisation's allowed hosts and per-host rate do not
apply to it; the outpost's own ceilings and the door's quotas do.

**What it can refuse**, each a tool error that names the outpost, never a crash:

| Code | When | Booked |
| :-- | :-- | :-- |
| `outpost_paused` | the outpost is paused or revoked, or outposts are switched off | no |
| `outpost_offline` | no instance that serves the alias polled in the last minute, or none took the call within the connector's timeout. An instance announces its policy file's aliases at every poll: an alias the file does not hold is answered this way | no |
| `outpost_refused` | the outpost's own policy refused; `refusal` is its code (`tool_not_allowed`, `write_denied`, `endpoint_unavailable`…) | no |
| `outpost_not_admitted` | a quota of calls in flight or per minute is reached, or the call is too large to cross the door | no |
| `outpost_timeout` | an instance took the read and its server did not answer in time | yes: it may have been executed |
| `action_in_doubt` | an instance took the **write** and never answered: its action ended `in_doubt` | yes: it may have been executed, and it is never sent again |

At declaration and at discovery the same refusals are a 409 that carries the code (a quota is a 429).
A call that reached no server is not booked.

**A write is delivered at most once, and may end in doubt** (ADR 0149 §5-6). Tranibor does not see
the outpost's server: once an instance has taken a write, an answer that never comes back leaves one
thing unknown, whether the server made it. So:

- the write is sent once. Whatever is retried finds that first call and reads what became of it;
- a write no instance took reached no server: the action retries it and it is delivered when the
  outpost is back (then fails, saying why, if the outpost stays away);
- a write an instance took and never answered ends the action **`in_doubt`**: it is not sent again
  and nothing the action had done is undone
  ([Usage](usage.md#4-bis-governed-actions), "In doubt", says what a person then does).

That is weaker than what a direct connector gives, so it is never implied. A write operation of an
`mcp-outpost` connector is set to `allowed` or `approval` only when its rule says one of two things,
in the same request or before it (`PATCH /orgs/{org}/connectors/{name}/operations/{operation}`):

| The rule says | Meaning | After a doubt |
|:--|:--|:--|
| `"platform_arguments": ["action_key"]` | the tool has an argument `action_key` and makes a call harmless when it arrives twice with the same key. Tranibor fills it (the same for one action and call, whatever an agent wrote there) | the write is delivered again with the same key; the action is in doubt only if every delivery was |
| `"in_doubt_accepted": true` | an in-doubt outcome is accepted for this tool, explicitly | the action ends `in_doubt` |

In the console, **Administration → Connectors** shows the two statements under each write of a
connector at an outpost (**How it is delivered**), and nowhere else: the first is offered only when
the tool's input schema has an `action_key` argument. What is ticked leaves with the policy that
opens the write, in the same request, or alone with **Set**; the API's refusal is shown with its own
words, on each statement it names.

A request that says neither is a 422 that names both fields, and so is one that would withdraw the
last of the two from a write that is open. `platform_arguments` is the list a plugin's server
declares for its own operations ([Plugins](plugins.md)); here the organisation states it for a
discovered tool, which declares nothing, and it is refused for a tool whose input schema has no such
argument. A tool whose schema changes is closed again and loses both statements. Tranibor does not
verify that a server honours the key: the statement is the administrator's.

**Limits of this version.**

- **An action in doubt waits for a person.** Nothing replays it by itself: a person checks the
  system behind the outpost and settles it on the action's page (`settleAction`, S65-26): made, it
  resumes after the write; not made, it fails and compensates what came before.
- **The connector's own identity only.** The call reaches the server under the credential the
  outpost holds for the alias. A need that must be called as the person cannot be bound to such a
  connector.
- **Mode `required` of the MCP gateway does not refuse it** (ADR 0149 §8): through an outpost
  Tranibor holds no upstream credential and opens no upstream connection.
- **An outpost does not keep data where it is.** A tool's result travels to Tranibor, is bounded and
  screened there, and is read by a model.

## Azure DevOps Repos and Azure Pipelines, as connectors (S13-08)

Two connector types put a team project's code and builds under the platform's gates: `scm/azure-repos` (Git
repositories, pull requests, votes, completion) and `ci/azure-pipelines` (queueing a run, its state, its
logs). They speak the REST API 7.1 and work on Azure DevOps Services (`https://dev.azure.com/<organisation>`)
and on an Azure DevOps Server 2022 collection; the credential is a **personal access token** or, on the
Services, a **Microsoft Entra service principal** (`auth: entra`). The setup procedures are
[Azure Repos](procedures/connector.scm.azure-repos.md) and [Azure Pipelines](procedures/connector.ci.azure-pipelines.md).

- **What is merged is what was judged** ([ADR 0171](adr/0171-what-is-merged-is-what-was-judged.md)). A pull
  request is *completed* at the commit the gates judged (`lastMergeSourceCommit`), with the connector's merge
  strategy; auto-complete is never set and no branch policy is bypassed. A head that moved is a `HeadMoved`.
- **`ci_green` reads Azure Pipelines.** The pull request's checks are its statuses of the current iteration,
  its Build and Status branch policies, and the builds of its source branch at its head commit. A build that
  *partially succeeded* is **red** unless the connector says `partially_succeeded: neutral`.
- **A run gets no per-run token.** Azure DevOps cannot make a scoped, short-lived credential: a run clones and
  pushes with the connector's separate `run_token` (a PAT limited to *Code: Read & write*), and without one the
  connector refuses to mint a token. The connector's own credential never reaches a run.
- **Service hooks** go to `POST /api/v1/webhooks/azure-devops` (pull request created and updated, build
  completed, run state changed), authenticated by the platform's shared webhook secret as the password of the
  subscription's basic authentication. A delivery reaches the project whose connector holds the team project,
  then the repository.
- **Not proven against a live organisation.** Everything above is tested against a scripted server written from
  Microsoft's reference; the status row of S13-08 lists what a real organisation may still change.

## Jira Data Center and self-managed GitLab (S13-09)

Two trackers have a second deployment flavour, for the instances a company runs itself. Both are built
and tested against **simulated transports**; neither has been run against a real Data Center or
self-managed instance yet (the row in `docs/plan/status/S13.md` says so).

| Connector | Flavour | Supported versions | Configuration |
| :-- | :-- | :-- | :-- |
| `tracker/jira` | Jira Cloud (default) | the current Cloud | `base_url`, `email`, `api_token`, optional `auth: scoped`, `cloud_id` |
| `tracker/jira` | Jira Data Center / Server | **9.0 and later** (9.x, 10.x) | `flavor: datacenter`, `base_url` (with the context path if any, `https://jira.example.org/jira`), `api_token` = a personal access token, optional `ca_bundle` |
| `tracker/gitlab-issues`, `scm/gitlab`, `ci/gitlab` | gitlab.com | current | `project`, `token` |
| same three | self-managed | **GitLab 15.0 and later** | `base_url` (with its path prefix if any, `https://tools.example.org/gitlab`), `project`, `token`, optional `ca_bundle` |

Jira, in both flavours, hides no HTML comment: an issue and a comment are written without the platform's
`<!-- tranibor:... -->` marker, and a comment the platform rewrites (the progress table, the delivery) ends
with it in the plain form, `[tranibor:status]`, which is how it is found again.

**Jira Data Center** speaks REST API v2, not Cloud's v3. Concretely: descriptions and comments are
written in **wiki markup** (the status table becomes a `||header||` table, `**x**` becomes `*x*`)
instead of Atlassian Document Format; the token is sent as `Authorization: Bearer`, so no `email` is
asked; a person is its login or key (`name`, `key`) rather than an `accountId`, and the assignee of a
created issue is `{"name": ...}`; candidates are polled with the classic `/rest/api/2/search`; custom
fields (Size, Risk, ...) are still found by their name through `/rest/api/2/field`. The **Test**
button reads `/rest/api/2/serverInfo` and refuses a server older than 9.0.

Webhooks on Data Center: a delivery that carries `X-Hub-Signature: sha256=<hmac>` is verified with the
connector's `webhook_secret`, and a bad signature is never rescued by another header. A server that does
not sign still works through the `X-Tranibor-Secret` header, as on Cloud. Data Center sends no delivery
identifier: the digest of the body stands in for it, so a retry is recognised. Whether a given 9.x
release signs its webhooks is **not verified here**; use the shared-secret header if yours does not.

**Self-managed GitLab**: `base_url` may carry a path prefix (a relative URL root) and a port; the
adapters call `<base_url>/api/v4/...`. `ca_bundle` is the path of a PEM file (inside the pod) holding the
internal CA that signed the instance's certificate: TLS verification is never switched off, and a file
that is missing or not a PEM bundle refuses the connector. The **Test** button reads `/api/v4/version`
and refuses an instance older than **15.0** (project access tokens on every tier, issue links with a
`link_type`), and reports an untrusted certificate or an unreachable host as a verdict. Webhook
verification is unchanged: the shared `X-Gitlab-Token`.

## The memory and the gateways, as a project's connectors (TRANIBOR-9)

A project's `memory` and `gateway` connectors set what is the project's; what belongs to the deployment stays
with the deployment.

- **Tenant.** A project's `memory` connector does not set `tenant`: saving one that does is refused (422), and
  a row stored before is not read for it. The project's runs use the tenant the platform gives the project.
  An organisation's `memory` connector may still name the tenant that holds its global memories. An empty
  value sets nothing and is let through.
- **Credential.** The deployment's credential (`TRANIBOR_MEMORY_TOKEN`, `TRANIBOR_GATEWAY_MASTER_KEY`) goes to
  the deployment's address only (`TRANIBOR_MEMORY_URL`, `TRANIBOR_GATEWAY_URL`). A connector with no
  `base_url`, an empty one, or the deployment's own gets it. A connector with another `base_url` brings its own
  secret (`token`, `master_key`, `api_key`); without one it is built with none, and the remote end answers
  with its own authentication error. An empty secret sets nothing.
  The API resolves a `memory` connector's own references (`secret_refs`, the legacy `secret_ref`: `store:` or
  `env:`) the way a run does, for a project's memory and for an organisation's global memories, so the review
  queue, the overview, the global memory routes and a run's memory search carry the connector's own secret.
  A reference that cannot be read (a cleared or never-set `store:` value, an unset `env:` variable, a store
  without a key) answers 502 (`upstream/memory`) naming the reference, never a value, and never falls back to
  the deployment's credential. In the overview that project alone is `failing`; a run's memory search skips
  that memory.

## The merge commit signed off by the approver (TRANIBOR-3, [ADR TRANIBOR-3](adr/TRANIBOR-3-the-merge-commit-carries-the-sign-off-of-the-approver.md))

Many repositories ask for the Developer Certificate of Origin (DCO). The runner's commits carry no sign-off and
must not: a program cannot certify where a change comes from. The person who approves the pull request can.

- **The option.** `sign_off_merge` on a repository's source control connector, **off by default**. Off, the
  merge is exactly what it was: no message is given to the forge.
- **Turn the merge queue off first.** `merge_queue` defaults to `true` and the option refuses it (see
  "Connectors and methods"): saving `sign_off_merge: true` without `merge_queue: false` is a 422 that says so.
- **What it certifies.** When on, the merge commit ends with `Signed-off-by: <name> <email>` for each person who
  approved the pull request **at the commit being merged**: the DCO, by the approver, at that commit. The rest of
  the message stays the forge's own (title, ` (#n)` on a squash, co-authors), then a blank line, then the lines.
  Two known differences from GitHub's default: a merge commit's headline names the head repository's owner and
  branch (`Merge pull request #n from <owner>/<branch>`, the fork's owner on a fork), and a squash body holds only
  the `Co-authored-by` lines, not the list of the commits' messages that the repository's squash-message setting
  may add; the platform does not read that setting.
  Never the person who opened the work item, and never an approval given on an earlier commit: if the head moved
  after the approval, approve again.
- **Whose identity.** The Git identity the person declared for themselves (**My Git identity**, `/me/git-identity`,
  `PUT /me/git-identity`), with their own session only. Their account's e-mail address and display name are never
  used in its place: the repository may be public, and the two often differ. Clicking approve is refused, and the
  approval screen says so before the click, while none is declared.
- **Several approvers.** One line each, in the order they approved, a repeated identity once, ten at most. A
  later send-back by the same person at that commit withdraws their line.
- **A rule is not a person.** An approval by a rule, a policy or a machine account signs nothing. With the option
  on and no person's approval at the commit, the merge step fails with `SignOffMissing` and merges nothing.
- **Connectors and methods.** GitHub only. GitLab and Azure Repos refuse the option when it is saved (422). On
  GitHub, `SQUASH` and `MERGE` carry the message; `REBASE` has no message and refuses the option, and so does
  `merge_queue: true`, because it is not established that GitHub's queue honours `commitHeadline` and `commitBody`
  (ADR TRANIBOR-3, decision 7).
- **Not proven.** The declaration is the person's own certification, audited with author and date; the platform
  does not verify that the identity is theirs.

## Limits

- 120 calls a minute per token, per API replica (HTTP 429 with `Retry-After` beyond).
- 500 writes a day per person through the doors by default (`budget_exhausted`); the organisation's
  `mcp_writes_per_day` changes it, and a machine account has its own.
- A result longer than 60 kB is truncated, and says so (`result_truncated`).
- Every call is in the audit log (`mcp.call`), with the token and the client that made it.

## When it does not connect

| Symptom | Likely cause |
| :-- | :-- |
| The client reaches the console's 404 page | The ingress does not route `/mcp` to the API (chart ≥ 0.14) |
| `401` | The token is missing, unknown, revoked or expired |
| `401 invalid_token` with OAuth | Wrong audience or issuer, an expired token, or keys the IdP no longer publishes |
| `403` with OAuth, "sign in to the console once" | The IdP knows you, Tranibor does not yet |
| claude.ai never offers to sign in | `/.well-known/oauth-protected-resource` is not routed to the API, or OAuth is off (404) |
| `403 insufficient_scope` | A full-access (`*`) token: mint an `mcp:read`, `mcp:write` or `mcp:admin` one |
| `403` on `/mcp/projects/…` | The token is bound to another project |
| `403` with an `Origin` | A web page tried to call the door: only your client may |
| A tool is missing | A read-only token, a role without the right, or a project whose tracker is external |
