# SPDX-License-Identifier: Apache-2.0
"""The plugins a plugin requires that the organisation has not installed, and installing them in the same
gesture (S102-20).

A plugin's `requires.plugins` names other plugins and the range of each it was written against (a server
that implements another plugin's profile requires that plugin, ADR 0224). The installer refuses a plugin
whose required plugins are not installed; before S102-20 the administrator had to find each one and install
it by hand, then ask again. Now the install and upgrade routes find them first:

- `missing` lists every required plugin the organisation lacks, the required plugins' own requirements
  included (each plugin once, the requirements of a plugin before it), each with the newest version the
  SAME source offers inside the range, and what its own gate says for this caller;
- without `with_required`, the route refuses with `required_plugins_missing` and that list, so the console
  can say what the gesture would also install; `required_plugin_unavailable` when the source offers no
  version inside a range;
- with `with_required`, `install_missing` installs each one through the install's own path (the gate, its
  waiver, `plugin.approval.waived`, `plugin.install`), dependencies first, in the request's transaction:
  a refusal later in the gesture leaves none of them installed. A required plugin that needs a second
  approval is never installed this way: the route refuses `required_plugin_needs_approval` before anything
  is written, and the administrator installs that one first (it goes to approval).

Replaying the gesture after it succeeded installs nothing twice: a required plugin installed by the first
call is no longer missing (ADR 0008).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from tranibor_core.plugins import Plugin

from ..config import Settings
from ..errors import ApiError, unprocessable
from ..rbac import Principal
from . import plugin_approvals as approvals
from . import plugin_installer as installer
from .plugin_sources import PluginGate
from .plugin_supply import PluginSupply, obtain_gated

#: The refusal codes of a gesture whose plugin requires plugins the organisation lacks.
MISSING = "required_plugins_missing"
UNAVAILABLE = "required_plugin_unavailable"
NEEDS_APPROVAL = "required_plugin_needs_approval"

#: How the route's gate applies to this caller: the gate as it stands for them, and what stood for the
#: second person when the waiver did (`source_policy`, `deployment`), as an install's own gate.
Admit = Callable[[PluginGate], tuple[PluginGate, str | None]]


@dataclass(frozen=True)
class Required:
    """A plugin the gesture's plugin requires, directly or through another, that is not installed."""

    name: str
    #: the range `required_by` requires
    range: str
    #: the newest version the same source offers inside `range`; `None` when it offers none
    version: str | None
    required_by: str
    #: why a second administrator must approve it, as the gate says for this caller; empty when one is enough
    reasons: tuple[str, ...] = ()

    @property
    def needs_approval(self) -> bool:
        return bool(self.reasons)

    def as_problem(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "range": self.range,
            "version": self.version,
            "required_by": self.required_by,
            "needs_approval": self.needs_approval,
        }


def requirements_of(plugin: Plugin) -> list[tuple[str, str]]:
    """`requires.plugins` as `(name, range)`; a bare name requires any version."""
    found: list[tuple[str, str]] = []
    for required in (plugin.manifest.get("requires") or {}).get("plugins") or []:
        if isinstance(required, dict):
            found.append((str(required.get("name")), str(required.get("version") or "*")))
        else:
            found.append((str(required), "*"))
    return found


async def missing(
    session: AsyncSession, org_id: str, supply: PluginSupply, source: str, plugin: Plugin, admit: Admit
) -> list[Required]:
    """Every plugin `plugin` requires, directly or not, that the organisation has not installed: a plugin's
    requirements before it, each plugin once. Nothing is written."""
    found: list[Required] = []
    seen = {plugin.name}

    async def visit(current: Plugin) -> None:
        for name, wanted in requirements_of(current):
            if name in seen or await installer.installed_row(session, org_id, name) is not None:
                continue
            seen.add(name)
            version = await supply.offered(source, name, wanted)
            if version is None:
                found.append(Required(name, wanted, None, current.name))
                continue
            async with obtain_gated(supply, source, name, version) as (required, gate):
                await visit(required)
                admitted, _ = admit(gate)
                found.append(Required(name, wanted, version, current.name, admitted.reasons))

    await visit(plugin)
    return found


