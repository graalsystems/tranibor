# 0246 — A person is told in person, by a link: one notice outbox per person, channels in their order, no decision in a message

- **Status**: proposed, 2026-11-29 (the product owner's decisions of 2026-11-26, stream S89, story S89-58; amends
  [ADR 0153](0153-a-human-step-may-be-addressed-to-a-person.md)'s "Limits", its second bullet, and
  [ADR 0194](0194-a-person-s-devices-are-told-by-web-push.md) §3 and §4, each quoted under "Amended, and how")
- **Concerns**: a new outbox `personal_notices` and a new table `notice_channels` (a new
  `apps/api/src/tranibor_api/db/models/notices.py`), a new `services/personal_notices.py` (`queue`,
  `deliver_due`, `payload_of`), a new `routers/notices.py` (`/me/notice-channels`,
  `/orgs/{org}/notice-connectors`) and their operations in `packages/contracts/openapi.yaml`; the API's
  `task_loop` (`services/assistant_tasks.py`); the activities `create_human_request` and `notify`
  (`apps/orchestrator/src/tranibor_orchestrator/activities/tracker.py`) and the reminder `_remind`
  (`workflows/interpreter_parts/humans.py`); the reassignment route of ADR 0153 §4 (`routers/workitems.py`) and
  `assignee_of_the_request` (`services/human_assignee.py`); `SlackNotifier`
  (`packages/adapters/src/tranibor_adapters/notify/slack.py`) and `EmailNotifier` (`notify/email.py`); the Web
  Push sender and the `kind` of `web-push-payload.schema.json`
  ([ADR 0194](0194-a-person-s-devices-are-told-by-web-push.md), both planned); the sources that queue a notice:
  the offline runner's notice of S89-55 (`services/outpost_runs.py`), event proposals (S89-67), a rule's
  `notify` (`services/event_rules.py`, S89-66) and, in phase C, the responsibility gestures
  (`services/responsibility.py`: a work item offered to a person, an acceptance that re-addresses a waiting
  step; S89-76 to S89-79, S89-87) and a run waiting for its responsible person's runner (S89-82). Builds on
  [ADR 0102](0102-a-tracker-comment-carries-no-decision.md) §2,
  [ADR 0030](0030-an-mcp-door-for-external-clients.md) §5,
  [ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md) §6,
  [ADR 0161](0161-a-member-links-their-forge-accounts.md),
  [ADR 0170](0170-sign-in-security-moves-into-the-core.md) §1,
  [ADR 0175](0175-an-organisation-may-own-a-host.md),
  [ADR 0193](0193-the-phone-is-a-surface-of-the-platform.md) §4, ADR 0194,
  [ADR 0262](0262-a-person-s-own-machine-runs-that-person-s-runs.md) §6, §8 and §9 and
  [ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md) §2.
  Siblings, proposed beside this one: the proven chat accounts and the events addressed to one person
  ([ADR 0273](0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md), S89-57);
  for phase C, the responsible person ([ADR 0247](0247-a-work-item-has-a-responsible-person.md)) and their runner
  ([ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md))

## Context

A person learns that something waits for them only where the platform says it to everyone, or when they open the
console.

- **A human step addressed to a person is not told to that person.** ADR 0153 lets a workflow address a step to
  one person (`HumanActor.user`) and an administrator reassign a waiting request; its "Limits" say: "nobody is
  notified personally when a step is addressed or reassigned to them." `create_human_request` comments on the
  tracker and posts one message on the project's channel (`notification_target`, `activities/base.py`: the
  project's `notify.emails` for an e-mail notifier, else its Slack channel). The reminder (`_remind`, sent once
  per request when its SLA, 24 hours by default, has passed) goes to the same channel.
- **The project's Slack message carries buttons that never post back.** `create_human_request` passes two
  `MessageAction`s, "Approve" and "Send back" (`tracker.py:330-331`), and `SlackNotifier` renders each as a
  button whose `action_id` is `tranibor:<id>` (`notify/slack.py:76`). No Slack interactivity endpoint was ever
  written: the setup procedure tells the administrator not to enable Interactivity
  (`docs/procedures/connector.notify.slack.md`). The plan's §3.1 (`docs/plan/03-connectors-templates-front.md`)
  announced "Slack Blocks with *Approve / Send back* buttons → `POST /decisions`", and the S3-07 row
  (`docs/plan/status/S3.md`) still claims them delivered. A press does nothing; the open link beside them
  (`tranibor:open`, a URL button) is the only one that works. The Teams notifier already renders the open link
  only (`notify/teams.py`, `Action.OpenUrl`).
