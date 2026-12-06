# 0251 — An agent learns what became of what it proposed, and an approver may answer it

> **See also [ADR 0268](0268-a-person-decides-a-batch-of-proposed-actions-in-one-gesture.md)** (2026-12-05, proposed): a batch row may be excluded or edited, an edit under this ADR's §5 (a second approver confirms).

- **Status**: proposed, 2026-12-02, by the product owner's request of that day ("go with your
  recommendations", plan [PLAN-2026-11-29-agent-definition-and-approvals](../plan/PLAN-2026-11-29-agent-definition-and-approvals.md),
  decisions D3 and D4, story S90-02)
- **Concerns**: `services/broker.py` (`propose_call`, `_pending`), `packages/core/src/tranibor_core/tool_answer.py`,
  the frame server's tools (`packages/tools-mcp/src/tranibor_tools_mcp/tools.py`) and a new internal route,
  `stage-result.schema.json` and `context-pack.schema.json` (through a `contract-change` PR), the
  interpreter's human wait (`interpreter_parts/humans.py`) and the orchestrator's settlement signal
  (`apps/orchestrator/src/tranibor_orchestrator/activities/actions.py`), `ActionDecisionBody` and
  `services/actions.py` (`decide`), the console's decision box; amends
  [ADR 0035](0035-governed-actions-in-the-core.md) (governed actions) and builds on
  [ADR 0053](0053-agent-sandbox-as-built.md) (suspend around a human),
  [ADR 0223](0223-an-agent-that-cannot-reload-its-conversation-reads-a-recap-after-a-human-answer.md) (the recap)
  and [ADR 0250](0250-an-operation-s-approval-may-depend-on-its-arguments.md)

## Context

An agent that calls a tool under approval proposes a governed action and is answered `202` with the action's
id and `pending_approval` (`propose_call`, `services/broker.py:381-415`). From then on, nothing comes back to it
(checked on `main` at `52d4c22`):

- **The outcome is never told to the run.** The orchestrator signals a settled action only for
  `origin == transition` (`activities/actions.py:378-407`); an action whose origin is a tool notifies nobody.
  Its result stays in the action's journal; a rejection's reason, which a person must type
  (`services/actions.py:412-413`), is read only in the console.
