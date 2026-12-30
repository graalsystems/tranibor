---
title: Assistants
description: Find the assistants your organisation gives you, talk to them, check their sources, confirm what they want to write, and keep control of what they remember and do for you.
sidebar_position: 8
---

# Assistants

An **assistant** is an agent you talk to. Your organisation installs it for a group of people, and you
find it in the console. It answers from the sources it was given, and says where each answer comes
from. At `acme`, the billing team gives its people a billing assistant that answers questions about
invoices.

**What you will be able to do**

- Find the assistants you may talk to, and start a conversation.
- Read the citations under an answer, and rate it.
- Confirm or refuse a write the assistant proposes.
- See, correct, add to and export what the assistant remembers about you.
- Connect your own accounts, so the assistant reads your data and nobody else's.
- Subscribe to a task, and decide whether it may read for you while you are away.

## Before you start

- You belong to one of the **audience groups** the assistant was installed for. If you do not, the
  assistant is not in your list. Ask an organisation administrator.
- Nothing else. You do not need a project role.

## Find an assistant and talk to it

1. Open **Assistants** in the sidebar. Each card shows the assistant's name, what it does and a badge:
   `ready`, `incomplete` or `suspended`.
2. Press **Converse** on a `ready` assistant. The conversation opens in [My space](my-space.md): only you
   read it.
3. Type in **Message** and press **Send**. The answer streams in as it is written. Press **Cancel** to
   stop a turn; what the assistant already did stays in the journal.
4. To come back later, open **My conversations** (the page is titled **Conversations**). Each line shows
   the assistant, the number of turns, the cost and the last activity. Open one to continue it, or press
   **Delete** to remove it.

In a discussion's box:

- **Enter** sends, **Shift+Enter** starts a new line.
- While an answer is being written you can write the next question and press **Enter**: it waits above the box,
  one at most, and is sent when the answer ends. **Cancel** or **Edit** gives it back to the box. It also comes
  back to the box, unsent, when the answer fails, is stopped or asks for your decision.
- In an empty box, the **up arrow** brings back your last question; the down arrow or Escape, pressed right
  away, removes it.
- A long answer shows how long it has been running. You can leave the page: the answer continues.

A conversation left alone for a while goes idle. Your next message reopens it with its history.

**What you should see:** the answer, then under it a badge for each document the assistant used, written
as the document's title and version.

### Name an object

In **Message**, type `@` at the start or after a space. Before you type a letter, the list shows the projects,
tickets, artifacts, knowledge bases and discussions that changed last. Then type a few letters of a name.

1. Move with the arrows and choose with **Enter**, or press the line. The object is written as `@ACME-12` or
   `@"Project name"`, and the assistant is told which one you mean, not only its name.
2. To see one kind only, press it in the row above the list: projects, tickets, runs, workflows, artifacts, knowledge
   bases, documents, agents, assistants, skills, connectors, members, groups, discussions, automations, decisions,
   findings and plugins. **More** under a group does the same.
3. To look inside a project, a ticket or a knowledge base, press **Tab** or the right arrow on its line, or its arrow at
   the right. The left arrow goes back. The files of a project's repository are listed there, and only there.
4. **Escape** closes the list. Delete the words from the message and the object is no longer sent.

An archived project is not in the list until you type its name, and it comes last, marked **Archived**.

The list holds only what you may open: an object you cannot read is neither shown nor counted. A message names ten
objects at most. If one can no longer be read when you send, the message is refused and comes back to the box.

The assistant receives the name and the reference of the object, not its content. It opens the object with your rights
when it needs it, and the step under the answer says so.

### Start from a gesture or a skill

Type `/` as the first character of a message. The list shows a few lines of each group, and a row of filters above it
keeps one group whole:

- **My skills**, **Project skills** and **Organisation skills**: ways of doing something, written once. A skill stays in
  the message as `/release-notes-style`; what you write after it is your request, and Ask follows the skill for it.
