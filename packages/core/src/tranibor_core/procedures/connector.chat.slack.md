---
id: connector.chat.slack
title: Let Slack deliver mentions and messages to their members
applies_to: {connector: chat/slack}
audience: org_admin
version: 1
reviewed: 2026-12-05
vendor_docs:
  - {title: "Verifying requests from Slack", url: "https://docs.slack.dev/authentication/verifying-requests-from-slack/"}
  - {title: "Events API", url: "https://docs.slack.dev/apis/events-api/"}
egress: [slack.com]
fields:
  team_id: "the Slack team id (T0123...) this connector is bound to"
  mode: "`events` (Slack posts to the platform; the default) or `socket`"
  signing_secret: "the Slack application's Signing Secret, typed once"
  bot_token: "the application's bot token, only to send a member a notice; optional"
  app_token: "the application's app-level token, only in `socket` mode"
---

## Before you start

- A Slack workspace owner, or a person who may create a Slack application for it.
- Your members have linked their Slack account first (**My account**, **Linked accounts**): an event reaches a
  member only through a link they proved by signing in with Slack.
- The platform hears Slack at `{{api_url}}/api/v1/webhooks/chat/{{org}}/<the connector's name>`. It answers within three seconds, keeps what it decided about
  each event (never its text). What an event does is each member's own rule; when none of the addressed
  member's rules acts, a project's trigger bound to this connector can open and start a work item, offered to
  that member (never accepted for them). An event whose author the platform has not authenticated as a member
  can therefore cause a run in a project that declared such a trigger.
- A personal installation publishes one loopback port and has no public address, so Slack cannot post to it:
  use `socket` mode (the installation dials Slack, no address needed, nothing to open). `events` mode works there
  only through the installation's relay hostname; the readiness item **Webhooks reachable from the internet** (`webhooks-reachable`) says whether Slack
  would get through.

## At Slack

1. **api.slack.com/apps**, your application, **Event Subscriptions**: **Request URL** `{{api_url}}/api/v1/webhooks/chat/{{org}}/<the connector's name>`; Slack
   asks the platform for a challenge and the platform answers it once the request is signed.
2. **Subscribe to bot events**: `app_mention` and `message.im`.
3. **Basic Information**: copy the **Signing Secret**. Your team id is under **About this workspace** (`T...`).
4. `socket` mode only (a personal installation): **Socket Mode**, switch **Enable Socket Mode** on, then in
   **Basic Information**, **App-Level Tokens**, **Generate Token and Scopes** with the scope `connections:write`
   and copy the token (`xapp-...`). In this mode **Event Subscriptions** has no Request URL to fill: only the two
   bot events of step 2.

## Permissions

The application needs the bot scopes `app_mentions:read` and `im:history`, and no user scope. In `socket` mode
its app-level token has the one scope `connections:write`: it opens the connection and reads nothing. The platform reads
who wrote and who was mentioned (their Slack ids), never the history of a channel.

## In Tranibor

1. Administration, **Connectors**, **Declare**: capability **Chat events**, type **Slack events**.
2. `team_id`: the team id. `signing_secret`: the Signing Secret, in the password field.
3. `socket` mode: set `mode` to `socket` and paste the app-level token in `app_token`; the platform then opens
   the connection itself, and a deployment that turned Socket Mode off (`TRANIBOR_CHAT_SOCKET`) does not.
4. Tick **open the hosts in the egress allowlist** (or open `slack.com` yourself).

## Test it

Mention the application in a channel, or write to it. In the connector's journal the event shows as `no_rule`
until its member has a rule; nothing else is stored of it.

## When it fails

- Slack says the request URL did not answer: the signing secret is wrong, or the platform is not reachable at that
  address (a personal installation has no public address: use `socket` mode).
- `socket` mode hears nothing: the `app_token` is wrong or lacks `connections:write` (Slack answers `invalid_auth`
  or `missing_scope`; the platform then waits ten minutes before it tries again), Socket Mode is not enabled on the
  application, or the deployment's chat socket is off.
- A delivery is refused (401): the signature, the timestamp (five minutes either way) or the team is not the
  connector's.
- An event is `unmatched`: nobody proved that Slack account in this organisation.
