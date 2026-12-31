# Apps: a customer, from the first day to the last

For who runs an app for customers. The app itself is written as in [your first app](apps.md). Everything here
is done by an **administrator of the organisation**, in the console under **Admin**, **Apps**.

## Before the first customer

1. **An organisation for customers.** Keep your customers apart from the one your own staff work in: its
   members, groups, knowledge and assistants are another world. A deployment with one organisation (the
   community edition) uses that one.
2. **The plugins.** Under **Library**, **Plugins**, install those your app requires, then yours. A plugin with
   a server, or an app with a page of its own, waits for a second administrator.
3. **A way to send e-mail** for invitations and sign-in codes: an e-mail channel under **Admin**,
   **Notifications**. Without one you send the invitation links yourself and nobody can sign in again by code.
4. **Settings for apps**, at the foot of the Apps page: the model that turns a dictated note into text (none:
   no dictation), and whether pages written by plugins are served.
5. With many customers, ask whoever runs the server for a share per project (`runner.maxActivePerProject`,
   [deployment](deployment.md)): without it one customer's burst can take every agent slot.

## The customer

**Add a customer** asks for the app, the customer's name, a short name (in the address; it cannot be changed),
your own reference, the language, the time zone, the app's settings, who of your team may read this customer,
and optionally the first person to invite. It makes, at once, a **confidential project** for this customer,
with the app's workflows pinned to the installed version. Only the people you name on its team, and the app's
own people, read its work. If you name nobody, you are its owner.

## Its connectors

The customer's page lists **What is missing**, each with the button that fixes it.

- **Create the connector** makes this customer's own instance of a server, reserved to its project under the
  name the workflows use. Then type its address and secrets on the connector's page.
- **Let it run once the person decided** sets an operation the app sends with to *after a person*. Read what it
  asks: the press of the app's person is then the only approval.
- A workflow that is turned off, a setting left empty, a role nobody answers for: each has its line.

The status is **Ready** when nothing is missing that stops the app (dictation and e-mail are not).

## A member's own app

