"""The CI job that walks scenario 1 end to end (S89-47).

`tests/relay/test_scenario_one.py` skips where its two gates are not set: only this job sets them, and a skip
there is a failure. These checks keep the job from quietly losing what makes it a proof: the phone's browser
and the whole scenario both run, the relay's image and Chromium are installed, the bundle's images are named
by digest the way `personal-install` does, the gate waits for it, and it runs when anything the scenario
walks through changes.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
CI = ROOT / ".github" / "workflows" / "ci.yml"


def _workflow() -> dict[str, Any]:
    return dict(yaml.safe_load(CI.read_text(encoding="utf-8")))


def _job() -> dict[str, Any]:
    return dict(_workflow()["jobs"]["scenario-one"])


def _steps() -> list[dict[str, Any]]:
    return [dict(step) for step in _job()["steps"]]


def _step(needle: str) -> dict[str, Any]:
    (found,) = [s for s in _steps() if needle in str(s.get("name", ""))]
    return found


def test_the_phones_browser_and_the_whole_scenario_each_run_and_neither_may_skip() -> None:
    browser = _step("phone's browser")
    assert browser["env"]["TRANIBOR_SCENARIO_ONE_BROWSER"] == "1"
    assert "uv run pytest tests/relay/test_scenario_one.py -k passkey" in browser["run"]
    assert "! grep -qi skipped pytest-browser.out" in browser["run"]
    whole = _step("scenario 1")
    assert whole["env"]["TRANIBOR_SCENARIO_ONE"] == "1"
    assert whole["env"]["TRANIBOR_SCENARIO_ONE_BROWSER"] == "1"
    assert "uv run pytest tests/relay/test_scenario_one.py" in whole["run"]
    assert "! grep -qi skipped pytest-scenario.out" in whole["run"]
    assert 'test "${PIPESTATUS[0]}" -eq 0' in whole["run"]


def test_the_job_installs_what_the_phone_and_the_bundle_need() -> None:
    text = "\n".join(str(s.get("run", "")) + str(s.get("uses", "")) for s in _steps())
    assert "docker build -f docker/relay.Dockerfile" in text
    assert "playwright install --with-deps chromium" in text
    assert "pnpm install --frozen-lockfile" in text
    assert "uv sync --frozen --all-packages" in text
    assert _job()["env"]["TRANIBOR_RELAY_E2E_IMAGE"] == "tranibor-relay:e2e"


def test_the_whole_scenario_waits_for_its_own_switch_and_names_the_images_by_digest() -> None:
    # Its own switch: its agent writes the canary to a path of this machine, which the runner image its runs
    # start in cannot reach (#3011), so it stays red when `personal-install` reaches `done`.
    gated = [s for s in _steps() if s.get("if") == "vars.SCENARIO_ONE_READY == 'true'"]
    assert not [s for s in _steps() if "PERSONAL_INSTALL_READY" in str(s.get("if", ""))]
    runs = " ".join(str(s.get("run", "")) for s in gated)
    assert "containerd-snapshotter" in runs
    assert "personal_install_check.py images" in runs and "personal_install_check.py manifest" in runs
    # The stack serves the runner its CLI fetches: built here, handed to the API image (run 48294789853).
    assert "build.py --manylinux --target outpost" in runs and "--outpost-dir dist/outpost" in runs
    assert _step("scenario 1") in gated
    assert _step("phone's browser") not in gated, "the browser's proof does not wait for the starter"


def test_the_gate_waits_for_it() -> None:
    assert "scenario-one" in _workflow()["jobs"]["ci-ok"]["needs"]


def test_it_runs_when_the_scenario_changes_and_in_every_full_run() -> None:
    condition = _job()["if"]
    assert "needs.changes.outputs.scenario-one == 'true'" in condition
    assert "needs.changes.outputs.full == 'true'" in condition and "refs/heads/main" not in condition
    (filter_step,) = [s for s in _workflow()["jobs"]["changes"]["steps"] if s.get("id") == "filter"]
    paths = yaml.safe_load(filter_step["with"]["filters"])["scenario-one"]
    for path in (
        "tests/relay/**",
        "apps/web/e2e-relay/**",
        "apps/web/src/**",
        "packages/sni-relay/**",
        "deploy/personal/**",
        "apps/api/**",
        "packages/runner/**",
    ):
        assert path in paths, path
    assert _workflow()["jobs"]["changes"]["outputs"]["scenario-one"]


def test_the_phones_specs_and_config_exist_where_the_test_runs_them() -> None:
    web = ROOT / "apps" / "web"
    assert (web / "playwright.relay.config.ts").exists()
    for spec in ("scenario-one.spec.ts", "webauthn-through-relay.spec.ts"):
        assert (web / "e2e-relay" / spec).exists()
