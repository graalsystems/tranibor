# 0405 — A person's own token may accept what they are offered, and lends their subscription only

- **Status**: proposed, 2027-01-01 (asked for by the product owner on 2027-01-01: accepting a work item must be possible through the MCP door)
- **Concerns**: `work_items.responsible_by_token`; the history's check `accepted_by_self`; `acceptWorkItem`; the MCP door's
  `accept_work_item`; the placement of a run; the chart's `tranibor-api.tokensMayAcceptWorkItems`. Amends
  [ADR 0247](0247-a-work-item-has-a-responsible-person.md) §2 and [ADR 0030](0030-an-mcp-door-for-external-clients.md) point 5,
  for a deployment that opts in. Builds on [ADR 0404](0404-a-person-may-agree-in-advance-to-the-work-items-they-are-given.md) §4.

## Context

The platform's model credit ran out. The owner lends a subscription and asked their assistant to give them thirteen
parked work items, then to accept them. The assistant could offer each one, and accept none: an acceptance asks for
the person's session, signed in less than ten minutes ago. They had said yes twice, in writing, to the program they
were talking to.

An agreement given in advance (ADR 0404) does not answer this: it covers what is offered from then on, and only what a
person opened. These were already offered, and some came from a schedule.

ADR 0247 §2 refuses a token because an acceptance lends a run the person's rights, runner and subscription. A stolen
token can open a work item; if it could also accept it, its text would run on the person's computer.

## Decision

1. **Only where the deployment says so.** `TRANIBOR_TOKENS_MAY_ACCEPT_WORK_ITEMS`, off by default. Without it nothing
   changes: 403 `decision_requires_session`, and the door does not announce the tool.
2. **Only the person's own API token, for what is offered to them.** Never a run's token, a machine account or someone
   else's, an administrator's included. The conditions of holding are those of ADR 0247 §3, read at that moment.
3. **It lends the subscription, and neither the rights nor the machine**, as an agreement does. The person named the
   item, so the subscription serves it whoever opened it. **Accept it myself**, on the item page, lends the rest.
4. **One tool, one work item a call.** `accept_work_item` calls the route itself. It counts as a write of the day,
   starts nothing and takes no decision. Its description tells the assistant to accept only what the person asked for.
5. **It is seen.** The history says `via: api_token`, the audit row `canal: mcp`, and the item page that it was accepted
   through an assistant or a token.
6. **The database holds it too**: the signer must be the holder, as before, and an item cannot be both accepted through a
   token and through an agreement.

## What is refused, and what is only recorded

| Concern | Refused | Only recorded |
|:--|:--|:--|
| Accepting | a token where the deployment did not opt in, a run's token (403); an item offered to someone else (403) | that the person asked their assistant: the platform cannot know it |
| Running | the person's machine and their restricted reads, until they accept in their session | the subscription's use, on the run |

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| A token's acceptance lends everything | one person, one machine, no outside text | a stolen token reaches their computer | **Refused** |
| A name in `TRANIBOR_LEGACY_DECISION_ROUTES`, as `post_decision` | no new setting | that list is for clients on their way out, and deciding lends nothing | **Refused** |
| The assistant gives a link that accepts several items | the person is at a browser, signed in | they answered from a terminal or a phone | Complements it; not built |
| An agreement that covers what is already offered | the person maintains the project | a scheduled item, or one named by hand | Complements it; not built |

## Consequences

- **A stolen token can spend the subscription** of its person where the deployment opted in. It is bounded by the part they
  keep for themself, by the projects they chose, and by revoking the token.
- The ten-minute sign-in does not apply: a token has none.
- An assistant that obeys a text it read could accept an item the person did not name. The cost is the same spend, and the
  history shows it; they release the item.
- Held by `apps/api/tests/test_accepting_through_a_token.py`, `apps/api/tests/test_accepted_by_token_migration.py` both ways
  on both databases, `apps/orchestrator/tests/test_placement_accepted_in_advance.py` and
  `tests/charts/test_tokens_may_accept_work_items.py`.
