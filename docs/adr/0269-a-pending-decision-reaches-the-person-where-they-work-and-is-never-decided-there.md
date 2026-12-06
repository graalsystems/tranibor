# 0269 — A pending decision reaches the person where they work, and is never decided there

- **Status**: proposed, 2026-12-05, by the plan [PLAN-2026-12-05-desk-work](../plan/PLAN-2026-12-05-desk-work.md)
  (decision D2, story S92-02); to be read by the product owner before any code
- **Concerns**: a new service of pending-decision notices (`services/`), the organisation's notification settings,
  a person's preferences, the `Notifier` seam (`packages/adapters/src/tranibor_adapters/base.py`) and its e-mail,
  Slack and Teams adapters, a new seam for a card in a team's chat that a plugin implements
  (`plugin-server.schema.json`, through a `contract-change` PR), the console's decision page and its deep link;
  builds on [ADR 0035](0035-governed-actions-in-the-core.md) (a decision needs a fresh authentication),
  [ADR 0196](0196-an-actions-approvers-come-from-its-work-item.md) (who may decide),
  [ADR 0030](0030-an-mcp-door-for-external-clients.md) (no decision through MCP) and
  [ADR 0268](0268-a-person-decides-a-batch-of-proposed-actions-in-one-gesture.md) (a batch)

## Context

A pending decision is shown in the console: the "waiting for your OK" banner, the inbox, the actions list. The
people who decide a team's work rarely keep the console open; they work in a mailbox and a chat. A decision that
nobody sees waits until somebody opens the console for another reason, and a team that depends on the platform's
governance but not on its screens will go back to its habits (ADR 0267 already notes that its request has no
notification outside the inbox).

The platform has a `notify` capability: `Notifier` adapters for e-mail, Slack and Teams send a message to a
**channel** named by configuration. That is a broadcast to a fixed place. What is missing is a notice addressed to
**a person who may decide**, computed from who may decide (ADR 0196), carrying a way to the decision.

The risk to avoid is the one this feature invites: a button in a chat card or a reply to a mail that approves. A
decision is taken by a person on a fresh authentication (ADR 0035 §6, ADR 0030 §5); a message, a bot or a mail
client is none of these.

## Decision

1. **Two notices, both addressed to a person who may decide.**
   - **A digest**, by e-mail: for each person with at least one pending decision they may take, one message at the
     organisation's chosen times (default weekday mornings in the organisation's time zone), listing the decisions
     with their project, title, count of rows and age. Nothing is sent when nothing is pending. A decision is listed
     again at most once a day until decided.
   - **A card**, through a team's chat, sent when a decision becomes pending, to the persons who may decide it
     (an organisation setting, off by default), through a seam described in 3.
   Who may decide is the answer of the approval's own rule (ADR 0196: group, rank, exclusions, not the proposer).
   A person is never told of a decision they could not take.
2. **The notice carries little and a link.** Its content is: the project, a title of at most 120 characters, the
   number of rows if it is a batch (ADR 0268), who or what proposed it, its age, and a link. No arguments, amounts
   or names of third parties beyond the title. The title may come from an agent: it is rendered as plain text,
   escaped, cut, and contains no link but the platform's own. A deployment may switch the digest's detail up or
   down; it cannot ship arguments by default.
3. **A seam for the card.** A connector declared with the capability `decision_cards` receives
   `announce({id, project, title, rows, proposed_by, age, url, recipients})` and `retract({id, outcome})` (when
   the decision is taken, the card may be rewritten as taken). The platform resolves each recipient's address from
   the identity provider's claim; the plugin stores none and reads nothing it was not given. A plugin whose bot
   posts the card **may place only links** in it: a button opens the URL.
4. **The link is an address, not a credential.** It is the console's decision page for the action or the batch.
   It carries no token and no right; a person who is not signed in signs in; a person who may not decide it sees
   that it is not theirs. The re-authentication of ADR 0035 §6 and ADR 0268 §4 applies unchanged on that page.
5. **No decision by message, ever.** The platform does not read replies to its mails, does not accept a decision
   from a chat bot, and refuses a decision whose caller is not a person's session (the rule that already refuses a
   token or an MCP client). The card's plugin cannot call the decision route: it holds no person session. A test
   proves that a decision attempted with the credential a plugin holds is refused.
6. **Preferences.** A person may switch their digest off and choose its hour, within what the organisation forces
   (an organisation may require the digest for the roles that decide). An address is never edited by the person
   in the console: it is the identity provider's.
7. **Delivery is best effort and never blocks the action.** A notice that fails is retried up to three times, is
   shown in the console on the action ("not delivered to …") and is audited without its content
   (`decision.notified`, `decision.notice_failed`). A pending action is pending whether anyone was told.
8. **Language.** Notices are written in the recipient's console language.

## What this does not cover

- **Escalation** to another group after an age. A reminder is a digest line; a rule that moves a decision to
  someone else is not decided.
- **Notifying the proposer or the agent** that a decision was taken: ADR 0251's channel, not this.
- **Inbound mail as a source of work** (a shared mailbox that becomes requests) is a plugin's, not this ADR's.

## Consequences

- The people who decide see what waits without opening the console, and open it, authenticated, to decide.
- The core gains notice computation (who may decide) and a digest schedule; a plugin gains a seam and no right.
- An attacker who can read a person's mailbox learns that a decision exists and its title, not its arguments, and
  cannot decide: the link needs the person's sign-in and fresh authentication.
- Tests required: the digest lists only what the recipient may decide, a reply decides nothing, a plugin
  credential cannot decide, a failed delivery leaves the action pending.

## Alternatives rejected

- **Approve by replying "yes" to the mail, or a button in the card that decides.** It trades the fresh
  authentication for the control of a mailbox or a chat session; the feature's whole value is that the person
  was there.
- **Broadcast to the channel only.** A channel is read by everyone and so by no one; the notice must name who
  may decide.
- **A one-time link that decides.** A bearer credential in a mail: forwarded, previewed by a scanner, replayed.
