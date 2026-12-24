# 0364 — An extension tells the administrators through the personal notices

- **Status**: proposed, 2026-12-24
- **Concerns**: `extensions.declare_notice_kind`, `services/administrator_notices.py` (new),
  `services/personal_notices.py` (`queue`); builds on
  [ADR 0246](0246-a-person-is-told-in-person-by-a-link.md) and
  [ADR 0360](0360-an-extension-may-ship-the-audit-log-to-several-destinations-and-the-retention-waits-for-each.md)

## Context

An extension that runs something in the background, such as the audit destinations of ADR 0360, learns that
it has stopped working and can tell nobody: the notices of the core are a closed list of kinds.

## Decision

1. **An extension declares a kind once**, with its title and its line (`extensions.declare_notice_kind`). The
   name may not be one of the core's; the words are one line each and hold no URL.
2. **It tells the administrators** (`administrator_notices.tell_administrators`): those of one organisation,
   or those of the platform, meaning the administrators of every organisation and the addresses the extension
   names as such. It gives a reference and a console path without a query, and no text: a message cannot
   carry a secret.
3. **Nothing else is new.** One personal notice per administrator, in the existing table: their order of
   channels applies, an empty order included; (person, kind, reference) says it once; retries and
   `undelivered` are those of ADR 0246. No migration, no contract change, no console change.
4. An extension detects the seam by `extensions.NOTICE_FEATURES`, never by a version.

## Alternatives

| Alternative | For | Against | Verdict |
|:--|:--|:--|:--|
| A declared event of ADR 0294, routed by the organisation | reaches a shared channel | nobody is told until a destination is configured, and there is none for the platform | **Refused** here; it can be added beside |
| The caller passes the title and the line | more precise messages | what a receiver answered, or a secret, could travel | **Refused** |

## Consequences

- An organisation that offers no notice connector gets the notice recorded as `undelivered`: the extension's
  own screen stays the place where the state is read. There is no in-console list of personal notices.
- An administrator known only by a group claim, with no membership row, is not told.
