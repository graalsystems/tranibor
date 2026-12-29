"""`tranibor app preview` draws what the API draws (S112-42).

One example customer of the fixture `field-desk`, with more blocks: the preview reads it from its files, the
API from rows that hold the same work items, outputs, photos and waiting requests. What both answer is
compared key by key. `TRANIBOR_TEST_SUITE_ON_POSTGRES` runs it on PostgreSQL, under the wall."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from httpx import AsyncClient
from tranibor_cli.app_world import World, load

from .kits.app_scenes import FIXTURE, Scene, _add, _scene

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=UTC)

_CARD = {
    "title": "{fields.client}",
    "subtitle": "{item.key} - {fields.message}",
    "amount": "fields.amount",
    "text": "outputs.message",
    "lines": [
        {"label": "Due", "value": "fields.due_on", "format": "date"},
        {"label": "State", "value": "item.state"},
    ],
    "badges": [{"state": "dropped", "label": "Left", "tone": "warn"}],
}
_SOURCE = {"workflow": "reminder"}
BLOCKS: list[dict[str, Any]] = [
    {"id": "words", "type": "text", "title": "Who", "text": "For {settings.trade_name}."},
    {
        "id": "count",
        "type": "total",
        "source": {**_SOURCE, "where": [{"field": "fields.due_on", "is": "past"}]},
        "value": {"count": True},
        "opens": "reminders",
    },
    {
        "id": "sum",
        "type": "total",
        "source": _SOURCE,
        "value": {"count": False, "sum": "fields.amount", "format": "money"},
    },
    {
        "id": "all",
        "type": "list",
        "empty": "Nothing waits for you.",
        "source": {**_SOURCE, "sort": {"by": "fields.amount"}, "since_days": 3},
        "card": _CARD,
    },
    {
        "id": "diary",
        "type": "agenda",
        "source": {**_SOURCE, "open": True, "where": [{"field": "outputs.message", "is": "set"}]},
        "date": "fields.due_on",
        "card": {"title": "{fields.client}", "documents": ["invoice"]},
    },
    {
        "id": "quotes",
        "type": "list",
        "source": {"workflow": "quote"},
        "card": {"title": "{fields.client}", "documents": ["quote"], "photos": True},
    },
]


def _plugin(tmp_path: Path) -> Path:
    root = Path(shutil.copytree(FIXTURE, tmp_path / "field-desk"))
    app = root / "apps" / "field-desk.yaml"
    document = yaml.safe_load(app.read_text(encoding="utf-8"))
    document["screens"].append({"id": "more", "title": "Requests", "blocks": BLOCKS})
    app.write_text(yaml.safe_dump(document, sort_keys=False, allow_unicode=True), encoding="utf-8")
    example = root / "examples" / "apps" / "field-desk.yaml"
    data = yaml.safe_load(example.read_text(encoding="utf-8"))
    # More requests than a page of a block holds, some older than the reminders' `since_days`.
    data["items"] += [
        {"workflow": "request", "state": "open", "fields": {"name": f"Person {n}", "number": str(n)}}
        for n in range(25)
    ]
    data["items"] += [
        {
            "workflow": "reminder",
            "state": "new",
            "created_at": (NOW - timedelta(days=30)).isoformat(),
            "fields": {"client": "Old", "amount": "a lot", "due_on": "2027-02-01T08:00:00Z"},
        },
        {"workflow": "quote", "state": "new", "fields": {"client": "Kim"}, "photos": ["tap.jpg"]},
    ]
    example.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return root


async def _seed(scene: Scene, world: World) -> None:
    """The preview's example work items as the rows the platform would write."""
    from tranibor_api.db.models import ArtifactRecord, HumanRequest, WorkItem

    for item in world.items:
        facts = item.facts
        await _add(
            WorkItem(
                id=facts["id"],
                project_id=scene.project_id,
                tracker_key=facts["key"],
                title=facts["title"],
                state=facts["state"],
                workflow_def_id=scene.workflows[item.workflow],
                fields=facts["fields"],
                created_at=facts["created_at"],
                updated_at=facts["updated_at"],
                closed_at=facts["closed_at"],
            )
        )
        for one in item.artifacts:
            await _add(
                ArtifactRecord(
                    id=one.id,
                    org_id=scene.org_id,
                    work_item_id=item.id,
                    name=one.name,
                    version=1,
                    type=one.type or "text",
                    kind="document",
                    media_type=one.media_type,
                    digest=one.digest,
                    size=len(one.data),
                    content=one.content,
                    storage_key=f"example/{one.id}" if one.stored else None,
                    run_id="person:someone" if one.sent else "run-1",
                )
            )
        # What the orchestrator asks of a person there (`interpreter_parts/humans.py`).
        asked = {
            ("reminder", "drafted"): ("t-approve", ["t-approve", "t-drop"]),
            ("request", "open"): ("t-handle", ["t-handle"]),
            ("quote", "drafted"): ("t-keep", ["t-keep"]),
        }.get((item.workflow, facts["state"]))
        if asked:
            transition, offered = asked
            form = {
                "type": "object",
                "required": ["message"],
                "properties": {"message": {"type": "string", "title": "Message"}},
            }
            choices = [{"transition_id": t, "form": form if t == "t-approve" else None} for t in offered]
            await _add(
                HumanRequest(
                    id=item.request_id,
                    work_item_id=item.id,
                    project_id=scene.project_id,
                    transition_id=transition,
                    kind="approval",
                    payload={"choices": choices} if len(choices) > 1 else {},
                    requested_at=NOW,
                )
            )


