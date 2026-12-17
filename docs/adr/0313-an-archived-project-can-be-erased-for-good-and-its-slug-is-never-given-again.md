# 0313 — An archived project can be erased for good, and its slug is never given again

- **Status**: accepted, 2026-12-17 (the product owner, 2026-12-17: "projects must be deletable")
- **Concerns**: `eraseProject` (`POST /projects/{id}/erase`, new); `erased_projects` (new table);
  `services/project_erasure.py`; `createProject` (refuses an erased slug); `artifact_grants.forget_project`;
  the console's danger zone and projects table
- **Amends**: ADR 0058 (a deleted project's sealed values were out of scope); ADR 0009 ("deleting a project =
  deleting a directory" stays unimplemented, §5)

## Context

`DELETE /projects/{id}` archives: the project stops, leaves the lists, and keeps everything. No gesture removes a
project. On the Diametral instance, 4 of 12 projects were probes and smoke tests, archived and in the way: the
product owner asked to be able to delete them.

A survey of what a project owns gave the shape of the problem:

1. **Rows.** 37 tables hold a foreign key to `projects.id`; the migrations create 35 with `ON DELETE CASCADE` and
   2 with `SET NULL` (outpost calls and runs, which keep the slug as text). Deleting the row takes the rest.
2. **Bytes.** The work items' outputs and the copies people made of them (ADR 0295) are in the object store; their
   rows cascade, their bytes would stay. ADR 0295 sets the order: bytes first, all or nothing.
3. **Spend.** `cost_ledger` cascades too: deleting would lower a closed month's total.
4. **What names the project without a key.** Grants on knowledge bases and artifacts (`subject_type = project`),
   sealed secrets `project/<slug>/…`, budget alerts, the reach lists of bases and memories, AI accounts lent to the
   project, event rules targeting it.
5. **What outlives the platform's database.** The memory service's tenant is the slug and its adapter has no
   delete; Temporal keeps closed workflows named `wi-<slug>-<key>` for their retention, and an interpreter starts
   with `REJECT_DUPLICATE`; provisioning may have written a GitOps directory, namespaces, a gateway team, labels
   and a board on a repository. Nothing deprovisions a project.

Point 5 decides the slug: a new project under the same slug would read the old memory and find its first work
items refused by Temporal.

## Decision

1. **Erase is its own gesture, on an archived project.** `POST /projects/{id}/erase` with `{"confirm": "<slug>"}`.
   Archiving stays `DELETE` (clients rely on it) and stays the reversible-by-an-operator step; erasing a project
   that is not archived answers 409 ("archive it first"). A personal space (ADR 0134) is not erased here: 422.
2. **Who.** The organisation's administrator (`project:delete`), authenticated less than 15 minutes ago (401
   `step_up_required`, as for other gestures nothing undoes), repeating the slug (422 otherwise).
3. **What goes, in this order, in one transaction.** The workflows Temporal may still run are cancelled (the open
   work items' interpreters, open agent sessions' pods, findings, provisioning) and the two loops stopped; one that
   ended or is unknown is not an error. Then, at the platform scope: the files of the work items' outputs and every
   copy people made of them (`task_erasure.erase_work_item_artifacts`; 502 and nothing erased if the store refuses);
   the cost lines are kept as the organisation's own (`project_id`, `work_item_id`, `run_id` cleared, `org_id`
   set: the row-level policy reads `org_id` when there is no project); knowledge grants, artifact grants
   (`forget_project`, each with its `artifact.unshare` row), budget alerts and sealed values naming the project
   are deleted; the slug leaves the reach lists of bases and memories and `owner_project`, the project id leaves
   lent accounts, and event rules targeting it are disabled (they are their owners'); then the project's row, and
   with it every row that cascades.
4. **The slug is kept.** `erased_projects` (org, slug, name, old id, who, when), under the organisation's
   row-level policy. `createProject` answers 409 on an erased slug, naming the date. Choosing another slug costs
   nothing; inheriting an old memory or a refused workflow id costs a confused team.
5. **What is outside is named, not touched.** The answer's `left_in_place` lists what the provisioning steps the
   project ran may have created (memory tenant, gateway team, GitOps directory and namespaces, repository labels
   and board), for whoever runs the platform. Deprovisioning is a separate story: it needs each adapter to learn
   deletion, and a GitOps change reviewed like any other.
6. **The audit stays.** One `project.erase` row with the counts. The audit log cannot be deleted by anything
   but its organisation's cascade (ADR 0182), so a project's history of gestures survives it.
7. **Console.** The danger zone offers "Delete for good" once the project is archived, asks for the slug typed
   out, then goes back to the projects (or first says what was left outside). The projects table offers it on
   ticked archived projects, asking for a word typed out.

## Consequences

- An organisation can remove a project and everything it produced, keeping its spend and its audit.
- A slug is a one-time name inside an organisation. An erased probe's slug is gone for good; the downgrade of
  the migration frees them all.
- The memory service keeps an erased project's facts until it learns deletion; the slug's reservation keeps
  them unread, not gone. Same for Temporal's closed histories until their retention ends, and for what
  provisioning created outside.
- The CLI and the MCP door do not erase (ADR 0169: the door deletes nothing).
