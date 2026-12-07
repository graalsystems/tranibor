"""S89-59: the upgrade notes say a standing task's run is `subscriber:<email>`, what it loses, how back."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOYMENT = ROOT / "docs" / "deployment.md"
HEADING = (
    "## Upgrading past 0.30.1: a standing task's run is `subscriber:<email>`, "
    "and reads a restricted base only under its delegation"
)


def _section() -> str:
    text = DEPLOYMENT.read_text(encoding="utf-8")
    assert HEADING in text, f"docs/deployment.md has no {HEADING!r}"
    return text.split(HEADING, 1)[1].split("\n## ", 1)[0]


def test_the_notes_name_the_new_initiator_what_it_loses_and_the_way_back() -> None:
    section = _section()
    for name in (
        "`subscriber:<email>`",
        "`person:<email>`",
        "`schedule`",
        "`poll`",
        "`trigger`",
        "KnowledgeRefused",
        "documents.task.delegation_id",
        "POST /me/delegations",
        "delegation: read_only",
        "a standing task or rule of",
        "member",
    ):
        assert name in section, f"the 0.30.1 upgrade notes do not name {name}"


def test_the_initiator_the_notes_announce_is_a_kind_the_api_writes() -> None:
    from tranibor_api.services.assistant_tasks import run_initiator
    from tranibor_api.services.initiator import KINDS

    assert "subscriber" in KINDS
    assert run_initiator("schedule", "a@b.c") == "subscriber:a@b.c"
    assert run_initiator("on_demand", "a@b.c") == "person:a@b.c"
