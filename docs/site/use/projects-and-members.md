---
title: Projects and members
description: Create a project, check what it still lacks, invite people and give them the right role.
sidebar_position: 1
---

# Projects and members

A project is where a team's work runs: its workflows, its connectors, its policy, its people. This
page shows how to create one and who can do what in it.

**What you will be able to do**

- Create a project, with or without a template, with or without a code repository.
- Read the readiness list and fix what the project still lacks.
- Invite people and give them a role on the organisation or on one project.
- Link a person to their accounts on GitHub, GitLab or Forgejo.
- Give an application its own account on a project.

## Before you start

- To create a project: the **Organisation admin** role, or any role in the organisation once an administrator set
  **Admin → Settings → Who creates projects** to **Every member**. Whoever creates a project owns it.
- To invite people to a project or change its settings: the **Project owner** role on it.

## Create a project

### From the console

1. Open **Projects** in the sidebar and press **New project**.
2. Answer **What does this project deliver?**:
   - **Software, from a code repository**: agents plan, change and deliver the code of a repository.
     Pick a **Stack template**, or **None — I wire my connectors myself**.
   - **A business process, no code repository**: HR onboarding, purchasing, legal, support. Pick a
     **Workflow** from the library; it becomes the project's default.
3. **Identifier (slug)**: lowercase letters, digits and dashes, for example `billing-api`. It is in
   every address and cannot be changed later. **Display name**: what people read.
4. For software: the **Repository** (`owner/name` or an https address) and the **Main language**.
5. **Tracker (where tickets come from)**: **Tranibor (requests are filed here)**, **GitHub Issues /
   Projects**, **Jira** or **GitLab**. A Slack channel for notifications is optional.
6. Read the summary and press **Create and provision** (with a template) or **Create**.

If a step fails half-way, the wizard keeps what was already created: press **Retry**, and it goes on
from there.

### From the command line

```bash
tranibor projects create billing-api --name "Billing API" --repo https://github.com/acme/billing-api --template github-software-delivery
tranibor projects provision billing-api --follow
```

A project without a repository files its requests in Tranibor itself:

```bash
tranibor projects create onboarding --name "Employee onboarding"
```

Without a template, a project with a repository gets the `default-simple` workflow, which delivers code,
and a project without one gets `default-request`, which delivers none. `default-simple`'s checks are the
`software-delivery` plugin's: on a deployment that does not install it, a project with a repository gets
`default-request` too.

### Which template

| Template | When |
| :-- | :-- |
| `github-software-delivery` | A software team on GitHub Actions: fixes, studies that end in a decision record, features with three human approvals |
| `software-delivery-governed` | Changes that must pass everything: an approved decision record, mutation testing, security and compliance reviews decided by people |
| `github-tekton-argo-k8s` | You run your own CI (Tekton) and deployment (Argo CD) on Kubernetes |
| `github-aca` | You are on Azure and run agents as Container Apps jobs |
| `joiners-leavers` | HR arrivals and departures, with no repository; every write into another system is approved |
| none | You attach the connectors and the workflow yourself |

A template brings the workflows, the policy and the agents those workflows name. Agents enter the
organisation the first time a project is born from the template; an agent the organisation already
has is never overwritten.

## Check what the project still lacks

Open the project's **Settings**. The first page shows the **readiness** list: one line per thing the
project needs, its state, and who can fix it.

| State | Meaning |
| :-- | :-- |
| Done | Configured and working |
| To check | It works, but deserves a look: a demo stand-in, a connector not tested for a week |
| To do | The project cannot run as intended until this is fixed |
| Not needed | No workflow of the project uses it |

The card's header sums it up: **Ready to run**, or how many lines are left to do.

Each open line has a **Fix** link to the page that fixes it. When you cannot fix it yourself, the line
says whom to ask: a project owner, the organisation admin, the platform operator, or someone outside
Tranibor (your identity provider, a vendor). The project's **Overview** shows the same list as a
**Getting started** card until nothing is left to do.

```bash
tranibor projects readiness billing-api
```

The readiness list is read from what is stored: the last connector tests, the policy, the members, the
workflows. It does not call the outside systems. Press **Test** on a connector to refresh it.

## The settings, group by group

