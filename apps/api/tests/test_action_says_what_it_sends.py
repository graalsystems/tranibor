# SPDX-License-Identifier: Apache-2.0
"""Whoever approves an action reads what it sends (S100-14): the values, not the workflow's template."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

from httpx import AsyncClient
from tranibor_adapters.fakes.oauth_provider import FakeOAuthProvider
from tranibor_api.db.models import ActionEffect
from tranibor_api.effects import render
from tranibor_api.services.action_sends import sent_by

from .kits.connected_accounts import _declare, provider  # noqa: F401 - a fixture imported for its use here
from .kits.user_exchange import source  # noqa: F401


def _call(connector: str, operation: str, **arguments: Any) -> dict[str, Any]:
    call = {"connector": connector, "operation": operation, "arguments": arguments}
    return {"effect": "connector.call", "with": call}


PARAMS = {"text": "Agents that stop.\nHere is how.", "tags": "ai, devops"}
EFFECTS = [
    _call("articles", "publish", body="{{ params.text }}", tags=["{{ params.tags.split(',')[1] | trim }}"]),
    _call(
        "social",
        "post",
        text="{{ params.text }} {{ effects[0].article.url }}",
        author="{{ effects[0].authors[0].id }}",
        count=3,
    ),
]
RETURNED = {"article": {"url": "https://dev.to/a1"}, "authors": [{"id": "lea"}]}


def _arguments(effects: list[dict[str, Any]], journal: list[ActionEffect] | None = None) -> list[Any]:
    return [sent["arguments"] for sent in sent_by(effects, PARAMS, journal or [])]


def test_a_known_value_is_shown_and_one_to_come_names_the_step_it_comes_from() -> None:
    first, second = _arguments(EFFECTS)
    assert first == {"body": PARAMS["text"], "tags": ["devops"]}
    assert second["text"] == PARAMS["text"] + " ‹articles/publish: article.url›"
    assert second["author"] == "‹articles/publish: authors[0].id›"
    assert second["count"] == 3


def test_once_the_effect_before_it_ran_it_is_what_the_run_renders() -> None:
    for status in ("done", "compensated", "compensation_failed"):
        row = ActionEffect(position=0, status=status, result=RETURNED)
        _, second = sent_by(EFFECTS, PARAMS, [row])
        assert second == render(EFFECTS[1]["with"], {"params": PARAMS, "effects": [RETURNED]})
    _, second = _arguments(EFFECTS, [ActionEffect(position=0, status="in_doubt", result={"in_doubt": []})])
    assert "‹articles/publish: article.url›" in second["text"], "nobody knows what a write in doubt returned"


def test_a_text_that_computes_with_a_value_to_come_keeps_its_template_and_hides_no_other() -> None:
    templates = [
        "{% if effects[0].ok %}yes{% else %}no{% endif %}",
        "{% for a in effects[0].authors %}{{ a }}{% endfor %}",
        "{{ effects[0].authors | length }}",
        "{{ effects[0].kind == 'page' }}",
        "{{ effects[0].name.split(',')[0] }}",
        "{{ params.missing }}",
        "{{ effects[1].itself }}",
    ]
    for template in templates:
        effects = [EFFECTS[0], _call("social", "post", computed=template, text="{{ params.text }}")]
        assert _arguments(effects)[1] == {"computed": template, "text": PARAMS["text"]}, template


async def test_the_action_carries_it_and_a_list_does_not(
    client: AsyncClient,
    project: dict[str, Any],
    provider: FakeOAuthProvider,
    source: Any,
) -> None:
    await _declare(client)
    base = f"/api/v1/projects/{project['id']}/actions"
    effects = [_call("fournisseur", "suivi_commande", numero="{{ params.text }}")]
    proposed = await client.post(
        base, json={"kind": "post", "title": "Post", "params": PARAMS, "effects": effects}
    )
    assert proposed.status_code == 201, proposed.text

    one = (await client.get(f"{base}/{proposed.json()['id']}")).json()

    assert one["effects"][0]["with"]["arguments"] == {"numero": "{{ params.text }}"}
    assert [s["arguments"] for s in one["sends"]] == [{"numero": PARAMS["text"]}]
    assert [a["sends"] for a in (await client.get(base)).json()["items"]] == [[]]
