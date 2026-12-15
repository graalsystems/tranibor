# SPDX-License-Identifier: Apache-2.0
"""The readiness of a project that delivers code (ADR 0181, round D): its repository is set, and the runner
measures its tests. Asked only when a workflow needs the source control (`scm` among its requirements).

It was the core's `services/readiness.item_repository` until round D; the extension declares it through
`extensions.declare_readiness_item`, and the core evaluates it after the connectors' items, where it was.

A workflow that deploys with `gitops.sync` (ADR 0302) also needs a GitOps provider: the train asked
for its `cd` connector as a requirement, this effect finds its connector when it is planned, long after the
project was set up.
"""

from __future__ import annotations

from typing import Any


def item_repository(f: Any) -> list[Any]:
    from tranibor_api.services.readiness import (
        has_repository,
        readiness_item,
        settings_fix,
        workflow_without_repository,
    )

    reasons = dict(f.requirements).get("scm")
    if reasons is None:
        return []
    fix = settings_fix(f.slug, "general")
    repo = f.config.delivery_section.repo
    if not has_repository(f):
        # Asked by a workflow, not by the project: one without a repository changes its workflow.
        return [
            readiness_item(
                "repository",
                "general",
                "Repository set",
                "todo",
                f"the project names no repository URL ({reasons[0] if reasons else 'a workflow needs one'}): "
                "set one, or make default a workflow that does not deliver code, such as `default-request`.",
                workflow_without_repository(f),
            )
        ]
    assert repo is not None
    items = [readiness_item("repository", "general", "Repository set", "done", f"`{repo.url}`.", fix)]
    measured = bool(repo.test_command) or bool(f.config.dod.facts)
    items.append(
        readiness_item(
            "repository-checks",
            "general",
            "Tests measured by the runner",
            "done",
            "a test command is set.",
            fix,
        )
        if measured
        else readiness_item(
            "repository-checks",
            "general",
            "Tests measured by the runner",
            "check",
            "no test command: the runner measures no tests, lint or types, only what the agent says.",
            fix,
        )
    )
    return items


def item_gitops_provider(f: Any) -> list[Any]:
    from tranibor_api.schemas.readiness import ReadinessFix
    from tranibor_api.services.readiness import readiness_item

    from .gitops_sync import EFFECT, PROFILE

    deploying = sorted({workflow for effect, workflow in f.workflow_effects if effect == EFFECT})
    if not deploying:
        return []
    providers = [name for profile, name in f.profile_connectors if profile == PROFILE]
    title = "Argo CD connected"
    if providers:
        fix = ReadinessFix(href=f"/connectors/installed/{providers[0]}", by="org_admin")
        detail = f"deploys through {', '.join(f'`{name}`' for name in providers)}."
        return [readiness_item("gitops-provider", "connections", title, "done", detail, fix)]
    detail = (
        f"{', '.join(f'`{name}`' for name in deploying)} deploys with Argo CD and this project reaches no "
        "such connector: an organisation administrator installs the plugin `gitops-argocd` and makes its "
        "connector available here."
    )
    fix = ReadinessFix(href="/library/plugins/gitops-argocd", by="org_admin")
    return [readiness_item("gitops-provider", "connections", title, "todo", detail, fix)]
