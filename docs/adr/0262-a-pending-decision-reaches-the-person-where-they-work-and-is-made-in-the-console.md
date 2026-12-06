# 0262 — A pending decision reaches the person where they work, and is made in the console

- **Status**: proposed, 2026-12-02 (plan [PLAN-2026-12-02-desk-work](../plan/PLAN-2026-12-02-desk-work.md),
  decision D2, story S92-02)
- **Concerns**: `apps/api/src/tranibor_api/services/my_pending.py` (`pending_for`), the notifiers of
  `packages/adapters/src/tranibor_adapters/notify/` (`email.py`, `teams.py`), `services/task_delivery.py`
  (`notifier_for`), a person's notification preferences (new), a `notifier` plugin profile (new, through a
  `contract-change` PR, beside `plugin-tracker-profile.schema.json`), `freshness.py`; builds on
  [ADR 0035](0035-governed-actions-in-the-core.md) §6 (a decision needs a fresh authentication),
  [ADR 0193](0193-the-phone-is-a-surface-of-the-platform.md) §4-5 (what waits reaches the phone),
  [ADR 0224](0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md) (a
  plugin server implements a profile) and
  [ADR 0261](0261-one-person-decides-a-batch-of-proposed-actions-each-line-stays-its-own-action.md) (a batch)

## Context

A person who approves lives in their mailbox and their chat; the console is a tab they open when told to. What
the platform tells them today (checked on `main` at `b0817bc`):

- **What waits is known, per person.** `GET /me/pending` (`services/my_pending.py`) lists the human steps, the
  governed actions, the conversation actions and the launches a person may decide, each filtered by the very
  check its decision applies and each with a console link (`/p/<project>/actions/<id>` for an action).
- **Nobody is told when something starts to wait.** `propose` persists `ACTION_PROPOSED`
  (`services/actions.py:146`); nothing reads it to tell a person. The only message is a human request's 24-hour
  reminder (`_remind`, `apps/orchestrator/src/tranibor_orchestrator/workflows/interpreter_parts/humans.py:167`),
  sent to the **project's** `notify` target (a Slack channel or a list of addresses), not to the people who may
  decide.
- **The senders exist.** An SMTP notifier (`notify/email.py`) and a Teams notifier that posts an Adaptive Card
  with an "Open in Tranibor" link (`notify/teams.py`) serve a task's outputs (ADR 0137, `task_delivery.py`). The
  Teams notifier posts to a channel's incoming webhook: it cannot address one person.
- **The phone is decided, not built.** ADR 0193 §4 sends what waits by Web Push (the server side, ADR 0194, is in
  an open pull request; S81-03 not started) and §5 keeps the fresh sign-in on the phone.
- **A plugin may run a chat bot** whose verified deliveries become work items (the tracker profile, ADR 0198),
  but the core has no way to ask such a bot to tell a person something.

## Decision

1. **One feed, several channels.** What a person is told is what `pending_for` returns for them, nothing wider:
   an item they may not decide is never sent. A batch (ADR 0261) is one entry ("12 actions of REQ-2026-11
   wait for you"). The channels are the console (as today), the phone (ADR 0193), the e-mail digest (2) and a
   chat card (3); the person chooses theirs, an organisation may turn a channel off.

2. **The e-mail digest.** Sent to the person's own address, at most once per period they choose (every hour,
   twice a day, daily; never more than one mail per new item), and only when something new waits: each entry
   its kind, title, project, age, the approval's reason when there is one (ADR 0250 §5), and its direct link.
   It goes through the organisation's e-mail notifier (an organisation connector of capability `notify`, type
   `email`, set by an administrator); a deployment without one sends no digest and says so in the person's
   settings, never silently. What was sent is kept per person and item, so a retried pass sends nothing twice.

3. **The chat card through a seam a plugin's bot implements.** A plugin's server may implement the `notifier`
   profile: one tool, `notify_person`, with the person (their e-mail and their subject at the identity
   provider), the entry (kind, title, one line, the link) and an idempotency key; its answer says `delivered`,
   `unknown_person` or `not_reachable`. The core calls it with the server's own identity, through the broker and
   the organisation's egress rules, as a write it may repeat under its key. The bot (for example a Teams bot that
   holds a conversation with the person) renders the card; the core ships no bot and names no vendor in this
   seam. The core's own channel-bound Teams notifier stays for channels.

4. **A message links, it never decides.** The digest and the card carry one link per entry to the decision's
   page (or the batch's table) and no decision button, no `Action.Submit`, no reply address that decides. A
   reply to the mail is not read. The link opens the console; the decision asks for a fresh authentication there
   (`401 step_up_required`, then `GET /api/v1/auth/login?reauth=1` and back to the same page), as every decision
   does (ADR 0035 §6, ADR 0193 §5). A link carries the item's id, never a token: opened by someone else, it shows
   a sign-in page.

5. **What a message holds.** A title, one line, the project, the age and the link; never an action's arguments
   beyond what the person's own console shows in the list, never a tool result, never a secret (the payload rule
   of ADR 0193 §4). An item that leaves the feed (decided by someone else) is not sent; one already sent is
   marked decided in the next digest.

6. **Reminders follow the person.** A human step's reminder and an action pending past its rule's SLA go to the
   people who may decide it, through their channels, as well as to the project's `notify` target.

## Consequences

- An approver hears of a decision within their digest period, in the tool they use, and decides in one click
  plus a sign-in.
- The e-mail digest needs an organisation's SMTP connector; the chat card needs a plugin that implements
  `notifier`. Both are optional, and the console still shows everything.
- A new profile (`notifier`) joins the tracker's: a `contract-change` PR, its schema checked at install as every
  profile is (ADR 0224).

## Alternatives rejected

- **Approve by replying to the mail, or with a button on the card.** A mailbox or a chat client is not a fresh
  authentication: a forwarded mail or an unlocked phone would approve. Every decision stays in the console.
- **A signed link that decides.** A bearer of the link would decide; links leak in forwards and logs.
- **Teams in the core.** A person-addressed card needs a bot registered in the tenant: that is a plugin's,
  behind a profile, so another chat product is another plugin.
- **One mail per pending action.** Sixty mails for one batch teach people to filter them out.