- **A notice that failed once killed the act.** Before 2026-09-27 the project's notification was on the critical
  path of `create_human_request`: on a deployment without Slack it rolled back the request and failed the work
  item. Every courtesy since goes through `send_courtesy` (`activities/base.py`), which never raises and says
  whether it went out (`notified` on the event `tranibor.workitem.human_requested`).
- **Phases A to C add things that wait for one person.** A run waits for its work owner's offline runner
  (ADR 0262 §6 and §9; the notice of S89-55). An event addressed to a person becomes a proposal only that
  person's session confirms, or a notice their own rule asks for (ADR 0273 §9 and §11, S89-66 and S89-67). In
  phase C a work item is offered to a person who has not yet accepted it (ADR 0247, proposed).
- **A phone is told by Web Push, of what `/me/pending` lists.** ADR 0194 pushes to a person's devices what
  `pending_for` lists, plus the offline runner's notice, from the installation itself; its §3 already names the
  personal notices of this record as a source of its rows. A person with no subscription, or away from the
  device, is told nothing.

The product owner decided on 2026-11-26: approvals from a chat are a link to the console, and the decision is
taken after a fresh sign-in; a runner offline means the run waits and its person is told, and a project may opt
for a fallback to the platform; phone notifications are Web Push. ADR 0102 §2 and ADR 0030 §5 are kept: a message
is never a decision.

## Decision

