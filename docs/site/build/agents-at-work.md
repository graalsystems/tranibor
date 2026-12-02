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

Starting from a template is coming: a gallery under the description, from which a pick opens the builder
already filled in. It is not on the current release.

### From a repository or a file

Use this when the agent already exists as a definition somebody keeps in git.

1. Open **Agents**, then **Import** (`/agents/import`).
2. Type a github.com or gitlab.com **Repository URL**, with the **Branch, tag or commit** and the
   **Folder** if it is not the root. Or paste a definition (YAML or JSON) in the last field.
3. Press **Read**. Nothing is written yet. The page lists what the source holds, one line per item: its
   kind, its path, the notes, what the import ignored because the platform computes it, and what it cannot
   create here and why.
4. Press **Create** on the agent you want. The page remembers the exact commit and the digest of what you
   read; if the repository moved in between, the creation is refused and you read again.

The same from the command line, which previews first and then creates the one agent it found:

```bash
tranibor agent import https://github.com/acme/agents --ref v1.4.0 --path support --dry-run
tranibor agent import https://github.com/acme/agents --ref v1.4.0 --path support --slug support-triage
```

A definition is text, so an import brings no access with it: every tool it names stays closed until the
organisation offers it and a project grants it. A plugin, hosted sources and a skill with a script are listed
with their own gate (an administrator, or a second person for a plugin and a high-risk skill) and are not
created by this page. Details: [Agent features](../reference/agents-at-work.md#import).

**What you should see:** the agent's page, `active`, at version 1.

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
level above set.

Two content checks protect every run by default, for every project that did not write otherwise: the
**prompt injection check blocks** the stage before it starts, and **secret masking is on** at the model
gateway. An organisation administrator can forbid a project to loosen either, with the ceiling's
`guardrails` keys. See [Agent features](../reference/agents-at-work.md#content-checks-and-the-organisation-ceiling).

## 4. Try the draft

In the builder, the side panel has **Try it**. It runs the draft once on a sample input, in a project you
pick, without publishing it, under a budget capped at 0.50 USD. Read the answer, the tool calls and the
cost, change the instructions and try again.

Trying a draft over several turns, as a conversation whose cap holds across the turns, is coming. Today each
trial is one run.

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

The bounds are 10 requests per run and 3 waiting at a time. A refused request is not asked again in the same
run. Every step is audited (`capability.requested`, `capability.granted`, `capability.refused`).

**What you should see:** the request listed as granted with who answered, then "Proposed as version N: saved,
not released".

## What can go wrong

| Message or symptom | What it means |
| :-- | :-- |
| "The source changed since the preview. Read it again." | The repository moved between **Read** and **Create**. Read it again and check what changed |
| "Not created here: ..." on an imported item | A plugin, hosted sources or a script skill keep their own gate; install them where they are installed |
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
