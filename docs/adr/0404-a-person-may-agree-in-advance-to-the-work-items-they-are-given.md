# 0404 — A person may agree in advance to the work items they are given

- **Status**: accepted, 2026-12-31 (product owner: find a way to accept automatically; what another maintainer
  opened may be accepted this way and served by the person's lent subscription, "it is the tech lead, so yes";
  and each project configures it)
- **Concerns**: the table `standing_acceptances`; `work_items.responsible_agreement_id` and
  `work_item_responsibility.agreement_id`; `services/standing_acceptances.py`; `GET` and
  `POST /me/standing-acceptances`, `DELETE /me/standing-acceptances/{agreement_id}`; the project
  configuration's `responsibility.standing_acceptance`; the placement of a run (`tranibor_core.placement`,
  the orchestrator's `place_run`); the account page and the item page. Amends
  [ADR 0247](0247-a-work-item-has-a-responsible-person.md) §2,
  [ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md) §1 and
  [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md) §2.

## Context

Since [ADR 0403](0403-an-open-work-item-always-has-a-responsible-person.md) an open work item always has someone
it is offered to, usually the tech lead. They still have to accept each one by hand, and until they do, the
subscription they lent serves none of them. A tech lead who has already decided to answer for what their team
opens repeats the same gesture for every item.

ADR 0247 §2 has a reason: an acceptance lends a run the person's rights, runner and subscription, so nobody may
make it for them. Two things follow. Agreeing must stay the person's own gesture; and what is lent on the
strength of an agreement must be weighed again, since they have not seen the item.

## Decision

1. **An agreement is the person's own gesture, made once for later.** They give it from their account, in their
   own session, signed in less than ten minutes ago: what accepting asks. A token or the MCP door is refused
   (403), an older sign-in is asked again (401 `step_up_required`). An administrator can neither give nor read one
   for them. Only a maintainer has one to give: a `project_owner` or an `approver` of the project, or an
   `org_admin`.
2. **It is bounded, and ends by itself.** One project, or every project of the organisation they maintain; whose
   items (`mine`, `maintainers`, `members`); 1 to 50 open items at most, 10 unless they say otherwise; 90 days at
   most. They end it at once. It stops the day they are no longer a maintainer. One agreement is in force for a
   place, and a project's own comes before the one for all.
3. **It accepts an item that has just been offered to them**, whoever offered it, when the item was *opened by a
   person* the agreement names. The opener is read from `initiated_by`, which the door wrote from the caller it had
   authenticated, through fan-out parents; never from the reporter nor anything the item says. An item from a
   tracker, a trigger, a schedule, a finding or another agent always waits for the person: its text may be
   anyone's. So does:
   - an item above the number of open ones;
   - an item they have just let go;
   - an item whose workflow excludes its responsible person from an approval, since accepting for them could leave
     nobody to approve it.
4. **It lends the subscription, and neither the rights nor the machine.**

   | What the run uses | Accepted by hand | Accepted in advance |
   |:--|:--|:--|
   | Rights, restricted bases, publication | the responsible person's | its initiator's, as before |
   | The person's runner | yes, where the project opts in | never |
   | The person's lent subscription | where they and the organisation chose | the same, and only when they or a maintainer opened the item |

   Someone else's text would otherwise run on the person's own computer, or read what only they may read, before
   they saw it. This holds for the items they opened themself too: a stolen token of theirs can open an item, and
   must not reach their machine by it. **Accept it myself**, on the item page, lends the rest.
5. **Each project says how far it goes**: `responsibility.standing_acceptance`, `none`, `mine`, `maintainers` (by
   default) or `members`, in its settings under People. The narrower of the project's and the person's wins, read at
   every acceptance.
6. **It is seen.** The history has two rows, the offer then the acceptance, which names the agreement and is signed
   by nobody (`via: system`). The item page says it was accepted automatically, by the agreement of which day. The
   account page lists what is in force and how many open items it holds. Giving and ending are audited.
7. **The database holds it too.** An acceptance nobody signed is refused unless it names an agreement; on
   PostgreSQL a trigger refuses one that is another person's, another organisation's, for another project, revoked
   or expired. The agreement's row is locked while an item is accepted, so two items offered at once never pass
   its number.

## What is refused, and what is only recorded

| Concern | Refused | Only recorded |
|:--|:--|:--|
| Giving | a token (403), an old sign-in (401), a project they do not maintain (422), more than 90 days or 50 items (422) | the agreement and its audit row |
| Accepting | an acceptance no agreement of that person covers (the database's check and trigger) | an offer it did not accept, and why, in the API's log |
| Running | their machine: a project that *requires* a person's runner answers `accepted_in_advance` until they accept by hand | the run's `work_owner_user_id` is the person, its `on_behalf_of` the initiator |

## Amended, and how

- **ADR 0247 §2**, "only the person accepts, in their own session": still so. The session may now be one in which they
  agreed in advance. The check `accepted_by_self` admits a row that names such an agreement and nothing else.
- **ADR 0248 §1**, the accepted responsible person is the run's work owner *and* its subject: under an agreement they
  are its work owner for the subscription only. The subject is the initiator.
- **ADR 0303 §2**, whom the subscription serves: also a work item a maintainer opened and the person accepted in
  advance. This is the product owner's decision of 2026-12-31. It is a choice of the product, **not a lawyer's
  opinion on the provider's terms**: an organisation that wants a stricter reading sets its projects to `mine` or
  `none`.

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| The project accepts for its tech lead | nobody wants to agree to anything | a setting of someone else spends their subscription | **Refused**: only the person |
| An agreement with no end | the team never changes | it outlives what they had in mind when they gave it | **Refused**: 90 days |
| It lends everything an acceptance does | the person trusts every opener as themself | an item's text runs on their computer unseen | **Refused**: the subscription only |
| It also covers trackers and findings | the tracker is closed to outsiders | anyone who may write there chooses what is accepted | **Refused** |
| A label on the item asks for it | the opener knows best | whoever writes the item decides for the person | **Refused** |

## Consequences

- **What was offered before the agreement stays an offer.** It covers what is offered from then on.
- **No notice is sent**, neither for an item accepted this way nor before an agreement ends: they are seen on the
  account page. A reminder is a story of its own, with the notice of an offer that ADR 0403 leaves open.
- An item accepted this way counts as accepted: it does not go back to the tech lead after the delay, and nobody
  else may take charge of it until it is released.
- What an agreement accepted stays accepted when it ends; each item is released as any other. Its subscription
  still serves those items while the person may hold them; they withdraw it from their account.
- SQLite has no trigger: there, the service alone checks that the agreement is the person's. It is for development.
- Held by `apps/api/tests/test_standing_acceptances.py`,
  `::test_two_offers_at_once_never_pass_the_number_of_open_items` and `::test_the_database_refuses_…` on PostgreSQL,
  `apps/api/tests/test_standing_acceptance_migration.py` both ways on both databases,
  `apps/orchestrator/tests/test_placement_accepted_in_advance.py`, and `apps/web/tests/standing-acceptance.test.tsx`.
