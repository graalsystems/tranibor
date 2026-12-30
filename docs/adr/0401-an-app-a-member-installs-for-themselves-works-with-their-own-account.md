# 0401 — An app a member installs for themselves works with their own account

- **Status**: accepted, 2026-12-30 (stream S112)
- **Concerns**: `app.schema.json` (`as`, `reads`, `unshown`), `services/apps/personal.py`, the app's validator, the
  read of a run's tool, the release of an action; amends [ADR 0385](0385-an-action-on-a-service-that-answers-a-person-only-is-made-as-its-approver.md),
  [ADR 0391](0391-an-app-is-the-screens-a-partner-ships-for-people-who-never-open-the-console.md) point 7 and
  [ADR 0393](0393-a-partner-s-customer-is-a-project-of-its-own-and-its-app-pins-a-version.md)

## Context

A member wants an app for their own calendar and mailbox. The connectors that reach those answer a person only
([ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md)). An app could not use
one: an agent's read in a project has nobody behind it, and the press of an app never releases a call made as a person.
Both rules protect people, so the exception must be narrow: it holds only while the person, the account and the reader
of the data are one and the same.

## Decision

1. **The app says it.** A need `as: person` makes the app personal. Its `reads` are the read operations an agent may
   call and its `operations` the writes a press may release. The connector is the organisation's; no instance is made.
   A personal app has one role, takes no `phone`, and its template starts nothing on a schedule or a trigger.
2. **A member installs it for themselves**, on a route that names nobody (`installPersonalApp`), in a new confidential
   project. `projects.app_person_id` says whose it is, and is never emptied: what was done with their account stays
   theirs when the app is removed. No other person gets a role there, an invitation, the project in the open, a copy
   of the data or the settings. A customer is never installed from a personal app, and never given such a project.
3. **A read** is made as the person when the operation is in `reads`, the work item (or the one it descends from) was
   started by the person's own `startFromApp` (`work_items.app_person_id`), they are a member of the organisation,
   their grant is live, their account is connected, and nobody else holds a role or a grant there. Otherwise it is
   refused with a code, before anything leaves, and is never proposed for an approval either. A connector with an
   identity of its own is never used for a personal need. In such a project, a run reads no other connector that
   answers a person only.
4. **A press releases a write** when the operation is in `operations`, the person pressed in their app, and everything
   that leaves was shown. Each argument is a constant, the platform's key, or one field the card shows or its form
   edits, as the workflow writes it. The press records the values it showed, and they are compared with the work
   item's when the action is proposed, with the version installed. A value the card could not show whole (a second
   line in a title, a list, a mark that reorders text) is not released. `unshown` lists arguments ending in `_id` that
   are one field of the work item and are not shown: the connector checks them against what was.
5. **Anything else waits for an approval**, which only the person can give, whatever the organisation allows alone.
   A floor of a human approval is met by the press. `forbidden` stays forbidden, and a condition the organisation
   wrote (`approval_when`) still waits.
6. **Asked again as it leaves.** The call is made as the person of the project or not at all.

## Consequences

- Leaving the organisation, disconnecting the account or losing the grant refuses the next call.
- A decision taken in the console releases nothing: that page did not show what the app's card shows. The person
  approves the action it leaves waiting.
- The person signs in to their app with their console session. There is no invitation, so no phone application.
- The platform does not know what a reference names. A connector whose argument is listed in `unshown` must check it
  against the arguments the person saw, or it can act on another object than the one on the card.
- The organisation's administrator still sees that the app exists, its figures and its audit lines, and can remove it.
- What the person dictates, and what an agent reads, follows the retention of the organisation like any work.

## Alternatives rejected

- **Release what a person approved in the console**: the console shows the step, not what the card of the app showed.
- **Let the person invite a second reader**: the account would then be read for somebody else.
- **A list of arguments the workflow author marks as harmless, of any name**: an address or a text listed there would
  leave unseen. The `_id` suffix and the one-field rule keep it to references.
