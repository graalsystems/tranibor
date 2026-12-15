# SPDX-License-Identifier: Apache-2.0
"""S95-08: the upgrade notes say where a kept artifact lives and whose its backup is, as the chart has it.

A person's kept artifact is state nothing regenerates (ADR 0295 §6), and the chart backs the object store up
only when asked. An operator who upgrades reads one section of `docs/deployment.md`: it names the key layout,
the two switches and their defaults, and what erasure cannot reach (a versioned bucket, an earlier backup).
The defaults it states are read here from the chart's own values, so the page cannot keep saying `false`
once a profile says `true`.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOYMENT = ROOT / "docs" / "deployment.md"
CHART = ROOT / "charts" / "tranibor"
HEADING = "## Upgrading past 0.32.5: kept artifacts live in the object store"

NAMES = (
    "orgs/<org>/people/<user>/artifacts/<head>/<sha256>",
    "backup.enabled: false",
    "backup.objectStore: false",
    "global.objectStore.kind: s3",
    "global.objectStore.secretRef",
    "no versioning and no lifecycle rule",
    "noncurrent versions",
    "backup.keep",
    "never stored",
    "artifacts.content",
    "5e2a8c4d9f17",
    "artifact_heads.installation_id",
    "8d4b2f6e1a35",
    "artifact_heads.source_work_item_id",
    "artifact_heads.owner_left_at",
    "artifact_copies",
    "left_copies",
    "DELETE /api/v1/me/assistants/{org}/{slug}",
    "person_artifacts.orphan_kept",
)


def _section() -> str:
    text = DEPLOYMENT.read_text(encoding="utf-8")
    assert text.count(HEADING) == 1, f"docs/deployment.md has no single {HEADING!r}"
    return text.split(HEADING, 1)[1].split("\n## ", 1)[0]


def _backup(values: str) -> dict[str, Any]:
    document = yaml.safe_load((CHART / values).read_text(encoding="utf-8"))
    return dict(document.get("backup") or {})


def _row(section: str, opening: str) -> list[str]:
    """The cells of the profile's row in the table of the two switches."""
    rows = [line for line in section.splitlines() if line.startswith(f"| {opening}")]
    assert len(rows) == 1, f"one row opening with {opening!r}, found {len(rows)}"
    return [cell.strip() for cell in rows[0].strip("|").split("|")]


def test_the_section_names_where_a_kept_artifact_lives_and_whose_its_backup_is() -> None:
    section = _section()
    missing = [name for name in NAMES if name not in section]
    assert not missing, f"the upgrade section does not name: {missing}"
    assert "is the deployment's to turn on" in section


def test_the_defaults_it_states_are_the_chart_s() -> None:
    section = _section()
    profiles = {
        "The chart's defaults": "values.yaml",
        "[A single node]": "values/single-node.yaml",
        "[All in one]": "values/all-in-one.yaml",
    }
    for opening, values in profiles.items():
        backup = _backup(values)
        cells = _row(section, opening)
        stated = (cells[1].strip("`"), cells[2].strip("`"))
        actual = (str(bool(backup.get("enabled"))).lower(), str(bool(backup.get("objectStore"))).lower())
        assert stated == actual, f"{values}: the page says {stated}, the chart says {actual}"


def test_the_chart_still_configures_no_versioning_on_the_bucket() -> None:
    """What the section tells the operator to do themselves: were the embedded store's chart to do it, the
    page would lie. (The Job that makes the bucket runs `rclone mkdir`, and nothing else.)"""
    read = [path for path in (CHART / "charts" / "objectstore").rglob("*") if path.is_file()]
    assert any(path.name == "objectstore.yaml" for path in read), "the embedded object store's chart moved"
    configured = [
        str(path.relative_to(ROOT))
        for path in read
        if re.search(r"versioning|lifecycle|\bilm\b", path.read_text(encoding="utf-8"), re.IGNORECASE)
    ]
    assert configured == [], f"the chart now configures versioning or a lifecycle: {configured}"
