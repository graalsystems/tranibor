---
title: Decisions
description: Find what waits for you, approve or send back, answer an agent's question, complete a task, and approve governed actions and releases.
sidebar_position: 4
---

# Decisions

A workflow names the points where a person decides. Tranibor never guesses past them: the work item
waits, with a deadline, until someone with the right role and group decides. This page shows where to
find what waits for you and how to answer each kind of request.

**What you will be able to do**

- Find everything that waits for a person, across your projects.
- Approve or send back, answer a question, complete a task.
- Approve a governed action and a production release.
- Know who may decide what, and what happens when nobody does.

## Before you start

- To decide a step of a work item: **Developer** or above on the project, and being who the step is
  addressed to: a member of its group (for example `maintainers`), or the person it names. Groups come
  from your identity provider, as of your last sign-in.
- To approve a production deployment: **Release captain**.
- To approve a governed action: the role and group its approval rule names, and a recent sign-in.

## Find what waits for you

Open **Inbox** in the sidebar. Its count is the number of things waiting for a person. Everything is
in one list, overdue first, then the nearest deadline; choose an entry and it is shown whole on the
right, where you decide it. Each entry says what it expects of you, and a filter keeps one kind:

| Filter | What waits |
| :-- | :-- |
| **To fix** | A stage that cannot start or finish because of its configuration. Approving does not unblock it: fix the configuration, then replay the stage from the work item |
| **To decide** | An approval or a change of scope on a work item, a governed action (a write into another system), a request to open a host for agents, an MCP server a member asked to install (administrators only; **Approve** opens the install form) |
| **To answer** | A question an agent asked |
| **To do** | A task: its form is in the detail |
| **To acknowledge** | A budget that reached its alert threshold today |

