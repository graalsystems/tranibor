"""ADR 0226 (R9b): the values of `app.kubernetes.io/name` and `part-of` on the platform's own pods.

For the window (0.30.x to 0.33.x) the former values (`choregos-api`, `part-of: choregos`) were the default and
`global.labelValues: tranibor` moved a deployment. Since 0.34.0 `tranibor` is the only value: what must hold

- the platform's pods are `tranibor-*` and `part-of: tranibor`, the runners' `tranibor-runner` included;
- a values file that kept `global.labelValues: tranibor` (as the upgrade notes said) renders the same objects;
- any other value, `former` first, is refused with what to do, rather than ignored;
- every selector still selects its own pods, and objects named after the release (PostgreSQL's StatefulSet)
  keep the selector the former chart gave them: it is immutable.
"""

from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
from typing import Any

import pytest
import yaml

from .conftest import NAME_LABEL

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
PART_OF = "app.kubernetes.io/part-of"
SITE = ("global.bootstrap.org=acme", "global.bootstrap.admins=root@acme.example")
#: The renders that reach every pod of the chart between them.
RENDERS = {
    "default": (),
    "all-in-one": ("-f", str(CHART / "values" / "all-in-one.yaml"), *(a for s in SITE for a in ("--set", s))),
    "everything": (
        "-f",
        str(CHART / "values" / "local.yaml"),
        *(
            a
            for s in (
                "demoFakes.enabled=true",
                "demoFakes.tokenSecret.name=demo",
                "demoFakes.tokenSecret.key=token",
                "global.images.buildRegistry=registry.internal/builds",
                "global.outposts.enabled=true",
                "global.outposts.door.dedicated=true",
                "global.outposts.door.url=https://door.example.com",
                "global.tracing.tempoUrl=http://tempo:3200",
                "backup.enabled=true",
                "backup.target.s3.url=s3://backups/x",
            )
            for a in ("--set", s)
        ),
    ),
}

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*arguments: str) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "platform", str(CHART), *arguments]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=120)


def _comparable(text: str) -> list[dict[str, Any]]:
    """The documents, without what is drawn at random on every render (secrets and their checksums)."""
    docs = [d for d in yaml.safe_load_all(text) if d]
    for doc in docs:
        if doc["kind"] == "Secret":
            doc.pop("stringData", None)
            doc.pop("data", None)
    return json.loads(re.sub(r'"checksum/[^"]+": "[0-9a-f]+"', '"checksum": ""', json.dumps(docs)))


def _docs(render: str, values: str) -> list[dict[str, Any]]:
    done = _render(*RENDERS[render], "--set", f"global.labelValues={values}")
    assert done.returncode == 0, done.stderr[-600:]
    return _comparable(done.stdout)


def _pod_labels(doc: dict[str, Any]) -> dict[str, str] | None:
    spec = doc.get("spec") or {}
    if doc["kind"] == "CronJob":
        spec = spec["jobTemplate"]["spec"]
    if doc["kind"] == "SandboxTemplate":
        return dict(spec["podTemplate"]["metadata"]["labels"])
    template = spec.get("template") if isinstance(spec, dict) else None
    if doc["kind"] in {"Deployment", "StatefulSet", "Job", "CronJob", "Rollout"} and template:
        return dict((template.get("metadata") or {}).get("labels") or {})
    return None


def _selector(doc: dict[str, Any]) -> dict[str, Any] | None:
    spec = doc.get("spec") or {}
    if doc["kind"] == "Service":
        return spec.get("selector")
    if doc["kind"] in {"Deployment", "StatefulSet", "Rollout", "PodDisruptionBudget"}:
        return (spec.get("selector") or {}).get("matchLabels")
    return None


@pytest.mark.parametrize("render", sorted(RENDERS))
def test_the_platform_s_pods_carry_the_new_values_alone(render: str) -> None:
    done = _render(*RENDERS[render])
    assert done.returncode == 0, done.stderr[-600:]
    default = _comparable(done.stdout)
    assert default == _docs(render, "tranibor"), "the value the upgrade notes asked for renders the same"
    labels = [found for d in default if (found := _pod_labels(d))]
    names = {found.get(NAME_LABEL) for found in labels}
    assert "tranibor-api" in names or render == "everything"
    assert "choregos" not in {found.get(PART_OF) for found in labels}
    assert not {n for n in names if n and n.removeprefix("choregos-") in PLATFORM_PODS}, names


#: The pods the chart names after the platform (`tranibor.podName`), the runners' too; the others are named
#: after the release or the dependency they run, and keep their values.
PLATFORM_PODS = {
    "api",
    "orchestrator",
    "web",
    "egress",
    "buildkitd",
    "outposts-door",
    "demo-fakes",
    "trace-drift",
    "model-catalogue-refresh",
    "backup",
    "restore",
    "runner",
}


@pytest.mark.parametrize("render", sorted(RENDERS))
def test_every_selector_still_selects_its_own_pods(render: str) -> None:
    docs = _docs(render, "tranibor")
    pods = {f"{d['kind']}/{d['metadata']['name']}": labels for d in docs if (labels := _pod_labels(d))}
    for doc in docs:
        selector = _selector(doc)
        if not selector or doc["kind"] == "PodDisruptionBudget":
            continue
        selected = [name for name, labels in pods.items() if selector.items() <= labels.items()]
        assert selected, f"{doc['kind']}/{doc['metadata']['name']} selects no pod"
        if doc["kind"] in {"Deployment", "StatefulSet", "Rollout"}:
            assert selected == [f"{doc['kind']}/{doc['metadata']['name']}"], selected


def test_the_runners_take_the_new_value_and_what_holds_data_keeps_its_own() -> None:
    """The runners' labels are the code's (`k8s_job.RUNNER_POD_LABELS`, the template's); objects named
    after the release (PostgreSQL's StatefulSet) keep the selector the former chart gave them."""
    docs = {f"{d['kind']}/{d['metadata']['name']}": d for d in _docs("all-in-one", "tranibor")}
    postgresql = docs["StatefulSet/platform-postgresql"]
    assert postgresql["spec"]["selector"]["matchLabels"][NAME_LABEL] == "choregos-postgresql"
    sandbox = {f"{d['kind']}/{d['metadata']['name']}": d for d in _docs("default", "tranibor")}
    template = sandbox["SandboxTemplate/tranibor-runner"]["spec"]["podTemplate"]["metadata"]["labels"]
    assert template[NAME_LABEL] == "tranibor-runner"


@pytest.mark.parametrize("value", ["former", "both"])
def test_any_other_value_is_refused_with_what_to_do(value: str) -> None:
    done = _render("--set", f"global.labelValues={value}")
    assert done.returncode != 0
    assert f"global.labelValues={value}: the switch was removed in 0.34.0" in done.stderr
    assert "remove global.labelValues" in done.stderr
