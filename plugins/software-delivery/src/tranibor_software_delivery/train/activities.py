# SPDX-License-Identifier: Apache-2.0
"""The activities of a release train that drains (ADR 0302): windows, GitOps promotion, soak, canary,
rollback, notes.

The `software-delivery` plugin's since round D of ADR 0181, registered on the orchestrator's workers through
the worker seam under the names every recorded history carries (`load_train_config`, `check_window` ...).
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from temporalio import activity
from tranibor_api.db.models import Deployment, Finding, Project, Release, WorkItem
from tranibor_api.logging import get_logger
from tranibor_api.services import persist_event
from tranibor_core import Change, PrRef, utcnow
from tranibor_orchestrator.activities.base import (
    db,
    project_bundle,
    tell_project,
)
from tranibor_orchestrator.activities.schedules import cron_due
from tranibor_orchestrator.config import get_settings
from tranibor_orchestrator.wire_names import read_key

from ..connectors import cd_of, scm_of
from ..names import ReleaseEvent
from ..notices import APPROVAL_REQUESTED, DEPLOYED, ROLLED_BACK, TERRAFORM_FAILED

logger = get_logger("choregos.train")


def _batch(release: Release) -> str:
    return f"Batch {release.batch_no}: {len(release.items)} work item(s)."


WEEKDAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}


async def _observe(seconds: float) -> None:
    """Observation wait (soak, canary step).

    With the simulated adapters there is nothing to observe: the wait is useless and would slow
    the tests and the demo. For real, it is capped and punctuated with heartbeats.
    """
    if get_settings().fakes or seconds <= 0:
        return
    await asyncio.sleep(min(seconds, 30.0))


#: What a train's policy meant where it said nothing: the defaults of the contract it had (ADR 0302 removed
#: it), for a train that relays while it drains.
TRAIN_DEFAULTS: dict[str, Any] = {
    "mode": "train",
    "batch_min": 1,
    "batch_max": 8,
    "soak_minutes": 10,
    "auto_rollback": True,
    "freeze_on_rollback": True,
}
EXPRESS_SOAK_MINUTES = 5


def _stored_train(bundle: Any, env: str) -> dict[str, Any] | None:
    """What the project's stored policy says of the train of `env`: the contract has no model of it any more
    (`PolicyDelivery.release_train`), so it is read as it was written."""
    stored = bundle.policy.delivery.release_train.get(env)
    return dict(stored) if isinstance(stored, dict) else None


@activity.defn(name="load_train_config")
async def load_train_config(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        stored = _stored_train(bundle, payload["env"])
        if stored is None:
            return {"mode": "auto_sync"}
        config = {**TRAIN_DEFAULTS, **{key: value for key, value in stored.items() if value is not None}}
        express = config.get("express_lane")
        if isinstance(express, dict):
            config["express_soak_minutes"] = express.get("soak_minutes", EXPRESS_SOAK_MINUTES)
        config["project_id"] = bundle.project.id
        config["apps"] = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
        return config


def _parse_windows(windows: list[str]) -> list[tuple[set[int], int, int]]:
    """`Mon-Thu 09:00-18:00` -> (days, start minute, end minute)."""
    parsed: list[tuple[set[int], int, int]] = []
    for window in windows:
        try:
            days_part, hours_part = window.split(" ", 1)
            start_h, end_h = hours_part.split("-", 1)
            days: set[int] = set()
            for chunk in days_part.split(","):
                if "-" in chunk:
                    first, last = chunk.split("-", 1)
                    start, end = WEEKDAYS[first.strip().lower()[:3]], WEEKDAYS[last.strip().lower()[:3]]
                    days.update(range(start, end + 1))
                else:
                    days.add(WEEKDAYS[chunk.strip().lower()[:3]])
            parsed.append((days, _minutes(start_h), _minutes(end_h)))
        except (ValueError, KeyError):
            continue
    return parsed


def _minutes(value: str) -> int:
    hours, _, minutes = value.strip().partition(":")
    return int(hours) * 60 + int(minutes or 0)


@activity.defn(name="check_window")
async def check_window(payload: dict[str, Any]) -> dict[str, Any]:
    """Is the window open, and is the cron due?"""
    config = payload["config"]
    now = datetime.now(UTC)
    windows = _parse_windows(list(config.get("windows", [])))
    open_now = True
    if windows:
        minute_of_day = now.hour * 60 + now.minute
        open_now = any(
            now.weekday() in days and start <= minute_of_day <= end for days, start, end in windows
        )
    due = bool(config.get("schedule")) and cron_due(str(config["schedule"]), now)
    next_departure = (now + timedelta(minutes=30)).isoformat()
    return {"open": open_now, "due": due, "wait_seconds": 60, "next_departure": next_departure}


@activity.defn(name="create_release")
async def create_release(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        existing = (
            await session.execute(
                select(Release).where(
                    Release.project_id == bundle.project.id,
                    Release.env == payload["env"],
                    Release.batch_no == payload["batch_no"],
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return {"release_id": existing.id, "reused": True}
        row = Release(
            project_id=bundle.project.id,
            env=payload["env"],
            batch_no=payload["batch_no"],
            status="departing",
            items=payload["items"],
            started_at=utcnow(),
            notes="voie express (hotfix)" if payload.get("express") else None,
        )
        session.add(row)
        await session.flush()
        await persist_event(
            session,
            ReleaseEvent.DEPARTED,
            project_id=bundle.project.id,
            project_slug=bundle.slug,
            subject=row.id,
            release_id=row.id,
            env=payload["env"],
            items=len(payload["items"]),
        )
        return {"release_id": row.id, "reused": False}


@activity.defn(name="promote")
async def promote(payload: dict[str, Any]) -> dict[str, Any]:
    """GitOps promotion: a PR on the environments repository, never a `kubectl apply`."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        release = await session.get(Release, payload["release_id"])
        if release is None:
            return {"ok": False, "reason": "unknown release"}
        apps = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
        tag = f"R-{utcnow():%Y.%m.%d}-{release.batch_no}"
        changes = [Change(app=app, tag=tag) for app in apps]
        ref = await cd_of(bundle.adapters).promote(payload["env"], changes, tag)
        release.status = "staging"
        release.promotion_url = ref.url
        session.add(
            Deployment(
                release_id=release.id,
                env=payload["env"],
                revision=tag,
                cd_ref=ref.ref,
                status="promoting",
                started_at=utcnow(),
            )
        )
        await persist_event(
            session,
            ReleaseEvent.STAGED,
            project_id=bundle.project.id,
            project_slug=bundle.slug,
            subject=release.id,
            release_id=release.id,
            env=payload["env"],
            promotion_url=ref.url,
        )
        return {"ok": True, "promotion_url": ref.url, "revision": tag}