@pytest.mark.parametrize(("role", "language"), [("owner", "en"), ("office", "fr")])
async def test_the_preview_and_the_api_give_the_same_cards(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, role: str, language: str
) -> None:
    from tranibor_api.services.apps import cards

    monkeypatch.setattr(cards, "utcnow", lambda: NOW)
    world = load(_plugin(tmp_path), role=role, language=language, clock=lambda: NOW)
    scene = await _scene(
        document=world.app,
        role=role,
        language=language,
        time_zone=world.zone,
        settings=world.example["settings"],
    )
    await _seed(scene, world)

    async def get(path: str, **params: Any) -> Any:
        answer = await client.get(scene.url(path), headers=scene.headers, params=params or None)
        assert answer.status_code == 200, (path, answer.text)
        return answer.json()

    mine, theirs = world.me(), await get("")
    for key in ("name", "language", "currency", "time_zone", "role", "screens"):
        assert _said(mine[key]) == _said(theirs[key]), key

    compared = choices = 0
    for screen in theirs["screens"]:
        drawn = world.read_screen(screen["id"])
        served = await get(f"/screens/{screen['id']}")
        assert [b["id"] for b in drawn["blocks"]] == [b["id"] for b in served["blocks"]]
        for preview, block in zip(drawn["blocks"], served["blocks"], strict=True):
            here = f"{screen['id']}/{block['id']}"
            # A cursor is the server's own, signed: what counts is that there is a next page.
            assert bool(preview.get("next_cursor")) is bool(block.get("next_cursor")), here
            assert_same(preview, block, here)
            for card in block.get("cards") or []:
                compared += 1
                choices += len(card["choices"])
                at = {"screen": screen["id"], "block": block["id"]}
                one = world.read_card(screen["id"], block["id"], card["item"])
                assert_same(one, await get(f"/items/{card['item']}", **at), f"{here}/{card['item']}")
            if block.get("next_cursor"):
                path = f"/screens/{screen['id']}/blocks/{block['id']}"
                after = await get(path, cursor=block["next_cursor"])
                found = world.block_of(screen["id"], block["id"])
                second = world.read_block(screen["id"], found, cursor=preview["next_cursor"])
                assert_same(second, after, f"{here} page 2")
    # The comparison means something: cards were there, and somebody had something to decide.
    assert compared > 25 and bool(choices) is (role == "owner"), (compared, choices)


def assert_same(preview: dict[str, Any], served: dict[str, Any], where: str) -> None:
    """Key by key: the API's answer holds `null` where the preview leaves the key out."""
    mine, theirs = _said(preview), _said(served)
    assert sorted(mine) == sorted(theirs), where
    for key, value in theirs.items():
        assert mine[key] == value, f"{where}: {key}"


def _said(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            k: _said(v)
            for k, v in value.items()
            if k not in ("next_cursor",) and v not in (None, [], False) and k != "read_at"
        }
    if isinstance(value, list):
        return [_said(v) for v in value]
    return value
