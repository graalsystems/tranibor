# 0391 — An app is the screens a partner ships for people who never open the console

- **Status**: accepted, 2026-12-30 (stream S112)
- **Concerns**: `packages/contracts/schemas/app.schema.json`, the plugin content kind `apps`, `/a/{org}/{app}` in the
  console, the routes under `/me/apps`; amends [ADR 0032](0032-admin-sections-by-manifest.md) (screens as data,
  now for a partner's customers), [ADR 0193](0193-the-phone-is-a-surface-of-the-platform.md) (no install flow: an app has
  one), and [ADR 0301](0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md) point 9
  ("the console listens to nothing the page says"), as [ADR 0314](0314-an-artifact-with-data-keeps-its-own-records-and-reaches-them-through-the-console.md) did for records: one more relay,
  with its own closed list of messages

## Context

A partner builds agents and workflows for small businesses: a plumber, an electrician, a cleaner. The person who
decides there has a phone and ten minutes. They have to see what waits, change a sentence, press Send, dictate a
quote. The console shows projects, workflows, runs, agents and costs: none of it is theirs to know.

Three things exist and none is this one.

- **An artifact** (ADR 0295, 0301, 0314) is content. A model writes it, a person or a work item owns it, each version is
  another document. It reaches its own records and nothing else, because nobody reviewed its code.
- **An assistant** (ADR 0133) is a discussion. It is shipped, versioned and installed as an app must be, but a person who
  has six reminders to send wants six cards, not a conversation about them.
- **An administration section** (ADR 0032) is screens as data. Its blocks name raw API paths, which run with the
  session of the administrator who looks at them.

## Decision

1. **An app is a content kind of a plugin**: `contents.apps`, a YAML file validated by `app.schema.json`, beside the
   agents, the workflows and the assistants it shows. It is versioned, signed and installed with them. It is not an
   artifact, and no model writes one at run time.
2. **A screen is a list of blocks** of a closed list: `text`, `total`, `decisions`, `list`, `agenda`, `start`,
   `conversation`. A block says which work items it shows (a workflow, its states, four simple conditions), what a card
   shows (references to fields and outputs, no expression), and what may be done.
3. **Three gestures, and no other**: take a decision a workflow waits for, start a workflow, talk to an assistant of the
   plugin. A screen writes nothing by itself. A need that fits none of the three is a workflow to write, not a block to
   add.
4. **The server reads the declaration, the client never sends it.** A request names a screen and a block. The API reads
   what they declare in the installed version and answers cards. No workflow, state, filter or project comes from the
   client, so nothing a client changes widens what it reads.
5. **A custom page draws the blocks of its screen.** `page:` names one HTML file the partner wrote. It runs in the frame
   of ADR 0301, asks for the screen's blocks by their ids, and gets what the platform's own drawing would get. It has no
   data, gesture or right that its declaration does not have. Two consequences:
   - where pages do not run (the organisation closed them, no content origin, an old phone), the platform draws the
     same blocks itself, and the screen still works;
   - reviewing what a page can do is reading its YAML, not its script.
6. **A page asks, the platform confirms.** A gesture a page asks for opens a sheet of the platform, outside the frame,
   that shows the card as the server gives it and the exact text that will be sent. One press on a platform-drawn
   block is two presses on a custom page. This is the price of drawing one's own screen, and it is a good reason to use
   blocks.
7. **What leaves is approved once, by the person's gesture.** In a console, a workflow's write to a connector waits for an
   approver. Here the person who presses Send is the approver, and a second approval would wait where nobody looks. An operation
   gains a third policy between `allowed` and `approval`: `after_person`. A person's decision is a permit for the one
   action that follows it directly, spent once, checked when the action is proposed against what was decided: the same
   work item, the same step, the same values. By any other way in (a retry, a timeout, an escalation, an agent, a
   workflow somebody edited), and for any call that is not a transition's action, `after_person` means `approval`: the
   message waits for the partner, and nothing leaves. A check of the workflow's drawing was the first idea. It was
   dropped: a state is entered by more ways than its arrows show, and a drawing can be changed in a project.
   `microsoft-365-desk` already has the shape: a person answers, then the platform sends.
8. **One renderer.** The screens are web pages, under `/a/{org}/{app}`, that install on a phone's home screen. The
   Android application (ADR 0394) shows these same pages and adds what a browser cannot do. There is no second drawing
   of the blocks in Kotlin.
9. **The app's own words are data too**: `texts` translates them, as in ADR 0032. The core names no trade: "quote",
   "reminder" and "site visit" are the plugin's words.

## Consequences

- A partner who knows YAML ships an app without writing any script. One who wants their own drawing writes one page and
  keeps the platform's reading, rights and record.
- The list of blocks will be asked to grow. A block enters it when two apps need it and it stays inside point 3.
- The manifest refers to a workflow's states and transitions. The two ship in one plugin at one version, and an
  installation pins that version (ADR 0393), so they never diverge.

- The permit compares the values the person's form held and the versions of the outputs they saw. A value outside the
  form, such as an address, can still be changed in the console in the seconds between the press and the sending, by
  somebody of the partner who may edit the work item. The record names them.

## What this does not do

- No visual editor of screens. The preview (`tranibor app preview`) is the loop of the partner.
- No offline use beyond a page that says there is no network.
- No free query, chart or export block. A chart is a custom page's to draw from a `list`.

## Alternatives

- **An artifact with a decision capability.** It gives the power to act to code nobody reviewed, owned by a person,
  changed by any discussion. The guarantees of ADR 0301 were written for a page that can do nothing.
- **The partner builds their own site on the public API.** It is possible today with an API token. The partner then
  holds a token that decides for their customers, builds sign-in, notifications and an audit trail, and every
  customer trusts that code. A partner who wants it can still do it.
- **Blocks only.** Simpler, and enough for the first customers. It would send any partner with a taste of their own to
  the previous alternative. Point 5 keeps them at no cost in rights.
