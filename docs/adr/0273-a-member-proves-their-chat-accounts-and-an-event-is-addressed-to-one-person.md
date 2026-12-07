# 0273 — A member proves their chat accounts, and an event is addressed to one person, who decides what it does

- **Status**: proposed, 2026-11-29 (the product owner's decisions of 2026-11-26, stream S89, phase B; amends
  [ADR 0161](0161-a-member-links-their-forge-accounts.md) §1, §3, §5 and §6,
  [ADR 0102](0102-a-tracker-comment-carries-no-decision.md) §1 and §3,
  [ADR 0137](0137-a-standing-read-only-delegation.md) §1 and §2,
  [ADR 0097](0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md) §1,
  [ADR 0077](0077-delegated-identity-between-steps.md) §2 and
  [ADR 0244](0244-a-hosted-relay-reaches-a-personal-installation-by-tls-passthrough.md) §9; each clause is quoted
  under "Amended, and how")
- **Concerns**: `linked_accounts` (`apps/api/src/tranibor_api/db/models/identity.py`, `services/linked_accounts.py`,
  `routers/linked_accounts.py`) and a new `packages/adapters/src/tranibor_adapters/chat_accounts.py` beside
  `forge_accounts.py`; two new organisation connector kinds, `chat_account` and `chat`; a new package of verifiers
  `packages/adapters/src/tranibor_adapters/chat/` (`slack.py`, `slack_socket.py`, `teams.py`, `notion.py`); a new
  contract `packages/contracts/schemas/chat-event.schema.json` (ChatEvent v1) and the operations of
  `packages/contracts/openapi.yaml` named below; the door `POST /webhooks/chat/{org}/{connector}` (a new
  `routers/chat_events.py`) and its intake (a new `services/chat_intake.py`); three new tables, `chat_events`,
  `event_rules` and `event_proposals`; new `services/event_rules.py` and `services/event_proposals.py`;
  `services/my_pending.py` and `schemas/pending.py` (`PendingKind`); the initiator (`services/initiator.py`
  `KINDS`), `services/assistant_tasks.py` (`_run_one`, `_poll`), `services/task_events.py` (`route_event`) and
  `knowledge/on_behalf.py` (`PERSON_KINDS`, `person_of`); `apps/web/src/lib/who-writes.ts`; the Slack notifier
  (`packages/adapters/src/tranibor_adapters/notify/slack.py`). Builds on
  [ADR 0010](0010-gates-are-mechanisms.md),
  [ADR 0101](0101-governance-the-platform-does-not-enforce-is-refused.md),
  [ADR 0107](0107-an-agent-acts-under-an-identity.md) §3,
  [ADR 0134](0134-every-person-has-a-personal-space-conversations-are-durable.md),
  [ADR 0158](0158-an-assistant-may-propose-to-start-a-project-s-workflow.md) §5 and
  [ADR 0168](0168-the-surfaces-frozen-for-1-0.md) §2. Siblings: the personal runner
  ([ADR 0262](0262-a-person-s-own-machine-runs-that-person-s-runs.md)), the subscription
  ([ADR 0264](0264-a-person-s-own-subscription-is-used-only-by-the-vendor-cli-on-that-person-s-runner.md)), the
  personal installation ([ADR 0242](0242-a-personal-installation-is-one-person-s-production.md)), the relay
  ([ADR 0244](0244-a-hosted-relay-reaches-a-personal-installation-by-tls-passthrough.md)), Web Push
  ([ADR 0194](0194-a-person-s-devices-are-told-by-web-push.md)); proposed beside this one, personal notices by a
  link ([ADR 0246](0246-a-person-is-told-in-person-by-a-link.md), S89-58, phase B), the responsible person
  ([ADR 0247](0247-a-work-item-has-a-responsible-person.md), phase C) and their step at their runner
  ([ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md), phase C)

## Context

The product owner's second situation (decisions of 2026-11-26): events from Slack, Microsoft Teams or Notion concern
a person and call for an action, a workflow or something else. Two questions follow, and this record answers each
apart: who an event is for, and what it may do once it reaches that person.

What exists:

- **Linked accounts are forge accounts** (ADR 0161): `github`, `gitlab` and `forgejo`, proved by signing in to the
  forge (authorization code with PKCE, a signed `state`, the token dropped after one read), or declared by an
  administrator and shown as not verified. Only `external_id` is matched.
- **A tracker login is not a principal** (ADR 0102 §1). Three commands (`pause`, `resume`, `stop`) run with a
  member's rights for a GitHub account an administrator linked (§3); every other command is answered with a
  console link.
- **The person-scoped event door matches an e-mail.** `services/task_events.py` (S63-21) routes an event a system
  signs with the task door's key to the subscriber whose address sits at a JSON pointer of the payload. A chat
  sender asserts nothing verifiable about an address, and a display name or a UPN is not a stable id.
