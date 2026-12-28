---
title: Automations
description: Turn a report an assistant made into an automation, run it by hand or on a schedule, and, for administrators, see and suspend what runs.
sidebar_position: 11
---

# Automations

An **automation** is a report, a table or another file that an assistant made with a script. A script is a short
program. Because the file was made by a script, it can be made again: by hand, or on a schedule. Each time, the
script reads the sources as they are now.

For example, you ask once for a list of the open requests of your team. After that, you get a new one every Monday.

You do not need to read or write the script.

**What you will be able to do**

- Create an automation from a discussion, and find it again.
- Run it, schedule it, and agree to what it reads in your name.
- Understand why a schedule refuses a source, and who to ask.
- Share what it makes, and confirm what it wants to write.
- For administrators: see what runs, limit it and suspend it.

## Before you start

- Your organisation has turned automations on. If it has not, Ask tells you. A script that reads only the files of
  the discussion still runs.
- You may use Ask, or the assistant that makes the file.
- The sources you want to read are connected to Ask. Some ask you to connect your own account first.

## Create an automation

1. In a discussion with **Ask**, say what you want and from which sources. For example: "Make a report of the open
   requests of my team. I want to run it every week."
2. Ask reads the sources in the discussion first, so that it can write the script from real answers.
3. A card appears, marked **Needs your OK**. Read it: **Reads** names the sources and what is read from each,
   **Form** lists the values you can change later, and **Show the script** opens the script.
4. Press **Confirm**, or **Cancel**. Nothing is made until you confirm.
5. When it is ready, the discussion shows each file that was made. It is kept: you find it on **Artifacts**.

A text that the assistant wrote directly in its answer is not an automation. Its page cannot run it again. Ask for
the report to be made with a script.

To change what an automation does, say so in the discussion that made it, for example "leave out the closed
requests". Confirm the new card.

## Find your automations

- Open **Artifacts**, then the **Automations** tab. It lists what you have scheduled, with **When**, **Next run**,
  **Last run** and **To do**. **To do** says what waits for you, such as an agreement to renew.
- On the home page, the **Automations** block shows up to five of them, those that wait for you first. It appears
  only when you have one.
- An artifact that you have not scheduled yet is on the **Mine** tab.

Press a title to open the artifact's page. The section **Automation** is there. It is called **Recipe** when the
script reads no source.

## Run it and schedule it

Press **Run it now** to make a new version. You can change the values of the form under **Parameters**, then press
**Save the values**. The next run uses them.

To run it on a schedule:

1. On the artifact's page, under **Schedule**, fill in **When it runs**: **Repeats**, the days, the time under
   **At**, and the **Time zone**. A schedule runs at most once an hour.
2. Choose **Revision it runs**. A revision is one version of the script. Choose **The newest revision, each time**
   to follow your changes, or one revision to stay on it.
3. Press **Set the schedule**.

To change it, press **Save the schedule**.

### Pause it, or remove its schedule

