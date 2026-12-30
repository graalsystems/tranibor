---
title: My space
description: Your own place in an organisation — your discussions, what runs in your name and how to stop it, what it costs, what an administrator sees of it, and what happens when you leave.
sidebar_position: 11
---

# My space

**My space** is where you work on your own behalf in an organisation: your discussions with assistants, the
tasks you subscribed to, the artifacts you scheduled, your event rules, their runs and what they all cost. Only
you read what is in it. Every member of an organisation has one from the day they join; a machine account has
none.

My space is not a project. It has no members, no repositories and no team workflow, and it is never listed
among the organisation's projects. What runs in it runs in your name, under the policy your organisation sets
for every member's space.

**What you will be able to do**

- See what waits for you, what you spent this month and what runs in your name.
- Pause, resume or stop anything that runs in your name, wherever it was started.
- Follow your runs, and read your spend by day, by automation or by assistant.
- Know what an administrator sees of your space, and what happens to it when you leave.

## Before you start

- You are a member of the organisation. Nothing else: no project role is needed.
- Your organisation may limit who spends in their space, and how much (see
  [What your organisation decides](#what-your-organisation-decides)).

## Open it

Press **My space** in the sidebar, right after **Home**. The page has these sections:

| Section | What it shows |
|:--|:--|
| **Overview** | What waits for you, this month's spend against your cap, what is active in your name, your open runs, your latest runs. |
| **Discussions** | Your discussions with the organisation's assistants. |
| **Runs in my name** | Everything that runs in your name, in one list. |
| **Runs** | The runs of your space, open or ended. |
| **Artifacts** | What you kept, and what others shared with you. |
| **Files** | Where your files are: each file belongs to the discussion you gave it to. |
| **Memory** | What each assistant remembers of you, with a link to correct or clear it. |
| **Connections** | Your connected accounts, your runner and your AI account. |
| **Spend** | This month's spend, by day, by automation or by assistant. |

A link to a project page of your space opens **My space** instead. The pages of one of its work
items, runs or actions stay where they are, under a **My space** breadcrumb.

## What runs in your name

**Runs in my name** lists everything that starts work for you without you pressing a button each time: a
**scheduled artifact**, an **assistant task** you subscribed to, and an **event rule**. Each row shows its
kind, what triggers it, its last run and how it ended, its next run, what it spent this month, and its state:
`Active`, `Paused`, `Failing` (its recent runs failed; the reason is shown) or `Stopped`.

- **Pause** stops it from starting anything until you resume it.
- **Resume** lets it start again.
- **Delete** stops it for good, after you confirm. Its past runs and their spend stay.

Pressing **Run now** on a task whose previous run is still open takes you to that run instead of starting a
second one. Each run of your space is yours to follow and control: it is listed in your work, whatever started
it, until it ends. A run that has shown no sign of life for 24 hours is stopped as `stale`, and you are told.

## What it costs

Every line spent in your space counts against your space, whatever wrote it: a discussion's turn, a task's run,
a scheduled artifact, a tool call. **Spend** groups them by day, by what runs in your name (**Discussions and
launches** holds what no automation started), or by assistant. A line of a discussion about a project says
**about** that project.

A discussion you hold about a project is paid by your space, and also counted on that project: its spend page
shows **Discussions about this project**, an amount and a number of discussions, never their titles or their
words.

When your space reaches the monthly cap, nothing that costs starts any more until the next month: a new turn or
a new run is refused with a message that says so.

## What your organisation decides

An organisation administrator sets one policy for every member's space, in **Administration › Spaces**:

- **Who may spend in their space**: groups of members, or every member (`@members`).
- **Monthly cap per person**, across every assistant, task and automation of the person (50 USD unless the
  organisation sets another), and a **cap of one run**.
- **Hosts a run may reach** and **hosts no run may reach**, within the organisation's network ceiling. Unless the
  organisation sets others, a space reaches what any new project reaches (`github.com`, `pypi.org` and the package
  hosts of the default project policy).
- Whether **assistants keep a memory**, whether a member's **own runner** and **lent AI subscription** may serve
  their space.
- Whether **web search** in a space may go through a search engine that reuses what people search for, or does
  not say whether it does. It is off unless an administrator turns it on, and it never goes beyond what the
  organisation's policy ceiling accepts. **When it applies to you, your space's overview says so**: "Web
  searches made from your space, in a discussion with an assistant too, may go to a search engine that may
  reuse what you search for. Your organisation's administrator decided it." Nothing is shown otherwise. In a
  discussion, the search step names the engine that answered.
- How long ended runs and discussions are kept, and how long a departed member's space is kept.

A connector reaches members' spaces only when an administrator makes it **available in spaces**.

## What needs an approval

In your space, you decide the actions your assistants and runs propose; nobody else sees them, an administrator
included. An action whose rule needs someone other than you is refused when it is proposed, with a message that
says what it needs: an organisation administrator's rank, two approvers or more, or someone other than whoever
proposed it (your own assistant's proposal counts as yours). Run it from a team's project instead, where the
organisation's approvers decide it. An assistant is told the same, and the discussion goes on.

## What an administrator sees

The table **Members' spaces** shows, for each member: their state (`Active` or `Frozen`), what they spent this
month against their cap, how many automations are active in their name, and their last activity. Amounts and
counts only: an administrator never reads a title, a message, a file or a result of your space. The
organisation's cost report shows every space's spend as one line, and per person.

## When you leave

When your membership of the organisation ends, your space is **frozen**, and you no longer open it: nothing new
starts in it, a run under way stops at its next step, and nothing in it can be changed. Your subscriptions,
schedules and event rules are paused at once, and what you allowed assistants to do on your behalf is revoked.
Administrators see the space as `Frozen`.

After the period your organisation set (**Keep a departed member's space**, 30 days unless it sets another), the
content of the space is erased: discussions, runs, outputs, files and memory. What it spent stays in the
organisation's reports. If you come back before then, you find your space as you left it: what was paused stays
paused, and you resume what you want.

Once you have left, you cannot read or export anything of your space. The overview of **My space** says so while
you are a member: download what you want to keep before you leave.

## See also

- [Assistants](assistants.md): talking to an assistant, subscribing to its tasks.
- [Budgets and policies](budgets-and-policies.md): the policies of projects and of the organisation.
- [Projects and members](projects-and-members.md): the places a team shares.
