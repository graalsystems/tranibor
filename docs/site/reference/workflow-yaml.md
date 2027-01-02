---
title: Workflow YAML
description: Every key of a Tranibor workflow, with its type, its default and what it does, and complete examples that the platform's own parser checks.
sidebar_position: 2
---

# Workflow YAML

A workflow is a state machine: **states** a work item can be in, **actors** who move it (agents,
people, the system, jobs, decision models), and **transitions** that say who moves it from where to
where, under which **gates**. This page lists every key. Both examples below are parsed by the
platform's own validator in the repository's tests, and the list of keys is checked against the
workflow schema: a key added to the schema without this page turns the build red.

Check a file before publishing it:

```bash
tranibor workflow validate ship-a-change.yaml
tranibor workflow show ship-a-change.yaml --process
```

## A complete example

The `ship-a-change` workflow of a development project: an agent refines the request, the product
owner approves the specification, an agent implements it under gates, another verifies, the platform
opens and merges the pull request, then deploys it with Argo CD once a release captain says so and a person
approves the plan.

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: ship-a-change
  version: 1
  description: Refinement, approval, implementation, verification, pull request, merge, release.
  inputs:
    type: object
    required: [ticket]
    properties:
      ticket: { type: string }
      priority: { type: string, enum: [low, high] }
actors:
  refiner: { type: agent, role: refine, model: "profile:standard" }
  owner: { type: human, group: product-owners, sla_hours: 24 }
  dev: { type: agent, role: implement, model: "profile:by_size" }
  checker: { type: agent, role: verify, model: "profile:standard" }
  ci: { type: system }
  captain: { type: human, group: release-captains, sla_hours: 4 }
states:
  inbox: { display: To triage, kind: wait, tracker: { status: Todo, label: "tranibor:inbox" } }
  refining: { display: Refining, tracker: { status: Refining } }
  awaiting_spec_approval: { display: Spec to approve, kind: wait, tracker: { status: Needs review } }
  ready: { display: Ready, tracker: { status: Ready } }
  in_progress: { display: In progress, tracker: { status: In progress } }
  verifying: { display: Verifying, tracker: { status: Verifying } }
  pr_open: { display: PR open, kind: wait, tracker: { status: In review } }
  merged: { display: "Merged, to deploy", kind: wait, tracker: { status: Merged } }
  deploying: { display: Deploying, tracker: { status: Merged } }
  deployed_prod: { display: In production, terminal: true, production: true, tracker: { status: Done } }
  needs_human: { display: Needs a human, kind: wait, tracker: { status: Blocked } }
  abandoned: { display: Abandoned, terminal: true, outcome: cancelled, tracker: { status: Cancelled } }
transitions:
  - id: t-refine
    from: inbox
    to: awaiting_spec_approval
    by: refiner
    outputs: [spec_markdown, size, risk]
    on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }
  - id: t-approve-spec
    from: awaiting_spec_approval
    to: ready
    by: owner
    on_reject: refining
    timeout_hours: 72
  - id: t-refine-again
    from: refining
    to: awaiting_spec_approval
    by: refiner
    on_fail: { to: refining, max_attempts: 2, escalate_to: needs_human }
  - id: t-implement
    from: ready
    to: in_progress
    by: dev
    inputs: [spec_markdown, allowed_paths]
    gates: [scope_respected, { name: diff_size_max, params: { files: 60 } }, no_secrets]
    on_fail: { to: ready, max_attempts: 2, escalate_to: needs_human }
  - id: t-verify
    from: in_progress
    to: verifying
    by: checker
    inputs: [spec_markdown]
    gates: [evidence_present]
    on_fail: { to: in_progress, max_attempts: 2, escalate_to: needs_human }
  - id: t-open-pr
    from: verifying
    to: pr_open
    by: ci
    does: open_pr
    pull_request: { draft: false }
    gates: [evidence_present]
    on_fail: { to: verifying, max_attempts: 2, escalate_to: needs_human }
  - id: t-merge
    from: pr_open
    to: merged
    by: ci
    does: merge_pr
    gates:
      - ci_green
      - review_approved
      - scans_ok
      - no_secrets
      - { name: diff_size_max, params: { files: 60 } }
      - { name: scope_respected, params: { over: work_item } }
    timeout_hours: 48
    on_fail: { to: in_progress, max_attempts: 3, escalate_to: needs_human }
  - id: t-ready
    from: merged
    to: deploying
    by: captain
    timeout_hours: 72
  - id: t-deploy
    from: deploying
    to: deployed_prod
    by: ci
    action:
      kind: delivery.deploy
      title: "Deploy {{ work_item.key }}: {{ work_item.title }}"
      effects:
        - effect: gitops.sync
      approval: { approvers: [{ role: approver }] }
    gates: [applications_healthy]
    timeout_hours: 24
    on_reject: merged
    on_fail: { to: merged, max_attempts: 3, escalate_to: needs_human }
  - id: t-abandon
    from: needs_human
    to: abandoned
    by: owner
    timeout_hours: 168
artifacts:
  diff: { show: facts, title: Changes }
