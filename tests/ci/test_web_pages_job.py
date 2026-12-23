# SPDX-License-Identifier: Apache-2.0
"""The CI job where a hostile page is played in three real browsers (S95-15, ADR 0301).

What holds a page a model wrote is what the browsers do, so the proof is per engine and is only worth the
engines it runs on: these checks keep the job on the three, behind the gate, with no step that can be skipped.
"""

from __future__ import annotations

import pathlib
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[2]
WEB = ROOT / "apps" / "web"
ENGINES = ("chromium", "firefox", "webkit")


def _jobs() -> dict[str, Any]:
    return dict(yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))["jobs"])


def test_the_job_plays_the_hostile_page_in_the_three_engines() -> None:
    steps = _jobs()["web-pages"]["steps"]
    runs = [str(step.get("run", "")) for step in steps]
    assert "pnpm e2e:pages" in runs
    assert f"pnpm exec playwright install --with-deps {' '.join(ENGINES)}" in runs
    assert not any("if" in step or "continue-on-error" in step for step in steps if step.get("run"))
    # Nothing narrows the engines: the variable that does is for a developer's machine.
    assert "PAGES_ENGINES" not in str(_jobs()["web-pages"])
    config = (WEB / "playwright.pages.config.ts").read_text(encoding="utf-8")
    assert f'process.env.PAGES_ENGINES ?? "{",".join(ENGINES)}"' in config
    assert all(f'name: "{engine}"' in config for engine in ENGINES)
    assert "tools/e2e_pages_api.py" in config
    assert (WEB / "e2e-pages" / "hostile-page.spec.ts").is_file()
    assert (WEB / "e2e-pages" / "kit-page.spec.ts").is_file(), "the page kit in the three engines (S97-03)"
    report = WEB / "e2e-pages" / "report-page.spec.ts"
    assert report.is_file(), "a report's page in the three engines (S97-06)"
    assert (WEB / "e2e-pages" / "records-page.spec.ts").is_file(), (
        "the records relay in the three engines (S97-09d)"
    )


def test_the_gate_waits_for_the_job_and_the_filter_covers_the_walls() -> None:
    jobs = _jobs()
    assert "web-pages" in jobs["ci-ok"]["needs"]
    assert "web-pages" in jobs["changes"]["outputs"]
    assert "needs.changes.outputs.full == 'true'" in jobs["web-pages"]["if"]
    filters = yaml.safe_load(jobs["changes"]["steps"][1]["with"]["filters"])["web-pages"]
    for path in filters:
        assert (ROOT / path.removesuffix("/**")).exists(), path
    walls = {
        "apps/api/src/tranibor_api/content/**",
        "apps/api/src/tranibor_api/deps.py",
        "apps/api/src/tranibor_api/origin_guard.py",
        # Who may run a page: what it was written from, as recorded, and the organisation's choice.
        "apps/api/src/tranibor_api/services/artifact_pages.py",
        "apps/api/src/tranibor_api/services/artifact_provenance.py",
        "packages/core/src/tranibor_core/artifact_pages.py",
        "apps/web/src/components/page-frame.tsx",
        "apps/web/src/components/ticket-page.tsx",
        "apps/web/src/lib/kept-focus.ts",
        # The one door in the wall (S97-09d, ADR 0314 §4): the relay, the page's library, the routes.
        "apps/web/src/lib/records-relay.ts",
        "apps/web/src/lib/artifact-records.ts",
        "apps/web/scripts/page-libs/**",
        "apps/api/src/tranibor_api/services/artifact_records.py",
        "apps/api/src/tranibor_api/routers/artifact_records.py",
        "packages/core/src/tranibor_core/artifact_records.py",
        "apps/web/src/proxy.ts",
        "apps/web/e2e-pages/**",
        "apps/web/pnpm-lock.yaml",
        # A report's page: its renderer, and what computes its figures (S97-06).
        "apps/web/page-report/**",
        "packages/core/src/tranibor_core/report/**",
        # Where a page sits in the console and what holds the keyboard around it: a change there broke
        # hostile-page.spec.ts on main while no pull request played it (#3654, #3663, #3686).
        "apps/web/src/components/side-panel.tsx",
        "apps/web/src/components/ask/**",
        "apps/web/src/components/person-artifacts/**",
        "apps/web/src/components/assistants/conversation-view.tsx",
        "apps/web/src/app/ask/**",
        "apps/web/src/app/artifacts/**",
        "apps/web/src/app/console-shell.tsx",
    }
    assert walls <= set(filters)
