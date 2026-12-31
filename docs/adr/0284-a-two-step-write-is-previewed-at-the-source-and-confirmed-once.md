# 0284 — A two-step write is previewed at the source and confirmed once

- **Status**: accepted, 2026-12-10; story S63-129; extends
  [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md) (S63-121,
  a write of an opened connector is a card the person confirms) and
  [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md)
- **Concerns**: `packages/adapters/.../specs.py` (the `mcp` type's `config.confirm_argument`, `_mcp_check`),
  `services/broker.py` (`two_step_argument`), `services/conversation_actions.py` (`Proposable.confirm_argument`,
  `propose`, `_source_preview`, `_confirm_reached`), `services/conversation_toolset.py` (a read's argument);
  touches [ADR 0254](0254-a-tool-s-definition-is-pinned-whole-and-its-drift-is-looked-for-on-a-schedule.md)
  (none: the definition is still pinned whole, the argument is read from the pinned schema)

## Context

Some MCP servers protect their sensitive writes with a flag of their own: ada's tools take `confirm` (default
`false`); without it the server runs `_dry_run` (a savepoint rolled back) or `.preview` and answers what it
WOULD do, with a 200. Ask called a confirmed write with the arguments the model had given and no `confirm`:
the server answered its preview, the platform read the 200 as success and the card said `executed` although
nothing was written. The model then had to propose again. The flag was also visible to the model, which could
set it.

## Decision

1. **Explicit declaration, at the connector.** The `mcp` connector type takes `config.confirm_argument`: the
   name of the boolean argument the server's writes preview on while it is false and apply once it is true
   (an identifier, at most 64 characters, validated by `_mcp_check`; the settings form is generated from the
   type's schema, so it appears there). It applies to an operation only when that operation's input schema
   has the property with `type: boolean` (`broker.two_step_argument`). It is never detected from a schema: a
   `dry_run`, `apply` or `confirm` flag only promises that nothing happens when it is false if the
   administrator says so. A per-operation platform argument was rejected (about 25 ticks for ada, a contract
   change, and a rediscovery resets it).
2. **The model never sees it, never sets it.** The property and its `required` entry are removed from the
   schema a write is offered under, and its description says the platform previews it at the source and
   applies it when the person confirms. A value the model sends is dropped before the arguments are checked
   and stored; the stored arguments (and `_same_proposal`) never carry it.
3. **The proposal calls the write, as the person, with the argument false** (`_source_preview`): the same
   identity, booking (ledger line, count, `tool.called`) and network policy as any call. What the server
   answers is the card's `diff` (data the person reads, never instructions); the existing card path renders
   it. Unlike `<operation>_preview` ("an aid, not a condition"), a failed dry-run files **no card**: an error
   result, 422 (identity, no account), 403, 429, 502. The model is told why, the server's words framed as
   data and withheld when the injection guard suspects them, and a person with no account gets the connect
   link, as a read does.
4. **The confirmation calls it once with the argument true.** `_confirm_reached` (and the inline need write's
   confirmation) removes the argument, computes the idempotency key (`action_key`) without it, so the key is
   the same with and without two-step, then sets it to true. The "already confirmed" guard is unchanged. The
   dry-run's answer is never consent: confirmation never reads `diff`. An action proposed in two-step mode
   whose connector no longer declares the argument, or whose schema lost it, is answered 409 `not_available`
   and not executed.
5. **Reads are hardened.** A read whose schema has the declared argument is called with it forced to false
   (`TurnToolset._answered`), so a write the administrator classed as a read cannot apply.

## Consequences

- One person's gesture, one confirmation: the card shows what the server says it would do, the click applies
  it, and the card says `executed` only when it ran.
- ada's preview keys (`next`, `preview`) show as card lines "Would change: ...". Accepted; they are text.
  Amended below: a source may make its own card.
- Nothing changes for a connector without the declaration: no dry-run, the call is as before.
- **Outside Ask.** Runs' governed writes (`effects._platform_arguments`) hit the same silent no-op, but forcing
  `true` there would claim a person approved an `allowed`, autonomous call. Out of scope; filed as finding
  #3033 and an open question for a later ADR.
- Two optional follow-ups, each a contract change: a `confirm_argument` in `plugin-server.schema.json`, and a
  badge on the Ask administration page.
- Not proven live against the real ada server.

## Amended 2026-12-29 (S63-186): the source may make the card

Shown field by field, a preview read as a dump: the arguments, then the same values again under the server's own
names, in English, each prefixed "Would change:", even for a creation. The platform cannot word a trade it does
not know, and the server can. The preview's structured answer may therefore hold a `card`
(`services/source_card.py`): a `title`, `lines` (`label`, `value`) and `groups` (`title`, `items`), where a text is a
string or an object of language to text and `en` is needed. The console then shows that card in the person's
language, and the operation and its arguments folded under *Details*.

- **What stays the platform's**: where the write goes, that it cannot be undone or reaches outside, and the
  arguments as they are sent. A card consents to nothing, and the confirmation still never reads it.
- **Whole or not at all.** A card past the bounds, or of another shape, is not shown cut: the preview is shown
  field by field, as for a server that makes no card.
- **What it rests on.** The words are the server's, as its preview's already were (decision 3): the administrator
  who declares `confirm_argument` takes its word for both. The arguments one click away let the person check.

## Amended 2026-12-30 (S63-187): the card shows a difference

A change told as a sentence ("Client → Archived"), and a long list as bullets, are slow to check. A card may now also
hold `before` on a line, the value it replaces; a `table`, a row for each record, whose cells may hold `before` too; and
an `effect` (`create`, `change`, `delete`) that marks what comes, what changes and what goes. The console strikes the old
value and marks the new one, in colour and in words for who does not see it. The rule stands: whole or not at all. The
difference is the source's word, as the rest of the card is: the platform compares nothing itself.