- **A repeated call misreports it.** The same call is the same action (`call_id`), so the agent that asks again
  gets the action's real status under the message "proposed: a person approves it", and the model reads
  "NOT FINISHED YET … has no outcome yet" for a rejected or succeeded action (`tool_answer.py:141-144`;
  finding [#2535](https://github.com/graalsystems/tranibor/issues/2535)).
- **The person who decides can only say yes or no.** `ActionDecisionBody` is `approve | reject` with a reason
  (`schemas/actions.py:53-55`). A wrong argument (the wrong application, an amount off by a digit) can only be
  rejected, and the agent never learns why.

An allowed write is better served: the broker waits for its outcome for a bounded time
(`write_through_action`, a deployment setting, 30 s by default) and answers with the result.
That wait suits a workflow that runs in seconds, not a person who approves in an hour. A question to a person
already has the right shape: the step ends `needs_human`, the interpreter suspends the run's sandbox and resumes
the same run when the person answers (ADR 0053 §4), or starts a new run that reads a recap (ADR 0223).

ADR 0250 makes approvals per call: an agent will meet `202` more often and on tools it believed callable. Without
this decision, a conditional approval is a silent loss of work for the agent.

## Decision

1. **A repeated call says what became of its action.** `propose_call` answers by the action's status:
   `pending_approval` and `approved`/`running`/`awaiting_evidence` as "proposed" or "under way" with `202`;
   `rejected` with the decision's reason, `succeeded` with the effect's result (as an allowed write's answer has
   it), `failed` with the error and what was compensated, each with `200` and a status the model reads in its own words
   (`tool_answer`). `in_doubt` keeps ADR 0149's answer. This is a bug fix (S90-06), recorded here because the
   rest builds on it.

2. **A frame tool reads the run's own proposals.** `get_action {action}` answers the action's status, its
   decisions (who decided is a role, not a name: `approver`), the reason of a rejection, and the result or the
   error once settled. It is served through a new internal route, `GET /internal/runs/{id}/actions/{action}`,
   for an action this run proposed (`proposed_by.run_id`); any other id answers `404`. The reason a person
   wrote reaches the model **as data** (the injection guard reads it like any text from outside the frame).

3. **An agent may wait for what it proposed, the way it waits for a person.** A step may end `needs_human`
   naming the actions it waits for (`awaits_actions: [ids]` in the stage result, at most 10, each proposed by
   this run). The interpreter then waits for each of them to settle instead of for an answer, bounded by the
   step's human SLA (`sla_hours`, 24 h by default) and by the run's own suspension bound
   (`sandbox.suspend_max_hours`); the orchestrator signals `action_settled` for an action whose origin is a tool
   and whose run waits for it, as it does for a transition's. When the last one settles, the run resumes as after
   a human answer (ADR 0053 §4): the same run in its sandbox where the executor suspends, otherwise a new run with
   the recap (ADR 0223), whose answer lists each action's outcome. A wait that times out ends as an unanswered
   human step does. The interpreter's change carries a `workflow.patched` marker and a replayed history
   (`tests/replay/`).

4. **What a step did not wait for is told to the next one.** When a tool's action settles after its run ended,
   the orchestrator records the outcome on the work item (an event through the internal API, as every tracker
   write is) and the next stage's context pack lists the actions the previous stages proposed and did not see
   settle, with their outcome and a rejection's reason (`proposed_actions` in `context-pack.schema.json`).

5. **An approver may reject with a message, and approve with changed arguments where a second person confirms
   the change.**
   - The reason of a rejection is what the agent reads (2, 3, 4). The console says so above the field. An
     approval may carry a note too, which the agent reads the same way.
   - `ActionDecisionBody` gains `arguments`: approve **with changes**. The changed arguments are checked as a
     new call would be (the operation's `input_schema`, ADR 0128's constraints at every level, ADR 0250's
     conditions), and the action keeps both versions and who changed what.
   - Whoever changes the arguments becomes the author of the changed call, so separation of duties applies to
     them: their decision counts as one approval, and **another approver must approve the changed call**. An
     action whose rule needs one approval (`min: 1`) cannot be approved with changes: the request is refused
     `422` with "reject with a message; the agent proposes again". A change by the agent's owner is refused as
     their approval already is.
   - Changes apply to an action proposed by a tool call only. A workflow's action renders its parameters from
     the work item: the fix is to change the work item.

6. **Not added: "approve always", "approve for this run".** A class of calls that should not wait for a person
   is written as a rule an administrator owns and an auditor reads: the operation's policy, or ADR 0250's
   `approval_when`. A standing approval given from the decision box would be a policy written nowhere.

## Consequences

- The agent stops reporting success for what a person refused, and can correct a proposal from the reason it is
  given.
- A step that proposes and waits costs one run where the executor suspends (ADR 0053), as a question does.
- Approvers fix a wrong argument without losing the agent's work, at the price of a second approver; a small team
  with one approver rejects with a message.
- The stage result and the context pack change: two `contract-change` PRs (S90-11), and the interpreter's change
  needs its replayed history.

## Alternatives rejected

- **Waiting in the tool call, as an allowed write does.** A person's approval takes minutes to days; a tool call
  held open that long holds the run, its sandbox and its model session. The 30-second wait stays for allowed
  writes.
- **Pushing the outcome into the running agent's session.** ACP has no message the platform can inject into a
  turn in progress; the frame tool and the resume are what every backend supports.
- **Letting the approver change the arguments alone.** The person who writes the call would also be its only
  approver: separation of duties (ADR 0035) is the reason the action exists.
- **"Approve always" for a run, an agent or a day.** See 6.
