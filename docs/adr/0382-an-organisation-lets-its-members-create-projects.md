# 0382 — An organisation lets its members create projects

- **Status**: accepted, 2026-12-24, by the product owner (story S100-11)
- **Concerns**: `apps/api/src/tranibor_api/rbac.py`, `services/project_creation.py`, `routers/projects.py`,
  `packages/core/src/tranibor_core/project_creation.py`, the organisation's settings; extends
  [ADR 0311](0311-the-mcp-door-can-set-up-a-project-and-drive-its-work-items.md)

## Context

Everything a project's owner needs is in the console and on the MCP door, except the project: creating one takes
being an organisation administrator, and so does archiving one. A person who wants to try a workflow waits for an
administrator, or is made one, which gives them every project, every member and every connector. Some organisations
want projects opened by a few people only; others want each team to help itself.

## Decision

1. **A switch of the organisation**, `project_creation`: `admins`, the default, keeps today's rule; `members` gives
   `project:create` to every person who holds a role in the organisation. Its administrator alone changes it, in
   Admin → Settings or by `PATCH /orgs/{org}`, and the change is audited (`org.update`).
2. **On the organisation, and to people.** Any role in the organisation counts, `viewer` included: it is the role
   people get by belonging to the organisation, and leaving it out would keep the wait for most of them. An
   organisation that gives `viewer` to people who must only read keeps `admins`. A role on one project only does not
   create another, and a discussion bound to one project does not either. A machine account and
   an outpost never do, whatever the switch says. The permission is computed with the person's roles at each
   request, so closing the switch holds from the next one.
3. **Whoever creates a project owns it**, as before, and holds nothing on the others.
4. **An owner archives their project**: a new permission `project:archive`, held by `project_owner` and
   `org_admin`. An owner could already suspend it and retire its workflows. Erasing it for good keeps
   `project:delete`, the administrator's (ADR 0313).
5. **One path.** The console, the API, the MCP door and a discussion's proposal all ask for `project:create`: the
   switch opens the four together, and the edition's gesture check still applies.

## What opening it means

A project's owner chooses its repositories and turns on the connectors the organisation offers to projects. With
`members`, any member can therefore reach what the organisation's code host installation and those connectors reach.
The groups, the policies and the availability set on each connector still hold; an organisation that opens the
switch checks them first. The setting's own text says so.

## Alternatives rejected

- **A new organisation role that only creates projects.** One more role to give person by person, for a choice the
  organisation makes once.
- **Open by default.** An upgrade would widen who reaches a repository without anybody deciding it.
- **A request an administrator approves.** It keeps the wait this removes; it can come later for the closed case.

## Consequences

- An existing project owner may archive their project from this version on, without the switch.
- The number of projects a member creates is not limited; each creation is in the audit journal.