1. **One outbox, keyed by person, kind and reference.** A notice is a row of `personal_notices`: the person
   (`user_id`), the organisation, the `kind`, the `reference`, the payload (5), the channel it is on and each
   attempt's outcome. It is unique on (`user_id`, `kind`, `reference`) and inserted with `ON CONFLICT DO
   NOTHING`, so an activity retried after a crash, a route replayed or a second replica queues nothing twice
   (ADR 0008). The table sits under forced row-level security with a restrictive owner-only policy, as
   `connected_accounts` does (migration `20261110_1600_connected_accounts.py`): the person's own sessions and the
   platform scope read it; no administrator and no other member does. A row is deleted 30 days after its last
   outcome. The kinds and their references are a closed list:

   | `kind` | Queued when | `reference` | Addressed to |
   |:--|:--|:--|:--|
   | `human_step` | a human request is created whose assignee names a person (the actor's `user`, ADR 0153 §1; in phase C the responsible template, ADR 0247), or an administrator reassigns a waiting request to a person (ADR 0153 §4), or the responsible person accepts the item while a request addressed by `{{ work_item.responsible }}` waits (ADR 0247 §9) | the request's id | that person |
   | `human_step_reminder` | the request's SLA passes and it still waits for that person (`_remind`, once per request) | the request's id | that person |
   | `event_proposal` | an event addressed to a person becomes a proposal (ADR 0273 §11, S89-67) | the proposal's id | the event's addressee |
   | `event_notice` | a rule's `notify` acts on an event addressed to the person (ADR 0273 §9, S89-66) | the `chat_events` row's id | the event's addressee |
   | `item_offered` | a work item is offered to a person (ADR 0247 §4 and §7: a hand-over or an assignment, a claim or a `me` from a token, a member's e-mail at birth, a forge assignee, a trigger's pointer, a fan-out child); an item of a personal space born without its owner's own session carries no offer, so nothing is queued | the responsibility history row's id | the person offered it |
   | `artifact_shared` | a person shares an artifact with a person (ADR 0295 §11, S95-06); a group, a project or the organisation is not told member by member | the artifact's id: shared again with the same person, told once | the person the grant names; moot when the person would not be handed the artifact at that moment (the share undone, the artifact unpublished or erased, sharing turned off, its owner or the person gone), and queued again if it is shared with them again after that. Its line is one fixed sentence: no title, no owner, no content. It is not a kind of ADR 0194's payload until that sender is built |
   | `runner_waiting` | a run waits, under `required`, for a personal outpost none of whose instances is present (ADR 0262 §6 and §9; S89-55, and S89-82 in phase C) | the outpost's id and the hour (UTC) | the outpost's owner, the run's work owner |

   A notice names one person, resolved to a member of the organisation; an address that names no member queues nothing
   and is journaled `notice.no_addressee`. A step addressed to a group only is not a personal notice: the project's
   channels carry it, and ADR 0194's read tells the members' devices. Another source adds its kind by amending this
   list and the payload's contract, with the test that holds its line. Held by
   `apps/orchestrator/tests/test_human_request_notices.py::test_the_addressed_person_is_told_in_person` (and nobody
   else is: not the group, not the initiator, not an administrator) and `apps/api/tests/test_personal_notices.py`
   (`::test_a_retried_act_queues_one_notice`, `::test_rls_hides_a_notice_from_another_user`), S89-68; the rule's
   notice by `apps/api/tests/test_event_rules.py::test_a_notify_rule_queues_one_event_notice` (S89-66); the step an
   acceptance re-addresses by
   `apps/api/tests/test_human_actor_responsible.py::test_an_acceptance_tells_the_new_holder_of_a_waiting_step`
   (S89-79).
2. **A notice is queued with the act, and never fails it.** The row is written in the act's own transaction, so a
   crash leaves both or neither: by `create_human_request` beside the request, by the reassignment route beside the
   audit row, by the proposal's writer and the rule's `notify` (`services/event_proposals.py`,
   `services/event_rules.py`), by the responsibility gestures beside their history row (`services/responsibility.py`:
   an offer, and an acceptance that re-addresses a waiting step, ADR 0247 §9), by the offer of a run. The insert runs
   in a savepoint: its own failure is logged `notice.queue_failed` and the act commits. The reminder reaches the
   outbox from the `notify` activity; handing that activity the request's id is a change under `workflows/`, which
   S89-68 makes with a replayed history (`tests/replay/`). Nothing is sent from the act: delivery is the API's (3),
   after the commit, and no channel's answer, slowness or absence reaches the activity, the route or the run. The
   project's message keeps going through `send_courtesy` as today. Held by
   `apps/orchestrator/tests/test_human_request_notices.py::test_a_failing_outbox_still_creates_the_request` and
   `::test_no_channel_is_called_inside_the_activity`.
3. **Delivered by the API's loop, on the first channel of the person's order that takes it.** `deliver_due` runs in
   each pass of `task_loop` (`services/assistant_tasks.py`, every 60 seconds), as `deliver_pending` does. It claims
   due rows with `FOR UPDATE SKIP LOCKED`, so two replicas never take one row, and first reads whether the thing still
   waits for the person, by the rule of the route that decides it (`own_requests` for a step, the proposal's and the
   offer's states, the offer of a run still unclaimed; an event notice tells of something that happened and is never
   moot): a row whose thing has left is closed `moot` and sent nowhere. Then it tries the person's channels in order
   (4). Each channel answers `sent`, `not_reachable` (nothing to send to: no proven account, no connector, no live
   subscription; the next channel is tried at once) or a failure, retried with a growing delay up to five attempts,
   then the next channel. A row that no channel took is closed `undelivered`, counted, and shown to the person; it is
   never silent. More than three notices due for one person in one pass on one channel become one message of kind
   `several` that names the count and links to the console's inbox. Held by `apps/api/tests/test_personal_notices.py`
   (`::test_the_next_channel_takes_a_notice_the_first_cannot`, `::test_a_decided_step_is_moot`,
   `::test_two_loops_send_once`, `::test_undelivered_is_recorded`).
4. **The channels, in the person's order, to destinations nobody types.** `GET` and `PUT /me/notice-channels`
   read and write the person's order, a list of distinct channels; an empty list tells the person nothing
   outside the console. The routes take the person's own session only, as ADR 0194 §1's do (an API token, a
   machine account or a run token gets 403), and a change is audited (`notice.channels`). With no order written,
   the order is `web_push`, `teams`, `slack`, `email`: the channel whose copy no third party keeps readable first. A
   channel's destination is the person's own, proven or given by the platform, never an address anyone types:
   - `slack`: a direct message from the organisation's Slack app (its `chat` connector of type `slack`,
     ADR 0273) to the Slack user id of the person's linked account of provider `slack`, `verified` (ADR 0161 §1
     as ADR 0273 extends it), whose team is the connector's. A declared account, an account of another team or a
     connector without a bot token is `not_reachable`. Never through a project's `notify` connector, whose
     webhook posts to one channel.
   - `email`: the person's own address as the platform knows it (`users.email`), through the `notify`
     connector of type `email` that the organisation names for notices. Without one, `not_reachable`.
   - `web_push`: ADR 0194's sender (once S89-45 delivers it), to the person's live subscriptions whose `kinds`
     take the notice's kind. Its rows are ADR 0194's `push_deliveries`, unique on (subscription, kind,
     reference), and both sides key a thing by the same reference (the request's id for a step, the proposal's
     id for a proposal, ADR 0273 §11, the responsibility history row's id for an offer, ADR 0247 §11), so a
     thing the read of `/me/pending` already pushed is not pushed again; the channel counts as taken once one
     subscription accepted the push. No subscription for the kind is `not_reachable`.
   - `teams`: a 1:1 message from the organisation's Teams bot to the person's proven Microsoft account, once the
     bot is installed for them, which needs a Teams administrator (first deferred; see "Amendment, 2026-12-13").

   `GET` and `PUT /orgs/{org}/notice-connectors` (the organisation's `org_admin`, audited `org.notice_connectors`)
   name which of the organisation's connectors carry notices, `slack` and `email`, each one or none: the
   organisation decides which third parties may hold its members' notices, each person their order among them.
   Held by `apps/api/tests/test_personal_notices.py` (`::test_a_token_cannot_change_my_channels`,
   `::test_an_unverified_slack_account_is_not_reachable`,
   `::test_a_slack_account_of_another_team_is_not_reachable`, `::test_email_goes_to_my_own_address_only`).
5. **The payload: a kind, a title, one line, a deep link; never content the person needs rights to read.** One
   function, `personal_notices.payload_of`, builds it for every channel, under ADR 0193 §4's rule ("a kind, a
   title, one line and references, never content the person would need the platform's rights to read") and as
   ADR 0194 §4's `payload_of` does:
   - the title comes from a closed table per kind;
   - the line names where the thing waits, by references only: the project's slug and the work item's key for a step,
     its reminder and an offered item; the source (`slack`, `teams`, `notion`) and the target project for a proposal;
     the source and where the event happened, by the channel's or the page's id, never its name, for an event notice;
     the runner's name, a count and the shortest time left before a queue timeout for waiting runs. It never holds a
     step's question or summary, a work item's title, an event's text or author, a run's output or a cost. A marked
     work item (ADR 0114 §6) gets `WITHHELD` (`tranibor_core.restricted`) as its line;
   - the link is absolute, on the organisation's console address (`org_base_url`, ADR 0175, as `/me/pending` builds
     `decision.url`): the item's decision for a step and its reminder, the pending list for a proposal, the person's
     event journal (their `chat_events` rows, ADR 0273 §7) for an event notice, the work item for an offer, My runner
     for waiting runs. In a personal installation with a relay, the console address is the relay hostname (ADR 0244),
     where a phone signs in with a passkey (ADR 0242 §4).

   A Slack message is a header (the title), a section (the line) and one button, the link (`tranibor:open`); an
   e-mail is the title as its subject and the line and the link as its body. The kinds join the `kind` of
   `web-push-payload.schema.json`, a contract change as ADR 0194 §3 asks of a new kind (amended below). Held by
   `apps/api/tests/test_personal_notices.py::test_a_canary_in_the_question_reaches_no_channel` (a canary written
   in a step's question, a work item's title and an event's text, absent from every recorded Slack, e-mail and
   push payload) and `::test_a_marked_item_is_withheld_on_every_channel`.
6. **A message carries a link, never a decision.** The decision is taken in the console, the terminal or the
   phone, in the person's session (`require_person_session`, `decision_session.py`), with the fresh
   authentication ADR 0170 §1 asks for where the organisation sets `approval_freshness_s`, and for every decision
   of a personal installation's sole member (ADR 0242 §3). So:
   - **The Approve and Send back buttons go.** `create_human_request` passes no `MessageAction`, and no Slack
     message, personal or the project's, carries a button other than the open link (S89-69). Nothing replaces
     them with an interactivity endpoint (see the alternatives).
   - **A notice gives no gesture.** It cannot approve, answer, confirm a proposal, accept an offered item or
     release a run; following its link opens the console, which asks what any decision asks.

   Held by `packages/adapters/tests/test_slack_notifier.py::test_a_notice_has_no_button_that_needs_interactivity`
   (S89-69; today the two buttons are rendered).
7. **A run waiting for an offline runner tells its work owner, and nobody else.** The `runner_waiting` notice goes to
   the owner of the personal outpost the run was offered to, who is the run's work owner (ADR 0262 §8): never the
   initiator, never another member, never an administrator; the run's page already says `waiting for <owner>'s runner`
   to whoever may read it (ADR 0262 §6). It is one notice per runner per hour (the hour is in its reference) and it
   names no run's content. It is queued for a run that waits, under `required`; under `preferred` the run goes to the
   platform after `prefer_wait_minutes` at most (ADR 0262 §9), which is the fallback a project may choose, and nothing
   waits to be told. Outside a personal space such a wait exists only once ADR 0248 (proposed) places runs at a
   responsible person's runner; a subscription there needs an organisation switch that ships off (ADR 0248 §6) and a
   legal reading that is owed (ADR 0248 §7), and a subscription serves only its work owner, never the initiator and
   never another member's runner (ADR 0264 §2). This record opens no path around either. Held by
   `apps/api/tests/test_offline_runner_notice.py` (S89-55) and, through the outbox,
   `apps/api/tests/test_personal_notices.py::test_runner_waiting_is_told_to_the_work_owner_only`.

