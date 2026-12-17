# 0250 — An operation's approval may depend on its arguments (`approval_when`)

> **See also [ADR 0257](0257-permissions-are-rules-a-person-can-read.md)** (2026-12-02): `approval_when` is the way an operation's author writes what a permission rule writes with `ask` and a condition; both compile into one decision function.

- **Status**: accepted, 2026-12-01 (merged in #2537), proposed 2026-11-29 by the product owner's request of that day (plan
  [PLAN-2026-11-29-agent-definition-and-approvals](../plan/PLAN-2026-11-29-agent-definition-and-approvals.md),
  stream S90)
- **Concerns**: `connector_operations` and `project_operation_policies` (a new `approval_when` column each),
  `AgentToolGrant` (`tranibor_api.schemas.agents`), `plugin-server.schema.json` (an operation's
  `approval_when`, through a `contract-change` PR), `services/broker.py` (`_tools_of_connectors`,
  `BrokerTool`, the call path of `routers/internal.py`), `services/actions.py` (`action_policy`),
  `services/connectors.py` (`policy_for_project`, `human_floor`), `GET /orgs/{org}/agents/{slug}/access`,
  `openapi.yaml`; amends [ADR 0034](0034-connectors-by-capability.md) (a policy per operation) and builds on
  [ADR 0128](0128-a-tool-grant-may-bind-its-arguments.md) (a grant may bind its arguments)

## Context

An operation's policy is one of `allowed`, `approval` or `forbidden` (ADR 0034). The organisation sets it,
a project may only make it stricter (`stricter`, `services/connectors.py:21`), a plugin's server or a
connector type may declare a floor (`human_floor`, `:54`), and a workflow's action may add an approval
(`TransitionAction.approval`). Every one of these levels judges **the operation**, never the call: Argo CD's
`sync` needs a person for every application or for none, and a payment needs one for 10 € as for 100,000 €.

ADR 0128 made the arguments matter, but only to **refuse**: a constraint the call leaves is a `400
arguments_outside_grant`. Nothing turns an `allowed` call into an `approval` because of what it sends
(checked on `main` at `57158af`: the only data-dependent approval is `rendered_approval`, which renders the
approvers of a workflow's action from the work item's fields, `services/actions.py:223-246`).

So an organisation that wants a person in the loop for production syncs or large payments has two choices,
both bad: put the whole operation under approval (people approve hundreds of harmless staging syncs and learn
to click without reading), or write a second MCP server per risk level.

The other agent platforms surveyed on 2026-11-29 decide this per call: OpenAI's Agents SDK
(`needs_approval` takes a function of the arguments), LangChain (`interrupt_on.when`), Google ADK
(`require_confirmation` as a callable), AWS AgentCore (Cedar `forbid`/`permit` over the call). Theirs is
code; ours must stay data, checked when it is written (ADR 0101).

## Decision

1. **`approval_when`: a JSON Schema the call's arguments are tested against.** When the arguments **match**
   it, the call needs a person: its effective policy becomes `approval` for that call only. The schema has
   the shape and the limits of ADR 0128's constraints: draft 2020-12, no `$ref`, `$dynamicRef`, `$id` or
   `$anchor`, at most 8 KiB of JSON, `{project}` replaced by the run's project slug in every string value
   before the test.

   ```yaml
   # Argo CD: staging is free, production is approved by a person
   approval_when: {properties: {application: {pattern: "-prod$"}}}
   # A payment: free up to 1,000, approved above (written as "not free", see 2)
   approval_when: {not: {properties: {amount: {type: number, maximum: 1000}}, required: [amount]}}
   ```

2. **It fails toward a person.** A JSON Schema's `properties` hold vacuously for an absent argument, and its
   numeric and string keywords ignore a value of another type, so a condition written in the natural way
   (`{properties: {env: {const: prod}}}`) **matches a call that omits `env`**: that call is approved by a
   person. To make a call free, it must positively satisfy what the author wrote as free, which is why the
   payment example above is written as "not (a number at most 1,000)": a string `"50"`, an absent amount and
   `1500` all need a person. The documentation teaches this form, and the `/access` answer (ADR 0127) shows
   the condition next to the tool. A condition that cannot be evaluated (an error in the validator) needs a
   person, never the reverse.

3. **Where it is written, each level only adding.** An approval is **added** by any level whose condition
   matches; no level removes one another level requires (union, where ADR 0128's constraints are an
   intersection: both directions fail closed).
   - **The plugin's server or the connector type** (`operations.<name>.approval_when` in
     `plugin-server.schema.json`; `OperationSpec.approval_when` for a built-in type): a floor, as
     `human_approval` is one. An organisation cannot remove it.
   - **The organisation's operation rule**: `connector_operations.approval_when`, set by
     `PATCH /orgs/{org}/connectors/{name}/operations/{operation}` (`null` clears it). It binds every agent in
     every project.
   - **The project's operation policy**: `project_operation_policies.approval_when`, set by
     `PUT /projects/{id}/operations/{connector}/{operation}`.
   - **The agent version**: an item of `mcp_servers[].tools` may be
     `{name, arguments?, approval_when?}`. A version that writes none serialises and digests as it did.
     The agent's author may make its own calls stricter, never looser.

