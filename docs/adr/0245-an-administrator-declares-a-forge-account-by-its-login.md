# 0245 — An administrator declares a forge account by its login, on GitHub unless told otherwise

- **Status**: proposed, 2026-11-29 (asked by the product owner on 2026-11-29: "only the login; GitHub by
  default, another instance as an option")
- **Amends**: [0161](0161-a-member-links-their-forge-accounts.md) §5 (an administrator's declaration)
- **Concerns**: `packages/adapters` (`forge_accounts.lookup_user`, `fakes/forge_accounts.py`), `apps/api`
  (`services/linked_accounts.resolve_login`, `POST /orgs/{org}/members/{user_id}/linked-accounts`),
  `packages/contracts` (`LinkedAccountDeclare`), `apps/web` (`components/accounts/member-linked-accounts.tsx`)

## Context

ADR 0161 §5 lets an organisation administrator declare a member's forge account "by numeric id and login".
The console asked for both, plus the forge and the instance, on every member: five fields where an
administrator knows one, the login. The numeric id had to be looked up by hand
(`https://api.github.com/users/<login>`), and a mistyped id silently named someone else's account, which is
the very risk ADR 0102 matched on the id to avoid.

## Decision

1. **A declaration names a login; the forge gives the id.** `external_id` becomes optional in
   `LinkedAccountDeclare`. Without it, the API reads the forge's **public** user by login, without a token
   (`GET /users/{login}` on GitHub and Forgejo, `GET /api/v4/users?username=` on GitLab), and records the
   numeric id and the login **as the forge spells it**. With it, nothing changes: the id is recorded as given.
2. **Only the id is ever matched**, as ADR 0161 §2 says. The login is read once, at the declaration, and
   never compared afterwards: a later rename at the forge does not move the link.
3. **The link stays NOT verified.** A public profile proves the account exists and which id it has, not that
   the member holds it; only the member's own sign-in (ADR 0161 §3) turns it verified.
4. **GitHub at github.com is the default.** `provider` defaults to `github` and `base_url` to the provider's
   own instance, so `{"login": "octocat"}` is a complete declaration. Another forge or instance is the option:
   the console shows the login alone, and "Another instance" reveals the forge and its URL.
5. **The read is governed like every outbound call**: through the guarded HTTP client, under the
   organisation's egress allowlist (`forge-lookup:<base_url>`). A host the allowlist keeps closed, an unknown
   login, or a login no forge accepts (anything but letters, digits, `.`, `_` and `-`, which also keeps the
   URL path whole) is a 422 saying which; a forge that does not answer is a 502.

## Consequences

- The administrator types what they know; the id can no longer be mistyped through the console.
- One more outbound call: the forge's API host must be open in the organisation's allowlist (it already is
  when a `forge_account` connector for that instance was declared with `allow_egress`). The error says where
  to open it.
- The read is unauthenticated: github.com allows 60 such reads an hour per address, ample for declarations.
  A self-managed GitLab or a Forgejo that hides its users from anonymous readers answers 404 or 403; the
  declaration then needs `external_id` through the API, or the member links the account themself.

## Not decided here

- Reading the profile with the organisation's OAuth application to lift the anonymous rate limit or to see
  users an instance hides from anonymous readers.