- **Background work is stamped as the person.** `services/assistant_tasks.py:313` writes
  `initiated_by=initiator("person", user.email)` for every task run, scheduled, polled or event-driven, and
  `apps/api/tests/test_assistant_tasks.py:89` asserts it. No person signed in started that work, which ADR 0107 §3
  requires for acting on their behalf, yet `knowledge/on_behalf.py` (`PERSON_KINDS`) serves such a run the
  restricted bases its person reads.
- **No chat intake in the core.** Teams is read only by the agents repository's `microsoft-365-desk` plugin, a
  plugin server; plugin servers run on Kubernetes or nowhere (`services/plugin_servers.py`, `runtime`), so a
  personal installation or a Docker install would receive nothing.
- **Slack notices carry buttons nothing receives**: approve and reject, `action_id` `tranibor:<id>` in
  `notify/slack.py`, with no route that takes their interaction.
- **A personal installation has no public address.** The relay passes TLS through and the installation checks a
  vendor's signature itself (ADR 0244 §10); webhook paths are public on the relay listener (ADR 0242 §6). Slack's
  Socket Mode needs no public address at all.

The decisions of 2026-11-26 that bound this record: a decision is taken only in a signed-in person session, and a chat
carries a link to it, never the decision (ADR 0102 §2 and ADR 0030 §5 kept); a fresh authentication is required where
the organisation sets `approval_freshness_s` (ADR 0170 §1), and for every decision of a personal installation's sole
member (ADR 0242 §3); a subscription serves only its work owner, never the initiator and never another member's runner
(ADR 0264 §2); a run whose runner is offline waits and its person is told, and only a project may opt for a fallback
to the platform (ADR 0262 §9, ADR 0248); the switch that lets a subscription serve a shared project ships off, and a
legal reading is owed before it is offered (ADR 0248).

## Decision

1. **A chat account is a linked account, proven by the vendor's own sign-in.** `linked_accounts` gains three
   providers. The instance holds the tenant, so the two unique constraints of ADR 0161 §1 stay as they are:
   - `slack`: Sign in with Slack (OpenID Connect), scopes `openid` and `profile`; instance
     `https://slack.com/<team_id>`; `external_id` the Slack user id, read with the team id from the id token's
     `https://slack.com/user_id` and `https://slack.com/team_id` claims or from `openid.connect.userInfo`;
   - `microsoft`: Entra ID OpenID Connect, authorization code with PKCE `S256` and a nonce, scopes `openid` and
     `profile`; instance `https://login.microsoftonline.com/<tid>`; `external_id` the `oid`, read with the `tid`
     from the id token the token endpoint returns over TLS, its issuer, audience and nonce checked;
   - `notion`: Notion's public-integration OAuth with `owner=user`; instance `https://api.notion.com/<workspace_id>`;
     `external_id` the token response's `owner.user.id`, read with its `workspace_id`.

   The state, the cookie that binds it to the member's session and the callback are ADR 0161 §3's. Every token is
   used for that one read and dropped: nothing stores it, no route returns it; Notion's is revoked where its API
   allows it (unverified). A team, tenant or workspace outside the connector's `allowed_tenants` (4) is refused
   at the callback (`link_error=foreign_workspace`) and nothing is recorded; an account another member holds is
   refused (`taken`, ADR 0161 §4). `login` holds a name to show, never matched. Held by
   `apps/api/tests/test_chat_linked_accounts.py` (S89-60 and S89-61: `::test_a_slack_account_is_linked_by_signing_in`,
   `::test_an_account_of_another_workspace_is_refused`, `::test_an_entra_link_is_keyed_by_oid_within_its_tenant`,
   `::test_a_notion_link_keeps_no_token`).
2. **A chat account is never declared, and only its id within its instance is matched.** An administrator's
   declaration (`POST /orgs/{org}/members/{user_id}/linked-accounts`) keeps the forge providers only:
   `LinkedAccountDeclare` keeps its enum and its numeric pattern, and a chat provider is answered 422. A chat link
   is therefore verified or absent, and the intake reads verified links only, so a declared row could not route
   even if one appeared. A name, a handle, an e-mail or an avatar is shown and never compared (ADR 0161 §2); the
   same id in another instance is another account. A Slack Enterprise Grid organisation, whose user ids span its
   workspaces, is refused (`foreign_workspace`) until a story proves which instance it is. Why: an administrator
   who types the wrong id would route another person's events into a member's notices, proposals and personal
   space. Held by `apps/api/tests/test_chat_linked_accounts.py::test_a_chat_account_is_never_declared`.
3. **A link addresses; it is never a principal.** A proven chat account routes an event, or a notice
   ([ADR 0246](0246-a-person-is-told-in-person-by-a-link.md), proposed), to the member who proved it, and does nothing
   else. It opens no session, meets neither `decision_session.require_person_session` nor
   `freshness.require_fresh_authentication`, honours no command (ADR 0102 §3's commands stay GitHub's) and grants no
   right: whatever the member does, they do in a Tranibor session, with the rights that session holds then. An
   addressee must still be a member of the organisation (`linked_accounts.is_member`); removing the link, or the
   membership, stops the routing at the next event.
