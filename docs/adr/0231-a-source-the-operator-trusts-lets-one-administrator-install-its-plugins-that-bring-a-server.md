# 0231 — A source the operator trusts lets one administrator install the plugins it names that bring a server

- **Status**: accepted, 2026-12-02, **option A**, with the recommendations of points 2, 3 and 4 of "What the
  product owner decides" (a skill rated `high` is not waived; a git release is not waived; no organisation
  opt-out yet). Proposed 2026-11-30, asked by the product owner the same day: "propose a mode where no second
  administrator is needed". Option A covers **signed OCI catalogue plugins only**: it does not cover a git
  import, and a declarative agent import needs no second administrator at all
  ([ADR 0260](0260-an-agent-is-imported-from-a-repository-or-an-upload-pinned-previewed-and-gated-by-what-it-brings.md)).
  Implemented by S91-13.
- **Concerns**: [ADR 0260](0260-an-agent-is-imported-from-a-repository-or-an-upload-pinned-previewed-and-gated-by-what-it-brings.md) (an agent imported from a repository: not this door),
  [ADR 0050](0050-skill-supply-chain-gate.md) (the second person),
  [ADR 0093](0093-an-agent-ships-as-a-plugin.md) §4 and its precisions S43-05 and S43-09 (the second approval,
  the sole-administrator amendment of 2026-11-10, `preapproved`),
  [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md) (the server and its image rules),
  [ADR 0224](0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md)
  (instances, configured after install), `apps/api/src/tranibor_api/services/second_person.py`,
  `services/plugin_approvals.py`, `services/plugin_defaults.py`, `services/plugin_sources.py`
  (`assess_plugin`, `fetch_plugin`), `routers/plugins.py`, `packages/core/src/tranibor_core/plugins/sources.py`
  (`DefaultPlugin`, `SourceConfig`), `docs/plugins.md` ("Installing into an organisation", "The supply-chain
  gate", "Default plugins"), `docs/deployment.md#plugins`

## Context

A plugin that brings an MCP server, or a skill the gate rates `high`, is not installed on one
administrator's word: `install_plugin` and `upgrade_plugin` check it in full, write nothing, record an
`org_plugin_approvals` row at the checked digest and answer 202; another administrator approves
(`approve_plugin_install`, `check_second_person`), the plugin is fetched again and installed only if the
digest is unchanged (ADR 0050, ADR 0093 §4). There are exactly two ways around the second person today:

- **(a) One human `org_admin`** (`is_sole_admin`): the requester approves their own request, the audit says
  `sole_admin: true`. It does not help an organisation with several administrators.
- **(b) `preapproved: true`** on a `defaultPlugins` entry of the deployment's values: the plugin is installed
  in **every** organisation by the reconcile, the audit says `plugin.default.preapproved`. It is a decision of
  the deployment's review, but it cannot be scoped to one organisation, and a person cannot ask for it.

A third path exists for skills only: the importer of a high-risk skill version may **force** its approval with
a written reason, the audit says `forced: true` (ADR 0050, amendment of 2026-11-12, asked for "an organisation
of three administrators"). Plugins have no such path.

**The case.** An organisation has three administrators; one of them handles IT. The IT catalogue's provider
plugins (`dns-ovh`, `lan-unifi`, `identity-keycloak`, …, from the `tranibor` source, whose artifacts carry the
keyless signature of the publishing identity) each bring a server, so each waits for a colleague who has
nothing to review but an image digest. The server runs nothing until its instance is configured (ADR 0096 §7;
ADR 0224: the credentials and endpoints are entered after install, by an administrator, sealed per ADR 0058).

**What the second person does and does not check.** Everything that can be checked by machine runs *before*
the approval row is written and again when it is approved: the source's signature, the content digest against
the index, `plugins.lock`, the core range, the skills' assessment (SkillSpector rules, `assess`), the server's
image (registry prefix, digest pin, cosign policy: `installer.check`). The second person sees the `reason`
("it brings the server `x` (image)") and decides whether the organisation wants code it did not write to run
with its secrets. Whatever is chosen below must keep every machine check and change **only who says yes**.

Facts that shape the options, read in the code:

- The decision to wait is taken in the route (`gate.needs_second_approval`) and in the reconcile; the supply's
  `obtain` yields a bare `Plugin`, so it cannot say how the release was trusted (signed OCI artifact, signed
  index plus a git pin, offline directory). `FetchedPlugin` knows it (`signature`).
- `install_plugin` and `upgrade_plugin` ask for no person session (they only create a request);
  `approve_plugin_install` does (`require_person_session`, ADR 0154 §7). An install that decides on its own
  must take that duty over.
- `organizations.settings` (JSON) already holds per-organisation settings; there is no route a platform
  administrator uses to set a plugin policy in it.
- There is no "reject" for a plugin request, and no notification of an organisation's administrators about a
  pending request (the request is only listed).

## Options

### A. The deployment's values name the plugins a source lets one administrator install

```yaml
sources:
  - name: tranibor
    index: oci://…
    trust: {identity: …, issuer: …}
    approval:
      single: [dns-ovh, lan-unifi, identity-keycloak@^1]   # names, optionally a range; "*" is refused
```

For a release of a listed plugin, fetched from this source as a **signed OCI artifact** (verdict `verified`,
never an offline plugin, a git release, or a source whose trust is `none`), the gate's *server* reasons are
waived: the install returns 201 and installs. Any other reason (a skill rated `high`, a plugin or version not
listed) still sends the request to a second administrator; so does an upgrade whose new content adds one. The
four-eyes moves to the review of the deployment's values, exactly as with `preapproved`, with the difference
that the plugin is installed **where and when an administrator asks**, not everywhere at start-up.

- *Who can abuse what.* The organisation's administrators: each of them, alone, can now install a listed
  plugin (the intended gain). They cannot widen the list: it is the operator's. An attacker needs the
  publisher's signing identity (the keyless identity regex of the source) to ship a malicious listed plugin;
  today that same attacker would be stopped only by a colleague reading an image digest, which is not a
  review. A session thief can install a listed plugin: hence the person-session rule below.
- *Audit.* A new `plugin.approval.waived` entry (organisation, plugin, version, digest, `reasons`, `source`,
  the verified signer, `waived_by: "deployment configuration"`, the requester) written in the install's
  transaction before `plugin.install`, which carries `approval: "source_policy"`. The sole-administrator and
  `preapproved` events keep their names.
- *How a reviewer notices.* The policy is in the values' diff (code owners of the chart), the API logs it at
  start-up at warning level, `GET /orgs/{org}/plugin-sources` shows it, the console marks the plugin
  "installs without a second administrator", and the audit has one entry per use.
- *Gate.* Unchanged in every check (signature, digest, lock, SkillSpector, image policy). Only the human step
  is waived, and only for what the operator named.
- *Cost.* Small: `SourceConfig.approval`, the waiver in the gate, the contract's `PluginSource`, the console.

### B. A platform administrator enables it for one organisation

`organizations.settings.plugin_approval = {"single": ["dns-ovh", …]}`, written by
`PUT /platform/orgs/{org}/plugin-approval` (`platform:admin` only; an organisation's administrators cannot
write it). Same waiver as A, same machine checks, scoped to the organisation that needs it.

- *Who can abuse what.* The four-eyes is a real second person (the platform administrator), outside the
  organisation. If the platform administrator is the organisation's only administrator (a single-organisation
  deployment), the setting is self-service and equals A without the review of a values file.
- *Audit.* `org.plugin_approval.set` (who, what changed, the list before and after) and the same
  `plugin.approval.waived` at each use.
- *Reviewer.* The settings route's audit and a console page; no Git diff, so the review is the platform
  administrator's own gesture. A deployment must also decide whether a setting may name any plugin of any
  source: without a ceiling in the values, a platform administrator's mistake lists an unsigned source.
- *Gate.* Unchanged, as A.
- *Cost.* Larger: a platform route and its contract, the setting's validation and migration of the JSON, a
  console page, the same waiver as A, and a ceiling in the values to be safe.

### C. `defaultPlugins` entries scoped to named organisations

`defaultPlugins[].organisations: [slug, …]`, with `preapproved: true`. The reconcile installs the plugin in
those organisations only.

- *Who can abuse what.* Nobody beyond today: it is `preapproved`, narrowed. But an administrator cannot ask
  for a plugin: every install is a change of the deployment, followed by a restart or a reconcile, and the
  plugin lands whether or not the administrator wants it now (an unconfigured server runs nothing, but its
  agents, skills and connector appear).
- *Audit.* `plugin.default.preapproved`, unchanged. *Reviewer.* The values' diff. *Gate.* Unchanged.
- *Cost.* Smallest: one key in `parse_config` and a filter in `reconcile_org`. A slug that an organisation
  renames (ADR 0090) must be resolved through its aliases.
- It does not answer "without waking a colleague for each one": it moves the wait to the operator.

### D. The requester may force the approval of their own plugin request, with a reason (the skills' rule)

`POST …/plugin-approvals/{id}/approve` with `force: true` and a `reason` of 10 characters or more, by the
requester; the audit carries `forced: true` and the reason (ADR 0050, amendment of 2026-11-12, extended to
plugins).

- *Who can abuse what.* Any administrator, for any plugin of any source, including a high-risk skill and a
  server from a source the operator never thought about. One compromised administrator session installs a
  server that receives secrets and egresses to chosen hosts; the second look becomes an audit entry read
  afterwards, if at all.
- *Audit.* `plugin.approve` with `forced`, `reason`, `requested_by`. *Reviewer.* Only after the fact.
- *Gate.* Machine checks unchanged; the human gate is replaced by a sentence.
- *Cost.* Small (copy of the skills' route logic), and the weakest control of the four.

## Set aside

- **A delayed self-approval** (the requester approves after N hours if no one objected). It needs a way to
  object (there is no reject for a plugin request), a notification of the other administrators (none exists
  for this), a timer and a new status, and it turns silence into consent: a stolen session waits N hours and
  nobody has been asked. More machinery than A for a weaker guarantee.
- **Approving only the instance's configuration, not the code.** The code installs and runs nothing until
  configured (ADR 0096 §7), so the risk does move to activation. But a colleague cannot judge another's
  provider credentials or endpoints, and it keeps a second person in the loop, which is what is asked to
  remove. The configuration stays an administrator's gesture, with its egress bounds (ADR 0096 §8, ADR 0224).
- **Waiving the second person for a whole source** (`approval: single` without a list). Every future plugin
  of the source, with its server and its image, would install alone. The list is the operator's decision about
  each plugin; a "whole source" switch is the same decision made once for plugins that do not exist yet.

## Decision (accepted: A, with B as a later layer if an organisation must differ)

1. **A source may name the plugins one administrator installs** (`sources[].approval.single`, exact names with an
   optional range; no wildcard). The waiver applies to the **server** reasons of `assess_plugin` only, to a
   release verified by the source's signature on an OCI artifact, for an install and for an upgrade. A skill
   rated `high`, a git release, an offline plugin and any plugin not listed keep the second person. A
   configuration that lists `approval` on the offline source or on a source whose trust is `none` is refused at
   start-up (`config`), as is a keyless identity that matches everything (`.*`).
2. **The waiver is the person's gesture.** `install_plugin` and `upgrade_plugin` require a person session
   (`require_person_session`, route name `plugin_installs` of `TRANIBOR_LEGACY_DECISION_ROUTES`) **when the
   waiver applies**; an API token or a run still gets the 202 and waits for a person.
3. **Every machine check runs first and unchanged**: signature, digest, lock, core range, SkillSpector,
   `installer.check` (image allowlist, digest pin, cosign policy), the egress bounds at configuration.
4. **The sole-administrator rule and `preapproved` stay as they are.** A default plugin of a listed name no longer
   needs `preapproved`; the reconcile uses the same waiver and writes `plugin.approval.waived`.
5. **Nothing is waived silently.** The waiver is written in the audit (`plugin.approval.waived`), logged at start-up
   at warning level, shown in `GET /orgs/{org}/plugin-sources` and in the console.
6. **No organisation opt-out in this ADR.** An organisation that wants the second person for a listed plugin has
   the operator remove it from the list; a per-organisation tightening (option B's setting, which may only
   restrict) is a later ADR if it is asked for.

## Contract, API, console, audit

- **Values and parser**: `SourceConfig.approval` (`packages/core/…/plugins/sources.py`, `parse_config`
  refuses unknown keys, wildcards, a range that does not parse, an unknown plugin name format), the chart's
  `global.plugins.sources[].approval`, `docs/deployment.md#plugins`, the values' comments.
- **Supply**: `PluginSupply.obtain` yields the plugin **and its gate** (the waiver is decided in `fetch_plugin`,
  which knows the source, the release kind and the verdict); the tests' supply and the offline directory
  answer "no waiver". `PluginGate` gains `waived: tuple[str, ...]` and `needs_second_approval` stays
  `bool(reasons)` after the waiver.
- **Contract (`contract-change`)**: `PluginSource` gains `approval: {single: [string]}` (default empty);
  `InstalledPlugin` gains nothing (the audit holds it, as `sole_admin`); the 201 of `installPlugin` and
  `upgradePlugin` now also answers an install that the gate used to hold, documented in their descriptions;
  `docs/site` pages regenerate (`make contracts`, `make docs-cli`).
- **Console**: Library → Plugins marks a listed plugin ("one administrator installs it, by the operator's
  policy"), the install dialog lists the reasons being waived and the signer, and the pending requests list
  is unchanged for everything else.
- **Audit**: `plugin.approval.waived` (new), `approval: "source_policy"` on `plugin.install` and
  `plugin.upgrade`, the SIEM export unchanged (ADR 0207).
- **Docs**: `docs/plugins.md` ("Installing into an organisation", "The supply-chain gate", "Default plugins"),
  ADR 0093 and ADR 0050 each get a pointer; the index here.

## Tests that would prove it (each fails without the change)

1. **Waiver on**: a listed, signed, server-bringing plugin installs with 201 by a person session, no
   `org_plugin_approvals` row, `plugin.approval.waived` then `plugin.install` (`approval: source_policy`) in
   the audit, with the reasons and the signer.
2. **Each machine check still refuses on a listed plugin**: a bad signature, a digest that differs from the
   index, a plugin absent from or different in `plugins.lock`, an image outside the registry allowlist or not
   pinned, a core range, a SkillSpector-critical skill: 422 naming the check, nothing installed, no waiver
   entry.
3. **The waiver does not widen**: a plugin not listed, a listed plugin whose new version adds a `high` skill, a
   version outside the listed range, a git release, an offline plugin and a source with no signature stay 202
   and need another administrator (403 for the requester with two or more administrators).
4. **A token cannot use it**: an API token and a run token get 202 (or 403 `decision_requires_session`), the
   person session gets 201.
5. **An upgrade** that changes the digest of a listed plugin is waived under the same rules and refused where
   a new reason appears.
6. **The configuration**: `approval` on `offline`, on a source with trust `none`, a wildcard, a `.*` keyless
   identity and an unparsable range each stop the start-up with a message naming the setting.
7. **The default reconcile** installs a listed default without `preapproved` and writes the waiver entry, and a
   non-listed one still waits (extends `test_plugin_defaults.py`).
8. **The sole-administrator and `preapproved` paths** keep their audit events (`test_plugin_servers.py`,
   `test_offline_plugins.py`).
9. **The contract**: `PluginSource.approval` in `test_contract_conformance`, and the architecture test that no
   `needs_second_approval` branch is added without the waiver's audit entry.

## Consequences

- An administrator who handles IT installs the catalogue's provider plugins alone, then configures each
  instance (ADR 0224); the operator decides in Git which plugins that covers.
- The four-eyes on those plugins is the values' review and the publisher's signing identity, no longer a
  colleague's read of an image digest. A compromise of the publisher's CI identity is the residual risk, as it
  already is for a `preapproved` default and for every plugin once approved.
- The same operator can now make **any** plugin of a signed source install alone. The list is the control; a
  reviewer of the values must read it as a security decision, which the chart's comment and
  `docs/deployment.md` say.
- The 202 and the approval routes stay for everything else; no migration.

## What the product owner decides

Decided on 2026-12-02: 1. **A**; 2. **no** (a `high` skill keeps the second person); 3. **no** (OCI only); 4. **later**.
B stays a possible later layer. The questions as they were put:

1. A, B, C or D (or A then B).
2. Whether a skill rated `high` in a listed plugin is waived too (recommended: **no**; the catalogue's provider
   plugins would then need to ship no high-risk skill, which the story will check on the seven profiles).
3. Whether a git release of a signed index may be waived (recommended: no, OCI only).
4. Whether an organisation needs to be able to refuse the operator's list (recommended: later).
