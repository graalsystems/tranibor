---
title: Work items
description: File work, follow what agents do with it, read what came out, and take over when it is stuck.
sidebar_position: 3
---

# Work items

A work item is one request moving through a workflow: an issue, a ticket, a request filed in Tranibor.
This page shows how to start one, follow it, read what each step produced, and step in.

**What you will be able to do**

- Start a work item from your tracker, from the board or from the command line.
- Follow it on the board and on its own page, live or as a replay.
- Read a run: its cost, its evidence, what the agent did and what was refused.
- Pause, resume, stop, replay a stage or move a work item to another workflow.

## Before you start

- To read work items: any role on the project.
- To file, pause, stop, replay or comment: **Developer** or above.

## Start a work item

### From your tracker

On GitHub, GitLab or Jira, open the issue and add the **`agent-ready`** label. That label is the only
trigger; other labels (`feature`, `bug`) choose the workflow through the project's routing. If a
webhook is lost, a catch-up pass finds the labelled issues nobody saw, within about a minute.

### From the board

1. Open the project, then **Board**, and press **New work item**.
2. Pick the **Workflow** (the project's routing chooses it when you leave the default), then fill in
   the **Title**, the **Description**, the **Size**, and the **Fields of the work item** the workflow
   asks for.
3. Optionally, set a **Budget in USD**. It can only tighten the workflow's own budget.
4. Press **Create and start**.

With GitHub, Jira or GitLab as the tracker, Tranibor creates the issue there first, then follows it.
With Tranibor as the tracker, it gives the work item its key itself.

### From the command line

On a project whose tracker is Tranibor itself:

```bash
tranibor items create onboarding --title "Arrival of a data engineer on 3 March" --size M
tranibor items create onboarding --title "Quarterly access review" --workflow access-review --field team=data
```

Work can also start on a schedule, from a webhook or from another system: see
[Triggers](../integrate/triggers.md) and [A2A](../integrate/a2a.md).

## Follow a work item

### On the board

The board opens on **What to do next**, a band above the workflows, for the person reading it:

- the requests that wait for you, in every workflow of the project (whichever workflow the board shows), the
  oldest first, as the inbox lists them; the count names the workflows they sit in ("1 request waits for
  you, in review"), since each workflow's own *Waiting for a person* counts that workflow alone;
- the tickets ready to start (never started, nothing open blocks them), in the project's order: the first is
  where to start;
- the tickets that failed and are still open.

Each line opens its work item; a long group shows its first five and says how many more there are. With nothing
to do, the band says so. **Mine** and **Free to take** narrow the ready and failed tickets as they narrow the columns;
the requests are always yours.

The **Board**'s columns are the workflow's states. A card shows the work item's key and title; open it for the rest. Columns with no work item are hidden; press **Show empty columns** to see
them.

A column lists its cards in the project's order: by the number the key ends with, ascending (`PROJ-9` before
`PROJ-16`), then by creation; paused cards come after the moving ones. A card says where its ticket stands:

- **Blocked by PROJ-12, PROJ-15**: the work items it still waits for, each a link to its page. When a start
  was asked while it was blocked, the card adds that it starts (or resumes) when they close.
- **Ready to start**, with a **Start** button, on a work item that never started and waits for nothing.
- A paused card says who paused it, when, and the reason given, with a **Resume** button.

A start or a resume the platform refuses (a blocker still open) shows its reason on the card. A card shows what
its work item cost only once a run has started.

The board on your tracker (GitHub Projects, Jira) follows Tranibor, not the reverse: moving a card
there does not move the work item. Move it from the console.

### The board is live

The board follows the organisation's activity stream, narrowed to the project, and shows what happens as it
happens. There is no separate page to open:

- **LIVE** at the right of the header turns to **RECONNECTING** when the stream drops; the board then reads the work items every few seconds until it is back.
- A slim bar under each workflow's title counts what is in flight, waiting for a person, failed, done today, and what was spent today.
- A running card glows softly in the workflow's colour, with a thin moving line at its foot, and says the stage (and the agent when it is not the stage's own name), how long it has run and what it has spent so far, in the organisation's currency.
- A card that has just arrived in a column is lit for a moment, and slides there from its old column when its work item changes state.
- A failed card turns red and names the reason; hover it or focus it with the keyboard for the summary.
- A card that waits for a person turns amber and says what it waits for.
- **Latest events**, folded under the columns, lists the last events.