budget:
  ticket_usd: 6
  on_exceeded: needs_human
a2a:
  skill: ship-a-change
  description: Ship a change through review and release.
  input_modes: [text/plain, application/json]
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
    on_timeout: needs_human
  needs_human:
    on_answer: resume
    on_abandon: abandoned
```

## Top level

| Key | Required | What it is |
| --- | --- | --- |
| `apiVersion` | yes | always `tranibor/v1` |
| `kind` | yes | always `Workflow` |
| `metadata` | yes | the workflow's name, version and inputs ([below](#metadata)) |
| `actors` | yes | who moves work items, by name ([below](#actors)) |
| `states` | yes | where a work item can be, by name ([below](#states)) |
| `transitions` | yes | who moves it from where to where ([below](#transitions)) |
| `defaults` | no | what happens on a question, a spent budget, a timeout ([below](#defaults)) |
| `budget` | no | what a work item may spend ([below](#budget)) |
| `artifacts` | no | how each output is typed and shown ([below](#artifacts)) |
| `a2a` | no | serve the workflow as an A2A skill ([below](#a2a)) |
| `parallel` | no | steps that start together from one state and meet in another ([below](#parallel)) |
| `initial` | no | the state a work item starts in; the first declared state when absent |

Names of states, actors and transition ids are lower-case letters, digits, `-` and `_`, 63 characters
at most.

## `metadata`

| Key | What it is |
| --- | --- |
| `name` | the workflow's name in the project: lower-case letters, digits and `-` |
| `version` | an integer from 1 |
| `description` | one sentence |
| `extends` | `template:<name>@<version>`: start from a shipped template |
| `inputs` | the JSON Schema of a work item's fields; every door (console, CLI, REST, MCP, A2A, triggers) checks fields against it. A top-level property left out when a work item is created takes its `default` |
| `attachments` | the files a person may hand to a work item (ADR 0201): `accept` (artifact types, 1 to 20, required), `min` (0 to 50, default 0), `max` (1 to 50, default 20); a step reads them through the reserved input `attachments` |
| `finding_types` | the finding types of this workflow, beside the platform's (`security`, `docs`, `ux`) and the plugins' (ADR 0217): a list of 30 at most of `name` (lower case, digits and hyphens, 32 characters at most, never a name the platform or a plugin owns), `title` (what the console shows, 80 characters at most) and optional `severities` (the severities a finding of this type may carry, a subset of `low`, `medium`, `high`, `critical`) and `description`; a finding of any other type is refused with a 422 naming the workflow and the allowed types |
| `requestable` | optional boolean, `true` when absent (ADR 0158, amended): `false` hides the workflow from the proposals a discussion makes on its own; needs bound to the workflow, the console and the API still start it. The organisation setting `start_workflows: bound` stops those proposals for every workflow |
| `catalogue` | how the workflow catalogue presents it: `title` (80 characters), `summary` (400), `tags` (12 at most); the engine ignores it |

## `actors`

Each actor has a `type`.

| `type` | Keys | What it is |
| --- | --- | --- |
| `agent` | `role` (required), `agent`, `model`, `effort`, `backend`, `playbook`, `max_turns`, `max_minutes`, `fresh_context`, `needs`, `services` | an agent run in a sandbox. `agent` names a registry agent (`slug` or `slug@version`) whose version sets the instructions, model, limits and budget ([Build an agent](../build/agents.md)). `model` is `profile:<name>`, `profile:by_size` (the default, by the work item's size) or a model id. `effort` (`auto`, `low`, `medium`, `high` or `max`; ADR 0255) is how hard the model thinks on this step, over the agent version's; absent means the version's, else `auto`. `backend` is the coding agent, the project's default otherwise. `playbook` names the instructions when there is no registry agent (the role's own otherwise). `fresh_context: true` starts without the previous runs' context: the step gets none of its former outputs, no commit to diff from and no advice to start from its earlier conclusion, only what a person refused (`human_feedback`) and the verdicts of a guarantee that refused its last run (ADR TRANIBOR-18). Without it, a step that runs again is given its previous run and told which of its declared inputs changed since. `needs` lists the connector kinds the agent works through (`[scm]` for a repository), which the project must connect; a workflow whose agents declare no `needs` (one written before 0.27.17) has them guessed from the role (`implement`, `review`… need an `scm`). `services` lists services of the platform's catalogue started beside this step only, as sidecars of its pod (ADR 0312): `playwright:1.66.1` gives it a headless Chromium at `BROWSER_CDP_URL`, `postgres:16` a database at `TEST_DATABASE_URL`; the deployment must offer them, and the step then runs on the deployment's per-run executor rather than a warm sandbox |
| `human` | `group`, `user` (at least one), `sla_hours`, `escalate_to` | a person decides in the console: a member of the identity provider's `group`, or the person `user` names by e-mail. With both, that person is asked first and the group may answer once `sla_hours` (24 by default) has passed. |
| `system` | none | the platform itself: opens or merges a pull request (`does`), proposes an action |
| `job` | `role` and `command` (required), `image`, `max_minutes`, `tools` | a command run in the step's sandbox, without a model: `command` is an argument list, never a shell line; `image` is a job image the operator named; `tools` lists the connector operations it may call with the run's token through the tool broker (ADR 0056 §4), each entry a `connector` and its `tools` patterns (at most 16 connectors, 1 to 32 patterns each). The facts it writes in `.tranibor/facts.json` are measured |
| `decision` | `role`, `questions`, `state` (required), `model`, `effort`, `timeout_seconds` | a decision model answers typed questions about the work item, without a sandbox. `state` lists what it reads (`title`, `description`, `labels`, `type`, `fields.<name>`, `outputs.<name>`). Each question writes an output `<name>` and `<name>_confidence`, which `when` reads |

A decision question has a `type`, `instructions` (what is asked, 2,000 characters) and, by type:
`yes_no` (nothing more), `choice` with `options` (2 to 100), `score` with ordered `levels` (2 to 10,
lowest first).

The roles of the core's playbooks (`triage`, `refine`, `plan`, `implement`, `verify`, `review`,
`brief`, `deliver`) keep their meaning. `custom` is a role without a playbook: its step names a registry
agent (`agent: <slug>`), which brings the instructions. A plugin brings its own with their playbooks: the
`software-delivery` plugin's `fix_ci`, `address_review`, `release_notes` and `verify_prod`. Any other
name is yours, and its playbook comes from the deployment (`TRANIBOR_PLAYBOOKS_DIR`).

## `states`

| Key | Default | What it is |
| --- | --- | --- |
| `display` | required | the name people read |
| `kind` | `work` | `work` (an actor is acting), `wait` (waiting for a person or an event) or `terminal` |
| `terminal` | `false` | the work item ends here |
| `outcome` | `success` | how a terminal state ends it: `success`, `declined` or `cancelled` |
| `production` | `false` | a production state, reachable only by an [action](#action) with an `approval` |
| `tracker` | | how an external tracker shows it: `status` and `label` |

## `transitions`

A transition has `from`, `to` and `by` (an actor).

| Key | What it is |
| --- | --- |
| `id` | a stable name for the transition; the console and the journal use it |
| `from` | a state, or `*agent` for any state an agent drives |
| `to` | the state it leads to |
| `by` | the actor that performs it |
| `gates` | the checks that must pass before the work item moves ([gates](#gates)): a name, or `name` and `params` |
| `inputs` | the documents and files the step receives |
| `outputs` | the documents the step must produce |
| `optional_outputs` | the outputs the step writes only when they apply: never required, read by `when`, never also in `outputs`, inline only ([below](#when)) |
| `output_types` | the type of each output: `markdown`, `json`, `mermaid`, `sarif`, `text`, `csv`, `html`, `pdf`, `docx`, `xlsx`, `pptx`, `png`, `jpeg`, `gif`, `webp`, `svg`, `mp4`, `webm`, `file`, `diff`, `level`, `metric`, `keyvalue` |
| `publish` | which outputs are shared with an audience once the step is accepted ([below](#publish)) |
| `when` | take this transition only when the work item's outputs match: the last step's answer, then the work item's values ([below](#when)) |
| `on_fail` | what happens when the step or a gate fails: `to`, `max_attempts`, `escalate_to` (all three required) |
| `on_reject` | for a human step: the state a rejection sends the work item to |
| `on_changes_requested` | for a review: like `on_fail`, when changes are requested |
| `repairs` | the outcome this transition repairs (`ci_failed`, `changes_requested`): it is taken when the work item meets that outcome, never on the normal path. A workflow that declares no `repairs:` (one written before 0.27.17) has its repairs guessed: an agent of role `fix_ci` repairs `ci_failed`, one of role `address_review` `changes_requested` |
| `review` | who reviews: `agents` (actor names), `humans` (`group`, and `required`: `always`, `by_policy` or `never`) |
| `timeout_hours` | how long the step may wait |
| `does` | what the platform does on a system transition: `open_pr` or `merge_pr` |
| `pull_request` | with `does: open_pr`: `draft: true` opens it as a draft |
| `task` | a form a person fills: `form` (a JSON Schema whose properties become fields), `title`, `instructions`, `attest` (what the person attests, word for word) |
| `action` | a governed action the system proposes ([below](#action)) |
| `spawn` | a fan-out: one child work item per element of a list ([below](#spawn)) |

### `when`

Every key is an output name some step of the workflow declares; every condition must hold. Among the
transitions leaving a state, the first whose `when` holds is taken, and one without `when` is the default.
A condition is a value (equal), a list (one of), or an object of `equals`, `in`, `not_in`, `gt`, `gte`,
`lt`, `lte`. A missing output never matches.

Where each name is read (ADR 0331):

1. **The last step's answer** (the last agent, job or decision step), for a name that step declares in
   `outputs` or `optional_outputs`, or wrote. A step that declares an output and does not write it leaves it missing: an older
   value of the same name never stands in for it.
2. **The work item's value**, for any other name: the latest version of the output of that name a step of
   the work item produced in its current pass (a triage's `risk` and `size`, read at the pull request).
   Only a single value is read: a text of at most 200 characters, a number or a boolean. A file, a
   document, a value a person or an application handed to the work item is never read.
3. Found in neither, the name is missing, and the condition does not hold.

An answer that exists only sometimes, such as the key of the work item a triage found this one duplicates,
goes in `optional_outputs` (ADR 0331, amendment of 2026-12-21): the agent is told it is optional, a missing
or `null` value is never sent back nor refused by `outputs_present`, and a `when` on it simply does not hold:

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: triage-closes-duplicates, version: 1 }
initial: inbox
actors:
  triager: { type: agent, role: triage }
  platform: { type: system }
  lead: { type: human, group: maintainers }
states:
  inbox: { display: To triage }
  triaged: { display: Triaged }
  duplicate: { display: Duplicate, terminal: true, outcome: cancelled }
  specifying: { display: To specify, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
transitions:
  - id: t-triage
    from: inbox
    to: triaged
    by: triager
    outputs: [size, risk]
    optional_outputs: [duplicate_of]  # the key of the open work item it duplicates, when it found one
  - { id: t-close-duplicate, from: triaged, to: duplicate, by: platform, when: { duplicate_of: { not_in: [""] } } }
  - { id: t-to-spec, from: triaged, to: specifying, by: platform }
  - { id: t-answer, from: needs_human, to: triaged, by: lead }
defaults:
  from_any_agent_state: { on_question: needs_human }
```