- **To pause it and keep its schedule**, open **My space**, then **Runs in my name**, and press **Pause** on its
  row. Nothing starts until you press **Resume**, in the same place. A run missed in between is not made up. While
  it is paused, its discussion is kept: the retention period of your organisation does not delete it. See
  [What runs in your name](my-space.md#what-runs-in-your-name).
- **To remove the schedule**, press **Remove the schedule** on the artifact's page. The artifact and its versions
  stay, and you can still press **Run it now**.

### What a scheduled run may do

A scheduled run acts as you, with your rights at that moment. It reads the files of the discussion as they are then.
So do not delete the discussion: the automation could not run any more. While the schedule is on or paused, the
discussion is not deleted by the retention period of your organisation. Once you remove the schedule, the retention
period applies again.

## Agree to the reads made in your name

A schedule runs when you are away. To read a source as you, it needs your agreement. The page shows it under **As
whom a scheduled run reads**: for each source, whether it is read in your name or with the source's own account.

1. Read the list.
2. Press **Agree to the reads in my name**. Your sign-in service may ask you to agree there too. You then come back
   to the page.

The agreement covers reads only, never writes. Without it, a scheduled run does not start: the schedule stops, and
you are told. Agree, then press **Save the schedule** to start it again.

### When the agreement ends

It ends at the first of these:

- its end date, at most 90 days after you agreed (your installation may set less);
- the end of your session at your sign-in service, when that comes first. The page then says "your identity
  provider ends the session then";
- the day you press **Revoke the agreement**.

The page shows the date. It can also stop holding before that date, for example if you no longer belong to the
people who may use the assistant. The page then shows **Does not hold**, with the reason.

While the schedule is on, you are told before the agreement ends. Press **Renew the agreement** while it still
holds: the schedule stays as it is. After it has ended, agree again, then save the schedule.

A new version of the script that reads more than you agreed to asks for a new agreement.

## Why a schedule refuses a read that works in Ask

In Ask, or when you press **Run it now**, you are there. A schedule runs with nobody there. So a scheduled run is
also held to these two rules:

| What the page says about a read | What it means | Who to ask |
| :-- | :-- | :-- |
| your organisation's policy forbids it | the organisation does not allow this read | an administrator of your organisation |
| an administrator keeps this connector off schedules | the source may be read while you are there, not on a schedule | an administrator of your organisation |

The page lists these reads under **Its schedule cannot make these reads**, and you cannot set the schedule until an
administrator allows them. You can still run it by hand. If a rule changes after you set the schedule, the schedule
stops and you are told. Once it is allowed, save the schedule again.

## What happens at each run

1. The script reads the sources and makes the file.
2. If the file changed, the artifact gets a **new version**. The versions before stay.
3. You are told that a scheduled run wrote a new version. The message gives a link to the page, not the content.
   You choose where you are told on your account page, under **Where I am told**.
4. Nothing is published by itself. If you [share the artifact](assistants.md#share-an-artifact), your readers keep
   the version you chose. Press **Publish version** to give them the new one. A reader sees when the version they
   read was made.

A run that fails, and a schedule that stops, are told to you too. The page lists every run under **Its runs**. A
schedule that stopped says why.

### Writes

A run never writes to a source by itself. It proposes its writes all together, as one batch.

1. Open the page, at **Its last batch of writes**. Read each line.
2. Press **Confirm the batch**, or **Refuse the batch**.

If you signed in more than 15 minutes ago, you are asked to sign in again. A batch waits for 7 days, then expires
and nothing is written.

## What an administrator can see

The administrators of your organisation see that your automation exists: your name, when it runs, which sources it
reads or proposes to write to, the state of your agreement, and how the last run ended. They never see its title,
your request, the script, the values of the form or any result.

They can **suspend** it, and must give a reason, which you read. While it is suspended, no scheduled run starts, and
you cannot change, pause or remove the schedule, here or through your assistant. You can still run it by hand. Only
an administrator can resume it.

## For administrators

### Turn automations on

Open **Admin › Automations** (`/admin/automations`). Under **Recipes may call connectors**, choose **Yes**, then
**Save**. It is **No** until you change it. With **No**, nothing that reads a source runs, and schedules stop.

### The two ways to a connector

An automation reaches a connector in one of two ways.

In the member's name, three locks must all be open before a schedule reads an operation:

1. the connector is opened to Ask;
2. the policy does not forbid the operation;
3. the connector is not kept off schedules.

The member's agreement comes on top. A connector that uses its own identity needs a grant instead.

**Read in the member's name.** The connector is opened to Ask, on **Admin › Ask** (`/admin/ask`). Automations
then read it with the member's own rights. On a schedule, the member must agree first. On **Admin › Automations**, the card
**Read in the member’s name** lists these connectors, with the reads that the policy forbids.

- The switch **Scheduled automations may read it** keeps a connector off schedules, or lets it back. Turning it off
  asks you to confirm: **Stop scheduled reads**. Ask and runs by hand do not change.
- To allow or forbid one operation, open the connector under **Connectors** and set its policy. See
  [Connectors](connectors.md#declare-an-organisation-connector). A forbidden read is never made by a schedule.

**Read in the connector's own identity.** This is for a connector that signs in with one account of the organisation.
Ask does not offer it. On the card **Read in the connector’s own identity**, you grant chosen read operations of it
to named members or groups.

1. Choose the connector and the operations. A write is never granted.
2. Under **Limit what it may be asked**, set a limit for each argument you want to restrict: **Exactly these
   values**, **Between a minimum and a maximum**, **Must be true** or **Must be false**. A call that leaves a
   limited argument out is refused. With **No limit**, the members may read all that the operation returns.
3. Give the members and groups, the end of the grant (**Expires**) and the reason (**Why**), then press **Grant**.

A grant is a decision about that operation: it holds on a schedule too. **Revoke** stops it at the next call.

### See and suspend what runs

The card **Scheduled automations** lists the schedules of all members. For each one: the owner, **When**, **Reads and
writes**, **Agreement**, **Next run**, **Last run**, and the reads a scheduled run cannot make. It never shows a
title or content.

- **Suspend** asks for a reason. The owner is told and reads it.
- **Resume** lets the schedule run again from its next time. Runs missed meanwhile are not made up.

### When your sign-in service ends sessions early

If your identity provider ends long sessions before 90 days, ask the people who run the platform to set
`TRANIBOR_OFFLINE_SESSION_MAX_DAYS`: see the [deployment guide](../../deployment.md).

## What can go wrong

| What you meet | What to do |
| :-- | :-- |
| "Automations are off in this organisation" | ask an administrator to turn them on |
| The artifact's page has no **Automation** section | the file was not made by a script: ask Ask to make it with one |
| "The discussion this artifact was made in was erased" | ask Ask to make it again, in a new discussion |
| **Connect the account** | connect your own account at the source, then try again |
| "It stopped by itself" | read the reason, fix it, then save the schedule |
| "Its last window started nothing" | read the reason; the schedule tries again at its next time |

## Go further

- [Assistants](assistants.md): discussions, artifacts, sharing and connected accounts.
- [Connectors](connectors.md): the sources your organisation connects.
