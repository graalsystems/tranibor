---
id: connector.chat.teams
title: Tell members and channels in Microsoft Teams what waits for them
applies_to: {connector: chat/teams}
audience: org_admin
version: 3
reviewed: 2026-12-17
vendor_docs:
  - {title: "Send proactive messages", url: "https://learn.microsoft.com/en-us/microsoftteams/platform/bots/how-to/conversations/send-proactive-messages"}
  - {title: "Register a bot with Azure", url: "https://learn.microsoft.com/en-us/azure/bot-service/bot-service-quickstart-registration"}
  - {title: "App setup policies in Teams", url: "https://learn.microsoft.com/en-us/microsoftteams/teams-app-setup-policies"}
  - {title: "Add an app to a team", url: "https://support.microsoft.com/en-us/office/add-an-app-to-microsoft-teams-b2217706-f7ed-4e64-8e96-c413afd02f77"}
egress: [login.microsoftonline.com, smba.trafficmanager.net]
fields:
  app_id: "the bot's Application (client) ID, a GUID"
  tenant_id: "your Directory (tenant) ID, a GUID"
  client_secret: "a client secret of that application, typed once"
---

## Before you start

- A Microsoft Entra administrator who may register an application and an Azure Bot, and a Teams administrator
  who may publish an application to your organisation.
- What it is for: when something waits for a member, the platform sends them a message in Teams, to them alone, with
  a link to the console; and a project may have its notices posted in a channel of a team the bot is added to. The
  message holds a project and a key, never the content, and no decision is taken in it.
- A Teams webhook or Workflows URL is not enough: it posts to one channel only, cannot tell a person, and a Workflows
  URL stops working when the person who owns its flow leaves.
- Each member links their Microsoft account once (**My account**, **Linked accounts**); the connector **Sign in with
  Microsoft Entra ID** makes that possible. It may use the same Entra application as the bot.
- A personal installation needs no public address for this: the platform only calls Microsoft.

## At Microsoft

1. **Microsoft Entra admin center**, **App registrations**, **New registration**, for accounts of this directory
   only. Copy the **Application (client) ID** and the **Directory (tenant) ID**.
2. **Certificates & secrets**, **New client secret**: copy its **Value** now.
3. **Azure portal**, **Create a resource**, **Azure Bot**: type **Single Tenant**, with the application of step 1.
   Leave the messaging endpoint empty: the bot receives nothing.
4. In the bot, **Channels**, add **Microsoft Teams**.

Teams lets a bot write only to the people its application is installed for. Tranibor writes that application for
you: you download it once the channel is saved, below.

## Permissions

The bot needs no Microsoft Graph permission and no admin consent: it writes to the people it is installed for and
reads nothing. The client secret is sealed and never shown again.

## In Tranibor

1. **Administration**, **Notifications**, **Add a channel**: choose **Microsoft Teams** under **Set up a new connection**.
2. `app_id`: the Application (client) ID. `tenant_id`: the Directory (tenant) ID. `client_secret`: the secret's Value.
3. **Save and offer**, and accept to open `login.microsoftonline.com` and `smba.trafficmanager.net`.
4. If the page says your members cannot link their account yet, follow its link to add the sign-in connector.
5. On the channel's card, **Download its application**: `tranibor-teams.zip`. It names your bot and holds no secret.
6. In the **Teams admin center**, **Teams apps**, **Manage apps**, **Upload new app**: choose
   `tranibor-teams.zip`, and check that its status is **Allowed**. An upgrade of Tranibor does not ask for it again.
7. Still there, **Setup policies**, the policy of your members, **Installed apps**: add **Tranibor**, so
   that it is installed without a gesture of theirs. Teams may take a day to apply a policy. To try it alone first,
   add it to yourself from the **Apps** of Teams, **Built for your org**.

To have a project's notices posted in a channel:

8. In Teams, a member of the team: **Apps**, **Built for your org**, **Tranibor**, **Add to a team**, and choose the
   team. An application of version 1.0 (its **About** says so) cannot be added to a team: download it again from the
   channel's card and upload it over the former one (**Manage apps**, **Tranibor**, **Upload file**).
9. On the channel, **…**, **Get link to channel**, **Copy**.
10. In the project's **Settings**, **Connections**, **Notifications**, **Add a destination**: choose
    **Microsoft Teams** and paste the link in **Channel**. A private channel cannot be reached: Teams lets no bot
    post in one.

## Test it

Link your own Microsoft account in **My account**, then press **Send me a test** in **Administration**,
**Notifications**. A card titled **Test notice** arrives in Teams, from the bot.

For a channel, **Send a test** beside the project's saved destination: a post titled **Test notice** appears in
the channel.

## When it fails

- `You have not linked your own account`: link it in **My account**, **Linked accounts**. An account of another
  directory than `tenant_id` is not enough.
- `The bot is not installed for you in Teams`: the setup policy has not reached you yet, or the app is not allowed.
  A member in that case is told on their next channel.
- `the bot is not installed in this channel's team`: add the application to the team (above), or the channel is
  private.
- The channel's link is refused when it is saved: copy it again with **Get link to channel**; a link to a chat or a
  message names no channel.
- `signing the bot in: 401 (invalid_client)`: the client secret is wrong or expired.
- `signing the bot in: 400 (unauthorized_client)`: the application is not of the directory `tenant_id`.
- `posting to Teams: 401`: the Azure Bot does not use this application, or Teams is not one of its channels.
- The message names a host that is not open: open it in **Administration**, **Network**.
