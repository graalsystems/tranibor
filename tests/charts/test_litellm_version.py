"""S40-16g: the LiteLLM the product ships is out of its known critical advisories, in both installs.

GHSA-7hp6-4w63-5g45 (fixed in 1.100.4), then GHSA-pr9m-xfj5-j534 (1.108.21) and GHSA-6g5v-v6mm-qqfv
(1.108.33); GHSA-w3rf-r5cc-8jcg (high) is fixed in 1.108.33 too. The
local install (`compose.yaml`) and the chart pin their own tag: both are read, and they must agree,
so that what the local install proves is what the chart deploys.
"""

from __future__ import annotations

import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "compose.yaml"
# The live tracing stack says it runs the chart's image: what it proves must be what the chart ships.
LIVE_OTEL_COMPOSE = ROOT / "tests" / "live" / "otel" / "compose.yaml"
CHART_VALUES = ROOT / "charts" / "tranibor" / "charts" / "litellm" / "values.yaml"
REPOSITORY = "ghcr.io/berriai/litellm-database"
# The first release of the 1.108 LTS line out of all of them.
FIRST_FIXED = (1, 108, 33)
# The first release checked to ship filelock >= 4.2.1 (S40-16j): 1.108.12, the LTS line, ships 4.2.4.
# Up to 1.106.x LiteLLM requires `filelock<4.0`, so 3.32.7 (CVE-2026-112940, High, and its two
# siblings) stays in the image whatever the scan says.
FILELOCK_FIXED = (1, 108, 12)


def _version(tag: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag)
    assert match, f"LiteLLM tag {tag!r} is not a release tag vX.Y.Z"
    return tuple(int(part) for part in match.groups())


def _compose_tag(compose: pathlib.Path = COMPOSE) -> str:
    image = yaml.safe_load(compose.read_text())["services"]["litellm"]["image"]
    # `name:tag@sha256:<digest>` (S80-04): the tag is what the chart and the compose files agree on.
    repository, _, tag = image.split("@", 1)[0].partition(":")
    assert repository == REPOSITORY, image
    return str(tag)


def _chart_tag() -> str:
    image = yaml.safe_load(CHART_VALUES.read_text())["image"]
    assert image["repository"] == REPOSITORY, image
    return str(image["tag"])


def test_the_local_install_runs_a_litellm_out_of_the_critical_advisory() -> None:
    assert _version(_compose_tag()) >= FIRST_FIXED, "GHSA-6g5v-v6mm-qqfv: LiteLLM >= 1.108.33"


def test_the_chart_runs_a_litellm_out_of_the_critical_advisory() -> None:
    assert _version(_chart_tag()) >= FIRST_FIXED, "GHSA-6g5v-v6mm-qqfv: LiteLLM >= 1.108.33"


def test_the_chart_runs_a_litellm_whose_filelock_is_out_of_cve_2026_112940() -> None:
    assert _version(_chart_tag()) >= FILELOCK_FIXED, "CVE-2026-112940: filelock >= 4.2.1, LiteLLM >= 1.108.12"


def test_the_local_install_and_the_chart_run_the_same_litellm() -> None:
    assert _compose_tag() == _chart_tag()


def test_the_live_tracing_stack_runs_the_charts_litellm() -> None:
    assert _compose_tag(LIVE_OTEL_COMPOSE) == _chart_tag()
