"""#2388: the by-id memory tools follow the memory the chart deploys.

`memory_history`, `update_memory` and `delete_memory` are safe for agents only against an Ecphoria that
confines every by-id operation to one tenant (0.2.7 and later). The chart now turns them on for its
embedded memory, leaves them off for an external one, lets `global.memory.scopedById` decide, keeps an
operator's `global.extraEnv` value (under the variable's name or its former one, ADR 0226) as it is, and
refuses an embedded Ecphoria older than 0.2.7 left on the automatic choice.
"""

from __future__ import annotations

import pathlib
import shutil
import subprocess

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
NAME = "TRANIBOR_MEMORY_SCOPED_BY_ID"  # read by `tranibor_adapters/builtins.py`
FORMER = "CHOREGOS_MEMORY_SCOPED_BY_ID"  # adopted as NAME by every process (`tranibor_contracts.env`)
# The pods that build the memory adapter: the API and the orchestrator's workers.
READERS = ("api", "orchestrator-orchestrator", "orchestrator-memory")

needs_helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*sets: str) -> subprocess.CompletedProcess[str]:
    command = [
        "helm",
        "template",
        "t",
        str(CHART),
        "--set",
        "tranibor-orchestrator.runner.skipOperatorCheck=true",
    ]
    for value in sets:
        command += ["--set-string" if value.startswith("str:") else "--set", value.removeprefix("str:")]
    return subprocess.run(command, capture_output=True, text=True, check=False, timeout=180)


def _values(stdout: str) -> dict[str, list[str]]:
    """Deployment name (release prefix removed) -> every `name=value` of the variable, under either name."""
    found: dict[str, list[str]] = {}
    for doc in yaml.safe_load_all(stdout):
        if not doc or doc.get("kind") != "Deployment":
            continue
        name = doc["metadata"]["name"].removeprefix("t-").removeprefix("tranibor-")
        for container in doc["spec"]["template"]["spec"]["containers"]:
            for env in container.get("env", []):
                if env["name"] in (NAME, FORMER):
                    found.setdefault(name, []).append(f"{env['name']}={env.get('value', '')}")
    return found


def _rendered(*sets: str) -> dict[str, list[str]]:
    result = _render(*sets)
    assert result.returncode == 0, result.stderr
    return _values(result.stdout)


@needs_helm
def test_the_embedded_memory_gives_the_readers_the_by_id_tools() -> None:
    found = _rendered("global.memory.embedded=true")
    for reader in READERS:
        assert found.get(reader) == [f"{NAME}=1"], (reader, found)


@needs_helm
def test_a_digest_pinned_embedded_tag_is_read_as_its_version() -> None:
    digest = "sha256:" + "2810efd8d104a14a70c12ef9cc54025fc7703c7c9f9cae22507e3edcdc00ea48"
    found = _rendered("global.memory.embedded=true", f"str:ecphoria.image.tag=0.2.9-memory@{digest}")
    assert found.get("api") == [f"{NAME}=1"], found


@needs_helm
def test_an_external_memory_stays_off_unless_the_operator_says_so() -> None:
    assert _rendered() == {}
    found = _rendered("global.memory.scopedById=true")
    for reader in READERS:
        assert found.get(reader) == [f"{NAME}=1"], (reader, found)


@needs_helm
def test_false_turns_them_off_even_for_the_embedded_memory() -> None:
    assert _rendered("global.memory.embedded=true", "global.memory.scopedById=false") == {}


@needs_helm
def test_an_older_embedded_ecphoria_on_the_automatic_choice_is_refused() -> None:
    result = _render("global.memory.embedded=true", "ecphoria.image.tag=0.2.6-memory")
    assert result.returncode != 0
    for wanted in ('ecphoria.image.tag="0.2.6-memory"', "0.2.7", "global.memory.scopedById=false", "#2388"):
        assert wanted in result.stderr
    # Said explicitly, the older memory renders, without the tools.
    assert (
        _rendered(
            "global.memory.embedded=true", "ecphoria.image.tag=0.2.6-memory", "global.memory.scopedById=false"
        )
        == {}
    )


@needs_helm
@pytest.mark.parametrize("given", [NAME, FORMER])
def test_the_operators_extra_env_wins_and_is_not_doubled(given: str) -> None:
    found = _rendered(
        "global.memory.embedded=true", f"global.extraEnv[0].name={given}", "str:global.extraEnv[0].value=0"
    )
    for reader in READERS:
        assert found.get(reader) == [f"{given}=0"], (reader, found)


@needs_helm
def test_a_site_that_set_the_former_name_renders_as_before() -> None:
    """A site that set the former name to "1" in `global.extraEnv` before #2388 renders as before: nothing is
    added and nothing refused, whatever the embedded tag (the operator chose; the automatic choice is
    unused)."""
    found = _rendered(
        "global.memory.embedded=true",
        "ecphoria.image.tag=0.2.6-memory",
        f"global.extraEnv[0].name={FORMER}",
        "str:global.extraEnv[0].value=1",
    )
    for reader in READERS:
        assert found.get(reader) == [f"{FORMER}=1"], (reader, found)


@needs_helm
def test_a_value_that_is_not_a_boolean_is_refused() -> None:
    result = _render("global.memory.embedded=true", "str:global.memory.scopedById=maybe")
    assert result.returncode != 0
    assert "global.memory.scopedById" in result.stderr
