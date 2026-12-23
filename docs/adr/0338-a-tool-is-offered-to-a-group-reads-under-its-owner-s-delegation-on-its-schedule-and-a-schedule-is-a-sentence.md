# 0338 — A tool is offered to a group, reads under its owner's delegation on its schedule, and a schedule is a sentence

- **Status**: proposed, 2026-12-20 (product owner's request of the same day: a weekly review built as a tool, which
  the leads of the other teams set up for themselves with their own options; and "every Thursday at 13:00, not a
  cron")
- **Concerns**: a recipe (`tranibor_core.make.Recipe`, ADR 0309 §5, ADR 0334), the artifact's page of an automation
  (S102-06), the artifact schedule (S97-11, `make_again`), the identity of a recipe's run
  (`task_reads.acting_for_read`, S102-03), standing delegations (`assistant_delegations`, the consent of ADR 0137's
  amendment of 2026-12-19), the task cards of an assistant (`assistant-tasks.tsx`); amends
  [ADR 0334](0334-a-person-s-automation-is-a-recipe-that-reads-through-their-connectors-and-proposes-its-writes-as-one-batch.md)
  §3 and §7, [ADR 0137](0137-a-standing-read-only-delegation.md) §1 and
  [ADR 0301](0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md) §2; builds on
  [ADR 0050](0050-skill-supply-chain-gate.md), [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md),
  [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md) and
  [ADR 0335](0335-a-task-s-output-keeps-one-address-and-its-owner-publishes-each-new-version.md)

## Context

A team lead asked for a weekly review of their team: figures read in two sources the person reaches as themself,
drawn as a deck, run every week before a meeting, and offered to the leads of the other teams, each with their own
team, day and hour. The first version was an assistant task (ADR 0137). Five things went wrong, read on the
operator's production instance on 2026-12-20:

| What the person saw | Why, in the code |
|:--|:--|
| A Markdown text, not the organisation's look | a task's agent writes Markdown; a recipe writes a page the platform dresses (ADR 0309 §4) |
| `0 13 * * 4 (Europe/Paris)` on the card, and a cron to type to subscribe | the card prints the trigger; the automation page also asks for a cron (S97-11) |
| A run started by hand that "does not appear" | the card links to no run; its output was not written because no delegation held |
| No way to give the others their own options | an assistant's options are its installation's, set by an administrator |
| Not knowing as whom it reads | neither the card nor the run says it |

An automation (ADR 0334) answers four of the five: its page lists its runs, as whom each call was made (§9), its
options are a form (§5), and it writes a page dressed in the organisation's look. Four things stop it:

1. **It is its owner's alone** (§7). Offering it to others means copying it into a plugin's task, which a team lead
   does not do, and which brings back the five defects above.
2. **On its schedule it reads nothing in a person's mode** (§3, S102-03): a schedule's run is `subscriber:`, and no
   delegation covers a recipe. The two sources of the review are read as the person.
3. **Its schedule is a cron to type**, as a task's is.
4. **Its page does not open where pages are `not_sourced`** (ADR 0301 §2 as corrected by S95-15, `artifact_pages.refusal`): a page made
   from a connector's data is `sourced`, and the default refuses it, because a page whose script runs can send out
   what it shows. A deck of tables and drawn charts needs no script.

## Decision

1. **A tool may be offered to groups; each member who takes it has their own.**
   - The owner of an automation *offers* one revision of it to one or more groups of the organisation. The offer
     names the revision (its script's digest, its `tools`, its `parameters`), the groups, and a description.
   - An offer is code others will run. It is listed for the organisation's administrators, who **approve** it before
     anyone may take it (the review of ADR 0050, for a recipe). An approval names the revision's digest: a new
     revision is a new offer, approved again.
   - A member of a named group *takes* it. Taking makes an automation of their own, in their personal space: a new
     artifact whose recipe is the offered revision, with its own parameter values (the offer's defaults until they
     change them), its own schedule and its own runs. It runs as them (§3 of ADR 0334 unchanged), so each member reads
     only what they may read. Taking is refused when the member does not reach every connector the revision names, and
     says which.
   - The script, its `tools` and its `parameters` stay the owner's: a member changes values, never the code. When the
     owner offers a newer revision and it is approved, each member's page says so; a member moves to it by a gesture,
     as a schedule moves to a new revision (ADR 0334 §6). Withdrawing an offer stops nobody's copy; an administrator
     who revokes the approval stops every copy's schedule, with a notice that says why.
   - A member's output is theirs, shared by grant like any artifact (ADR 0295). The owner sees who took the offer and
     on which revision, never their outputs or their runs.
2. **A scheduled tool reads under its owner's standing delegation** (amends ADR 0334 §3 and ADR 0137 §1).
   - A delegation may cover an automation: its scope is the automation (its artifact), the revision's digest, and
     the **read** operations its `tools` name in a person's mode. The person agrees to it on the automation's page,
     through the consent of the identity provider (ADR 0137, amendment of 2026-12-19); the page shows what it covers,
     until when, and the provider's own bound when it is shorter.
   - A scheduled run calls a person's-mode read only when such a delegation holds for that revision. Moving the
     schedule to a revision that names a read the delegation does not cover asks for a new agreement first. A write
     is never covered: it stays a batch the person confirms (ADR 0334 §4).
   - Without one, a scheduled run is refused before it starts, with the sentence "agree to the reads on its page",
     instead of reaching the first read and stopping (S102-03). A run by the owner's gesture needs no delegation.
   - A run by the owner's gesture reads in their live session, so it proves nothing about the scheduled path. The owner
     may therefore **rehearse** the schedule now (S102-27): a scheduled run started by their gesture, of the revision
     the schedule runs, by the scheduled path (the delegation checked before it starts, `subscriber:`, its reads in
     their name made under the delegation). It is a real run, and writes the next version as a window does; it leaves
     the schedule as it was: it claims no window, is never the schedule's last run, and a refusal, before it starts or
     at a call, is said to the owner and on the run, never by stopping the schedule.
   - The status of this point follows ADR 0137's: it is used where the organisation enabled standing delegations,
     and its acceptance waits for the same reviews.
3. **A schedule is a sentence.**
   - The console offers days of the week and a time ("every Thursday at 13:00"), or a day of the month and a time,
     in the person's time zone, for a task's subscription and for an automation's schedule alike. It stores the
     cron it makes.
   - It shows a schedule as a sentence and its next run ("every Thursday at 13:00, next Thursday 24 December"). A
     cron the form cannot make (set by the API) is shown as a sentence when it can be read, otherwise as is, with a
     note; the raw field stays behind an "advanced" control.
4. **What a person sees about identity.** The automation's page, a task's card and a run's page say as whom the
   reads are made ("in your name", or "as the company's account" for a service connector), and the state of the
   delegation: none, active until a date, or expired, with the gesture that fixes it.
5. **A page refused only for its sources opens inert** (amends ADR 0301 §2 and its correction S95-15). Where `artifacts.pages` is
   `not_sourced` and the one reason a revision would not run is that it is `sourced`, its page is served under a
   policy that runs no script at all (`script-src 'none'`, no connection, images and fonts from `data:` and
   `/libs/` only), and says above it that its scripts do not run here. What it shows stays visible; nothing in it
   can send it out. `off`, a restricted work item, a handed or tainted file, an unknown provenance and the size
   limit still refuse it, and `all` still runs its scripts.

## Consequences

- A team lead writes the tool once by talking (ADR 0334 §6); the other leads take it, choose their team, day and
  hour, and agree to its reads once. Nobody types a cron.
- The figures stay computed by a script, never typed by a model, for every copy.
- An administrator reviews a shared tool once per revision, as a plugin's code is reviewed.
- An automation now has three readers of its revisions: its owner, the administrators who approve its offer, and
  the members who took it (who read the code, not the owner's outputs).

## Alternatives

- **Keep it an assistant task with per-subscriber options.** A task's agent writes Markdown, its figures go
  through the model, and its code is a plugin only someone who publishes plugins can change. Rejected for this use.
- **Share the owner's automation, run by each member with their values.** One artifact with many owners breaks the
  rule that an artifact belongs to one person (ADR 0295) and mixes their outputs. Rejected.
- **Turn `artifacts.pages` to `all` for the organisation.** It runs every sourced page's scripts, so a page could
  send out what it read; an organisation should not have to take that risk to see a deck. Rejected as the answer,
  kept as an administrator's choice.
- **A scheduled run with the connector's own identity.** It would read beyond what the member may read; ADR 0135
  §3 forbids that fallback. Rejected.

## Amendment, 2026-12-23: an agreement covers reads, not one script; a schedule may follow the newest revision

Read in production on 2026-12-22 and 23, after the first week of a tool built by talking with Ask: each new revision
(six in two days) asked its owner for a new agreement through the identity provider, then a move of the schedule,
while the Thursday run kept the old revision until both were done. The script's digest in §2 bound the agreement to
something the person does not judge, and it protected nothing: only the owner's own makes, each a card they confirmed
in their session, write a revision of their automation (a taken copy's revisions are the offer's, approved by an
administrator, §1), and a revision's reads are made as the person, within what they may read.

1. **An agreement covers reads** (amends §2). A delegation of an automation keeps the revision it was agreed at, and
   covers every revision of the same automation whose reads in a person's mode are among those agreed to, for the same
   connector, operation and mode. A revision that reads more is not covered: moving the schedule to it, or running it
   on the schedule, asks for its reads first, and says which it adds. A call of a scheduled run goes through only when
   the run's script is one of the automation's revisions and the call's operation is covered. A write is still never
   covered, and an agreement whose own revision's reads changed still stops holding.
2. **A schedule may follow the newest revision** (amends ADR 0334 §6). Its owner may set it to run the newest revision
   a make wrote at each window, instead of one revision; the newest is then judged against the agreement at each start
   like any other. Pinning one revision stays the default.

## Delivery

Four stories, each a pull request with its tests, in the stream that carries ADR 0334's follow-ups: the offer and the
take (point 1), the delegation of an automation (point 2), the schedule as a sentence with the identity shown
(points 3 and 4) and the inert page (point 5).