An app whose needs say `as: person` is not installed for a customer: **Add a customer** does not list it. A member
installs it for themselves ([an app for oneself](apps.md#an-app-for-oneself)). Its page says only that it is one
person's app, what is missing, and lets you suspend or remove it. You invite nobody to it, take no copy of its data,
change nothing of it and read neither its work nor its settings. **Removing it erases its project**, unlike a
customer's removal. It takes no part in an update of the app. The member manages it in *My apps* and connects their
account themselves. To stop members installing apps, set `personal_apps` to `off` on the organisation.

## The first person

On the customer's page, **Invite**: an address and a role. The link is shown once: copy it, or show its QR
code, and tick the box to mail it too. It works **once, for seven days**. An address that already has access
gets no second link: remove the person and invite again. The person opens it on their phone and presses
**Open**; on an Android phone they may use [the application](app-phone.md), and any browser can put the app on
the home screen. Later they sign in with a six-digit code sent to their address. A session ends after 30 days
without use, and after 180 days at most.

## Before the first real message

Do this once per customer. Nothing else proves that a message leaves, and leaves from the right place.

1. **Ready**, and nothing under **To approve** in the list.
2. **Invite myself** on the customer's page, with the role that sends, and open the app. Your name then appears
   among its people, and stays there, marked as ended, after you leave.
3. Open a piece of work whose recipient is **your own** address or number, and press Send.
4. Check what arrived, its sender, and the mailbox's sent folder. In the console the action ends as delivered.
   **To approve** must still be empty: otherwise the message waits for you, and the customer believes it left.
5. With a phone that sends: check the SIM chosen, and that the person was told their operator's price.
6. Remove yourself under **People of the app**.

## An update

Install the new version of the plugin under **Library**, **Plugins**. Customers keep their version until moved,
from **Admin**, **Apps**, **Update customers**: choose the version, **See what would change**, then update.
The community edition moves one customer at a time, from its row; moving several in one pass, a few first,
needs an edition with `app_fleet`. A customer whose workflow, schedule or trigger somebody edited by hand is
not moved and nothing of theirs is overwritten: put the change in the plugin, or remove it. **Go back** is the
same move to the earlier version.

**Work already open ends on the workflow it began with, but its later agent steps run the new agents.** Do not
change what an agent must produce in a way the old workflow cannot take.

## Export and departure

- **Export**: on the customer's page, **Export this customer's data**, then **Download**. A ZIP kept seven days,
  with work items and decisions, messages, what was sent, documents, the project's own knowledge and memory,
  the app's discussions, settings and people. It holds no agent, prompt, run, cost, connector, secret or
  journal of the platform, and nothing produced from a restricted knowledge base. Download it while signed in:
  an API token cannot.
- **Suspend** closes the app to its people at once; phones stop reporting. Work already running goes on.
- **Remove this customer** ends every access, session, phone and notification of the app, deletes its uploads,
  exports and the project's own knowledge bases (export first), and keeps the project with its work and
  reserved connectors.
- **Erase**: archive the project, then in its settings, **Danger zone**, **Delete for good**, and type its short
  name. Work, files, discussions, reserved connectors and the accounts of app people who are nothing else here
  are deleted; the name is never used again. It does **not** delete the journal or the cost lines, the memory
  service's space, the closed histories of the workflow engine, the backups of whoever runs the server, or
  anything in the customer's mailbox or on their phone. The answer lists what is left outside.

The same gestures by the API, all under `/api/v1/orgs/{org}`:

| Request | Does |
|:--|:--|
| `POST /apps` | adds a customer (header `Idempotency-Key`) |
| `GET /apps/{app}` | the customer, with what is missing |
| `POST /apps/{app}/invitations` | invites a person |
| `DELETE /apps/{app}/people/{id}` | ends a person's access |
| `POST /app-rollouts` | moves customers to a version (`dry_run` changes nothing) |
| `POST /apps/{app}/exports` | prepares an export |
| `PATCH /apps/{app}` | changes, suspends or resumes |
| `DELETE /apps/{app}` | removes the customer |

## Data protection, to give to your customer

*This says what the software does. It is not legal advice: who is controller or processor, the legal basis,
the notices to the people who write or call, and the contracts with the providers below are yours and your
customer's to settle.*

**Who reads what**

- **The people of the app** read what their screens show for their role. Their **account** screen names who
  of your organisation can read their data, who else has, or had, access to the app, and who asked for a copy
  of their data, with the day.
- **Your people with a role on the customer's project** read everything in it, in the console.
- **Your organisation's administrators** can reach a customer's data without such a role, by three roads:
  - **exporting it**. The customer reads who asked, and when, on the account screen. Who then downloaded the
    file is in your organisation's journal, which the customer does not read;
  - **giving themselves a role** on the project. Their name is on the account screen while they hold a role
    (administrators are named there in any case); the role given and taken back is in your journal;
  - **inviting an address** as a person of the app. The customer sees that name on the account screen, also
    after the access ends.

  They also read, for every customer, its name, settings, people and figures of use, and they choose the
  agents and connectors that handle its data.
- **Whoever runs the server** can read all of it, in the database, the files and the backups. No screen and no
  journal of the platform shows that to the customer.
- **Outside parties** receive what you connect: the model provider, the text each agent step reads (a dictated
  recording goes to the transcription model); the mail provider, the mail; the phone operator, the text
  messages; a web search service, the queries of an agent allowed to search. A notification says how many
  things wait, not what.

**Where it is kept, and how long**

| What | Where | How long |
|:--|:--|:--|
| work, messages, decisions, documents, knowledge | the platform's database, file store, memory service and workflow history | until the project is erased; nothing of it expires by itself |
| discussions with the app's assistant | the database | 30 days, or what the assistant declares |
| the journal of who did what | the database | kept, unless whoever runs the server sets a retention |
| a photo sent and not used | the file store | one hour |
| an export | the file store | seven days |
| invitations, codes, sessions | the database | 7 days, 10 minutes, 30 days without use (180 at most) |
| on an Android phone | a sealed file of the application | [app-phone](app-phone.md#what-leaves-the-phone-and-what-does-not) |

Backups and server logs follow the rules of whoever runs the server.

**How to leave**: ask for the export, then the erasure above. Each person can end their own sessions on the
account screen. A person who texted or called the business is in its records: ask the business.

## Limits to know before you sell

- **Two apps switched on for messages or calls on the same phone each receive them all.** One phone, one
  business, unless both should see everything.
- **Messages from personal contacts leave the phone** like any other once the person agreed, unless the number
  is on their *Never send* list. Codes and short numbers stay, by a rule of thumb that misses some
  ([android](android.md#messages-and-missed-calls-direct-build)).
- **A text message waits for the phone up to 24 hours** (`within_hours`, 2 to 24). No phone takes it in the
  last hour: it failed. A phone that took it and did not say leaves it in doubt, and it is never sent again.
- **A mail's sender is not verified.** SPF, DKIM and DMARC are not checked: anyone can write under another
  address, and a message of one address on one thread joins that open work. Read before you send.
- **One address may open or complete 30 pieces of work an hour by mail**; the rest stay in the mailbox. A
  website form that mails everything from one address meets this.
- **The sign-in forms are public and limited**: a link once, a code for ten minutes and five tries, three
  codes an hour per person, 30 invitation mails an hour per customer.
- **An agent that both reads customer data and searches the web** can put that data in a query, and a
  stranger's message can ask it to. Do not give one agent both.
- **Daily and monthly caps**: a policy's daily cap is per project, so each customer has its own. In a
  discussion or a dictation of an app, an agent's daily and monthly caps count that customer's project only.
  The organisation's monthly cap counts everybody.
- **An update** moves agents under work already open (above).
- **`tranibor plugin validate` refuses a key with nothing after it**, which is what an unquoted comma inside
  `{ }` makes. A plugin written before may have to quote a text.
- **Nothing was proven on a real phone**: see [the phone application](app-phone.md#not-proven).
