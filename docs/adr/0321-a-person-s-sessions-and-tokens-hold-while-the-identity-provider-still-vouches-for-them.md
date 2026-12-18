# 0321 — A person's sessions and tokens hold while the identity provider still vouches for them

- **Status**: accepted, 2026-12-17 (the product owner's decision on finding #1146)
- **Concerns**: `apps/api` (`users.idp_checked_at`, `idp_recheck.py`, `deps.current_principal` and
  `_validate_session`, `mcp/caller.caller_of_token`, `routers/auth._map_groups_to_roles`, `config.py`,
  `routers/platform_identity.py`), `apps/web` (the two rows' labels)
- **Amends**: [0100](0100-console-sign-in-binds-to-the-provider-subject.md) (roles are re-read at a sign-in: a
  session or a token now needs one recent enough), [0130](0130-a-browser-session-is-recorded-and-its-owner-ends-it.md)
  (a recorded session holds only while its person's word from the IdP is recent)

## Context

A sign-in through the identity provider is the only moment the platform learns that a person still exists there
and what their groups are: it re-reads them and revokes the roles it no longer maps (ADR 0100). Between sign-ins,
a session or an API token resolves to what the database stored. A person removed at the IdP who never signs in
again keeps their open sessions (a console session lasts 8 hours, a CLI or editor session up to 30 days) and their
personal tokens (up to 3650 days, or no expiry), with the roles stored for them (#1146).

## Decision

1. **The word of the IdP is recorded.** Every sign-in that re-reads the person and their groups (OIDC, a tenant's
   provider, SAML through `terminer_la_connexion`, the development sign-in on a bench) stamps
   `users.idp_checked_at`. It is set where the groups are mapped (`_map_groups_to_roles`), which every such
   sign-in passes and nothing else calls. A silent SSO reconnection counts: the provider answered userinfo for
   the person, so it still knows them.
2. **A session holds while that word is recent.** A session of a person who has a stamp (the console's cookie,
   a CLI or editor session, a runner's enrolment session, an embed frame, a paired phone) is refused once the
   stamp is older than `TRANIBOR_SESSION_IDP_MAX_AGE_S` (default 7 days): 401 with the `code`
   `idp_sign_in_required`. The check sits in `_validate_session`, the step every kind of session passes. The
   console sends a 401 to the IdP, whose sign-in stamps the person again, and the same session holds again.
3. **A personal API token holds while its owner's word is recent.** A token is refused once its owner's stamp is
   older than `TRANIBOR_API_TOKEN_IDP_MAX_AGE_DAYS` (default 30 days), on the REST API (401
   `idp_sign_in_required`) and at the MCP and A2A doors (401 `invalid_token`, the message naming
   `idp_sign_in_required`; an A2A push replays it and stops too). The age is the owner's, not the token's: a
   token is not renewed or replaced, it holds again as soon as its owner signs in at the IdP. This also closes
   what a cap on the token's own age leaves open: a token may mint another (`POST /me/tokens` takes a `*`
   token), so an age counted from a token's creation could be renewed forever without the IdP.
4. **A limit of 0 is off.** Both are settings of the API, read on every request, shown on the platform's
   identity page (`session.idp_max_age`, `api_token.idp_max_age`).
5. **Not concerned**: a machine account (`is_service`, ADR 0131: its tokens open the A2A door only, are bound to a
   project and expire within 365 days, and no IdP knows it) and a person with no stamp, never signed in through a
   protocol: a personal installation's owner, who signs in with an owner ticket or a passkey. Runs, outposts,
   runners' run tokens, trigger tokens and the MCP door's OAuth tokens (issued by the IdP with their own expiry)
   are not API tokens of a person and are untouched.
6. **The upgrade.** The migration `7b179d117f17` stamps every person already bound to a provider (`oidc_sub` set,
   not a machine account) with their last sign-in (`last_login_at`), the best the database knows. A person whose
   last sign-in is older than a limit signs in once more for their tokens and sessions to hold. A person bound by
   SAML without a subject gets their stamp at their next sign-in, and no limit until then.

## Consequences

- A person removed at the IdP loses every session within 7 days and every personal token within 30 days of their
  last sign-in, by default; a person still there signs in once a week to keep a CLI session, and once a month to
  keep their tokens (an external agent connected with one included).
- One more column read on each authenticated request, already loaded (`users`); no write.
- Not covered: an on-use re-check against the provider (userinfo with a refresh token), and deprovisioning by
  SCIM, which would end the sessions and tokens at once instead of within these limits.
- Proven by `apps/api/tests/test_idp_recheck.py`.
