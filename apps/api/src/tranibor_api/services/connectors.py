# SPDX-License-Identifier: Apache-2.0
"""What holds for every connector, project or organisation (ADR 0034): its secrets are written
only as references, and an operation only tightens as it goes down."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_adapters import POLICIES, ConnectorTypeSpec, OperationSpec

from ..db.models import ConnectorOperation, OrgConnector, Project, ProjectOperationPolicy
from ..errors import unprocessable
from .catalogue_rights import (
    BY_OWN_NAME,
    connector_enabled_for,
    gone,
    instance_meant,
    refused_in,
    serves,
    waits_for_the_person,
)

#: The rank of each policy: a project can only go up (ADR 0034).
RANK = {policy: rank for rank, policy in enumerate(POLICIES)}


def stricter(a: str, b: str | None) -> str:
    return a if b is None or RANK[a] >= RANK[b] else b


def outside_a_transition(policy: str) -> str:
    """`after_person` (ADR 0391 point 7) as everything but a transition's action reads it: `approval`."""
    return "approval" if policy == "after_person" else policy


def declared_operation(connector: OrgConnector, operation: str) -> OperationSpec | None:
    """What is declared of one operation of this connector: by its plugin's server (ADR 0096), else
    by its type (ADR 0052); `None` for a discovered MCP tool."""
    from tranibor_adapters import operation_spec

    server = connector.plugin_server
    if server is None and (held := _profile_floor(connector, operation)) is not None:
        return held
    if server is not None:
        found = (server.get("operations") or {}).get(operation)
        if not isinstance(found, dict):
            return None
        return OperationSpec(
            operation,
            str(found.get("access", "write")),
            str(found.get("description") or ""),
            found.get("input_schema"),
            human_approval=bool(found.get("human_approval")),
            compensation=found.get("compensation"),
            platform_arguments=tuple(found.get("platform_arguments") or ()),
            effects=tuple(found.get("effects") or ()),
            approval_when=found.get("approval_when")
            if isinstance(found.get("approval_when"), dict)
            else None,
        )
    return operation_spec(connector.kind, connector.type, operation)


def _profile_floor(connector: OrgConnector, operation: str) -> OperationSpec | None:
    """What the profiles a remote connector is said to implement hold one of its tools to (ADR 0387), all
    claims together and proven or not: the strictest of each."""
    claims = (connector.profile_claims or {}).values()
    held = [claim["floor"][operation] for claim in claims if operation in claim["floor"]]
    if not held:
        return None
    return OperationSpec(
        operation,
        "write" if any(f["access"] == "write" for f in held) else "read",
        "",
        None,
        human_approval=any(f["human_approval"] for f in held),
        platform_arguments=tuple(sorted({a for f in held for a in f["platform_arguments"]})),
    )


def undeclared(connector: OrgConnector, operation: str) -> bool:
    """A tool a plugin's server serves that its `operations` do not declare: refused, whatever a row
    of `connector_operations` says (ADR 0096). Never true for another connector."""
    server = connector.plugin_server
    return server is not None and operation not in (server.get("operations") or {})


def held_back(connector: OrgConnector, operation: Any) -> str | None:
    """Why an operation stays out of Ask although the service that exposes the connector decides what a member
    may do there (ADR 0282): an undeclared tool of a plugin's server (ADR 0096), or a definition that drifted
    and awaits a person's review (`pending_definition`, ADR 0254). Integrity, not a right: None otherwise."""
    if undeclared(connector, operation.name):
        return "undeclared"
    if getattr(operation, "pending_definition", None) is not None:
        return "drift"
    return None


def human_floor(connector: OrgConnector, operation: str, policy: str) -> str:
    """An operation its type (or its plugin's server) declares `human_approval` (ADR 0052, ADR 0096)
    is never below `approval`: the organisation cannot open it to the policy, and a row edited behind
    the API does not either. An operation a plugin's server does not declare is `forbidden`."""
    if undeclared(connector, operation):
        return "forbidden"
    declared = declared_operation(connector, operation)
    if declared is not None and declared.human_approval:
        return stricter(policy, "approval")
    return policy


def type_spec(kind: str, type_name: str) -> ConnectorTypeSpec:
    from tranibor_adapters import available, spec_of

    spec = spec_of(kind, type_name)
    if spec is None:
        raise unprocessable(
            f"no type `{type_name}` for `{kind}` (known: {', '.join(available(kind)) or 'none'})"
        )
    return spec


