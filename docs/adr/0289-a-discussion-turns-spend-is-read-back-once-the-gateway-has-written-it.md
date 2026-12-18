# 0289 — A discussion turn's spend is read back once the gateway has written it

- **Status**: accepted, 2026-12-11; story S63-133; amends the turn's settlement of
  [ADR 0188](0188-the-cost-ledger-separates-cache-writes-from-cache-reads.md) and
  [ADR 0200](0200-cache-tokens-are-priced-at-their-own-rates.md) (what is read back and how it is priced stays)
- **Concerns**: `services/conversations.py` (`_settle_turn`), `config.py`, the fake gateway,
  `tranibor_core/prompt_loop.py`, `docs/deployment.md`

## Context

A discussion turn runs on its own virtual key. When the turn ended, `_settle_turn` read the key's spend from
the gateway at once, booked it in `cost_ledger` with `session_id`, then revoked the key. LiteLLM writes its
spend to its database asynchronously, in batches (`proxy_batch_write_at` and its spend-update queue), so a read
right after the turn finds nothing. Measured on 2026-12-11: on dev, two Ask discussions (three turns) booked
`tokens_in=0, tokens_out=0, tokens_cached=0` while `LiteLLM_SpendLogs` held those calls (8948 / 153 / 9081
prompt tokens) a little later; in production, 35 of 48 turns with a `session_id` were at zero on 2026-12-04 and
all 6 on 2026-12-09. Everything that reads the ledger for discussions under-counted: the month's spend, the
assistants' access caps, `tranibor_assistant_prompt_tokens_total`.

A run does not have the same pattern in the same way: `collect_spend` (orchestrator) reads after the runner's
pod has ended and is an activity that can be retried; it is not changed here (see "Not done").

## Decision

1. **The settlement waits for the gateway, off the request.** `_settle_turn` reads the key's spend once. When it
   shows the turn (tokens, and at least as many requests as the loop made model calls), the turn is booked at
   once as before. Else a task of its own, with its own database session, reads again every
   `turn_spend_readback_step_s` (1.5 s) until it does or `turn_spend_readback_timeout_s` (30 s) is out. The
   answer does not wait: the task starts after the model's last call and outlives the request.
2. **The key is revoked after the readback**, in the same booking. Its TTL (`TURN_KEY_TTL_S`) is the net if the
   process dies while waiting; the money is then not booked (see "Not done").
3. **At the timeout the loop's count is booked**, summed over the turn's model calls: `prompt_tokens`,
   `completion_tokens`, the cache read (`cache_read_input_tokens`, else `prompt_tokens_details.cached_tokens`,
   now summed flat by the loop as `cached_tokens`) and the cache write (`cache_creation_input_tokens`), priced at
   the gateway's listed prices (a read at a tenth, a write at 1.25x) or the organisation's override. An estimate
   is told by the log `conversation.spend_estimated` and `"estimated": true` in the `turn.ended` event; the ledger
   has no column for it and none is added. It leaves out the title call of a first turn, which the loop does
   not see.
4. **A turn is booked once.** `turn.ended` of that turn number in the journal is the mark: a second settlement
   of the same key finds it and does nothing; an in-process set covers two settlements at the same time. A
   journal number that meets the next turn's is retried.
5. **The fake gateway can delay a spend** (`spend_delay_reads`: the first N reads of a key answer nothing).
6. `TRANIBOR_TURN_SPEND_READBACK_TIMEOUT_S` = 0 books the loop's count at once (no wait).

## Consequences

- `turn.ended` and `turn.usage` of a turn whose gateway was late are journaled after the answer, so after the
  next turn's first events if the person is quick. A reader of the journal does not rely on their position.
- A conversation's `cost_usd` is added in the database (not on a copy), so a next turn's own addition is not lost.
- The spend of turns under-counted since early December is **not** backfilled. `LiteLLM_SpendLogs` (database
  `litellm`, by `api_key` of the turn's key) holds the truth for a manual backfill.

## Not done

- A process that dies while a settlement waits loses that booking (the key dies at its TTL). A sweep that reads the
  spend of expired turn keys would close it.
- Runs: `collect_spend` is not changed; whether a run's spend is also read too early on LiteLLM is to be measured.
  **Amended 2026-12-16 (#3069):** it was, about a third of the runs from late November booked 0 tokens.
  `collect_spend` now waits the same way when the runner counted the run's tokens (`model.usage`): it reads the
  key again every `run_spend_readback_step_s` until the gateway shows tokens and at least one request per
  counted turn, or `run_spend_readback_timeout_s` (30 s) is out; then it books the runner's count at the
  gateway's listed prices and the run's tokens say `estimated`. A run its runner counted nothing for is still
  read once. The past rows are not backfilled.
