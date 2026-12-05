# 0256 — An agent asks for what it lacks; a grant is for the run first, then proposed for the agent

- **Status**: proposed, 2026-12-02, by the product owner's request of that day (plan
  [PLAN-2026-12-02-agents-at-work](../plan/PLAN-2026-12-02-agents-at-work.md), decision D1, story S91-02;
  implemented by S91-12 (contract), S91-18 (the tool and the grants) and S91-24 (the console))
- **Concerns**: a new frame tool `request_capability` (`packages/tools-mcp/src/tranibor_tools_mcp/tools.py`,
  `server.py`) and its internal route `POST /internal/runs/{id}/capability-requests`, the human request kind
  `capability` (`human-decision.schema.json`, `HumanRequestKind`), a run-scoped grant (a new table
  `run_capability_grants`), the broker (`services/broker.py`, `routers/internal.py`), the egress proxy and the
  runner's guardrails (`packages/runner/src/tranibor_runner/guardrails.py`), `scope_change` (`post_scope_change`),
  the agent's versions and History, the audit events, `GET /orgs/{org}/agents/{slug}/access`; amends
  [ADR 0127](0127-an-agent-is-a-closed-set.md) (the closed set can be asked to open, for one run) and builds on
  [ADR 0035](0035-governed-actions-in-the-core.md), [ADR 0066](0066-the-organisation-egress-allowlist.md),
  [ADR 0071](0071-an-agent-version-reaches-production-through-channels.md),
  [ADR 0128](0128-a-tool-grant-may-bind-its-arguments.md), [ADR 0196](0196-an-actions-approvers-come-from-its-work-item.md),
  [ADR 0250](0250-an-operation-s-approval-may-depend-on-its-arguments.md) and
  [ADR 0252](0252-every-agent-has-a-responsible-person-kept-true-when-people-leave.md)

## Context

An agent may lack a tool or a privilege. Claude Code stops, asks the person and goes on. Checked on `main` at
`dbf2795` (plan §0, topic 1), the platform **refuses and never asks**, except for one thing:

| What the agent lacks | Today |
|:--|:--|
| A tool outside the version's closed set (ADR 0127) | a `404`, the same for unknown and not allowed (`routers/internal.py:1210-1218`); `unknown tool: X` to the model; nothing it can ask |
| A wider file scope | `request_scope_change`: granted under a threshold, else a person (`human_requests`, kind `scope_change`); a `workspace: read` agent is refused whoever asks |
| A connector write | an `approval` operation becomes a proposed action a person approves (ADR 0035); an operation that is not in the agent's grant is a refusal, not a question |
| A host | a member asks and an administrator approves (ADR 0066); an agent cannot ask, the runner refuses |
| What it wanted and lacked | a denial counter and the access tab's "named but not reached"; an API `404` is only a trace span |

So an agent that needs one more operation, or one more host, ends its run in `needs_human` or fails, and a person
learns it from a failure. The person then edits the agent, publishes a version, releases it (ADR 0071) and
restarts: the run that asked is lost, and the agent is never told that what it lacked was granted.

`request_scope_change` is the right shape for one kind of lack: it is a frame tool, so every run has it (ADR 0127
§5), a policy threshold decides the small cases, a person the others, and the run goes on. This ADR generalises it
to a tool, a connector operation, a host and a file scope, and adds the half it lacks: the lack is **fixed for the
agent**, not only for the run.

## Decision