- **Gestures**: research (switches **Research** on), ticket, document, summary, blocked, waiting, explain, changes,
  decision and skill. Except the first, each writes a sentence you complete. Nothing is sent until you send it.

As you type, the list keeps what your letters begin, the gestures first. Later in a message, after a space, `/` offers
the skills alone. If two skills have the same name, each line says whose it is. The message keeps the version of the
skill it used.

You do not have to name a skill. Ask, the house assistant, knows the name and the description of those you may use and
picks one when it fits: a step such as **Used the skill release-notes-style** says which. Your organisation can switch
this off; naming one still works.

A skill is text to follow. It gives the assistant no right and no tool, and every change is still a card you confirm.

**Keep a way of doing as a skill.** When an answer came out the way you like, choose the gesture **skill**, or ask "make
a skill of this". Ask shows a card with the whole text and when it will be used. Choose **Me only** or the project, then
**Confirm**. A discussion that read restricted content cannot keep one, because a skill travels to other discussions.
To write, change or share one yourself, see
[A skill for a project, or for you](../build/skills.md#a-skill-for-a-project-or-for-you).

### Ask how Tranibor works

Ask the assistant how to do something in Tranibor, or what one of its words means. It searches the documentation of the
version your organisation runs, reads the page, and cites it with a link. The documentation is in English; ask in your
own language, and the answer comes in that language.

The documentation says how Tranibor works, not how your organisation set it up. If no page covers your question, the
assistant should say so.

### Citations

The assistant is asked to cite what it uses from its knowledge. The badges under an answer name the
documents. A figure that comes from a source should carry its date. If an answer has neither, ask the
assistant where it comes from, and treat it as unchecked.

Some of an assistant's knowledge may be your organisation's own knowledge bases, which its owners pointed
it at. The assistant answers you from such a base only if you may read that base yourself: a colleague with
access to it may get a fuller answer than you. Ask the base's owners for access, not the assistant's.

### Documents Ask writes for you

**Ask**, the house assistant, can write a document when you ask for one: slides, a text document or a sheet of
tables. For example: "Write a three-slide presentation of our billing process". What it writes is an
**artifact** of yours: its text, kept version by version.

1. The artifact appears as a card under the answer. On a wide screen its preview opens by itself in a panel on the
   right, over the discussion, and your cursor stays in the message box.
2. Press the card to open the preview, or the arrow to download the file. **Close**, Escape or a click anywhere
   outside the preview (the message box included) closes it; another card shows that artifact instead.
3. In the preview, **Preview** shows the file as it will open in PowerPoint, Word or Excel, and **Source** shows
   the text Ask wrote. The links at the top download the version in view as a PowerPoint, Word or Excel file, or
   as Markdown.
4. To change it, say so: "make slide 2 shorter". Ask changes that passage and the artifact gets its next version;
   **Version** in the preview goes back to an earlier one.

The preview is approximate: download the file for the exact layout. The layout is a plain one in your
organisation's colour: Ask does not use a company template, and writes no image, PDF or spreadsheet formula.
For a chart, ask for a page.

#### Pages and diagrams

Ask can also write a **page** ("make a small dashboard of these figures", with charts, filters or a calculator)
and a **diagram** ("draw the approval process"). They are artifacts like the others: versions, **Keep** and
**Share** work the same, and people you share one with open it under the same rules.

1. A diagram is drawn as soon as you open it. A page waits: the console shows its name, who wrote it and what it
   was made from, and runs it when you press **Run the page**.
2. Press **Use the page**, over the frame, before you click or type in it. Until then, and as soon as you go back to
   the console, your keyboard stays in the console. With a keyboard alone, enter and leave the page with the Tab key,
   or pass it with **Skip past the page**. With a screen reader, press **Use the page** first.
3. Set the frame's **Height** with the slider above it. **Stop the page** removes it.
4. **Source** shows the HTML or the Mermaid text, and the link at the top downloads it. A page has no PowerPoint,
   Word or Excel file.

Pages and diagrams use your organisation's colours, in the light or dark mode of your console, and follow them when
they change. They are written in the console's font and with its look: cards, figures, tables, badges and buttons
as the console draws them, and a page can be built with React. Ask for other colours if you want some ("in green
and grey"). A page written before your organisation's colours were available keeps its own: ask Ask to use them.
The file you download does not hold them: it opens in neutral colours and a system font.

A page runs apart from the console. It cannot read your session, open a window, post a form or read
another site, so it shows the figures it was written with: it does not refresh them. Its content was generated. Check it
before you rely on it, and **never type a password in a page**, whatever it looks like. After you press in a page it can
replace what you last copied: read what you paste. If one freezes the console or sends it back, open the discussion again:
what you typed and did not send is still in the box.

Some pages do not run. The console then says why and shows the source, which you can still download:

| What the console says | Why |
| --- | --- |
| It was written after restricted content, or a file, was read | a page that runs can send out what it shows, and no browser can prevent it entirely; such a page never runs |
| What it was made from is not fully recorded | it was written before this was recorded, or its discussion read more sources than are kept; ask Ask to write it again in a new discussion |
| It was made from sources outside the discussion | it used a connector, a knowledge base, the web or a ticket, or a workflow wrote it; a page that runs can send out what it shows, so your organisation runs only pages made from your own words, until an administrator chooses otherwise |
| Your organisation does not run pages | an administrator turned them off |
| The page kept taking the keyboard | it asked for your keyboard three times while you were in the console, so the console stopped it |
| You opened many pages in a minute | wait a moment and try again |
| This deployment has no host to run pages from | the people who operate the platform have not declared one |
| A page over 2 MiB does not run | ask for a smaller one |
| The page did not open, or was closed | its address lasts five minutes: press **Try again** |

#### Checked before you get it

Before a page, a deck, a document or a sheet that Ask wrote reaches you, the platform opens it apart, with no
network: a page in light and dark mode, at a desktop and a phone width; a deck, a document or a sheet as the file
you download, drawn by an office suite. It looks for:

- a script error, or something the page tried that its rules refuse (reaching another site, for instance);
- a page wider than its window;
- a chart with nothing in it;
- text whose contrast with its background is too low to read comfortably (the WCAG AA level: 4.5 to 1, or 3 to 1
  for large text);
- shapes that overlap on a slide;
- a file that could not be drawn at all.

What it finds goes back to Ask, which corrects the artifact and writes it again, at most twice. The preview of each
version says what was seen: **Opened before delivery** when nothing was, or the list of findings when something
was. A version is never hidden for its findings: it is delivered with them, and you decide. **Not opened before
delivery** means the check could not run (your platform may not offer it): read the artifact with care. A diagram
is the platform's own drawing and is not checked; neither is a ticket's output.

A page or a diagram that a workflow left on a ticket opens the same way, in the ticket's artifacts, when your
organisation runs pages made from outside sources. It never runs when the ticket is restricted, or when somebody handed
a file to the ticket: a step may have copied that file into it.

A diagram is a flowchart, a sequence, a class, state or entity diagram, a Gantt chart, a pie or another of
Mermaid's usual kinds; mind maps and architecture diagrams are not drawn.

#### Keep an artifact

An artifact is yours alone, and it lives as long as its discussion: when the discussion is deleted, by you or
at the end of its retention, the artifact is erased with it. To hold on to one, keep it. While an artifact of the
discussion is made again on a schedule, the retention leaves the discussion; deleting it yourself still erases it.

1. Open the artifact's preview and press **Keep**. The button stays pressed, and the line beside it says that
   the artifact is kept.
2. Open **Artifacts** in the navigation, under Ask. Its **Mine** tab lists what you kept, the last written first, with
   its layout, its latest version and when it was last written. A **Restricted** mark says that its latest
   version was written after the discussion read restricted content.
3. Press an artifact to open its page: its versions, its source and its downloads. The address names the
   version you choose, so you can come back to it.
   **Open the discussion** goes back to the discussion that wrote it, as long as that discussion exists;
   **Erased** says it no longer does.
4. To let one go, tick it and press **Stop keeping**: it goes with its discussion again. Pressing **Keep** again
   on its page does the same. Once its discussion is erased, an artifact cannot stop being kept, since it
   would belong to nothing: the page says so, and you erase it instead.
5. To erase one for good, tick it and press **Erase**, then confirm. Every version of it is erased.

A kept artifact stays until you erase it, or until you press **Erase everything about me** in that assistant,
which erases every artifact it wrote for you, kept or not, and every output of a ticket you shared, whichever
assistant you ask. Keeping does not share it: nobody else reads it.

#### Share an artifact

You share an artifact with people of your organisation, one version of it at a time. Only you share it, only you
change it, and its readers never see the discussion that wrote it.

1. Open the artifact's preview or its page, choose the version others should read, and press **Share**.
2. Read what the dialog says first: which version will be read, and, under **Made from**, the knowledge bases,
   connectors, files, websites and tickets the discussion had read when that version was written. A reader gets
   what the artifact says, whatever their own rights at those sources.
3. Choose who reads it under **Share with**: a member (type a part of their name or address), a group, a project or
   the whole organisation. Press **Share**. A person you name is told by a message with a link, where your
   organisation set a channel up for it (Slack, Teams or e-mail); the message does not say the artifact's title. A
   group, a project and the organisation are not told.
4. **Who reads it** lists them. **Remove** stops it at once for the one you remove.

**A restricted version is asked for twice.** When the discussion had read restricted content before it wrote the
version, the dialog names the restricted sources and asks again: press **Share anyway** only if its readers may
know what it says. Your organisation may let nothing restricted be shared, or nothing at all: the dialog says so.

**A later version is yours alone until you publish it.** When you ask for a change after sharing, your readers
still see the version you published. Open **Share** on the new version: the dialog says which one they see and what
the new one was made from. Press **Publish version** to show them that one instead.

A shared artifact stays kept. To stop keeping it, remove everyone who reads it first.

An output of a ticket is shared the same way, from the ticket: see
[Share an output outside the project](work-items.md#share-an-output-outside-the-project). Your copy of it is on your
**Artifacts** page, with a link back to the ticket.

#### Read what others shared with you

Open **Artifacts**, then **Shared with me**. The list gives each artifact's title, who shared it, its layout, when
it was published and a **Restricted** mark. Press one, or the link of the message you received, to open its page:
who shared it, the version they published and its date, what it was made from, its content and its downloads. You
read that version only: its other versions and who else reads it are its owner's alone.

When an artifact is no longer shared with you, its page says that it **does not exist or is not shared with you**,
which is also what it says of an address that never existed.

The console's search box (**Ctrl+K**) finds what is in these two lists: what you kept by its title, and what is
shared with you by the title it was published under. A title its owner wrote since is found once they publish it.
An artifact of yours that you have not kept is in its discussion, not in the search.

#### Decide what your organisation may share

An administrator of the organisation chooses it in **Admin** > **Artifacts**, on the **Sharing** card: every artifact (a
restricted version after its second confirmation), only versions that are not restricted, or nothing. The choice is
read each time an artifact is shared and each time one is opened, so turning it down also stops what was shared
before.

The **Web pages and diagrams** card, above it, decides which pages and diagrams run in the console. A page that runs can send out
what it shows, and no browser can prevent it entirely.

| Choice | What runs |
| --- | --- |
| **Run what was written from the discussion alone** | pages made from the person's words and the model alone. This is the choice until you make another |
| **Also run what was written from sources** | also pages made from a connector, a knowledge base, the web, a ticket or a workflow. Choose it knowing that such a page can send out what it shows |
| **Never run** | nothing: every one is shown as its source and can be downloaded, the ones already shared included |

Whatever the choice, a page made from restricted content or from a file never runs.

#### Make an artifact again

An artifact that Ask made with a script can be made again, by hand or on a schedule. This is an
[automation](automations.md).

### Next steps

Under the last answer, up to three buttons offer what to do with it: **Make a ticket of it**, **Make a
document of it** (the house assistant only) and **Look further into** a source the answer cites. A button
fills the box with a sentence: nothing is sent until you press **Send**, and what you had typed stays.
There are none while an answer is being written, after one that was stopped or failed, or while something
waits for your decision.

The head of a discussion also names what it is about, a project or a ticket, as a link to its page.

### Thumbs and feedback

Under the last answer, press the thumb up (**Good answer**) or the thumb down (**Bad answer**). The thumb
is recorded as soon as you press it, and the other thumb changes it. A text box, **A comment (optional)**,
opens: to add a comment, write it and press **Send feedback**. A thumb down can become a test case for the
people who maintain the assistant, but it only does so after one of them has read it and decided. Your
comment does not enter a test on its own.

## Confirm a write

An assistant never writes to a source by itself. When it wants to, a card **The assistant wants to act**
appears, with the operation, a summary, the arguments, and, when the source can tell, **What would
change**.

1. Read the card.
2. Press **Confirm** to let it go ahead, or **Refuse**, which asks why (a reason is required).

Only you, the person who owns the conversation, can decide. The write is made with your identity, and
the source decides whether you are allowed to make it. A proposal that nobody decides within 24 hours
expires.

## Confirm a workflow the assistant proposes to start

Some assistants may start a workflow one of your organisation's projects runs, such as asking a team for a
document. The assistant never starts it by itself: a card **The assistant proposes to start a workflow**
appears, naming the workflow and the project, with the title and the inputs it would give.

1. Read the card.
2. Press **Confirm** to file the work item, or **Refuse**, which asks why (a reason is required).

The work item is filed in your name, in that project: you are its reporter, and it follows the project's
rules, approvals and budget like any work item there. You need the right to create work items in the project
(the developer role there, or above); without it, the confirmation is refused and nothing is filed. Once
started, the work item is listed under **Started from this conversation**, with a link to it, and you can
ask the assistant where it stands. From claude.ai or another MCP client, the answer carries a link to confirm
in the console.

## What the assistant remembers

From **Assistants**, press **Memory, accounts and tasks** on a card. The **Memory** tab shows one card
per memory space the assistant keeps about you.

- A fact the assistant proposes to remember shows a **proposed** badge. Press **Confirm** to keep it or
  **Reject** to drop it. The same card also appears in the conversation: **The assistant proposes to
  remember**.
- **Pin** keeps a fact in front of the assistant. **Unpin** undoes it. **Delete** removes one fact.
- **Add a fact** then **Add** writes something yourself. It is active at once. A profile space shows
  **Add a profile** or, once there is one, **Profile in force**: one row per entry, with its name and its
  value. Saving replaces the whole profile. For a space kept per subject, name the subject in **Subject key** first.
- **Export** downloads one space as a file. **Export everything** at the top downloads all of them.
- **Forget all** empties one space, after a confirmation.
- **Erase everything about me**, under the cards, removes every conversation and every remembered fact
  this assistant holds about you, and every artifact it wrote for you, the ones you kept or shared included,
  after a confirmation. This cannot be undone.

Each card says who may write to the space, under its name (`writes: agent_proposes`, for example, means
the assistant proposes and you decide).
## Connected accounts

Some sources belong to you: your bank, your mailbox, your brokerage. The assistant reads them only with
an account you connected.

1. Open the **Connected accounts** tab, or the answer's warning **An account is not connected** with its
   **Connect your** (source name) **account** button.
2. You are sent to the source's own page to give your consent. You come back to the console.
3. The account then shows **Connected**, the scopes you gave and when it was last used.

**Revoke** removes the connection at once, and Tranibor forgets its secret. **Reconnect** appears when a
source stopped accepting the account. Some sources, LinkedIn for example, never renew an account: its line
then shows the day it ends, and you receive a notice five days before, with a link to connect it again. Until you connect, the assistant carries on without that source and
says so; it never reads it with someone else's rights. The same list is at `/me/connected-accounts`.

## Tasks, and the standing delegation

Besides conversations, an assistant may offer **tasks**: work it does for you in the background, like a
morning brief. The **Tasks** tab lists them. The **Inbox** tab holds what they delivered, and your
organisation may also send them by email.

1. Choose how it runs: **On demand**, or **On a schedule** with a cron and your **Time zone**.
2. Press **Subscribe**. **Run now** starts it once, and the result lands in your inbox.
3. **Pause**, **Resume** and **Unsubscribe** stop it as you wish.

### Sharing what a task writes, at one address

A task you subscribed to keeps what it delivers in **one artifact of yours** (it is on your **Artifacts** page,
named after the task). Each run that ends well writes its next version; a run that changed nothing writes none.

1. Open the artifact and press **Share**: choose a person, a group or the organisation. They read the version you
   shared.
2. When a later run writes a newer version, the readers still read the one you shared. You are told that the new
   version is ready.
3. Open the artifact (the notice links to it): beside **Shared**, **Publish version N** gives the readers the
   new version, at the same address, in one click. A version written after a restricted read opens the share
   dialog, which asks you to confirm first.

The artifact stays on your Artifacts page until you erase it, like a copy of a ticket's output.

Unsubscribing leaves the artifact and its readers as they are; no run writes to it any more.

### When a task reads for you while you are away

A task that reads your accounts when you are not there needs a **standing delegation**: your agreement,
for that task only.

1. Under the task, press **Review and agree**. The console lists the exact sources and operations it
   would read.
2. Press **I agree to these reads**.

A delegation is bounded:

- it reads only, never writes;
- it ends after 90 days unless your installation sets less, and you are reminded before; press **Agree
  again** to renew it;
- **Revoke the delegation** ends it at once;
- it is suspended on its own if you leave the audience or if the plugin changes what the task reads: you
  agree again.

:::caution Your organisation may not offer delegated tasks yet
The standing delegation is delivered, but its decision record
([ADR 0137](../../adr/0137-a-standing-read-only-delegation.md)) is still **proposed**. An organisation
should not offer delegated tasks until its works council has given its opinion and its data protection
impact assessment is done. If you see no **Review and agree** button, or your administrator tells you
the feature is off, that is why. Tasks that read only public sources, and tasks you run yourself, do
not need a delegation.
:::

## What can go wrong

| What you meet | What it means | What to do |
| --- | --- | --- |
| No assistant in the list | you are outside every audience | ask an organisation administrator to add your group |
| The badge says `incomplete` | a source or a setting is missing; **Converse** is disabled | tell the administrators who own the assistant |
| The badge says `suspended` | its plugin is uninstalled | same |
| **An account is not connected** | the assistant needs your account at a source | press the **Connect** button, then ask again |
| A write card is gone | nobody decided within 24 hours | ask again |
| **You may not create work items** when you confirm a workflow | you have no developer role in its project | ask the project's owner for the role, or someone who has it |
| The workflow is **now bound elsewhere** when you confirm | the owners changed where it starts since the proposal | ask the assistant again |
| The last run of a task was refused | it needed a delegation you have not given or that is suspended | **Review and agree**, or **Agree again** |
| **One of the objects named with @ can no longer be read** | it was removed, or you lost the right to read it, since you chose it | take it out of the message and send again |
| `/` offers no skill of yours | you have none yet, or your organisation switched them off | choose the gesture **skill** to write one with Ask, or ask an administrator |
| A turn is refused before it starts | a budget is spent (the conversation's, yours for the month, or the installation's) | wait for the next month, or ask the owners |

## Go further

- Have a report made again every week: [Automations](automations.md).
- Use the same assistant from claude.ai or Claude Code: [Connect an assistant to your own tools](../integrate/assistants.md).
- Documents an assistant may cite are a [knowledge base](knowledge.md) of its organisation.
- Write an assistant: [Ship an assistant in a plugin](../build/assistants.md).