4. **Two connector kinds, both the organisation's, neither offering an operation to an agent.**
   - `chat_account` holds the OAuth client that proves accounts, as `forge_account` does (ADR 0161 §6): types
     `slack-oidc`, `entra-oidc` and `notion-oauth`, each with `client_id` in its configuration, `client_secret` as a
     sealed secret field (ADR 0058), its egress hosts declared (`allow_egress`) and `allowed_tenants`, required and
     non-empty: the team ids, Entra tenant ids or Notion workspace ids whose accounts may be linked. A multi-tenant
     Entra application therefore never accepts a tenant nobody named.
   - `chat` receives deliveries and, for ADR 0246, sends a person's notices: types `slack` (its signing secret, its
     bot token, a mode `events` or `socket` and, in `socket`, its app-level token), `teams` (the bot's application
     id and secret) and `notion` (the webhook subscription's verification token and the integration token that
     completes a signal by its id, under the organisation's egress allowlist). Each is bound to one instance, the
     same normalised form as a link's.

   An administrator declares both, as any organisation connector (ADR 0161, "Why reuse the connector framework");
   in a personal installation the sole member is that administrator (ADR 0242).
5. **One door, `POST /webhooks/chat/{org}/{connector}`, verifies at the installation.** The route sits beside the
   other webhooks under `/api/v1`. Each type verifies the bytes it received, and the relay, which passes TLS
   through, cannot have changed them (ADR 0244 §10): Slack's `v0` signature (HMAC-SHA256 of
   `v0:<timestamp>:<body>` under the signing secret, compared in constant time, the timestamp within 300 seconds
   of now) with `url_verification` answered; the Bot Framework's JWT for Teams (RS256 under the Bot Framework's
   published keys, issuer `https://api.botframework.com`, audience the bot's application id, its `serviceurl`
   claim equal to the activity's `serviceUrl`), ported from the desk plugin's `botauth.py` (Apache-2.0 to
   Apache-2.0); Notion's `X-Notion-Signature`, an HMAC-SHA256 of the body under the subscription's verification
   token, which Notion posts once when the subscription is made and the connector records and shows its
   administrator once. A missing, stale or wrong signature, or a changed body, is answered 401 and journaled
   `refused`; a delivery whose team, tenant or workspace is not the connector's instance is refused the same way.
   Before anything is decided, the delivery is deduplicated on the connector and the vendor's event id, as
   `webhook_deliveries` does for the other webhooks: a Slack retry (`X-Slack-Retry-Num`) is `duplicate`. The door
   answers 2xx within three seconds, Slack's limit: in the request it does what its transaction holds (verify,
   deduplicate, address, apply each addressee's rules, write what they produce); what reaches outside (starting a
   workflow, delivering a notice, fetching a Notion page by its id) runs after the commit, from the rows written
   in it, and can be replayed without a double effect (ADR 0008). Held by
   `packages/adapters/tests/test_chat_slack.py` (S89-62: `::test_a_replayed_delivery_is_refused`,
   `::test_a_changed_body_is_refused`), `packages/adapters/tests/test_chat_teams.py` and
   `packages/adapters/tests/test_chat_notion.py` (S89-63), and `apps/api/tests/test_chat_door.py` (S89-64).
6. **Slack's Socket Mode feeds the same intake, and is a personal installation's default.** A `slack` connector in
   mode `socket` makes the API open `apps.connections.open` with its sealed app-level token, acknowledge each
   `envelope_id` before it processes the envelope, and hand `events_api` and `interactive` envelopes to the
   intake of 5: the same deduplication, addressing, rules and journal. It reconnects with a backoff on
   `disconnect`; several replicas, or a reconnect, never process one event twice (the deduplication of 5). A switch
   of the deployment starts the loop beside the API's task loop; off, no loop starts. A personal installation
   needs no public address for Slack; Teams and Notion reach it through its relay hostname (ADR 0244 §10,
   S89-70). Held by `apps/api/tests/test_slack_socket_mode.py::test_an_envelope_is_acknowledged_and_routed_once`
   (S89-65).
7. **A delivery becomes a ChatEvent, and the payload is never journaled.** `chat-event.schema.json` (ChatEvent v1,
   a contract change of S89-62) holds the source, the connector, the instance, the vendor's event id, a kind
   (`mention`, `direct_message`, `shortcut`, `assigned`, `comment_mention`), the actor's id, the addressed ids
   each with why (`author`, `mentioned`, `assigned`), where (a channel, a thread, a page, a database), the text
   (4,000 characters at most), a permalink and a time; it has no field for a token or a header. `chat_events`
   (forced row-level security of the organisation) holds one row per addressee: the connector, the event id, the
   kind, the member addressed by their Tranibor id, the rule that acted and the outcome (`routed`, `no_rule`,
   `unmatched`, `duplicate`, `refused`, `throttled`, `ignored`). Never the payload, the text, a header, nor the
   vendor id of a person no link names. A member reads their own rows; an administrator reads the
   organisation's, which name the member and the outcome, not what the member's rule says. The text exists in the
   request for the rules, and reaches only what the addressee's own rule makes of it: a proposal's fields (11), or
   the body of a work item in their personal space, which the injection guard reads before the agent does
   (ADR 0084, `sandbox.prompt_injection`, `activities/injection_guard.py`).