## What is refused, and what is only recorded

| Case | Answer | Where |
|:--|:--|:--|
| A decision from a message: an Approve, Send back or confirm button | none rendered; no interactivity endpoint exists | `SlackNotifier`, `create_human_request` |
| A notice to anyone but its addressee (the group, the initiator, an administrator, another member) | never queued | `personal_notices.queue` |
| A second notice for the same person, kind and reference | not queued (`ON CONFLICT DO NOTHING`) | `personal_notices` |
| A destination nobody proved: a declared or unverified chat account, another team's account, an address typed by anyone | `not_reachable`; no route takes an address | `deliver_due`, `/me/notice-channels` |
| A channel order written by an API token, a machine account or a run token | 403 | `routers/notices.py` |
| An item's content in a notice | no path: `payload_of` reads references only; `WITHHELD` for a marked work item | `services/personal_notices.py` |
| A notice whose thing no longer waits for the person | closed `moot`, not sent | `deliver_due` |
| A channel's failure reaching the act | no path: queued in a savepoint, delivered after the commit | `create_human_request`, `deliver_due` |
| Each channel's attempt and outcome | recorded on the row; `undelivered` counted and shown to the person | `personal_notices` |
| A change of a person's order or of the organisation's notice connectors | recorded: the audit log | `routers/notices.py` |

