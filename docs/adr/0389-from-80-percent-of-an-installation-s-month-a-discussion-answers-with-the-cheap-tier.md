# 0389 — From 80 % of an installation's month, its discussions answer with the cheap tier, when it asks

- **Status**: accepted, 2026-12-27
- **Concerns**: `services/model_reduction.py`, `services/conversation_models.cheaper_model`,
  `agent_sessions.reduced_from`, `policy_overrides.cheaper_model_near_cap`; builds on
  [ADR 0255](0255-an-agent-a-step-and-a-conversation-carry-a-reasoning-effort.md) and
  [ADR 0327](0327-a-person-chooses-the-model-of-a-discussion-among-those-the-organisation-allows.md)

## Context

An assistant installation has one budget for the whole organisation's month. Spent, its discussions are refused
until the next month. The warnings at 50, 80 and 100 % tell administrators, who can raise the cap; they do
nothing by themselves. An organisation may prefer a cheaper answer for the rest of the month to a stop.

## Decision

1. **Opt-in per installation, off by default**: `policy_overrides.cheaper_model_near_cap`, edited with the caps
   on the assistant's page, by those who may edit them. It is beside `budget`, not inside it.
2. **From 80 % of `per_installation_month_usd` in force**, a discussion's turn calls the organisation's cheap
   tier. Without a cap there is nothing to be near. The person's own month and the discussion's cap do not
   trigger it.
3. **It is admitted as a person's choice of it would be**: listed for assistants by the organisation, enabled,
   inside every level's rules, then the data-class check. It must also be **known to cost less**: both models
   priced, neither price higher and one lower. A discussion that shows images keeps its model unless the cheap
   one reads them. So does a discussion whose history, with the message sent, would have to be compressed for the
   cheap tier's smaller window (`compression_threshold`; an unknown window counts as the smallest): a compression
   stays in the history, so the discussion would not be whole again when its own model comes back. If any of this fails, the turn keeps its model; no rule is relaxed for the budget.
4. **The person's choice is never written over.** The one resolution point is the turn: it puts the
   discussion's model back, then reduces it for this turn if the month still asks. `record.model` is what the
   turn calls, so its key, its ledger line and its journal agree; `agent_sessions.reduced_from` keeps the way
   back. A new month, a raised cap or the setting switched off takes effect at the next turn, and so does a
   model the person chooses meanwhile (as their choice, reduced again while the month asks).
5. **The person is told** in the discussion which model answers and instead of which, for as long as it holds
   (`budget.reduced_model`, `budget.reduced_from`); `turn.started` journals `reduced_from`.
6. **100 % still stops everything.**

## Consequences

- Only discussions turned by the platform are reduced. Scheduled tasks and research runs resolve their model in
  the orchestrator, not at this point, and are not changed; nor are turns on a person's own runner or account,
  which the platform does not pay, or code and voice sessions.
- The cheaper model may answer less well. That is why it is opt-in, and why the discussion says it.
- The notice reaches the person with the answer, not before the message is sent.

## Alternatives discarded

- **On by default**: it changes the quality of answers without anyone deciding it.
- **A model named in the setting**: a second place to choose models, outside the organisation's tiers.
- **Writing the cheap model into `model_choice`**: the person's choice would be lost, and someone would have to
  restore it at the turn of the month.
