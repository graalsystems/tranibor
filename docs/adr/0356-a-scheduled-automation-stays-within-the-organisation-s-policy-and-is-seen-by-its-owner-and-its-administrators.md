# 0356 — A scheduled automation stays within the organisation's policy, and is seen by its owner and its administrators

- **Status**: proposed, 2026-12-23 (stream S108, story S108-01; the product owner asked for the whole stream the same
  day, after a critical review of their own weekly automation); accepted when the owner merges it
- **Concerns**: `services.recipe_tools` and `services.task_reads` (what a scheduled run may read),
  `services.ask_sources` (the connectors opened to Ask), `services.make_again` (schedules),
  `services.automation_delegations` (agreements), `services.assistant_retention`, `services.personal_notices`, the
  console's `/admin/automations`, `/admin/ask`, `/artifacts` and home; amends
  [ADR 0334](0334-a-person-s-automation-is-a-recipe-that-reads-through-their-connectors-and-proposes-its-writes-as-one-batch.md)
  §3 and §9, [ADR 0338](0338-a-tool-is-offered-to-a-group-reads-under-its-owner-s-delegation-on-its-schedule-and-a-schedule-is-a-sentence.md)
  §2 and [ADR 0335](0335-a-task-s-output-keeps-one-address-and-its-owner-publishes-each-new-version.md) point 4 (who is
  told); keeps [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md) for every
  discussion and every run its person starts

## Context

A member runs a weekly report as an automation (ADR 0334) that reads two connectors in their name. Reviewing it in
production on 2026-12-23, they asked two questions the product could not answer: where are my automations, and why do
these connectors work when the administration's page of automations does not list them. The review found:

| What was seen | Why, in the code |
|:--|:--|
| No list, column, tab or home block names an automation | a schedule is only on its artifact's own page |
| `/admin/automations` is silent on the connectors most automations use | it holds the grants of connectors that answer in their own identity; those called as the person are opened on `/admin/ask`, and neither page says so |
| A read the organisation marked `forbidden` runs on a schedule, a forbidden write does not | a recipe inherits Ask's rule, "the service decides" (ADR 0282), written for a discussion with its person present |
| An administrator cannot say which automations run, nor stop one | only the audit and each owner's page know; the gestures left are the organisation's switch and closing the connector to everyone |
| A successful scheduled run tells nobody in person | `artifact_version_ready` (ADR 0335) is sent for a task's head only |
| A schedule dies with its discussion, erased 90 days after its last turn | a scheduled run is not a turn, and the retention does not look at schedules |
| The page promises 90 days where the identity provider may end the session sooner | ADR 0338 §2 asked for the shorter bound; nothing computes it |

## Decision

1. **A scheduled run never makes a read the organisation's policy forbids.** ADR 0282 holds where the person is
   present: a discussion, and a run they start by hand. A run its schedule starts is unattended for up to ninety days,
   so the policy counts there: a read made in the person's name whose policy, narrowed by the project, is `forbidden`
   is refused (`forbidden_by_policy`). An administrator's grant of a connector in its own identity
   (`automation_grants`) is a decision on that very operation for automations, and stands.
2. **A connector opened to Ask may be kept off schedules.** `org_connectors.scheduled_reads` (new, true by default, so
   nothing changes for what runs today) says whether scheduled runs may read it in their owner's name. An
   administrator turns it off or on; off, such a read is refused (`connector_off_schedule`). Ask and runs by hand are
   untouched.
3. **Points 1 and 2 are judged early, and at every call.** The agreement and the schedule are refused before they are
   made (409 `not_on_schedule`, naming each operation and why), a window that meets one stops the schedule with that
   sentence, and a call of a run already started is refused at the call. The automation's page says which reads a
   schedule cannot make while it can still be run by hand.
4. **An administrator sees every scheduled automation, and may suspend one.** For each: its owner, when it runs, the
   operations it names, the state of its agreement, its last run's outcome. **Never the artifact's name or title, its
   request, its script, a value of its parameters or a figure**: a name such as a person's or a deal's is content, and
   content is its owner's (ADR 0295). A suspension names a reason, tells the owner in person, and is lifted by an
   administrator only: while it holds, the owner neither sets, switches nor removes the schedule, from the artifact's
   page or from *My space* (409 `automation_suspended`), so a suspension is not shaken off by making the schedule
   again. Runs by hand stay the owner's.
