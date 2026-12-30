# 0388 — A source that renews no token is connected until its token ends

- **Status**: accepted, 2026-12-27, by the product owner (story S100-15)
- **Concerns**: `apps/api/src/tranibor_api/services/connected_accounts.py`; amends
  [ADR 0135](0135-a-tool-call-may-carry-the-person-s-identity.md) points 1, 3 and 6 for `user_consent`

## Context

A person connects their account once and the platform keeps a refresh token (ADR 0135). A source that sends none was
refused: "the source sent no refresh token: ask for an offline scope". That is right for a source that has such a
scope, and a dead end for one that has not. LinkedIn gives refresh tokens to approved partners only; an ordinary
application receives an access token that lives 60 days. Nobody could connect LinkedIn without a partnership.

A second refusal hid behind the first. The platform always binds the authorization code with PKCE. LinkedIn documents
PKCE for native applications, and several independent projects report that it answers `invalid_client` to a web
application that sends a `code_verifier` with its secret.

## Decision

1. **Without a refresh token, an access token that lives seven days or more is kept until it ends.** It is sealed as
   the refresh token is, under its own name (`user/<id>/consent-access/<connector>`), so that neither is ever taken
   for the other. Its end is what the source said (`expires_in`), never a guess.
2. **Under seven days, or without a stated life, the refusal stays as it was.** A source that sends an hour's token
   has an offline scope that was not asked: keeping that token would only move the failure to the next morning.
3. **A token that has ended is never sent.** Two minutes before its end the account reads "reconnect", everywhere the
   platform looks at it: the list, the check before an approval, a delegation. The call fails with
   `account_not_connected`, says that this source does not renew its token, and names the page.
4. **What ends a connection ends both kinds.** Disconnecting, erasing a person and merging two accounts delete the
   sealed token, and the source is asked to revoke it as what it is (`token_type_hint`). Connecting again replaces the
   sealed token and asks the source nothing (corrected 2026-12-28, S100-19): a source may end the whole grant with one
   of its tokens (RFC 7009 §2.1), which would cut the connection just made. The former token is no longer held here and
   dies at its own end; who wants it dead at once disconnects first.
5. **A connector may say `pkce: false`**, for a source that refuses the verifier. It is accepted only with a client
   secret: without either, a stolen code would be enough to connect as the person. The signed state and the cookie
   that binds it to the browser stay in every case. PKCE remains the default and is not dropped after a failure: a
   source that could make the platform fall back would choose its own protection.

## Alternatives rejected

- **Ask the administrator to become a partner.** It takes weeks, and LinkedIn does not grant it for this use.
- **Let the person paste a token.** It passes through a clipboard and a form, and nothing says when it ends.
- **Retry without the verifier when the source answers `invalid_client`.** The code is spent by then, and point 5.

## Consequences

- With such a source a person connects again every two months. The account's page shows the date (`ends_at`, S100-19),
  and they receive one personal notice five days before it (`account_ending`, S100-23): less than the seven days of
  the shortest token kept, so nobody is told on the day they connect.
- An access token at rest is worth what it allows until its end, without the client secret a refresh token needs. The
  sealing, the owner-only policy and the deletion are the same; the exposure of a leaked store is larger for these
  sources, and bounded by the token's life.
- No migration, and no change to an account connected before.