A `when` that names only outputs of the last step reads nothing else, as before. An organisation or
project policy does not require a person on a transition: a person's approval is a human step of the
workflow, and whoever may change the workflow decides when it is skipped (`approvals.*`,
`delivery.approvals.merge` and `review.require_human_for_risk` are refused when written, ADR 0101).
[Let a low-risk change skip the maintainer's approval](../use/workflows.md#let-a-low-risk-change-skip-the-maintainers-approval).

#### Measured outputs

Besides the outputs a workflow declares, `when` reads three outputs the platform measures on an agent's or
a job's step (ADR 0329): `changed_code`, `changed_tests` and `changed_docs`, each `true` when the step's own
commits changed at least one file of that kind. The runner measures them from git, from the commit the run
started at, never from the base branch: the earlier steps' work does not count. They are not declared, and
no step may declare them (`outputs.measured`); a value an agent writes under those names is dropped. A step
without a repository, or run by a runner built before ADR 0329, measures nothing, and a `when` on them takes the
default transition.

A changed file's kind, by these rules in order:

| Kind | Rule |
|:--|:--|
| `docs` | prose wherever it sits: `.md`, `.mdx`, `.markdown`, `.rst`, `.adoc`, `.asciidoc`; or a conventional name, bare or in `.txt`: `README`, `CHANGELOG`, `CHANGES`, `LICENSE`, `LICENCE`, `NOTICE`, `AUTHORS`, `CONTRIBUTING`, `COPYING`, `SECURITY` |
| `tests` | under a folder named `test`, `tests`, `__tests__`, `spec`, `specs`, `e2e`, `testdata` or `test_data`; or named as a test: `test_*.py`, `*_test.py`, `*_test.go`, `*_test.rb`, `*.test.ts`, `*.spec.js` (and `.jsx`, `.tsx`, `.mjs`, `.cjs`), `*_spec.rb`, `*Test.java`, `*Tests.kt`, `conftest.py` |
| `docs` | under a folder named `docs`, `doc` or `documentation` |
| `code` | everything else: sources, configuration, lock files, pipelines, images. What the rules do not recognise is code, so a workflow that re-tests on code re-tests on it |

The mapping is the platform's; a project cannot change it yet.

#### A step that runs again

A step that ran before on the work item (the same transition, or the same actor on another one) is given
its last run that ended `done`: its outputs (each text cut at 20 000 characters) and the head of the work
branch it left, the commit it judged. Both are written at the end of its `.tranibor/task.md`, with the
command that shows what changed since (`git diff <commit>..HEAD`). In the stage input they are
`previous_run` and `delivery.previous_run_head`.

#### A review that ran out of attempts

A work item escalated by a transition that declares `on_changes_requested` waits in `escalate_to` with the
request of the step that leaves it (usually the abandon). That request says how many times the review asked
for changes, and when its step declares no `on_reject`, **Send back** sends the work item to
`on_changes_requested.to` with the person's words as `human_feedback`; the review gets one more attempt.

### `publish`

An output of a ticket is read by whoever reads its project. `publish` shares it further, by itself, with
people who do not read the ticket: the key is an output's name, and `to` lists its audiences.

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: monthly-report, version: 1, description: "A report a person approves, then shared." }
actors:
  writer: { type: agent, role: refine, model: "profile:standard" }
  reviewer: { type: human, group: report-owners, sla_hours: 24 }
