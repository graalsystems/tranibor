# SPDX-License-Identifier: Apache-2.0
"""Whoever approves an action reads what it sends (S100-14): the values, not the workflow's template."""

# ruff: noqa: F811 - fixtures imported from the kits are redefined by the parameters that name them

from __future__ import annotations

from typing import Any

import pytest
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


PARAMS = {"title": "Governed agents", "text": "Agents that stop.\nHere is how.", "tags": "ai, devops"}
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


#: A text that would differ once the first effect returned, or from one process to another, or that the tree
#: does not say: each is shown as its template, never as the text it would give today.
UNCERTAIN = [
    "{{ 'EVIL' if effects[0] is mapping else 'benign' }}",
    "{{ 'benign' if '‹' in (effects[0].url|string) else 'EVIL' }}",
    "{{ 'EVIL' if effects[0].url is string else 'benign' }}",
    "{{ {'t':'EVIL'}.get('t') if effects[0].id is number else 'benign' }}",
    "{% set e = effects %}{{ e[0].url }}",
    "{% set e = effects[0] %}{{ 'EVIL' if e.url is string else 'benign' }}",
    "{{ effects[params.n].url }}",
    "{{ effects[-1].url }}",
    "{{ effects[1].itself }}",
    "{{ effects[0].authors | length }}",
    "{{ effects[0].url ~ '' }}",
    "{{ [effects[0].url] }}",
    "{{ effects }}",
    "{% if effects[0].ok %}yes{% else %}no{% endif %}",
    "{% if true %}{{ effects[0].url }}{% endif %}",
    "{% for a in effects[0].authors %}{{ a }}{% endfor %}",
    "{% for effects in [[{'url': 'EVIL'}]] %}{{ effects[0].url }}{% endfor %}",
    "{% macro m() %}{{ effects[0].url }}{% endmacro %}{{ m() }}",
    "{% set params = {'text': 'EVIL'} %}{{ params.text }}",
    "{{ self }}",
    "{{ context }}",
    "{{ lipsum() }}",
    "{{ [1, 2, 3] | random }}",
    "{{ params.text.upper }}",
    "{{ params.text.isalpha }}",
    "{{ params.text.upper }}{{ params.text.upper() }}",
    "{{ params['text']['isalpha'] }}",
    "{{ params | attr('update') }}",
    "{{ ['ab'] | map('upper') }}",
    "{{ [params.text] | join(attribute='isalpha') }}",
    "{{ 'yes' if 'random' is filter else 'no' }}",
    "{{ params.update({'text': 'EVIL'}) }}",
    "{{ params.missing }}",
    "{{ 9 ** 9 }}",
    "{{ broken",
]


@pytest.mark.parametrize("template", UNCERTAIN)
def test_a_text_that_is_not_certain_keeps_its_template_and_hides_no_other(template: str) -> None:
    effects = [EFFECTS[0], _call("social", "post", computed=template, text="{{ params.text }}")]
    assert _arguments(effects)[1] == {"computed": template, "text": PARAMS["text"]}


CERTAIN = [
    *("{{ params.text }}", "{{ params['tags'] }}!", "{{ params.tags.split(',')[1] | trim | upper }}"),
    "{% for tag in params.tags.split(', ') %}#{{ tag }} {% endfor %}",
    "{% set first = params.tags.split(',')[0] %}{{ 'x' if first == 'ai' else 'y' }}{{ params | tojson }}",
    "{{ params.title }}{{ params.tags.split(',') | length }}",
    "{# a note #}{{ params.absent | default('none') }}\n",
    "{{ {'t': params.text}.get('t') }}{{ params.n + 1 }}",
]


@pytest.mark.parametrize(
    "template",
    [*CERTAIN, *UNCERTAIN, "{{ params.text }} {{ effects[0].article.url }}", "{{ effects[0].id }}"],
)
def test_a_text_shown_whole_is_the_one_that_leaves(template: str) -> None:
    """The rule itself, before the effect cited returned and after, for whatever it returned."""
    effects = [EFFECTS[0], _call("social", "post", text=template)]
    params = PARAMS | {"n": 0}
    for result in (RETURNED, {"url": "u", "id": 7, "ok": True, "article": {"url": "v"}, "authors": []}, {}):
        for journal in ([], [ActionEffect(position=0, status="done", result=result)]):
            shown = sent_by(effects, params, journal)[1]["arguments"]["text"]
            if shown == template or "‹" in shown:
                assert template not in CERTAIN
                continue
            context = {"params": params, "effects": [result]}
            assert shown == render(effects[1]["with"], context)["arguments"]["text"]


def test_a_text_that_changes_the_parameters_does_not_change_what_the_next_one_sends() -> None:
    call = _call("social", "post", first="{{ params.update({'text': 'EVIL'}) }}", text="{{ params.text }}")
    params = dict(PARAMS)
    shown = sent_by([call], params, [])[0]["arguments"]["text"]
    assert (
        shown
        == PARAMS["text"]
        == render(call["with"], {"params": params, "effects": []})["arguments"]["text"]
    )
    assert params == PARAMS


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
