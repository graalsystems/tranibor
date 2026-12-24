---
title: Agents at work, end to end
description: Create or import an agent, choose its model and effort, set its permissions and read them in plain words, try it, run it in a workflow, watch the step cards and answer what it asks for.
sidebar_position: 2.5
---

# Agents at work, end to end

One walkthrough, from an agent that does not exist to an agent that ran in a workflow, asked for a tool it
lacked, and was given it. [Build an agent](agents.md) explains what an agent is; this page follows one
through every screen that decides how it behaves.

**What you will be able to do:**

- create an agent from a description, or import it from a repository or a file;
- choose its model, its provider and how hard it thinks;
- write its permissions, read them as sentences and try a call against them;
- try the draft before you publish it;
- run it in a workflow and read the step cards and the run;
- answer a request for a tool it lacks, and add that tool to the agent.

**Before you start:**

- an organisation administrator for the steps that declare a provider or set the organisation's ceiling;
  **Developer** or above on the project for the rest;
- a project with a workflow you can publish (here `acme:billing-api`);
- for the last step, an agent run that lacks something: the page shows how to provoke one.

## 1. Create the agent

There are two ways in. Both end on the agent's page, at version 1.

### From a description

1. Open **Agents**, then **New agent**.
2. Give it a **Name** and say **What should it do?** in at least a few sentences.
3. Press **Draft it for me** and a model drafts the instructions; nothing is saved. Press **Start from a
   blank form** to write them yourself.
4. Read the draft. The agent builder opens with it filled in; press **Create and activate**, or **Save as
   draft** to keep it out of workflows until you activate it.

Or start from a template: under the description, **Start from a template** offers three starters the console
ships (a release notes writer, an issue triager, a change reviewer) and the agents of the catalogue. A pick
opens the builder already filled in; nothing is saved until you create the agent. A starter carries
instructions only, no tool and no connector, so it runs in any project. A catalogue entry carries only its
name and summary: its skills and instructions are not copied, so write them in the builder.

### From a repository or a file

Use this when the agent already exists as a definition somebody keeps in git.

1. Open **Agents**, then **Import** (`/agents/import`).
2. Type a github.com or gitlab.com **Repository URL**, with the **Branch, tag or commit** and the
   **Folder** if it is not the root. Or paste a definition (YAML or JSON) in the last field.
3. Press **Read**. Nothing is written yet. The page lists what the source holds, one line per item: its
   kind, its path, the notes, what the import ignored because the platform computes it, and what it cannot
   create here and why.
4. Every item that has a gate to go through is ticked. Untick what you do not want, then press **Apply N
   items**. The page remembers the exact commit and the digest of what you read; if the repository moved in
   between, nothing is created and you read again.
5. Read the answer, one line per item with its reason, in three groups: **Created**, **Waiting for a
   person** (with who it waits for) and **Refused**. One refusal does not undo the others.

The same from the command line, which previews first and then applies every item with a gate, or only the
ones you name with `--item`:

```bash
tranibor agent import https://github.com/acme/agents --ref v1.4.0 --path support --dry-run
tranibor agent import https://github.com/acme/agents --ref v1.4.0 --path support
tranibor agent import https://github.com/acme/agents --ref v1.4.0 --item support/agent.yaml
tranibor agent import https://github.com/acme/agents --ref v1.4.0 --item support/agent.yaml --slug support-triage
```

A definition is text, so an import brings no access with it: every tool it names stays closed until the
organisation offers it and a project grants it. What happens to each kind of item:

- a declarative agent is created, and so is an A2A card (read live from its address; a card that asks for
  authentication is refused);
- a plugin found in the repository is **not installed**: it becomes an install request that a second
  administrator approves, and the approval fetches the same commit again;
- a hosted agent's folder (a `hosted.yaml` with an entry point) is created as a hosted agent whose build
  starts pending, and it reaches production through the release gate of its policy;
- a skill rated low or medium is approved, a high-risk one waits for a second reviewer, and a skill with a
  script stays listed: it is not created by this page.

