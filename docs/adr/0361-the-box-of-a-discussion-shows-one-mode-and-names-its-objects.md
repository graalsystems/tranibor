# 0361 — The box of a discussion shows one mode, and a message names its objects

> **Amended by [ADR 0362](0362-a-skill-may-belong-to-a-project-or-a-person-and-a-discussion-uses-it.md)**: `@` names every object the
> person may open (§4), and `/` also lists the skills of the person, the project and the organisation (§5).

- **Status**: accepted, 2026-12-24 (proposed on 2026-12-23, product owner's request of the same day: a review of the Ask screen beside
  another vendor's assistant pane, then "do everything" on its recommendations); stories S63-166 to S63-176
- **Concerns**: the console's Ask box on the home and in a discussion (`components/ask/`), `GET /me/suggestions`,
  `GET /me/conversations/models`, `ConversationMessageCreate.mentions`, `ConversationMessage.mentions`; amends the
  screens of [ADR 0255](0255-an-agent-a-step-and-a-conversation-carry-a-reasoning-effort.md) and
  [ADR 0327](0327-a-person-chooses-the-model-of-a-discussion-among-those-the-organisation-allows.md), builds on
  [ADR 0230](0230-a-discussion-is-about-something-everything-a-project-or-a-work-item.md) and
  [ADR 0266](0266-the-console-searches-every-kind-in-one-request-and-asks-from-the-same-box.md)

## Context

The box asks for an effort, a model, sources and a scope before the first question. On the first operator's
production, over the 39 Ask discussions of 23 November to 23 December 2026, the effort was set in none, the scope in
none and the model in two; 29 stopped after one question. The sample is one account and holds technical checks, so it
gives a direction, not a habit. The home and the discussion each have their own box, which have drifted apart. The box
has no way to name an object: the person types a key and the assistant searches for it.

## Decision

1. **One box.** The home and the discussion draw the same `Composer`; what differs is passed to it.
2. **One mode.** The box shows *Fast*, *Balanced* or *Thorough* in place of the effort and the model. A mode is a pair
   the console writes on the discussion, through the fields that exist: *Balanced* clears both (the assistant
   version's own choice), *Fast* is the first allowed model of profile `fast` with effort `low`, *Thorough* the first
   allowed model of profile `most_capable` with effort `high`. A mode no allowed model answers is not shown. A pair
   that is none of the three reads *Custom*. The exact model and effort stay one step away, in the same menu. Nothing
   is chosen per question, so no mode is called *Auto*: a change of model makes the provider read the whole
   discussion again, and the menu says so once the discussion has begun.
3. **A suggestion fills the box, everywhere.** It never sends, so it can neither lose what was typed nor spend. The
   suggestions follow the scope chosen on the home and name what moved (a work item's change), never a project whose
   settings were edited, and never an archived project. They are computed, not written by a model.
4. **`@` names an object.** A message carries `mentions`: at most ten `{kind, ref}` of a project, a work item, an
   artifact or a knowledge base. The server resolves each as the person, refuses the message (422) when one is not
   readable, without saying whether it exists, and adds to the turn a note with the kind, the reference and the title,
   as data, never the content: the assistant reads it with its own tools, under the person's rights. A mention says
   what the message is about; it is not a fence, as the scope is not (ADR 0230 as amended).
5. **`/` lists six gestures, no more**: research, ticket, document, summary, blocked, waiting. Each one turns on an
   existing switch or writes a visible sentence the person may edit. None is a new power, and none writes without the
   card that already asks for a confirmation.
6. **Confirmation stays.** The other vendor's automatic approval is not taken: every write of a discussion is still
   confirmed by its person.
7. **A question written during an answer waits.** One at most, visible, cancellable; it is sent when the answer ends,
   and goes back to the box when the turn fails or is stopped.

## Alternatives rejected

- *A model that routes each question to a model.* It pays the discussion's context again at each change.
- *Follow-up questions written by a model.* A call per answer for a line few people press; the next gestures are fixed.
- *`@` typed as text only.* The assistant would search for a name, and two objects may share it.

## Consequences

- `mentions` is additive to the contract; a client that sends none sees no change. `effort` and `model` keep their
  meaning for the API, the terminal and the embedded component.
- The suggestion keys gain one (`item_moved`) and `find_in_documents` is no longer proposed; its sentence stays in the
  clients for an older server.
- What this does not settle: who uses Ask first. A better box proves nothing while one account uses it.