5. **An owner finds their automations.** `GET /me/artifacts` carries each artifact's schedule and what it asks of its
   owner, and lists only the scheduled ones on demand. The console gives them a tab of the Artifacts page and a block
   of the home. *My space* (ADR 0348) lists every kind of thing that runs in a person's name; this is the part that
   concerns artifacts, and it stays true when My space has its page.
6. **A scheduled run that wrote a version tells its owner, readers or not** (extends ADR 0335 point 4 to a make's head).
   The notice is `artifact_version_ready`, once per version; an older one still unread is closed when a newer version
   comes. It says whether readers still read an earlier version, and leads to the page where one button publishes.
   **Nothing publishes by itself**: ADR 0335's choice (option A) stands. A reader is told when the version they read
   was made.
7. **A discussion that carries a live schedule is not erased by its retention**, and a scheduled run moves its clock as
   a turn does, so that a schedule that ends leaves the discussion its full retention after its last run. An erasure the
   person or an administrator asks for is not concerned.
8. **An agreement ends when the first of its bounds does, and says which.** A deployment declares how long its identity
   provider lets an offline session live (`TRANIBOR_OFFLINE_SESSION_MAX_DAYS`, unset: unbounded). An agreement that
   needs an offline token ends then if that is sooner. Its owner is told in person before it ends, and renews it from
   the page while it still holds.

## Alternatives

- **Apply the policy to every run of a recipe, by hand too.** A person would be refused in their automation what the
  discussion beside it answers, with the same rights and the same presence. Rejected.
- **Leave the policy out, as in Ask.** The service does apply the person's rights; but an organisation that wrote
  `forbidden` on a pay or a health read has no other place to say "not every week, unattended". Rejected.
- **Show administrators the artifact's title.** It helps them name the thing to its owner; it also shows what a member
  works on. The owner, the hour and the operations identify it. Rejected.
- **Publish by itself when the checks pass.** Rejected by the product owner on 2026-12-18 (ADR 0335, option B).
- **Copy the discussion's files to the artifact, so that the schedule needs no discussion.** It would remove point 7's
  dependency, at the price of a second holder for the files and their erasure. Left for later.

## Consequences

- An automation that reads a `forbidden` operation on a schedule stops at its next window after the upgrade, with the
  sentence, and its owner is told. The administrator allows the operation, or the owner runs it by hand.
- One migration adds four columns: `org_connectors.scheduled_reads`, `artifact_schedules.suspended_at`,
  `suspended_by`, `suspended_reason`.
- A deployment on Keycloak whose realm bounds offline sessions sets `TRANIBOR_OFFLINE_SESSION_MAX_DAYS` to that bound:
  the platform cannot read it from the provider.
- A discussion may outlive its retention for as long as its schedule runs; removing the schedule gives it back.

## Amendment, 2026-12-29: a pause holds the discussion too

Asked for by the product owner on 2026-12-29. Point 7 held the discussion of a schedule that is on. One its owner had
paused held nothing: past its retention the discussion was erased, and the automation could never be resumed, since
each run reads the discussion's files. A pause is meant to lose nothing.

- **A schedule its owner paused holds its discussion as one that is on does**, for as long as it is paused. One that
  stopped by itself still gives it back, as removing the schedule does.
- **Only while its owner is a member of the organisation.** A departure turns their schedules off in the same way
  (ADR 0348 §10); what they leave follows the organisation's retention, not the pause.
- **Turning it on again moves the discussion's clock, as a run does.** The clock may have passed during the pause, and
  an agreement lasts 90 days at most: without this, a schedule that stops at its first window would lose its
  discussion before its owner could agree again.

The price: a forgotten pause keeps its discussion past the retention the organisation chose, until the schedule is
removed, its owner leaves, or somebody asks for the erasure. Ending a pause by itself after some time was left out: it
would delete, unasked, what its owner chose to keep.