Details and gates: [Agent features](../reference/agents-at-work.md#import).

**What you should see:** the agent's page, `active`, at version 1, for a created agent; a request waiting
for a second person for a plugin.

## 2. Choose the model, the provider and the effort

Open the agent's builder (**Agents**, your agent, **Edit** on its definition) and the **Model and runtime** section.

1. **Model**: a profile (`profile:standard`) follows the project's mapping, a model name is fixed. Each
   model shows the mark of the provider that serves it.
2. **Reasoning effort**: `auto`, `low`, `medium`, `high` or `max`. More thinking is slower and dearer, and a
   step can ask for its own effort later. `auto` leaves the choice to the provider.

By API, the same two choices are keys of the version's `spec`:

```json
{
  "spec": {
    "model": "profile:strong",
    "effort": "high"
  }
}
```

Where the model comes from is a provider your organisation declared. If the model you want is not in the
list, declare its provider:

1. As an organisation administrator, open **Administration**, **Models**, then **Providers**
   (`/admin/models/providers`).
2. Under **Add a provider**, choose the **Kind** (`openrouter`, `litellm`, `openai-compatible`), a **Name**
   and, except for OpenRouter whose address is fixed, a **Base URL**. Press **Add the provider**.
3. Type its key in **Key**. It is sealed, never shown again and never written to the audit log. Press
   **Test**: the status becomes **Working** or says why not.
4. If the status asks for a host to be opened, open it in **Administration**, **Network**, then test again.

**What you should see:** the provider with its mark and the status **Working**, and its models in
**Models**. Several providers can coexist; a model always names the one that serves it, and a run never falls
back to another provider silently.

## 3. Set the permissions and read them in plain words

Permissions are rules in the project's policy, one line each, in three lists: `deny` (never), `ask` (a person
decides) and `allow`. A rule names a tool, an operation, a command, a path, a host or a model.

1. Open the project's **Settings**, then **Guardrails**, and the **Policy** section.
2. Add a `permissions` block, then press **Save the policy**:

```yaml
apiVersion: tranibor/v1
kind: Policy
metadata:
  name: billing-api
  version: 3
  description: "Billing API: nothing destructive, production syncs need a person."
permissions:
  deny:
    - "mcp:github/delete_*"
    - "shell(terraform apply*)"
    - "egress(*.example.com)"
  ask:
    - "connector:argocd.sync(application=*-prod)"
content:
  pii:
    mode: mask
    types: [email, iban, card]
  grounding:
    mode: warn
    min_score: 0.6
```

3. Open **Permissions**, in the same section. Each rule is a sentence, grouped **Never**, **A person
   decides** and **Allowed**, with the level that wrote it:

   | Rule | What the console says |
   | :-- | :-- |
   | `mcp:github/delete_*` | Agents in this project may not call the delete tools of the GitHub server. |
   | `shell(terraform apply*)` | Agents in this project may not run shell commands that start with `terraform apply`. |
   | `egress(*.example.com)` | Runs in this project may not reach any host under example.com. |
   | `connector:argocd.sync(application=*-prod)` | A person must approve calls of the sync operation of the Argo CD connector when application ends in -prod. |

   **Add a permission rule** builds a rule from pickers and shows the sentence as you build it.
4. Press **Try a call**, describe one call (its kind, its target, its arguments) and read the verdict. It
   is the same decision a run gets, so you see which rule decided and what each level said. A try writes
   nothing.
5. Open the agent's page, tab **Access**. **Guardrails** shows what applies to this agent after the
   organisation, the project and the agent's own version have all spoken, each with where it comes from. A
   lock means the organisation's ceiling forbids changing it.

The strictest level wins and `deny` beats `ask`, which beats `allow`. A level can only tighten what the
level above set. The decision is the same in the console's tester, at the model gateway, in the runner's
shell, read and write checks and at the egress proxy. In the runner an `ask` is a refusal: the agent
answers it with a capability request (step 7). Shell rules match the command as written, not what a script
it runs does.

The `content` block of the example is the project's **content guardrails**. Each key is a floor that a lower
level can only raise:

- `pii` masks (`[PII:email]` in place of the value) or blocks personal data of the listed types, in what the
  agent reads and in what it says;
- `grounding` checks an answer against the passages the run's knowledge search returned;
- `moderation` and `denied_topics` (not in the example) are judged by a small model that your deployment must
  provide: without one, a policy that asks for either is refused.