states:
  todo: { display: To write }
  to_approve: { display: To approve, kind: wait }
  needs_human: { display: Needs a human, kind: wait }
  done: { display: Done, terminal: true }
transitions:
  - id: t-write
    from: todo
    to: to_approve
    by: writer
    outputs: [report]
    on_fail: { to: todo, max_attempts: 2, escalate_to: needs_human }
  - id: t-approve
    from: to_approve
    to: done
    by: reviewer
    on_reject: todo
    timeout_hours: 72
    publish:
      report: { to: [project, { group: finance-readers }] }
defaults:
  from_any_agent_state: { on_question: needs_human, on_budget_exceeded: needs_human, on_timeout: needs_human }
```

An audience is `project` (the workflow's own), `organisation`, or `{ group: <name> }`, a group of the
organisation, whose name may hold `{project}` for the project's slug. There is no word for a person, nor for
anyone outside the organisation.

- **When.** On an agent's or a job's transition, its own outputs, once the result is accepted and its gates
  pass. On a person's transition, any output produced before it, once they approved. Nothing is published by a
  step that fails, asks a question, is sent back or is not answered in time.
- **What.** The version that was accepted: the one the step's run produced, or the one the ticket held when the
  person approved. A version written after that is not published until a step accepts it, and when the accepted one
  is gone, no other is published in its place. Readers open a copy from their **Artifacts** page, with nothing of
  the ticket. A level, a metric, a key-value and a diff are not shared.
- **In whose name.** A person's, who reads the ticket then: whom the workflow already publishes this output
  through, else the ticket's responsible person once they accepted it, else the person who started it. When there
  is none, nothing is published.
- **What it leaves to a person.** Restricted content is never published: the timeline asks somebody to share it by
  hand. What its owner stopped sharing stays so until they share it again, and a version they published by hand is
  shared with nobody else until a step accepts it.

Nothing of this fails the step. The ticket's timeline says what was published and to whom, or why it was not.

### `action`

`kind`, `title` and `effects` are required. Each effect has an `effect` (an operation of a
connector), `with` (its arguments) and `compensate` (how to undo it). `title`, `justification` and `params`
are rendered with the work item's fields and with what its steps wrote, see
[Send what a step wrote](#send-what-a-step-wrote); `not_before` delays it to a date taken from a field
(`fields.start_date - 10d`). `approval` asks people first: `approvers` (each a `role`, a `group`, and
`min` people), `step_up_minutes` (they must have signed in within that time), `separation_of_duties`
(the requester cannot approve) and `excluded` (people who may not decide, whatever their rank). A
`group` may read one field of the work item (`owners-{{ fields.tool }}`) and each `excluded` entry may
be one (`{{ fields.upn }}`): both are rendered when the action is proposed. An `excluded` entry may
also be exactly `{{ work_item.responsible }}`: it excludes whoever holds the work item when the action is
proposed and whoever holds it when it is decided, so a hand-over never opens the decision to the new holder.
A human step may be addressed the same way (`user: "{{ work_item.responsible }}"`): the work item's
accepted responsible person answers it, resolved when the request is listed or answered; an offered person
answers nothing. Add a `group` to let people answer while nobody has accepted the work item.

#### Send what a step wrote

An action's `title`, `justification` and `params` read an output by its name, `{{ outputs.<name> }}`. The effects
then read the parameters, so the approver sees exactly the text that leaves:

```yaml
action:
  kind: content.publish
  title: "Publish on X: {{ fields.topic }}"
  params: { text: "{{ outputs.x_post }}" }
  effects:
    - effect: connector.call
      with: { connector: social, operation: publish_post, arguments: { text: "{{ params.text }}" } }