8. **One routed event names one person.** Addressees are resolved only through verified links whose provider and
   instance are the connector's. A direct message to the app, a mention of the app and a shortcut are addressed
   to their author; a message mentioning members is addressed to each member mentioned; a Notion page whose
   people property names a member, or a comment that mentions one, is addressed to that member. Several
   addressees make several routed events, each judged by its addressee's rules alone, and nothing one of them
   produces is shared with another. An author or a mentioned person no link names gets nothing: the vendor gets
   its 2xx, the row is `unmatched`, nothing starts and nobody is told. Held by
   `apps/api/tests/test_chat_door.py::test_an_event_reaches_only_the_member_whose_account_is_proven` (a declared
   or unverified link must not route; two mentioned members make two routed rows).
9. **The person's own rules decide: `notify`, `propose`, `task` or `start`.** `event_rules` is owner-only, under a
   restrictive policy modelled on `projects_personal_owner`: a rule is written, read and deleted by its owner
   only, in a person session (`require_person_session`; a token is answered 403 `decision_requires_session`). A
   rule names its connectors, the kinds it matches, `from` (`me` or `anyone`), where (channels, Notion databases),
   an optional text it must contain, its action and `limit_per_hour`. The first rule that matches, in the
   person's order, acts, and one routed event does at most one thing; with none, the row is `no_rule`.
   - `notify`: a personal notice of kind `event_notice` ([ADR 0246](0246-a-person-is-told-in-person-by-a-link.md) §1,
     proposed): a title, one line of references and a link to the person's event journal (their `chat_events` rows,
     7), never the event's text or its author.
   - `propose`: a proposal to start a project's workflow (11).
   - `task`: the person's enabled task subscription (ADR 0137 §2) to an installation's task, through
     `assistant_tasks.gate` and `start_run`, as `subscriber:<email>` (12).
   - `start`: a work item in the person's personal space, on a workflow that space already runs, as
     `subscriber:<email>` (12). Publishing a workflow there is not decided here.

   An hourly cap holds per rule: past `limit_per_hour`, a bound of the contract, the event is journaled
   `throttled` and does nothing. Held by `apps/api/tests/test_event_rules.py` (S89-66).
10. **An event written by someone else may only notify or propose.** An event is written by someone else when its
    actor (the message's author, the comment's author, the person who set the property) is not the addressee,
    that is, when the actor's id is not the id of the addressee's own link on that instance. A shortcut is its
    invoker's own gesture, on text that may be someone else's. A rule with `from: anyone` and the action `task`
    or `start` is refused when written (422); at intake, a third party's event is matched only against the
    person's `notify` and `propose` rules, whatever the table holds, so a rule changed by a migration or a bug
    still starts nothing. Why: `task` and `start` spend the person's runner, their vendor subscription (ADR 0264 §2)
    and their budget, and only the person's own gesture may do that; a colleague's mention can tell them, or offer
    them work they confirm. Held by
    `apps/api/tests/test_event_rules.py::test_a_third_party_event_cannot_start_work_in_my_name`.
11. **A proposal waits for its person, and only their session, freshly signed in, confirms it.** `event_proposals` is
    owner-only like the rules: the rule, the target project and workflow, a title and the fields the rule's JSON
    pointers took from the ChatEvent, the permalink, and an expiry seven days on. `/me/pending` lists it, a new
    `PendingKind`, `event_proposal`, its id the proposal's (the reference ADR 0246 keys its notice by), with its
    console path and the event's permalink, so ADR 0194 pushes it as it pushes any pending item, by references only.
    Confirming needs a person session (`require_person_session`) and a fresh authentication
    (`require_fresh_authentication`, 10 minutes, as ADR 0247 §2), whatever the organisation's `approval_freshness_s`:
    the product owner's rule for a decision reached from a chat. It re-checks `item:control` in the target project
    with the confirming person's current rights, then creates the work item through the one creation path
    (`tickets.create_work_item`), the person as principal, as ADR 0158 §5 does for a launch: its initiator is
    `person:<email>`, its fields are validated by the workflow's inputs (422, nothing created). In phase C the
    confirming person becomes its accepted responsible person
    ([ADR 0247](0247-a-work-item-has-a-responsible-person.md) §7, proposed; S89-77). A token is answered 403
    `decision_requires_session`; a person without the project right 403, nothing created; an expired proposal 409.
    Refusing needs a person session and keeps a reason. Held by `apps/api/tests/test_event_proposals.py` (S89-67:
    `::test_a_token_cannot_confirm_an_event_proposal`, `::test_confirming_files_the_work_item_as_the_person`).