1. **`request_capability`, a frame tool.** The `choregos` server (ADR 0127 §5) offers, beside
   `request_scope_change` and `ask_human`, a tool `request_capability(kind, name, reason, arguments?)`:
   - `kind` is `tool` (a catalogue tool, an extension's tool, a script, or an MCP server's tool, by name or
     `server/tool`), `operation` (a connector's operation, `connector:type.operation`, with ADR 0128's
     `arguments` constraint when the agent asks for less than the whole operation), `host` (an egress host, ADR 0066
     syntax) or `scope` (file paths, ADR 0119's scope);
   - `reason` is required, at most 500 characters, and is shown to the person and kept in the audit;
   - one request names **one** capability: an agent that needs three asks three times, each decided on its own.
   `request_scope_change` stays, as an alias of `kind: scope`, for one minor; the console and the audit speak of
   capabilities only.

2. **What the model is told.** The call answers at once with one of `granted`, `pending`, `refused`, each with a
   `reason` the model can read, and, for `granted`, the capability's `expires` (always "with this run"). `pending`
   tells the model that **a person has been asked**, names who, and says what to do meanwhile: carry on with what it
   can do without the capability, or, when it cannot, call `ask_human`; the run is not blocked by the call itself.
   When the decision comes, it returns to the run as ADR 0251 returns the outcome of a proposed action: a frame
   message at the next turn, and the stage's context when the run has ended. A tool the agent calls without having
   asked is still refused as today; **the refusal now says** that `request_capability` exists, for a capability
   the ceiling does not forbid (6).

3. **Who decides.** The request is judged in this order, the first answer holding:
   1. **Refused**, without asking anyone, when the capability is **above what the agent may ever have**: forbidden
      by the organisation's ceiling (the policy ceiling of S27-05: its network `deny_domains`, an operation at
      `forbidden`, a tool its project does not open, `deny_paths`) or by ADR 0257's `deny` rules. A request is never
      a way around a ceiling or a `deny`; the reason says which one.
   2. **Granted by threshold**, without asking anyone, when the project's policy says so
      (`capabilities.auto_grant`, a list of kinds and patterns, empty by default: the platform ships nothing
      auto-granted but what `scope.auto_grant_max_files` already is). Only **read-only** capabilities may be listed:
      an operation whose effective policy is `allowed` and whose `readOnlyHint` the organisation confirmed
      (ADR 0253), a host the organisation already allows, a tool without side effect. A write, an `approval`
      operation or a new host is never auto-granted.
   3. **Asked of a person** otherwise: a `human_requests` row of kind `capability` in the approvals inbox, whose
      payload holds the kind, the name, the arguments, the reason, the run and the agent version. The deciders are
      the people who may edit the agent and a **responsible person** of ADR 0252 first (`Action.MANAGE` on the
      agent, `agent_governance.decide`); for a `host`, `tools:grant` (the administrator, as ADR 0066 §2); for an
      `operation` under `approval` for the agent's own calls, the operation's approvers as ADR 0196 renders them from
      the work item. The proposer is never the decider (ADR 0035). An unanswered request expires with the run.
   Where no person can be asked (an agent session and an assistant conversation, ADR 0250 §7), the answer is
   `refused` with that reason, never `pending`.