```

- The value is the latest one: a person's edit of the output, or the content of a text file a step delivered.
- An output that is an object is read into (`{{ outputs.posts.linkedin }}`); written whole, it is JSON.
- A step of the workflow must declare the output (`outputs:`); saving the workflow is refused otherwise.
- A file somebody handed in under the name of an output no step has written yet is not that output.
- The step fails, and `on_fail` applies, when the output has no value, was written before the work item came back
  (a recurring work item), is longer than 200,000 characters, or when the work item read a
  restricted knowledge base: that content does not leave the platform through an action.

An output that is a file (an image, a PDF, a video) is sent the same way, as the whole value of a parameter:

```yaml
action:
  kind: content.publish
  title: "Publish on LinkedIn: {{ fields.topic }}"
  params: { text: "{{ outputs.post }}", deck: "{{ outputs.carousel }}" }
  effects:
    - effect: connector.call
      with:
        connector: social
        operation: publish_post
        arguments: { text: "{{ params.text }}", media: [{ file: "{{ params.deck }}" }] }
```

The action's page shows the file, and the version approved is the one that leaves, whatever a step writes
afterwards. The operation must ask for a file there: an argument whose schema has a `pattern` starting with
`^data:`, which the server receives as a `data:` URI. The files of one call weigh 32 MiB at most, and none goes
through an outpost.

#### Attach a file by its name

A server that needs a file under its name, a mail for instance, types the argument differently. An argument that the operation types `{ type: object, format: artifact }`, or as a list of such, takes a file of
the work item (ADR 0395). The workflow names the output:

```yaml
action:
  kind: quote.send
  title: "Send the quote"
  effects:
    - effect: connector.call
      with: { connector: post, operation: send, arguments: { attachment: { artifact: quote } } }
