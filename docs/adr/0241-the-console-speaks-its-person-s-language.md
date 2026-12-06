# 0241 — The console speaks its person's language: the Ask catalogue grows to the trade users' screens

- **Status**: proposed, 2026-12-01 (finding #2398, found preparing a purchasing demonstration for a
  French-speaking purchasing department)
- **Concerns**: `apps/web/src/lib/i18n` (the message catalogue of
  [ADR 0236](0236-every-member-can-ask-a-house-assistant-installed-started.md) §8), the screens trade users
  read first (the board, the work item's page, the inbox); widens the amendment ADR 0236 made to
  [ADR 0046](0046-english-everywhere.md) and [ADR 0098](0098-english-everywhere-finished.md) from the Ask
  catalogue to the console's catalogue, and to nothing else

## Context

Every label of the console was English, including the ones a buyer reads on each work item ("Needs a
human", "Approve", "Send back", "Escalated: nobody is working on it"). A trade's content can be in the
customer's language: a workflow's state `display`, a work item's title, a memo, a decision's reason. The
console's own sentences could not, so a French page mixed both languages in one banner. ADR 0236 §8 already
gave the Ask screens a typed message catalogue in English and French (`lib/i18n`: `en.ts`, `fr.ts`,
`useMessages`), the locale being the person's choice, else the browser's, with English as the fallback, and
French allowed in the French catalogue only. The rest of the console had no catalogue.

## Decision

1. **One catalogue for the console.** The catalogue of ADR 0236 §8 is the console's, not Ask's only: a
   screen that is translated takes its sentences from `lib/i18n/en.ts` (the reference, keys `area.name`)
   through `useMessages().t`, and `fr.ts` holds exactly the same keys (`tests/i18n-catalogue.test.tsx`).
   French stays in the French catalogue only, each line marked `lang: fr-ok`; code, identifiers, comments,
   tests and documentation stay English (ADR 0046, ADR 0098), and the ratchet stays at zero outside that
   file.
2. **The same locale, the same rules.** The person's stored choice (`tranibor.locale`), else the
   organisation's default language (`Org.language`, set in Administration), else the browser's language, else English. `setLocale` also keeps
   the choice in a cookie of the same name, which the root layout reads: the server and the hydrating
   render use that locale (`LocaleProvider`), so a person who chose French gets a French first paint and
   no hydration mismatch; without the cookie both are English and the detected locale applies right
   after. `<html lang>` follows. The organisation's default language is a setting of the API
   (`Org.language`, audited in `org.update`) that its administrator sets in Administration; the session
   hands it to the console once it has read the organisation (`setOrganisationLocale`).
3. **The trade's content is not translated by the console.** A state's `display`, a field's `title`, a
   work item's title, a memo or a reason are written by the workflow, the plugin or the person, in their
   language; the console shows them as written.
4. **In this order.** First the sentences trade users read on every work item: the next-step banner of a
   work item's page, its decision gestures, and the inbox's headings and gestures; then the board's
   headings and counters; then the shell and the navigation; then the administration. A screen counts as
   translated only when a test renders it in French.
5. **Numbers and dates** follow the locale too: `lib/format.ts` and the `lib/` helpers that build a
   sentence outside a hook read the locale the render resolved (`renderedLocale`, `tl`). It is English on
   the server, where one module serves every request, and through hydration, so both passes agree; once
   hydrated, `LocaleProvider` re-renders every reader in the person's language.
6. **Gestures that cannot be undone stay behind.** A translated gesture keeps its order and tone: an
   approval whose Approve abandons the work item (`gives_up` in the request's payload, #2401) is the last
   gesture, in the danger tone, and confirmed.

## Consequences

- A French-speaking buyer reads a work item's banner, its gestures and the inbox in French; the rest of
  the console stays English until its turn, and says so in no other way.
- A developer adds a sentence once, in English, with a key, and its French in `fr.ts`: a missing key is a
  type error, and a key missing from `fr.ts` fails the catalogue test.
- Two languages per page remain where the trade's content is written in another language than the
  person's: the console does not translate a workflow.
- English ships with every page; another language is a chunk of its own, fetched when a person reads it
  (`loadCatalogue`): the server and `LocaleProvider` wait for it, so the first paint and hydration agree.
  A language's name in the picker is written in that language without its catalogue (`LANGUAGE_NAMES`).
- The whole console is in the catalogue, one message module per area (`lib/i18n/messages/<area>.{en,fr}.ts`);
  `tests/i18n-catalogue.test.tsx` fails on a key left in English, except the few words French writes the
  same (`SAME_IN_FRENCH`), and on a placeholder the French drops.
- The e-mails and notifications the API sends, the API's own error sentences and the editor extension
  are not covered here.
