# 0406 — A usage rule may stop a message before the model reads it, and the person may go on

- **Status**: accepted by the product owner, 2027-01-02 (asked for by the product owner on 2026-12-23: detect the uses an organisation does not
  want, and let the person go on or say that the platform is wrong)
- **Concerns**: a turn of a discussion (`services/conversations._turn`), a new seam `declare_turn_check`, the contract of a
  turn (`usage_ack`, two refusals), the cost ledger. Builds on [ADR 0257](0257-permissions-are-rules-a-person-can-read.md),
  whose content checks read a workflow's runs and not a discussion, and on the seams of `extensions.py`.

## Context

Ask answers any question, a personal one included. Its instructions now turn advice on one's own health, legal trouble
or money to who can help (S63-179), which is a request made to a model: nobody can change it per organisation, count
what it does, or stop a message before it is read.

Measured on 2026-12-24 on 176 invented French messages, 96 of them about work, with one prompt that names four labels
(work, personal, sensitive, misuse):

| Alias | Work taken for something else | Usual delay | Cost of 1,000 messages |
|:--|:--|:--|:--|
| `platform/cheap` | 2 of 96 | 0.9 s | 0.044 USD |
| `platform/decide` | 0 of 92, then 2 of 192 on a second pass; 4 calls failed | 1.2 s, and about 60 s for 1 call in 12 | 0.045 USD |

The cost does not matter. The errors and the slow calls do: the set is small and invented, so it does not show that
fewer than 1 % of work messages would be stopped. And on 2027-01-02 a gateway out of credit failed every call: a check
that stops a message when its model is down would have stopped everybody's work.

## Decision

1. **The core owns one point, and no rule.** `declare_turn_check(name, function)`: called once per message a person
   sends, after the refusals that cost nothing (`refuse_if_not_allowed`) and before the turn is offered to a runner, a
   lent account or the gateway, so that no way of answering goes around it. With no check declared, a turn is
   what it is today: no call, no delay.
2. **A check answers one of four things**: `pass`, `inform` (the answer comes, with a sentence beside it), `confirm` (the
   turn stops until the person goes on) or `stop`. The strictest of several wins. A rule is a sentence an administrator
   wrote, with examples on both sides; the person always reads which rule, in its own words.
3. **The person may go on.** A `confirm` is a `409 usage_confirm` with the rule, its version and an acknowledgement bound
   to the person, the discussion and the message's digest, valid for ten minutes. Sent back as `usage_ack` from their own session, the
   turn runs. A reason is optional, from a short list. Through another door (MCP, A2A, a token) the answer is a link to
   the console: a program never goes on for the person.
4. **The person may say that it is wrong**, on any of the three. Only then is the message read by someone else, and only the message
   they chose to send, after being told who will read it.
5. **A check that does not answer in two seconds passes**, as does one that fails. The turn says it was not checked, in
   the counters and not to the person. An organisation may ask that `stop` rules fail closed, rule by rule.
6. **Nothing is kept about the person.** No label on the discussion, the message or the person; the decision lives in the
   answer. Counters are per rule, per day and per group of at least five people; below five they are withheld. An
   administrator sees no list of people, and there is no setting that gives one.
7. **The call is booked** as the platform's own, under the organisation, with its purpose (`usage_check`): it is visible in the
   costs and never counted in the discussion's cap.
8. **Off until the organisation turns it on**, rule by rule, first in observation (`pass`, counted). In the European Union,
   observing what employees write may need the works council and the data protection officer first: the
   console says so where it is turned on, and the platform decides nothing for them.

**Core and enterprise.** The core holds the point, the contract, the refusals on every screen and the cost line. The
enterprise edition holds the rules, their editor and trial, the library given by default, the counters, the reports, the
contestations and the exceptions by group.

## What is refused, and what is only recorded

| Concern | Refused | Only recorded |
|:--|:--|:--|
| A message | `stop`; `confirm` without a valid acknowledgement from the person's session | `inform`, a check that did not answer |
| A rule | one with no model to judge it, when it is written (`content.no_judge`, S91-40) | its trial on examples |
| Reading about a person | always: no route, no export, no audit row names who was stopped | the audit says who changed a rule |

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| The instructions of the assistant alone | advice, tone, one assistant | an organisation wants its own rule, a figure, or a stop | Kept beside it (S63-179) |
| `content.denied_topics` extended to discussions | a topic no one may ever read or write | the person is right: it blocks with no way on, and its judge fails closed | **Refused** for a person's message |
| Judge the whole discussion afterwards | the cost of a call per message matters | the answer was already given, and it keeps a label on what a person wrote | **Refused** |
| A list of words | a code name, a client's name | "sore throat" is a sick leave as often as a remedy | **Refused** as the way to judge a use |
| Judge in parallel, and cut the answer | the delay matters more than what is read | the model already read it, its tools may have acted | **Refused** for `confirm` and `stop`; possible for `inform` |

## Consequences

- A message waits up to two seconds more where a rule is on. To measure in observation before any `confirm`.
- Going on is easy, on purpose: it stops a mistake, not someone determined. Access stays the business of permissions.
- A follow-up ("and for the second one?") says nothing alone. The check receives the message and the discussion's
  title; what it cannot tell is work.
- Before the first `confirm`: a set of real messages given with consent, with at most 1 % of the work messages stopped.
- A code session and a work item do not go through this point. They come after, if the observation shows a need.
- Not built. Each part lands with its own story, the contract first.