```

- When the action is proposed, the platform pins the version and the digest of the file. The approver sees its
  name, type, size and digest, and opens that version with their own rights. A file changed before the sending
  is not sent.
- The name means an output a **step** produced. A file that a caller sent (a person, an application, a mail) is
  never attached, whatever it is named.
- A restricted file, a file of another work item, more than 10 MiB a file or 20 MiB a call is refused.
- A call that carries a file waits for a person, even where the operation is `allowed`. Under `after_person`,
  the decision releases it only when it named that output, at that version: the deciding step must `publish` it.
- Only a plugin's server takes a file. A remote MCP server, a server at an outpost, a compensation, an agent's
  tool and a planned effect are refused.
- What the server answers to such a call is cut to short values, and what it says in an error is not kept.

#### Deploy with Argo CD

The effect `gitops.sync` deploys applications through a connector of the plugin `gitops-argocd`, without an
agent. When the action is proposed the platform has Argo CD read git again and reads what a sync would change:
the approver sees that plan, and what runs is the revision it names.

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata: { name: deploy-a-change, version: 1 }
actors:
  platform: { type: system }
  captain: { type: human, group: release-captains }
states:
  merged: { display: "Merged, to deploy", kind: wait }
  deploying: { display: Deploying }
  live: { display: In production, terminal: true, production: true }
  needs_human: { display: Needs a human, kind: wait }
  abandoned: { display: Abandoned, terminal: true, outcome: cancelled }
transitions:
  - { id: t-ready, from: merged, to: deploying, by: captain }
  - id: t-deploy
    from: deploying
    to: live
    by: platform
    action:
      kind: delivery.deploy
      title: "Deploy {{ work_item.key }}"
      effects:
        - effect: gitops.sync
          with: { applications: [billing-api] }
      approval: { approvers: [{ role: approver }] }
    gates: [applications_healthy]
    timeout_hours: 4
    on_reject: merged
    on_fail: { to: merged, max_attempts: 3, escalate_to: needs_human }
  - { id: t-abandon, from: needs_human, to: abandoned, by: captain }
```

A person says *ready* first, because what Argo CD deploys is built after the merge. A refusal and a failure go back
to that person: the action is proposed again only when they say so.

| `with` | Default | What it is |
| --- | --- | --- |
| `applications` | the project's `delivery.gitops.apps`, else its slug | the applications to deploy; `{project}` reads the project's slug |
| `connector` | the only one this project may sync with | the GitOps connector, when the organisation has several |
| `prune` | `false` | also delete what git no longer has |

