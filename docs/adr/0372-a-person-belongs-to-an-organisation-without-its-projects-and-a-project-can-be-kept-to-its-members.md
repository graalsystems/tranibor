# 0372 — A person can belong to an organisation and to none of its projects, and a project can be kept to its members

- **Status**: proposed, 2026-12-24
- **Concerns**: `rbac.Principal`, the role `member` (`tranibor_contracts.Role`), `projects.confidential`,
  `services/confidential.py`, `deps._principal_from_user`; completes
  [ADR 0348](0348-a-member-s-space-is-a-place-of-its-own-shown-to-its-owner-governed-by-the-organisation-never-a-project.md)

## Context

A role on the organisation opens every team project, and a project role only adds to it. Every role that made
someone a member of the organisation carried `project:read`, so there was no way to give a person Ask and their
space without giving them every project, nor to keep one project to the people who work on it.

## Decision

1. **`member`** is a role of the organisation alone, without `project:read`. Its holder has what ADR 0348 gives
   every member (their space, their discussions), what an assistant's audience opens, and the knowledge bases
   open to the whole organisation. A team project is opened to them by a role on that project.
2. **A project can be `confidential`.** In it, only the project's own role counts: an organisation role adds
   nothing and opens nothing. The organisation administrator who is also a member of it keeps the
   administrator's rights there.
3. **What an administrator keeps without a role on it** is what the product already guarantees for audit and
   for spend: the audit journal, the amounts of the cost report, the organisation's monthly usage (counts, ADR 0383),
   and the list of members with their roles. They read none of its content. They can give themselves a role on it, which the audit journal records: the mark is
   a rule of the product, not a secret kept from whoever runs the instance. The journal is whole for whoever
   holds `audit:read` on the organisation, an owner of all its projects included: it carries names and figures
   of the project, and a journal with holes would prove nothing.
4. **Enforced in two places.** `Principal.role_for` gives no role on a confidential project without a project
   role: every check of one project goes through it. And the session of a request filters, in one ORM
   criterion, every row that belongs to a confidential project its principal has no role on, by its project's
   id, by a chain of foreign keys that leads to one, or by its slug (a knowledge base, a budget alert): a
   listing, a search or a total computed for the whole organisation leaves it out without each query having to
   remember.
   - The filter is armed for **every** request, whatever its method (a search is a `POST`, and a write answers
     with what it read), and for the MCP and A2A doors and a discussion's tools. The writes that must reach
     every project (a member's departure, an erasure, a plugin's upgrade, a revoked outpost) are named one by
     one in `confidential.MAINTAINS`, each with what would be left behind; a route that is not there is
     filtered.
   - Three reads stay whole inside a filtered request and name no project: what a cap of an agent or of the
     organisation counts, the runs a release gate counts, and what still uses an agent someone stops, retires
     or deletes ("a confidential project").
   - A row that lists projects by slug (the reach of a knowledge base or a memory, a base's grants) is shown
     without it, and saving the row does not remove it.
5. **Who may start a workflow in it** is who holds `item:control` from a role on the project: its
   contributors, approvers, owners. No separate list.
6. **Who marks it**: whoever holds `project:write` **and** a role of their own on the project, so nobody marks
   a project they would then not open. The same to take the mark off.

## Consequences

- Existing people keep their roles and existing projects are not confidential: nothing changes until someone
  decides it.
- Row-level security is unchanged: it separates organisations and spaces. This filter is the application's, so
  it holds on SQLite too. It does not see SQL written as text, nor a session opened beside the request's:
  `test_confidential_reach.py` lists each of them with the reason it is safe, and a new one, like a new table
  nothing ties to a project, fails until someone judges it.
- What a person keeps under their own name (an artifact they made from the project) stays theirs, and is not
  hidden with the project.
- A process acting for the platform (a run, the orchestrator, a webhook) is not filtered: a run of a
  confidential project works as before, and what it publishes outside (a tracker, a message, a shared artifact)
  is where its authors send it.
- An extension that acts on a whole organisation for whoever runs the platform says so
  (`confidential.unfiltered`), or it would act on a part of it: a deletion would not see a run at work in a
  confidential project, and an export made before a deletion would lose the project. Such an export holds the
  content that point 3 keeps from an administrator: its audit row says how many confidential projects it holds.
- Giving a project role from an identity provider's group is not part of this: project roles are given on the
  project's Members page.
