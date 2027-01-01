# SPDX-License-Identifier: Apache-2.0
"""Where an argument constraint is written (S60-06, ADR 0128): refused when it is written, not
discovered at the first call (ADR 0101). The pure rules are `tranibor_core.argument_grants`."""

from __future__ import annotations

from collections.abc import Iterable
from fnmatch import fnmatchcase
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.argument_grants import condition_error, constraint_error, properties_named

from ..db.models import ConnectorOperation, OrgConnector
from ..errors import unprocessable
from ..schemas import AgentSpec
from ..schemas.agents import AgentToolGrant
from .catalogue_rights import not_reserved


def refuse_constraint(
    operation_name: str,
    input_schema: dict[str, Any] | None,
    schema: Any,
    where: str,
    field: str = "arguments",
) -> None:
    """422 unless `schema` is a constraint the platform reads and names only arguments the operation has.
    `field` is where it was written: `arguments` (ADR 0128) or `approval_when` (ADR 0250)."""
    problem = constraint_error(schema) if field == "arguments" else condition_error(schema)
    if problem is None:
        declared = set((input_schema or {}).get("properties") or {})
        unknown = sorted(properties_named(schema) - declared)
        if unknown:
            problem = (
                f"{operation_name} has no argument {', '.join(f'`{name}`' for name in unknown)} "
                f"(its input schema declares: {', '.join(sorted(declared)) or 'none'})"
            )
    if problem is not None:
        raise unprocessable(f"{where}: {problem}", [{"loc": [*where.split("."), field], "msg": problem}])


def refuse_condition(
    operation_name: str, input_schema: dict[str, Any] | None, schema: Any, where: str, policy: str
) -> None:
    """422 unless `schema` is an approval condition the platform reads, naming only arguments the operation
    has, written at a level whose own policy may still let a call through (ADR 0250 §6): beside `approval`
    or `forbidden` it would never decide anything."""
    refuse_constraint(operation_name, input_schema, schema, where, "approval_when")
    if policy in ("approval", "forbidden"):
        problem = (
            f"the operation's policy here is already `{policy}`: a condition would never decide anything"
        )
        raise unprocessable(
            f"{where}: {problem}", [{"loc": [*where.split("."), "approval_when"], "msg": problem}]
        )


async def check_agent_grants(session: AsyncSession, org_id: str, spec: AgentSpec) -> None:
    """A version's constrained grants (`{name, arguments}`) each match an operation of an
    organisation connector, name only arguments those operations have, and do not overlap: two
    constrained grants on one operation would both bind (their intersection), which is rarely what
    was written — one grant with `anyOf` says it."""
    for index, server in enumerate(spec.mcp_servers):
        grants = [tool for tool in server.tools if isinstance(tool, AgentToolGrant)]
        if not grants or server.connector is None:  # a profile entry binds no connector's operation here
            continue
        operations = await _operations(session, org_id, server.connector)
        taken: dict[str, str] = {}
        for grant in grants:
            where = f"mcp_servers.{index}.tools.{grant.name}"
            matched = [op for op in operations if fnmatchcase(op.name, grant.name)]
            if not matched:
                raise unprocessable(
                    f"{where}: `{grant.name}` matches no operation of the organisation's connector "
                    f"`{server.connector}`: an argument constraint binds nothing there",
                    [{"loc": ["mcp_servers", index, "tools"], "msg": "no operation to bind"}],
                )
            for operation in matched:
                if grant.approval_when is not None:
                    # The agent's author may make its own calls stricter (ADR 0250 §3); the operation's
                    # own policy is judged when the version is read, which may move: not here.
                    refuse_constraint(
                        operation.name, operation.input_schema, grant.approval_when, where, "approval_when"
                    )
                if grant.arguments is None:
                    continue
                refuse_constraint(operation.name, operation.input_schema, grant.arguments, where)
                if operation.name in taken:
                    raise unprocessable(
                        f"{where}: `{operation.name}` is already bound by `{taken[operation.name]}`: "
                        "write one grant, with `anyOf` for the alternatives",
                        [{"loc": ["mcp_servers", index, "tools"], "msg": "two constraints on one operation"}],
                    )
                taken[operation.name] = grant.name


async def _operations(session: AsyncSession, org_id: str, connector: str) -> Iterable[ConnectorOperation]:
    """The operations a grant's `connector` names, for a version of the organisation: its own instance of
    that name, never a reserved one (ADR 0393). When only reserved instances answer to the name, their
    operations: the grant's shape is checked, nothing is reached."""
    named = (
        (OrgConnector.name == connector) & not_reserved(),
        OrgConnector.serves_as == connector,
    )
    for clause in named:
        rows = (
            (
                await session.execute(
                    select(ConnectorOperation)
                    .join(OrgConnector, OrgConnector.id == ConnectorOperation.connector_id)
                    .where(OrgConnector.org_id == org_id, clause)
                )
            )
            .scalars()
            .all()
        )
        if rows:
            return list({row.name: row for row in rows}.values())
    return []


__all__ = ["check_agent_grants", "refuse_condition", "refuse_constraint"]
