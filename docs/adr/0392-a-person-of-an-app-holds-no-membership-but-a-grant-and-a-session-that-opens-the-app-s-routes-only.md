# 0392 — A person of an app holds no membership, but a grant and a session that opens the app's routes only

- **Status**: proposed, 2026-12-28 (stream S112)
- **Concerns**: `app_grants`, `app_invitations`, `user_sessions.kind = app`, the cookie `tranibor_app`,
  `deps.APP_OPERATIONS`, `services/human_decisions.py`, the content host's app pages; builds on
  [ADR 0154](0154-the-terminal-is-a-surface-of-the-platform.md) §6 and §7 and
  [ADR 0301](0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md)

## Context

The person who decides in an app is not a member of the organisation that runs it. No role fits them. `contributor` is
the lowest role that decides, and it reads every work item, run, transcript, workflow and cost of the project, starts
and replays runs. `member` lists the organisation's people. Any project role makes its holder a member for
`agent_governance.is_member`, which opens the organisation's groups with names and addresses, and the text of its
agents. With one partner and fifty customers, one customer would list the others.

Hiding the console's menus is no wall: a person types an address.

Signing in is a second gap. The only way into an organisation is its identity provider. A plumber has an address at a
consumer provider and will not be created in the partner's directory.

## Decision

1. **A grant, not a membership.** `app_grants` says that a person opens one installation in one role of its manifest. It
   gives no organisation role and no project role. No other route of the API knows it.
2. **A session of its own kind.** `user_sessions.kind = 'app'`, its credential signed for the purpose `app-session`,
   carried by the cookie `tranibor_app` or, for the phone application, by a bearer that starts with `cha_`. **It belongs to
   one installation**: a person with two apps has two sessions, and neither opens the other. This matters because the
   partner sees every invitation link they make; a session of the person at large would give one partner the customers of
   another. The cookie has `Path=/api/v1/me/apps/{org}/{app}`: a browser never sends it to another route, nor to another
   app.
3. **A closed list of routes.** `deps.APP_OPERATIONS` is the set of operation ids an app session opens, checked on the
   route the router matched, as a runner's is. Everything else answers 403 `app_session`. A new route is closed until
   someone adds it there.
4. **An empty principal.** The person's principal carries no role at all. A route of the list reads the installation and
   the grant itself, answers 404 without one, then acts for that installation's project and no other.
5. **The database holds the wall too.** For an app session the transaction states `app.current_project`, and a
   restrictive policy refuses any other project's row: on every table with a `project_id`, on those that hold a work item's
   content without one (its outputs, its events, what was sent), through their parent, and on `projects` itself. A
   definition of the organisation that names no project (an agent, a model's profile) can be read and not written. Every
   table of the schema has a written verdict, and a test refuses one that has none. An error in a query of this feature
   then gives an empty answer, not another customer's work. Unset, the policy changes nothing for anyone else. Three reads
   lift it, by name: who administers the organisation (point 9), which models it allows (an app's discussion), and
   what the organisation spent this month, since its cap sums every customer and one number leaves (a call an app makes to a model: a dictated note today).
6. **A role answers for groups, in one project.** `roles.owner.answers_for: [owner]` lets the grant answer a human step
   addressed to the group `owner`, in the installation's project only. The person is in no group of the organisation.
7. **A decision is of what was seen.** Each card carries `seen`, a digest of what it showed. A decision sends it back; if
   the work item changed since, a message received on it included, the answer is 409 with the card as it is now. A retry carries the same
   `Idempotency-Key` and gets the first answer.
8. **Sign-in by invitation, then by code.** The partner invites an e-mail address and gets a link, to send as they like.
   The link works once, for seven days, and opens a session. It is neither made nor taken for an address that already
   has access: the partner sees it, and would act as that person. To change a role, or where no mail can leave, the
   partner ends the access and invites again, which signs the person out and is in the journal. Later, a six-digit code sent by e-mail opens another. An
   app session lasts 30 days without use and 180 days at most, because asking a person on a roof to sign in every
   morning is how a tool is dropped; it is listed, ended by its person or by the partner, and ended with the grant.
   No identity provider vouches for these people: the recheck of ADR 0321 does not apply to an app session, and an app
   session opens nothing that recheck protects.
9. **Who may read a customer's data is shown to that customer**, by name, in the app.

### The custom page

10. **It is the partner's code, reviewed as such, and it is held as if it were not.** The frame, the policy and the
    opaque origin are ADR 0301's. On top of them:
    - its scripts are named by their digests in the policy (`script-src 'sha256-…'`), with no `'unsafe-inline'`. This is
      stricter than a model's page and it is what matters here: a customer's text message is hostile input, and one that
      a page inserts as HTML by mistake must not run;
    - a digest alone is not enough: by CSP 3 it also allows a script of any origin whose `integrity` names it, so a page
      could send what it is shown in a script's address (seen in Chromium and Firefox, S112-40). A second policy in the
      same header names the only addresses a script may have, those of the listed `/libs/` files; its `'unsafe-inline'`
      opens nothing, since the first policy still asks for the digest;
    - the validator refuses a page with an inline handler, a foreign address, a `base`, a frame or a form action;
    - it asks for the screen's blocks and gestures through one channel, by ids; the API answers for the installation;
    - it never decides: the shell's sheet does (ADR 0391 point 6), one at a time, and stops listening to a page refused
      three times in a row.
11. **What is not prevented is said.** ADR 0301 finding 5 stands: a script that runs can leak what the page is shown, by
    WebRTC or a DNS hint, in every engine. For a model's page that forbids sensitive data. Here the script is the
    partner's, and the partner already reads the same data through its agents and its console: the leak gives them
    nothing. What remains is a partner whose publishing chain is taken over. It is answered by the plugin's signature, by a
    second administrator who must approve a plugin whose app has a page, and by `app_pages: off` for an organisation that
    wants none.

### The assistant

12. **What an app's assistant may call is a closed list**, whoever asks and whatever the agent version grants: the
    knowledge bases the customer's project owns (never a restricted one, nor one of the organisation), the reads of the
    connectors reserved to that project, on their own identity, the blocks and cards the person's role opens, and the web
    only when the agent names it. No write, no memory, no task, no launch, no reader of the platform. It starts nothing
    and decides nothing: it puts a card under its answer, read again at every reading, and the person presses it. Its
    discussion is opened in the customer's project, the console takes no turn of it, and the assistant's limits
    (turns, caps by discussion, by person and by customer per month) hold as for an installed assistant (S112-46).

## Consequences

- A stolen phone gives the thief one customer's app until its session is ended, never the console, never another app of the
  same person.
- An organisation that changes its short name ends the web sessions of its apps: the cookie's path no longer matches.
- Whoever tests an app from the console needs a grant like anyone else: an administrator who invites themselves.
- People of apps are not counted as active people of the organisation (ADR 0383) but at a door of their own, `app`.
  Whether they count for a licence is a price decision, not taken here.

## Alternatives

- **The embedded frame's token** (`embed_frame`): 15 minutes, needs an organisation role, and its person's cookie still
  opens the console.
- **A role `customer` in the matrix.** Every route would have to be read again for what it shows this role, today and at
  each new route. The list of point 3 is closed by construction.
- **A passkey at once.** Better than a code, and the platform has them for a personal installation only (ADR 0242). It is
  the first thing to add after this stream; a code by e-mail works on every phone today.
- **A link that signs in each time.** A link kept in a chat would be a password nobody knows is one.