12. **What a person's task subscription (ADR 0137) or own rule starts is `subscriber:<email>`.** A new initiator kind,
    written by a schedule (`_run_one`), a poll (`_poll`), an event of the task door (`task_events.route_event`), and a
    rule's `task` or `start`; `run_now` keeps `person:<email>`, the session's identity (ADR 0137 §2). It names the
    person for restricted reads (ADR 0097) and delegated reads only while a valid ADR 0137 delegation backs the run's
    task: the work item's `documents.task.delegation_id` names a delegation that `assistant_delegations.check` accepts
    at that read. Otherwise the run acts for nobody, and a restricted base is refused with a sentence naming the
    subscriber; a rule's `start` carries no delegation, so its run reads no restricted base. A later acceptance of the
    work item changes none of this ([ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md) §1). The
    console says "a standing task or rule of <email>" (`apps/web/src/lib/who-writes.ts`). Held by
    `apps/api/tests/test_knowledge_on_behalf.py::test_a_scheduled_task_run_without_delegation_reads_no_restricted_base`
    and by `apps/api/tests/test_assistant_tasks.py:89` turned to `subscriber:paris@northwind.dev` (S89-59).
13. **Where such a run executes, and on whose subscription, is unchanged.** A `subscriber` is an initiator, never a
    work owner. A rule's or a task's run lives in the person's personal space (ADR 0137 §1), so its work owner is that
    space's owner (ADR 0262 §8), the same person, and ADR 0262 §9 and ADR 0264 §2 place it and choose its credential:
    on their runner, on their subscription where the policy lists it. An offline runner makes the run wait and its
    person is told (ADR 0262 §6, S89-55, ADR 0194); a personal installation has nothing else to run it on (ADR 0242).
    A proposal confirmed into a shared project runs where that project's runs run: never on a person's runner in phase
    A or B (ADR 0262 §8). A shared project's step at its responsible person's runner, the project's choice of a
    fallback to the platform, and the organisation switch, shipped off, that would let a subscription serve it, with
    the legal reading it owes, are decided by [ADR 0248](0248-a-responsible-person-s-step-runs-at-their-runner.md)
    (proposed). No subscription ever serves the initiator, or runs on another member's runner.
14. **A chat carries links, never a decision.** Nothing a rule or a notice sends to Slack, Teams or Notion carries a
    control other than a link that opens the console: no approve, reject or answer. An interaction other than a
    shortcut (a Slack `block_actions`, a Teams card submission) is journaled `ignored`. S89-69 removes the approve
    and reject buttons of `notify/slack.py`, which never posted back. Decisions stay in the console, the terminal
    and the phone, in the person's session (`require_person_session`), with the fresh authentication ADR 0170 §1
    asks for where the organisation sets `approval_freshness_s`, and for every decision of a personal
    installation's sole member (ADR 0242 §3). Held by
    `packages/adapters/tests/test_slack_notifier.py::test_a_notice_has_no_button_that_needs_interactivity`.

