"""S88-02 (ADR 0246 §10): what a distilled principle states is checked against what it cites, and a skill
whose sources disagree says where, in the documents' own words, instead of choosing.

Each test names the mechanism it holds; each is red with that mechanism removed."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

BASE = "/api/v1/orgs/northwind/knowledge"
SHORT = b"# Logging standard\n\n## Log retention\n\nApplication logs are kept 30 days.\n"
LONG = b"# Operations handbook\n\n## Log retention\n\nApplication logs are kept one year.\n"
WITHDRAWN = (
    b"---\ntype: Policy\nstatus: deprecated\n---\n# Old logging rules\n\n## Log retention\n\n"
    b"Application logs are kept 7 days.\n"
)


def source(name: str, markdown: str, title: str | None = None) -> Any:
    from tranibor_api.knowledge.distill import Source

    return Source(name, title or name, f"sha256:{name}", markdown)


def principle(title: str, statement: str, *cited: tuple[str, str]) -> dict[str, Any]:
    return {
        "title": title,
        "statement": statement,
        "rationale": "",
        "sources": [{"document": d, "section": s} for d, s in cited],
    }


# ------------------------------------------------------------------------------------------ figures


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Logs are kept 30 days.", {("30", "day")}),
        ("Les journaux sont conservés 90 jours.", {("90", "day")}),  # lang: fr-ok
        ("kept one year", {("1", "year")}),
        ("un an", {("1", "year")}),  # lang: fr-ok
        ("10 000 utilisateurs, 10,000 users", {("10000", "user")}),  # lang: fr-ok
        ("99,9 % of the time", {("99.9", "percent")}),
        ("1,5 heures", {("1.5", "hour")}),  # lang: fr-ok
        ("10 Go de stockage", {("10", "gigabyte")}),  # lang: fr-ok
        ("from 1 to 5 days", {("5", "day")}),
        ("TLS 1.3 is required since 2026, v2 of the API", set()),
    ],
)
def test_a_figure_is_a_number_with_a_unit(text: str, expected: set[tuple[str, str]]) -> None:
    from tranibor_api.knowledge.grounding import figures

    assert {(f.value, f.unit) for f in figures(text)} == expected


def test_units_of_one_dimension_compare_after_conversion() -> None:
    from tranibor_api.knowledge.grounding import figures

    (year,), (months,), (days,) = figures("1 year"), figures("12 months"), figures("30 days")
    assert year.same(months) and months.same(year)
    assert not days.same(year)
    (month,) = figures("one month")
    assert days.same(month), "a month is 30 or 31 days"


# --------------------------------------------------------------------------------------- the checks


def test_a_principle_stating_a_figure_its_sources_do_not_hold_is_dropped_and_said() -> None:
    from tranibor_api.knowledge.grounding import ground

    corpus = [source("a.md", SHORT.decode())]
    out = ground(
        [
            principle("Retention", "Application logs are kept 45 days.", ("a.md", "Log retention")),
            principle("Retention, monthly", "Logs are kept one month.", ("a.md", "Log retention")),
        ],
        corpus,
    )
    assert [p["statement"] for p in out.principles] == ["Logs are kept one month."]
    assert out.dropped == ["“Retention”: states 45 day, which none of its sources holds"]


def test_a_principle_whose_sources_disagree_is_kept_marked_with_both_excerpts() -> None:
    """What a merge does when it folds two values into one: the platform catches it from the sources."""
    from tranibor_api.knowledge.grounding import ground

    corpus = [source("a.md", SHORT.decode()), source("b.md", LONG.decode())]
    folded = principle(
        "Log retention",
        "Application logs are kept 30 days.",
        ("a.md", "Logging standard > Log retention"),
        ("b.md", "Operations handbook > Log retention"),
    )
    out = ground([folded], corpus)
    assert out.principles[0]["disputed"] is True
    assert out.conflicts == [
        {
            "subject": "Log retention",
            "found_by": "figures",
            "sides": [
                {
                    "document": "a.md",
                    "section": "Logging standard > Log retention",
                    "excerpt": "Application logs are kept 30 days.",
                },
                {
                    "document": "b.md",
                    "section": "Operations handbook > Log retention",
                    "excerpt": "Application logs are kept one year.",
                },
            ],
        }
    ]


def test_two_sources_saying_the_same_in_other_units_do_not_disagree() -> None:
    from tranibor_api.knowledge.grounding import ground

    corpus = [
        source("a.md", "# A\n\nApplication logs are kept 12 months.\n"),
        source("b.md", "# B\n\nApplication logs are kept one year.\n"),
    ]
    out = ground(
        [principle("Log retention", "Application logs are kept 1 year.", ("a.md", "A"), ("b.md", "B"))],
        corpus,
    )
    assert out.conflicts == [] and "disputed" not in out.principles[0]


def test_two_principles_giving_one_subject_different_figures_are_a_conflict() -> None:
    from tranibor_api.knowledge.grounding import ground

    corpus = [source("a.md", SHORT.decode()), source("b.md", LONG.decode())]
    out = ground(
        [
            principle("Log retention", "Application logs are kept 30 days.", ("a.md", "Log retention")),
            principle("Log retention", "Application logs are kept one year.", ("b.md", "Log retention")),
        ],
        corpus,
    )
    assert [c["found_by"] for c in out.conflicts] == ["principles"]
    assert [s["excerpt"] for s in out.conflicts[0]["sides"]] == [
        "Application logs are kept 30 days.",
        "Application logs are kept one year.",
    ]
    assert all(p["disputed"] for p in out.principles)


def test_a_conflict_the_merge_reports_shows_the_documents_words_or_nothing() -> None:
    from tranibor_api.knowledge.grounding import reported

    corpus = [source("a.md", SHORT.decode()), source("b.md", LONG.decode())]
    candidates = [
        principle("Retention", "Keep application logs 30 days.", ("a.md", "Log retention")),
        principle("Retention", "Keep application logs one year.", ("b.md", "Log retention")),
    ]
    raw = [
        {
            "subject": "Log retention",
            "sides": [
                {
                    "document": "a.md",
                    "section": "Log retention",
                    "statement": "Keep application logs 30 days.",
                },
                {
                    "document": "b.md",
                    "section": "Log retention",
                    "statement": "Keep application logs one year.",
                },
            ],
        },
        {
            "subject": "Invented",
            "sides": [
                {"document": "a.md", "section": "", "statement": "Keep application logs 30 days."},
                {"document": "b.md", "section": "", "statement": "A statement no candidate made."},
            ],
        },
    ]
    kept, dropped = reported(raw, corpus, candidates)
    assert [s["excerpt"] for s in kept[0]["sides"]] == [
        "Application logs are kept 30 days.",
        "Application logs are kept one year.",
    ], "the excerpt is the document's sentence, not the candidate's paraphrase"
    assert len(kept) == 1
    assert dropped == ["the conflict on “Invented”: fewer than two sides found in their documents"]


def test_a_citation_by_a_title_two_documents_share_lands_on_neither() -> None:
    from tranibor_api.knowledge.distill import checked

    corpus = [
        source("policy-v1.docx", "# Policy\n\nPasswords have 8 characters.\n", "Security policy"),
        source("policy-v2.docx", "# Policy\n\nPasswords have 14 characters.\n", "Security policy"),
    ]
    answer = {"principles": [principle("Passwords", "Passwords have 8 characters.", ("Security policy", ""))]}
    kept, dropped = checked(answer, corpus)
    assert kept == [] and dropped == ["“Passwords”: cites no document of the base"]
    by_name = {"principles": [principle("Passwords", "Passwords have 8 characters.", ("policy-v1.docx", ""))]}
    assert checked(by_name, corpus)[0][0]["sources"] == [{"document": "policy-v1.docx", "section": ""}]


async def test_the_merge_keeps_the_conflicts_it_reports_from_every_group() -> None:
    from tranibor_api.knowledge.distill import FakeDistiller, _merge_tree
    from tranibor_api.services.model_catalogue import Price

    class Careful(FakeDistiller):
        async def merge(self, candidates: list[dict[str, Any]]) -> dict[str, Any]:
            answer = await super().merge(candidates)
            retention = [c for c in candidates if "logs" in c["statement"]]
            answer["principles"] = [p for p in answer["principles"] if "logs" not in p["statement"]]
            answer["conflicts"] = [
                {
                    "subject": "Log retention",
                    "sides": [{**c["sources"][0], "statement": c["statement"]} for c in retention],
                }
            ]
            return answer

    corpus = [source("a.md", SHORT.decode()), source("b.md", LONG.decode())]
    candidates = [
        principle("Retention", "Application logs are kept 30 days.", ("a.md", "Log retention")),
        principle("Retention", "Application logs are kept one year.", ("b.md", "Log retention")),
        principle("Review", "Review every change.", ("a.md", "")),
    ]
    merged, _, _, dropped, _, conflicts = await _merge_tree(
        Careful(), candidates, corpus, Price(None, None, "none"), 100_000
    )
    assert [p["statement"] for p in merged] == ["Review every change."]
    assert [c["subject"] for c in conflicts] == ["Log retention"] and dropped == []


def test_the_merge_prompt_keeps_disagreeing_candidates_apart_and_its_digest_follows_the_rules() -> None:
    from tranibor_api.knowledge import distill

    assert "are NOT merged and NOT reconciled" in distill.REDUCE_INSTRUCTIONS
    before = distill.merge_digest("m", ["p1", "p2"])
    distill.GROUNDING_VERSION = "changed"  # type: ignore[attr-defined]
    try:
        assert distill.merge_digest("m", ["p1", "p2"]) != before
    finally:
        distill.GROUNDING_VERSION = "1"  # type: ignore[attr-defined]


# ----------------------------------------------------------------------------------- the whole run


async def _base(client: AsyncClient, files: dict[str, bytes]) -> str:
    from sqlalchemy import select
    from tranibor_api.db.models import KnowledgeBase
    from tranibor_api.db.session import session_scope
    from tranibor_api.knowledge.conversion import conversions

    await client.post(BASE, json={"slug": "operations", "name": "Operations"})
    for name, data in files.items():
        uploaded = await client.post(f"{BASE}/operations/documents", files={"file": (name, data)})
        assert uploaded.status_code == 202, uploaded.text
    await conversions.drain()
    async with session_scope() as session:
        return (await session.execute(select(KnowledgeBase.id))).scalar_one()


async def _skill(client: AsyncClient) -> dict[str, str]:
    version = await client.get("/api/v1/orgs/northwind/skills/operations-principles/versions/1")
    return dict(version.json()["files"])


async def test_a_base_of_one_part_whose_documents_disagree_publishes_where_they_disagree(
    client: AsyncClient, admin: str
) -> None:
    """The acceptance of S88-02: one part is never merged, so the check cannot live in the merge."""
    from tranibor_api.knowledge.distill import distill

    base_id = await _base(client, {"short.md": SHORT, "long.md": LONG, "withdrawn.md": WITHDRAWN})
    outcome = await distill("northwind", base_id, "admin@northwind.dev")
    assert outcome["status"] == "pending_review", outcome
    assert outcome["conflicts"] == 1
    skill = await _skill(client)
    text = skill["SKILL.md"]
    assert "## Where the sources disagree" in text
    assert "`short.md` § Logging standard > Log retention: “Application logs are kept 30 days.”" in text
    assert "`long.md` § Operations handbook > Log retention: “Application logs are kept one year.”" in text
    assert text.count("Disputed: its sources disagree") == 2
    # A deprecated document is not distilled, and no header reaches the model as text.
    assert "7 days" not in text and "withdrawn.md" not in skill["references/sources.md"]
    assert "**---**" not in text and "status: deprecated" not in text


async def test_a_principle_folding_two_values_is_published_disputed(client: AsyncClient, admin: str) -> None:
    from tranibor_api.knowledge.distill import distill

    class Folding:
        model = "test/folding"

        async def principles(self, instructions: str, corpus: list[Any]) -> dict[str, Any]:
            return {
                "description": "Operations.",
                "principles": [
                    principle(
                        "Log retention",
                        "Application logs are kept 30 days.",
                        ("short.md", "Log retention"),
                        ("long.md", "Log retention"),
                    ),
                    principle("Archive", "Archives are kept 45 days.", ("short.md", "")),
                ],
            }

        async def merge(self, candidates: list[dict[str, Any]]) -> dict[str, Any]:
            raise AssertionError("one part is not merged")

    base_id = await _base(client, {"short.md": SHORT, "long.md": LONG})
    outcome = await distill("northwind", base_id, "admin@northwind.dev", distiller=Folding())
    assert (outcome["principles"], outcome["conflicts"]) == (1, 1)
    assert outcome["dropped"] == ["“Archive”: states 45 day, which none of its sources holds"]
    text = (await _skill(client))["SKILL.md"]
    assert "Disputed: its sources disagree" in text and "Application logs are kept one year." in text
    assert "45 days" not in text
