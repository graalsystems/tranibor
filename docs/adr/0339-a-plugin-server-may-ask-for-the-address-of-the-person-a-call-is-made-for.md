# 0339 — A plugin server may ask for the address of the person a call is made for

- **Status**: accepted, 2026-12-21 (the product owner's decision of 2026-12-20: a BoondManager connector may check
  that the user token a member typed is their own; proposed on 2026-12-20, released in 0.33.6, and in service on
  the product owner's instance since 2026-12-21)
- **Concerns**: `plugin-server.schema.json` (`member_email`), `services/member_secrets.py` (`headers_for`),
  `services/plugin_servers.py` (`declare`); amends [ADR 0278](0278-a-plugin-server-may-ask-each-member-for-a-secret-of-their-own.md) §5 and §8

## Context

ADR 0278 lets a plugin server ask each member for a secret of their own: BoondManager's API user token. The
platform sends it on a call made for that person, and the source answers with that person's rights. Nothing
checks that the value a member typed is theirs: a member who types a colleague's token reads, and writes, as
that colleague, and the audit names the member. ADR 0278 §8 left "validating the value against the source"
open: only the server can, and it does not know who the call is made for. It receives the secret, never the
person.

The source can say whose a token is (BoondManager's `GET /application/current-user` answers the account's
login and e-mail address). The server needs the other half: the address of the person the platform made the
call for.

## Decision

1. **A server declares it.** `plugin-server.schema.json` gains an optional boolean `member_email` (default
   false). It is copied to the connector with the server's other fields (`plugin_server.member_email`). Absent
   or false: nothing below applies.
2. **The address travels with the person's secrets, and only with them.** When the platform sends a person's
   `X-Tranibor-Member-Secret-<field>` headers (ADR 0278 §5) to a server that declares `member_email`, it also
   sends that person's address in `X-Tranibor-Member-Email`. A call with no person, a person who has set no
   secret, and a server that does not declare it receive no address. There is no former twin (ADR 0226).
3. **It is not a secret and not a field.** The address is the member's identity at the platform, already
   known to the organisation that installed the server. It is not given to the redactor and not listed in the
   audit's `member_secrets`, which names the fields a member typed.
4. **The server decides what to do with it.** The platform does not compare anything. A server that checks
   refuses a call whose secret belongs to someone else, with an error that says so; whether it checks may be
   an option of its own configuration.

## Alternatives rejected

- **Validating the value when the member types it.** The platform would have to call the server outside any
  call, and a value valid when typed may be swapped later; the check belongs to the call that uses it.
- **Sending the address on every call to every plugin server.** A server that has no use for it would receive
  personal data it never asked for.
- **The member types their address at the source as a second field.** It is what the member says, not what the
  platform knows; a member who types a colleague's token types the colleague's address too.

## Consequences

- BoondManager's plugin can refuse a call made with a colleague's token (an option of its configuration).
- The token itself stays as guessable as the source makes it: a server that holds the organisation's
  `client_token` and `client_key` can still sign for any user. This ADR closes the member's mistake or
  misuse, not the source's design.
- Contract change: `member_email` in `plugin-server.schema.json` (additive). No migration.
