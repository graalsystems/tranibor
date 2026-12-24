# 0327 — A person chooses the model of a discussion among those the organisation allows

- **Status**: proposed, 2026-12-03, by the product owner's request of that day on the Ask screen ("I cannot
  change the effort or the model?"), story S63-92
- **Concerns**: the conversation (`agent_sessions.model_choice`, `ConversationSummary.model` and
  `resolved_model`, `ConversationUpdate.model`, `ConversationMessageCreate.model`, `MyConversationOpen.model`),
  `GET /me/conversations/models`, `services/conversation_models.py`, the Ask composer's model chip, `tranibor
  ask --model` and `tranibor chat --model`; builds on [ADR 0060](0060-a-gateway-agnostic-model-catalogue.md) (the catalogue),
  [ADR 0257](0257-permissions-are-rules-a-person-can-read.md) (`model(...)` rules) and mirrors
  [ADR 0255](0255-an-agent-a-step-and-a-conversation-carry-a-reasoning-effort.md) §2 (a conversation's effort)

> **Amended by [ADR 0361](0361-the-box-of-a-discussion-shows-one-mode-and-names-its-objects.md)** (2026-12-23): the screen — the Ask box shows one mode (a model and an effort) in place of the model's chip; the exact model stays one step away, in the same menu. The rules and the API are unchanged.

## Context

A discussion runs on the model its assistant version names (`profile:standard` for Ask), resolved once when
it opens (`agent_sessions.model`). A person can now set the effort of a discussion (ADR 0255, S91-15) but
not its model, while every chat they compare Ask with offers both. The organisation already says which
models an agent may be given (`GET /orgs/{org}/models/usable`), and the permission rules can forbid a model
at any level; nothing lets a person pick among what is allowed.

## Decision

1. **A discussion carries a chosen model, for that discussion only.** `model` on the opening
   (`POST /me/conversations`), on `PATCH /me/conversations/{id}` and on a message sets it from the next turn
   on; `null` goes back to the assistant version's (on an opening that reuses the latest open discussion
   too); a field left out changes nothing. It is never written
   back to the agent version. The conversation returns `model` (the choice, null: the version's) and
   `resolved_model` (what the turns call).
2. **What may be chosen** (`GET /me/conversations/models?org=` or `?conversation=`) is what an agent of the
   organisation may be given (ADR 0060: enabled catalogue entries for the usage `agent`, plus what the gateway
   lists in `open` mode), restricted to chat models that call tools (a turn calls tools; an embedding, decision
   or realtime model would fail it), and, for a discussion, to what the permission rules of its levels allow
   (the organisation's ceiling, the project's policy, the assistant version's `permissions`, ADR 0257). Each
   entry has a label (the catalogue's display name, else the name in words; a tier alias of the product,
   `platform/standard` and the like, with no display name of its own reads as the upstream model it calls,
   never as the tier's word), one line (the catalogue's note,
   else its profile's sentence), a profile `fast`, `balanced` or `most_capable` (the organisation's tier
   `cheap`/`aux`, `standard`, `strong`, else read from the family's name, else none) and what it can do
   (`vision`, `reasoning`). With a discussion, `default` names the version's model. The `aux` tier's alias
   (the platform's side jobs, ADR 0060 §5) is not listed, and names that call the same upstream model are
   listed once (the version's default if it is one of them, else the one an administrator named, else the
   first by name); the others are still chosen by name.
3. **Anything else is refused `422` with the code `model_not_choosable`**, before anything is written or
   called, the reason in the detail (the catalogue, or the rule that refused it). The same resolver as the
   version's model (catalogue policy, gateway listing) resolves the choice; a name without a `/` is resolved as
   itself, never through a project profile or a tier that shares its name.
4. **The turn uses it everywhere the version's model was used.** The choice is resolved at once into
   `agent_sessions.model`: the turn's key is minted for it, the gateway is called with it, the effort is
   translated for it (ADR 0255 §3), the context window is read for it, and the ledger books it. A change is
   journaled `conversation.model` (`chosen`, `model`, `before`) and every `turn.started` names its model.

## Consequences

- A person can trade speed for depth per discussion without an administrator; what an administrator disables
  or forbids leaves the list and is refused at the next choice. A discussion that chose a model an
  administrator disables or a rule forbids later has its next turn refused `model_not_choosable` before any
  key is minted or model called; its person chooses another, or the default.
- The profile words are a guess when no tier names a model; a wrong guess is a code change, not a contract one.
- The console shows the chip only when more than one model may be chosen (or when the discussion's choice has
  left the list, so it can go back to the default), in both composers: the Ask home's, where the choice goes
  with the opening (`POST /me/conversations`) and the effort in the `PATCH` that follows it (the model
  goes there only when it changed after an opening whose send then failed), and the default is named
  without a model (no discussion, hence no assistant version, exists yet), and the thread's. Amends ADR 0236
  §6 for that chip only: its name and its accessible label say "Model" (as S63-87 let an answer's details
  name it); every other Ask message, the chip's own lines included, keeps the word out.
- The terminal takes the same choice: `tranibor ask --model` sends it with the turn's message, `tranibor
  chat --model` with the opening of each discussion the workspace opens (`POST /me/conversations`), and with
  the first message of one it resumes (`--conversation`) or opens for a named assistant; `--model default`
  sends `null`.

## Alternatives rejected

- **Letting the person type any gateway model.** The organisation's catalogue is the boundary (ADR 0060 §6).
- **Choosing a profile (`fast`/`balanced`/`strong`) instead of a model.** It hides which model answers and
  cannot name a model no tier holds; the profile is shown as the model's description instead.
- **A per-person default model across discussions.** Not asked; a later decision if it is.
