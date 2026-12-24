# 0376 — Notices leave in the organisation's language, from a French catalogue of their own

- **Status**: proposed, 2026-12-24
- **Concerns**: `apps/api/src/tranibor_api/services/notice_words.py`, the personal notices of
  [ADR 0246](0246-a-person-is-told-in-person-by-a-link.md) and Web Push of
  [ADR 0194](0194-a-person-s-devices-are-told-by-web-push.md); widens the exception to
  [ADR 0046](0046-english-everywhere.md) that [ADR 0241](0241-the-console-speaks-its-person-s-language.md)
  keeps to the console's catalogue

## Context

The console speaks French to who reads French, and every message the server sends is English: the notice on a
phone, in a chat or in a mailbox is where a person who reads little English is asked to decide. ADR 0241 leaves
the API's notices out, and allows French in the console's catalogue only.

## Decision

1. **One server-side catalogue**, `services/notice_words.py`, marked `lang: fr-ok-file`: the titles and lines
   of the personal notices and of Web Push. No other server text is translated by it.
2. **English is what is built and stored.** A notice's words are changed where it leaves; anything without a
   translation leaves in English. No migration, no change of a contract.
3. **The language is the organisation's** (`Org.language`, ADR 0241). A person's own choice lives in their
   browser and the server does not know it; storing it is a later story, which only changes where the language
   is read.

## Consequences

- A French organisation reads its notices in French, including by a member whose console is in English.
- A new kind of notice needs its French: a test holds the two tables to the same kinds and fixed lines.
- Still in English: the API's error sentences, the chat and e-mail adapters' button (`Open in Tranibor`), a
  project's place notices, and the e-mails of task deliveries.

## Alternatives discarded

- **The person's `Accept-Language`**: a notice leaves from a loop, without a request.
- **Translating in each adapter**: the words would be in as many places as there are channels.
