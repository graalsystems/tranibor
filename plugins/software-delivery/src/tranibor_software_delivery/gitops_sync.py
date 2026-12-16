# SPDX-License-Identifier: Apache-2.0
"""Deploying with a GitOps provider, without an agent (ADR 0302): the planned effect `gitops.sync` and the
guarantee `applications_healthy`.

`gitops.sync` deploys the project's applications through a connector that implements the profile
`gitops/gitops@1` (the plugin `gitops-argocd` for Argo CD). When its action is proposed, the platform asks the
provider to read git again, reads each application and what a sync would change, writes that plan for the
approver, and pins the revision: what is approved is one `sync_application` per application, each with the
commit the approver read. Nothing new writes: each is an ordinary `connector.call`, under the connector's
policy, journalled and idempotent.

A sync is asynchronous: the provider answers "requested". `applications_healthy`, on the same transition,
waits for what was asked to be what runs: the approved revision deployed and the application healthy. It is
the platform's reading, not an agent's word.

The platform never rolls back by itself: it would undo, without anyone asking, what a person approved, on the
word of a health that a controller may take minutes to settle. The transition's `on_fail` says where the work
item goes, with what is wrong."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from tranibor_core.gates import GateContext, GateOutcome, ProviderRequest, context_provider, gate

from .deployments import record_deployment
from .names import NAME

EFFECT = "gitops.sync"
GATE = "applications_healthy"
#: The context provider the gate reads, and the profile a connector implements to be a GitOps provider.
PROVIDER = "gitops"
PROFILE = "gitops/gitops@1"
SYNC = "sync_application"

MAX_APPLICATIONS = 20
#: How long an application that is neither converged nor still moving is given before the guarantee fails.
GRACE_MINUTES = 10
#: What a health that may still settle by itself reads: the guarantee keeps waiting, up to `timeout_hours`.
MOVING = frozenset({"Progressing"})
_LISTED = 12


# ───────────────────────────── the plan ─────────────────────────────


async def _provider_connector(ctx: Any, named: str) -> str:
    """The connector to deploy through: the one named, else the only one this project may sync with."""
    from sqlalchemy import select
    from tranibor_api.db.models import OrgConnector
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services.connectors import policy_for_project

    rows = (
        (
            await ctx.session.execute(
                select(OrgConnector)
                .where(OrgConnector.org_id == ctx.project.org_id)
                .order_by(OrgConnector.name)
            )
        )
        .scalars()
        .all()
    )
    providers = [c.name for c in rows if PROFILE in ((c.plugin_server or {}).get("implements") or [])]
    if named:
        if named not in providers:
            known = ", ".join(providers) or "none"
            raise EffectRefused(
                f"{EFFECT}: `{named}` is no GitOps provider of the organisation (a connector that implements "
                f"{PROFILE}: {known})"
            )
        return named
    usable = [
        name
        for name in providers
        if await policy_for_project(ctx.session, ctx.project, name, SYNC) != "forbidden"
    ]
    if len(usable) == 1:
        return str(usable[0])
    if not usable:
        raise EffectRefused(
            f"{EFFECT}: no GitOps provider this project may sync with. Install the plugin `gitops-argocd` "
            f"(Argo CD), open `{SYNC}` on its connector, and make it available to the project"
        )
    raise EffectRefused(f"{EFFECT}: several GitOps providers ({', '.join(usable)}): name one in `connector`")


def _applications(project: Any, asked: Any) -> list[str]:
    """What is deployed: the names written, else the project's `delivery.gitops.apps`, else its slug."""
    from tranibor_api.effects import EffectRefused
    from tranibor_api.services.definitions import project_config

    if not asked:
        gitops = project_config(project).delivery_section.gitops
        asked = list(gitops.apps) if gitops is not None and gitops.apps else [project.slug]
    if isinstance(asked, str):
        asked = asked.split(",")
    if not isinstance(asked, list):
        raise EffectRefused(f"{EFFECT}: `applications` is a list of application names")
    names = [str(name).strip().replace("{project}", project.slug) for name in asked]
    names = list(dict.fromkeys(name for name in names if name))
    if not names:
        raise EffectRefused(f"{EFFECT}: `applications` names no application")
    if len(names) > MAX_APPLICATIONS:
        raise EffectRefused(f"{EFFECT}: {len(names)} applications, more than {MAX_APPLICATIONS}")
    return names


def _short(revision: Any) -> str:
    """A commit as people write it; any other revision (a chart's version) whole."""
    text = str(revision or "")
    if not text:
        return "none"
    return text[:12] if len(text) == 40 and all(c in "0123456789abcdef" for c in text) else text