async def _close_deployment(session: Any, release_id: str, status: str) -> None:
    """Close the deployment row opened by `promote`.

    Without this closing, a deployment would stay "promoting" forever: the delivery metrics could
    not tell a successful production release from one that was cancelled.
    """
    row = (
        (
            await session.execute(
                select(Deployment)
                .where(Deployment.release_id == release_id, Deployment.ended_at.is_(None))
                .order_by(Deployment.started_at.desc())
            )
        )
        .scalars()
        .first()
    )
    if row is not None:
        row.status = status
        row.ended_at = utcnow()


@activity.defn(name="run_smoke")
async def run_smoke(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        apps = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
        for app in apps:
            health = await cd_of(bundle.adapters).health(app)
            if health.status in {"Degraded", "Missing"}:
                return {"ok": False, "reason": f"{app}: {health.status} {health.message}"}
        return {"ok": True}


@activity.defn(name="soak")
async def soak(payload: dict[str, Any]) -> dict[str, Any]:
    """Observation period: we look at the health, we deploy nothing more."""
    minutes = int(payload.get("minutes", 10))
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        apps = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
    checks = max(1, min(minutes, 6))
    interval = (minutes * 60) / checks if minutes else 0
    for _ in range(checks):
        await _observe(interval)
        with contextlib.suppress(RuntimeError):
            activity.heartbeat({"phase": "soak"})
        async with db() as session:
            bundle = await project_bundle(session, payload["project_slug"])
            for app in apps:
                health = await cd_of(bundle.adapters).health(app)
                if health.status == "Degraded":
                    return {"ok": False, "reason": f"{app} degraded during the soak"}
    return {"ok": True}


@activity.defn(name="request_approval")
async def request_approval(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        release = await session.get(Release, payload["release_id"])
        if release is None:
            return {"requested": False}
        release.status = "awaiting_approval"
        notified = await tell_project(
            session,
            bundle,
            APPROVAL_REQUESTED,
            f"{release.id}:{payload.get('group') or ''}",
            title=f"Approval requested — {bundle.slug} → {payload['env']}",
            line=_batch(release),
            severity="warning",
        )
        await persist_event(
            session,
            ReleaseEvent.APPROVAL_REQUESTED,
            project_id=bundle.project.id,
            project_slug=bundle.slug,
            subject=release.id,
            release_id=release.id,
            group=payload.get("group"),
        )
        return {"requested": True, "notified": notified}


@activity.defn(name="promote_canary_step")
async def promote_canary_step(payload: dict[str, Any]) -> dict[str, Any]:
    """A canary step: raise the weight, look at the analysis, abandon if it fails."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        apps = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
        release = await session.get(Release, payload["release_id"])
        if release is not None:
            release.status = "promoting"
    await _observe(int(payload.get("minutes", 0)) * 60)
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        for app in apps:
            state = await cd_of(bundle.adapters).rollout_status(app)
            if state.phase in {"Degraded", "Aborted"}:
                await cd_of(bundle.adapters).abort_rollout(app)
                return {"ok": False, "reason": f"analysis failed on {app}: {state.message}"}
    return {"ok": True, "weight": payload.get("weight")}


@activity.defn(name="verify_prod")
async def verify_prod(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        apps = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
        for app in apps:
            health = await cd_of(bundle.adapters).health(app)
            if health.status not in {"Healthy", "Progressing"}:
                return {"ok": False, "reason": f"{app}: {health.status}"}
        release = await session.get(Release, payload["release_id"])
        if release is not None:
            release.verdict = {"go": True, "checked_apps": apps}
        return {"ok": True}


@activity.defn(name="finish_release")
async def finish_release(payload: dict[str, Any]) -> dict[str, Any]:
    """Closing: release notes, work items marked deployed, event, notification, and each work item
    of the batch told that ITS train delivered (ADR 0041): it awaited a `cd.*` that nothing sent."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        release = await session.get(Release, payload["release_id"])
        if release is None:
            return {"ok": False}
        release.status = "done"
        release.ended_at = utcnow()
        release.approved_by = payload.get("approved_by") or release.approved_by
        await _close_deployment(session, release.id, "succeeded")
        notes = _release_notes(release)
        release.notes = notes
        tickets = await _release_work_items(session, bundle, release)
        for row in tickets.values():
            if row is not None:
                documents = dict(row.documents or {})
                documents["deployed_release"] = release.id
                row.documents = documents
        await persist_event(
            session,
            ReleaseEvent.VERIFIED,
            project_id=bundle.project.id,
            project_slug=bundle.slug,
            subject=release.id,
            release_id=release.id,
            env=release.env,
            items=len(release.items),
        )
        notified = await tell_project(
            session,
            bundle,
            DEPLOYED,
            release.id,
            title=f"Deployed — {bundle.slug} → {release.env}",
            line=_batch(release),
            severity="success",
        )
        to_notify = _recipients(bundle.slug, tickets)
        env = release.env
    # After the transaction commits: the notified work item re-reads a finished release.
    await _notify_work_items(to_notify, "cd.rollout.completed", payload["release_id"], env)
    return {"ok": True, "notes": notes, "notified": notified}


async def _release_work_items(session: Any, bundle: Any, release: Release) -> dict[str, WorkItem | None]:
    return await _work_items_by_key(
        session, bundle, [str(item.get("work_item_key") or "") for item in release.items]
    )


async def _work_items_by_key(session: Any, bundle: Any, keys: list[str]) -> dict[str, WorkItem | None]:
    tickets: dict[str, WorkItem | None] = {}
    for key in keys:
        tickets[key] = (
            await session.execute(
                select(WorkItem).where(WorkItem.project_id == bundle.project.id, WorkItem.tracker_key == key)
            )
        ).scalar_one_or_none()
    return tickets


@activity.defn(name="confirm_auto_sync")
async def confirm_auto_sync(payload: dict[str, Any]) -> dict[str, Any]:
    """`auto_sync`: Argo follows `main`, there is no departure. The work item is delivered when the
    environment's applications are healthy, handed back to a human if they degrade (#278); still
    in progress, nothing is said and the train asks again. At the last attempt (`conclude`), not
    being healthy is a failure: the work item would otherwise wait 72 h with nobody knowing why."""
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        apps = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
        states = {app: (await cd_of(bundle.adapters).health(app)).status for app in apps}
        to_notify = _recipients(
            bundle.slug, await _work_items_by_key(session, bundle, list(payload["items"]))
        )
    if all(state == "Healthy" for state in states.values()):
        type_, ok = "cd.rollout.completed", True
    elif any(state == "Degraded" for state in states.values()) or read_key(payload, "conclude"):
        type_, ok = "cd.rollout.aborted", False
    else:
        return {"ok": None, "states": states}
    await _notify_work_items(to_notify, type_, str(payload["sync_id"]), str(payload["env"]))
    return {"ok": ok, "states": states}


@activity.defn(name="confirmer_auto_sync")  # lang: fr-ok
async def confirmer_auto_sync(payload: dict[str, Any]) -> dict[str, Any]:
    """The French name, kept registered for recorded histories and trains in flight (S34-02)."""
    return await confirm_auto_sync(payload)


def _recipients(slug: str, tickets: dict[str, WorkItem | None]) -> list[tuple[str, str]]:
    """The interpreter of each known work item: the one it recorded, else its deterministic identifier."""
    from tranibor_api.temporal import interpreter_id

    return [
        (row.temporal_wf_id or interpreter_id(slug, key), key)
        for key, row in tickets.items()
        if row is not None
    ]


async def _notify_work_items(
    recipients: list[tuple[str, str]], type_: str, release_id: str, env: str
) -> None:
    """One `inbound` signal per work item, like a CD event. The delivery id is stable: a replayed
    activity sends the same one. A work item stopped in the meantime no longer listens; that is not
    a failure of the train, and it must not make its closing fail."""
    for workflow_id, key in recipients:
        event = {
            "type": type_,
            "source": "release-train",
            "delivery_id": f"{release_id}:{key}",
            "work_item_key": key,
            "payload": {"env": env, "release_id": release_id},
        }
        try:
            await activity.client().get_workflow_handle(workflow_id).signal("inbound", event)
        except Exception as error:
            logger.warning(
                "work item not notified", workflow_id=workflow_id, release=release_id, error=str(error)
            )


def _release_notes(release: Release) -> str:
    lines = [f"### Release R-{release.batch_no} — {release.env}", ""]
    for item in release.items:
        title = item.get("title") or item.get("work_item_key")
        lines.append(f"- {item.get('work_item_key')} — {title}")
    return "\n".join(lines)


@activity.defn(name="rollback")
async def rollback(payload: dict[str, Any]) -> dict[str, Any]:
    """Rollback: rollout aborted, release marked, incident recorded, alert sent."""
    to_notify: list[tuple[str, str]] = []
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        release = await session.get(Release, payload["release_id"])
        apps = (
            list(bundle.config.delivery_section.gitops.apps)
            if bundle.config.delivery_section.gitops
            else [bundle.slug]
        )
        for app in apps:
            await cd_of(bundle.adapters).abort_rollout(app)
        if release is not None:
            to_notify = _recipients(bundle.slug, await _release_work_items(session, bundle, release))
            release.status = "rolled_back"
            release.ended_at = utcnow()
            release.verdict = {"go": False, "reason": payload.get("reason", "")}
            await _close_deployment(session, release.id, "rolled_back")
            session.add(
                Finding(
                    project_id=bundle.project.id,
                    title=f"Rollback {bundle.slug} → {release.env} (batch {release.batch_no})",
                    type="bug",
                    severity="critical",
                    evidence=str(payload.get("reason", "")),
                    status="pending",
                )
            )
            await persist_event(
                session,
                ReleaseEvent.ROLLED_BACK,
                project_id=bundle.project.id,
                project_slug=bundle.slug,
                subject=release.id,
                release_id=release.id,
                env=release.env,
                reason=payload.get("reason"),
            )
        if bundle.engine.memory_enabled():
            from tranibor_core import Fact, Provenance

            await bundle.adapters.memory.write_fact(
                bundle.slug,
                Fact(
                    kind="incident",
                    subject=f"incident:{bundle.slug}:{utcnow():%Y-%m-%d}",
                    content=f"Rollback on {release.env if release else '?'}: {payload.get('reason', '')}",
                    provenance=Provenance(source="cd", ref=payload.get("release_id")),
                ),
            )
        notified = await tell_project(
            session,
            bundle,
            ROLLED_BACK,
            str(payload["release_id"]),
            title=f"Rollback — {bundle.slug} → {payload['env']}",
            # The reason is the tool's own text: it is on the release, behind the link.
            line=_batch(release) if release is not None else "",
            severity="error",
        )
    # The work item waited for its train until the timeout, then ended with a human not knowing why.
    await _notify_work_items(to_notify, "cd.rollout.aborted", payload["release_id"], payload["env"])
    return {"ok": True, "notified": notified}


@activity.defn(name="mark_release")
async def mark_release(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        release = await session.get(Release, payload["release_id"])
        if release is None:
            return {"ok": False}
        release.status = payload["status"]
        if payload.get("reason"):
            release.notes = payload["reason"]
        return {"ok": True}


@activity.defn(name="train_stats")
async def train_stats(payload: dict[str, Any]) -> dict[str, Any]:
    async with db() as session:
        candidates = (
            (await session.execute(select(Project).where(Project.slug == payload["project_slug"])))
            .scalars()
            .all()
        )
        if len(candidates) != 1:
            # None, or a slug in two organisations: the statistics do not guess.
            return {}
        project = candidates[0]
        count = (
            await session.execute(
                select(func.count()).select_from(Release).where(Release.project_id == project.id)
            )
        ).scalar_one()
        return {"releases": int(count)}


@activity.defn(name="apply_terraform")
async def apply_terraform(payload: dict[str, Any]) -> dict[str, Any]:
    """Trigger the Atlantis `apply` of the batch's infrastructure PRs, after approval (docs/plan/05).

    Tranibor holds no cloud credential: it comments `atlantis apply` on the infrastructure PR
    and awaits the verdict of the `atlantis/apply` check. Atlantis holds the lock and the
    credentials; the train merely chooses the moment: during a departure, after the approval,
    never in between.
    """
    async with db() as session:
        bundle = await project_bundle(session, payload["project_slug"])
        spec = (_stored_train(bundle, payload["env"]) or {}).get("terraform")
        if not isinstance(spec, dict) or spec.get("via") != "atlantis":
            return {"applied": [], "skipped": "Atlantis is not configured for this environment"}
        release = await session.get(Release, payload["release_id"])
        if release is None:
            return {"applied": [], "skipped": "unknown release"}
        prs = [
            (item.get("work_item_key", ""), str(item["infra_pr_url"]))
            for item in release.items
            if item.get("infra_pr_url")
        ]
        scm = scm_of(bundle.adapters)
        slug = bundle.slug

    if not prs:
        return {"applied": [], "skipped": "no infrastructure pull request in this batch"}

    applied: list[str] = []
    for key, url in prs:
        ref = _pr_ref(url)
        if ref is None:
            return {"applied": applied, "ok": False, "reason": f"unreadable pull request URL: {url}"}
        await scm.comment_pr(ref, "atlantis apply")
        verdict = await _await_atlantis(scm, ref, int(payload.get("timeout_minutes", 30)))
        if verdict != "success":
            async with db() as session:
                await tell_project(
                    session,
                    bundle,
                    TERRAFORM_FAILED,
                    f"{payload['release_id']}:{key}",
                    title=f"Terraform apply failed — {slug} → {payload['env']}",
                    line=f"{key}: {verdict}",
                    url=url,
                    severity="error",
                )
            return {"applied": applied, "ok": False, "reason": f"apply {verdict} on {url}"}
        applied.append(url)
    return {"applied": applied, "ok": True}


def _pr_ref(url: str) -> PrRef | None:
    """`https://github.com/org/repo/pull/42` → `PrRef(repo="org/repo", number=42)`."""
    parts = [segment for segment in url.split("/") if segment]
    if len(parts) < 4 or not parts[-1].isdigit():
        return None
    return PrRef(repo=f"{parts[-4]}/{parts[-3]}", number=int(parts[-1]), url=url)


POLL_SECONDS = 15


async def _await_atlantis(scm: Any, ref: PrRef, timeout_minutes: int) -> str:
    """Await the `atlantis/apply` check. Returns its conclusion, or `timeout`.

    The number of polls is bounded, not only the duration: with the simulated adapters, the wait
    costs nothing and a time bound alone would spin idle.
    """
    polls = max(1, int(timeout_minutes * 60 / POLL_SECONDS))
    for _ in range(polls):
        state = await scm.get_pr(ref)
        check = next((c for c in state.checks if c.name == "atlantis/apply"), None)
        if check is not None and check.status == "completed":
            return str(check.conclusion or "unknown")
        with contextlib.suppress(RuntimeError):
            activity.heartbeat({"pr": ref.number})
        await _observe(POLL_SECONDS)
    return "timeout"