15. **A project's trigger may be fed by a chat connector, and offers its work item to the member the proven account
    names** (S89-87). `TriggerConfig.connector` names an organisation `chat` connector; the trigger then has no URL
    and no token (a token for it is refused 422, its webhook path answers 404, and `responsible` and `auth:
    signature` do not combine with it). The chat door's intake asks a trigger only after the addressee's own rules
    did nothing (`no_rule`): a rule that acts has decided, and one routed event does at most one thing (9). The
    account that counts is the one the door already addressed (8): the author of a direct message, a mention of the
    app or a shortcut, each member a message mentions; never an e-mail or a name read in the payload. For each such
    member the first trigger bound to that connector whose `when` holds, in the order of the organisation's shared
    projects (their slug), then of the declaration, opens a work item in the project's internal tracker through
    `triggers.fire`, initiator `trigger:<name>`, and the item is born `offered` to that member
    ([ADR 0247](0247-a-work-item-has-a-responsible-person.md) §7), never `accepted`: it acts for nobody until they
    accept it in their session. A member who may not hold it (not a member, no `item:control` in the project, not
    a person) is offered nothing and **nothing is opened**: a chat event never makes an item nobody holds. A
    personal space is never searched. What the trigger maps is the event's content only (`text`, `permalink`,
    `kind`, `source`, `connector`, `where`, `ts`): the actor's and the addressed ids are not in its payload, so a
    title, a label or a field cannot carry the vendor id of anybody. The journal row of the addressee is `routed`
    with the reason `trigger` (or the firing's outcome, `already_open` or `reopened`, for a trigger with a `key`
    whose item exists), or `refused` with `cannot_hold` or `trigger_refused`; the work item's own trail is the
    project's `received_events` row (`trigger.chat`), which names the trigger and the outcome, never the text. An
    event someone else wrote may open such an item (10 is about what a person's rule spends: a trigger spends the
    project's runs, which its administrators declared, and the member only decides whether to accept). Held by
    `apps/api/tests/test_triggers_from_chat.py`
    (`::test_a_chat_event_opens_an_item_offered_to_the_member_the_proven_account_names`,
    `::test_a_member_who_may_not_hold_the_item_is_offered_nothing_and_nothing_opens`).

## What is refused, and what is only recorded

The vendor's sign-in proves who holds an account; the vendor's signature proves a delivery came from the vendor.
Neither makes anyone a Tranibor principal. So the platform refuses what would let an outside account act as a
member, records what it decided, and offers nothing else as a guarantee (ADR 0101).

| Concern | Refused | Only recorded |
|:--|:--|:--|
| Accounts | an administrator's declaration of a chat account (422); a proof from a team, tenant or workspace outside `allowed_tenants` (`foreign_workspace`); an Enterprise Grid until proven; an account another member holds (`taken`) | who proved which account, when, through which connector (audit `linked_account.verify`) |
| Door | a missing, stale (300 s for Slack) or wrong signature, a changed body (401); a delivery for another instance; a second processing of one vendor event id | every outcome in `chat_events`, by member and rule, never the payload, the text or a header |
| Addressing | routing through a declared or unverified link, a link of another instance, a former member; one routed event for two people | `unmatched`, without the vendor id of the person nobody linked |
| Rules | a rule written or read by a token (403); `task` or `start` for events from anyone (422 at write, and at intake whatever the table holds); an event past its rule's hourly cap | each rule's hits, `no_rule` and `throttled` |
| Decisions | a proposal confirmed by a token, the MCP door or a chat control; without a fresh authentication (10 minutes); without `item:control` in the target project; after seven days (409) | who confirmed, in which session, the work item it created (audit) |
| Acting for | a `subscriber` run reading a restricted base without a valid delegation | each delegated read with its delegation (ADR 0137 §4) |

Recorded, and not prevented:

- **The vendor account is the proof.** Whoever takes over a member's Slack, Entra or Notion account writes as that
  member: their events count as the member's own, and a rule's `task` or `start` runs in the member's personal
  space on their runner. The hourly cap bounds it, `start` names only a workflow the space already runs, and
  nothing a rule starts decides anything.
- **A Notion link leaves a connection.** Notion's OAuth with `owner=user` leaves the integration connected to the
  person's workspace after the token is dropped; the procedure tells them to share no page with it.
- **The text reaches an agent.** A rule's work item carries the event's text to its workflow's agent, after the
  person's own rule or confirmation; the injection guard reads it as it reads a ticket, and a guard is not a proof.
- **An event that arrives while the installation sleeps can be lost.** The relay stores nothing (ADR 0244 §9); a
  vendor that stops retrying loses the event, and the person is not told. Catching up by polling the vendor is not
  decided, and ADR 0244 §9, which promised it for phase B, is amended to say so.
- **A fresh sign-in is the organisation's setting.** Where `approval_freshness_s` is absent, ADR 0170 §1 asks
  for none outside the personal posture, so an approval reached through a chat's link is taken in the person's
  session without one; a link changes nothing there. The product owner's "after a fresh sign-in" holds for
  approvals only where the organisation sets it; confirming an event proposal asks one whatever the setting (11).

## Amended, and how

- **[ADR 0161](0161-a-member-links-their-forge-accounts.md) §1**: "`provider` (`github`, `gitlab`, `forgejo`),
  `base_url` (the instance, normalised: `https://github.com`, `https://gitlab.example`), `external_id` (the forge's
  stable numeric user id)". `provider` gains `slack`, `microsoft` and `notion`; for them the instance is the
  vendor's address and the tenant (`https://slack.com/<team_id>`, `https://login.microsoftonline.com/<tid>`,
  `https://api.notion.com/<workspace_id>`), and `external_id` is the vendor's stable user id, not a number (1).
  Both unique constraints stay as written, the tenant being part of the instance.