With *reduce motion* set in your system, nothing pulses or slides: cards change place plainly.

### The flow

**Flow** (in the project's navigation, and a tab of every workflow's page) draws the workflow as a line and
shows the work items travelling through it:

- The stations of the nominal path run left to right; the states that leave it (rejections, retries, escalations, human waits) sit on a row below. Each station says who acts there (agent, human or platform) and how many work items are in it.
- Every work item is a small token with its key, resting in its station and coloured by status: amber when it waits for a person, red when its run failed (hover or focus it for the reason), a spinning ring while a run is in flight (the elapsed time and the spend are in its tooltip). A station with a run in flight glows in the workflow's colour.
- When a work item changes state its token walks along the edge to the next station, and the edge lights up for a moment. A token opens its work item.
- A click on a station narrows **Latest events** to it and lists its tickets.
- **Wall mode** (or `?wall=1`) takes the whole screen for a display nobody operates: the project and workflow in large type, a clock, the summary, the flow and the ticker. **Escape** leaves it.
- The workflow switcher on the project's Flow page picks another workflow; the default one opens first.

With *reduce motion* set in your system, tokens jump to their new station instead of walking.

### On its page

Open a work item. From top to bottom:

| Card | What it shows |
| :-- | :-- |
| **Decision awaited** | What a person must decide now, and the buttons to do it (see [Decisions](decisions.md)) |
| **About this ticket** | Its size, its risk, and the facts its workflow chose to show |
| **Journey** | The workflow as a path. Each step says what it is doing: in progress, waiting for a person, sent back, done, failed |
| **Cost per stage** | What each stage cost, from the cost ledger |
| **Timeline** | Every event, in order, and a field to add your **Comment** |
| **Artifacts** | What the steps produced: a specification, a plan, a test report, a deck |
| **Hand-offs** | What one step passed to the next |

In **Artifacts**, each output has its tab: its revisions, who produced and read each one, a viewer and a
download. An output written in Markdown (a specification, a plan, a report) can also be exported from its tab
to **Word**, **PowerPoint** or **Excel**: the file is laid out from the revision in view when you ask for it,
and it is not kept on the platform. An Excel workbook holds tables only, so the text needs at least one. Anyone
who reads the output can export it; nobody else can.

**Comment**, under the **Timeline**, adds a remark to the work item, open or ended, of up to 10 000 characters.
With GitHub, GitLab, Jira or another tracker outside Tranibor, it is posted on the issue, under the platform's
account and signed with your address: everyone who reads the issue reads it. With Tranibor as the tracker, the
timeline holds it. A comment is refused when the work item carries restricted content and its tracker is
outside, or when a line of it starts with a `/command`.

On the **Journey**, click a step to open its panel: one tab per attempt, the gates, what the agent read
and wrote, and its log, live while it runs. **Replay this ticket** plays the work item's life back,
event by event.

From the command line:

```bash
tranibor items list billing-api --state needs_human
tranibor items show <item-id>
tranibor runs list <item-id>
```

## Share an output outside the project

People who do not read the project can read one output of a ticket, at the version you choose, without seeing the
ticket. You need to read the ticket and to hold a role in the organisation, not only in the project.