4. **Computed per call, in one function.** The effective policy of a call is
   `stricter(human_floor(stricter(org, project)), conditional)`, where `conditional` is `approval` when any
   applicable `approval_when` matches the arguments (after `check_arguments`, which still refuses first) and
   `allowed` otherwise. The broker's call path (`routers/internal.py`, the read call, the governed write and
   the proposal) asks that function instead of reading `tool.needs_approval`, which becomes "needs approval
   for every call"; `action_policy` asks it for every `connector.call` effect of a workflow's action, on the
   rendered parameters, so a transition that pays 5,000 € waits for a person as an agent's call would. A
   script (ADR 0122) goes through the same path.

5. **The model is told before it calls.** A tool whose approval is conditional is announced with
   `readOnlyHint: false`, its description says "needs a human approval when its arguments match the
   condition below", and the condition is joined to the announcement as ADR 0128's constraints are. A call
   that matches is proposed exactly as an `approval` call is today (ADR 0035): a governed action in
   `pending_approval`, `202`, the same approvers (`approver_group`, else the default rule), and the action
   records **why** (`approval.reason`: the level whose condition matched, and the JSON path that made it
   match), which the approver reads in the console before anything else.

6. **Refused when written (ADR 0101).** A condition that is not a valid schema, uses a forbidden keyword or
   exceeds the size is a `422`; one that names an argument the operation's `input_schema` does not declare
   is a `422`; a condition written at a level whose own policy is already `approval` or `forbidden` is a
   `422` (it would never decide anything); an agent grant's condition whose pattern matches no operation is
   a `422`. A condition stored at a level that later becomes moot (the organisation raises the operation to
   `approval`) is kept, and `/access` marks it "inert: the operation already needs a person".

7. **Where no person can be asked, the matching call is refused.** An agent session and an assistant
   conversation are offered neither writes nor tools under approval (`services/agent_sessions.py:742`,
   `services/conversation_needs.py:67`). A read operation with a condition is still offered to them; a call
   that matches the condition is refused `403 approval_required`, telling the model that a person must do it
   through a workflow, and is never proposed. A write with a condition stays out of them, as every write
   does.

## What this does not cover

- **Semantic aliases**, as in ADR 0128: the condition is on what the call sends. An application addressed
  by id instead of name escapes a condition on the name unless the condition covers both, or ADR 0128's
  `arguments` refuses the alias.
- **Who approves depending on the arguments** (a director above 10,000 €): the approvers stay the
  operation's. A condition naming its own approver group is a later decision.
- **Conditions on anything other than the arguments** (the time of day, the run's cost so far, the number
  of calls): not decided.
- **Catalogue, extension and web tools**: they have no operation policy (ADR 0128 §5); a condition on them
  is refused.

## Consequences

- An organisation opens `sync` to every agent and still has a person for each production sync; the people
  who approve see only the calls that matter.
- The approval rule moves from "per tool, announced once" to "per call": the run journal, the action and the
  audit say which condition fired.
- A tool can now be announced as callable and still answer `202 pending_approval`; the agent learns the
  outcome of what it proposed only once S90-11 is delivered (the outcome of a proposed call returns to the
  run, under [ADR 0251](0251-an-agent-learns-what-became-of-what-it-proposed-and-an-approver-may-answer-it.md)), which is a prerequisite: without it, a conditional approval is a
  silent loss of work for the agent.

## Alternatives rejected

- **A condition language of our own** (`approval: {when: "amount > 1000"}`). It would be a second dialect to
  parse, document and fuzz; JSON Schema is what the operation declares and what ADR 0128 already validates.
- **Code (a Python or CEL predicate), as the SDKs do.** Our policies are data a person reads in `/access`
  and an auditor reads in the export (ADR 0249); a predicate is neither.
- **Cedar, as AgentCore does.** Expressive and analysable, but a second policy engine beside the operation
  rules, the argument constraints and the workflow's approvals. Reconsidered if conditions on more than the
  arguments are asked for.
- **A relaxing form** (`allowed_when` on an operation under `approval`). It would let a level remove a
  person another level asked for; the examples asked for are all written as "free, except when".

## Amendment, 2026-12-16: the console writes a condition as rules, and says it in words

`approval_when` stays a JSON Schema, with its limits and its evaluation; nothing of the contract changes. The
console no longer asks a person to write one. A form writes rules, "amount is at least 1000", joined by *any* or
*all*, and each rule is one fixed shape of schema. Every shape but *is given* matches a call that omits the
argument (§2: in doubt, a person), and the form says so.

The console puts a condition in words only when the form would write that very schema, to the last keyword;
any other is shown and edited as written. So a condition that looks like a rule and is looser, such as
`{properties: {amount: {minimum: 1000}}, required: [amount]}`, which frees a call without an amount, is never
presented as the safe one. This is not the condition language rejected above: nothing new is parsed, stored
or evaluated.

`apps/web/tests/fixtures/approval-conditions.json` holds each shape with calls that ask a person and calls that
do not. The console's tests hold the form to it, and `tests/web/test_approval_condition_shapes.py` plays it on
the evaluator the broker runs.