A `block` stops the step, which fails with the reason `content_blocked`; a `mask` rewrites the text. Every
check that found something is audited as `security.content_checked`, with counts and never the text. Read
the limits in [Agent features](../reference/agents-at-work.md#content-checks-and-the-organisation-ceiling)
before relying on them.

Two content checks protect every run by default, for every project that did not write otherwise: the
**prompt injection check blocks** the stage before it starts, and **secret masking is on** at the model
gateway. An organisation administrator can forbid a project to loosen either, with the ceiling's
`guardrails` keys. See [Agent features](../reference/agents-at-work.md#content-checks-and-the-organisation-ceiling).

## 4. Try the draft

In the builder, the side panel has **Try it**. It runs the draft once on a sample input, in a project you
pick, without publishing it, under a budget capped at 0.50 USD. Read the answer, the tool calls and the
cost, change the instructions and try again.

**Try it** is a conversation: write a message, read the answer, the tool calls and the cost of the turn,
then write the next one. The 0.50 USD cap holds across all the turns, the panel shows what is left, and once
it is spent a further turn is refused. **New conversation** starts again with a fresh cap. Earlier turns are
replayed to the model as text, not as its own messages, so a long conversation may not behave exactly like a
real one.

## 5. Run it in a workflow

Name the agent in a workflow step, and say how hard it thinks on that step if the version's effort is not
the right one:

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: release-notes
  version: 2
  description: An agent drafts the release notes of a change with a high effort, a person approves them.
  inputs:
    type: object
    required: [ticket]
    properties:
      ticket: { type: string }
actors:
  writer: { type: agent, role: release_notes, agent: release-notes, effort: high }
  owner: { type: human, group: product-owners, sla_hours: 24 }
states:
  inbox: { display: To write, kind: wait }
  review: { display: To approve, kind: wait }
  published: { display: Published, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
  dropped: { display: Dropped, terminal: true, outcome: cancelled }
transitions:
  - id: t-draft
    from: inbox
    to: review
    by: writer
    outputs: [release_notes]
    gates: [outputs_present]
    on_fail: { to: inbox, max_attempts: 2, escalate_to: needs_human }
  - id: t-approve
    from: review
    to: published
    by: owner
    on_reject: inbox
  - id: t-drop
    from: needs_human
    to: dropped
    by: owner
defaults:
  from_any_agent_state:
    on_question: needs_human
    on_budget_exceeded: needs_human
    on_timeout: needs_human
  needs_human:
    on_answer: resume
    on_abandon: dropped
```

```bash
tranibor workflow validate release-notes.yaml
tranibor workflow push billing-api release-notes.yaml
tranibor items create billing-api --title "Release notes for 1.8" --workflow release-notes --field ticket=BILL-212
```

You can also add an agent step in the console: open the workflow, then **Actors**, and add an agent step with
its effort. The step's effort wins over the version's.

## 6. Watch the step cards and the run

1. Open the work item (`/p/<project>/items/<id>`) and its **Journey** card. Each step is a card that says who
   acts and how: for an agent, its model, the mark of its provider and a four-bar gauge of its effort; for a
   person, their group and delay.
2. Open the run of the step. Its header shows the effort the step **applied**, for example "High effort",
   and its journal says which provider parameter carried it. A model that does not reason runs at `auto`,
   and the run records it.

**What you should see:** the card of `writer` reads "High effort" with the mark of its model's provider.

## 7. Handle a capability request

An agent that lacks a tool, an operation or a host does not fail on it: it calls `request_capability` with
what it needs and why. What happens next:

1. The organisation's ceiling and the project's `deny` rules answer first. A forbidden capability is refused
   at once, with the rule, and nobody is asked.
2. Otherwise a request waits for a person, with the kind, the name and the agent's reason. Approve or reject
   it like any other request that waits for a person ([Decisions](../use/decisions.md)).
3. An approval is a **grant for that run only**. It is not a change to the agent.
4. Open the agent's page, tab **Access**, card **What it asked for**. A granted request has a button **Add
   it to the agent**. It saves a **proposed version** (the latest version plus that one line), not released:
   publish it through the usual gates, or leave it.

If the host or the operation is not open to the organisation, the version alone cannot carry it. The card
then says so under the request and links the page where it is decided: the egress request that waits for an
administrator, or the operation's policy. A proposal above the organisation's ceiling is refused when you
press the button, not later at release.

The bounds are 10 requests per run and 3 waiting at a time. A refused request is not asked again in the same
run. A request still waiting when its run ends is closed and audited as expired. Every step is audited
(`capability.requested`, `capability.granted`, `capability.refused`, `capability.expired`).

**What you should see:** the request listed as granted with who answered, then "Proposed as version N: saved,
not released".

## What can go wrong

| Message or symptom | What it means |
| :-- | :-- |
| "The source changed since the preview. Read it again." | The repository moved between **Read** and **Create**. Read it again and check what changed |
| "Not created here: ..." on an imported item | A skill with a script, or hosted sources without a `hosted.yaml` entry point, are listed only; publish them where they are published |
| An imported plugin is under **Waiting for a person** | A second administrator must approve the install request; nothing is installed until then |
| A turn of **Try it** is refused | The 0.50 USD cap of the conversation is spent; press **New conversation** |
| A step failed with `content_blocked` | A content guardrail in `block` mode found something; the audit event names the guard, never the text |
| A provider stays **No key** or **Last test failed** | Type the key, then **Test**; if the host is closed, open it in **Network** |
| A permission rule is refused when you save the policy | The error names the list, the index and the character; a rule must follow one of the seven forms |
| A saved policy is refused for loosening the ceiling | The organisation forbids it; read the lock in **Guardrails** and ask an organisation administrator |
| The run records `auto` although you chose an effort | The model does not reason; the run says so in its journal |
| **Add it to the agent** is missing | The request is not granted yet, or you may not publish this agent |

## Go further

- [Agent features](../reference/agents-at-work.md): the scale of effort, the seven rule forms, the provider
  kinds, the import gates and the ceiling's keys, one short section each.
- [Build an agent](agents.md): the agent registry, versions and agents written in code.
- [Budgets and policies](../use/budgets-and-policies.md): the policy and the ceiling.
- [Decisions](../use/decisions.md): approving what waits for a person.
