# 0304 — A subscription run's tokens, and how full its person's plan is, come from the vendor's CLI

- **Status**: accepted, 2026-12-15 (the product owner's request of 2026-12-15, stream S89; amends
  [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md) §7 and
  [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md) §4; each clause is quoted under
  "Amended, and how")
- **Concerns**: `tranibor_core.subscription_usage`, `tranibor_core.lent_choice`, `tranibor_core.placement`
  (`lent_reserved`); the runner's `subscription_meter` and its ACP client; `POST /internal/runs/{id}/events`,
  `services.lent_subscriptions.note_usage`; the orchestrator's `_book_subscription`; the table `lent_accounts`;
  `GET /me/lent-subscriptions` (`usage`, `choice.reserve_percent`); the account page's *My AI accounts*

## Context

A run on a person's own subscription has no gateway key, so nothing counted it: its ledger line says 0 tokens,
unmeasured (ADR 0264 §7). Since ADR 0303 such a run serves team projects, on the plan its person also works with
all day. The product owner asked for two things: count the tokens, and show the person how full their plan is, so
that the platform's runs do not use it up.

What the vendor's CLI knows was read from the pinned packages (`@agentclientprotocol/claude-agent-acp` 0.85.1 and
the CLI it carries) and checked on one real answer on 2026-12-15:

- **The tokens**: the message that ends a turn (`result`) holds the session's running total by model
  (`modelUsage`), a turn that failed included.
- **How full the plan is**: with each answer the vendor gives, for each usage window (five hours, a week, a week of
  one model family), the share used and the moment it is reset. The CLI passes it on (`rate_limit_event`,
  `unifiedWindows`), in a field marked internal.
- **The plan's type** (Pro, Max, Ultra): not given. The CLI reads it from the account's profile, which the token
  of `claude setup-token` may not read; with such a token the CLI leaves it empty.

## Decision

1. **The runner reads the vendor's CLI, and writes numbers only.** A subscription run's session is opened with a
   request, which the pinned adapter honours, for the CLI's own `result` and `rate_limit_event` messages and no
   other. Two lines of the run's journal come out of them: `model.usage`, the tokens of each turn by model, and
   `subscription.usage`, each window's share and reset. A conversation taken up again continues its total: the
   run counts its own turns, not the ones before. Nothing else of a message is kept. It holds at a person's own
   runner too. A gateway run asks for nothing and is counted by its gateway, as before.
2. **The platform keeps both.** The tokens go on the run, on its one `subscription` ledger line and in the work
   item's totals; the cost stays 0 and `priced_by: none`, no USD budget counts them, and the run's model calls
   stay unknown. A run whose CLI counted nothing stays `unmeasured`. The windows go on the person's account as soon
   as they are said, for a run on the platform only, on the token the run started with: their own machine may be
   signed in elsewhere, and a replaced token may be another account. They are kept nowhere else: the stored journal, which the project's members read,
   holds that the line was written and not what it said. A window the vendor did not name again is kept
   until its reset; one said to be reset more than eight days ahead is dropped.
3. **A person may keep a part of their plan.** `reserve_percent`, 0 to 90: once one window is as full as 100 less
   that part, whoever filled it, no new run of theirs starts on the account until the window is reset. The run goes
   to the organisation's gateway and says so (`lent_reserved`), without a figure, since the project's members read it, or is refused where the policy lists no gateway.
   It applies whatever the person chose for a stop, since nothing stopped. A run that started goes on. The API's
   default is 0, what every account had; the console proposes 20 for a new connection.
4. **After a limit, the account rests until the full window is reset**, when the vendor named one; an hour
   otherwise, as before.
5. **The account page says what is known and what is not**: one bar per window with its reset and when it was said,
   the caller's runs on the account and their tokens over seven days, until when the reserve holds, and that the
   vendor does not tell the plan's type to this kind of token. Nothing is shown of it to anyone else.

## Amended, and how

- **ADR 0264 §7**, the line of kind `subscription` at "cost 0, unmeasured": cost 0, with the tokens the vendor's CLI
  counted; `unmeasured` only when it counted none. No USD cap counts it, as before.
- **ADR 0303 §4**, "The account is then left alone for an hour after a limit, because the vendor gives the reset time
  in words only": the reset is also given as a number, beside the words. The hour is what is left when it is not.

## Recorded, and not prevented

- **The windows are as old as the last run.** The vendor is not asked on its own: nothing calls it without a run.
  A person who fills their plan elsewhere between two runs is seen at the next run's first answer.
- **A run may go past the reserve.** It is checked when a run is placed. Several runs placed together each see the
  same figure.
- **The field is internal.** A release of the CLI that drops it leaves the plan's usage unknown, and a reserve
  then holds nothing back; the tokens do not depend on it. Both are read by one module, and a bump of the pinned
  adapter is checked against it.
- **A run could lie about its own person's plan.** The figures come through the run's door. They move nothing but
  where that same person's next runs go, for eight days at most.
- **Conversation turns on a person's runner still book 0 tokens.** They go through another command of the runner.

## Alternatives rejected

- *Ask the vendor's usage address with the token*: it needs a right the token lacks, and the platform never calls
  the vendor with a person's token (ADR 0297).
- *Let the person type their plan's type*: it would look known when it is declared, and no rule here needs it.
- *Read ACP's `usage_update`*: the adapter drops the plan's figures before the first answer and the tokens of a
  turn that failed.
- *Price the tokens at the API's rates*: the person paid a plan, not tokens; ADR 0264 §7 already refused a
  would-have-cost.
- *Stop a run that crosses the reserve*: the work would be lost and paid twice. The vendor's own limit still stops
  it.

## Tests

Named in the row of S89-94 in `docs/plan/status/S89.md`.
