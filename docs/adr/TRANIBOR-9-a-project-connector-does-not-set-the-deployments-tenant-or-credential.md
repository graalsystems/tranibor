# TRANIBOR-9 — A project's connector does not set the deployment's tenant or credential

- **Status**: accepted, 2026-12-31 (TRANIBOR-9)
- **Concerns**: `tranibor_adapters.registry` (`PROJECT_DEPLOYMENT_FIELDS`, `refuse_project_deployment_fields`,
  `validate_config`, `AdapterSet.from_connectors`), the `memory`/`ecphoria`, `gateway`/`litellm` and
  `gateway`/`openai-compatible` factories (`builtins`), the connector routes; extends
  [ADR 0172](0172-a-connector-never-sets-what-the-deployment-sets.md)

## Context

ADR 0172 keeps what belongs to the deployment out of a connector's configuration. Two settings of the
`memory` and `gateway` connectors belonged to the deployment as well:

1. a project's `memory` connector could set `tenant`, which the orchestrator used in place of the project's
   own while the API's memory path did not: the two disagreed;
2. a connector that declared its own `base_url` and no secret was completed with the deployment's credential
   (`TRANIBOR_MEMORY_TOKEN`, `TRANIBOR_GATEWAY_MASTER_KEY`), which is meant for the deployment's address only.

## Decision drivers

- A project's runs never read or write a tenant other than their own, and the API and the orchestrator agree.
- The deployment's credential is used for the deployment's address only.
- A project that runs today keeps running; a project without these connectors is unchanged.
- The change stays small where the #3998 stack also edits.

## Considered options

For the credential:

- **A. Build a connector with its own `base_url` and no secret without a credential** (chosen). Nothing breaks
  at load time, and the rule is one function for three factories. Cost: the failure shows at the remote end as
  an authentication error, not as a message at build time.
- **B. Refuse such a connector.** A clear message, but a stored row would stop the project's runs from loading,
  and a save-time refusal alone would not cover rows stored before.

For the tenant:

- **C. Refuse on save, and do not read the field in a stored row** (chosen). Existing projects keep running, in
  their own tenant. Cost: a stored value is silently ignored, which `docs/deployment.md` tells how to list.
- **D. Migrate the stored rows.** Removes the field for good, but rewrites data in every deployment, needs a
  migration that cannot be replayed safely by hand, and still needs the read-side guard for rows restored later.

## Decision

Options A and C.

1. **The tenant of a project's memory is the platform's.** A PROJECT's `memory` connector that sets `tenant`
   is refused when saved (422, `PUT /projects/{id}/connectors/memory`). A row stored before is not refused
   (the project's runs must keep running): its `tenant` is not read, so the project's runs use the tenant the
   platform gives the project, as the API's path already did. An empty value sets nothing and is let through.
   An ORGANISATION's `memory` connector (`organisation=True`) may still name the tenant that holds its global
   memories: nothing changes for it.
2. **The deployment's credential goes to the deployment's address.** For `memory`/`ecphoria`,
   `gateway`/`litellm` and `gateway`/`openai-compatible`, a connector with a `base_url` other than the
   deployment's (`TRANIBOR_MEMORY_URL`, `TRANIBOR_GATEWAY_URL`) is built with the secret it brings, or with
   none. It is not refused: the call then fails at the remote end with its own authentication error. No
   `base_url`, an empty one, or the deployment's own address keeps the deployment's credential. The rule
   holds for the gateways: the factories completed `base_url` and the key in the same way.
3. A project with no `memory` or `gateway` connector behaves as before.

## Consequences

- A stored configuration that named another `base_url` without a secret now reaches that address without a
  credential; one that set `tenant` works in the project's own tenant. `docs/deployment.md` says how to list them.
- A stored row that names another `base_url` without a secret now fails with the remote end's authentication
  error, not with a message at build time (option A).
- A credential limited to one tenant for each project is a later work item.