def _rows(label: str, resources: Any) -> list[str]:
    names = [str(r) for r in resources or []]
    if not names:
        return []
    more = f" and {len(names) - _LISTED} more" if len(names) > _LISTED else ""
    return [f"  - {label}: {', '.join(names[:_LISTED])}{more}"]


def plan_lines(name: str, state: Mapping[str, Any], plan: Mapping[str, Any], revision: str | None) -> str:
    """What the approver reads of one application, in Markdown."""
    deployed, target = _short(state.get("last_deployed_revision")), _short(state.get("compared_revision"))
    if not state.get("revision_moved") and deployed != "none":
        moves = f"`{deployed}`, the revision already deployed"
    else:
        moves = f"`{deployed}` → `{target}`"
    lines = [
        f"- **{name}**: {moves}. Now {state.get('sync_status') or 'Unknown'}, "
        f"{state.get('health') or 'Unknown'}."
    ]
    lines += _rows("creates", plan.get("would_create"))
    lines += _rows("updates", plan.get("would_update"))
    lines += _rows("**deletes**", plan.get("would_prune"))
    lines += _rows("no longer in git, left in place", plan.get("left_alone_without_prune"))
    if not any(plan.get(k) for k in ("would_create", "would_update", "would_prune")):
        lines.append("  - nothing to change: what runs is what git asks for")
    if revision is None:
        why = "automated sync is on" if state.get("auto_sync") else "the provider gives no revision"
        lines.append(f"  - the revision is not pinned ({why}): what git holds at the approval is deployed")
    lines += [f"  - blocked for now: {reason}" for reason in plan.get("blocked") or []]
    lines += [f"  - warning: {warning}" for warning in plan.get("warnings") or []]
    return "\n".join(lines)


async def plan_sync(ctx: Any, params: dict[str, Any]) -> Any:
    """The plan of `gitops.sync`: one `sync_application` per application, at the revision read now."""
    from tranibor_api.effects import EffectRefused
    from tranibor_api.planned_effects import Plan, call_unattended

    unknown = sorted(set(params) - {"connector", "applications", "prune"})
    if unknown:
        raise EffectRefused(
            f"{EFFECT}: unknown parameters {', '.join(unknown)} (known: connector, applications, prune)"
        )
    prune = params.get("prune") in (True, "true", "True")
    connector = await _provider_connector(ctx, str(params.get("connector") or "").strip())
    effects: list[dict[str, Any]] = []
    lines: list[str] = []
    stale = False
    for name in _applications(ctx.project, params.get("applications")):
        try:
            # Git is read again first: a controller polls it, and the revision it compared minutes ago is
            # not the one just merged.
            await call_unattended(ctx, connector, "refresh_application", {"name": name})
        except EffectRefused:
            stale = True
        state = await call_unattended(ctx, connector, "get_application", {"name": name})
        planned = await call_unattended(ctx, connector, "plan_sync", {"name": name, "prune": prune})
        compared = state.get("compared_revision")
        # Argo CD syncs an application under automated sync to its target only.
        revision = str(compared) if compared and not state.get("auto_sync") else None
        arguments: dict[str, Any] = {"name": name, "prune": prune}
        if revision is not None:
            arguments["revision"] = revision
        effects.append(
            {
                "effect": "connector.call",
                "with": {"connector": connector, "operation": SYNC, "arguments": arguments},
            }
        )
        lines.append(plan_lines(name, state, planned, revision))
    if stale:
        lines.append(
            "- git was not read again before this plan (`refresh_application` was refused or failed): a "
            "commit of the last minutes may be missing from it"
        )
    return Plan(effects=effects, summary=f"Deployment through `{connector}`:\n\n" + "\n".join(lines))


# ───────────────────────────── the guarantee ─────────────────────────────


