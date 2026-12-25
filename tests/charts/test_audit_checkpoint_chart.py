"""The scheduled signature of the audit chains in the chart (ADR 0363): off by default; on, one CronJob runs
the existing command with a key only its pod mounts, and its alert is rendered.

Each test renders the chart with `helm template`.
"""

from __future__ import annotations

import shutil
from typing import Any

import pytest
import yaml

from .test_audit_export_chart import render

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")

ON = ("global.auditCheckpoint.enabled=true", "global.auditCheckpoint.secretName=audit-key")


def objects(*values: str) -> list[dict[str, Any]]:
    done = render(*values)
    assert done.returncode == 0, done.stderr
    return [o for o in yaml.safe_load_all(done.stdout) if o]


def _named(found: list[dict[str, Any]], kind: str, name: str) -> dict[str, Any] | None:
    return next((o for o in found if o["kind"] == kind and o["metadata"]["name"] == name), None)


def _mounting(found: list[dict[str, Any]], secret: str) -> list[str]:
    return [f"{o['kind']}/{o['metadata']['name']}" for o in found if f"secretName: {secret}" in yaml.dump(o)]


def test_by_default_nothing_signs_and_nothing_alerts() -> None:
    found = objects()
    assert _named(found, "CronJob", "tranibor-audit-checkpoint") is None
    assert "TraniborAuditCheckpointOld" not in yaml.dump_all(found)


def test_enabled_one_cronjob_signs_with_a_key_no_other_pod_mounts() -> None:
    found = objects(*ON, "global.auditCheckpoint.trustedKeys[0]=former-public-key")
    job = _named(found, "CronJob", "tranibor-audit-checkpoint")
    assert job is not None
    assert job["spec"]["schedule"] == "17 3 * * 0"
    # a pod stuck on a missing Secret must not block every later run (`concurrencyPolicy: Forbid`)
    assert job["spec"]["jobTemplate"]["spec"]["activeDeadlineSeconds"] == 3600
    pod = job["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    [container] = pod["containers"]
    assert container["command"] == [
        "tranibor-admin",
        "audit",
        "checkpoint",
        "--key-file",
        "/etc/tranibor/audit-checkpoint/key.pem",
        "--trust",
        "former-public-key",
    ]
    assert any(e["name"] == "TRANIBOR_DATABASE_URL" for e in container["env"])
    assert _mounting(found, "audit-key") == ["CronJob/tranibor-audit-checkpoint"]
    assert "tranibor_audit_checkpoint_timestamp_seconds) > 691200" in yaml.dump_all(found, width=10_000)


def test_enabled_without_a_secret_is_refused_at_render_time() -> None:
    done = render("global.auditCheckpoint.enabled=true")
    assert done.returncode != 0
    assert "global.auditCheckpoint.secretName" in done.stderr


def test_the_embedded_database_admits_the_job() -> None:
    found = objects(*ON, "global.database.embedded=true", "networkPolicies.enabled=true")
    policy = _named(found, "NetworkPolicy", "tranibor-postgresql-ingress")
    assert policy is not None
    assert "tranibor-audit-checkpoint" in yaml.dump(policy)