A guarantee that waits after an action needs `timeout_hours`. Nothing is rolled back automatically: a
deployment that fails takes `on_fail`, to a person. The whole path is in
[Deploy with Argo CD](../../usage.md#deploy-with-argo-cd).

### `spawn`

`workflow` (the children's, in the same project), `for_each` (the list walked, such as
`fields.symbols` or `outputs.candidates`) and `title` are required; `fields` renders each child's
fields; `max_children` (20 by default), `succeeded` (the children's states that count as a success)
and `min_succeeded` decide when the transition passes.

## `defaults`

| Key | What it is |
| --- | --- |
| `from_any_agent_state.on_question` | where a work item goes when an agent asks a question |
| `from_any_agent_state.on_budget_exceeded` | where it goes when its budget is spent |
| `from_any_agent_state.on_timeout` | where it goes when a step runs out of time |
| `needs_human.on_answer` | `resume`: once a person answers, the work item goes back where it was |
| `needs_human.on_abandon` | where it goes when the person abandons it |

## `budget`

`ticket_usd` is what one work item may spend, which can only tighten the project's policy;
`on_exceeded` is the state a work item goes to when it is spent.

## `artifacts`

How each output is shown, by output name: `type` (`level`, `metric` or `keyvalue`), `title`, `show`
(`facts` on the work item's *About* card, `tab` by default, `hidden`), and for a scale either `scale`
(`risk`, `size`, `verdict`) or `levels` (each a `value`, a `title` and a `tone`: `neutral`, `info`,
`ok`, `warn`, `danger`), with `unit`, `min`, `max` and `better` (`higher` or `lower`) for a metric.

## `parallel`

Steps that leave one state at the same time and meet in another, so two independent checks of the same
work (a code review and a security review) take the time of the longer one, not of both. Each entry is
a group:

| Key | What it is |
| --- | --- |
| `from` | the state the steps leave together |
| `steps` | the `id` of each transition started at once: two to four, each from `from` to `join`, carried by an agent or a job |
| `join` | the state the work item moves to once every step passed |

Each step stays a transition of its own: its actor, `inputs`, `outputs`, gates, `on_fail` and
`on_changes_requested` apply to it alone, and each runs as its own run, under its own run budget and
queued for a runner slot like any other run (two runs where the executor has one free slot run one after
the other). While they run, the work item stays in `from`, and its page lists both runs.

- **Every step passed** (its result accepted, its gates green): the work item moves to `join`. The next
  step reads the outputs of all of them.
- **A step did not pass**: the others are let finish, not stopped, so their remarks are kept and what
  they spent is not thrown away. Then the first step, in the order of `steps`, that did not pass decides
  where the work item goes, as it would alone: its `on_changes_requested`, its `on_fail`, its escalation
  or its question. A question another step asked meanwhile is closed as superseded. When the work item
  comes back to `from`, every step runs again, the ones that passed too: they check the new change.
- A step of a group never suspends its sandbox across a question: the answer runs the group again.
- A group is for steps that read the same work. Two steps that both change the work item's branch would
  race on it: the validator cannot tell them apart, so keep such steps one after the other.

The validator refuses a group whose steps write an output of the same name (`parallel.output_clash`:
rename one, such as `security_verdict`), a step that is not a transition from `from` to `join`
(`parallel.step_route`) or that a person or the platform carries (`parallel.step_actor`), a step with
`when`, `repairs` or `publish` (`parallel.step_conditional`), and a transition without `when` that leaves
`from` beside the group (`parallel.competing_default`). [ADR 0330](../../adr/0330-two-steps-from-one-state-run-at-the-same-time.md)
says why.

## `a2a`

Serves the workflow as a skill of the A2A door: `skill` and `description` (required), `input_modes`
(`[text/plain]` by default). See [Start a workflow over A2A](../integrate/a2a.md).

## Gates

A gate checks; it does not trust what the agent says. The synchronous ones rule at once from the step's
result and the diff; the others wait for an event.

| Gate | Checks |
| --- | --- |
| `scope_respected` | what the step's run wrote stays inside the allowed paths (`params.paths`, else the run's) and out of the paths the policy forbids; with `params.over: work_item`, the work item's whole diff stays out of the forbidden paths and, when `params.paths` is given, inside them — the reading for a transition the platform takes |
| `diff_size_max` | the work item's whole change stays within `params.files` files and `params.lines` lines; without `params.files`, within the policy's `delivery.scope.max_diff_*` for the work item's size; generated files (`delivery.scope.diff_exclude`, lock files by default) are not counted ([Budgets and policies](../use/budgets-and-policies.md#how-large-a-change-may-be)) |
| `no_secrets` | the change adds no secret |
| `evidence_present` | the step brought its evidence (tests that ran, coverage) |
| `evidence_facts` | the facts a trade named are there, and comparable if asked |
| `outputs_present` | the declared outputs exist and are not empty |
| `outputs_in` | named outputs take an allowed value: `params.values` |
| `output_schema` | named outputs match a JSON Schema: `params.schemas` |
| `numbers_measured` | every number an agent writes comes from a measured document |
| `tool_called` | the tools the step required were really called, read from the ledger |
| `coverage_delta_min` | test coverage does not drop below the threshold |
| `docs_updated` | the branch updates the documentation when it changes anything else |
| `output_sections` | named Markdown outputs carry their required sections, no repository needed: `params.outputs`, `params.ordered` |
| `markdown_sections` | the documents the branch adds carry their required sections |
| `adr_number_free` | the number of an ADR the branch adds is not already taken |
| `already_fixed_proven` | the fix is already on the default branch, on measured evidence |
| `ci_green` | the project's CI passed on the pull request; with no check after an hour, a person is asked (waits) |
| `review_approved` | the pull request was approved (waits) |
| `scans_ok` | the security scans passed (waits) |
| `applications_healthy` | every application the transition's `gitops.sync` deployed runs the approved revision and is healthy; `params.grace_minutes` (10) is how long one that is neither is given (waits) |
| `provenance_signed` | the build's provenance is signed (waits) |
| `flag_present` | a high-risk work item names a feature flag that exists (waits) |
| `action_succeeded` | the transition's governed action succeeded (waits) |
| `external` | an external system reported its verdict (waits) |

## A second example: decisions, a job, conditions

A decision model sorts incoming bugs, a job reproduces the reproducible ones, the rest goes to a lead:

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: bug-triage
  version: 1
  description: A decision model sorts incoming bugs; a job reproduces them; a person takes the rest.
  inputs:
    type: object
    properties:
      ticket: { type: string }
  catalogue:
    title: Bug triage
    summary: Sort incoming bugs and reproduce the ones that can be.
    tags: [software, triage]
actors:
  sorter:
    type: decision
    role: triage
    state: [title, description, labels]
    questions:
      kind: { type: choice, instructions: "Is this a bug, a feature request or a question?", options: [bug, feature, question] }
      reproducible: { type: yes_no, instructions: "Does the report give steps to reproduce?" }
  reproducer: { type: job, role: reproduce, command: ["make", "reproduce"], max_minutes: 15 }
  lead: { type: human, group: developers, sla_hours: 8 }
states:
  inbox: { display: New, kind: wait }
  sorted: { display: Sorted }
  reproduced: { display: Reproduced, kind: wait }
  with_lead: { display: With the lead, kind: wait }
  closed: { display: Closed, terminal: true }
  declined: { display: Not a bug, terminal: true, outcome: declined }
transitions:
  - id: t-sort
    from: inbox
    to: sorted
    by: sorter
  - id: t-reproduce
    from: sorted
    to: reproduced
    by: reproducer
    when: { kind: bug, reproducible: true, reproducible_confidence: { gte: 0.8 } }
    outputs: [reproduction]
    gates: [outputs_present]
    on_fail: { to: sorted, max_attempts: 1, escalate_to: with_lead }
  - id: t-not-a-bug
    from: sorted
    to: declined
    by: sorter
    when: { kind: { in: [feature, question] } }
  - id: t-to-lead
    from: sorted
    to: with_lead
    by: sorter
  - id: t-close
    from: reproduced
    to: closed
    by: lead
  - id: t-close-by-hand
    from: with_lead
    to: closed
    by: lead
artifacts:
  reproduction: { show: tab, title: Reproduction }
budget:
  ticket_usd: 2
  on_exceeded: with_lead
```

## A third example: two reviews side by side

The code review and the security review of a documented change start together; the work item is secured
once both approve, and goes to be fixed when either asks for changes:

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: reviews-side-by-side
  version: 1
  description: The code review and the security review of a change run at the same time.
actors:
  writer: { type: agent, role: implement, model: "profile:standard" }
  reviewer: { type: agent, role: review, model: "profile:standard", fresh_context: true }
  security_reviewer: { type: agent, role: review, model: "profile:standard", fresh_context: true }
  responder: { type: agent, role: implement, model: "profile:standard" }
  lead: { type: human, group: maintainers, sla_hours: 8 }
states:
  todo: { display: To do, kind: wait }
  documented: { display: Documented }
  secured: { display: Reviewed and secured, kind: wait }
  addressing_review: { display: Addressing the review }
  done: { display: Done, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
  abandoned: { display: Abandoned, terminal: true, outcome: cancelled }
transitions:
  - id: t-document
    from: todo
    to: documented
    by: writer
    outputs: [docs_report]
  - id: t-review
    from: documented
    to: secured
    by: reviewer
    outputs: [review_markdown, verdict]
    gates: [{ name: outputs_in, params: { values: { verdict: [approve] } } }]
    on_changes_requested: { to: addressing_review, max_attempts: 2, escalate_to: needs_human }
  - id: t-security-review
    from: documented
    to: secured
    by: security_reviewer
    outputs: [security_review_markdown, security_verdict]
    gates: [{ name: outputs_in, params: { values: { security_verdict: [approve] } } }]
    on_changes_requested: { to: addressing_review, max_attempts: 2, escalate_to: needs_human }
  - id: t-address-review
    from: addressing_review
    to: documented
    by: responder
    inputs: [review_markdown, security_review_markdown]
    on_fail: { to: addressing_review, max_attempts: 2, escalate_to: needs_human }
  - id: t-accept
    from: secured
    to: done
    by: lead
    on_reject: addressing_review
  - id: t-abandon
    from: needs_human
    to: abandoned
    by: lead
parallel:
  - from: documented
    steps: [t-review, t-security-review]
    join: secured
defaults:
  from_any_agent_state: { on_question: needs_human }
  needs_human: { on_answer: resume, on_abandon: abandoned }
```

## When the validator refuses

Each problem has a code, a line and a column. The most frequent:

| Code | Means |
| --- | --- |
| `schema.json` | a key the schema does not know, or a value of the wrong type |
| `yaml.syntax` | the file is not YAML |
| `state.unknown`, `actor.unknown`, `gate.unknown` | a name that is not declared (or not a known gate) |
| `state.orphan`, `state.no_inbound` | a state nothing leads to |
| `workflow.no_terminal_state`, `workflow.terminal_unreachable` | the work item could never end |
| `transition.unbounded_retry` | an agent or job step that goes back to an earlier state without `on_fail.max_attempts` |
| `transition.does_requires_system` | `does` on a transition whose actor is not `system` |
| `workflow.no_verify_before_pr` | a pull request opened without a verification step (a warning) |
| `workflow.no_diff_gate_at_merge` | a transition that merges with no gate read on the diff (a warning) |
| `workflow.run_scope_on_system_step` | `scope_respected` without `over: work_item` on a transition the platform takes (a warning) |
| `actor.agent_unavailable` | an actor names an agent that does not exist, or that no run could load today (a warning) |
| `action.connector_unavailable` | an action calls a connector operation this project may not call today; the message says who changes it (a warning) |
| `publish.undeclared`, `publish.type` | `publish` names an output the step does not produce, or one whose type is not shared |
| `publish.sharing_off`, `publish.author`, `publish.unknown_group`, `publish.refused` | an audience whoever publishes the workflow could not share with by hand |
| `gate.scope_over_unknown` | an `over` of `scope_respected` that is not `work_item` |
| `parallel.output_clash`, `parallel.step_route`, `parallel.competing_default` | a [`parallel`](#parallel) group whose steps write the same output, do not go from `from` to `join`, or share their state with a default exit |

The complete list is in [Error codes](errors.md#workflow-validation).