async def read_synced_applications(request: ProviderRequest) -> Mapping[str, Any]:
    """What the work item's last approved deployment asked for, and what each application is now."""
    from sqlalchemy import select
    from tranibor_api.db.models import Action, ActionEffect, Project
    from tranibor_api.effects import EffectContext, EffectRefused
    from tranibor_api.planned_effects import call_unattended

    session = request.session
    actions = (
        (
            await session.execute(
                select(Action)
                .where(Action.work_item_id == request.work_item_id, Action.status == "succeeded")
                .order_by(Action.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    action, calls = next(((a, found) for a in actions if (found := _syncs(a.effects))), (None, []))
    if action is None:
        return {"applications": [], "age_minutes": 0.0}
    finished = [
        row.finished_at
        for row in (await session.execute(select(ActionEffect).where(ActionEffect.action_id == action.id)))
        .scalars()
        .all()
        if row.finished_at is not None
    ]
    since = max(finished, default=action.created_at)
    if since.tzinfo is None:  # SQLite hands back naive times
        since = since.replace(tzinfo=UTC)
    project = await session.get(Project, request.project_id)
    ctx = EffectContext(session=session, action=action, project=project)
    seen: list[dict[str, Any]] = []
    for connector, arguments in calls:
        name = str(arguments.get("name") or "")
        entry: dict[str, Any] = {"name": name, "asked": arguments.get("revision")}
        try:
            state = await call_unattended(ctx, connector, "get_application", {"name": name})
        except EffectRefused as unread:
            entry["unread"] = str(unread)
        else:
            operation = state.get("operation_state") or {}
            entry |= {
                "health": state.get("health"),
                "health_message": state.get("health_message"),
                "sync_status": state.get("sync_status"),
                "deployed": state.get("last_deployed_revision"),
                "in_progress": bool(state.get("operation_in_progress")),
                "phase": operation.get("phase"),
                "message": operation.get("message"),
            }
        seen.append(entry)
    return {
        "applications": seen,
        "age_minutes": (datetime.now(UTC) - since).total_seconds() / 60,
        # What the record of the deployment is filed under (`deployments.py`).
        "action_id": action.id,
        "since": since,
    }


def _syncs(effects: Any) -> list[tuple[str, dict[str, Any]]]:
    """The `(connector, arguments)` of every sync among an action's effects."""
    found = []
    for spec in effects or []:
        call = spec.get("with") or {}
        if spec.get("effect") == "connector.call" and call.get("operation") == SYNC:
            found.append((str(call.get("connector") or ""), dict(call.get("arguments") or {})))
    return found


def _standing(app: Mapping[str, Any]) -> tuple[str, str]:
    """`(converged | moving | failed | short, what it reads)` for one application."""
    name = app.get("name")
    if app.get("unread"):
        return "short", f"{name} could not be read: {app['unread']}"
    if app.get("in_progress"):
        return "moving", f"{name} is syncing"
    health, asked, deployed = app.get("health") or "Unknown", app.get("asked"), app.get("deployed")
    arrived = deployed == asked if asked else app.get("sync_status") == "Synced"
    if not arrived:
        if app.get("phase") in {"Failed", "Error"}:
            return "failed", f"{name}: the sync failed: {str(app.get('message') or 'no message')[:200]}"
        runs = f"runs {_short(deployed)}, not {_short(asked)}" if asked else f"is {app.get('sync_status')}"
        return "short", f"{name} {runs}"
    if health == "Healthy":
        return "converged", f"{name} runs {_short(deployed)}, healthy"
    told = f" ({str(app['health_message'])[:200]})" if app.get("health_message") else ""
    return ("moving" if health in MOVING else "short"), f"{name} is {health}{told}"


def applications_healthy(ctx: GateContext, params: Mapping[str, Any]) -> GateOutcome:
    """Every application the approved deployment synced runs what was approved, and is healthy.

    Pending while a sync runs or a rollout progresses. An application that is neither there nor moving is
    given `grace_minutes` after the sync was asked, then the guarantee fails; a sync the provider says
    failed fails it at once."""
    facts = ctx.facts.get(PROVIDER)
    if facts is None:
        return GateOutcome(GATE, False, pending=True, detail="the applications could not be read yet")
    applications = list(facts.get("applications") or [])
    if not applications:
        return GateOutcome(GATE, False, detail=f"no approved action of this work item did a `{SYNC}`")
    standings = [_standing(app) for app in applications]
    if all(kind == "converged" for kind, _ in standings):
        return GateOutcome(GATE, True, detail="; ".join(said for _, said in standings))
    failed = [said for kind, said in standings if kind == "failed"]
    if failed:
        return GateOutcome(GATE, False, detail="; ".join(failed))
    waiting = "; ".join(said for kind, said in standings if kind != "converged")
    late = float(facts.get("age_minutes") or 0) >= float(params.get("grace_minutes", GRACE_MINUTES))
    if late and any(kind == "short" for kind, _ in standings):
        return GateOutcome(GATE, False, detail=waiting)
    return GateOutcome(GATE, False, pending=True, detail=waiting)


def register_gitops_gate() -> None:
    context_provider(PROVIDER, plugin=NAME, judged=record_deployment)(read_synced_applications)
    gate(
        GATE,
        asynchronous=True,
        reads=(PROVIDER,),
        plugin=NAME,
        summary="the deployed applications run what was approved and are healthy",
    )(applications_healthy)


def declare_gitops_effect() -> None:
    from tranibor_api.planned_effects import declare_planned_effect

    declare_planned_effect(EFFECT, plan_sync)
