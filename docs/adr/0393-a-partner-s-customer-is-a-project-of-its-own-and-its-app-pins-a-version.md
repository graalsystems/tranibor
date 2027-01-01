# 0393 — A partner's customer is a project of its own, and its app pins a version

- **Status**: accepted, 2026-12-30 (stream S112)
- **Concerns**: `app_installations`, `app_rollouts`, `org_plugin_files`, `project_agents`, `org_connectors.exclusive_project_id`,
  the names of Temporal workflows and memory tenants; builds on
  [ADR 0372](0372-a-person-belongs-to-an-organisation-without-its-projects-and-a-project-can-be-kept-to-its-members.md)

## Context

A partner has ten customers, then two hundred. Each has its mailbox, its invoices, its messages, its people. None may see
another. All run the same agents and workflows, which the partner corrects every week.

Two walls exist. **The organisation** is enforced by PostgreSQL (row-level security), has its own people, connectors,
host, audit chain and key. **The project** is enforced by the application, `confidential` included.

| | One organisation per customer | One project per customer |
|:--|:--|:--|
| Wall | the database's | the application's, plus point 3 |
| Who can open one | a platform administrator, enterprise edition | the partner |
| Agents, plugins, skills | installed and upgraded in each | once |
| The partner's day | switches organisation; no view of all | one console |
| Leaving with one's data | a partial export exists | none exists |
| Own identity provider, host, contract | yes | no |

Read in the code on 2026-12-28, and reproduced: **two organisations cannot hold a project of the same slug**. The
interpreter of a work item is named `wi-<project slug>-<key>`. With a project `quotes` in two organisations, the second
`QUOTES-1` starts nothing ("already started") and its decisions are signalled to the first one's workflow. The memory of a
project is a tenant named by the same slug. An organisation per customer, made from one template, meets this on day one.

## Decision

1. **One customer is one confidential project, in an organisation the partner keeps for its customers.** Not the
   organisation where the partner's own staff work: its members, groups, knowledge and assistants are another world.
2. **An installation is the customer.** `app_installations` binds one app, at one version, to one project, with the
   customer's name, reference, language, time zone, look and settings. There is no `customer` object beside it: the list
   of installations is the list of customers.
3. **The weak points of a shared organisation are closed, not explained**:
   - the customer's people hold no membership (ADR 0392), so nothing of the organisation is open to them;
   - the database refuses another project's rows to an app session (ADR 0392 point 5);
   - a connector instance a customer needs is born reserved to that customer's project, and stays so:
     `exclusive_project_id`. Enabling it elsewhere is refused, even to an administrator, until it is released. Two hundred
     customers run one template whose workflows say `mailbox`, and a connector's name is unique in the organisation: an
     instance reserved to a project says which name it answers to there, `serves_as`;
   - agents are written once and hold no customer's data; knowledge and memory are the project's.
4. **An organisation of its own stays possible**, for a customer who wants their own identity provider, address or
   contract, or who leaves the partner. An installation is `(organisation, project)`: the same app, the same screens. It
   needs the names of point 6 first.
5. **An installation pins its version, and what makes it.** Today a plugin upgrade replaces the organisation's agents at
   once, leaves the workflows copied in each project as they were, and deletes the old files. An app read at the new
   version above workflows of the old one breaks for every customer the same minute. So:
   - the installation keeps the plugin's version and digest, and every read of the app uses that digest;
   - the files of a digest an installation pins, and of the two before it, are kept;
   - the project pins the agents' versions (`project_agents`, which exists);
   - a **rollout** moves customers from one version to another: workflows, routing, policy, agents' pins and the app,
     in one transaction per customer. The first ones alone, then the others when a person says so. Work in progress
     ends under the definition it began with, as today. Going back is a rollout to the earlier version;
   - a workflow somebody edited in a project is never overwritten: that customer is `failed`, with its name.
6. **Names carry the organisation.** A new work item's workflow is `wi-<org>/<project>/<key>`, a new project's memory
   tenant `<org id>.<project>`. The separators are characters no short name holds: with hyphens, project `c` of `a-b` and
   project `b-c` of `a` would meet. Nothing in flight is renamed: a work item's stored identifier and a project's stored
   tenant are what is used. One exception, and it matters: where two projects already share a slug, the second one's work
   items hold the first one's workflow name. A name in the former format is used only when that workflow's memo names
   this organisation.
7. **A customer can leave.** An export of the project in open formats, and the erasure that exists (ADR 0313).

## Consequences

- An organisation of customers is not the community edition's limit: it holds one organisation, and any number of
  projects.
- Two customers' runs share the organisation's slots. The per-project limit of ADR 0333 defaults to none and must be set
  when customers are many.
- An administrator of the partner sees the list of customers, their versions, what each is missing and what each costs. What
  a customer's work items say needs a role on that customer's project, given at the installation or later, and written in
  the audit. The customer sees those names (ADR 0392 point 9). An administrator can give themselves the role: this is a
  record, not a wall. In data-protection terms the partner processes for each customer; one contract per
  customer, one project per customer, one export and one erasure per customer.
- A gate: no second real customer before the campaign of S112-71, which tries every route of the API as customer A
  against customer B, on PostgreSQL.

## Alternatives

- **An organisation per customer, always.** The better wall. It costs a platform administrator per customer, 200 upgrades
  of a plugin, and a view across organisations that nothing gives. It is the right choice for a few large customers and
  the wrong one for two hundred small ones.
- **A parent organisation with children.** The clean form of the previous one, and a change of every rule that says
  "organisation". Not before a partner has shown it is needed.
- **All customers in one project, separated by a field.** One mistake in one filter shows everything. Refused.