def spec_to_declare(kind: str, type_name: str) -> ConnectorTypeSpec:
    """`type_spec` for a NEW declaration: a demonstration type is refused in staging and prod,
    where its factory would refuse to build it anyway — say so now, not at the first call."""
    from tranibor_adapters.registry import ENVIRONMENTS_WITHOUT_DEMOS

    from ..config import get_settings

    spec = type_spec(kind, type_name)
    environment = get_settings().env
    if spec.dev_only and environment in ENVIRONMENTS_WITHOUT_DEMOS:
        raise unprocessable(
            f"`{kind}: {type_name}` is a demonstration held in memory: it is refused in {environment}"
        )
    return spec


def check_type_config(
    kind: str, type_name: str, config: dict[str, Any], *, organisation: bool = False
) -> None:
    """The type's own configuration check (S40-01k: a Firecrawl `base_url` is required and never the
    cloud): 422 with the adapter's message, before anything is written."""
    from tranibor_adapters import validate_config
    from tranibor_adapters.errors import AdapterError

    try:
        validate_config(kind, type_name, config, organisation=organisation)
    except AdapterError as refused:
        raise unprocessable(str(refused)) from refused


def check_runtime_allowed(type_name: str) -> None:
    """Refuse a `runtime` connector the deployment does not run (ADR 0072).

    A project could pick `tekton` on a cluster without Tekton, and its first run died. The
    deployment declares what it runs (`TRANIBOR_EXECUTOR_KIND`, `TRANIBOR_EXECUTORS_ALLOWED`);
    when it declares nothing (a bare dev server) nothing is refused."""
    from tranibor_adapters.registry import allowed_executor_kinds, executors_declared

    if not executors_declared():
        return
    allowed = allowed_executor_kinds()
    if type_name not in allowed:
        raise unprocessable(
            f"this deployment runs agents on `{allowed[0]}`; allowed: {', '.join(allowed)}. "
            f"Ask the platform operator to add `{type_name}` to `global.runner.allowedExecutors`."
        )


def a_field_of(spec: ConnectorTypeSpec, name: str) -> bool:
    """A secret field of the type, or a slot of one it pools (`api_key.2`, ADR 0089)."""
    from tranibor_adapters.registry import slot_of

    field, n = slot_of(name)
    return field in spec.secret_fields and (n == 1 or field in spec.pooled_fields)


def consent_secret_reference(config: dict[str, Any] | None) -> str | None:
    """The OAuth client secret reference a connector's `user_consent` settings carry (S63-08), if any."""
    consent = (config or {}).get("user_consent")
    ref = consent.get("client_secret_ref") if isinstance(consent, dict) else None
    return str(ref) if ref else None


def _check_consent_secret(config: dict[str, Any], *, may_reference: bool, store_prefix: str | None) -> None:
    """`user_consent.client_secret_ref` travels in `config`, outside `secret_refs`: it follows the same
    rules. A `store:` reference is only the connector's own derived one (else it would read another
    person's sealed token and send it to the token endpoint the editor names); an `env:` one is a
    platform administrator's."""
    from tranibor_core.secrets import InvalidReference, check, is_store_reference

    reference = consent_secret_reference(config)
    if reference is None:
        return
    if is_store_reference(reference):
        if store_prefix is None or reference != f"store:{store_prefix}/oauth_client_secret":
            raise unprocessable(
                "`user_consent.client_secret_ref`: a `store:` reference is derived by the platform, never "
                "written: install through the catalogue with the client secret typed once"
            )
        return
    if not may_reference:
        raise unprocessable(
            "only a platform administrator writes a secret reference (`env:NAME`) in "
            "`user_consent.client_secret_ref`"
        )
    try:
        check(reference)
    except InvalidReference as refus:
        raise unprocessable(str(refus)) from refus