1. Open the work item. Under **Artifacts**, open the output's tab, choose its revision and press **Share**.
2. Choose who reads it under **Share with**, and press **Share**: the dialog is the one of
   [any artifact](assistants.md#share-an-artifact), a second confirmation included when the ticket read
   restricted content.

Your readers get a copy of what the output says. They are told that it comes from a ticket and the output's name:
not which ticket, nor its project.

**When the ticket moves on**, your readers still see the version you shared. The line beside **Share** says so
("its readers see version 2, the ticket is at version 4"): open **Share** and press **Publish version 4**.

**When the ticket reads restricted content after you shared**, your readers read nothing until you open **Share** and
confirm the version again.

**When you stop reading the ticket**, what you shared stays shared. You may remove its readers or erase the copy from
your **Artifacts** page, and share or publish nothing more from it. **When you leave the organisation**, your readers
read nothing more, and the copy is erased thirty days later; back before that, you find it and share it again. **When the ticket is deleted**, the copy goes
with it.

Levels, metrics, key-values, diffs and the files you handed to the ticket are not shared this way. You see your own
shares only: the ticket does not say who else shares one of its outputs.

### When the workflow shares it for you

A workflow may publish an output by itself when a step is accepted. The ticket's timeline says so: "version 2 of
report was published to the group finance-readers", and for whom. If it was for you, because you are responsible for
the ticket or you started it, the artifact is **yours**: it is on your **Artifacts** page, and you may stop sharing
it. The workflow does not go back on that: it publishes to that audience again only once you have shared it again
by hand.

What is published is the version that was accepted: if you approve the report, the one the ticket holds at that
moment, even if another is written just after. Reload a ticket that has been open for a while before you approve.

When nothing was published, the timeline says why: the content is restricted and somebody must share it by hand,
nobody responsible accepted the ticket, the organisation does not share artifacts. The step itself is not affected.

## Read a run

Each agent step is a run. Open it from the journey, or from the work item's timeline:

| Card | What it tells you |
| :-- | :-- |
| **Cost** and **Duration** | What the run spent and how long it took, measured by the platform |
| **Scope** | The paths the agent was allowed to change |
| **Evidence** | Tests run and passed, lint, types, coverage, diff size, and the facts the workflow names |
| **Agent plan** and **Activity** | What the agent said it would do and did |
| **Gates** | Each check, and what it decided |
| **Access** | What the agent read, wrote, ran and reached, with what was refused first |
| **ACP journal** and **Pod logs** | Every message between the runner and the agent; the last lines of the sandbox's log and how it ended |
| **Diff** | What the agent changed |

Cards are marked **observed** (the platform measured it) or **declared** (the agent said it). A gate
reads only what was observed.

From the command line:

```bash
tranibor runs tail <run-id>
tranibor runs diff <run-id>
```

## Take over

| You want to | Do this |
| :-- | :-- |
| Hold a work item while you look | **Pause** on its page; **Resume** later |
| Give up on it | **Stop**. Its run is cancelled and it leaves the workflow; it does not come back, it has to be filed again |
| Run the step that escalated again | **Replay the stage**, or **Approve** the escalation's request. It is a new run, billed, with one more attempt. A step that failed until its attempts were spent leaves only the abandon request: it says which step failed and why, and **Replay the step** on it replays that step, with your note at the head of its agent's prompt |
| Send it to another workflow | **Change workflow**. It restarts at that workflow's first state |
| Answer the question that stopped it | See [Decisions](decisions.md) |

The same from the command line:

```bash
tranibor items action <item-id> pause
tranibor items action <item-id> resume
tranibor items action <item-id> rerun_stage
tranibor items action <item-id> stop
```

**More money is a decision.** Replaying a stage whose work item has spent its budget is refused unless
you grant more. The top-up adds to the work item's budget and is recorded in the audit log with your
name:

```bash
tranibor items action <item-id> rerun_stage --top-up 5
```

## When work comes back

A work item that ended starts again when its issue comes back: the issue is reopened, its Jira status
goes back to work, or the `agent-ready` label is put on it again. It is a **new pass of the same work
item**, never a second one: it goes back to the workflow's first state, and the earlier passes stay on
its page.

## Problems outside the scope

An agent that spots a problem outside what it was asked to change does not fix it. It files a
**finding**. Findings are listed under **Findings** in the project's sidebar: triage them there: a
finding turned into a ticket becomes a new work item, the others are marked duplicate or dismissed.

## What can go wrong

| Symptom | Likely cause | What to do |
| :-- | :-- | :-- |
| The work item is in **Needs a human** | A step failed its gates too many times, an agent asked a question, the budget ran out, or a step timed out | Open the step's run to see which; answer, replay the stage, or stop it |
| A `/tranibor approve` comment on the issue did nothing | Decisions are taken in the console, not in tracker comments | Follow the link Tranibor replies with |
| "Replay the stage" is refused | The work item's budget is spent | Replay with a top-up, from the command line |
| The run failed before the agent said anything | The sandbox did not start: an image, memory, the network | Read **Pod logs**: they say how the sandbox ended |

## Go further

- [Decisions](decisions.md): approve, send back, answer, complete a task.
- [Budgets and policies](budgets-and-policies.md): what bounds a run.
- [Let a ticket run](../../usage.md#5-let-a-ticket-run) and [Read what came out](../../usage.md#6-read-what-came-out), in depth.