4. **A grant is for the run first.** Granting records a row in `run_capability_grants` (run, kind, name,
   arguments, who or which rule decided, when, the request). The broker, the egress proxy and the runner **read the
   run's grants beside the version's closed set**: the tool listing of the run (`GET /internal/runs/{id}/tools`)
   gains the granted tool, a granted operation passes `tools_of_selection` with its constraint and keeps its own
   policy (a granted write is still a proposed action under ADR 0035, a conditional operation is still ADR 0250's),
   a granted host is added to the run's egress rules, a granted scope widens `allowed_paths` as
   `request_scope_change` does. The grant **ends with the run** (or the conversation turn): nothing outlives it, no
   other run and no other agent sees it, and a restart of the same stage asks again unless the grant was added to
   the agent (5). A grant never widens what the project or the organisation allow: the broker intersects it with
   them at every call, as it does the version's own list (ADR 0127 §3), so a ceiling lowered mid-run takes effect
   at the next call.

5. **Then it is proposed for the agent.** A granted request (by threshold or by a person) leads to a **proposal**:
   a new version of the agent, **saved and not released** (ADR 0071: a revision is not live until a channel
   points at it), identical to the version the run used plus the capability: a tool added to `tools.catalogue`,
   `tools.extensions` or `tools.scripts`, an operation to `mcp_servers[].tools` (with its `arguments`), a path
   pattern to the version's workspace, a host to its `network.allow_domains`. Nothing else in the version changes,
   so the diff is the capability and a reviewer reads exactly that; the version's message says "proposed by run
   `R` on request `Q`: <reason>". The proposal is **not** applied by itself: a person with `Action.MANAGE`
   chooses *Add it to the agent* in the console (S91-24) or the API, and the revision then goes through the
   gates of ADR 0071 and the organisation's `complete_agents` check (ADR 0127 §8) like any other. A person may
   also decline it (the grant stays what it was, for that run), and the same capability asked again by later runs
   groups with the open proposal instead of creating one more: the proposal counts the runs that asked. A host
   or an operation that the organisation has not opened is a prerequisite, not part of the version: the proposal
   links to the egress request or the operation's policy a person must also decide.

6. **Never above the ceiling.** The ceiling and the project's policy are checked three times: when the request
   arrives (3.1), when it is granted (a person's answer is re-judged against the ceiling at the moment they give it,
   so a request made then forbidden is refused), and at every call that uses the grant (4). A proposal for the agent
   is refused at creation when the capability exceeds its scope's ceiling, as a version may not widen it
   (ADR 0033 §2). S57-12's discovery composes with this: an agent that finds a tool by `search_tools` may ask for it
   with `request_capability`; discovery only lists what the ceiling does not forbid, so a request the ceiling
   would refuse is not offered. Without S57-12, the agent names what it lacks from its instructions or the refusal's
   hint.

7. **Everything is audited and visible in the app.** Each step writes an audit entry (the audit log, which the
   console's *Audit* page of an organisation shows, and the agent's **History**):
   `capability.requested` (kind, name, reason, run, agent, version), `capability.granted` (by `threshold` or by a
   person, with the rule or the person), `capability.refused` (with why: the ceiling, a `deny` rule, a person, expiry),
   `capability.expired` (the run ended with the request pending), and `agent.version.proposed` (the revision,
   the request it comes from) followed by the usual `agent.update` / `agent.release` entries when a person applies
   it. The run's journal shows each request and its answer in order; the agent's page lists what was asked,
   granted and refused with its reason (S91-24); the metrics keep a counter per kind and outcome, next to the denial
   counter, so an agent that keeps asking for what a ceiling forbids is seen. The reason a model wrote is data, not
   an instruction: it is stored and shown escaped, passes the injection check like any text from a model, and
   decides nothing.

8. **Bounded.** At most **10 requests per run** (a further one is `refused`: "too many requests", the model is told
   to use `ask_human`), at most **3 pending** at once, and the same capability refused in a run is not asked
   of a person again in that run (the refusal is repeated). The limits are the policy's
   (`capabilities.max_requests_per_run`), never above the platform's.

## What this does not cover

- **Asking for a model, a budget or a larger sandbox.** Those are ADR 0047's and the policy's; this ADR is about
  what an agent may *call or reach*.
- **A grant for a longer time than a run** (a day, a project): the only durable form is the new version. A time-boxed
  grant is a later decision if people ask for it.
- **An agent granting itself, or another agent, a capability**: the decider is never the proposer, and an agent is
  not a decider of a `capability` request.
- **Remote (A2A) and hosted agents' own tools**: an agent that runs outside the platform's broker asks only through
  the frame tool it is given (a hosted agent's session, ADR 0080); what it reaches by its own network is the
  egress proxy's and ADR 0094's.

## Consequences

- A run that lacks a tool or a host **goes on** after a person's answer, where it ended, and the person is shown
  what the agent wanted before it is granted; the next run no longer lacks it once the version is applied.
- The set of an agent keeps its meaning (ADR 0127): a version is still the closed set, a run's grants are a visible,
  temporary exception beside it, and the access answer (`GET …/access`) lists the grants a run holds.
- The ceiling gains a new way to be seen working: a request it refuses is recorded, so an organisation learns what
  its agents want that it forbids.
- A new table, a new human request kind and a new frame tool change `openapi.yaml`, `human-decision.schema.json`
  and the tools-mcp contract (`contract-change`, S91-12); the policy gains a `capabilities` section, capped by
  the ceiling.
- A proposal can pile up when many runs ask for the same thing: the grouping in 5 and the 10-request bound
  keep the inbox from filling with one capability.

## Alternatives rejected

- **Grant to the agent directly, with no run grant.** The agent would change under the person's hand with no
  review, no eval and no revision to roll back (ADR 0071): the very thing channels exist to avoid.
- **Only the run grant, never the agent.** The same capability would be asked on every run, by every run, forever: a
  person approves the same thing a hundred times and learns to click without reading (ADR 0250's argument).
- **Let the agent edit its own version.** An agent is the thing being guarded (ADR 0084 §1); it may ask, a person
  writes.
- **A new tool per kind** (`request_tool`, `request_host`…). Four tools to offer, document and keep in step; one
  tool with a `kind` is what `request_scope_change` already is.
- **Wait inside the call until a person answers.** A call that may last a day holds a sandbox and a token
  (ADR 0016's suspension exists for the run, not for a tool call); the answer returns to the run instead, as ADR 0251's
  outcomes do.
