# SPDX-License-Identifier: Apache-2.0
"""Writing a project's policy, and adding one host to its network allowlist (TRANIBOR-48).

`write_policy` is what `PUT /projects/{id}/policy` does once the caller may: the router and the approval of an
agent's request for a host go through it, so the checks (`unenforced_governance`, the ceiling's `widenings`)
are the same. `add_host` edits the stored text so that one `sandbox.network.allow_domains` entry differs,
comments kept, and judges every layer that could still keep the host from a run before it writes."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core import parse_policy
from tranibor_core.network import covered
from tranibor_core.policy import unenforced_governance
from tranibor_core.policy_ceiling import widenings

from ..audit import record
from ..db.models import Organization, PolicyDef, Project, Run
from ..errors import forbidden, unprocessable
from ..rbac import ROLE_PERMISSIONS, Permission, Principal
from .definitions import active_policy, ceiling_of, policy_model, report_unenforced_policy
from .memory_policy import active_workflows_of, log_memory_disabled_warnings, memory_disabled_warnings
from .network import agent_version_network, layer_refusing_host
from .spaces import is_space, may_edit_policy


async def require_policy_write(
    session: AsyncSession, principal: Principal, project: Project, org_slug: str
) -> None:
    """403 unless the principal may write the project's policy: `policy:write`, or, in a space, what the
    space's rules say (ADR 0348 §6). The refusal names the roles that hold the right."""
    if is_space(project):
        if not await may_edit_policy(session, project, principal.user_id):
            # The space's owner holds no `policy:write` (ADR 0348 §4): a personal installation's owner alone
            # edits their space's policy (ADR 0242); elsewhere the organisation governs it (§6).
            raise forbidden("a space's policy is the organisation's: its owner does not edit it")
        return
    if not principal.can(Permission.POLICY_WRITE, org_slug, project.slug):
        holders = ", ".join(
            sorted(role.value for role, held in ROLE_PERMISSIONS.items() if Permission.POLICY_WRITE in held)
        )
        raise forbidden(
            f"insufficient rights: `{Permission.POLICY_WRITE}` needs a higher role on "
            f"{org_slug}/{project.slug} (roles that hold it: {holders})"
        )


async def write_policy(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    text: str,
    *,
    activate: bool = True,
    **audit: Any,
) -> tuple[PolicyDef, Any]:
    """Validate `text` as `PUT /projects/{id}/policy` does and store it as the next version, audited as
    `policy.put` (with `audit` beside it). Returns the row and the parsed policy."""
    policy = parse_policy(text)
    # A guard nobody applies is refused when written, not warned about (ADR 0101).
    refused = unenforced_governance(policy)
    if refused:
        raise unprocessable(
            "the policy declares guards Tranibor does not enforce (ADR 0101): "
            + "; ".join(i.message for i in refused),
            [
                {"loc": ["policy", *(i.path or "").split(".")], "msg": i.message, "code": i.code}
                for i in refused
            ],
        )
    # Below the organisation's ceiling a project chooses; above it, it does not (S27-05).
    widened = widenings(policy, ceiling_of(await session.get(Organization, project.org_id)))
    if widened:
        raise unprocessable(
            "the policy is wider than the organisation's ceiling: " + "; ".join(widened),
            [{"loc": ["policy", *w.split(":", 1)[0].split(".")], "msg": w} for w in widened],
        )
    # The network warnings stay logged: they are not refused.
    report_unenforced_policy(policy, project.slug)
    # Turning memory off under workflows whose agents ask for it: said, never refused (S51-01).
    log_memory_disabled_warnings(
        await memory_disabled_warnings(
            session,
            project.org_id,
            await active_workflows_of(session, project.id),
            memory_enabled=policy.memory.enabled,
        ),
        project.slug,
    )
    current = await active_policy(session, project.id)
    version = policy.metadata.version
    if current is not None and current.version >= version:
        version = current.version + 1
    if activate and current is not None:
        current.is_active = False
    row = PolicyDef(
        project_id=project.id,
        name=policy.metadata.name,
        version=version,
        yaml=text,
        json_doc=policy.model_dump(mode="json", exclude_none=True),
        is_active=activate,
    )
    session.add(row)
    await session.flush()
    await record(
        session,
        principal,
        "policy.put",
        org_id=project.org_id,
        target_type="policy",
        target_id=row.id,
        name=row.name,
        **audit,
    )
    return row, policy


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _is_content(line: str) -> bool:
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#")


def _block(lines: list[str], start: int) -> int:
    """The index after the last line of the block whose key is at `start`: the lines indented deeper, and
    blank or comment lines between them (trailing ones are not part of it)."""
    key_indent = _indent(lines[start])
    end = start + 1
    for index in range(start + 1, len(lines)):
        if _is_content(lines[index]):
            if _indent(lines[index]) <= key_indent and not lines[index].lstrip().startswith("- "):
                break
            end = index + 1
    return end


