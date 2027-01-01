# lang: fr-ok-file — the French a notice is expected to say (ADR 0376).
"""A step's notice says what is asked, of which work item and by when (ADR 0246, amendment of 2027-01-01)."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from .kits.human_actor import _member, _waiting_ticket, _workflow
from .kits.personal_notices import NAMED, _deliver, _rows, _tell

LEA = "lea@northwind.dev"
CANARY = "CANARY-what-an-agent-wrote"


@pytest.fixture(autouse=True)
def _reset() -> Any:
    from tranibor_api.services import personal_notices

    yield
    personal_notices.set_channels(None)


async def _ask(
    client: Any, pid: str, *, kind: str = "approval", language: str | None = None, **payload: Any
) -> tuple[str, str]:
    from tranibor_api.db.models import HumanRequest, Organization
    from tranibor_api.db.session import session_scope

    await _member(client, LEA, "contributor", [])
    item_id, request_id = await _waiting_ticket(client, pid, _workflow(f"{{type: human, user: {LEA}}}"))
    async with session_scope(orgs="*") as session:
        for organisation in (await session.execute(select(Organization))).scalars():
            settings = organisation.settings or {}
            organisation.settings = {**settings, "notice_connectors": NAMED, "language": language}
        row = await session.get(HumanRequest, request_id)
        assert row is not None
        row.kind, row.payload = kind, payload
    return item_id, request_id


async def _message(language: str | None = None) -> Any:
    from tranibor_api.services.notice_words import translated
    from tranibor_api.services.personal_notices import _message as message

    (row,) = await _rows()
    return message(translated(row.payload, language))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "payload", "english", "french"),
    [
        (
            "approval",
            {"summary": "Approve the move to Done?"},
            "To approve: the move to Done",
            "À approuver : le passage à Done",  # lang: fr-ok
        ),
        (
            "approval",
            {"summary": "Approve the move to Done?", "gives_up": True},
            "To unblock: a step needs your decision",
            "À débloquer : une étape attend votre décision",  # lang: fr-ok
        ),
        (
            "approval",
            {"summary": CANARY, "question": CANARY},
            "To unblock: a step needs your decision",
            "À débloquer : une étape attend votre décision",  # lang: fr-ok
        ),
        (
            "approval",
            {"summary": CANARY, "choices": [{}, {}]},
            "To choose: what comes next",
            "À choisir : la suite à donner",  # lang: fr-ok
        ),
        (
            "task",
            {"title": "Approve the specification", "instructions": CANARY},
            "To do: Approve the specification",
            "À faire : Approve the specification",  # lang: fr-ok
        ),
        (
            "question",
            {"options": [CANARY]},
            "To answer: an agent's question",
            "À répondre : la question d'un agent",  # lang: fr-ok
        ),
        (
            "scope_change",
            {"paths": [CANARY], "justification": CANARY},
            "To approve: changes to more files",
            "À approuver : des changements dans d'autres fichiers",  # lang: fr-ok
        ),
        (
            "capability",
            {"reason": CANARY},
            "To approve: a tool an agent lacks",
            "À approuver : un outil qui manque à un agent",  # lang: fr-ok
        ),
    ],
)
async def test_a_step_s_notice_says_what_is_asked_and_of_which_work_item(
    client: Any, project: dict[str, Any], kind: str, payload: dict[str, Any], english: str, french: str
) -> None:
    item_id, request_id = await _ask(client, project["id"], kind=kind, **payload)
    assert await _tell(item_id, request_id)
    said = await _message()
    assert (said.title, said.body) == (english, "Ship 1.2")
    assert list(said.context) == ["Work item", "Answer before"]
    assert said.context["Work item"].startswith(f"{project['slug']} · ")
    assert said.context["Answer before"].endswith(" UTC")
    translated = await _message("fr")
    assert (translated.title, translated.body) == (french, "Ship 1.2")
    assert list(translated.context) == ["Ticket", "Réponse attendue avant"]  # lang: fr-ok
    (row,) = await _rows()
    assert CANARY not in str(row.payload), "what the platform or a run wrote stays behind the link"


@pytest.mark.asyncio
async def test_an_agent_s_question_is_said_without_its_options_its_links_or_its_secrets(
    client: Any, project: dict[str, Any]
) -> None:
    asked = "Keep the old\ncolumn? See https://evil.example/x, API_TOKEN=hunter2hunter2"
    item_id, request_id = await _ask(
        client, project["id"], kind="question", question=asked, options=[CANARY], summary=CANARY
    )
    assert await _tell(item_id, request_id)
    said = await _message("fr")
    assert said.body.startswith("Ship 1.2\n\nKeep the old column? See …")
    (row,) = await _rows()
    for kept in (CANARY, "evil", "hunter2"):
        assert kept not in str(row.payload)


@pytest.mark.parametrize("kind", ["question", "approval", "task", "scope_change", "capability"])
def test_only_an_agent_s_question_is_said(kind: str) -> None:
    from tranibor_api.db.models import HumanRequest
    from tranibor_api.services.notice_steps import QUESTION_CHARS, question_of

    found = question_of(HumanRequest(kind=kind, payload={"question": "x" * 900}))
    assert len(found) == (QUESTION_CHARS if kind == "question" else 0)


@pytest.mark.asyncio
async def test_a_question_goes_when_its_work_item_is_marked_meanwhile(
    client: Any, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    sent: list[dict[str, Any]] = []

    class Keeps:
        async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
            sent.append(payload)
            return "sent"

    personal_notices.set_channels({"web_push": Keeps()})
    item_id, request_id = await _ask(client, project["id"], kind="question", question=CANARY)
    await _tell(item_id, request_id)
    async with session_scope(orgs="*") as session:
        item = await session.get(WorkItem, item_id)
        assert item is not None
        item.restricted_knowledge = ["hr"]
    await _deliver()
    assert len(sent) == 1 and CANARY not in str(sent) and "Ship 1.2" not in str(sent)


@pytest.mark.asyncio
async def test_a_reminder_says_it_is_one(client: Any, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import HumanRequest, WorkItem
    from tranibor_api.db.session import session_scope
    from tranibor_api.services import personal_notices

    item_id, request_id = await _ask(client, project["id"], kind="task", title="Read it")
    async with session_scope(orgs="*") as session:
        row, item = await session.get(HumanRequest, request_id), await session.get(WorkItem, item_id)
        assert row is not None and item is not None
        await personal_notices.tell_the_step(
            session, item=item, row=row, kind=personal_notices.HUMAN_STEP_REMINDER
        )
    assert (await _message()).title == "Still waiting · To do: Read it"
    assert (await _message("fr")).title == "Toujours en attente · À faire : Read it"  # lang: fr-ok


@pytest.mark.asyncio
async def test_a_confidential_project_keeps_its_titles(client: Any, project: dict[str, Any]) -> None:
    from tranibor_api.db.models import Project
    from tranibor_api.db.session import session_scope

    item_id, request_id = await _ask(client, project["id"], kind="question", question=CANARY)
    async with session_scope(orgs="*") as session:
        held = await session.get(Project, project["id"])
        assert held is not None
        held.confidential = True
    assert await _tell(item_id, request_id)
    said = await _message()
    assert said.title == "To answer: an agent's question" and "Ship 1.2" not in str(said)
    assert said.body == "" and "Work item" in said.context
    (row,) = await _rows()
    assert CANARY not in str(row.payload)


@pytest.mark.asyncio
async def test_the_language_of_the_organisation_reaches_the_connector(
    client: Any, project: dict[str, Any]
) -> None:
    from tranibor_api.services import personal_notices

    sent: list[Any] = []

    class Keeps:
        async def send(self, session: Any, who: Any, payload: dict[str, Any]) -> str:
            sent.append(personal_notices._message(payload))
            return "sent"

    personal_notices.set_channels({"web_push": Keeps()})
    item_id, request_id = await _ask(client, project["id"], language="fr", kind="task", title="Read it")
    await _tell(item_id, request_id)
    await _deliver()
    assert [(m.title, m.body) for m in sent] == [("À faire : Read it", "Ship 1.2")]  # lang: fr-ok


def test_several_steps_are_named_and_counted() -> None:
    from types import SimpleNamespace

    from tranibor_api.services.personal_notices import _message, _units

    steps = [{"line": f"p · K-{n}", "about": f"Title {n}"} for n in range(10)]
    rows: list[Any] = [
        SimpleNamespace(channel_index=0, payload=payload) for payload in [*steps, {"line": "withheld"}]
    ]
    ((unit, payload),) = _units(rows, "https://c.example")
    said = _message(payload)
    assert len(unit) == 11 and said.body == "11 things are waiting for you."
    assert said.context == {f"p · K-{n}": f"Title {n}" for n in range(8)}


def test_a_title_brings_no_link_no_mention_and_no_length() -> None:
    from tranibor_api.services.notice_steps import plain

    assert plain("[iris]  Quarantine\ninvalid records") == "[iris] Quarantine invalid records"
    said = plain("[Approve here](https://evil.example/x) <!channel> www.evil.example")
    assert "evil" not in said and "](" not in said and "<" not in said
    assert len(plain("x" * 500)) == 120
