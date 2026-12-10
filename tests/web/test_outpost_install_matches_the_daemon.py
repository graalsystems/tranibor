"""OR-1204-19: what the outpost's page tells its operator to install is what the release publishes and
what the daemon and its chart read.

The page builds its commands and files from `apps/web/src/lib/outpost-install.ts`, whose every path,
name and command is in `apps/web/src/lib/outpost-install.json`; `apps/web/tests/outpost-install.test.ts`
holds what it builds to the files of `apps/web/tests/fixtures/outpost-install/`. This test holds the
JSON to the daemon (`tranibor_outpost.settings`, its command line), to `docker/outpost.Dockerfile`, to
the chart and to the publishing identity, renders the chart with the values file, and loads both
policies with the daemon's own loader. Before it, the page told the operator to write the policy at
`/etc/tranibor-outpost/policy.yaml`, a path the daemon never reads.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import typer.main
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
INSTALL = json.loads((ROOT / "apps/web/src/lib/outpost-install.json").read_text(encoding="utf-8"))
FIXTURES = ROOT / "apps/web/tests/fixtures/outpost-install"
DOCKERFILE = (ROOT / "docker/outpost.Dockerfile").read_text(encoding="utf-8")
CHART = ROOT / "charts/tranibor-outpost"
#: The slug the fixtures were built for (`outpost-install.test.ts`).
SLUG = "perso"


def test_the_paths_are_the_daemons_defaults_and_its_images() -> None:
    from tranibor_outpost.settings import DEFAULT_POLICY, DEFAULT_STATE_DIR

    assert INSTALL["policy_file"] == str(DEFAULT_POLICY)
    assert INSTALL["state_dir"] == str(DEFAULT_STATE_DIR)
    assert f"TRANIBOR_OUTPOST_POLICY={INSTALL['policy_file']}" in DOCKERFILE
    assert f"TRANIBOR_OUTPOST_STATE_DIR={INSTALL['state_dir']}" in DOCKERFILE
    audit_dir = str(pathlib.PurePosixPath(INSTALL["audit_file"]).parent)
    assert f"-o 1000 -g 1000 -m 0750 {audit_dir}" in DOCKERFILE, "the image creates no audit directory"
    # `docker run <image> enrol` and `… run` need the daemon as the entrypoint.
    assert 'ENTRYPOINT ["/usr/bin/tini", "--", "tranibor-outpost"]' in DOCKERFILE


def test_the_artefacts_are_the_ones_the_release_publishes() -> None:
    from tranibor_core.publishing import PUBLISHING

    # The console names the image and the chart as the core does: `<registry>/<prefix>-outpost` and
    # `oci://<registry>/charts/<prefix>-outpost`, from its copy of the publishing identity.
    web = json.loads((ROOT / "apps/web/src/lib/publishing.json").read_text(encoding="utf-8"))
    assert f"{web['registry']}/{web['image_prefix']}-outpost" == PUBLISHING.image_name("outpost")
    assert f"{web['image_prefix']}-outpost" == PUBLISHING.chart_name("-outpost")
    code = (ROOT / "apps/web/src/lib/outpost-install.ts").read_text(encoding="utf-8")
    assert 'imageName("outpost")' in code and 'chartReference("-outpost")' in code
    assert "image" not in INSTALL and "chart" not in INSTALL, "the identity is never spelt out in the JSON"
    release = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    assert "{ image: outpost, file: docker/outpost.Dockerfile" in release
    assert f"oci://{PUBLISHING.registry}/charts" in release
    assert (ROOT / INSTALL["guide"]).is_file()


@pytest.mark.parametrize("words", INSTALL["commands"], ids=" ".join)
def test_each_command_shown_is_one_the_daemon_has(words: list[str]) -> None:
    from tranibor_outpost.cli import app

    command: Any = typer.main.get_command(app)
    found = command.commands.get(words[0])
    assert found is not None, f"`tranibor-outpost {words[0]}` is not a command of the daemon"
    options = {option for param in found.params for option in getattr(param, "opts", [])}
    assert set(words[1:]) <= options, f"`tranibor-outpost {' '.join(words)}`: unknown option"


def test_the_policy_file_shown_is_one_the_daemon_loads() -> None:
    from tranibor_outpost.policy import parse

    path = FIXTURES / "policy.yaml"
    policy = parse(path.read_text(encoding="utf-8"), path)
    assert policy.endpoints == {}
    assert str(policy.audit.file) == INSTALL["audit_file"]


@pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")
def test_the_values_shown_render_a_daemon_that_reads_them() -> None:
    from tranibor_outpost.policy import parse

    values = str(FIXTURES / "values.yaml")
    rendered = subprocess.run(
        ["helm", "template", SLUG, str(CHART), "--namespace", INSTALL["namespace"], "-f", values],
        capture_output=True,
        text=True,
        check=False,
    )
    assert rendered.returncode == 0, rendered.stderr[-800:]
    documents = [doc for doc in yaml.safe_load_all(rendered.stdout) if doc]
    (config,) = [d for d in documents if d["kind"] == "ConfigMap"]
    parse(config["data"]["policy.yaml"], pathlib.Path("policy.yaml"))
    (daemon,) = [d for d in documents if d["kind"] == "StatefulSet"]
    pod = daemon["spec"]["template"]
    # `kubectl logs -l app.kubernetes.io/instance=<slug> -c enrol` finds the enrolment container.
    assert pod["metadata"]["labels"]["app.kubernetes.io/instance"] == SLUG
    assert "enrol" in {container["name"] for container in pod["spec"]["initContainers"]}
    # The token's secret the page tells the operator to create is the one the pod mounts.
    secrets = {volume["secret"]["secretName"] for volume in pod["spec"]["volumes"] if "secret" in volume}
    assert f"{SLUG}-enrolment" in secrets


def test_the_docker_bundle_s_paths_are_the_compose_file_s_and_the_unit_s() -> None:
    """OR-1210-outpost-docker (ADR 0280): what the page names is where the shipped files put things."""
    bundle = INSTALL["compose"]
    compose = yaml.safe_load((ROOT / "deploy/outpost/compose.yaml").read_text(encoding="utf-8"))
    for service in compose["services"].values():
        assert service["environment"]["TRANIBOR_OUTPOST_POLICY"] == bundle["policy_file"]
        assert service["environment"]["TRANIBOR_OUTPOST_STATE_DIR"] == bundle["state_dir"]
        assert service["user"] == f"{bundle['uid']}:{bundle['uid']}"
        mounted = {volume["target"] for volume in service["volumes"]}
        assert {bundle["policy_file"], bundle["state_dir"], f"{bundle['directory']}/credentials"} <= mounted
    # The audit log lives on the state volume, the one writable place of the container.
    assert bundle["audit_file"].startswith(bundle["state_dir"] + "/")
    unit = (ROOT / "deploy/outpost" / f"{bundle['unit']}.service").read_text(encoding="utf-8")
    assert f"WorkingDirectory={bundle['directory']}\n" in unit
    assert f"EnvironmentFile=-{bundle['directory']}/enrolment.env\n" in unit
    assert f"--file {bundle['directory']}/compose.yaml" in unit
    # The digest the page tells the operator to verify is signed by the release workflow.
    assert (ROOT / ".github/workflows/release.yml").is_file()


def test_the_docker_bundle_s_policy_shown_is_one_the_daemon_loads() -> None:
    from tranibor_outpost.policy import parse

    path = FIXTURES / "compose-policy.yaml"
    policy = parse(path.read_text(encoding="utf-8"), path)
    assert policy.endpoints == {}
    assert str(policy.audit.file) == INSTALL["compose"]["audit_file"]


def test_the_page_shows_the_shipped_compose_file_and_unit() -> None:
    spec = importlib.util.spec_from_file_location("outpost_bundle", ROOT / "tools/outpost_bundle.py")
    assert spec is not None and spec.loader is not None
    outpost_bundle = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(outpost_bundle)
    assert outpost_bundle.check() == []
    shown = json.loads((ROOT / "apps/web/src/lib/outpost-bundle.json").read_text(encoding="utf-8"))
    for key, relative in outpost_bundle.FILES.items():
        assert outpost_bundle.fill(shown[key]) == (ROOT / relative).read_text(encoding="utf-8")