def _find_key(lines: list[str], key: str, lo: int, hi: int, indent: int | None) -> int | None:
    for index in range(lo, hi):
        line = lines[index]
        if not _is_content(line) or not re.match(rf"\s*{re.escape(key)}\s*:", line):
            continue
        if indent is None or _indent(line) == indent:
            return index
    return None


def _child_indent(lines: list[str], start: int, end: int, default: int) -> int:
    for index in range(start + 1, end):
        if _is_content(lines[index]):
            return _indent(lines[index])
    return default


def text_with_host(text: str, host: str) -> str | None:
    """`text` with `host` added to `sandbox.network.allow_domains`, everything else as written, or None
    when the text is shaped so that a line edit is not safe (a flow mapping, say)."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    sandbox = _find_key(lines, "sandbox", 0, len(lines), 0)
    if sandbox is None:
        lines += ["sandbox:", "  network:", f"    allow_domains: [{host}]"]
        return "\n".join(lines) + "\n"
    if re.match(r"\s*sandbox\s*:\s*[^\s#]", lines[sandbox]):
        return None
    sandbox_end = _block(lines, sandbox)
    level = _child_indent(lines, sandbox, sandbox_end, 2)
    network = _find_key(lines, "network", sandbox + 1, sandbox_end, level)
    if network is None:
        lines[sandbox + 1 : sandbox + 1] = [
            f"{' ' * level}network:",
            f"{' ' * (level + 2)}allow_domains: [{host}]",
        ]
        return "\n".join(lines) + "\n"
    if re.match(r"\s*network\s*:\s*[^\s#]", lines[network]):
        return None
    network_end = _block(lines, network)
    inner = _child_indent(lines, network, network_end, level + 2)
    allow = _find_key(lines, "allow_domains", network + 1, network_end, inner)
    if allow is None:
        lines.insert(network + 1, f"{' ' * inner}allow_domains: [{host}]")
        return "\n".join(lines) + "\n"
    line = lines[allow]
    flow = re.match(r"^(\s*allow_domains\s*:\s*\[)(.*?)(\])(.*)$", line)
    if flow:
        before, items, close, rest = flow.groups()
        joined = f"{items.rstrip()}, {host}" if items.strip() else host
        lines[allow] = f"{before}{joined}{close}{rest}"
        return "\n".join(lines) + "\n"
    if re.match(r"\s*allow_domains\s*:\s*(#.*)?$", line):
        items_end = _block(lines, allow)
        if items_end == allow + 1:  # no entries: null
            lines[allow] = f"{' ' * inner}allow_domains: [{host}]"
        else:
            last = max(i for i in range(allow + 1, items_end) if _is_content(lines[i]))
            dash = re.match(r"^(\s*-\s+)", lines[last])
            if dash is None:
                return None
            lines.insert(last + 1, f"{dash.group(1)}{host}")
        return "\n".join(lines) + "\n"
    return None


@dataclass(frozen=True)
class HostOpened:
    """What `add_host` did: the policy version it wrote, or None when the host was open already."""

    host: str
    policy_version: int | None

    @property
    def already_open(self) -> bool:
        return self.policy_version is None


async def add_host(
    session: AsyncSession,
    principal: Principal,
    project: Project,
    host: str,
    *,
    run: Run | None = None,
    request_id: str | None = None,
) -> HostOpened:
    """Add `host` to the project's `sandbox.network.allow_domains`, as the next policy version.

    The caller has checked the right (`require_policy_write`). The project row is locked first: two hosts
    approved at once are both kept, one version each. 422, naming the layer, when the host would still not
    reach a run (a deny, the ceiling, the agent's own list, the organisation's egress allowlist); nothing is
    written then. A host the policy already allows writes nothing."""
    await session.execute(select(Project.id).where(Project.id == project.id).with_for_update())
    current = await active_policy(session, project.id)
    if current is None:
        raise unprocessable("the project has no stored policy to add the host to")
    stored = policy_model(current)
    already = covered(host, stored.sandbox.network.allow_domains) is not None
    edited = current.yaml
    if not already:
        edited = text_with_host(current.yaml, host) or ""
        expected = stored.model_dump(mode="json", exclude_none=True)
        expected["sandbox"]["network"]["allow_domains"] = [*stored.sandbox.network.allow_domains, host]
        try:
            ok = parse_policy(edited).model_dump(mode="json", exclude_none=True) == expected
        except Exception:
            ok = False
        if not ok:
            raise unprocessable(
                f"the policy text cannot be edited safely: add `{host}` to sandbox.network.allow_domains "
                "by hand"
            )
    agent = await agent_version_network(
        session, project.org_id, run.agent_slug if run else None, run.agent_version if run else None
    )
    # The layers are judged on the stored policy: the edit touches nothing they read but the allowlist.
    why = await layer_refusing_host(session, project, host, agent)
    if why is not None:
        raise unprocessable(f"`{host}` would still not be reachable: {why}")
    if already:
        return HostOpened(host, None)
    row, _ = await write_policy(
        session,
        principal,
        project,
        edited,
        activate=True,
        **({"request_id": request_id} if request_id else {}),
    )
    return HostOpened(host, row.version)
