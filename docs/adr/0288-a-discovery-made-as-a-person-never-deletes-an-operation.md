# 0288 — A discovery made as a person never deletes an operation its listing does not show

- **Status**: accepted, 2026-12-11; story S63-132 (finding #3032); amends
  [ADR 0034](0034-connectors-by-capability.md) and
  [ADR 0254](0254-a-tool-s-definition-is-pinned-whole-and-its-drift-is-looked-for-on-a-schedule.md) §4; builds on
  [ADR 0285](0285-ask-offers-what-the-server-lists-for-the-person.md)
- **Concerns**: `services/connector_discovery.py` (`apply_listing`, `record_listing`),
  `POST /orgs/{org}/connectors/{name}/discover`

## Context

A connector that answers a person only (`user_exchange`, `user_consent`) has no identity of its own: a manual
discovery lists its tools as the administrator who clicks, and the schedule skips it. A server may filter
`tools/list` per person (ada hides its DAR tools from whoever is not in DAR, ADR 0285). `apply_listing` deleted
every operation the listing no longer contained, with its policy and what the projects tightened on it, so a
less-privileged administrator's *Discover* deleted operations that Ask offers to others (ADR 0282).

## Decision

1. A listing made **as a person** (the connector has no identity of its own, as the schedule's
   `_discovered_by_its_own_identity` judges) is one person's view, not the server's. It adds the new tools,
   born `forbidden`, and applies drift to the tools it lists (closed, new definition held), as ever; it
   **deletes nothing**. The operations it does not show are kept whole: row, policy, groups, arguments, project
   tightenings.
2. They are not in the answer's `removed` (that field means gone): the response schema is a contract
   (ADR 0001) and gains no field here. They are audited in `org.connector.discover` as
   `not_listed_for_the_person`, with their names.
3. A listing under the connector's **own identity** (service account, bearer, plugin server...) is the
   server's and deletes what it no longer lists, as before; so does the schedule, which only runs for those.

## What an administrator does today to remove an operation gone from the server

There is no route that deletes one operation of an organisation connector (only a project's tightening can be
removed). On a connector with an identity of its own, *Discover* removes it. On a person-only connector the
operation stays, and the administrator sets it `forbidden`, which is what keeps it out of every agent and of
Ask. Removing the row means declaring a `service` identity on the connector for one discovery, or deleting and
recreating the connector (which loses its policies). A route to forget one operation is a contract change and a
follow-up finding; §4 answers it for a server that lists the same tools for everyone.

## 4. Addendum (2026-12-17, S63-146): the administrator may say the listing is the server's whole list

Found in production: insights360 retired 25 French tool names on 2026-12-14. Its connector answers a person only,
so every *Discover* kept the 25 operations: Ask kept naming them in its index (ADR 0296) and a call to one fails.
Nothing removed them short of the workarounds above.

`POST /orgs/{org}/connectors/{name}/discover?remove_unlisted=true` makes a discovery made as a person delete what
its listing does not show, as a discovery under the connector's own identity does. The person who asks says the
server lists the same tools for everyone; the audit line carries `removed_on_request: true` with the names in
`removed`. A connector that declares `lists_per_person` (ADR 0285) is refused (422): one person's view of such a
server cannot say what is gone. Without the parameter nothing changes (§1). The console has no button yet: the
API, the CLI's caller or an operator sends it.

## Consequences

An operation really gone from a person-only server stays listed (closed, if the administrator closes it) rather
than being lost for everyone by a narrow view. Proved by `apps/api/tests/test_discovery_as_a_person.py`.