Recorded, and not prevented:

- **A third party keeps a copy.** A Slack direct message and an e-mail are stored by Slack and by the mail
  servers, readable by a workspace's or a domain's administrators and exportable. They hold references only, but
  they say that a person has something waiting in a project at a time. The organisation chooses which connectors
  may carry notices (4); the person chooses their order, or none.
- **Delivery is at least once on a crash.** A crash between a channel's acceptance and the row's update sends that
  notice again at the next pass; neither Slack's `chat.postMessage` nor SMTP takes an idempotency key.
- **A message sent stays sent.** A notice delivered before its step was decided, its item handed on or its person
  removed from the project stays in Slack and in the mailbox; nothing withdraws it (ADR 0194 says the same of a
  notification shown).
- **A reassignment back to someone already told does not tell them again**: the key is the request's.
- **Web Push is also ADR 0194's read.** A person who puts Slack first and keeps a subscription whose `kinds` take
  `human_step` is told on both; the device's kinds are where they turn it off.
- **A fresh sign-in is the organisation's setting.** Where `approval_freshness_s` is absent, ADR 0170 §1 asks
  for none outside the personal posture; a notice changes nothing there.
- **Personal data.** Slack user ids, a mapping of members to them and the time of each notice join the processing
  an organisation describes in its DPIA, with ADR 0273's chat accounts.

