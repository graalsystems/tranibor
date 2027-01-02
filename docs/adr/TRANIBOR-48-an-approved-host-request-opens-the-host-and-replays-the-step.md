# TRANIBOR-48 — An approved host request opens the host and replays the step

- **Status**: accepted, 2027-01-02 (TRANIBOR-48)
- **Concerns**: `services/capabilities.py`, `services/pending_requests.py`, `services/human_decisions.py`,
  `services/project_policy_hosts.py`, `services/network.py`, `services/tickets.py`, `PUT /projects/{id}/policy`,
  the work item's `open_requests`; amends [ADR 0256](0256-an-agent-asks-for-what-it-lacks-a-grant-is-for-the-run-then-for-the-agent.md) §3 ("an unanswered
  request expires with the run") for an exact host

## Context

Production 0.34.12, 2026-12-31: an agent asked for `temporal.download`. The run ended 38 minutes later and the
request was closed; the resumed run asked again and was told a person had refused; answering the agent's question
opened nothing; a host added to the policy by hand stayed refused to the resumed run; the refusals were absent
from Network > Activity; the parked work item showed only "Approve the move to Abandoned?".

### Causes found in the code

1. **The request died with its run.** `expire_pending` (from `end_run_requests`) and `supersede_at_parking` closed
   every `capability` request of a run that ended or whose work item parked.
2. **An expiry read as a refusal.** `expire_pending` wrote `approved: false`; `judge` tested only `approved`.
   `_earlier_requests` was keyed on the run, so a later run never saw an earlier run's open request.
3. **Answering a question opens nothing.** A question's answer goes to the agent as text; `_decide_capability`
   wrote a run grant for a run already closed and never edited the policy.
4. **A resumed step kept its network** (fixed by #4074, not here). `prepare_stage` wrote `Permissions` into
   `run.stage_input` once; `resume_run` reopened the run from that input, and the runner's `ConnectProxy.refusal`
   decides from `stage_input.permissions`, while the API-side egress proxy reads the live policy. `budget` and
   `max_turns` are frozen the same way and must stay frozen (the gateway key is minted at them). There is no
   separate tests-command field.
5. **The runner's refusals are not in Network > Activity** (left for a work item). The page reads only
   `network_decisions`, written by `POST /internal/runs/{id}/network/decisions`, which only the egress proxy
   calls. The schema accepts `layer: "runner"` but nothing under `packages/runner` posts: the hosted
   `ConnectProxy` refuses a tunnel before the proxy sees it and only journals `hosted.egress_refused(_repeated)`.
6. **The abandon request stood alone**, since the host request was already closed by 1, and the console has no
   rendering for a `capability` request.

## Decision

- **Lifecycle.** A `host` request whose name is a plain DNS name (no `*`, IP literal, port or path: an *exact
  host*) is not closed when its run ends or the work item parks. A work item's open exact-host request for a
  host is found by every later run (`pending`, the same `request_id`, no second row or audit entry). Open
  exact-host requests are bounded per work item (`MAX_PENDING_CAPABILITY_REQUESTS`); a host a person refused
  stays refused for the later runs of the work item. The end of the work item still closes it as superseded.
- **Expiry is not refusal.** `expire_pending` writes `decision.superseded`; `judge` reads a row closed by
  `superseded`, or by the legacy `system:run-ended` / `the platform`, as no answer: a new request is filed.
- **Approval.** Approving an exact host needs `policy:write` (a space: the space's rule), adds the host to
  `sandbox.network.allow_domains` through `project_policy_hosts.write_policy`, the function `PUT` uses, with a
  one-entry text diff (comments kept; refused with 422 if the text cannot be edited safely), and judges the deny
  rules, ceiling, `deny_domains`, agent version list and organisation egress allowlist again (422 naming the
  layer, nothing written, row open). The project row is locked, so two hosts approved at once are both kept.
  When the work item is parked by the step that asked, `grant_top_up` is checked (read-only) first, the
  parking question is superseded, the agent is told in `documents.human_answer`, the transaction is committed and
  only then `rerun_stage` is delivered, so the replayed run's `prepare_stage` reads the new version. An interpreter
  that is down leaves the host open, the row decided with `replayed: false`, and 409 says to replay the stage.
  Any other shape of host request keeps the run grant.
- **Visibility.** The work item has an additive `open_requests` (oldest first). A host request carries `name`,
  `reason` (500 characters), the step and `opens`, a sentence the server builds. The abandon request's
  `parked.summary` ends with "Hosts asked for and waiting: …". `by_default` and `pending_request` ignore
  `capability` requests: a decision without `request_id` answers what it answered before and never writes a
  policy.

## Threat model

Assets: the project's egress policy; data reachable from a sandbox (an allowed host is an exfiltration path);
the audit of what was reached. Actors: a prompt-injected agent (chooses the name, writes the reason), a member
without `policy:write`, a person misled by the reason, a request id of another work item. Decisions: only an
exact host (no widening to `*.com`); the right is the policy's own; deny lists and ceilings are re-judged at
approval; `opens` is server-built and the reason is escaped data; a request is decided only inside its own work
item (S67-15) under the row lock. Accepted: the opening is project-wide, and a run already running keeps its
list. A runner forging network reports is out of this slice.

## Consequences

Rollback: revert; no migration, `open_requests` is additive, and a policy version an approval wrote is an
ordinary version. Requests left open after a revert are closed by the old code at the next run end.

## Left for later work items

The runner's refusals in Network > Activity (cause 5: cumulative per `(host, port, reason)`, posted with
`layer="runner"`); "this step only" (a grant that outlives a run: a column or table and a `scope` field on the
decision, a contract change); the lifecycle of `tool`, `operation`, `scope`, wildcard, IP, `host:port` and path
requests; a status for expired requests (`CapabilityAsked.status`); refreshing `rule_levels`, `deny_paths` and
`budget` at resume; naming the people who can approve; the web console's Approve / Refuse (if not delivered with
this change).
