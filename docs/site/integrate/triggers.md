---
title: Open work items from another system (HTTP triggers)
description: Let a monitoring tool, a form or any system that can only send JSON open work items in a workflow, with its own token.
sidebar_position: 3
---

# Open work items from another system (HTTP triggers)

Your error tracker raises an alert on `billing-api`; you want a work item opened in the
`ship-a-change` workflow, with the alert's details, without anyone copying it by hand. The error
tracker cannot speak A2A, but it can POST JSON to a URL. An **HTTP trigger** turns that JSON into a
work item.

**What you will be able to do:** declare a trigger, map the sender's JSON to a work item's title,
description, labels and fields, mint the trigger's token, give the URL to the sender, and know what
each answer means.

**Before you start:**

- a project whose tracker is Tranibor's own (the internal tracker): a trigger does not open issues in
  an external tracker;
- the right to change the project's connectors, to mint the token;
- a workflow to open the work items in (here `ship-a-change`, whose `metadata.inputs` require a
  `ticket` field).

A trigger has its own token and no person behind it. It answers with the work item's id and reports
nothing afterwards: to follow the work, use [A2A](a2a.md) or the [REST API](rest.md).

## 1. Declare the trigger

Open the project, then **Settings › Connections**, card **Triggers**, and choose **Add a trigger**.

If you have a message the sender really sends, paste it under *Start from an example*: every field
below then offers its values, and the title is shown as a call would render it. The example stays in
the page; it is never saved. Fill the form, then **Save the trigger**:

| Field | What it does | In this example |
| --- | --- | --- |
| *Name* | the trigger's name, in its URL: lower-case letters, digits and `-`; it cannot be changed afterwards | `error-alert` |
| *Workflow to start* | the workflow to open it in; otherwise the project's routing chooses, then its default | `ship-a-change` |
| *Called by* | another tool through a URL, or a chat connector of the organisation (shown when there is one) | another tool |
| *Work item title* | the title; `{/pointer}` is replaced by the value at that place of the message | `Fix: {/title}` |
| *Description* | the same, for the work item's description | `Seen in {/culprit}. Details: {/url}` |
| *One work item per…* | where the sender's own id is: while a work item opened with that id is open, another call with it opens nothing | `/id` |
| *Labels* | labels, with the same placeholders; `trigger:<name>` is always added first | `bug`, `{/level}` |
| *Work item fields* | which field takes which value; it keeps its JSON type and is checked by the workflow's `metadata.inputs`; a missing value is left out. The form says which required fields are not filled | `ticket` from `/issue_key`, `priority` from `/priority` |
| *Conditions* | the call opens something only when every condition holds | `/level` is one of `error`, `fatal` |
| *Security and person in charge* | a token or a signature, see [Signed calls](#signed-calls); the member each work item is offered to | a token |

A place in the message is a JSON pointer: `/issue/id` is the `id` inside `issue`.

The trigger is part of the project's configuration, under `triggers`. The same one, written through
the API:

```json
[
  {
    "name": "error-alert",
    "title": "Fix: {/title}",
    "body": "Seen in {/culprit}. Details: {/url}",
    "key": "/id",
    "labels": ["bug", "{/level}"],
    "fields": { "ticket": "/issue_key", "priority": "/priority" },
    "workflow": "ship-a-change",
    "when": { "/level": ["error", "fatal"] }
  }
]
```

A placeholder whose value is missing renders as nothing; a number or an object renders as JSON.

## 2. Mint its token

On the trigger's line, choose **Create the token**. The token (it starts with `chtrg_`) is shown once:
*Shown once: copy it now. The previous token no longer works.* **Replace the token** mints another.

The line also shows the URL to call:

```text
POST https://tranibor.example.com/api/v1/webhooks/triggers/acme/billing-api/error-alert
```

## 3. Give the URL and the token to the sender

In the sender's webhook settings, set the URL, the method `POST`, the header
`Authorization: Bearer chtrg_...` and the content type `application/json`. A sender that cannot set a
header may send `X-Tranibor-Token: chtrg_...` or add `?token=chtrg_...` to the URL instead.

Try it from a terminal:

```shell
curl -s -X POST "https://tranibor.example.com/api/v1/webhooks/triggers/acme/billing-api/error-alert" \
  -H "Authorization: Bearer $TRIGGER_TOKEN" -H 'Content-Type: application/json' -d '{
  "id": "4f1c9e2a",
  "issue_key": "ERR-311",
  "title": "ZeroDivisionError in invoice totals",
  "culprit": "billing/invoices.py in total_with_vat",
  "url": "https://errors.example.com/issues/4f1c9e2a",
  "level": "error",
  "priority": "high"
}'
```

You can also fire it from the console, under *Try it*: one field per value the trigger reads, or a whole
message pasted, then **Fire**. The same mapping applies, and a real work item opens.

**What you should see:** HTTP `202`, and the work item's id:

```json
{
  "accepted": true,
  "duplicate": false,
  "outcome": "created_work_item",
  "work_item_id": "0b7e6a1c-43f8-7d2a-9c55-1e2f3a4b5c6d",
  "work_item_key": "BIL-13",
  "workflow": "ship-a-change"
}
```

The work item is titled *Fix: ZeroDivisionError in invoice totals*, labelled `trigger:error-alert`,
`bug` and `error`, with the fields `ticket: ERR-311` and `priority: high`.

## Keep what a second call says

With `when_open: append`, a call for a `key` whose work item is open keeps its title and body on that work
item as a message (4,000 characters at most; past 200, the first 100 and the last 100 are kept). The next step
that starts reads the last twenty as data, after the work item's own text, and the injection guard reads them
too. The work item's page shows them under the comments. A running step is not interrupted and the workflow is
told nothing. A call that brings an ended work item back keeps its message as well. The default, `ignore`,
keeps nothing.

## Read a mailbox

A trigger whose `connector` is a mailbox (an instance of a server that declares `messages`) has no URL: the
platform reads the mailbox once a minute and takes each new message as a call.

```json
[
  {
    "name": "mail",
    "connector": "desk-mail",
    "title": "{/subject}",
    "body": "{/text}",
    "when_open": "append",
    "workflow": "request"
  }
]
```

`desk-mail` is the connector reserved to this project. An empty description takes the message's text. Without
`when_open: append`, an answer to an open request is not kept. A mail's work item is its thread's: `key` is not
read.

A message offers `subject`, `text`, `from.email`, `from.name`, `to`, `at`, `message_id` and `thread_id`.

- The connector is reserved to the project, and its three reads are `allowed` there. Otherwise nothing is read
  and the connector says why. The project keeps the internal tracker.
- The first pass reads nothing old. When the mailbox numbers its messages again, reading starts from its end,
  and the connector and the received events say that messages may have been missed.
- An answer joins its request when it names the same thread and comes from the same address. From another
  address it opens a work item of its own.
- Automatic answers and the mailbox's own messages are not taken. One address is taken 30 times an hour, and
  past 200 messages an hour the mailbox waits.
- Attachments become files of the work item, by the checks of handed files (25 MiB a message). One that is
  refused is named on the work item. A mail never replaces a file already there.
- A mailbox that refuses the platform, or cannot be reached for fifteen minutes, marks its connector, tells the
  administrators and the person who declared it once, and is read every fifteen minutes until it answers.

The platform does not check who really sent a mail: what comes from outside is read by agents as data.

## What each answer means

| `outcome` | When | What happened |
| --- | --- | --- |
| `created_work_item` | a new call | a work item was opened and started |
| `already_open` | a call whose `key` names a work item still open | nothing new; the answer names that work item |
| `appended` | the same, when the trigger says `when_open: append` | what the call says is kept on that work item |
| `reopened` | a call whose `key` names a work item that has ended | the same work item starts again |
| `ignored` | the payload does not match `when` | nothing was opened |

A delivery sent twice (the same `Idempotency-Key` header, or without one the same body) answers
`"duplicate": true` and starts nothing. Every call, refused ones included, appears in the project's
**Received events**, without the payload's text.

| HTTP | Why | Fix |
| --- | --- | --- |
| `202` | accepted, including `ignored` and duplicates | nothing |
| `401` | an invalid token, or a missing or wrong signature | mint the token again and update the sender |
| `404` | no such organisation, project or trigger, or the trigger has no token yet | check the URL, mint the token |
| `409` | the project's tracker is external | triggers open work items in the internal tracker only |
| `413` | a body larger than 256 KiB | send less |
| `422` | not a JSON object, no text or number at `key`, or fields the workflow refuses (the answer lists them) | fix the mapping or the payload |
| `429` | too many calls from one address (600 a minute by default) | wait for `Retry-After` |

## Signed calls

With *A signature of the message* (`"auth": "signature"`), the trigger takes no bearer token: each call carries
`X-Tranibor-Signature: sha256=<HMAC-SHA256 of the body>`, in hex or base64, computed with the trigger's
**signing secret** (it starts with `chsig_`), shown once with the token when you mint it. Use it for
senders that sign their webhooks, such as many monitoring and ticketing tools.

## Other ways work starts

- **From your tracker:** an issue labelled `agent-ready` starts in Tranibor; *start rules* start other
  items, for instance a Jira bug of a given type or an issue carrying two labels. They are edited
  in the card below, **Automatic start from the tracker**
  ([usage reference](../../usage.md#tracker-items-that-start-without-agent-ready)).
- **On a schedule:** a project can open a work item on a cron schedule, for a weekly dependency
  update or a nightly check ([usage reference](../../usage.md#work-items-on-a-schedule)).

## Go further

- [Start a workflow over A2A](a2a.md), when the caller wants to follow the work and read its result.
- The design decision:
  [ADR 0113](../../adr/0113-a-workflow-starts-from-a-trigger.md).