## Amended, and how

- **[ADR 0153](0153-a-human-step-may-be-addressed-to-a-person.md), "Limits", the second bullet**: "Notifications
  still go to the project's channels; nobody is notified personally when a step is addressed or reassigned to
  them." The project's channels still get their message, now with the open link as its only button (6). The
  person a step is addressed or reassigned to is also told in person, on the first channel of their order, with a
  reminder of their own once the request's SLA has passed (1 to 5).
- **[ADR 0194](0194-a-person-s-devices-are-told-by-web-push.md) §3**: "Two other sources write rows: runs
  that wait for the person's offline runner, one message per runner per hour (S89-55, a new
  `services/outpost_runs.py`, kind `runner_waiting`), and in phase B the personal notices of ADR 0246 (planned),
  whose Web Push channel is this sender." and "Event proposals (S89-67) are listed by `/me/pending` and come
  through the read with no source of their own." Once S89-68 lands, this record's outbox is the one source
  beside the read: S89-55 queues `runner_waiting` there and no longer writes push rows itself, and an event
  proposal, an event notice and an offered item are queued there too, beside the read that lists the proposal
  and the offer. Both write `push_deliveries` under (subscription, kind, reference) and key one thing by one
  reference (4), so a device is told of it once.
- **ADR 0194 §4**: "`kind` is one of `human_step`, `governed_action`, `conversation_action` and `launch` (the
  values of `PendingKind`), `several`, `runner_waiting` and `test`." It gains `event_proposal` (ADR 0273) and
  `item_offered` (ADR 0247), new values of `PendingKind`, and `human_step_reminder` and `event_notice` (1), each
  with its title in `TITLES` and its line by references only (5).

## Unchanged, on purpose

