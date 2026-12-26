---
title: Connectors
description: Connect a project to its tracker, repository and deployment, and the organisation to its directory, documents, MCP servers and notifications.
sidebar_position: 6
---

# Connectors

A connector is how Tranibor talks to a system outside it: the tracker where requests live, the
repository agents change, the tool that deploys, the directory where accounts are created. This page
shows where each kind is set, how to tell that it works, and what to do when it does not.

**What you will be able to do**

- See which connectors a project needs, and why.
- Connect the tracker, the repository and the deployment of a project.
- Declare the organisation's own connectors: a directory, a document store, an MCP server.
- Read a connector's state and test it.

## Before you start

- A project's connectors: **Project owner** on the project.
- The organisation's connectors: **Organisation admin**.
- The address of the system, and a credential for it: a token, an App, a service account. Tranibor
  never needs a broad personal token.

## Two levels, one Connectors space

| Page | What is there | Who |
| :-- | :-- | :-- |
| **Settings › Connections**, in a project | The project's delivery tools: the work tracker, the source code, CI pipelines, the deployment (CD), the agent runtime, the model gateway, memory; and **Notifications** | Project owner |
| **Connectors › Installed** | The organisation's business systems and MCP servers: a directory, a device fleet, a document store, a web search, any MCP server, and which projects may use each | Organisation admin |
| **Connectors › Connector types** and **Connectors › MCP servers** | The catalogue: every kind of system Tranibor can connect to, and what each one can do | Everyone |

A project needs only what its workflows use. A workflow that opens pull requests needs a source code
connector; a deployment with Argo CD goes through the organisation's connector; an HR workflow with no repository needs
neither. The **Connections** page puts first what is required and missing, and each card says **Why it
is needed**.

### Find a connector type, and where it is used

**Connector types** shows one card per type, by family, or a dense table with **List** (the address
keeps `?view=list`). A card says where the type is in use in a few names ("Configured in billing-api,
fon and 6 more"); its **Configure…** button opens the full list of projects, configured ones first,
each with a link to that project's **Settings › Connections**. With a single project to configure in,
the card links to it directly. Opened from a project's **Settings › Connections** (the "connector types"
link, `?project=<slug>`), each card offers **Configure in** that project in one click, and **Other
projects…** for the rest.

## Connect a project's tools

1. Open the project's **Settings › Connections**.
2. On a card, press **Configure** (or **Edit** once it is set). A drawer opens with the form of that
   connector type.
3. Fill in the settings. Type a secret once: it is sealed, never shown again, and can only be replaced.
   Or give a reference to a secret your platform team keeps in its vault.
4. Save. The connector is **tested when it is saved**, and again when you press **Test**.

### What each card says

| State | Meaning |
| :-- | :-- |
| **Connected** | The last test passed; the card says when |
| **Failing** | The last test failed; the card shows the error |
| **Degraded** | It answers, but not fully |
| **Not tested yet** | Saved before tests ran on save; press **Test** |
| **Demo stand-in** | A simulation: nothing real happens. Good for a trial, not for real work |
| **Provided by the platform** | Your instance supplies it (the agent runtime, the model gateway, memory); nothing to configure |
| **Not connected** | Required by a workflow, and nothing provides it |

A failing test does not refuse the save: the settings are kept, and the card says why it fails.

### GitHub

Repositories on GitHub are reached through the Tranibor GitHub App, never a personal token. When the
App is not installed on the repository's owner, the **Source code** card says so: press **Install on
GitHub**, choose the repository on GitHub, and you come back to Tranibor. The installation is found on
its own; there is no number to copy.

For the platform to merge, protect the default branch with required status checks but no required
review, and set the connector's merge queue option to match the repository.

### Your own ticketing tool

A ticketing tool your company wrote can be a project's tracker, if it serves the tracker profile: eight
tools it answers at an address of its own, one per project. In **Tracker**, choose **Custom tracker**, give
that address and the token the tool made for it, then copy the project's webhook URL, shown by **How to set
this up**, into the tool. Label a ticket `agent-ready` in the tool to hand it over.

