# Apps: your first one

An **app** is a few screens a partner ships to a customer. The customer opens it on a phone, sees what waits,
changes a sentence, presses **Send**, dictates a request. They never see the console, and the API refuses them
everything but their app. You write it as data, one YAML file in a [plugin](plugins.md); there is no code to
write. This page is for who writes it; [setting up a customer](app-customer.md) is for who runs it, and
[the phone application](app-phone.md) says what a phone adds.

| Today | Reminders |
|:--|:--|
| ![The first screen of the example](assets/apps-today.png) | ![A card to send](assets/apps-reminders.png) |

*The example of this page, drawn by `tranibor app preview`. The data is invented.*

## See one in two commands

You need the [CLI](site/cli/install.md). No server and no account.

```sh
tranibor app example desk     # an empty folder: writes a small plugin, its app and example data
tranibor app preview desk     # opens it in your browser; save a file and it reloads
```

A file the platform would refuse is shown with its file and line. A decision moves the example work item in
memory only. `--role`, `--language fr` and `--width 360` change the view, `--no-open` leaves the browser alone. The
preview does not show conversations. Its example data fills every field but those of `write`; real work often
leaves some empty.

## The words

| Word | Is |
|:--|:--|
| **workflow** | the states a piece of work goes through, and who moves it from one to the next: a person, an agent or the platform |
| **work item** | one such piece of work: a request, a reminder |
| **template** | the workflows and the settings a customer's project is made from |
| **screen, block** | a tab of the app, and what is on it, from top to bottom |
| **effect** | what the platform does outside itself at a step, once: send a mail, a text message |
| **connector** | an account at an outside service (a mailbox), kept by the platform for one customer |

A screen changes nothing by itself. A person can do **three things**: take a decision a workflow waits for,
start a workflow, or talk to an assistant of the plugin. Anything else is a workflow to write.

## A whole app

In the short `{ }` form, put quotes around a text that holds a comma, a colon or a question mark. A key with
nothing after it is refused.

Copy these files into a folder, then validate and preview it. `tranibor app example desk --force` writes new
example data from your workflows (two work items in each state a block shows).

```sh
tranibor plugin validate desk
tranibor app preview desk
tranibor plugin pack desk -o desk-0.1.0.tar.gz
```

