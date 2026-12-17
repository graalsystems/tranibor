# 0307 — Ask answers a person on the AI account they lent: a turn of the vendor's CLI, masked by the platform

- **Status**: accepted, 2026-12-16 (the product owner's decision of 2026-12-16, stream S89; amends
  [ADR 0262](0262-a-person-s-own-machine-runs-that-person-s-runs.md) §11,
  [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md) §8 and §10,
  [ADR 0303](0303-a-person-chooses-where-the-subscription-they-lent-serves.md) §3 and §4,
  [ADR 0304](0304-a-subscription-run-s-tokens-and-its-plan-s-windows-come-from-the-vendor-s-cli.md) and
  [ADR 0306](0306-a-person-asks-whether-the-account-they-lent-answers.md); each clause is quoted under "Amended, and
  how")
- **Concerns**: `tranibor_core.{lent_turn,lent_choice,text_guard}`; `services.{lent_turns,runner_turns,conversations}`;
  `LentSubscriptionChoice.ask`, `AgentSessionTurn`, `AgentSessionTurnResult`; the table `lent_accounts` (`ask`); the
  workflow `LentTurn` and its activity `serve_lent_turn`; the runner's `serve-turn`; the account page's *My AI accounts*

## Context

A person's runs may go on the Claude subscription they lent (ADR 0297, ADR 0303). Their discussions with the house
assistant did not: they called the organisation's gateway, and the page said so. The product owner asked for both.

Three things stood in the way. The platform never calls the vendor's API with a person's token: only the unmodified
Claude Code may (ADR 0306, "Context"). The gateway masks what a discussion sends, and these calls cross none. And a
pod that starts cold makes a person wait for a word.

The pieces were there. A conversation placed on a person's own machine already hands each turn to the runner's
`serve-turn`, which runs Claude Code and gives it the platform's tools (ADR 0262 §11). A check already starts the same
CLI in a warm runner of the platform, with the lent token and the vendor's hosts (ADR 0306).

## Decision

1. **A turn on the lent account is a runner's turn, in a runner of the platform.** Same token (`turn-{conversation}-{n}`),
   same routes, same bookings as on the person's machine; a pod stands in its place. The workflow `LentTurn` starts it,
   waits for it, removes it and closes a turn it left without a word. The CLI is the pinned one, started as a
   subscription run's is (ADR 0264 §4-5). A pod serves one turn and keeps nothing: the history comes with each.
2. **Its person turns it on, and it is off until then.** `ask` on the account's choice, beside `serves`. In their own
   space that is enough. In a project's discussion the rules of a run hold too: the organisation's switch
   (`project_subscriptions`) and `serves`.
3. **Each turn decides for itself.** The account answers when all of these hold: `ask` is on; the account neither rests
   nor reached its reserve; the discussion's model is the vendor's, by its own id or by the organisation's catalogue;
   the message has no image; the assistant answers a prompt in plain text; the vendor's hosts are not denied; and (4) can
   mask. Otherwise the gateway answers, as before, and nothing is said: the person chose a preference. Nothing is kept on
   the conversation, so the next turn may go the other way.
4. **The platform masks, with the gateway's detectors.** All the model learns passes through the platform first:
   the instructions, the history, the message, the memory, each tool's answer. Where the project's policy masks secrets
   or personal data, the same functions the gateway loads run on those texts (`text_guard`). So a project that masks is
   served, and a policy ceiling that requires masking is met, where a run's calls, which hold files the platform never
   read, are not. `content.pii: block` stays on the
   gateway: it refuses a call it sees, and the platform sees only what it hands over.
5. **The model is told what the gateway's is.** The same system messages, in the same order, and the same tools. Their
   schemas are not all sent with each call: the CLI is given their names and loads the ones it uses, so that two hundred
   tools do not fill the person's plan. Built-in tools are off. What a tool does is shown in the thread as it is for the
   platform's loop.
6. **Tokens, and no money.** The turn books the tokens the CLI counted on a `subscription` line at cost 0, outside every
   USD cap, and the plan's windows go on the account. The answer's details say whose account answered; the account's page
   counts the answers.
7. **When it does not answer**, the person is told why in one of three ways: the plan is at its limit, the vendor refused the
   account, or the turn failed. The first two are written on the account as a run's stop is. With `on_stop:
   organisation`, the gateway answers the same message in the same request, only if the person was shown nothing and no tool was
   called: never twice a word, never twice an effect. With `on_stop: ask`, the account is tried again at the next message.

## Amended, and how

- **ADR 0262 §11**, a conversation records where it runs "for its whole life", and "An offer not claimed within
  `claim_wait_s` (20 seconds by default) fails the turn `runner_offline`": unchanged on a person's machine. A turn on a
  lent account is chosen by turn on a conversation placed `platform`, is no offer, and has 60 seconds to be taken.
- **ADR 0264 §10**, a conversation turn on the runner: the same rules, in a runner of the platform, for an account lent to it.
  Its first model call carries instructions as it does there.
- **ADR 0264 §8**, signed out or at its limit, a turn goes to its person and is never sent to the gateway: for a lent
  account whose person chose `organisation`, it is (7).
- **ADR 0303 §3**, a project that masks stays on the gateway under `unmasked_projects`: true of runs. A discussion's
  turn is masked by the platform (4), so either state of the switch serves it.
- **ADR 0304**, "Conversation turns on a person's runner still book 0 tokens": still true there. A turn on a lent
  account books its own.
- **ADR 0306**, the page says that Ask does not use the account: it says when it does.

## Recorded, and not prevented

- **It starts slower.** A pod is handed the turn, then the CLI starts: a few seconds from a warm pool, more without one.
  The page says so where it is chosen.
- **The vendor's own prompt is sent too**, about 12 kB with the tools' names, and counts in the person's plan.
- **The history is a recap.** Each pod is new: it is given the text of the messages that came before and not what the
  tools answered in them. A long discussion about one document may read it again.
- **A title is cut from the first message**, as on a person's machine: no model writes it.
- **The masking is the detectors'.** What the gateway's miss, these miss. What the model writes is masked in the
  tools it calls, not checked again as a call.
- **A warm runner of an earlier release** knows no turn. The turn fails, or the gateway answers it, until the pool is of
  the release.
- **The vendor's terms are read, not proven**, as ADR 0303 records.

## Alternatives rejected

- *Call the vendor's API from the platform with the token*: what the vendor forbids a third party, and ADR 0297 and ADR 0306 refused.
  Its GitHub Action installs and runs Claude Code; so does this.
- *Keep one pod by discussion*: warmer, and a token would sit in an idle pod between two messages.
- *Let the CLI take its own tools or its own memory*: the discussion would do things the platform neither shows nor allows.
- *Place the whole conversation there at its opening*: a change of model, an image or a full plan would end it.
- *Refuse a turn the account cannot answer*: a preference would then break a discussion the gateway can serve.
- *Fall back after something was shown*: the person would read two answers in one, and an action could be proposed twice.

## Tests

Named in the row of S89-97 in `docs/plan/status/S89.md`.