An organisation admin first opens the tool's host in **Admin › Network**, for the API and the workers:
**Test** says when one of them is missing.

### Notifications

**Settings › Connections › Notifications** holds the Slack channel and the e-mail addresses the project
notifies: a decision or a task waiting for someone, a decision still waiting, a finding an agent recorded.

A person is also told in person, through the channels their organisation offers (**Administration ›
Notifications**) in the order they chose on **My account**. A step that names a person tells that person. A
step its group may answer tells each member of the group who may decide it: at once when no person is named,
once the time allowed has passed otherwise. Each member is told once, and not at all once someone has decided
or when they may not read the work item. A group of more than 50 such members is not told one by one (the
installation's `TRANIBOR_NOTICE_GROUP_LIMIT`; 0 tells no group member).

Notices and browser notifications are written in the organisation's default language when it is French
(**Administration › Settings**), in English otherwise.

## Declare an organisation connector

**Connectors › Installed** is a table of the organisation's connectors, its MCP servers and its business
systems: **Name**, **Description**, **Kind**, **Version** (the one its server announced at its last
discovery, else its plugin's), **Tools**, **Sign-in**, **Available to** and **Installed**. The search box
finds a connector by a word of its name, type, description or version; a column header sorts. Tick rows
to **Discover tools** of several MCP servers at once, or to **Uninstall** them after a confirmation (a
plugin's server is removed with its plugin, in **Connectors › Plugins**). A row opens the connector's own
page.

1. Open **Connectors › Installed** and choose **Add a connector**.
2. Pick a type in **Add from the library**, or fill in **Declare a connector**: its **Name**, a one-line
   **Description**, its **Type**, its **Secrets and settings**. The connector's page opens.
3. On that page, **About** says what it is for, its **Version**, its **URL**, its **Authentication**
   (none, a static token, OAuth as a service, OAuth with each person's sign-in, each person's identity
   by token exchange, through the MCP gateway, at an outpost, or run by the platform for a plugin),
   **Available to** (**Every project** or **Selected projects**) and when and by whom it was installed.
   **Edit description** writes the organisation's own sentence; without one, the page shows the
   plugin's description, or what the server says of itself, and says so.
4. Under **Tools**, every tool is listed one per line, each with **Allowed**, **Approval** or
   **Forbidden**. The chips above the list count them by policy and filter them; **Reads** and
   **Writes** narrow the list, and the search finds a tool by its name or description. A new tool is
   **Forbidden**. Loosening a tool asks for a confirmation; tightening applies at once. **Discover**
   asks an MCP server for its tools again.
5. When every tool is closed, **Allow the reads** and **Put the writes on approval** do the usual
   first step in one confirmed gesture. Tick several tools to set them together.
6. **Settings** on a tool's line holds what it rarely needs: the **Project groups** it opens to, for a
   write its **Approver group** (the people who must approve, as a governed action, every write an
   agent proposes through it), and its **Result cap**. A line marked **customised** has one of them
   set.

Members' [automations](automations.md#the-two-ways-to-a-connector) read connectors too. A tool set to
**Forbidden** is never read on a schedule.

MCP servers are declared here too, from **MCP servers** in the library: an official server, one of
your organisation's, or one served by your MCP gateway. Agents then reach them through the platform,
which holds the credential. See [Tools](../build/tools.md) and [MCP](../integrate/mcp.md).

A server that is not in the library: **Connectors › MCP servers › Add a custom server**. Give its
https address and choose **Check**: Tranibor asks the server what it is, how it signs in (no
credential, a key, or each person's own account) and, when it lists them openly, its tools. Then name
the connector, type its key if it takes one, choose who it is available to, and **Install**: it is an
organisation connector like any other, its tools born closed.

### A server where each person signs in

Some servers (Notion, Linear, Asana…) take no key of the organisation's: each person signs in with
their own account. Their card reads **Each person signs in**.

1. In **MCP servers**, press **Install** on the card. Tranibor asks the server where a person signs in,
   and says it: "Each person signs in at …".
2. Press **Install**. Tranibor registers itself at that sign-in service, then declares the connector.
   If the service does not let it register, open **Advanced**: register a client there with the
   redirect URI shown, and type its client id (and secret, if it has one).
3. Each member presses **Connect your account** on the card, once, and signs in at the vendor. An agent
   then calls the server with that person's token only, never with someone else's.
4. To list the server's tools, connect your own account first, then press **Discover** on the connector.

Your deployment must be served over https for this: a sign-in service sends the person back to it.
Otherwise the card says why it cannot be installed.

### A server that draws its own cards

Some servers draw their results: a Jira issue comes with its status, its assignee and its buttons, instead
of a text. To show those cards in Ask, open the connector's settings, turn **interfaces** on, then press
**Discover**. The card appears under the answer that read it.

- **Changing something in a card asks you first.** Tranibor shows what would change, and the service
  receives it once you press **Confirm**.
- **A card says when parts of it are missing.** It names the addresses it asked for and that nobody
  approved. An organisation admin adds the ones they trust to **interface_domains**. What the card shows
  can be sent there.
- **A link in a card opens once you agree**, and you see where it goes.
- **You go in a card by pressing on it.** Until then it cannot take your keyboard, fill the window or put
  a text in your message. It never sends a message for you.

**interfaces** is off until an admin turns it on, for each connector. A card is a page the service wrote:
turn it on for a service you trust with what people do in its cards.

## The network

Tranibor calls an outside system from its own servers, and only the hosts your organisation has opened.
When you add a connector, an MCP server or a knowledge source whose host is not open, a **network
access** window lists each host and whether it is allowed. An organisation admin presses **Allow and
continue**; anyone else presses **Ask an administrator**, and the request waits in the admins'
**Inbox**. **Admin › Network** shows the organisation's network: its hosts, its activity and its settings.

## How to connect a given system

Each connector type has a step-by-step page: what to create on the other side, the permissions to give,
and the errors you may meet. [Connector setup](../connectors/index.md) has one page for each, the
platform's and those of the plugins' servers; the console shows the same text with **How to set this
up**. In the repository, for example: [GitHub](../../procedures/connector.scm.github.md),
[Jira](../../procedures/connector.tracker.jira.md),
[your own ticketing tool](../../procedures/connector.tracker.tracker-profile.md), [Argo CD](../../procedures/connector.cd.argocd.md),
[Slack](../../procedures/connector.notify.slack.md),
[Confluence](../../procedures/connector.documents.confluence.md),
[Microsoft Entra ID](../../procedures/connector.identity.entra.md). The [full list](../../procedures/README.md)
is generated from the platform's own procedures.

## What can go wrong

| Symptom | What to do |
| :-- | :-- |
| **Discover** on a server where each person signs in says to connect your account | Press **Connect your account** on its card in **MCP servers**, then **Discover** again |
| A card reads **Failing** | Read the error on the card. A `401` or `403` is the credential or its permissions; a timeout is often the network |
| A card reads **Not connected** | A workflow needs it: press **Configure**, or ask an organisation admin when the readiness list says so |
| "The Tranibor App is not installed" on the source code card | Press **Install on GitHub**, then come back |
| A readiness line still says a connector is stale | Its last passing test is older than a week; press **Test** |
| Nothing starts when an issue is labelled | Check the App's recent webhook deliveries on GitHub: the address must be your instance's, and reachable |

## Go further

- [Automations](automations.md): which connectors a schedule may read, and how to keep one off schedules.
- [Projects and members](projects-and-members.md): the readiness list.
- [Knowledge](knowledge.md): document sources that sync.
- [Connector setup](../connectors/index.md): the setup page of each system, the platform's and the plugins'.
- [Connectors](../../usage.md#connectors), in depth.