def verify_secrets(
    spec: ConnectorTypeSpec,
    type_name: str,
    config: dict[str, Any],
    secret_refs: dict[str, str],
    secret_ref: str | None = None,
    *,
    may_reference: bool = True,
    secret_values: dict[str, str] | None = None,
    store_prefix: str | None = None,
) -> None:
    """A secret written in clear, an unknown secret field, an unreadable reference: 422.

    The secret fields of a type (Jira's `api_token`, Argo CD's `token`...) used to travel in
    `config`, in clear in the database and in every API response. They are now written as
    references (`secret_refs`), resolved when the adapter is built, or as VALUES (`secret_values`),
    sealed in the database and replaced by a derived `store:` reference (ADR 0058).

    A reference to the environment names a variable of the deployment, which every organisation's
    pods share (S39-06b, ADR 0088): only a platform administrator writes one (`may_reference`), even
    one already on the connector — re-sent with a new host, it would carry the operator's key there.
    A `store:` reference is never
    user-written: it is accepted only when it is exactly the one this connector's field derives from
    `store_prefix` (the idempotent re-send of a DTO). Otherwise a project owner could point a
    connector at `store:connector/entra-acme/client_secret` and read the organisation's secret
    through a host they control."""
    from tranibor_core.secrets import InvalidReference, check, is_store_reference

    in_clear = sorted(set(config) & set(spec.secret_fields))
    if in_clear:
        raise unprocessable(
            f"secret written in clear: {', '.join(in_clear)}. A secret is typed as a `secret_values` "
            f"entry that the platform seals, or, for a key the operator holds, referenced in "
            f"`secret_refs` (`{in_clear[0]}: env:VARIABLE_NAME`) — never inside `config`"
        )
    values = secret_values or {}
    unknown = sorted(f for f in set(secret_refs) | set(values) if not a_field_of(spec, f))
    if unknown:
        pooled = (
            f"; several keys: {', '.join(f'{p}.2' for p in spec.pooled_fields)} …"
            if spec.pooled_fields
            else ""
        )
        raise unprocessable(
            f"`{type_name}` has no secret field {', '.join(unknown)} "
            f"(its own: {', '.join(spec.secret_fields) or 'none'}{pooled})"
        )
    doubled = sorted(set(secret_refs) & set(values))
    if doubled:
        raise unprocessable(
            f"{', '.join(doubled)}: a secret field is given as a value or as a reference, not both"
        )
    empty = sorted(f for f, v in values.items() if not v)
    if empty:
        raise unprocessable(f"{', '.join(empty)}: an empty secret value (to remove a secret, clear it)")
    _check_consent_secret(config, may_reference=may_reference, store_prefix=store_prefix)
    written = [(f, r) for f, r in [*secret_refs.items(), *([("", secret_ref)] if secret_ref else [])]]
    for field, reference in written:
        if is_store_reference(reference):
            if field and store_prefix is not None and reference == f"store:{store_prefix}/{field}":
                continue
            raise unprocessable(
                "a `store:` reference is derived by the platform, never written: type the value "
                "(`secret_values`) to store a secret"
            )
        if not may_reference:
            raise unprocessable(
                "only a platform administrator writes a secret reference (`env:NAME`): it reads the "
                "deployment's environment, which every organisation shares; type the value instead"
            )
        try:
            check(reference)
        except InvalidReference as refus:
            raise unprocessable(str(refus)) from refus


async def policy_for_project(
    session: AsyncSession,
    project: Project,
    connector: str,
    operation: str,
    *,
    as_ask: bool = False,
    chosen: str | None = None,
    by_transition: bool = False,
) -> str:
    """The policy of an operation for THIS project (ADR 0034): the organisation's, tightened by
    the project. An unknown operation, or one whose groups do not meet the project's, is
    forbidden: what the broker hides from a run, an action does not play either. `as_ask`: the policy alone,
    for a read Ask makes (ADR 0282, ADR 0356 §1): availability by project and the operation's groups, which
    Ask lifts for a person's own space, do not count."""
    policy, _why = await policy_for_call(
        session,
        project,
        connector,
        operation,
        None,
        as_ask=as_ask,
        chosen=chosen,
        by_transition=by_transition,
    )
    return policy


