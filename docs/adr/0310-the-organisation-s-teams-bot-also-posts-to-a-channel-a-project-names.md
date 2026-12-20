# 0310 — The organisation's Teams bot also posts to a channel a project names by its link

- **Status**: proposed, 2026-12-17 (stream S94; amends [ADR 0246](0246-a-person-is-told-in-person-by-a-link.md) §4
  and extends [ADR 0294](0294-notices-go-through-open-providers-and-each-project-routes-its-own.md) §3 and §4)
- **Concerns**: `tranibor_adapters.notify.{teams_bot,teams_package}`, the `chat/teams` connector type's `NoticeSpec`,
  `FakeTeamsBot`; the procedure `connector.chat.teams`

## Context

A project routes its notices to destinations, each naming one of the organisation's connectors and a place
(ADR 0294 §3). For Teams, two types exist. `chat/teams`, the organisation's own bot, tells one member in person and
reaches no place (ADR 0246 §4). `notify/teams` posts to one channel through an incoming webhook or a Workflows URL.

A project that wants its team told in a Teams channel therefore needs an organisation administrator to create a
`notify/teams` connector per channel. That way is weak:

- A Workflows URL is a Power Automate flow owned by one person. When they leave or lose their licence, the channel
  stops receiving notices and nothing says why. Microsoft is retiring the incoming webhooks the URL replaced.
- One connector per channel makes the organisation's administrator the gate of every team's channel, where
  ADR 0294 §4 lets a project choose among what the organisation holds.
- The organisation already runs a bot that Teams trusts, published once to its catalogue (S94-11).

Two projects of the first organisation asked for the same thing within a week.

## Decision

1. **`chat/teams` reaches a place: a channel.** Its `NoticeSpec` gains `place` and `address`, so the bot is offered
   among a project's connectors beside e-mail. Nothing changes for a member told in person: the address says which,
   an Entra object id (a GUID) for a person, a conversation id (`19:…@thread.tacv2`) for a channel.
2. **A project names the channel by pasting its link.** The target is `{channel}`: the link Teams gives
   (**… › Get link to channel**, on `teams.microsoft.com` or `teams.cloud.microsoft`), or the conversation id itself.
   The schema takes only what names a channel; the address is the conversation id read from it. The team's id and
   the tenant in the link are not kept: the bot posts in its own directory, and Teams knows the channel's team.
3. **One call, one new post.** The bot opens a group conversation in the channel with the card as its first activity
   (`POST /v3/conversations`, `isGroup`, `channelData.channel.id`). Each notice is its own post. No thread is kept:
   a reply to a post reaches nobody, the bot reads nothing (ADR 0246 §4 holds).
4. **The bot reaches a channel once it is in the channel's team.** The application declares the `team` scope beside
   `personal`, and its version goes to `1.1.0` (`1.1.1`: Teams refused 1.1.0, an application in the `team` scope
   must declare `supportsChannelFeatures: tier1`, a manifest of 1.25 or later). A member of the team adds the application to the team, a Teams
   gesture. Until then Teams answers 403 or 404, which is `TeamsBotNotInstalledError`: the notice is `undelivered`
   with that reason and is not retried as an outage. A 404 stays an outage for a person, as before.
5. **No Microsoft Graph, no inbound endpoint.** Listing teams and channels to choose from would need Graph application
   permissions and an administrator's consent, or the bot hearing its installations. Pasting a link needs neither,
   and the test of a saved destination says at once whether the bot is in the team.
6. **`notify/teams` stays**, for an organisation without a bot, and is no longer what the procedure recommends.

## Alternatives

- **A `notify/teams` connector per channel.** Kept, for an organisation without a bot. Rejected as the way: the
  reasons are in Context.
- **The e-mail address of a channel**, through the `notify/email` connector. It works today with no change, and the
  procedure may say so. But it depends on the tenant accepting outside mail into channels, shows a mail rather
  than a card, and fails silently when the tenant refuses.
- **A picker of teams and channels.** Better for a person, but it needs Graph (`Team.ReadBasic.All`,
  `Channel.ReadBasic.All`) with the administrator's consent, or an inbound endpoint the bot does not have. To do
  if pasting a link proves to be a burden.
- **A webhook of the project's own (ADR 0294 §5) aimed at Teams.** It sends a signed JSON document that Teams does
  not render.

## Consequences

- An organisation whose application was uploaded before this version uploads it again (**Teams admin center**,
  **Manage apps**, the application, **Upload file**): without the `team` scope it cannot be added to a team. The
  people already told in person are not affected.
- A member of a team adds the application to it before a project's destination works. A team's owner may restrict
  who adds applications.
- The bot posts with its own name and icon. A notice in a channel holds what one in person holds: a title, a line
  and a link, never the content, and a title restricted since is withheld (ADR 0294 §8).

## Not proved

- A post in a real channel. The calls follow Microsoft's documentation of proactive messages to a channel; the tests
  run against `FakeTeamsBot`.
- That `isNotificationOnly` leaves the bot installable in a team in every Teams client: the documentation describes
  notification-only bots for the personal scope and does not forbid the team scope.
- Private channels: Teams lets no bot post in one. Shared channels are expected to work, untried.