- **ADR 0161 §3**: "authorization code with **PKCE `S256`**, the provider's narrowest scope that reads the user
  (`read:user` on GitHub and Forgejo, `read_user` on GitLab)", and "reads the forge's user (`/user`: numeric id,
  login, avatar, profile)". For a chat provider: Sign in with Slack and Entra ID by OpenID Connect, scopes `openid`
  and `profile`, with PKCE `S256` on Entra and on Slack where Slack supports it (unverified); Notion by OAuth with
  `owner=user`, its client secret and the signed state (Notion's support of PKCE unverified); the user and its
  tenant read from the id token, `openid.connect.userInfo` or Notion's token response, and refused outside
  `allowed_tenants` (1, 4). The signed state, its cookie and the dropped token stay as written.
- **ADR 0161 §5**: "**An administrator may still declare** a member's account by numeric id and login
  (`POST /orgs/{org}/members/{user_id}/linked-accounts`), on any provider and instance". On a forge provider only:
  a chat account is proven or absent, and its declaration is answered 422 (2).
- **ADR 0161 §6**: "**The OAuth applications are organisation connectors** of a new kind, `forge_account`, with three
  types". A second kind, `chat_account` (`slack-oidc`, `entra-oidc`, `notion-oauth`), holds a chat vendor's OAuth
  client with a required `allowed_tenants`; and a kind `chat` (`slack`, `teams`, `notion`) receives deliveries (4).
  Neither offers an operation to an agent.
- **[ADR 0102](0102-a-tracker-comment-carries-no-decision.md) §1**: "**A tracker login is not a Tranibor principal.**
  The login on a comment is a name the tracker gives, not an identity Tranibor authenticated." A chat account the
  member proved through the vendor's sign-in is no principal either: it addresses an event or a notice to that
  member, and confers nothing (3).
- **ADR 0102 §3**: "`pause`, `resume` and `stop` are honoured (implemented in S47-14) only for a GitHub account that
  an organisation administrator linked to a member by its stable numeric user id ... The link is asserted by the
  administrator, not proven by the member." A link had one use, running those three commands with the member's
  rights. It gains a second, addressing, which confers no right: a chat account, though proven, runs no command,
  and the three commands stay GitHub's (3, 14).
- **[ADR 0137](0137-a-standing-read-only-delegation.md) §1**: "One work item per run (`tracker: internal`), the
  subscriber as initiator and the task named on the work item". The subscriber as initiator is written
  `subscriber:<email>`, never `person:<email>`, for every run but `on_demand`'s; it names the person only under
  the delegation of §3 (12).
- **ADR 0137 §2**: "`on_demand` (a button, or a `run_task` tool offered in the conversation: the session's
  identity, no delegation); `schedule` (a cron per subscriber, in their time zone); `poll` ...; `trigger` (an
  event of ADR 0113 routed to a subscriber, later)." `on_demand` keeps `person:<email>`; `schedule`, `poll` and
  `trigger` write `subscriber:<email>` (12). `trigger` is delivered (S63-21) for systems that sign with the task
  door's key and name the subscriber by an e-mail at a JSON pointer; it is also reached by the person's own rule
  `task` (9), from a chat event addressed through a proven chat account and written by the person themself (10),
  never by an e-mail read in a chat payload.
- **[ADR 0097](0097-a-run-reads-a-restricted-base-on-behalf-of-its-initiator.md) §1**: "It names a person for
  `person:<email>`, `mcp:<email>` and `trial:<email>`. ... Every other kind (`schedule`, `tracker`, `finding`,
  `a2a`, `eval`, `demo`, `system`) names no person." `subscriber:<email>` names that person only while a valid
  ADR 0137 delegation backs the run's task, checked at each read as §3 checks a grant; otherwise it names no
  person (12).
- **[ADR 0077](0077-delegated-identity-between-steps.md) §2**: "`runs` gains `initiated_by` (the principal that
  started the work item: a person's subject, a tracker event, a schedule, an external client of the MCP or A2A
  door)", and its implementation's list of kinds ("`person:<email>` (console, REST, API token), `mcp:<email>`,
  `schedule:<name>`, ..."). The list gains `subscriber:<email>`: work a person's task subscription (ADR 0137) or own
  rule started while the person was not signed in at the door (12). It is written once at birth, as every
  initiator.