async def policy_for_call(
    session: AsyncSession,
    project: Project,
    connector: str,
    operation: str,
    arguments: dict[str, Any] | None,
    *,
    as_ask: bool = False,
    chosen: str | None = None,
    by_transition: bool = False,
) -> tuple[str, dict[str, str] | None]:
    """The policy of ONE call of an operation for this project (ADR 0250 §4): `policy_for_project`'s, raised
    to `approval` when a level's condition — the plugin's or the type's floor, the organisation's rule, the
    project's — matches `arguments`, with why (`{level, path}`). `None` arguments: the operation's policy.

    `after_person` is answered to a transition's action alone (`by_transition`, ADR 0391 point 7): for
    everything else, an agent's tool, Ask, an automation, a batch, a planned effect, it is `approval`."""
    from tranibor_core.argument_grants import conditional_policy, interpolate

    instance = await instance_meant(session, project, connector, chosen)
    if instance is None or not serves(instance, project):
        return "forbidden", None
    # A read Ask makes is a person's: a reserved instance is not one they are offered (ADR 0393).
    if as_ask and instance.exclusive_project_id is not None:
        return "forbidden", None
    found = (
        await session.execute(
            select(ConnectorOperation).where(
                ConnectorOperation.connector_id == instance.id, ConnectorOperation.name == operation
            )
        )
    ).scalar_one_or_none()
    if found is None or refused_in(project, instance, operation):
        return "forbidden", None
    if not as_ask and not await connector_enabled_for(session, instance, project):
        return "forbidden", None
    groups = {str(g) for g in ((project.config or {}).get("groups") or [])}
    if not as_ask and found.groups and not groups & set(found.groups):
        return "forbidden", None
    rule = (
        await session.execute(
            select(ProjectOperationPolicy).where(
                ProjectOperationPolicy.project_id == project.id,
                ProjectOperationPolicy.operation_id == found.id,
            )
        )
    ).scalar_one_or_none()
    policy = human_floor(
        instance, operation, stricter(found.policy, rule.policy if rule is not None else None)
    )
    if not by_transition:
        policy = outside_a_transition(policy)
        # A transition's write is judged with its press (`services/apps/personal.py`).
        if policy == "allowed" and waits_for_the_person(project, instance, operation):
            policy = "approval"
    if arguments is None:
        return policy, None
    declared = declared_operation(instance, operation)
    written = [
        ("plugin", declared.approval_when if declared is not None else None),
        ("organisation", found.approval_when),
        ("project", rule.approval_when if rule is not None else None),
    ]
    conditions = [(level, interpolate(schema, project.slug)) for level, schema in written if schema]
    return conditional_policy(policy, conditions, arguments)


async def why_forbidden(
    session: AsyncSession, project: Project, connector: str, operation: str, *, chosen: str | None = None
) -> str | None:
    """Why `policy_for_project` answers `forbidden` for this operation, and who changes it, in one sentence a
    member can act on; `None` when it is not forbidden. The connectors named are the organisation's, which a
    member already lists: nothing another project holds is told."""
    instance = await instance_meant(session, project, connector, chosen)
    if project.app_person_id is not None and (instance is None or refused_in(project, instance, operation)):
        return (
            f"`{connector}/{operation}` is not something the person of this app agreed to: a personal app "
            "calls what it declares and nothing else"
        )
    if instance is None and chosen not in (None, BY_OWN_NAME):
        return gone(connector)
    if instance is None:
        return (
            f"the organisation has no connector `{connector}`: an organisation administrator installs it "
            "(Admin, Connectors)"
        )
    if not await connector_enabled_for(session, instance, project):
        return (
            f"the connector `{connector}` is not turned on for this project: a project owner turns it on "
            "(project settings, Connectors)"
        )
    found = (
        await session.execute(
            select(ConnectorOperation).where(
                ConnectorOperation.connector_id == instance.id, ConnectorOperation.name == operation
            )
        )
    ).scalar_one_or_none()
    if found is None:
        return f"the connector `{connector}` has no operation `{operation}`"
    groups = {str(g) for g in ((project.config or {}).get("groups") or [])}
    if found.groups and not groups & set(found.groups):
        return f"`{connector}/{operation}` is reserved to groups this project does not carry"
    if await policy_for_project(session, project, connector, operation, chosen=chosen) == "forbidden":
        return f"the policy of the organisation or of this project forbids `{connector}/{operation}`"
    return None


def consent_env_reference(config: dict[str, Any] | None) -> str | None:
    """The `user_consent` client secret reference when it reads the deployment's environment."""
    from tranibor_core.secrets import is_store_reference

    reference = consent_secret_reference(config)
    return reference if reference is not None and not is_store_reference(reference) else None