The search finds an entry by its title, its ticket or its project. With the list focused, **J** and **K**
(or the arrow keys) move to the next and the previous entry, **A** approves the chosen approval, and
**R** goes to the reason for sending it back (or to the answer, or to the task's form). The address
names the chosen entry, so a link opens the inbox on it. **Addressed to others** lists what waits
for someone else, without a decision.

Inside a project, its own **Inbox** shows the same for that project only. You can decide a work item
from the inbox, or open it and use its **Decision awaited** card.

## Approve or send back

1. Open the work item. Read what the step produced in **Artifacts**: the specification, the plan, the
   diff. A pull request's approval says above its buttons what the steps answered: the **Risk** and the
   **Size** the triage gave, each step's verdict (the review's, the security review's), and what each
   review suggests without blocking (its `## Suggestions` section), as they were when you were asked.
2. To accept it, press **Approve**.
3. To refuse it, type what is wrong in **Reason for sending back** and press **Send back**. The workflow
   goes where it says on a rejection, usually back to the agent, which receives your reason.

From the command line:

```bash
tranibor items approve <item-id>
tranibor items reject <item-id> --reason "The export must include credit notes."
```

## Answer a question

When an agent is blocked, it does not guess: it asks. The work item moves to a waiting state (often
**Needs a human**) and the people of the step's group are notified.

1. Open the work item. The question is in **Decision awaited**.
   When the agent asks several, they are all there, numbered: answer them in one reply.
2. Type your reply in **Answer**, or press one of the answers the agent offers to fill it in, and press
   **Answer**.

The agent's stage resumes where it stopped, with your answer and one more attempt. The question comes
before the step that would abandon the work item, which is closed once you answer. A question sent back
with a reason (`tranibor items reject`) is answered with that reason; without a text, it is refused.

```bash
tranibor items answer <item-id> "Use the customer's billing currency."
```

## Approve an escalation

A step that escalates (its budget ran out, its gates failed too many times, a person stopped its run)
parks the work item in **Needs a human** and asks for an approval that says why. **Approve** it to
replay that stage: a new run, billed, with one more attempt. The work item's other request, the step
that abandons it, is closed when the stage replays.

- **Send back** with a reason replays the stage too, and the agent reads your reason.
- When the work item's budget is spent, both are refused: raise the project's ticket budget
  (its policy's `budgets.ticket_usd`), or replay the stage with a top-up (see
  [Work items](work-items.md)).
- Abandoning is never what **Approve** decides by default: the board and the inbox show the
  escalation first, and a decision is always sent for the request it was shown with. To abandon, approve
  the abandon step itself, or **Stop** the work item.
- Once a work item has ended, its requests left open are closed: nothing waits on it any more.

When a review asked for changes more times than its workflow allows (`on_changes_requested`), the request
says so: "`t-review` asked for changes 2 times. Send the work item back to *Review changes* with what to
fix, or approve the move to *Abandoned*." **Send back** with what to fix sends the work item to the step
that addresses the review, which reads your words; the review then gets one more attempt, and escalates
again if it asks for changes once more. **Approve** abandons it.

## Accept or refuse a change of scope

An agent that needs to touch a path outside its allowed scope asks for it. A small request (a few
files, as the project's policy allows) is granted on its own. A larger one waits for a person: press
**Approve** to widen the scope for this work item, or **Send back** with a reason.

## Complete a task

Some steps are done by a person in the real world: hand over a badge, set up a workstation, sign a
contract. The step shows a form and, often, a sentence to attest.

1. Open the work item. The task's instructions are in **Decision awaited**.
2. Fill in the form. Required fields are listed under "To fill" until they are filled.
3. If the task asks for it, tick **I attest** and the sentence it shows.
4. Press **Done**. The values become fields of the work item, and the next step reads them.

If the task cannot be done, write why in **Why it cannot be done** and press **Cannot do it**.

## Approve a governed action

A write into a system that is not Tranibor (create an account, order a laptop, deactivate a badge) is a
**governed action**. An agent or a workflow proposes it; the people its approval rule names decide; then
the platform runs it, step by step, and undoes what it did if a step fails.

1. Open **Inbox**, choose the action (filter **To decide**), then **Review and decide**. Its page lists
   what it will do, step by step, with the texts and values each step sends. A value written between
   ‹ and › comes from a step that has not run yet, such as the address of an article to be published.
   **This text is not known yet** marks a text the workflow computes when the step runs: the page shows its
   template. Reject the action if you need to read the text first.
2. Press **Approve**, or write a **Reason to reject** and press **Reject**.

Three rules apply:

- **A recent sign-in.** An approval rule may require that you signed in a few minutes ago. If you did
  not, the console sends you through your identity provider again, then brings you back.
- **Not your own proposal.** The person who proposed the action, or who owns the agent that proposed
  it, does not decide it.
- **Send it later.** On what a workflow sends, fill in **Send on** before you approve. The button becomes **Approve,
  send on that date**, and nothing goes out until then. To change your mind, open the action again, give a reason and
  press **Do not send it**. Stopping the work item stops it too; pausing it holds it.
- **Several approvers.** A rule may ask for two different people.

If the work item is stopped or abandoned, or the project is archived, before you decide, the action leaves your
inbox and can no longer be approved: nothing is sent.

Some services, such as X or LinkedIn, know people and not organisations. The page then says that approving
sends **from your own account** there. If that account is not connected, the approval is refused with a link to
connect it, and the action keeps waiting; when several accounts are missing, each has its link. Once the
account is connected, you are back on the action's page, where you approve. With several approvers, the last
one's account is used.

The action's page then shows its journal: every effect, its attempts, its answer or its error. When a
step fails, the steps before it are undone; a step that declares nothing to undo it, such as a read, is
marked **left as it is**.

## Approve a production release

A workflow that deploys with Argo CD asks for an approval like any other action: open it from the **Inbox** or
**Approvals**, read what would be created, updated and deleted, at which commit, then approve or reject. What you
approve is what runs, even if a commit is pushed meanwhile.

A work item whose workflow still names a release train (removed) does not deploy: it asks a person what to do.
Migrate it to a newer version of its workflow, move it on, or stop it.

## Deadlines and escalations

Every human step can carry a deadline (`sla_hours` on the group, `timeout_hours` on the transition).
The inbox puts overdue requests first. When a step times out, the work item goes where its workflow
says, usually **Needs a human**, and from there a person decides to resume or abandon it.

## A step addressed to a person

A human actor may name a person instead of, or as well as, a group:

```yaml
actors:
  approver: { type: human, user: lea@example.com, group: approvers, sla_hours: 8 }
```

With `user` alone, only that person answers. With both, the person is asked first; once the step's
deadline (`sla_hours`, 24 by default) has passed, a member of the group may answer too. The work item
shows **Assigned to** with the person or the group. Validating the workflow in a project warns
(`actor.user_unknown`) when the person is not a member of the organisation.

## Reassign a waiting step

An **organisation admin** sees **Reassign** next to **Assigned to** on a waiting step. Choose a member
of the organisation, a group, or both, and say why. The new assignee replaces the workflow's actor for
that request only; the workflow does not change. The audit log records `workitem.request.reassign`, with
who it was addressed to before and after, and the reason.

## Who decides when nobody can

A step addressed to a group that nobody carries, or to a person who left, would wait forever. An
**organisation admin** may answer any step; doing so when it is addressed to someone else is recorded in
the audit log as an override (`workitem.decision.group_override`), with the group or person it bypassed.

## Decisions stay in the console

A `/tranibor approve`, `reject` or `answer` comment on an issue does not decide anything. Tranibor
replies on the issue with a link to the inbox. A decision is taken by a signed-in person, in the
console or with their own token.

## What can go wrong

| Message | What it means |
| :-- | :-- |
| "deciding needs at least the developer role" | You are a viewer on this project |
| "this step is addressed to the group … only its members answer it" | You do not carry the step's group at your last sign-in; sign in again after your identity provider adds you, or ask an organisation admin |
| "this step is addressed to … only that person answers it" | The step names a person; ask them, or an organisation admin to reassign it |
| "this step is addressed to … first: the group … may answer it once its SLA has passed" | The named person has until the deadline; after it, the group may answer |
| "reassigning a waiting request is an organisation administrator's gesture" | Ask an organisation admin |
| "no human request is pending on this work item" | Someone decided before you, or the work item moved on |
| "this action can no longer be approved: its work item ended …" (or "its project is archived") | What the action was proposed for is over. Nothing was sent; reject the action to close it |
| "approving a release needs the approver role" | Ask a project owner for the role |

## Take charge of a work item

An open work item always has a **responsible person**: the one who carries it, beside whoever started it. On the item
page, **Responsible** shows who holds it and offers what you may do. When nobody was named, the project's own rule
offered it to someone: the page then says "by default, not accepted yet". See
[Who answers for a work item](projects-and-members.md#who-answers-for-a-work-item).

- **Take charge** when nobody took it yet: nobody holds it, or it was only offered by default to someone else.
- **Accept** or **Refuse** when it is offered to you. An offer gives you nothing until you accept, and only you
  accept, from your own session signed in less than ten minutes ago.
- **Hand over** (the holder) or **Assign** (a project owner or an organisation admin) offers it to a member, with a
  reason. **Release** lets go. What is refused or released goes to the project's tech lead.

On the board, **Mine**, **Free to take** and **All** choose whose work items are shown; each card says who holds it.

```bash
tranibor items mine                 # what you hold and what is offered to you, across your projects
tranibor items claim <item-id>      # take charge of an item nobody took yet
tranibor items accept <item-id>     # accept an offer (run `tranibor login --fresh` when asked)
tranibor items release <item-id> --reason "On leave."
```

A claim from an API token is only an offer, and accepting needs `tranibor login`: a token never accepts for you.

## Go further

- [Work items](work-items.md): what happens after your decision.
- [Workflows](workflows.md): where a workflow names who decides.
- [Governed actions](../../usage.md#4-bis-governed-actions), in depth.