def _problem(code: str, detail: str, found: list[Required], blocking: list[Required]) -> ApiError:
    return unprocessable(
        detail,
        [{"code": code, "loc": ["requires", "plugins", r.name], "msg": _sentence(r)} for r in blocking],
        extra={"code": code, "required_plugins": [r.as_problem() for r in found]},
    )


def _sentence(required: Required) -> str:
    if required.version is None:
        return (
            f"`{required.required_by}` requires `{required.name}` {required.range}, and the source offers no "
            "version inside that range"
        )
    if required.needs_approval:
        return f"`{required.name}` {required.version} needs a second administrator's approval: " + "; ".join(
            required.reasons
        )
    return (
        f"`{required.required_by}` requires `{required.name}` {required.range}: "
        f"{required.version} would be installed"
    )


def refusal(plugin: Plugin, found: list[Required], *, with_required: bool) -> ApiError | None:
    """Why the gesture cannot go on, or `None` when it can: nothing is missing, or `with_required` and every
    missing plugin can be installed by one administrator now."""
    if not found:
        return None
    unavailable = [r for r in found if r.version is None]
    if unavailable:
        return _problem(
            UNAVAILABLE,
            f"`{plugin.name}` requires "
            + ", ".join(f"`{r.name}` {r.range}" for r in unavailable)
            + ", which the source does not offer",
            found,
            unavailable,
        )
    if not with_required:
        return _problem(
            MISSING,
            f"`{plugin.name}` requires "
            + ", ".join(f"`{r.name}`" for r in found)
            + ", not installed: ask again with `with_required` to install "
            + ", ".join(f"`{r.name}` {r.version}" for r in found)
            + " first",
            found,
            found,
        )
    gated = [r for r in found if r.needs_approval]
    if gated:
        return _problem(
            NEEDS_APPROVAL,
            "nothing was installed: "
            + ", ".join(f"`{r.name}` {r.version}" for r in gated)
            + " needs a second administrator's approval; install it first, then ask again",
            found,
            gated,
        )
    return None


async def install_missing(
    session: AsyncSession,
    org_id: str,
    supply: PluginSupply,
    source: str,
    found: list[Required],
    settings: Settings,
    principal: Principal,
    admit: Admit,
) -> list[dict[str, str]]:
    """Installs `found` in order (a plugin's requirements first), each through an install's own path: its
    gate obtained again, its waiver recorded as `plugin.approval.waived`, then `plugin.install`. Returns
    what was installed, as `PluginRef`s."""
    done: list[dict[str, str]] = []
    for required in found:
        assert required.version is not None
        async with obtain_gated(supply, source, required.name, required.version) as (plugin, offered_gate):
            gate, waived = admit(offered_gate)
            if gate.needs_second_approval:  # the source changed since `missing` read it
                raise refusal_of_gated(required, gate)
            if waived:
                await approvals.record_waiver(
                    session, principal, org_id, plugin, gate, action=approvals.INSTALL, source=source,
                    by=waived,
                )  # fmt: skip
            await installer.install(session, org_id, plugin, source, settings, principal, approval=waived)
            done.append({"name": plugin.name, "version": plugin.version})
    return done


def refusal_of_gated(required: Required, gate: PluginGate) -> ApiError:
    gated = Required(required.name, required.range, required.version, required.required_by, gate.reasons)
    return _problem(
        NEEDS_APPROVAL,
        f"nothing was installed: `{gated.name}` {gated.version} needs a second administrator's approval; "
        "install it first, then ask again",
        [gated],
        [gated],
    )


__all__ = [
    "MISSING",
    "NEEDS_APPROVAL",
    "UNAVAILABLE",
    "Admit",
    "Required",
    "install_missing",
    "missing",
    "refusal",
    "requirements_of",
]
