# 0352 — The house assistant follows the version the core ships, unless an administrator holds it

- **Status**: accepted, 2026-12-22 (story S63-159)
- **Concerns**: `apps/api/src/tranibor_api/services/ask_install.py`; amends [ADR 0236](0236-every-member-can-ask-a-house-assistant-installed-started.md)
  (points 1 and 3: installed once, then never touched) and, for the plugin `ask` alone, the rule of
  [ADR 0040](0040-a-built-in-agent-catalogue.md) and `plugin_defaults` that upgrading stays an administrator's gesture.

## Context
On 2026-12-22 production ran three Ask versions at once (table `org_plugins`, name `ask`): the organisation
`renault` ran **0.3.9**, `diametral` 0.3.15, while the core shipped 0.3.15 (0.3.16 in review). Every fix since
0.3.9 (budget caps S63-151, refusals S63-149, recipes by edits S102-17, the output limit S63-157…) reached an
organisation only when an administrator upgraded by hand, and nothing told them to. Ask is the core's own
assistant: bundled in the image, no MCP server, no code. It is closer to a part of the core than to a
third-party plugin, and a fix that does not reach the people it was written for is not delivered.

## Decision
1. At start-up (`reconcile_all`) and on every reconcile, an organisation whose `ask` is **as the platform
   installed it** is upgraded to the version the deployment supplies (`_obtain`: the operator's copy, else the
   image's), through the same path and the same gate as an administrator's upgrade
   (`plugin_installer.upgrade`, `assess_plugin`): audience, `policy_overrides`, started or stopped state and
   bindings stay. A plugin the gate sends to a second approval is not upgraded (logged). Per-organisation
   advisory lock as before; idempotent; a failure is logged and retried at the next start.
2. **An administrator's decision stays final, and a hold is explicit.** "The platform's own" means
   `is_default` and source `offline`. Who installed or upgraded it is **not** a hold: in production on
   2026-12-22 both `renault` (0.3.9) and `diametral` (0.3.15) carry an administrator's address in
   `installed_by`, because someone once upgraded them routinely, and neither chose to stay on a version.
   A hold is `settings.ask.held_version`, written only by an explicit gesture: the new, additive field
   `hold` of `POST /orgs/{org}/plugins/ask/upgrade` (a contract change in `packages/contracts/openapi.yaml`;
   `hold: true` holds the version the organisation is on after the call, `hold: false` releases it, absent
   leaves it; any other plugin answers 422). No existing endpoint writes the marker or an organisation's
   settings, and the upgrade request is where an administrator already chooses a version. Audited
   `assistant.house_held` / `assistant.house_released`. A held Ask is never moved. An uninstalled assistant
   (the marker stays) is never reinstalled and its plugin row is left alone; a stopped one stays stopped.
3. **Never a downgrade, and only inside the same major version.** Within a major version the upgrade path
   already keeps the organisation's bindings and reports what a changed need breaks (S63-22), so a minor step
   (Ask is 0.3.x, and 0.x minors would otherwise stall every organisation at each release) is safe to take;
   a new major is its author's declared break and stays an administrator's gesture.
4. Audit: `assistant.house_upgraded` (`previous_version`, `version`), next to `assistant.house_installed`;
   the usual `plugin.upgrade` event is written too.

## Consequences
- Every organisation that never touched Ask reaches the core's version at the next start of the API.
- An organisation that wants to stay on a version says so once (`hold: true`) and is then left alone,
  including against later fixes; `hold: false` (with the same call, pinned to the version it is on, or to a
  newer one) releases it, and the next reconcile follows the core again.
- The two production organisations above are upgraded at the next start.
- The outcome of `reconcile_org` gains `upgraded`. One additive request field; no migration.
- Every other plugin keeps ADR 0040's rule.
