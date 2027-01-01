# 0403 — An open work item always has a responsible person, by the project's own rule

- **Status**: accepted, 2026-12-31 (product owner: "a work item must always be assigned to someone", by
  default one of the maintainers or the tech lead, and the choice belongs to each project)
- **Concerns**: `work_items.responsible_*` and `work_item_responsibility` (the source `default`, the gestures
  `default` and `expire`); the project configuration's `responsibility` section (`project.schema.json`);
  `services/default_responsible.py`; every door that opens a work item; the project's People settings and the
  item page. Amends [ADR 0247](0247-a-work-item-has-a-responsible-person.md) §4, §6, §7, §8 and §11.
  Leaves [ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md) as it is.

## Context

ADR 0247 gave a work item a responsible person and let it have none: most doors named nobody, a refusal or a
release went back to nobody, and a member who left let go of their items to nobody. What nobody holds, nobody
is asked about: it sits in the "Unheld" list, which someone has to think of opening. In the projects that
work with agents most items come through such a door (a finding, a schedule, a tracker), so most had nobody.

Two rules were asked for: the item goes to the project's tech lead, or to one of its maintainers. Which one
suits depends on the project, so the project chooses.

An offer and an acceptance stay two things. Under ADR 0248 an accepted holder lends a run their rights, their
runner and their subscription; only the person may decide that. A default can therefore name someone, and can
never accept for them.

## Decision

1. **Each project says who is named when nobody is.** Its configuration gains `responsibility`:

   | Key | Values | Default |
   |:--|:--|:--|
   | `tech_lead` | the e-mail of a `project_owner` of the project or an `org_admin` | none: worked out (2) |
   | `rule` | `tech_lead`, or `maintainers_in_turn`: the project's owners and approvers | `tech_lead` |
   | `accept_within_hours` | 1 to 720 | 24 |

   A project that never chose follows the defaults, so the rule needs no setting to apply. It is set in the
   project's settings, under People, or through `updateProject`; a `tech_lead` who may not be one is refused
   (422) when the project is updated.
2. **The tech lead is worked out on every read, and stored nowhere else.** The person the project names while
   they are still an owner or an administrator; else its longest-standing `project_owner`; else the
   organisation's longest-standing `org_admin` (the order of
   [ADR 0252](0252-every-agent-has-a-responsible-person-kept-true-when-people-leave.md) §3). A person who leaves
   has a successor in the same transaction, and there is nothing to rewrite.
3. **In turn: the one who holds the fewest open items of the project, then the one named the longest ago.** The
   choice is made under the project's row lock (`FOR NO KEY UPDATE`), so two items born at once go to two
   people. A project with no maintainer who may hold the item falls back on the tech lead.
4. **The rule offers, with the source `default`, and never accepts.** A default offer is the project's, not a
   person's choice, so everything that reads who was *chosen* reads past it until it is accepted: anyone who
   may hold the item may still take charge of it; a tracker's assignee may still replace it; it excludes
   nobody from an approval; and whoever started the work is told of a stop before the person offered.
5. **What is let go goes to the tech lead, offered.** A refusal, a release, a departure and an offer nobody
   accepted within `accept_within_hours` all do. The tech lead's own offer does not expire: there is nobody after
   them. They may hand it over or assign it; refusing it, or releasing what they only are offered, is refused
   (409 `tech_lead_answers`). Releasing what they had accepted leaves it offered to them, which ends what the
   acceptance lent.
6. **A sweep keeps it true.** Every ten minutes the API gives the open items nobody holds (those of before this
   record, and those born while nobody could hold them) and moves the offers that waited too long, a hundred
   items per transaction. The
   migration writes no holder: it only lets the two checks accept the new source.
7. **What the rule leaves alone.** A personal space's items are its owner's
   ([ADR 0348](0348-a-member-s-space-is-a-place-of-its-own-shown-to-its-owner-governed-by-the-organisation-never-a-project.md) §9); the items of evaluations, trials and demonstrations
   are nobody's work; a closed item keeps the holder it had, or none.
8. **It is seen.** The item page says "by default, not accepted yet" and keeps Take charge. The board's third
   choice is what is free to take: nobody's items and the default offers (`responsible=none`). The project's
   readiness says who the tech lead is and why (`people-tech-lead`), and how many open items nobody may hold
   (`people-unheld`).

## What is refused, and what is only recorded

| Concern | Refused | Only recorded |
|:--|:--|:--|
| The setting | a `tech_lead` who is neither an owner of the project nor an administrator (422), a delay outside 1 to 720 hours | one who stops being so later: the next in the order answers, and readiness says it |
| The person | `accepted` by the rule, whatever the project sets | each naming, with its gesture, source and `via: system` |
| The tech lead | refusing or releasing a default offer (409 `tech_lead_answers`) | |
| The item | | an open item nobody may hold, because none of them reads a restricted base it names: counted by readiness, tried again by the sweep |

## Amended, and how

- **ADR 0247 §4**: "refuse … nobody" and "release … nobody". Both now give the tech lead, offered. "claim … on an
  item nobody holds" also covers one held by a default offer.
- **ADR 0247 §6**: what a leaving member held is offered to the tech lead in the same transaction.
- **ADR 0247 §7**: where a door of a shared project gave "nobody", the project's rule names someone.
- **ADR 0247 §8**: a tracker's assignee also replaces a default offer; one who is withdrawn gives the item back
  to the rule.
- **ADR 0247 §11**: `responsible=none` is what is free to take, no longer only what has no holder.

ADR 0247 §2, §3, §5, §9, §10 and §12 stand, and so does all of ADR 0248: nobody's rights, runner or
subscription is used on the strength of a default.

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| One rule for the whole organisation | every team works the same way | one project has a lead and another a rota | **Refused**: each project's own |
| A tech lead stored on each project by the migration | the reader wants one column | it is wrong the day they leave, and every departure has to rewrite it | **Refused**: worked out |
| The rule also accepts | nobody forgets to accept | a person's rights and subscription are used without them | **Refused** here. A person who agrees *in advance* is another decision, theirs to take |
| Refusing a work item until someone is named | the opener always knows | a tracker, a schedule or a finding has nobody to ask | **Refused** |
| The next maintainer after an offer expires | the rota is large and always present | an item goes round a team that is away | **Refused**: the tech lead, once |

## Consequences

- **No notice is sent for an offer.** ADR 0247 §5 describes one (`item_offered`), and it was never built. The person
  sees the item in what waits for them and on the board. Telling them is a story of its own.
- **The delay counts every hour**, nights and week-ends included.
- **The items open before the upgrade are given within ten minutes of it**, all to the tech lead under the
  default rule: a project with a long list will see it appear at once in that person's list.
- **During a rolling upgrade**, a replica of the previous release answers an error when it reads an item the new
  one has just given by default, until it is replaced. The value is unknown to its contract.
- A client that read `responsible=none` as "no holder" now also receives items whose holder is a default offer.
- Held by `apps/api/tests/test_default_responsible.py` (the order, the turn, the setting, the sweep, the delay,
  the doors), `::test_two_births_at_once_go_to_two_maintainers` on PostgreSQL,
  `apps/api/tests/test_responsible_by_default_migration.py` both ways on both databases, and
  `apps/web/tests/responsible-rule.test.tsx`.