- **[ADR 0102](0102-a-tracker-comment-carries-no-decision.md) §2** ("**Decisions never come from comments.** Step-up,
  group verdicts and gesture controls live in the console, after a fresh sign-in."): a chat message is held to the
  same rule (6).
- **[ADR 0030](0030-an-mcp-door-for-external-clients.md) §5** ("**No decision through MCP, ever.**"): a notice is no
  door either.
- **ADR 0153 §4**: reassigning one request stays an organisation administrator's gesture; this record tells the
  new assignee, it gives nobody else the gesture.
- **[ADR 0193](0193-the-phone-is-a-surface-of-the-platform.md) §4 and §5**: the payload's rule, applied to every
  channel; approving from the phone obeys ADR 0170.
- **ADR 0194**, beside §3 and §4 as amended: its read of `/me/pending`, its sender, its payload rule and its
  service worker without `actions`.
- **[ADR 0170](0170-sign-in-security-moves-into-the-core.md) §1**: an organisation's `approval_freshness_s`
  decides when an approval asks a fresh authentication ("absent = no requirement"), and "Answering a question
  is not approving"; a notice adds no requirement and removes none (6).
- **[ADR 0114](0114-what-a-run-writes-after-reading-a-restricted-base-stays-restricted.md) §6**: "Slack and e-mail
  notifications the same": a marked work item is `WITHHELD` on every channel.

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| Wire the buttons: a Slack interactivity endpoint that decides for the member whose proven Slack id pressed | one tap from the chat | the vendor's signed user id is not a Tranibor session and carries no fresh sign-in; it would amend ADR 0102 §2, ADR 0030 §5, ADR 0170 §1 and ADR 0193 §5 | **Refused**: the buttons go, the link stays |
| Send from the act, as `send_courtesy` does for the project's channel | one channel, no table | a slow channel holds the activity; a retried activity sends twice; nothing records whether the person was told | **Refused**: an outbox written with the act |
| Every channel at once | the person must not miss it | one step told three times, and three third parties hold a copy | **Refused**: the person's order, the next channel only when one cannot take it |
| A periodic read, as ADR 0194's `web_push_loop` reads `pending_for` | no hook in the writers | a waiting runner and an event notice are in no list, a reminder is an event and not a state, and each channel would repeat the read of what `/me/pending` does list (a step, a proposal, an offered item, ADR 0247 §11) | **Refused** for notices; ADR 0194's read kept for devices |
| The step's question or the work item's title in the message | more useful at a glance | content leaves the platform's rights for a third party's store and outlives the person's access | **Refused** (ADR 0193 §4, ADR 0114 §6) |
| An address the person types: any e-mail, any Slack channel | a shared mailbox, a team channel | a stolen session or a typo sends a member's notices to someone else, unproven | **Refused**: the proven Slack id and the platform's own address only |
| A direct message through a project's `notify` connector | no new connector | an incoming webhook posts to one channel, not to a person, and a project's connector is not the organisation's to address members | **Refused**: the organisation's `chat` Slack connector |
| Teams 1:1 now | an organisation on Teams alone | the bot must be installed for each person by a Teams administrator | Deferred on 2026-11-29; **accepted** on 2026-12-13 (amendment) |
| An act that fails when nobody could be told | the person is known to be told | the human gate found unreachable on 2026-09-27 on every installation without a notifier | **Refused**: `undelivered`, recorded and shown |

## Consequences

- Two tables under row-level security (`personal_notices`, `notice_channels`) and the organisation's choice of
  notice connectors; four operations (`/me/notice-channels`, `/orgs/{org}/notice-connectors`), a contract change
  under ADR 0001, each with a client in `apps/web/src/lib/api.ts` (`tests/web/test_api_routes_have_a_client.py`)
  and a page in S89-71. The migrations are security paths owed a human review.
- One more pass in `task_loop`: on a personal installation, nothing; an organisation with many addressed steps
  reads its due rows by index.
- The project's Slack message loses two buttons nobody could use. S89-69 corrects the S3-07 row to what is
  proven; the row of the plan's §3.1 that announced them is stale the same way.
- ADR 0194's read stays; the outbox is the way its own Consequences name to retire it if it ever weighs.
- Stories: S89-58 writes this record; S89-69 removes the buttons; S89-68 builds the outbox, the channels and the
  step's and reminder's notices; S89-55 tells the work owner of runs waiting, through the outbox once S89-68 lands;
  S89-67 queues proposals; S89-66 queues event notices; S89-76 to S89-79, S89-82 and S89-87 queue offers, re-addressed
  steps and the waits of phase C; S89-71 gives the page. Teams 1:1 has no story in this plan. The record proves
  nothing; each guarantee above names the test that will hold it.

## Amendment, 2026-12-13: the organisation offers the channels, and Teams is one

The page of §4 listed Web Push, Slack and e-mail to everyone, and nothing wrote `notice_connectors`: an
organisation without Slack read "Slack" first, and no Slack message or e-mail could leave at all. So:

1. **`GET` and `PUT /orgs/{org}/notice-connectors` are served**, for who may administer the organisation's
   connectors (`tools:grant`), with a page, **Administration**, **Notifications**. Each of `teams`, `slack` and
   `email` is carried by one connector of the organisation, which holds the settings (the SMTP server and port, the
   bot's ids) and the sealed secret; no second store of settings exists. A connector that does not exist, is of
   another type or has no secret to send with is 422; one deleted later reads `missing`.
2. **A member is offered what the organisation offers, and nothing else.** `GET /me/notice-channels` lists
   `offered` with what each channel still needs from the person (`link_account`, `no_device`); `PUT` is 422 for the
   rest. A stored order survives an offer withdrawn and is read without it. Web Push is the installation's and is
   offered where it holds a VAPID key.
3. **`teams` is a channel**, through a new connector type `chat/teams` (`notify/teams_bot.py`): the bot's application
   signs in to its own directory, opens the 1:1 conversation with the Entra object id of the person's verified
   `entra` account of that directory, and posts one card with the link. The connector only sends: the chat door of
   ADR 0273 does not receive through it. Teams' 403, a person the bot is not installed for, is `not_reachable`: the
   next channel takes the notice at once. The default order is `web_push`, `teams`, `slack`, `email`.
4. **`POST /orgs/{org}/notice-connectors/{channel}/test`** sends one notice to the administrator who asks, from
   their own session, and to nobody else: no route takes a destination, here either.

Amended the same day by
[ADR 0294](0294-notices-go-through-open-providers-and-each-project-routes-its-own.md) §1 and §2: `teams`, `slack` and
`email` are no longer words of the core. A channel is the name of a connector, the organisation's order is the default
one, and the test takes a connector.

Held by `apps/api/tests/test_notice_connectors.py`, `packages/adapters/tests/test_teams_bot.py` and
`apps/web/tests/admin-notice-connectors.test.tsx`. Web Push stays `not_reachable` in the outbox (its own read pushes
to the devices), so a person with a device is still also told on their next channel.

## Amendment, 2026-12-24: the members of a step's group are told in person

The first decision told the named person alone and left a group's step to the project's channels and to the
members' devices. Where neither is set up, nobody heard of the step. So:

1. **A request its group may answer tells each member who may decide it**: a step addressed to a group alone at
   once, a step naming a person and a group to the group once the request's SLA has passed (by the reminder), and
   a request reassigned to a group. A member is a candidate when the group is theirs and their role carries
   `item:decide` on the project; the named person is not told twice.
2. **One notice per person and request**, of kind `human_step` (no group reminder); more than three due for one
   person in one pass are one message, as for any notice (§1). The person's own order of channels applies, and an
   empty order tells them nothing.
3. **Judged again at delivery**, by the reading `GET /me/pending` lists: a request decided or moved since, or one
   the person may not read (a restricted base, ADR 0114), is closed `moot`. A message already sent is not recalled.
4. **A limit**: a group with more than `TRANIBOR_NOTICE_GROUP_LIMIT` deciding members (50) is not told one by one
   (`notice.group_too_large`); 0 tells no group member.

Held by `apps/api/tests/test_group_notices.py`.

## Amendment, 2027-01-01: a step's notice says what is asked, and of which work item

The product owner, who receives some twenty of them a day in Teams, found them too short: "A step is waiting
for you", a key and a link. Nothing told an approval from a question, and each had to be opened to know whether
it mattered. A project's notice already carried the work item's title (ADR 0294 §8), which its members' did
not. So, for a step and its reminder, §5 now reads:

1. **The title says what is asked**, from a closed table by the request's kind (`services/notice_steps.py`),
   completed by the workflow's own words only: a task's title, the name of the state an approval leads to.
2. **Under it, the work item's title**, on one line, cut at 120 characters, with no address, mention or link; then
   its reference and the time the answer is expected (UTC).
3. **What an agent or a run wrote stays behind the link**: a question, its options, a failure's text, the
   reason of a request. Such a text may quote what the work read, or a provider's error.
4. **A marked work item says nothing more than before** (`WITHHELD`), read again at delivery, when the title and
   the facts go too. A confidential project's notice keeps the reference and leaves the title out (ADR 0372).
5. **More than three at once** stay one message, which now names up to eight of them by reference and title.

The alternative refused above, "the work item's title in the message", is accepted for its title only. Its cost is
the one named there: Slack, Teams and the mail servers keep a title that may outlive the reader's access. An
organisation that refuses it marks the base or makes the project confidential. Web Push is unchanged.

### The agent's question, the same day

The product owner then accepted the question's own text, which point 3 kept back. Under the work item's title
the notice now says **what the agent asks**: one line, cut at 300 characters, with no address, mention or link,
its visible secrets masked (`tranibor_core.redaction`). Its options and its reason stay behind the link, and so
does what the platform asks when a step fails or is refused, which is an approval: such a text may hold a
provider's error. A marked work item and a confidential project say nothing of it. The cost: a question may
quote what the work read, and Teams, Slack, the mail servers and a webhook's receiver keep it.

Held by `apps/api/tests/test_notice_steps.py` and
`test_personal_notices.py::test_a_item_marked_after_queueing_is_withheld_at_delivery`.

## Not proved

No personal notice has been sent. Untried: whether `chat.postMessage` to a user id is enough for a direct message
or `conversations.open` (`im:write`) is needed, which S89-68 settles and the procedure of S89-72 records; Slack's
rate limits on direct messages at an organisation's scale; whether an e-mail with only a key and a link reaches
an inbox rather than a spam folder; the Web Push channel waits for ADR 0194's sender (S89-45).