| Group | What it holds |
| :-- | :-- |
| **General** | Name, status, repository, the commands that prove the work (tests, lint, type checks) and the facts that prove production is healthy |
| **Connections** | The tracker, the repository, the deployment, the agent runtime; notifications |
| **Agents** | The backend and models agents run on, the tools they may call, A2A, knowledge and memory |
| **Guardrails** | The policy, and the hosts a run may reach |
| **People** | Who can open the project, who works on it, and the applications that call it |
| **Danger zone** | Suspend or archive the project (its owner may); erase it for good (an administrator) |

Each section saves on its own. If someone else saved the same settings in between, the console reads
them again and merges; if it cannot, it asks you to reload the page.

## Invite people and give them roles

Roles go from least to most: **Viewer**, **Developer**, **Release captain**, **Project owner**,
**Organisation admin**. See [Members and roles](../concepts.md#members-and-roles) for what each one
adds.

Adding somebody to a project also opens **its code** to them: in a discussion, an assistant that has the code
readers (Ask does) searches and reads the project's repositories for that person, through the project's source
control connector, even when their own account on the forge cannot see them. Any role on the project is enough,
and so is being an organisation admin; a role on the whole organisation below that is not.

### On one project

1. Open the project, then **Members** in the sidebar.
2. In **Members of this project**, type the person's **Member e-mail**, pick the **Role**, and press
   **Invite**.

### On the whole organisation

1. Open **Admin › Members**.
2. Type the **Member e-mail**, choose the **Scope**: **The whole organisation** or one project, pick
   the **Role**, and press **Invite**.

A project role **adds** to the organisation role: someone who is a developer of the organisation is
at least a developer on every project. To give someone less on one project, give them less on the
organisation.

To open nothing by default, give a person **Member, no project** on the organisation: they have their space
and their discussions, read the knowledge bases open to the whole organisation, and see no team project.
Then give them a role on each project they work on. Roles on a project are given one by one: an identity
provider's groups do not give them.

### A confidential project

A project can be kept to its own members, for payroll, people or a client's file. In it, only the project's
role counts: an organisation role adds nothing and opens nothing, and the project, its work items, runs and
knowledge bases are absent from every list, search and assistant of someone without a role on it. Only its
members with a role that controls work items (**Developer** and above) start work in it.

An organisation administrator without a role on it keeps the audit journal, the amounts of the cost report
(with the project's name) and the list of members. They can give themselves a role on it, which the audit
journal records. An owner of all the organisation's projects reads the audit journal too, and nothing else of it.

To mark a project, be a member of it with the right to change its settings:

1. Open the project's **Settings**, then **People**.
2. Under **Who can open this project**, turn on **Keep this project to its members**.
3. Read who keeps access and who loses it, then press **Keep to members**. Turning it off asks the same way.
   If you have no role on the organisation, the console cannot name the people who only have one.

A marked project shows **Confidential** beside its name, on its pages and in the projects list.

An organisation administrator with no role on a confidential project does not see it in their lists. **Admin ›
Members** names those that have members, by their identifier, with a button that gives the administrator the
**Viewer** role on one once confirmed. A project whose last member left is not named there: give yourself a role on
it through the API (`POST /api/v1/orgs/{org}/members` with its `project_slug`).

The same from the API:

```bash
curl -X PATCH "$TRANIBOR_URL/api/v1/projects/acme:payroll" \
  -H "Authorization: Bearer $TRANIBOR_TOKEN" -H "Content-Type: application/json" \
  -d '{"confidential": true}'
```

Mind what was published before the mark, and what the project sends outside: a tracker, a message, an
artifact shared with the organisation.

### Groups

People also carry groups from your identity provider, read at each sign-in. Workflows address their
human steps to groups (`maintainers`, `product-owners`). The readiness list warns when a workflow names
a group that nobody has ever carried at sign-in. Groups are managed in your identity provider, not in
Tranibor; when your provider withdraws a role it granted, Tranibor removes it at the person's next
sign-in.

A group can also [give a role on the organisation](../host/identity.md), `tranibor:<org>:viewers` for
instance. The provider then decides: at each sign-in its role replaces the one chosen on the person's page,
and somebody removed there becomes a member again. The page shows that role under the one in force. Change the
group at the provider instead.

## Who answers for a work item

An open work item always has a responsible person. When nobody is named, the project offers it to someone, who
accepts it or not. Choose who in the project's settings, under **People**, in **Who answers for a work item**:

| Setting | What it does |
|:--|:--|
| **Tech lead** | The project owner or the administrator who answers in the end. Left on automatic, it is the longest-standing project owner, and the next one the day they leave |
| **When nobody is named, offer it to** | The tech lead, or the maintainers in turn: the project owners and the approvers, whoever holds the fewest open work items first |
| **Hours to accept** | 24 by default. After that, the work item is offered to the tech lead |
| **May be accepted in advance** | The work items opened by whom a person may agree to accept in advance: by default, by a maintainer. **Nobody** turns it off |

Being offered a work item gives you nothing to run and lends nothing of yours until you accept it. Anyone who may
hold it can still take charge of it. The tech lead cannot refuse: they assign it to someone, or hand it over.

### Accept in advance

If you maintain a project, you can agree once to accept the work items offered to you later. In **My account**, open
**Accept in advance**, choose where, whose work items, how many at once and for how many days (90 at most), then
**I accept in advance**. You may be asked to sign in again: only you can give this agreement. **End it** stops it at
once; what it accepted stays yours.

- Only a work item that a person of the project opened is accepted. One from a tracker, a trigger, a schedule or a
  finding waits for you.
- It lends the AI account you connected, for what you or a maintainer opened. It never lends your rights or your
  computer. For that, open the work item and choose **Accept it myself**.
- The page of the work item says it was accepted automatically, and by the agreement of which day.

## Linked accounts

A linked account tells Tranibor which account on a code forge belongs to a person. It does two things, once it
is **Verified**:

- a `/tranibor pause`, `resume` or `stop` comment from that account, on an issue of github.com, GitHub
  Enterprise Server or GitLab, runs with the person's rights;
- a work item whose issue is assigned to that account is offered to the person.

Supported forges: GitHub (github.com and GitHub Enterprise Server), GitLab (gitlab.com and self-managed) and
Forgejo. Forgejo comments do not reach Tranibor yet, so a Forgejo link runs no comment command.

### Link your own account

Open **My account**, **Linked accounts**, and press **Link** next to the forge. You sign in there once, and the
account is **Verified**. The forge is listed once an administrator has configured it under **Connectors**.

### Declare someone else's account

An organisation admin can record an account for somebody:

1. Open **Admin › Members**, then the person.
2. In **Linked accounts**, press **Declare an account**.
3. Choose the **Forge**, type the **Login**, and press **Declare**. For a self-hosted forge, also type the
   address of the **Instance**.

Tranibor reads the account's numeric id on the forge; that id is the only thing it ever matches. The account is
shown as **Declared**: it does neither of the two things above until the person links it from **My account**.

### A forge that hides its profiles

A GitHub Enterprise Server in private mode, or a GitLab that requires signing in, does not show a profile to
Tranibor. There are three ways out:

- type the account's numeric **User id** in the form: the forge is then not asked;
- add a read-only `lookup_token` to that forge's **Member accounts** connector;
- let the person link the account from **My account**.

A forge behind an authenticating proxy (a single sign-on gateway in front of the forge) is not supported: only a
declaration by user id works there.

## Give an application its own account

When another system starts work in a project (a portal, a script, another agent), give it an
**application** rather than a person's token. It acts under its own name, has its own daily budget,
and keeps working when the person who created it leaves.

1. Open **Settings › People**. In the **Applications** card, type a short name under **New
   application** (lowercase letters, digits and hyphens) and press **Create**.
2. Press **Issue a token** on its line. The token is shown **once**: copy it into the calling
   system's secret store.

```bash
tranibor machines create billing-api invoicing-portal --display-name "Invoicing portal"
tranibor machines token billing-api invoicing-portal --name production --expires-in-days 90
```

An application's token opens the A2A door only, on that one project. It starts and follows work; it
never takes a decision. See [A2A](../integrate/a2a.md).

## What can go wrong

| Message or symptom | What it means |
| :-- | :-- |
| **New project** is missing or refused | You are not an organisation admin, and **Admin → Settings → Who creates projects** is not set to **Every member** |
| "Lowercase letters, digits and dashes only" | The identifier has another character in it |
| "The repository is not valid yet" | Write `owner/name` or an https address |
| A readiness line stays to do after you fixed it | Press **Test** on the connector: readiness reads the last test |
| A person cannot approve a step | They lack the role (Developer or above) or the step's group |

## Go further

- [Connectors](connectors.md): connect the tracker, the repository and the other systems.
- [Workflows](workflows.md): the process the project follows.
- [Project settings and readiness](../../usage.md#project-settings-and-readiness), in depth.
