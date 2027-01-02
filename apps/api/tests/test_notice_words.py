# lang: fr-ok-file — the French a notice is expected to say (ADR 0376).
"""A notice leaves in its organisation's language, and is stored in English."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select

from .kits.personal_notices import Recorder, _channels, _deliver, _queue, _rows, _scene


@pytest.fixture(autouse=True)
def _reset() -> Any:
    from tranibor_api.services import personal_notices

    yield
    personal_notices.set_channels(None)


def test_every_kind_has_its_french_title() -> None:
    from tranibor_api.services import notice_words, personal_notices, web_push

    assert set(notice_words.TITLES_FR) == {*personal_notices.TITLES, "test"}
    assert set(notice_words.PUSH_TITLES_FR) == set(web_push.TITLES)


def test_every_ask_and_fact_of_a_step_has_its_french() -> None:
    from tranibor_api.services import notice_steps, notice_words

    assert set(notice_words.ASKS_FR) == set(notice_steps.ASKS)
    assert set(notice_words.FACTS_FR) == set(notice_steps.FACTS)


def test_the_fixed_lines_are_the_ones_the_notices_say() -> None:
    from tranibor_api.services import notice_words, personal_notices, web_push

    said = [
        personal_notices.ARTIFACT_SHARED_LINE,
        *personal_notices.AUTOMATION_LINES.values(),
        *personal_notices.PROMOTION_LINES.values(),
        personal_notices.payload_of_test("u")["line"],
        web_push.payload_test()["line"],
    ]
    assert not [line for line in said if line not in notice_words.LINES_FR]


def test_lines_with_values_are_said_with_them() -> None:
    from tranibor_api.services import personal_notices
    from tranibor_api.services.notice_words import translated

    for payload, french in [
        (personal_notices.several_of(4, "u"), "4 choses vous attendent."),  # lang: fr-ok
        (
            personal_notices.stale_run_of(url="u", tracker_key="K-1", hours=24, marked=False),
            "K-1 : rien n'avait avancé depuis 24 heures.",  # lang: fr-ok
        ),
        (
            personal_notices.version_ready_of(
                artifact_id="a", url="u", name="report", version=3, published=2
            ),
            "La version 3 de report est prête ; ses lecteurs lisent encore la version 2.",  # lang: fr-ok
        ),
        (
            personal_notices.account_ending_of(
                url="u", connector="social", account_id="a", ends=datetime(2027, 2, 26, tzinfo=UTC)
            ),
            "social : reconnectez-le avant le 2027-02-26 pour continuer à vous en servir.",  # lang: fr-ok
        ),
    ]:
        assert translated(payload, "fr")["line"] == french
        assert translated(payload, "en") == translated(payload, None) == payload
    marked = personal_notices.stale_run_of(url="u", tracker_key="K-1", hours=24, marked=True)
    assert translated(marked, "fr")["line"] == "Détails masqués : ouvrez la console"  # lang: fr-ok


def test_the_notices_of_a_model_request_are_said_in_french() -> None:
    from tranibor_api.services import personal_notices
    from tranibor_api.services.notice_words import translated

    asked = personal_notices.model_requested_of(url="u", project_slug="billing", request_id="r")
    decided = [
        personal_notices.model_request_decided_of(
            url="u", project_slug="billing", model_name="acme/large", approved=approved
        )
        for approved in (True, False)
    ]
    answered = "Votre demande de modèle a reçu une réponse"  # lang: fr-ok
    assert [(said["title"], said["line"]) for said in (translated(p, "fr") for p in [asked, *decided])] == [
        (
            "Un modèle a été demandé",  # lang: fr-ok
            "billing : une demande de modèle attend votre décision.",  # lang: fr-ok
        ),
        (answered, "billing · acme/large : approuvée."),  # lang: fr-ok
        (answered, "billing · acme/large : refusée."),  # lang: fr-ok
    ]
    assert all(translated(p, "en") == p for p in [asked, *decided])


@pytest.mark.parametrize(
    ("published", "check_failed", "title", "line"),
    [
        (
            2,
            True,
            "Une nouvelle version est prête à publier",  # lang: fr-ok
            "La version 3 de report est prête ; ses lecteurs lisent encore la version 2. "  # lang: fr-ok
            "Son contrôle a trouvé des problèmes : ouvrez-la avant de vous en servir.",  # lang: fr-ok
        ),
        (None, False, "Une nouvelle version est prête", "La version 3 de report est prête."),  # lang: fr-ok
        (
            None,
            True,
            "Une nouvelle version est prête",  # lang: fr-ok
            "La version 3 de report est prête. "  # lang: fr-ok
            "Son contrôle a trouvé des problèmes : ouvrez-la avant de vous en servir.",  # lang: fr-ok
        ),
    ],
)
def test_a_scheduled_version_says_its_readers_and_its_check(
    published: int | None, check_failed: bool, title: str, line: str
) -> None:
    from tranibor_api.services import personal_notices
    from tranibor_api.services.notice_words import translated

    payload = personal_notices.version_ready_of(
        artifact_id="a",
        url="u",
        name="report",
        version=3,
        published=published,
        scheduled=True,
        check_failed=check_failed,
    )
    said = translated(payload, "fr")
    assert (said["title"], said["line"]) == (title, line)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "title"),
    [("fr", "Une étape vous attend"), (None, "A step is waiting for you")],  # lang: fr-ok
)
async def test_a_notice_leaves_in_the_organisation_s_language(
    app: Any, org: str, language: str | None, title: str
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    org_id, user_id = await _scene(app, org)
    async with session_scope(orgs="*") as session:
        organisation = (await session.execute(select(Organization))).scalars().first()
        assert organisation is not None
        organisation.settings = {**organisation.settings, "language": language}
    await _queue(org_id, user_id)
    slack = Recorder("sent")
    _channels(slack=slack)
    await _deliver()
    assert [message["title"] for message in slack.sent] == [title]
    assert (await _rows())[0].payload["title"] == "A step is waiting for you"
