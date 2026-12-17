# 0306 — A person asks whether the AI account they lent answers: one short prompt to the vendor's CLI

- **Status**: accepted, 2026-12-16 (the product owner's request of 2026-12-16, stream S89; amends
  [ADR 0304](0304-a-subscription-run-s-tokens-and-its-plan-s-windows-come-from-the-vendor-s-cli.md) and
  [ADR 0297](0297-a-person-may-lend-their-own-subscription-to-the-platform-s-executors-for-their-own-runs.md); each
  clause is quoted under "Amended, and how")
- **Concerns**: `tranibor_core.account_check`; `POST /me/lent-subscriptions/{provider}/check`,
  `POST /internal/account-checks/{id}`, `services.lent_checks`; the table `lent_accounts` (`check_id`,
  `check_state`, `checked_at`); the workflow `AccountCheck` and its activity `check_account`; the runner's
  `check-subscription`; the account page's *My AI accounts*

## Context

A person pastes what `claude setup-token` printed and the platform seals it. Nothing then says whether it works: a
token cut short, expired or of another account is found out by the first run that fails on it. The page also says
"not known yet" of the plan until a run has used it. The product owner asked for a call to the smallest model, with a
light prompt, to verify the subscription.

Who may make that call was read again on 2026-12-16. The vendor's legal page lets a person sign in to the unmodified
Claude Code, "including where a platform hosts Claude Code", and forbids a third party to route requests through a
person's plan on their behalf. Its GitHub Action, given a subscription token, installs and runs Claude Code too. It is
the CLI that calls, not the host.

## Decision

1. **The vendor's own CLI is asked, in a runner of the platform.** The API and the workers still never call the vendor
   with a person's token. The CLI is the pinned one a run uses, started as a subscription run's is (ADR 0264 §4-5): an
   allowlisted environment, the token by name, no gateway variable. It gets one fixed sentence, the vendor's smallest
   model by the name its CLI gives the latest one (`haiku`), 64 output tokens, no thinking, no tool, an empty
   directory, and a minute.
2. **Only its person's gesture asks.** The button **Check**, in a person's session, and once when they connect a token.
   Nothing is periodic: an answer spends a little of the plan and may open its five-hour window, which the page says
   beside the button. One check of an account runs at a time.
3. **It is not a run.** It has no work item, no row in `runs`, no ledger line and no cost. Its pod speaks as
   `check-{id}`, whose token opens three things: its network, which is the vendor's hosts less what the instance, the
   organisation or the person's space denies; the proxy's report; and one route that takes a verdict. The executor is
   the one of the person's own space. The workflow's payload holds three ids.
4. **What comes back is a verdict and numbers**: `ok`, `signed_out`, `limited` or `failed`, and the plan's windows when
   the vendor gave them. What the model said is not kept. `ok` clears the account's last stop, so a run may start on it
   again; `signed_out` and `limited` are written as a run's own stop is, with what ADR 0303 §4 and ADR 0304 §4 make of
   them; `failed` says nothing of the account. The windows are kept as a run's are.
5. **An answer counts once, and only while the check is the account's.** One asked again, a token replaced or an
   account withdrawn since, and the former pod is heard by nobody. A check with no answer after six minutes has failed.

## Amended, and how

- **ADR 0304, "Recorded, and not prevented"**: "The windows are as old as the last run. The vendor is not asked on its
  own: nothing calls it without a run." They are as old as the last run or the last check; the vendor is still not asked
  on its own, and a person may ask.
- **ADR 0297**, the token is opened "only to start a run the caller is the work owner of": or a check that person asked
  for.

## Recorded, and not prevented

- **A check costs a little.** The CLI sends its own system prompt with the sentence: about 15 kB without its tools. It
  also counts tokens with the vendor, which is no model call.
- **It says what is true at that minute.** A token that answers on the smallest model may still be refused a larger one
  by the plan; the run says so then.
- **It can be slow.** The pod has to start where no warm one waits. The page waits for it and says so.
- **A warm runner of an earlier release** does not know what a `check-` is, and the check fails. It is asked again once
  the pool is of the release.

## Alternatives rejected

- *Call the vendor's API from the platform with the token*: it is what the vendor forbids a third party, and what
  ADR 0297 refused.
- *Ask the vendor's usage address*: it needs a right this kind of token lacks (ADR 0304).
- *Check every night*: each check may open a five-hour window its person did not choose.
- *Make it a run in the person's space*: a work item, a ledger line and a journal for one word, and the placement rules
  could send it elsewhere than on the account it is about.

## Tests

Named in the row of S89-96 in `docs/plan/status/S89.md`.

## Amendment, 2026-12-16: the account may answer in Ask (S89-97)

[ADR 0307](0307-ask-answers-a-person-on-the-ai-account-they-lent.md): the account's page no longer says that Ask does not use the account, it
offers it. The check is unchanged.
