# 0287 — A retry after a guard stop on green evidence gets a reserve

- **Status**: accepted, 2026-12-11; finding #1922 (origin #1869); amends [ADR 0047](0047-a-budget-is-a-reservation.md)
- **Concerns**: `activities/stage_retry_reserve.py` (new), `activities/stage_refusals.py`
  (`_reserved_budget`), `config.py` (`guard_retry_reserve_max_usd`)

## Context

The runner stops an agent with `reason: loop` or `max_turns`. On FON-319 a false `loop` stop (#1869) hit a
stage whose Definition-of-done evidence was green (411 tests, none failing, lint ok, a 132-line diff). The
stage is retried like any failed one, but the stopped attempt had spent the work item's budget, so the retry
started on the remainder and the agent met `Max budget: 0.694`: one false positive failed the item twice,
and nobody was told why.

Options put to the owner: (a) accept the stage on the evidence, (b) retry with a reserve and report what the
stop consumed, (c) keep as is. The owner chose (b). (a) stays rejected: a stop is not a verdict, and the
gates still judge a finished stage.

## Decision

1. **When.** The attempt is `n > 1`, attempt `n-1` of the same transition recorded `reason` `loop` or
   `max_turns`, and its evidence is green *as measured by the runner* (ADR 0045): `tests_run > 0`,
   `tests_failed == 0`, `lint == ok`, `diff_lines > 0`. The agent's own claims never count.
2. **The reserve** is what a normal attempt of the stage is allotted (`stage_usd`), at most
   `TRANIBOR_GUARD_RETRY_RESERVE_MAX_USD` (default 5 USD). The work item's budget is raised by what it lacks
   (`budget_top_up_usd`, the field a person's top-up uses), so the reservation, the key and the end-of-stage
   check (`ticket_budget_usd`) all see the same figure. Nothing is added when the remainder already covers it.
3. **Once per stage and work item.** A retry stopped again, even on green evidence, gets no second reserve: it
   goes to a person as before. This is what keeps the cap from becoming a loop on money.
4. **Hard caps still hold.** The project day, organisation month and agent caps are not raised. If they leave
   less than the reserve, the retry does not start, the top-up is not kept, and the stage is refused on budget
   with a summary in plain words: what the stopped attempt spent, what was left, what was reserved, and which
   cap denies it. The agent never meets a bare "Max budget".
5. **Reported.** A `tranibor.cost.alert` event with `reason: retry_reserve` (existing type, free payload: no
   contract change) carries `spent_usd`, `left_usd`, `reserved_usd`, `top_up_usd`, `granted`, `previous_run`,
   `stopped_by`. A grant is also appended to the stopped attempt's own summary, where the operator reads why it
   stopped.
6. **No workflow code.** The decision is taken in `prepare_stage`, an activity replayed by its `run_id`, whose
   result the workflow already records: no `workflow.patched`, no new history.

## Consequences

- A guard stop on green evidence costs at most one extra attempt of money, bounded by the cap, and says so.
- The extra top-up is visible in the work item's budget; it is not audited as a person's grant (the event is
  its record).
- Not covered: a stop whose evidence is not green keeps today's behaviour; a run on a person's subscription
  reserves nothing and is unaffected.
