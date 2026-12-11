# 0287 — The second approval of a plugin is a deployment's choice

- **Status**: accepted, 2026-12-11, on the product owner's decision of the same day: the second administrator
  approval of a plugin (ADR 0050) must be optional through a deployment setting, so that a deployment can
  turn it off entirely. Amends [ADR 0050](0050-skill-supply-chain-gate.md) (the second person) and extends
  [ADR 0231](0231-a-source-the-operator-trusts-lets-one-administrator-install-its-plugins-that-bring-a-server.md)
  (option A, which waived it for listed plugins and for a person's session only).
- **Concerns**: `TRANIBOR_PLUGIN_SECOND_APPROVAL` (`Settings.plugin_second_approval`), the chart value
  `global.plugins.secondApproval`, `routers/plugins.py` (`_gate_for`), `services/plugin_approvals.py`
  (`DEPLOYMENT`, `record_waiver`).

## Context

ADR 0050 makes a plugin that brings a server, or a skill rated `high`, wait for a second administrator. ADR 0231
let an operator waive that for plugins listed in a source's `approval.single`, but only for a person's session
(an API token keeps the second person) and never for a `high` skill. A deployment with one administrator, or one
that trusts its administrators and its sources, still cannot run without a second person.

## Decision

1. **A setting, on by default.** `TRANIBOR_PLUGIN_SECOND_APPROVAL` (default `true`) keeps today's behaviour
   exactly. The chart renders it from `global.plugins.secondApproval`.
2. **Off means one administrator is enough.** An install or an upgrade by any caller `decide(...,
   CatalogueAction.INSTALL)` allows, a person's session or an API token, is never held for a second approval,
   whatever the plugin brings and whether or not `approval.single` lists it, a `high` skill included.
3. **Nothing else loosens.** The source's signature and trust, the pinned digest, the plugin contract, the egress
   and image policies and the administrator check all run unchanged.
4. **Never silent.** When the gate had reasons to hold the plugin, the same transaction writes
   `plugin.approval.waived` (`approval: deployment`, the reasons, the source, the setting that did it), and
   `plugin.install` / `plugin.upgrade` carry `approval: deployment`.
5. **Pending requests.** A request already waiting when the setting goes off stays listed and can still be
   approved by a second administrator; the setting applies nothing by itself. A request is not re-evaluated.
6. **Out of scope.** Default plugins (`defaultPlugins`, `preapproved`) and the declarative agent import keep their
   own rules.

## Consequences

A deployment that turns it off accepts that its administrators, and any API token with the administrator's rights,
can bring a server or a high-risk skill into an organisation alone. The security documentation says so.