To publish it, see [Pack and index](plugins.md#pack-and-index).

```text
desk/
  plugin.yaml
  templates/desk/manifest.yaml
  templates/desk/workflows/request.yaml
  templates/desk/workflows/reminder.yaml
  apps/desk.yaml
  agents/helper.yaml          # only for a conversation
  assistants/helper.yaml      # only for a conversation
  pages/hello.html            # only for a page of your own
```

A file that `contents` does not name is not read, except a template's folder, and the icon and pages your app
names.

```yaml
# file: plugin.yaml
apiVersion: tranibor/v1
kind: Plugin
metadata:
  name: desk
  version: 0.1.0
  publisher: Your company
  license: Apache-2.0
  description: What waits for a small business, on a phone.
  core: ">=0.35.0"
requires:
  plugins: [{ name: mailbox, version: "^0" }]
  connectors: {}
contents:
  templates: [templates/desk]
  apps: [apps/desk.yaml]
  agents: [agents/helper.yaml]
  assistants: [assistants/helper.yaml]
```

```yaml
# file: templates/desk/manifest.yaml
apiVersion: tranibor/v1
kind: Template
metadata: { name: desk, version: 0.1.0, display: Desk, description: The project of one customer. }
requires: { connectors: {} }
defaults:
  workflows: [workflows/request.yaml, workflows/reminder.yaml]
  default_workflow: request
inputs:
  - { name: business_name, type: string, required: true }
steps: []
```

The template's `inputs` are what you fill in for each customer, under the same names as the app's `settings`.

```yaml
# file: templates/desk/workflows/request.yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: request
  version: 1
  inputs:
    type: object
    required: [name]
    properties:
      name: { type: string, title: Name }
      message: { type: string, title: What they need }
      visit_on: { type: string, format: date, title: Day of the visit }
actors:
  owner: { type: human, group: owner }
states:
  open: { display: Open, kind: wait }
  done: { display: Done, terminal: true }
transitions:
  - { id: t-done, from: open, to: done, by: owner }
```

A workflow has `actors` (who moves the work: a `human` of a `group`, an `agent`, or the `system`), `states` and
`transitions` (`from`, `to`, `by` an actor). A work item begins in the **first state listed**. `kind: wait`
marks a state that waits for a person, `terminal: true` an end. `metadata.inputs` declares the **fields** of a
work item: a card, a filter and a form can name only a declared field. More in [usage](usage.md).

The reminder below also sends. Its `t-send` is a person's: its `task.form` is what they may correct, and it
leads to a state where the platform (`by: platform`) acts. `on_fail` says where the work goes when that fails:
here back to the person at once, never a second try by itself.

```yaml
# file: templates/desk/workflows/reminder.yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: reminder
  version: 1
  inputs:
    type: object
    required: [client]
    properties:
      client: { type: string, title: Client }
      email: { type: string, title: E-mail }
      amount: { type: number, title: Amount }
      due_on: { type: string, format: date, title: Due on }
      message: { type: string, title: Message }
actors:
  owner: { type: human, group: owner }
  platform: { type: system }
states:
  drafted: { display: To send, kind: wait }
  sending: { display: Sending }
  sent: { display: Sent, terminal: true }
  dropped: { display: Dropped, terminal: true, outcome: cancelled }
transitions:
  - id: t-send
    from: drafted
    to: sending
    by: owner
    task:
      form:
        type: object
        required: [email, message]
        properties:
          email: { type: string, title: E-mail }
          message: { type: string, title: Message }
  - { id: t-drop, from: drafted, to: dropped, by: owner }
  - id: t-deliver
    from: sending
    to: sent
    by: platform
    on_fail: { to: drafted, max_attempts: 1, escalate_to: drafted }
    action:
      kind: mail.send
      title: "Reminder to {{ fields.client }}"
      params:
        to: "{{ fields.email }}"
        text: "{{ fields.message }}"
      effects:
        - effect: connector.call
          with:
            connector: mailbox
            operation: send_message
            arguments: { to: "{{ params.to }}", subject: Reminder, text: "{{ params.text }}" }
```

The app: every block type, once.

```yaml
# file: apps/desk.yaml
apiVersion: tranibor/v1
kind: App
metadata: { name: desk, display: Desk, description: What waits for you., language: en, currency: EUR }
template: desk
settings:
  type: object
  required: [business_name]
  properties:
    business_name: { type: string, title: Name of the business }
roles:
  owner: { display: Owner, answers_for: [owner] }
needs:
  connectors:
    - name: mailbox
      server: plugin:mailbox/mailbox
      operations: [send_message]
      why: Sends the message you approve
screens:
  - id: today
    title: Today
    icon: sun
    blocks:
      # text
      - { id: hello, type: text, text: "Good day, **{settings.business_name}**." }
      # total
      - id: money
        type: total
        title: Waiting to be sent
        source: { workflow: reminder, states: [drafted] }
        value: { count: false, sum: fields.amount, format: money }
        opens: reminders
      # list
      - id: requests
        type: list
        title: Requests
        empty: Nothing waits for you.
        source: { workflow: request, open: true, sort: { by: item.created_at, descending: true } }
        card: { title: "{fields.name}", text: fields.message }
      # agenda
      - id: visits
        type: agenda
        title: Coming visits
        empty: Nothing planned.
        source:
          workflow: request
          open: true
          where: [{ field: fields.visit_on, is: coming }]
        date: fields.visit_on
        card: { title: "{fields.name}" }
      # start
      - id: new
        type: start
        title: New request
        start:
          workflow: request
          label: Add
          title: "Request from {fields.name}"
          fields: [name, message, visit_on]
          dictate: message
  - id: reminders
    title: Reminders
    icon: euro
    page: pages/hello.html
    blocks:
      # decisions
      - id: to-send
        type: decisions
        empty: Nothing to send.
        source: { workflow: reminder, states: [drafted], sort: { by: fields.due_on } }
        card:
          title: "{fields.client}"
          amount: fields.amount
          date: fields.due_on
          text: fields.message
        choices:
          - id: send
            label: Send
            transition: t-send
            tone: primary
            edit:
              - { field: email }
              - field: message
                write: "Hello {fields.client}, your invoice of {fields.due_on} is still open."
            done: On its way
          - { id: drop, label: Not this time, transition: t-drop }
  - id: ask
    title: Ask
    icon: help
    blocks:
      # conversation
      - { id: ask, type: conversation, assistant: helper }
```

### What each block takes

Every block takes `id`, `type`, `title`, `help` (one sentence under the heading) and `empty` (said when there is
nothing). No other key is accepted than these and the ones of its type.

| Type | Shows | Takes |
|:--|:--|:--|
| `text` | words: Markdown without HTML or images, `{settings.x}` replaced | `text` |
| `total` | one figure: a count, or the sum of a field | `source`, `value`, `opens` |
| `decisions` | cards with buttons | `source`, `card`, `choices`, `all_at_once` |
| `list` | cards to read, 20 at a time | `source`, `card`, `opens` |
| `agenda` | cards by day | `source`, `card`, `date`, `opens` |
| `start` | a form that opens a work item | `start` |
| `conversation` | a discussion with an assistant | `assistant` |

- **`source`** says which work items: `workflow`, then any of `states`, `open` (not ended), `since_days`,
  `where` (at most 4 conditions, all met; `is` is `set`, `unset`, `equals`, `past`, `today` or `coming`, the last
  three against the customer's day: `past` and `coming` leave today out) and `sort: { by, descending }`.
- **A reference** is `fields.x`, `outputs.x` (something a step of the workflow writes) or `item.key`, `title`,
  `state`, `created_at`, `updated_at`, `closed_at`. It is never an expression. **Inside a sentence**, that is in a
  `title`, a `subtitle` or `write`, put it in braces: `"Request from {fields.name}"`. **Alone** (`text`, `date`,
  `amount`, `from`), write it bare: `fields.name`.
- **`value`** of a total: `{ count: true }`, or `{ count: false, sum: fields.amount, format: money }`.
- **A card** shows `title` and, if you say so, `subtitle`, `amount`, `date`, `text`, `phone`, `email`, `lines`
  (label, value, format), `documents` (files the workflow wrote), `photos` and `badges` (a word and a tone for
  a state). Nothing else of the work item reaches the phone. A card with nothing to press says that it is being
  handled, done or stopped; to show the name of a state, give it a badge.
- **A choice** is `id`, `label`, `transition` (a person's transition that leaves a state the block shows) and,
  if you want, `tone` (`primary`, `quiet`, `danger`), `confirm`, `done` and `edit`: the fields of the task's form
  the person may change. A field the form requires must be in `edit`, or have a `default` in the form. Four
  choices at most.
- **A message already written.** The person finds in the form what the work item holds in the field of that
  name; when it holds nothing, what `edit` says, one of the two: `from: outputs.draft`, what an agent of the
  workflow wrote, or `write: "Hello {fields.name}, …"`, your own words, with no model and no cost. In `write` a
  day is written out, a missing value leaves a gap, and `texts` translates the whole sentence. A `default` in the
  workflow's form is given as it is, so it takes no braces. `format: multiline` on a field of the form always
  draws it on several lines; a long text gets them by itself.
- `all_at_once: true` offers the first one for every card shown, after one confirmation that lists them.
- **`start`** takes `workflow`, `label`, `title`, `fields` (the workflow's inputs to ask for; every required
  one must be there), `dictate` (the field the microphone fills), `photos` (up to 10; the workflow must take
  files: `metadata.attachments: { accept: [jpeg, png], max: 10 }`) and `done`.
- **A screen** takes `id`, `title`, `icon`, `roles` (who sees it; absent: everybody), `tab: false` (reached
  from another screen only) and `page`. 12 screens and 12 blocks a screen at most.
- **Icons:** `home`, `sun`, `inbox`, `send`, `check`, `list`, `calendar`, `file`, `euro`, `phone`, `message`,
  `mic`, `camera`, `users`, `chart`, `help`, `settings`. **Formats:** `text`, `number`, `money`, `date`,
  `datetime`, `phone`, `email`.

The keys are all in [`app.schema.json`](../packages/contracts/schemas/app.schema.json).

### Who decides, and what leaves

A person of the app has **one role**. `answers_for` names the groups of your workflows' human actors that the
role stands for, in this customer's project only.

A message leaves when a person presses a button whose transition leads **directly** to a state from which the
platform acts. Their press is the approval, once, for what they saw. For it to work:

1. list the connector and the operation under `needs.connectors[].operations`;
2. no agent of the plugin has that operation among its tools;
3. show the person what the message will hold: on the card, or in the form of the choice.

By any other way into that state (a retry, a timeout, an agent, a workflow somebody changed), the message
waits for your approval in the console, and the customer believes it left. `validate` refuses or warns of the
drawings it can tell; **read its warnings**, then do
[the check before the first real message](app-customer.md#before-the-first-real-message) for each customer.
The `mailbox` connector of the example comes from the `mailbox` plugin of the agents repository. `validate` and
`preview` do not look for it; an organisation installs it before your app. A text message from the person's own
phone is the effect `phone.message` ([how it behaves](plugins.md#apps)).

### An app for oneself

A member can use an app with **their own** mailbox and calendar. Say it on each need:

```text
# in the app's file, under `needs`
connectors:
  - name: mailbox
    server: "plugin:mailbox/mailbox"
    as: person
    reads: [list_messages, read_message]
    operations: [draft_reply, send_reply]
    unshown: { draft_reply: [message_id], send_reply: [message_id] }
```

The connector is the organisation's, one that answers a person only. Each member installs the app for themselves
(`POST /orgs/{org}/personal-apps` with `plugin`, `app` and `slug`), in a confidential project that only they read, and
connects their own account. In the console: *My apps*, in the account menu. The rules are in
[ADR 0401](adr/0401-an-app-a-member-installs-for-themselves-works-with-their-own-account.md):

- the app has one role, no `phone`, and its template has no schedule and no trigger;
- an agent reads with the account only in work the person started from a `start` block;
- a press sends only what the person saw. Each argument of the call is a constant, the platform's key, or
  `{{ params.x }}` where `x` is `"{{ fields.y }}"` and the card shows `y` or the choice edits it. Nothing is mixed
  with words or filtered. `unshown` lists arguments ending in `_id` that are one field and are not shown: your
  connector must check them against what was (`send_reply` takes `to` too, and refuses another sender);
- the app reaches the connectors and operations of its `needs` and nothing else. Its only effect is
  `connector.call`, to them; no `publish`. A need without `as: person` lists its `reads` too, and its writes also wait
  for the person's press.

A newer version of your plugin moves no personal app by itself: each person sees what it asks more and accepts it.
They manage their app (settings, export, removal, which erases its project) and open it on their phone with a link
that works once. An organisation can turn personal apps off (`personal_apps: off`).

### A conversation

The `ask` screen needs an assistant of the plugin, and the assistant an agent that runs as a `prompt` agent:
a model and its instructions, with no machine of its own.

```yaml
# file: agents/helper.yaml
catalogue:
  version: 1
  role: helper
  summary: Answers the owner's questions about their own work.
agent:
  slug: helper
  display_name: Helper
  description: Answers questions about what waits and what was done.
  spec:
    runtime: { kind: prompt }
    model: profile:standard      # the platform's choice for everyday work; a customer's organisation decides which
    instructions: |
      Answer the question from the cards and documents you can read. Say so when you do not know.
```

```yaml
# file: assistants/helper.yaml
apiVersion: tranibor/v1
kind: Assistant
metadata: { name: helper, display_name: Helper, description: Questions about your work. }
agent: helper
```

In an app, whatever the agent is granted, the assistant only reads this customer's knowledge bases and
the connectors made for them, shows cards the person's role may open, and searches the web only if the agent
names it. It sends nothing, starts nothing and decides nothing.

## The phone, notifications, another language

Add any of these top-level keys to the app's file.

```yaml
# app
phone:                     # what the phone application may report or send, once the person agreed on it
  messages:
    workflow: request
    fields: { name: name, message: text }     # workflow input: number, name, text, at or kind
  missed_calls:
    workflow: request
    fields: { name: name }
  sends: false             # true: a workflow may use the effect phone.message
notifications:
  summary_at: "07:30"      # one message a day when something waits, instead of one per decision
texts:
  fr:                      # keyed by the text as written: headings, buttons, `write`, badges, a form's titles
    Today: Aujourd'hui
    Reminders: Relances
    Send: Envoyer
```

A card's own `title` and `subtitle` are not translated: they hold what the work item says.

`needs: { features: [transcription] }` makes a customer's check list say when no dictation model is chosen.
`when_open: append` (the default) adds a second message from the same number to the work item still open. An
`icon` under `metadata` (a square PNG of 512 pixels or more) is what the phone's home screen shows. A field of
`settings` that holds a secret is refused: ask for a connector in `needs`.

## A page of your own

A screen with `page:` is drawn by one HTML file of yours, which gets **that screen's blocks** and nothing
else. It reaches no server, and a button it asks for is confirmed on a sheet of the platform: two presses
where a drawn block takes one. Where pages do not run, the platform draws the same blocks. It cannot take
photos or dictate (a `start` block can).

```html
<!-- file: pages/hello.html -->
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Reminders</title>
  <style>body { font-family: var(--g-font-sans, sans-serif); margin: 1rem; }</style>
</head>
<body>
  <ul id="list"></ul>
  <script src="/libs/app-1.0.0.js"></script>
  <script>
    const list = document.getElementById("list");
    async function draw() {
      const { cards } = await App.block("to-send");
      list.replaceChildren();
      for (const card of cards) {
        const row = list.appendChild(document.createElement("li"));
        // textContent, never innerHTML: a card's words may be a stranger's.
        row.textContent = card.title + " ";
        const send = card.choices.find((choice) => choice.id === "send");
        if (!send) continue;
        const button = row.appendChild(document.createElement("button"));
        button.textContent = send.label;
        button.addEventListener("click", () => App.decide("to-send", card.item, "send", send.values).then(draw, () => {}));
      }
    }
    App.ready.then((app) => { if (app.available) { App.onChange(draw); draw(); } });
  </script>
</body>
</html>
```

The whole list of calls (`App.block`, `App.decide`, `App.start`, `App.open`, `App.file`, `App.format`,
`App.onChange`), what the validator refuses and how to read what the browser blocks:
[plugins](plugins.md#what-a-page-asks-its-shell-for).

## What an app cannot do

- There is no visual editor of screens, and no free query, chart or export block. A chart is a page of yours to
  draw from a `list`.
- It writes nothing but the three things above. It shows nothing a card does not declare.
- It does not work without a network: it says so and shows what it last read.
- It has no passkey: a person joins by a link, then signs in with a code sent by e-mail.
- A browser, an iPhone included, reads no text message and no call. A personal WhatsApp account is not read.
- A page of yours reaches no address, loads no script of another origin and keeps the platform's confirmation.
