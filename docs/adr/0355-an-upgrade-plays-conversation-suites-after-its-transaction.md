# 0355 — An upgrade plays the conversation suites of its revisions after its transaction

- **Status**: accepted, 2026-12-23 (story S63-165)
- **Concerns**: `apps/api/src/tranibor_api/services/suite_checks.py`, `agent_releases.after_publish`,
  `plugin_installer.upgrade`, the table `agent_suite_checks`; amends how
  [ADR 0140](0140-conversation-evals-and-user-feedback.md) §2 is enforced on a plugin upgrade; builds on
  [ADR 0352](0352-the-house-assistant-follows-the-version-the-core-ships-unless-an-administrator-holds-it.md) and
  [ADR 0008](0008-idempotence-and-run-id.md)

## Context

A plugin upgrade publishes a new revision of each agent it changed. When an assistant wraps that agent, its
conversation suites decide whether production moves (ADR 0140 §2), and they are played on a real model. The
upgrade played them inside its own transaction. Since the house assistant follows the core (ADR 0352), that
transaction is the reconcile's, which holds the organisation's advisory lock: measured on 2026-12-23 in dev and
production, each organisation stayed about two minutes `idle in transaction`, the lock and the `org_plugins` row
locks held, for about fifty model calls. Any other plugin action of the organisation waited. An administrator's
`POST /orgs/{org}/plugins/{name}/upgrade` held its request transaction in the same way.

Reusing a verdict across organisations was considered and rejected: the suites an organisation plays include the
cases its owners accepted, and its agent revision can differ from another's.

## Decision

1. **A new state, "suites pending".** In an upgrade (`after_publish(suites_after_commit=<plugin>)`), a revision
   whose move to production depends on conversation suites (`conversation_gate.suites_would_play`: an
   installation wraps the agent and registers a suite; read, not played) does not move production. It is saved,
   production stays where it is (the state a refusing suite leaves), and a `pending` row of `agent_suite_checks`
   records the check with the production it saw; an older pending check of the agent is superseded. The row is
   internal: it is not an `AgentRelease` status and changes no contract.
2. **Played after the commit, holding nothing.** Once the transaction has committed (`after_commit`), a task
   claims the check in a short transaction and plays the suites in a session its owner lets go during external
   calls (`allow_release_during_calls`): the reads are committed before each suite is played and before each
   model call of the default player, so no transaction is open while a model answers. At most two checks are
   played at once per process.
3. **A short transaction applies the verdict**, under a row lock on the check and on the agent, by the holder of
   the current claim only and to a `pending` row only. If the revision is still the one to move (it is the
   latest, production is still the one it saw, the agent is neither retired nor revoked) and the suites pass,
   production moves through the same code as a publication (`agent_releases.move_on_publish`: the `publish`
   release, its audit and notifications, or the approval request when `policy.stable.approvals` asks for one).
   If they refuse it, the revision is `held` with the gate's detail and the plugin's audit says so
   (`plugin.upgrade_held`, the same `PluginHeldAgent` as the upgrade's `held`). Otherwise it is `superseded`,
   with the reason.
4. **Safe to replay** (ADR 0008). A claim older than `LEASE` (15 minutes) can be taken over; a process that finds
   a live claim waits for the verdict instead of playing again; the start-up plays every check left `pending`
   (`resume_pending`), after the plugin and house assistant reconciles.
5. **The administrator's answer stays truthful without a contract change.** The upgrade endpoint commits (the
   scope is carried to its next transaction), then waits for its own checks before answering, so `held` lists the
   revisions its suites refused, as before. The house assistant's reconcile, an approved upgrade
   (`plugin-approvals/{id}/approve`) and organisation setup do not wait: their checks finish in the background.

## Alternatives rejected

- **Reusing a verdict across organisations.** Rejected by the product owner: accepted cases and revisions differ.
- **A `suites_pending` status of `AgentRelease`.** It is listed by the release history, whose status is a closed
  set in the contract: a contract change for an internal state.
- **Answering `pending` from the upgrade endpoint.** A contract change, and the console would have to poll; the
  endpoint can wait outside the transaction instead.

## Consequences

- During the play (seconds to a few minutes), production serves the previous revision even when the suites will
  pass; a concurrent explicit release of the revision still plays the suites inline, as before, and the deferred
  verdict then finds production moved and moves nothing.
- Other publication paths (saving a version, the catalogue's upgrade, a hosted build becoming ready) still play
  the suites in their own transaction: they hold no organisation lock, but the same deferral applies to them
  through `suites_after_commit` if they need it.
