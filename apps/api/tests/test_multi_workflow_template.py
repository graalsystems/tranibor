"""A template delivers several workflows, their default, their routing and its policy (ADR 0031, S16-07).

`ensure_defaults` ignored the manifest: whatever its template, a project was born with
`default-simple` and `solo`. An HR template could therefore not deliver the arrival AND the departure.
"""

from __future__ import annotations

import pathlib
from typing import Any

import pytest
import yaml
from httpx import AsyncClient


def _flow(name: str, state: str) -> str:
    return f"""apiVersion: tranibor/v1
kind: Workflow
metadata: {{name: {name}, version: 1}}
actors:
  hr: {{type: human, group: hr}}
states:
  {state}: {{display: Request, kind: wait}}
  done: {{display: Done, terminal: true}}
transitions:
  - {{id: t-do, from: {state}, to: done, by: hr}}
"""


@pytest.fixture
def templates(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """A templates folder of its own; `write(defaults)` puts the `hr` template in it."""
    monkeypatch.setenv("TRANIBOR_TEMPLATES_DIR", str(tmp_path))
    (tmp_path / "secret.yaml").write_text(_flow("leak", "outside"), encoding="utf-8")

    def write(defaults: dict[str, Any]) -> None:
        folder = tmp_path / "hr"
        (folder / "workflows").mkdir(parents=True, exist_ok=True)
        (folder / "workflows" / "arrival.yaml").write_text(_flow("onboarding", "arrival"), encoding="utf-8")
        (folder / "workflows" / "departure.yaml").write_text(
            _flow("offboarding", "departure"), encoding="utf-8"
        )
        manifest = {
            "apiVersion": "tranibor/v1",
            "kind": "Template",
            "metadata": {"name": "hr", "version": "1.0.0", "display": "HR"},
            "requires": {"connectors": {"tracker": "internal"}},
            "defaults": defaults,
            "inputs": [],
            "steps": [],
        }
        (folder / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")

    return write


async def _project(client: AsyncClient, template_ref: str, slug: str = "hr", **extra: Any) -> Any:
    return await client.post(
        "/api/v1/orgs/northwind/projects",
        json={
            "slug": slug,
            "name": slug,
            "template_ref": template_ref,
            "config": {"slug": slug, "org": "northwind"},
            **extra,
        },
    )


ARRIVAL_AND_DEPARTURE = {
    "workflows": ["workflows/arrival.yaml", "workflows/departure.yaml"],
    "default_workflow": "onboarding",
    "routing": [{"when": {"labels_any": ["leaver"]}, "workflow": "offboarding"}],
    "policy": "preset:team",
}


async def test_a_project_born_from_a_two_workflow_template_receives_them(
    client: AsyncClient, admin: str, templates: Any
) -> None:
    templates(ARRIVAL_AND_DEPARTURE)
    created = await _project(client, "hr@1.0.0")
    assert created.status_code == 201, created.text
    pid = created.json()["id"]

    active = {w["name"] for w in (await client.get(f"/api/v1/projects/{pid}/workflows")).json()["items"]}
    assert active == {"onboarding", "offboarding"}
    routing = (await client.get(f"/api/v1/projects/{pid}/workflow-routing")).json()
    assert routing["default"] == "onboarding"
    assert routing["rules"] == [
        {"when": {"labels_any": ["leaver"], "labels_all": [], "item_type": None}, "workflow": "offboarding"}
    ]
    assert (await client.get(f"/api/v1/projects/{pid}/policy")).json()["name"] == "team"

    # The delivered routing is used: a request labelled `leaver` is born at the departure.
    tracker = await client.put(
        f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    for labels, state in (([], "arrival"), (["leaver"], "departure")):
        item = await client.post(
            f"/api/v1/projects/{pid}/work-items",
            json={"title": "Camille", "labels": labels, "start": False},
        )
        assert item.status_code == 201, item.text
        assert item.json()["state"] == state


@pytest.mark.parametrize(
    ("defaults", "reason"),
    [
        pytest.param({"workflows": ["../secret.yaml"]}, "goes outside", id="outside-the-folder"),
        pytest.param({"workflows": ["workflows/absent.yaml"]}, "missing", id="missing-file"),
        pytest.param(
            {"workflows": ["workflows/arrival.yaml"], "routing": [{"when": {}, "workflow": "offboarding"}]},
            "offboarding",
            id="routing-to-an-undelivered-workflow",
        ),
        pytest.param({"workflows": ["template:unknown@1"]}, "unknown", id="unknown-core-template"),
        pytest.param(
            {"workflows": ["workflows/arrival.yaml"], "policy": "/etc/passwd"},
            "goes outside",
            id="policy",
        ),
        pytest.param(
            {"workflows": ["workflows/arrival.yaml"], "policy": "./missing.yaml"},
            "missing",
            id="missing-policy",
        ),
        pytest.param(
            {"workflows": ["workflows/arrival.yaml"], "policy": "preset:../solo"},
            "preset",
            id="preset-as-a-path",
        ),
    ],
)
async def test_a_faulty_template_gives_no_project(
    client: AsyncClient, admin: str, templates: Any, defaults: dict[str, Any], reason: str
) -> None:
    templates(defaults)
    refused = await _project(client, "hr@1.0.0")
    assert refused.status_code == 422, refused.text
    assert reason in refused.text
    projects = (await client.get("/api/v1/orgs/northwind/projects")).json()["items"]
    assert "hr" not in {p["slug"] for p in projects}, "nothing is half-created"


async def test_a_template_s_single_workflow_keeps_its_shape(
    client: AsyncClient, admin: str, templates: Any
) -> None:
    """`defaults.workflow`, singular: the shape of the templates shipped first (`github-aca`'s is pinned in
    the `software-delivery` plugin's suite, `test_shipped_template_shape.py`)."""
    templates({"workflow": "template:blank@1"})
    created = await _project(client, "hr@1.0.0")
    assert created.status_code == 201, created.text
    active = (await client.get(f"/api/v1/projects/{created.json()['id']}/workflows")).json()["items"]
    assert [w["name"] for w in active] == ["blank"], "not the default of a project without a template"


def test_the_template_schema_knows_these_fields() -> None:
    """An administrator publishes a template in the database (`POST /templates`): the schema accepts it."""
    import tranibor_contracts as contracts
    from jsonschema import Draft202012Validator

    schema = Draft202012Validator(contracts.load_schema("template.schema.json"))
    manifest = {
        "apiVersion": "tranibor/v1",
        "kind": "Template",
        "metadata": {"name": "hr", "version": "1.0.0", "display": "HR"},
        "requires": {"connectors": {"tracker": "internal"}},
        "defaults": ARRIVAL_AND_DEPARTURE,
        "inputs": [],
        "steps": ["github.ensure_labels"],
    }
    assert not list(schema.iter_errors(manifest))
    without_target = {**ARRIVAL_AND_DEPARTURE, "routing": [{"when": {"labels_any": ["leaver"]}}]}
    assert list(schema.iter_errors({**manifest, "defaults": without_target})), (
        "a rule without a workflow is refused"
    )


async def test_a_template_delivers_its_own_policy(
    client: AsyncClient, admin: str, templates: Any, tmp_path: pathlib.Path
) -> None:
    """Its budgets and its trains, which no preset carries (S21-22): `./policy.yaml`, in its folder."""
    from tranibor_core.policy import preset_yaml

    templates({"workflows": ["workflows/arrival.yaml"], "policy": "./policy.yaml"})
    own = preset_yaml("team").replace("name: team", "name: hr-delivery", 1)
    (tmp_path / "hr" / "policy.yaml").write_text(own, encoding="utf-8")
    created = await _project(client, "hr@1.0.0")
    assert created.status_code == 201, created.text
    policy = (await client.get(f"/api/v1/projects/{created.json()['id']}/policy")).json()
    assert policy["name"] == "hr-delivery"


async def test_a_template_s_policy_written_the_former_way_is_read_into_its_section(
    client: AsyncClient, admin: str, templates: Any, tmp_path: pathlib.Path
) -> None:
    """A content plugin's template signed before ADR 0181 C2's window closed may write its diff bounds and
    trains at their former places: the project is born, its policy holds them in its `delivery` section,
    and the text it stores, which a person edits and sends back, does too (comments kept)."""
    templates({"workflows": ["workflows/arrival.yaml"], "policy": "./policy.yaml"})
    former = (
        "apiVersion: tranibor/v1\nkind: Policy\nmetadata: { name: hr-delivery, version: 1 }\n"
        "scope:\n  max_diff_files: 30  # a reviewer's reading\n"
        "release_train:\n  prod: { mode: train }\n"
    )
    (tmp_path / "hr" / "policy.yaml").write_text(former, encoding="utf-8")
    created = await _project(client, "hr@1.0.0")
    assert created.status_code == 201, created.text
    policy = (await client.get(f"/api/v1/projects/{created.json()['id']}/policy")).json()
    assert policy["json"]["delivery"]["scope"]["max_diff_files"] == 30
    assert policy["json"]["delivery"].get("release_train") is None, (
        "read, and answered no more: the release train was removed (ADR 0302)"
    )
    stored = yaml.safe_load(policy["yaml"])
    assert "release_train" not in stored and stored["delivery"]["scope"]["max_diff_files"] == 30
    assert "# a reviewer's reading" in policy["yaml"]
    sent_back = await client.put(
        f"/api/v1/projects/{created.json()['id']}/policy", json={"yaml": policy["yaml"]}
    )
    assert sent_back.status_code == 200, sent_back.text


# ───────────────────────── a project created with its default workflow (S80-21) ─────────────────────────


async def test_a_project_is_created_with_the_default_workflow_asked_for(
    client: AsyncClient, admin: str, templates: Any
) -> None:
    templates(ARRIVAL_AND_DEPARTURE)
    created = await _project(client, "hr@1.0.0", default_workflow="offboarding")
    assert created.status_code == 201, created.text
    pid = created.json()["id"]
    # One call: no `PUT /workflow-routing` between the creation and a ticket that goes to it.
    assert (await client.get(f"/api/v1/projects/{pid}/workflow-routing")).json()["default"] == "offboarding"
    tracker = await client.put(
        f"/api/v1/projects/{pid}/connectors/tracker", json={"type": "internal", "config": {}}
    )
    assert tracker.status_code == 200, tracker.text
    item = await client.post(
        f"/api/v1/projects/{pid}/work-items", json={"title": "Camille", "labels": [], "start": False}
    )
    assert item.status_code == 201, item.text
    assert item.json()["state"] == "departure"


async def test_an_unknown_default_workflow_refuses_the_creation_with_the_routing_message(
    client: AsyncClient, admin: str, templates: Any
) -> None:
    templates(ARRIVAL_AND_DEPARTURE)
    refused = await _project(client, "hr@1.0.0", default_workflow="phantom")
    assert refused.status_code == 422, refused.text
    assert "unknown or inactive workflow(s): phantom" in refused.text
    # Nothing was created: the slug is free for a correct second attempt.
    assert (await _project(client, "hr@1.0.0")).status_code == 201


async def test_a_project_created_without_a_default_workflow_keeps_default_request(
    client: AsyncClient, admin: str
) -> None:
    created = await client.post(
        "/api/v1/orgs/northwind/projects",
        json={"slug": "plain", "name": "plain", "config": {"slug": "plain", "org": "northwind"}},
    )
    assert created.status_code == 201, created.text
    routing = (await client.get(f"/api/v1/projects/{created.json()['id']}/workflow-routing")).json()
    assert routing["default"] == "default-request"