- **[ADR 0244](0244-a-hosted-relay-reaches-a-personal-installation-by-tls-passthrough.md) §9**: "A sender's webhook
  then fails and is retried on the sender's schedule; connectors catch up by polling once the installation is back
  (phase B)." The chat door of this record polls nothing: it receives what a vendor delivers or retries (5), and
  Socket Mode what Slack sends while a connection is open (6). Catching up after a sleep is not decided, and no story
  of phase B delivers it; an event a vendor stops retrying is lost, and the person is not told ("Recorded, and not
  prevented"). The verdict of ADR 0244's rejected store-and-forward, "connectors poll", is read the same way.

- **ADR 0273 §3 and §8 (this record)**: "A proven link ... routes an event ... to the member who proved it, and does
  nothing else", and "An author or a mentioned person no link names gets nothing". A project's trigger bound to the
  connector (15) is a second thing an addressed event may do, offering a work item that the member accepts or
  refuses; it never gives an event to a person no link names, and never acts for the member.
- **[ADR 0113](0113-a-workflow-starts-from-a-trigger.md) §1 and §2**: "a trigger is an HTTP door ... opened by its own
  token". A trigger may instead name a chat connector (15): its door is the chat door, its caller the vendor's
  verified signature, and the mapping, the outcomes and `received_events` are the HTTP trigger's.

## Unchanged, on purpose

- **ADR 0102 §2, ADR 0030 §5, [ADR 0170](0170-sign-in-security-moves-into-the-core.md) and
  [ADR 0193](0193-the-phone-is-a-surface-of-the-platform.md) §5**: decisions in signed-in surfaces, in a person
  session, with the fresh authentication ADR 0170 §1 asks for where the organisation sets `approval_freshness_s`
  and for every decision of a personal installation's sole member (ADR 0242 §3); a chat links to them (14).
- **ADR 0107 §3**: a `subscriber` acts for a person only through the exception ADR 0137 §3 already makes, and a
  vendor's signed user id is never "a person signed in" (3, 12).
- **ADR 0161 §2, §4 and §9**: only `external_id` matched; one member per account; the signed-comment path reads
  github.com links as before.
- **[ADR 0113](0113-a-workflow-starts-from-a-trigger.md)**: the trigger route, its signature (§9) and §7 (the
  internal tracker only). A project trigger fed by a chat event belongs to phase C (S89-87). The vendor verifiers here
  serve the chat door only; the generic verifier its amendment of 2026-11-15 calls a later story stays one.
- **ADR 0262 §8 and ADR 0264 §2**: whose runner and whose subscription (13).
- **ADR 0244 §10**: deliveries are verified at the installation, and the relay holds no vendor secret.
- **The task door's e-mail pointer** (`services/task_events.py`) for systems that sign with its key.
- **The agents repository's `microsoft-365-desk`**: an organisation's IT-desk intake scoped to a project, as it is.

## Alternatives rejected, and when each wins

| Alternative | Wins when | Loses when | Verdict |
|:--|:--|:--|:--|
| Chat intake as plugin servers, as `microsoft-365-desk` does | the deployment runs Kubernetes and the intake is one project's | a personal or Docker installation runs no plugin server; checking a signature and matching an identity are platform mechanisms (ADR 0010) | **Refused** for intake addressed to a person; the desk plugin stays |
| Matching a chat sender by e-mail at a JSON pointer, by display name or by UPN | the sender is a system holding the task door's key | a chat sender asserts the address, and a name is not a stable id (ADR 0102 §3, ADR 0161 §2) | **Refused** for chat; kept for the task door |
| Chat accounts an administrator declares | no vendor sign-in is configured | a typo routes another person's events into a member's notices and personal space | **Refused** |
| A link by equality of the vendor's e-mail with the member's | no OAuth client per vendor, no Notion connection left behind | the address is only as true as the vendor workspace's administration keeps it, and it changes | **Refused**; proven by sign-in |
| Deciding or confirming from a Slack or Teams control, "fresh" at the vendor | one tap | the vendor's signed id is not a Tranibor session; it would amend ADR 0102 §2, ADR 0030 §5, ADR 0170 and ADR 0193 §5 | **Refused**; links |
| A colleague's event starting work in my name | zero touch | it spends my runner, subscription and budget on someone else's initiative | **Refused**: notify or propose |
| Background runs keeping `person:<email>` | existing installations change nothing | no person signed in started them (ADR 0107 §3), yet they read restricted bases | **Refused**; a release note (S89-59) |
| Every event through an assistant's conversation that proposes (ADR 0158) | free-form understanding | a model call per event, not a testable mechanism, and a third party's message would spend the person's subscription | **Refused**; rules are deterministic, a workflow's agent reads the event |
| A `tenant` column on `linked_accounts` | the tenant is queried apart | PostgreSQL treats NULLs as distinct in a unique constraint, so both constraints of ADR 0161 §1 would need rework | **Refused**; the tenant is in the instance |
| The relay verifying vendor signatures | the installation sleeps often | the relay would hold every person's Slack, Teams and Notion secrets | **Refused** (ADR 0244) |
| The event's text kept in the journal | debugging a rule | a third party's words and personal data stored for every event, readable by administrators | **Refused**; outcomes only |

## Consequences

- Contract changes, each additive (ADR 0168 §2): ChatEvent v1 (S89-62); the providers `slack`, `microsoft` and
  `notion` in `LinkedAccount`, `ForgeInstance` and the `{provider}` of `startMyLinkedAccount`, while
  `LinkedAccountDeclare` keeps the forge enum; `receiveChatEvent`, the routes of `/me/event-rules` and
  `/me/event-proposals` (with confirm and refuse), the journal's lists, and `PendingKind` `event_proposal`, which is
  also a new `kind` of ADR 0194's payload, as is the notice kind `event_notice` (ADR 0246 §1). The API-path guards of
  ADR 0099 move in the same pull requests.
- Migrations add `chat_events` (organisation RLS), `event_rules` and `event_proposals` (organisation RLS and a
  restrictive owner policy), each a security path for human review.
- S89-59 changes existing installations: a scheduled, polled or event-driven task run without a delegation loses
  the restricted bases it reads today, and `services/member_profiles.py`, which counts `person:` and `mcp:` runs as
  a person's, must decide how it counts `subscriber:` ones. A release note says both.
- Chat ids, mentions and routing are personal data: they join the impact assessment ADR 0137 waits for. ADR 0137
  is proposed, so delegated reads of `subscriber` runs stay off in production until it is accepted.
- A person's setup can need an administrator of the vendor: a Slack app the workspace must approve, an Entra
  application and a custom Teams app, a Notion integration and its manual verification step. In a managed tenant
  the scenario may not be self-service; the procedures say so (S89-72).
- Stories S89-59 to S89-67, S89-69 to S89-72 build it, with S89-68 and ADR 0246 for notices. This record proves
  nothing; each guarantee above names the test that will hold it.

## Not proved

This record is the decision; it proves nothing. No delivery from a real Slack, Teams or Notion has reached the
door. Unverified: whether Sign in with Slack and Notion's OAuth accept PKCE; whether Notion revokes a token on
request; how a Teams mention resolves to an object id (the conversation members call); what Slack does with
events while no Socket Mode connection is open; how an Enterprise Grid's instance should be keyed.
