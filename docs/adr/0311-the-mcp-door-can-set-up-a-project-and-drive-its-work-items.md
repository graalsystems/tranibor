# 0311 — The MCP door can set up a project and drive its work items

- **Status**: proposed, 2026-12-17 (a project set up from a Claude session on 2026-12-17, stream S100)
- **Concerns**: the MCP door (`mcp/tools.py` `Tool` and `announced_tools`, new `mcp/setup_tools.py` and
  `mcp/work_item_tools.py`, `routers/mcp_admin_routes.py`), `audit.record` (the channel of a door's call),
  `docs/integrations.md`, `docs/site/integrate/mcp.md`; applies [ADR 0030](0030-an-mcp-door-for-external-clients.md)
  points 3 and 5, [ADR 0031](0031-several-workflows-per-project.md), [ADR 0123](0123-a-work-item-may-change-workflow-and-routing-is-measured.md),
  [ADR 0154](0154-the-terminal-is-a-surface-of-the-platform.md) §7 and [ADR 0163](0163-a-client-prepares-a-person-s-decision-the-person-decides.md);
  follows the shape of [ADR 0271](0271-an-administrator-administers-through-the-mcp-door-under-a-scope-of-its-own.md) point 4;
  meets [ADR 0308](0308-a-work-item-may-wait-for-others-and-the-board-says-what-to-do-next.md) (`blocked_by`, `force`)

## Context

On 2026-12-17 a project's owner set up a development project from a Claude session. The door read projects,
workflows and work items, opened work items and drafted decisions; everything else went through the REST API with
a personal `*` token pasted into the session:

1. creating the project (its repository, the internal tracker, a default workflow);
2. writing, validating and activating three workflows, and the routing rule that sends human-task tickets to one
   of them;
3. starting, pausing, resuming, stopping, replaying a stage, moving a ticket to another workflow, editing its
   fields.

A `*` token in a client's configuration is what the door was built to avoid (ADR 0030: the door refuses it). The
REST routes already hold the rules, the validation and the audit; the door only lacked tools that call them.

## Decision

1. **Seven tools, each calling the REST route's own function or service.** No rule is copied into the door:
   | Tool | Calls | Permission (the route's) | Write |
   |:--|:--|:--|:--|
   | `describe_project` | the project, its sources, tracker, routing and active workflows | `project:read` | no |
   | `create_project` | `services.project_creation.create_project_as` (`createProject`) | `project:create` on the organisation | yes |
   | `validate_workflow` | `validateProjectWorkflow` | `project:read` | no |
   | `save_workflow` | `validateProjectWorkflow`, then `putNamedWorkflow` | `workflow:write` | yes |
   | `set_workflow_routing` | `putWorkflowRouting` | `workflow:write` | yes |
   | `control_work_item` | `postWorkItemAction` | `item:control` | yes |
   | `update_work_item` | `updateWorkItem` | `item:control` | yes |

   Route functions are handed to the door at start-up by `routers/mcp_admin_routes.py`, as for the
   administration tools: nothing outside `routers/` imports a router (ADR 0099).
2. **Announced as every write is (ADR 0030 point 3).** A write tool appears only with `mcp:write` and to a person
   who holds its permission somewhere the door reaches: on one of the projects for `workflow:write` and
   `item:control`, on one of the organisations for `project:create`. `create_project` is offered on the root door
   only: not on a project's door, a project-bound token or an assistant's connector. Anyone else does not see the
   tool, and calling it answers -32602 like an unknown tool. The route checks the permission again on the project
   the call names. `create_project`, `save_workflow` and `set_workflow_routing` are `named_only`: an external
   agent (ADR 0033) gets them only when its version names them in full, never through `*`. `mcp:admin` is not
   asked for: creating a project allocates within what the organisation allows, it changes none of it.
3. **A refusal is the route's, word for word.** Each write runs in a savepoint; an `ApiError` rolls it back and
   reaches the model as `"<status> <title>: <detail>"` (`409 State conflict: a run of this work item is in progress:
   …`), so the model relays the sentence the console would show. Nothing is half done, and the door's `mcp.call`
   row still records the refusal.
4. **The audit names the channel.** The rows the route writes (`project.create`, `workflow.put`,
   `workflow.routing`, `workitem.<action>`, `workitem.fields`) carry `canal: "mcp"`, as `workitem.create` does for
   `create_work_item`: `audit.record` adds it while a door's call is in progress. The usual `mcp.call` row names
   the tool, the token and the client, and counts the write in the day's budget.
5. **Dry run first, and a save that refuses says why.** `validate_workflow` runs the project's validation (the
   DSL, the job images, the publications, the groups and people, the memory policy) and returns its errors and
   warnings with their paths; it writes nothing and is not counted as a write. `save_workflow` runs the same
   validation first: with an error it saves nothing and returns the same list (`isError: true`, `saved: false`).
   `activate` (default true) and `create_only` are the route's; `base_version` is the version the client read,
   and another publication since then answers the route's 409.
6. **What stays a person's, in the browser.** The door decides nothing (ADR 0030 point 5, ADR 0154 §7):
   - deciding a human step (approving a spec or a pull request, answering a question, completing a task) and
     approving a governed action: `draft_decision` deposits a draft; when a work item the tools act on waits
     for a decision, their answer gives the console link and the buttons to press there (*Take the draft*, then
     *Approve* or *Send back* for an approval, *Answer* for a question, *Done* or *Cannot do it* for a task);
   - granting money: `rerun_stage` on a spent budget needs `top_up_usd`, which the door does not carry; the
     route's refusal is relayed and the top-up is made in the console;
   - an external tracker, a connector and anything secret, members and roles, the policy, and deleting or
     suspending a project: the console, or the administration tools of ADR 0271 for what they cover.
7. **The descriptions say what each action does and when it is refused.** `control_work_item` lists its actions:
   `mark_agent_ready` (start), `pause`, `resume`, `stop`, `rerun_stage`, `reroute` (another workflow of the
   project, at its initial state) and `migrate` (another version, with a state mapping), and the refusals the
   route words (a run in progress, an ended work item, an interpreter that is not running, a spent budget).
   `update_work_item` replaces fields, `null` removing one. Once ADR 0308's `blocked_by` and `force` are on
   `main`, `update_work_item` takes `blocked_by` and `control_work_item` takes `force` (a start past an open
   blocker, audited by the route).

## Alternatives considered

- **`mcp:admin` for `create_project`.** Rejected: ADR 0271 gives that scope what changes what an organisation
  allows (plugins, ceilings, roles); a new project is a draft its creator owns, under the same ceilings.
  `project:create` is still held by an organisation administrator only.
- **One `call_rest` tool taking a path and a body.** Rejected: the door would announce every route, the model
  would build URLs, and the tool's rights could not be told before the call.
- **Copying the routes' logic into the door.** Rejected: two copies of the rules for workflows and work item
  actions drift; S96 is changing those routes as this is written.

## Consequences

- A person sets up and drives a project from a client with an `mcp:write` token, without a `*` token in its
  configuration. The decisions still need the person's own session in the console.
- Each new route behaviour (ADR 0308's blockers, a new action) reaches the door when the route changes, with
  one schema line in the tool.
- Not decided here: Ask offering these writes. Ask's writes are proposals a person confirms (ADR 0158); the
  readers `describe_project` and `validate_workflow` and proposals for the writes are story S100-05.

## Amendment of 2026-12-23 (S63-83): a comment on a work item, open or ended

A session found twelve work items already fixed and already ended, and had no way to leave the proof on them:
`control_work_item` refuses an ended work item and nothing commented.

- **`createWorkItemComment` (`POST /work-items/{id}/comments`) and the door's `comment_work_item`** post
  markdown through the project's tracker adapter, whatever the work item's state. The right is the one to act
  on the work item (`item:control`); no new role. The refused action on an ended work item names the tool.
- **The tracker's account is the platform's**, so the comment begins with who wrote it, as a filed issue
  says who filed it. A tracker login is still no principal (ADR 0102): nothing here runs as the person there.
- **Text written by a person and posted by that account must not command the tracker**: for a tracker outside
  the platform a line starting `/word` is refused (a `/tranibor` command, a GitLab quick action, a bot's),
  and the platform's markers are removed from the text.
- **Restricted content stays inside** (ADR 0114): a marked work item takes no comment on a tracker outside.
- With nothing outside holding the work item (the internal tracker, a fan-out's child, an imported one) the
  timeline holds the comment. Everywhere it is a `comment` timeline entry (`tranibor.workitem.commented`,
  whose text stays on the stored row and never travels on the event bus) and an audit row without the text.
- **In Ask it is a proposal** (`propose_work_item_comment`, ADR 0235): the card shows the whole text and
  nothing is posted before the person confirms. In an MCP client the client asks before the call.

## Amendment of 2026-12-24 (S63-83c): a comment sent again is posted once

A tracker that times out, or a connection lost after the request left, leaves the caller not knowing whether the
comment is there; sending it again wrote it twice (against ADR 0008).

- **A key, given by the caller**: `Idempotency-Key` on `createWorkItemComment`; the action's id for Ask's
  confirmed proposal; `idempotency_key` of `comment_work_item`, which takes the text's digest when the client
  gives none (a model that tries again sends the same words and no key). It is scoped to the person and the work
  item. Without a key the route behaves as before.
- **The tracker is the record of what left.** The line that says who wrote the comment carries `(ref <key>.<text>)`,
  in plain words since Jira drops the platform's HTML markers. With a key, the ticket's comments are read before
  posting (ServiceNow's work notes already did this by marker, `upsert_status_comment` too); a comment that carries
  the reference is recorded, not written again. A ticket that cannot be read posts nothing.
- **The timeline entry is the record of what was answered**: it keeps the key's digest, and the same key answers
  the same result without a call to the tracker. One key with another text is 409.
- Attempts with one key are serialised by an advisory lock until the transaction ends.

No table and no migration: nothing has to be written before the call and survive its failure. Limit: a tracker that
takes a request after the caller gave up, and after the retry has read the ticket, writes it twice.
