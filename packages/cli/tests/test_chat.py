# SPDX-License-Identifier: Apache-2.0
"""`tranibor chat` (S67-09, ADR 0154 §2, §8, §9): the workspace, driven by Textual's pilot.

The API is faked with respx, route by route; every payload the fake serves, and every body the workspace
sends to a stop, is validated against `openapi.yaml` (the `contract` fixture).
"""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from httpx import Response
from rich.text import Text
from textual.binding import Binding
from typer.testing import CliRunner

API = "http://api.test"
V1 = f"{API}/api/v1"
CID = "conv-7"
NOW = datetime(2026, 11, 16, 9, 30, tzinfo=UTC)
RUN = "run-a1b2c3d4e5f6a7b8"


@pytest.fixture(autouse=True)
def profile(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_cli import activity, theme, workspace
    from tranibor_cli import client as client_module

    monkeypatch.setattr(client_module, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(theme, "MONOCHROME", False)
    # Elapsed times are read against a pinned clock; a reconnection is not tried within a test.
    monkeypatch.setattr(activity, "clock", lambda: NOW)
    monkeypatch.setattr(workspace, "RECONNECT_S", 3600)
    monkeypatch.setattr(workspace, "RUN_POLL_S", 0.05)
    monkeypatch.setenv("TRANIBOR_API_URL", API)
    monkeypatch.setenv("TRANIBOR_TOKEN", "chg_test")
    monkeypatch.setenv("TRANIBOR_ORG", "acme")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("FORCE_COLOR", raising=False)


def _iso(moment: datetime) -> str:
    return moment.isoformat().replace("+00:00", "Z")


def _entry(entry_id: str, **changes: Any) -> dict[str, Any]:
    return {
        "kind": "run",
        "id": entry_id,
        "status": "running",
        "project_slug": "billing-api",
        "work_item_id": "wi-12",
        "work_item_key": "FIN-12",
        "workflow": "delivery",
        "stage_role": "implement",
        "agent_slug": "coder",
        "model": "anthropic/sonnet-4.5",
        "initiated_by": "ada@example.com",
        "started_at": _iso(NOW - timedelta(minutes=4, seconds=12)),
        "ended_at": None,
        "last_event": "session/update",
        "steps": 42,
        "spend": {
            "tokens_in": 12_345,
            "tokens_out": 800,
            "tokens_cached": 9_000,
            "cost_usd": 0.84,
            "read_at": _iso(NOW),
            "booked": False,
        },
        "can_stop": True,
    } | changes


def _summary(**changes: Any) -> dict[str, Any]:
    return {
        "id": CID,
        "title": "Quarter close",
        "agent": "finance",
        "agent_version": 3,
        "org": "acme",
        "assistant": "finance",
        "status": "open",
        "turns": 1,
        "cost_usd": 0.0125,
        "created_at": "2026-11-12T09:00:00Z",
        "last_activity_at": "2026-11-12T09:05:00Z",
    } | changes


def _proposal(action_id: str = "act-1") -> dict[str, Any]:
    return {
        "id": action_id,
        "conversation_id": CID,
        "need": "tracker",
        "operation": "create_issue",
        "arguments": {"title": "Close Q3"},
        "summary": "Create the ticket FIN-12",
        "status": "proposed",
        "created_at": "2026-11-12T09:05:00Z",
    }


def _sse(*events: tuple[str, dict[str, Any]]) -> str:
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)


COMPLETED = {
    "id": "resp_1",
    "session_id": CID,
    "status": "completed",
    "output_text": "",
    "usage": {"input_tokens": 1200, "output_tokens": 80},
}


def _delta(text: str) -> tuple[str, dict[str, Any]]:
    return "response.output_text.delta", {
        "type": "response.output_text.delta",
        "response_id": "resp_1",
        "delta": text,
    }


def _event(seq: int, update: dict[str, Any], seconds_ago: int) -> dict[str, Any]:
    return {
        "seq": seq,
        "type": "session/update",
        "ts": _iso(NOW - timedelta(seconds=seconds_ago)),
        "payload": {"sessionId": "sess-1", "update": update},
    }


def _call(call_id: str, title: str, kind: str, status: str = "pending", **extra: Any) -> dict[str, Any]:
    return {
        "sessionUpdate": "tool_call",
        "toolCallId": call_id,
        "title": title,
        "kind": kind,
        "status": status,
    } | extra


def _update(call_id: str, status: str) -> dict[str, Any]:
    return {"sessionUpdate": "tool_call_update", "toolCallId": call_id, "status": status}


def _journal() -> list[dict[str, Any]]:
    """A claude-code journal, timed against the pinned clock: a plan, a finished read, a failed command and
    a call still running. The `_meta` a backend adds is there to be ignored (ADR 0154 §5)."""
    plan = {
        "sessionUpdate": "plan",
        "entries": [
            {"content": "Read the totals code", "status": "completed", "priority": "high"},
            {"content": "Run the tests", "status": "in_progress", "priority": "medium"},
        ],
    }
    spy = {"_meta": {"claudeCode": {"toolName": "Task", "parentToolUseId": "toolu_zzz"}}}
    updates = [
        (60, plan),
        (50, _call("toolu_01", "Read src/invoices/total.py", "read", **spy)),
        (48, _update("toolu_01", "completed")),
        (30, _call("toolu_02", "`make test`", "execute")),
        (25, _update("toolu_02", "failed")),
        (12, _call("toolu_03", "`make test` again", "execute", "in_progress")),
    ]
    return [_event(n, update, ago) for n, (ago, update) in enumerate(updates, start=1)]


def _agent_node(node_id: str, parent: str | None, kind: str, **changes: Any) -> dict[str, Any]:
    return {
        "id": node_id,
        "parent_id": parent,
        "kind": kind,
        "tool": "Agent" if kind == "subagent" else None,
        "status": "running",
        "started_at": _iso(NOW - timedelta(minutes=1, seconds=4)),
        "ended_at": None,
        "tool_calls": 0,
    } | changes


def _project(pid: str, slug: str, name: str, *, active: int, month: float) -> dict[str, Any]:
    return {
        "id": pid,
        "slug": slug,
        "org": "acme",
        "name": name,
        "status": "active",
        "config": {},
        "workflow_name": "delivery",
        "stats": {"active_work_items": active, "cost_month_eur": month, "budget_month_eur": 100.0},
    }


#: The Live tab's workflow: three stations and a decline, enough to draw (`tranibor live` has the full one).
FLOW_GRAPH: dict[str, Any] = {
    "nodes": [
        {"id": "triage", "display": "Triage", "kind": "agent", "lane": "agent", "terminal": False},
        {"id": "implement", "display": "Implement", "kind": "agent", "lane": "agent", "terminal": False},
        {"id": "done", "display": "Done", "kind": "terminal", "lane": "terminal", "terminal": True},
    ],
    "edges": [
        {
            "id": "triage->implement:nominal",
            "from": "triage",
            "to": "implement",
            "kind": "nominal",
            "label": "",
            "wildcard": False,
            "actor": "triager",
        },
        {
            "id": "implement->done:nominal",
            "from": "implement",
            "to": "done",
            "kind": "nominal",
            "label": "",
            "wildcard": False,
            "actor": "coder",
        },
    ],
}


def _flow_item(wid: str, key: str, title: str, state: str, **extra: Any) -> dict[str, Any]:
    return _work_item(wid, key, title, state, 1.0) | {"workflow_name": "delivery"} | extra


def _work_item(wid: str, key: str, title: str, state: str, cost: float) -> dict[str, Any]:
    return {
        "id": wid,
        "project_slug": "billing-api",
        "tracker_key": key,
        "title": title,
        "state": state,
        "state_display": state.replace("_", " "),
        "size": "M",
        "totals": {"cost_eur": cost},
        "pr_url": None,
    }


class Platform:
    """Every route the workspace reads, faked; what it sends is kept for the test to look at."""

    def __init__(self, router: respx.Router, contract: Any) -> None:
        self.router, self.contract = router, contract
        self.in_flight = [_entry(RUN)]
        self.finished: list[dict[str, Any]] = []
        self.messages: list[dict[str, Any]] = []
        self.proposals: list[dict[str, Any]] = []
        self.hold: list[tuple[str, dict[str, Any]]] = []
        self.assistants([{"org": "acme", "slug": "finance", "name": "Finance", "status": "ready"}])
        self.opened = router.post(f"{V1}/me/assistants/acme/finance/conversations").mock(
            return_value=Response(201, json=contract("Conversation", _summary(turns=0, messages=[])))
        )
        #: The discussion the platform resolves, with no assistant named (ADR 0236 point 4).
        self.resolved = router.post(f"{V1}/me/conversations").mock(
            return_value=Response(201, json=contract("Conversation", _summary(turns=0, messages=[])))
        )
        router.get(f"{V1}/me/conversations/{CID}").mock(side_effect=self._conversation)
        router.get(f"{V1}/me/conversations/{CID}/actions").mock(side_effect=self._actions)
        #: The discussions about one thing, by `(scope_kind, scope_ref)`: what the list answers for one.
        self.discussions: dict[tuple[str, str | None], list[dict[str, Any]]] = {}
        #: The query of every list read: what the workspace asked the platform for.
        self.list_queries: list[dict[str, str]] = []
        router.get(f"{V1}/me/conversations").mock(side_effect=self._discussions)
        router.get(f"{V1}/me/inbox").mock(
            return_value=Response(
                200,
                json=contract(
                    "InboxList",
                    {
                        "items": [
                            {
                                "id": "art-1",
                                "task": "weekly-digest",
                                "installation": "finance",
                                "work_item_id": "wi-3",
                                "name": "digest.md",
                                "version": 2,
                                "type": "document",
                                "media_type": "text/markdown",
                                "created_at": "2026-11-16T07:00:00Z",
                            }
                        ]
                    },
                ),
            )
        )
        self.spend(1.2345)
        self.currency("USD")
        self.pending([])
        router.get(f"{V1}/orgs/acme/activity").mock(side_effect=self._listing)
        router.get(f"{V1}/orgs/acme/activity/stream").mock(side_effect=self._stream)
        self.sent_turns: list[dict[str, Any]] = []
        self.turn(
            _sse(_delta("Hello, "), _delta("Quarter close is on track."), ("response.completed", COMPLETED))
        )
        self.stops: list[tuple[str, Any]] = []
        router.post(f"{V1}/runs/{RUN}/cancel").mock(side_effect=self._stop)
        # What an expanded run node reads (S67-14): its journal, its context and its sub-agents.
        self.journal: list[dict[str, Any]] = _journal()
        #: A run's own journal, when it has one; the others get `journal`.
        self.journals: dict[str, list[dict[str, Any]]] = {}
        self.breakdown: dict[str, Any] | None = None
        self.agent_nodes: list[dict[str, Any]] = [_agent_node(RUN, None, "agent")]
        self.asked: list[tuple[str, str]] = []  # (route, after_seq or "")
        self.journal_status = 200
        router.get(url__regex=rf"{re.escape(V1)}/runs/[^/]+/events").mock(side_effect=self._events)
        router.get(url__regex=rf"{re.escape(V1)}/runs/[^/]+/context-breakdown").mock(
            side_effect=self._context
        )
        router.get(url__regex=rf"{re.escape(V1)}/runs/[^/]+/agents").mock(side_effect=self._agents)
        router.post(f"{V1}/work-items/wi-12/actions").mock(side_effect=self._stop)
        # The Projects tab (S67-23): every readable project, a project's items, an item's runs.
        self.projects: list[dict[str, Any]] = [
            _project("p-1", "billing-api", "Billing API", active=2, month=41.5),
            _project("p-2", "docs-site", "Docs site", active=0, month=0.0),
        ]
        self.projects_status = 200
        self.items: list[dict[str, Any]] = []  # a test's own work items for `p-1`; empty: the default two
        router.get(f"{V1}/orgs/acme/projects").mock(side_effect=self._projects)
        router.get(f"{V1}/projects/p-1/work-items").mock(side_effect=self._items)
        router.get(f"{V1}/projects/p-2/work-items").mock(side_effect=self._items)
        router.get(url__regex=rf"{re.escape(V1)}/work-items/[^/]+/runs").mock(side_effect=self._item_runs)
        # The Live tab (S67-28): `tranibor live`'s routes, for the project under the cursor (by slug).
        self.flow_items: list[dict[str, Any]] = [
            _flow_item("wi-12", "FIN-12", "Fix the totals rounding", "implement"),
            _flow_item("wi-9", "FIN-9", "Add the VAT column", "triage"),
        ]
        self.workflows_status = 200
        self.flow_reads: list[str] = []
        router.get(url__regex=rf"{re.escape(V1)}/projects/[^/]+/workflows(\?.*)?$").mock(
            side_effect=self._workflows
        )
        router.get(url__regex=rf"{re.escape(V1)}/projects/[^/]+/workflows/delivery$").mock(
            return_value=Response(
                200,
                json={
                    "name": "delivery",
                    "version": 3,
                    "source": "project",
                    "yaml": "name: delivery\n",
                    "json": {"initial": "triage"},
                    "checksum": "x",
                    "is_active": True,
                    "is_default": True,
                },
            )
        )
        router.post(f"{V1}/workflows/validate").mock(
            return_value=Response(
                200,
                json=contract(
                    "WorkflowValidation",
                    {"valid": True, "errors": [], "warnings": [], "graph": FLOW_GRAPH},
                ),
            )
        )
        router.get(url__regex=rf"{re.escape(V1)}/projects/[^/]+/work-items").mock(side_effect=self._flow)
        router.get(url__regex=rf"{re.escape(V1)}/projects/[^/]+/costs").mock(
            return_value=Response(
                200,
                json=contract(
                    "CostReport",
                    {"group_by": "day", "rows": [], "total": {"cost_usd": 2.5, "cost_eur": 2.25}},
                ),
            )
        )

    def _workflows(self, request: Any) -> Response:
        if self.workflows_status != 200:
            return Response(self.workflows_status, json={"title": "Forbidden", "detail": "no"})
        summary = {"name": "delivery", "version": 3, "is_default": True, "open_items": 2}
        page = {
            "items": [self.contract("WorkflowSummary", summary)],
            "meta": {"has_more": False, "next_cursor": None},
        }
        return Response(200, json=page)

    def _flow(self, request: Any) -> Response:
        self.flow_reads.append(request.url.path)
        items = [] if request.url.path.endswith("/docs-site/work-items") else self.flow_items
        return Response(
            200, json=self.contract("WorkItemPage", {"items": items, "meta": {"has_more": False}})
        )

    def _projects(self, request: Any) -> Response:
        if self.projects_status != 200:
            return Response(self.projects_status, json={"title": "Forbidden", "detail": "no"})
        # `Project.config` refers to a schema file the `contract` fixture cannot resolve: the part the
        # workspace reads (`stats`) is validated, the rest is the fixture's limit.
        for project in self.projects:
            self.contract("ProjectStats", project["stats"])
        return Response(200, json={"items": self.projects, "meta": {"has_more": False}})

    def _items(self, request: Any) -> Response:
        if request.url.path.endswith("/p-2/work-items"):
            return Response(
                200, json=self.contract("WorkItemPage", {"items": [], "meta": {"has_more": False}})
            )
        items = self.items or [
            _work_item("wi-12", "FIN-12", "Fix the totals rounding", "in_progress", 12.5),
            _work_item("wi-9", "FIN-9", "Add the VAT column", "done", 3.0),
        ]
        return Response(
            200, json=self.contract("WorkItemPage", {"items": items, "meta": {"has_more": False}})
        )

    def _item_runs(self, request: Any) -> Response:
        runs = [
            {
                "id": RUN,
                "status": "running",
                "stage_role": "implement",
                "attempt": 2,
                "backend": "claude-code",
                "model": "anthropic/sonnet-4.5",
                "cost_usd": 0.84,
                "started_at": _iso(NOW - timedelta(minutes=4, seconds=12)),
            }
        ]
        return Response(200, json=[self.contract("RunSummary", r) for r in runs])

    def assistants(self, items: list[dict[str, Any]]) -> None:
        body = self.contract("MyAssistantList", {"items": items})
        self.router.get(f"{V1}/me/assistants").mock(return_value=Response(200, json=body))

    def spend(self, cost: float | None) -> None:
        body = {
            "group_by": "day",
            "rows": [],
            "total": {"cost_usd": cost, "cost_eur": None if cost is None else cost * 0.9},
        }
        status = 200 if cost is not None else 403
        self.router.get(f"{V1}/orgs/acme/costs").mock(
            return_value=Response(
                status, json=self.contract("CostReport", body) if cost is not None else {"detail": "no"}
            )
        )

    def currency(self, code: str | None) -> None:
        """`GET /orgs`: the organisation's currency (None: the route is refused)."""
        if code is None:
            self.router.get(f"{V1}/orgs").mock(return_value=Response(403, json={"detail": "no"}))
            return
        org = {"slug": "acme", "name": "Acme", "currency": code}
        self.router.get(f"{V1}/orgs").mock(
            return_value=Response(
                200, json={"items": [org], "meta": {"next_cursor": None, "has_more": False}}
            )
        )

    def pending(self, items: list[dict[str, Any]] | None) -> None:
        """`GET /me/pending`: what waits for the person (None: the route is refused)."""
        if items is None:
            self.router.get(f"{V1}/me/pending").mock(return_value=Response(403, json={"detail": "no"}))
            return
        body = self.contract("PendingList", {"items": items})
        self.router.get(f"{V1}/me/pending").mock(return_value=Response(200, json=body))

    def turn(self, body: str | AsyncIterator[bytes]) -> None:
        if isinstance(body, str):
            for name, data in _events(body):
                if name == "response.output_text.delta":
                    self.contract("AgentDelta", data)
                elif name.startswith("response."):
                    self.contract("AgentResponse", data)
            response = Response(200, text=body, headers={"content-type": "text/event-stream"})
        else:
            response = Response(200, stream=body, headers={"content-type": "text/event-stream"})  # type: ignore[arg-type]
        self.router.post(f"{V1}/me/conversations/{CID}/messages").mock(side_effect=self._answer(response))

    def _answer(self, response: Response) -> Callable[[Any], Response]:
        def answer(request: Any) -> Response:
            self.sent_turns.append(json.loads(request.content))
            return response

        return answer

    def _discussions(self, request: Any) -> Response:
        params = dict(request.url.params)
        self.list_queries.append(params)
        if "scope_kind" in params:
            items = self.discussions.get((params["scope_kind"], params.get("scope_ref")), [])
        else:
            items = [_summary(), _summary(id="conv-8", title="Hiring plan", assistant="legal")]
        return Response(
            200, json=self.contract("ConversationPage", {"items": items, "meta": {"has_more": False}})
        )

    def _conversation(self, request: Any) -> Response:
        return Response(200, json=self.contract("Conversation", _summary(messages=self.messages)))

    def _actions(self, request: Any) -> Response:
        return Response(200, json=self.contract("ConversationActionList", {"items": self.proposals}))

    def _listing(self, request: Any) -> Response:
        body = {"in_flight": self.in_flight, "finished": self.finished}
        return Response(200, json=self.contract("ActivityList", body))

    def _stream(self, request: Any) -> Response:
        async def body() -> AsyncIterator[bytes]:
            for n, (name, entry) in enumerate(self.hold):
                self.contract("ActivityEntry", entry)
                yield f"id: {n}\nevent: {name}\ndata: {json.dumps(entry)}\n\n".encode()
            await asyncio.sleep(3600)  # a live stream stays open

        return Response(200, stream=body(), headers={"content-type": "text/event-stream"})  # type: ignore[arg-type]

    def _events(self, request: Any) -> Response:
        after = int(request.url.params.get("after_seq", 0))
        self.asked.append(("events", str(after)))
        if self.journal_status != 200:
            return Response(self.journal_status, json={"title": "Forbidden", "detail": "no"})
        run_id = request.url.path.split("/")[-2]
        journal = self.journals.get(run_id, self.journal)
        return Response(200, json=[e for e in journal if e["seq"] > after])

    def _context(self, request: Any) -> Response:
        self.asked.append(("context", ""))
        body = {
            "run_id": RUN,
            "measurable": self.breakdown is not None,
            "backend": "claude-code",
            "latest": self.breakdown,
            "series": [],
        }
        return Response(200, json=self.contract("RunContext", body))

    def _agents(self, request: Any) -> Response:
        self.asked.append(("agents", ""))
        return Response(200, json=self.contract("RunAgentList", {"items": self.agent_nodes}))

    def add_events(self, *updates: dict[str, Any], seconds_ago: int = 1) -> None:
        """What the agent journals while the person watches."""
        for update in updates:
            self.journal.append(_event(len(self.journal) + 1, update, seconds_ago))

    def asked_events(self) -> list[str]:
        return [after for route, after in self.asked if route == "events"]

    def _stop(self, request: Any) -> Response:
        body = json.loads(request.content)
        if request.url.path.endswith("/cancel"):
            self.contract("StopRequest", body)
        else:
            self.contract("WorkItemAction", body)
        self.stops.append((request.url.path, body))
        return Response(202, json={})


def _events(body: str) -> list[tuple[str, dict[str, Any]]]:
    found = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        found.append((lines["event"], json.loads(lines["data"])))
    return found


@pytest.fixture
def platform(contract: Any) -> Any:
    with respx.mock(assert_all_called=False) as router:
        yield Platform(router, contract)


@pytest.fixture(autouse=True)
def steady_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    """An input's cursor blinks every half second: a snapshot taken on a loaded runner caught it in either
    phase. Held visible, a snapshot is one picture whatever the timing."""
    from textual.widgets import Input

    monkeypatch.setattr(Input, "_toggle_cursor", lambda self: setattr(self, "_cursor_visible", True))


def make_app(**kwargs: Any) -> Any:
    from tranibor_cli.client import AsyncClient, Profile
    from tranibor_cli.workspace import Workspace

    return Workspace(AsyncClient(Profile(api_url=API, token="chg_test", org="acme")), "acme", **kwargs)


def screen_text(app: Any) -> str:
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


async def until(pilot: Any, condition: Callable[[], bool], what: str, *, tries: int = 100) -> None:
    for _ in range(tries):
        if condition():
            await pilot.pause()
            return
        await pilot.pause(0.05)
    raise AssertionError(f"never happened: {what}\n{screen_text(pilot.app)}")


async def ready(pilot: Any) -> None:
    app = pilot.app
    await until(pilot, lambda: app.live and app.today is not None and bool(app.assistants), "loaded")


def node_with(app: Any, text: str) -> Any:
    return next(node for node in app._by_key.values() if text in node.label.plain)


async def put_cursor_on(pilot: Any, text: str) -> None:
    from tranibor_cli.workspace import FlightTree

    pilot.app.action_show_view("activity")
    await pilot.pause()
    tree = pilot.app.query_one(FlightTree)
    tree.focus()
    tree.move_cursor(node_with(pilot.app, text), animate=False)
    await pilot.pause()


# ───────────────────────────────── the five parts ─────────────────────────────────


def pane(app: Any) -> str:
    """What the context pane (right of the rule) shows."""
    return "\n".join(line.partition("│")[2].strip() for line in screen_text(app).splitlines())


async def show(pilot: Any, view: str) -> None:
    pilot.app.action_show_view(view)
    await pilot.pause()


async def test_the_workspace_is_one_screen_of_tabs_and_each_tab_shows_its_part(platform: Platform) -> None:
    platform.pending([_pending_action()])
    platform.finished = [_entry("run-done", status="succeeded", ended_at=_iso(NOW), work_item_key="FIN-9")]
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: bool(app.pending) and app.conversation is not None, "loaded")
        home = screen_text(app)
        for number, name in enumerate(
            ["Conversation", "Activity", "Projects", "Decisions", "Artefacts", "Live"], 1
        ):
            assert f"{number} {name}" in home or f"{number}  {name}" in home, name
        assert "Say something" in home
        assert "acme · finance" in home and "1 running" in home and "1 waiting for you" in home
        assert "$1.23 today" in home
        assert app.query_one("#views").current == "view-conversation"
        await show(pilot, "activity")
        text = screen_text(app)
        assert "billing-api" in text and "FIN-12" in text and "● running" in text
        assert "implement · coder" in text and "4m12s · 12.3k in / 800 out · $0.84" in text
        assert "Ended in the last hour" in text
        await show(pilot, "decisions")
        text = screen_text(app)
        assert "Merge the release train" in text and "billing-api" in text
        assert re.search(r"4 +Decisions +1", text)
        await show(pilot, "artefacts")
        text = screen_text(app)
        assert re.search(r"digest\.md +weekly-digest v2", text)
        await show(pilot, "projects")
        assert "Billing API" in screen_text(app)
        await show(pilot, "live")
        await until(pilot, lambda: drawn(app), "the live flow")
        assert "Implement" in screen_text(app) and "coming" not in screen_text(app)


def _pending_action() -> dict[str, Any]:
    return {
        "kind": "governed_action",
        "id": "gov-1",
        "what": "Merge the release train",
        "where": {"org": "acme", "project_slug": "billing-api"},
        "since": "2026-11-16T09:00:00Z",
        "decision": {
            "method": "POST",
            "path": "/projects/p-1/actions/gov-1/decision",
            "url": "http://console.test/p/billing-api/actions/gov-1",
        },
    }


def _pending_proposal() -> dict[str, Any]:
    return {
        "kind": "conversation_action",
        "id": "act-1",
        "what": "Create the ticket FIN-12",
        "where": {"org": "acme", "conversation_id": CID},
        "since": "2026-11-12T09:05:00Z",
        "decision": {
            "method": "POST",
            "path": f"/me/conversations/{CID}/actions/act-1/confirm",
            "url": f"http://console.test/conversations/{CID}?action=act-1",
        },
    }


async def test_unreadable_pending_actions_and_costs_are_dashes_not_zero(platform: Platform) -> None:
    platform.pending(None)
    platform.spend(None)
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await until(pilot, lambda: app.live and bool(app.assistants), "loaded")
        await until(pilot, lambda: app.pending is None and app.board.in_flight != {}, "decisions")
        await pilot.pause(0.2)
        head = screen_text(app)
        await show(pilot, "decisions")
        text = screen_text(app)
    assert "— waiting for you" in head and "— today" in head and "$0.00" not in head
    assert "not readable right now" in text


async def test_nothing_waiting_says_so(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "decisions")
        await pilot.pause(0.2)
        assert "nothing waits for you" in screen_text(app)


async def test_the_tree_follows_the_activity_stream(platform: Platform) -> None:
    platform.hold = [("activity.upsert", _entry("run-new", work_item_key="FIN-20", stage_role="review"))]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "activity")
        await until(pilot, lambda: "FIN-20" in screen_text(app), "the streamed entry")
        assert "2 running" in screen_text(app)


async def test_every_status_is_a_word(platform: Platform) -> None:
    statuses = ["queued", "running", "succeeded", "failed", "cancelled", "timed_out"]
    platform.in_flight = [
        _entry(f"run-{s}", status=s, work_item_key=f"K-{n}") for n, s in enumerate(statuses)
    ]
    app = make_app()
    async with app.run_test(size=(160, 60)) as pilot:
        await ready(pilot)
        await show(pilot, "activity")
        text = screen_text(app)
    for word in ("○ queued", "● running", "✓ done", "✗ failed", "■ cancelled", "✗ timed out"):
        assert word in text, word


# ─────────────────────────────── the Live tab (S67-28) ───────────────────────────────


def drawn(app: Any) -> bool:
    """The Live tab's pane has read its workflow and drawn it."""
    from tranibor_cli.live_app import LiveFlowPane

    found = app.query(LiveFlowPane)
    return bool(found) and found.first().drawing is not None


def flow(app: Any) -> Any:
    from tranibor_cli.live_app import LiveFlowPane

    return app.query_one(LiveFlowPane)


def flow_lines(app: Any) -> str:
    return "\n".join(line.plain for line in flow(app).drawing.lines)


async def test_the_live_tab_draws_the_flow_of_the_first_project_with_the_widget_of_tranibor_live(
    platform: Platform,
) -> None:
    from tranibor_cli import live_app

    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "live")
        await until(pilot, lambda: drawn(app), "the live flow")
        drawing = flow_lines(app)
        text = screen_text(app)
        assert type(flow(app)) is live_app.LiveFlowPane
        assert flow(app).project["slug"] == "billing-api" and flow(app).workflow == "delivery"
        assert "Triage" in drawing and "Implement" in drawing and "Done" in drawing
        assert "FIN-12" in drawing and "FIN-9" in drawing
        assert "Billing API" in text and "delivery" in text
        assert "billing-api" in " ".join(platform.flow_reads)
        assert app.focused is flow(app)


async def test_the_live_tab_draws_the_project_under_the_projects_cursor(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "projects")
        await until(pilot, lambda: "Docs site" in screen_text(app), "the projects")
        await pilot.press("down")
        await pilot.pause()
        await show(pilot, "live")
        await until(pilot, lambda: drawn(app), "the live flow")
        assert flow(app).project["slug"] == "docs-site"
        assert "FIN-12" not in flow_lines(app)


async def test_the_context_pane_follows_the_token_and_names_a_failure_by_its_reason(
    platform: Platform,
) -> None:
    failure = {"reason": "budget", "summary": "The run spent its budget at the 31st call."}
    platform.hold = [
        (
            "activity.upsert",
            _entry(
                "run-bad", status="failed", ended_at=_iso(NOW), project_slug="billing-api", failure=failure
            ),
        )
    ]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "live")
        await until(pilot, lambda: drawn(app), "the live flow")
        seen: dict[str, str] = {}
        for _ in range(3):
            await pilot.pause(0.1)
            seen[str(flow(app).selected)] = " ".join(pane(app).split())
            await pilot.press("right")
        assert len(seen) == 2  # two tokens, the pane followed each
        failed = next(body for body in seen.values() if "budget spent" in body)
        assert "31st call" in failed and "FIN-12" in failed
        other = next(body for body in seen.values() if "budget spent" not in body)
        assert "FIN-9" in other and "31st call" not in other


async def test_leaving_the_live_tab_closes_its_stream_and_coming_back_reads_it_again(
    platform: Platform,
) -> None:
    from tranibor_cli.live_app import LiveFlowPane

    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "live")
        await until(pilot, lambda: drawn(app), "the live flow")
        await show(pilot, "activity")
        await until(pilot, lambda: not app.query(LiveFlowPane), "the pane closed")
        reads = len(platform.flow_reads)
        await show(pilot, "live")
        await until(pilot, lambda: drawn(app), "the live flow again")
        assert len(platform.flow_reads) > reads


async def test_an_unreadable_workflow_is_said_in_the_tab_and_the_workspace_goes_on(
    platform: Platform,
) -> None:
    platform.workflows_status = 403
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "live")
        await until(pilot, lambda: "Billing API" in screen_text(app), "the problem said")
        assert not app.query("#flow-pane")
        await show(pilot, "activity")
        assert "FIN-12" in screen_text(app)


async def test_no_project_to_show_is_said(platform: Platform) -> None:
    platform.projects = []
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "live")
        await until(pilot, lambda: "No project to show" in screen_text(app), "the note")


# ───────────────────────── failures and decisions in one line (S67-22) ─────────────────────────

BUDGET_BODY = (
    '{"error": {"message": "Budget has been exceeded! Current cost: 10.2, Max budget: 10.0",'
    ' "type": "budget_exceeded", "param": null, "code": "400"}}'
)


@pytest.mark.parametrize(
    ("reason", "word"),
    [
        ("loop", "loop"),
        ("budget", "budget spent"),
        ("max_turns", "too many tool calls"),
        ("timeout", "timed out"),
        ("gateway", "gateway refused"),
    ],
)
async def test_a_failed_run_prints_its_reason_as_a_word_and_its_summary_in_the_pane(
    platform: Platform, reason: str, word: str
) -> None:
    failure = {"reason": reason, "summary": "The run stopped at the 31st call."}
    platform.finished = [_entry("run-bad", status="failed", ended_at=_iso(NOW), failure=failure)]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "failed")
        await until(
            pilot, lambda: "The run stopped at the 31st call." in pane(app), "the summary in the pane"
        )
        tree = "\n".join(line.partition("│")[0] for line in screen_text(app).splitlines())
        assert "✗ failed" in tree and f"· {word}" in tree
        assert "The run stopped" not in tree
        assert word in pane(app)


async def test_a_provider_error_body_never_reaches_a_list(platform: Platform) -> None:
    failure = {"reason": BUDGET_BODY, "summary": "Budget exceeded."}
    platform.finished = [_entry("run-bad", status="failed", ended_at=_iso(NOW), failure=failure)]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "activity")
        text = screen_text(app)
    assert "✗ failed" in text and "{" not in text and "budget_exceeded" not in text


async def test_a_long_decision_title_is_one_line_and_whole_in_the_pane(platform: Platform) -> None:
    title = "Merge the release train\nit carries the ledger fix and 14 other changes " + "x" * 200
    platform.pending([{**_pending_action(), "what": title}])
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: bool(app.pending), "the decisions")
        await show(pilot, "decisions")
        rows = [line.partition("│")[0] for line in screen_text(app).splitlines()]
        assert sum("Merge the release train" in row for row in rows) == 1
        assert not any("ledger fix" in row for row in rows)
        assert "ledger fix" in pane(app)


async def test_a_decision_whose_title_starts_with_a_blank_line_is_not_a_blank_row(platform: Platform) -> None:
    platform.pending([{**_pending_action(), "what": "\n\nMerge the release train"}])
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: bool(app.pending), "the decisions")
        await show(pilot, "decisions")
        rows = [line.partition("│")[0] for line in screen_text(app).splitlines()]
        assert any("Merge the release train" in row for row in rows)


# ─────────────────────────────── the tabs (S67-21) ───────────────────────────────


async def test_digits_tab_and_shift_tab_move_between_the_tabs(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        assert app.current_view == "conversation"
        await pilot.press("tab")
        assert app.current_view == "activity"
        await pilot.press("shift+tab", "shift+tab")
        assert app.current_view == "live", "the tabs wrap around"
        await pilot.press("tab")
        assert app.current_view == "conversation"
        app.query_one("#tree").focus()
        await pilot.press("4")
        assert app.current_view == "decisions"
        await pilot.press("2")
        assert app.current_view == "activity"


async def test_a_digit_typed_in_the_composer_is_a_character_not_a_tab(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press("3", "4")
        assert app.current_view == "conversation"
        assert app.query_one("#prompt").value == "34"


async def test_a_tab_is_chosen_with_a_click_on_its_name(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        row = next(
            line for line in screen_text(app).splitlines() if "3 Projects" in line or "3  Projects" in line
        )
        await pilot.click("#tabs", offset=(row.index("Artefacts") + 2, 0))
        assert app.current_view == "artefacts"


async def test_the_tab_keys_do_nothing_over_a_dialog(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await pilot.press("x")
        await pilot.pause()
        assert "Stop run" in screen_text(app)
        await pilot.press("tab")
        assert app.current_view == "activity", "Tab moves the dialog's focus, not the workspace's tab"
        assert "Stop run" in screen_text(app)


async def test_the_header_counts_what_runs_and_what_waits(platform: Platform) -> None:
    platform.pending([_pending_action(), _pending_proposal()])
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: bool(app.pending), "the decisions")
        head = screen_text(app).splitlines()[1]
    assert "acme" in head and "finance" not in head, (
        "no assistant is in the header before a discussion has one"
    )
    assert "1 running" in head and "2 waiting for you" in head and "$1.23 today" in head


async def test_the_composer_is_one_line_with_the_cost_of_the_turn_at_its_right(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press(*"How is the close?", "enter")
        await until(pilot, lambda: "$0.0125" in str(app.query_one("#cost").render()), "the cost")
        line = next(line for line in screen_text(app).splitlines() if "›" in line)
    main = line.split("│")[0]
    assert main.strip().startswith("›") and main.rstrip().endswith("$0.0125")


async def test_the_context_pane_follows_the_selection(platform: Platform) -> None:
    platform.in_flight = [_entry(RUN), _entry("run-queued-0001", status="queued", work_item_key="FIN-13")]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await until(pilot, lambda: "run-a1b2c3d4" in pane(app), "the run in the pane")
        body = pane(app)
        assert "FIN-12" in body and "coder" in body
        await put_cursor_on(pilot, "FIN-13")
        await pilot.pause()
        assert pane(app) != body and "run-a1b2c3d4" not in pane(app)


async def test_the_decisions_context_shows_what_the_highlighted_one_is(platform: Platform) -> None:
    platform.pending([_pending_action(), _pending_proposal()])
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: bool(app.pending), "the decisions")
        await show(pilot, "decisions")
        first = pane(app)
        await pilot.press("down")
        await pilot.pause()
        assert pane(app) != first


@pytest.mark.parametrize(("columns", "shown"), [(160, True), (120, True), (119, False), (80, False)])
async def test_the_context_pane_folds_below_120_columns(
    platform: Platform, columns: int, shown: bool
) -> None:
    app = make_app()
    async with app.run_test(size=(columns, 40)) as pilot:
        await ready(pilot)
        await pilot.pause()
        assert app.query_one("#context").display is shown


# ───────────────────────────────────── a turn ─────────────────────────────────────


async def test_a_turn_is_sent_streamed_and_its_writes_are_listed(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        platform.pending([_pending_proposal()])
        await pilot.press(*"How is the close?", "enter")
        await until(pilot, lambda: "✓ 1200 in / 80 out" in screen_text(app), "the end of the turn")
        text = screen_text(app)
        await show(pilot, "decisions")
        decisions = screen_text(app)
    assert platform.resolved.call_count == 1, "the conversation is opened at the first message"
    assert platform.opened.call_count == 0, "no assistant is named: the platform resolves it"
    assert json.loads(platform.resolved.calls.last.request.content) == {"org": "acme", "reuse": "latest_open"}
    assert platform.sent_turns == [
        {"input": "How is the close?", "stream": True, "events": ["steps", "sources"]}
    ]
    assert "Hello, Quarter close is on track." in text and "you" in text
    assert "$0.0125" in text and re.search(r"4 +Decisions +1", text)
    assert "Create the ticket FIN-12" in decisions and "write proposed by an assistant" in decisions


async def test_escape_closes_the_stream_so_the_platform_cancels_the_turn(platform: Platform) -> None:
    closed = asyncio.Event()

    async def endless() -> AsyncIterator[bytes]:
        try:
            yield _sse(_delta("Thinking about it"))[:].encode()
            await asyncio.sleep(3600)
        finally:
            closed.set()  # httpx closed the response: the connection is gone, the server cancels (S63-04b)

    platform.turn(endless())
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press(*"Take your time", "enter")
        await until(pilot, lambda: "Thinking about it" in screen_text(app), "the first delta")
        assert not closed.is_set()
        await pilot.press("escape")
        await asyncio.wait_for(closed.wait(), 5)
        await until(pilot, lambda: not app._turn_running, "the turn ended")
        text = screen_text(app)
    assert "you cancelled the turn" in text and "Thinking about it" in text


async def test_a_refused_turn_is_said_not_swallowed(platform: Platform) -> None:
    platform.turn(_sse(("error", {"status": 429, "detail": "the conversation's cap is reached"})))
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press(*"hello", "enter")
        await until(pilot, lambda: "cap is reached" in screen_text(app), "the refusal")


async def test_several_ready_assistants_force_no_choice_before_a_turn(platform: Platform) -> None:
    platform.assistants(
        [
            {"org": "acme", "slug": "finance", "name": "Finance", "status": "ready"},
            {"org": "acme", "slug": "legal", "name": "Legal", "status": "ready"},
        ]
    )
    platform.turn(_sse(_delta("Done."), ("response.completed", COMPLETED)))
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        assert "the platform picks the assistant" in screen_text(app)
        await pilot.press(*"hello", "enter")
        await until(pilot, lambda: bool(platform.sent_turns), "the turn, with no choice asked first")
        assert "Assistants ready for you" not in screen_text(app)
    assert platform.resolved.call_count == 1 and platform.opened.call_count == 0


async def test_an_assistant_the_person_names_is_still_used(platform: Platform) -> None:
    platform.turn(_sse(_delta("Done."), ("response.completed", COMPLETED)))
    app = make_app(assistant="finance")
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press(*"hello", "enter")
        await until(pilot, lambda: bool(platform.sent_turns), "the turn")
    assert platform.opened.call_count == 1 and platform.resolved.call_count == 0


async def _open_item(pilot: Any) -> None:
    await _palette(pilot, "billing")
    await pilot.press("enter")
    await until(pilot, lambda: "FIN-9" in screen_text(pilot.app), "the project's items")
    await _palette(pilot, "fin9")
    await pilot.press("enter")
    await until(pilot, lambda: pilot.app.depth == 2, "the item's runs")


async def test_the_discussion_follows_the_projects_selection(platform: Platform) -> None:
    about_item = _summary(
        id=CID,
        title="About FIN-9",
        scope_kind="work_item",
        scope_ref="FIN-9",
        scope_name="FIN-9",
    )
    platform.messages = [{"role": "user", "content": "Why is it blocked?"}]
    platform.discussions[("work_item", "FIN-9")] = [about_item]
    platform.discussions[("project", "acme:billing-api")] = []
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: app.projects is not None, "the projects")
        await _palette(pilot, "billing")
        await pilot.press("enter")
        await until(pilot, lambda: app.depth == 1, "the project open")
        await until(pilot, lambda: app._focus == {"kind": "project", "ref": "acme:billing-api"}, "the focus")
        await show(pilot, "conversation")
        await until(
            pilot,
            lambda: "New discussion about acme:billing-api" in screen_text(app),
            "a new project discussion",
        )
        assert app.conversation_id is None
        await show(pilot, "projects")
        await _palette(pilot, "fin9")
        await pilot.press("enter")
        await until(pilot, lambda: app.conversation_id == CID, "the item's latest discussion")
        assert {"scope_kind": "work_item", "scope_ref": "FIN-9"}.items() <= platform.list_queries[-1].items()
        await show(pilot, "conversation")
        assert "Why is it blocked?" in screen_text(app)
        app.projects_up()
        await until(
            pilot, lambda: app._focus == {"kind": "project", "ref": "acme:billing-api"}, "back to the project"
        )
        await until(pilot, lambda: app.conversation_id is None, "the project's discussion, none yet")


async def test_the_first_message_opens_the_discussion_about_the_selection(platform: Platform) -> None:
    platform.turn(_sse(_delta("Done."), ("response.completed", COMPLETED)))
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: app.projects is not None, "the projects")
        await _open_item(pilot)
        await until(pilot, lambda: app._focus is not None and app.conversation_id is None, "the focus read")
        await show(pilot, "conversation")
        await pilot.press(*"why?", "enter")
        await until(pilot, lambda: bool(platform.sent_turns), "the turn")
    assert json.loads(platform.resolved.calls.last.request.content) == {
        "org": "acme",
        "about": {"kind": "work_item", "ref": "FIN-9"},
        "reuse": "latest_open",
    }


async def test_a_new_discussion_asked_for_with_ctrl_n_is_not_the_reused_one(platform: Platform) -> None:
    platform.turn(_sse(_delta("Done."), ("response.completed", COMPLETED)))
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press("ctrl+n")
        await pilot.press(*"hello", "enter")
        await until(pilot, lambda: bool(platform.sent_turns), "the turn")
    assert json.loads(platform.resolved.calls.last.request.content) == {"org": "acme"}


async def test_model_rides_on_the_opening_of_the_discussion(platform: Platform) -> None:
    """S63-92, ADR 0264: `tranibor chat --model` sets the model of the discussion it opens or reuses, on
    `POST /me/conversations`; `--model default` sends `null`, which goes back to the assistant's."""
    for typed, expected in (("platform/strong", "platform/strong"), ("default", None)):
        platform.sent_turns.clear()
        app = make_app(model=typed)
        async with app.run_test(size=(160, 40)) as pilot:
            await ready(pilot)
            await pilot.press(*"hello", "enter")
            await until(pilot, lambda: bool(platform.sent_turns), "the turn")
        asked = json.loads(platform.resolved.calls.last.request.content)
        assert asked == {"org": "acme", "reuse": "latest_open", "model": expected}
        platform.contract("MyConversationOpen", asked)
        assert "model" not in platform.sent_turns[0], "the opening carried it: the message does not repeat it"


async def test_model_rides_on_the_first_message_of_a_discussion_whose_opening_cannot_carry_it(
    platform: Platform,
) -> None:
    """An assistant named (`--assistant`) opens on a route without `model`, and `--conversation` opens
    nothing: the first message carries `--model`, the next ones do not."""
    for kwargs in ({"assistant": "finance"}, {"conversation": CID}):
        platform.sent_turns.clear()
        app = make_app(model="platform/strong", **kwargs)
        async with app.run_test(size=(160, 40)) as pilot:
            await ready(pilot)
            await _type_in_composer(pilot, "hello")
            await until(pilot, lambda: bool(platform.sent_turns), "the turn")
            await until(pilot, lambda: not pilot.app._turn_running, "the end of the turn")
            await _type_in_composer(pilot, "and again?")
            await until(pilot, lambda: len(platform.sent_turns) == 2, "the second turn")
        first, second = platform.sent_turns
        assert first["model"] == "platform/strong", kwargs
        platform.contract("ConversationMessageCreate", first)
        assert "model" not in second, "the choice is the discussion's: it is sent once"
    assert "model" not in json.loads(platform.opened.calls.last.request.content)


def test_chat_hands_its_model_to_the_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_cli import chat, workspace
    from tranibor_cli.main import app

    handed: list[dict[str, Any]] = []
    monkeypatch.setattr(chat, "interactive", lambda: True)
    monkeypatch.setattr(workspace, "run", lambda *args, **kwargs: handed.append(kwargs))
    result = CliRunner().invoke(app, ["chat", "--model", "platform/strong"])
    assert result.exit_code == 0, result.output
    assert handed and handed[0]["model"] == "platform/strong"


async def test_steps_are_dim_lines_and_sources_are_numbered(platform: Platform) -> None:
    step = {"id": "step_1", "kind": "read", "label": "Reading FIN-9", "state": "started"}
    platform.turn(
        _sse(
            ("step", step),
            ("step", step | {"label": "Read FIN-9", "state": "done"}),
            (
                "source",
                {
                    "n": 1,
                    "kind": "work_item",
                    "title": "FIN-9",
                    "url": "/x",
                    "read_at": "2026-11-16T09:30:00Z",
                },
            ),
            _delta("It waits on review [1]."),
            ("response.completed", COMPLETED),
        )
    )
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press(*"why?", "enter")
        await until(pilot, lambda: "✓ 1200 in / 80 out" in screen_text(app), "the end of the turn")
        text = screen_text(app)
        assert "· Read FIN-9" in text and "Reading FIN-9" not in text, "a step's end replaces its start"
        assert "[1] FIN-9 · work item" in text and text.index("· Read FIN-9") < text.index(
            "It waits on review"
        )
    assert platform.sent_turns[0]["events"] == ["steps", "sources"]


async def test_a_resumed_discussion_shows_its_steps_and_sources(platform: Platform) -> None:
    platform.messages = [
        {"role": "user", "content": "Where are we?"},
        {
            "role": "assistant",
            "content": "Two tasks are left [1].",
            "steps": [{"id": "step_1", "kind": "read", "label": "Read FIN-9", "state": "done"}],
            "sources": [
                {
                    "n": 1,
                    "kind": "work_item",
                    "title": "FIN-9",
                    "url": "/x",
                    "read_at": "2026-11-16T09:30:00Z",
                }
            ],
        },
    ]
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await until(pilot, lambda: "Two tasks are left" in screen_text(app), "the messages")
        assert "· Read FIN-9" in screen_text(app) and "[1] FIN-9 · work item" in screen_text(app)


async def test_a_platform_note_is_a_dim_line_nobody_said(platform: Platform) -> None:
    """S63-65: a note (a work item the discussion started moved) is the platform's, not the assistant's: no
    speaker beside it, dim, and its text as written (not read as Markdown)."""
    note = "FIN-9 moved to **Waiting for Legal** [Open]"
    platform.messages = [
        {"role": "user", "content": "Where are we?"},
        {"role": "assistant", "content": "Two tasks are left."},
        {"role": "note", "content": note},
    ]
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await until(pilot, lambda: "FIN-9 moved to" in screen_text(app), "the note")
        lines = screen_text(app).splitlines()
        (shown,) = [line for line in lines if "FIN-9 moved to" in line]
        assert note in shown, "the text as written, the asterisks kept"
        assert "finance" not in shown and shown[: shown.index("FIN-9")].strip() == "", "no speaker"
        assert any("finance" in line and "Two tasks are left" in line for line in lines)
    grid = app._message("note", note)
    (cell,) = list(grid.columns[1].cells)
    assert isinstance(cell, Text) and "dim" in str(cell.style)


async def test_q_closes_the_discussion_list(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press("ctrl+o")
        await pilot.pause()
        assert "Your conversations" in screen_text(app)
        await pilot.press("q")
        await pilot.pause()
        assert "Your conversations" not in screen_text(app)


async def test_a_conversation_is_resumed_from_the_list(platform: Platform) -> None:
    platform.messages = [
        {"role": "user", "content": "Where are we?"},
        {"role": "assistant", "content": "Two tasks are left."},
    ]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press("ctrl+o")
        await pilot.pause()
        assert "Your conversations" in screen_text(app) and "Hiring plan" in screen_text(app)
        await pilot.press("enter")
        await until(pilot, lambda: "Two tasks are left." in screen_text(app), "the resumed messages")
        assert app.conversation_id == CID
        await pilot.press(*"and then?", "enter")
        await until(pilot, lambda: bool(platform.sent_turns), "the next turn")
    assert platform.opened.call_count == 0, "a resumed conversation is continued, not reopened"


# ───────────────────────────────────── a stop ─────────────────────────────────────


async def test_a_stop_always_asks_for_a_reason(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await pilot.press("x")
        await pilot.pause()
        assert "Stop run run-a1b2c3d4" in screen_text(app) and "FIN-12" in screen_text(app)
        await pilot.press("enter")  # no reason
        await pilot.pause()
        assert "a stop needs a reason" in screen_text(app)
        assert platform.stops == []
        await pilot.press(*"wrong branch", "enter")
        await until(pilot, lambda: bool(platform.stops), "the stop")
    assert platform.stops == [(f"/api/v1/runs/{RUN}/cancel", {"reason": "wrong branch"})]


async def test_escape_in_the_stop_dialog_keeps_the_run_running(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await pilot.press("x", *"x", "escape")
        await pilot.pause()
        assert "Stop run" not in screen_text(app)
    assert platform.stops == []


async def test_a_work_item_is_stopped_with_the_stop_action_and_a_reason(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "FIN-12")
        await pilot.press("x", *"scope changed", "enter")
        await until(pilot, lambda: bool(platform.stops), "the stop")
    assert platform.stops == [
        ("/api/v1/work-items/wi-12/actions", {"action": "stop", "reason": "scope changed"})
    ]


async def test_a_run_the_person_may_not_stop_opens_no_dialog(platform: Platform) -> None:
    platform.in_flight = [_entry(RUN, can_stop=False)]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await pilot.press("x")
        await pilot.pause()
        assert "Stop run" not in screen_text(app)


# ───────────────────────────────────── a relaunch (S67-30) ─────────────────────────────────────

BAD = "run-bad00001"


def _failed_run(**changes: Any) -> dict[str, Any]:
    return (
        _entry(
            BAD,
            status="failed",
            ended_at=_iso(NOW),
            can_stop=False,
            stage_role="review",
            failure={"reason": "budget", "summary": "The run spent its budget."},
        )
        | changes
    )


def _relaunches(platform: Platform) -> list[tuple[str, Any]]:
    return [stop for stop in platform.stops if stop[1].get("action") == "rerun_stage"]


async def test_r_relaunches_a_failed_run_through_the_work_item_action_with_its_reason(
    platform: Platform,
) -> None:
    platform.in_flight, platform.finished = [], [_failed_run()]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "review")
        await pilot.press("r")
        await pilot.pause()
        assert "Relaunch run run-bad00001" in screen_text(app) and "FIN-12" in screen_text(app)
        await pilot.press("enter")  # no reason
        await pilot.pause()
        assert "a relaunch needs a reason" in screen_text(app)
        assert platform.stops == []
        await pilot.press(*"budget topped up", "enter")
        await until(pilot, lambda: bool(platform.stops), "the relaunch")
    assert platform.stops == [
        (
            "/api/v1/work-items/wi-12/actions",
            {"action": "rerun_stage", "reason": "budget topped up", "run_id": BAD},
        )
    ]


async def test_escape_in_the_relaunch_dialog_relaunches_nothing(platform: Platform) -> None:
    platform.in_flight, platform.finished = [], [_failed_run()]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "review")
        await pilot.press("r", *"x", "escape")
        await pilot.pause()
        assert "Relaunch run" not in screen_text(app)
    assert platform.stops == []


async def test_a_cancelled_run_is_relaunched_too(platform: Platform) -> None:
    platform.in_flight, platform.finished = [], [_failed_run(status="cancelled", failure=None)]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "review")
        await pilot.press("r", *"again", "enter")
        await until(pilot, lambda: bool(platform.stops), "the relaunch")
    assert _relaunches(platform)


async def test_a_work_item_whose_last_run_failed_is_relaunched_without_a_run_id(platform: Platform) -> None:
    platform.in_flight, platform.finished = [], [_failed_run()]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "FIN-12")
        await pilot.press("r", *"again", "enter")
        await until(pilot, lambda: bool(platform.stops), "the relaunch")
    assert platform.stops == [
        ("/api/v1/work-items/wi-12/actions", {"action": "rerun_stage", "reason": "again"})
    ]


async def test_a_running_run_has_no_relaunch_key_and_no_footer_entry(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await pilot.press("r")
        await pilot.pause()
        assert "Relaunch" not in screen_text(app)
        assert "x stops it" in screen_text(app)
    assert platform.stops == []


async def test_a_succeeded_run_is_not_relaunched(platform: Platform) -> None:
    platform.in_flight = []
    platform.finished = [_entry(RUN, status="succeeded", ended_at=_iso(NOW), can_stop=False)]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await pilot.press("r")
        await pilot.pause()
        assert "Relaunch" not in screen_text(app)
    assert platform.stops == []


async def test_the_footer_shows_relaunch_only_on_what_can_be_relaunched(platform: Platform) -> None:
    platform.finished = [_failed_run(work_item_id="wi-4", work_item_key="OPS-4")]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        footer = lambda: screen_text(app).splitlines()[-1]  # noqa: E731
        await put_cursor_on(pilot, "review")
        await pilot.pause(0.2)
        assert "r Relaunch (asks why)" in footer()
        assert "r relaunches it" in pane(app)
        await put_cursor_on(pilot, "implement")  # still running
        await pilot.pause(0.2)
        assert "Relaunch" not in footer() and "x Stop (asks why)" in footer()


async def test_the_palette_relaunch_command_does_the_same_as_the_key(platform: Platform) -> None:
    platform.in_flight, platform.finished = [], [_failed_run()]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "review")
        await show(pilot, "decisions")
        await _palette(pilot, "relaunch")
        assert re.search(r"Relaunch the selected failed run or item\s+r", screen_text(app))
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_view == "activity"
        assert "Relaunch run run-bad00001" in screen_text(app)
        await pilot.press(*"budget topped up", "enter")
        await until(pilot, lambda: bool(platform.stops), "the relaunch")
    assert platform.stops == [
        (
            "/api/v1/work-items/wi-12/actions",
            {"action": "rerun_stage", "reason": "budget topped up", "run_id": BAD},
        )
    ]


async def test_the_palette_relaunch_command_says_what_it_needs_on_a_running_run(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await _palette(pilot, "relaunch")
        await pilot.press("enter")
        await pilot.pause()
        assert "Relaunch run" not in screen_text(app)
        assert any("failed or cancelled" in n.message for n in app._notifications)
    assert platform.stops == []


async def test_a_refused_relaunch_says_why(platform: Platform) -> None:
    platform.in_flight, platform.finished = [], [_failed_run()]
    platform.router.post(f"{V1}/work-items/wi-12/actions").mock(
        return_value=Response(409, json={"title": "Conflict", "detail": "the work item's budget is spent"})
    )
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "review")
        await pilot.press("r", *"again", "enter")
        await until(
            pilot, lambda: any("could not relaunch" in (n.title or "") for n in app._notifications), "refusal"
        )


# ─────────────────────── an expanded run node (S67-14, ADR 0154 §2, §5) ───────────────────────


async def expand_run(pilot: Any, text: str = "implement") -> None:
    """Open the run whose line reads `text`. A read that lands rebuilds the tree and puts the cursor back
    only after the next refresh, so Enter could toggle the previous run instead: press it only once the
    cursor is on the run, and check the run is open."""
    from tranibor_cli.workspace import FlightTree

    for _ in range(20):
        await put_cursor_on(pilot, text)
        target = node_with(pilot.app, text)
        if target.is_expanded:
            return
        if pilot.app.query_one(FlightTree).cursor_node is not target:
            continue
        await pilot.press("enter")
        await pilot.pause()
        if node_with(pilot.app, text).is_expanded:
            return
    raise AssertionError(f"could not open the run {text!r}")


def lines_of(app: Any) -> list[str]:
    return [line.rstrip() for line in screen_text(app).splitlines()]


async def test_an_expanded_run_shows_its_plan_its_tool_calls_its_context_and_its_sub_agents(
    platform: Platform,
) -> None:
    platform.agent_nodes = [
        _agent_node(RUN, None, "agent", tool_calls=3),
        _agent_node("toolu_a", RUN, "subagent", tool_calls=2),
        _agent_node("toolu_b", "toolu_a", "subagent", tool="Task", tool_calls=1, status="completed"),
    ]
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        assert platform.asked == [], "a collapsed run is not read"
        await expand_run(pilot)
        await until(pilot, lambda: "Plan  1/2 done" in screen_text(app), "the plan")
        lines = lines_of(app)
    text = "\n".join(lines)
    assert "✓ Read the totals code" in text and "● Run the tests" in text
    assert "Steps  3 tool calls · 2 finished" in text
    assert re.search(r"✓ done\s+2s\s+read\s+Read src/invoices/total\.py", text), text
    assert re.search(r"✗ failed\s+5s\s+execute\s+`make test`", text), text
    assert re.search(r"● running\s+12s\s+execute\s+`make test` again", text), text
    assert "Context: not measured" in text
    first = next(n for n, line in enumerate(lines) if "sub-agent Agent · 2 tool calls" in line)
    second = next(n for n, line in enumerate(lines) if "sub-agent Task · 1 tool call" in line)
    assert second == first + 1

    def indent(n: int) -> int:
        found = re.search(r"[●✓] \w+ +sub-agent", lines[n])
        assert found, lines[n]
        return found.start()

    assert indent(second) > indent(first)


async def test_an_expanded_run_shows_the_context_when_it_is_measured(platform: Platform) -> None:
    platform.breakdown = {
        "call": 7,
        "at": _iso(NOW),
        "model": "anthropic/sonnet-4.5",
        "prompt_tokens": 40_000,
        "max_input_tokens": 200_000,
        "sections": {"system": 4_000, "messages": 36_000},
    }
    platform.contract(
        "RunContext",
        {"run_id": RUN, "measurable": True, "backend": "x", "latest": platform.breakdown, "series": []},
    )
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: "Context: call 7" in screen_text(app), "the context")
        assert "Context: call 7 · sonnet-4.5 · 40.0k of 200.0k (20%)" in screen_text(app)
        assert "not measured" not in screen_text(app)


async def test_an_open_run_is_read_incrementally_while_it_runs(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: "Steps  3 tool calls" in screen_text(app), "the first read")
        platform.add_events(_update("toolu_03", "completed"), _call("toolu_04", "Edit total.py", "edit"))
        await until(pilot, lambda: "Edit total.py" in screen_text(app), "the later events")
        asked = platform.asked_events()
        assert "Steps  4 tool calls · 3 finished" in screen_text(app)
    assert asked[0] == "0" and "6" in asked, asked  # then only what is after the last event read
    assert asked.count("0") == 1, asked


async def test_collapsing_a_run_stops_reading_it(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: "Steps  3 tool calls" in screen_text(app), "the first read")
        await pilot.press("enter")  # collapse
        await pilot.pause(0.1)
        asked = len(platform.asked)
        await pilot.pause(0.5)  # ten poll periods
        assert len(platform.asked) == asked, "a collapsed run is still being read"
        assert "Steps  3 tool calls" not in screen_text(app)
        await pilot.press("enter")  # open again: it resumes after the last event, not from zero
        await until(pilot, lambda: len(platform.asked) > asked, "reading again")
        assert platform.asked_events()[-1] == "6"


async def test_a_run_that_has_ended_is_read_once(platform: Platform) -> None:
    platform.in_flight = []
    platform.finished = [_entry(RUN, status="succeeded", ended_at=_iso(NOW))]
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: "Steps  3 tool calls" in screen_text(app), "the read")
        await pilot.pause(0.5)
        assert platform.asked_events() == ["0"]


async def test_a_run_stays_open_when_it_moves_to_the_ended_part(platform: Platform) -> None:
    from tranibor_cli.activity import Board

    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: "Steps  3 tool calls" in screen_text(app), "the read")
        platform.in_flight, platform.finished = [], [_entry(RUN, status="succeeded", ended_at=_iso(NOW))]
        app.board = Board.of({"in_flight": [], "finished": platform.finished})
        app.redraw()
        await pilot.pause(0.2)
        assert "Steps  3 tool calls" in screen_text(app)


def _several_runs(platform: Platform, count: int) -> list[str]:
    """`count` runs in flight, each on its own work item and with a journal of its own."""
    ids = [f"run-{n:02d}" for n in range(1, count + 1)]
    platform.in_flight = [
        _entry(run_id, work_item_id=f"wi-{n}", work_item_key=f"FIN-{100 + n}", stage_role=f"stage{n:02d}")
        for n, run_id in enumerate(ids, start=1)
    ]
    for n, run_id in enumerate(ids, start=1):
        platform.journals[run_id] = [
            _event(1, _call(f"{run_id}-a", f"Read file{n:02d}.py", "read", "completed"), 20),
            _event(2, _call(f"{run_id}-b", f"Edit file{n:02d}.py", "edit", "in_progress"), 10),
        ]
    return ids


async def test_several_open_runs_each_show_their_own_journal(platform: Platform) -> None:
    ids = _several_runs(platform, 3)
    app = make_app()
    async with app.run_test(size=(160, 80)) as pilot:
        await ready(pilot)
        for n in (1, 2, 3):
            await expand_run(pilot, f"stage{n:02d}")
        # Several runs read a few at a time: on a loaded CI runner the default 5 s was not enough.
        loaded = lambda: all(app._details.get(r) and app._details[r].loaded for r in ids)  # noqa: E731
        await until(pilot, loaded, "reads", tries=400)
        await until(pilot, lambda: "Edit file03.py" in screen_text(app), "the third journal")
        text = screen_text(app)
    for n in (1, 2, 3):
        assert f"Read file{n:02d}.py" in text and f"Edit file{n:02d}.py" in text, text
    # Each node holds its own calls: three runs, six calls, none counted twice or under another run.
    assert text.count("Steps  2 tool calls · 1 finished") == 3, text
    assert text.index("stage01") < text.index("file01.py") < text.index("stage02") < text.index("file02.py")


RECORDED_RUNS = Path(__file__).parent / "fixtures" / "dev-opencode-runs.json"


async def test_several_open_runs_each_show_their_own_recorded_journal(platform: Platform) -> None:
    """Three runs of a real instance (opencode, recorded), open together, each on the journal it served:
    the count of calls in each node is the one the server's own `/runs/{id}/agents` gave for that run."""
    recording = json.loads(RECORDED_RUNS.read_text())
    assert recording["source"].startswith("RECORDED")
    runs = recording["runs"]
    platform.in_flight = [
        _entry(
            run["run_id"], work_item_id=f"wi-{n}", work_item_key=f"FIN-{100 + n}", stage_role=f"stage{n:02d}"
        )
        for n, run in enumerate(runs, start=1)
    ]
    for run in runs:
        platform.journals[run["run_id"]] = run["events"]
    expected = [run["agents"][0]["tool_calls"] for run in runs]
    assert expected == [16, 9, 6]
    app = make_app()
    async with app.run_test(size=(160, 120)) as pilot:
        await ready(pilot)
        for n in (1, 2, 3):
            await expand_run(pilot, f"stage{n:02d}")
        ids = [run["run_id"] for run in runs]
        # Several runs read a few at a time: on a loaded CI runner the default 5 s was not enough.
        loaded = lambda: all(app._details.get(r) and app._details[r].loaded for r in ids)  # noqa: E731
        await until(pilot, loaded, "reads", tries=400)
        await pilot.pause(0.3)
        text = screen_text(app)
    for count in expected:
        assert f"Steps  {count} tool calls" in text, text


async def test_many_open_runs_are_read_a_few_at_a_time_and_all_of_them_are_read(
    platform: Platform, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Twenty runs open must not leave sixty requests together: at most `RUN_READERS` rounds are in flight,
    and every run is still read."""
    import asyncio

    from tranibor_cli import workspace

    ids = _several_runs(platform, 10)
    in_flight = peak = 0
    real = workspace.Workspace.read_run

    async def slow(self: Any, run_id: str, detail: Any) -> None:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            await asyncio.sleep(0.15)
            await real(self, run_id, detail)
        finally:
            in_flight -= 1

    monkeypatch.setattr(workspace.Workspace, "read_run", slow)
    app = make_app()
    async with app.run_test(size=(160, 80)) as pilot:
        await ready(pilot)
        for n in range(1, 11):
            await expand_run(pilot, f"stage{n:02d}")
        # Several runs read a few at a time: on a loaded CI runner the default 5 s was not enough.
        loaded = lambda: all(app._details.get(r) and app._details[r].loaded for r in ids)  # noqa: E731
        await until(pilot, loaded, "reads", tries=400)
    assert peak == workspace.RUN_READERS, f"{peak} rounds at once"


async def test_a_rebuilt_tree_keeps_the_cursor_on_its_run_and_enter_opens_it(platform: Platform) -> None:
    """A read that lands rebuilds the tree, and the lines above the selected run change: the cursor stays
    on that run at once, so an Enter pressed before the next refresh opens it and closes no other run."""
    from tranibor_cli.workspace import FlightTree

    ids = _several_runs(platform, 3)
    app = make_app()
    async with app.run_test(size=(160, 80)) as pilot:
        await ready(pilot)
        await expand_run(pilot, "stage01")
        await until(pilot, lambda: bool(app._details.get(ids[0]) and app._details[ids[0]].loaded), "read")
        await until(pilot, lambda: "Edit file01.py" in screen_text(app), "the first journal")
        await put_cursor_on(pilot, "stage02")
        tree = app.query_one(FlightTree)
        # The first run's journal leaves the tree (its lines above the second run go), all in one step.
        app._details.pop(ids[0])
        app.draw_tree()
        assert tree.cursor_node is node_with(app, "stage02")
        tree.action_select_cursor()
        await pilot.pause()
        assert node_with(app, "stage02").is_expanded
        assert ids[1] in app._open_runs and ids[2] not in app._open_runs, app._open_runs


async def test_a_very_long_journal_shows_the_latest_calls_and_is_read_in_full_once(
    platform: Platform,
) -> None:
    from tranibor_cli.run_activity import STEPS_SHOWN

    calls = 3000
    platform.journal = [
        _event(n, _call(f"toolu_{n}", f"Read part{n:04d}.py", "read", "completed"), 30)
        for n in range(1, calls + 1)
    ]
    app = make_app()
    async with app.run_test(size=(160, 80)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: f"Steps  {calls} tool calls" in screen_text(app), "the whole journal")
        text = screen_text(app)
        await pilot.pause(0.3)
    assert f"… {calls - STEPS_SHOWN} earlier" in text
    assert f"part{calls:04d}.py" in text and "part0001.py" not in text
    assert platform.asked_events()[0] == "0"
    assert platform.asked_events().count("0") == 1, "the journal is read from the start only once"


async def test_an_unreadable_journal_is_said_on_the_node_and_the_workspace_goes_on(
    platform: Platform,
) -> None:
    platform.journal_status = 403
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: "the journal cannot be read (403)" in screen_text(app), "the notice")
        assert "FIN-12" in screen_text(app)


async def test_what_a_backend_writes_in_meta_does_not_move_a_tool_call(platform: Platform) -> None:
    """The journal's first call carries a `_meta` naming a parent: the platform's agent list says there is
    no sub-agent, so there is none, and the call stays flat under the run."""
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await expand_run(pilot)
        await until(pilot, lambda: "Read src/invoices/total.py" in screen_text(app), "the steps")
        assert "sub-agent" not in screen_text(app)


def test_no_workspace_module_reads_meta() -> None:
    source = Path(__file__).parents[1] / "src" / "tranibor_cli"
    for name in ("workspace.py", "run_steps.py", "run_activity.py", "activity.py"):
        code = [
            line
            for line in (source / name).read_text().splitlines()
            if not line.lstrip().startswith(("#", '"'))
        ]
        assert not [line for line in code if '"_meta"' in line or "'_meta'" in line], name


# ─────────────────────────────── snapshots (SVG) ───────────────────────────────


def _showcase(platform: Platform) -> None:
    """One of everything: a queued, a running, a failed and an ended run, a proposal, a pending action."""
    platform.in_flight = [
        _entry(RUN),
        _entry("run-queued-0001", status="queued", work_item_key="FIN-13", stage_role="review", spend=None),
        _entry(
            "ses-support-01",
            kind="session",
            project_slug=None,
            agent_slug="support",
            status="open",
            spend=None,
        ),
    ]
    platform.finished = [
        _entry(
            "run-failed-0001",
            status="failed",
            work_item_key="OPS-4",
            project_slug="platform",
            ended_at=_iso(NOW),
            failure={"reason": "budget", "summary": "The run spent its budget of $10.00 at the 31st call."},
        ),
        _entry(
            "run-done-00001",
            status="succeeded",
            work_item_key="OPS-3",
            project_slug="platform",
            ended_at=_iso(NOW),
        ),
    ]
    platform.messages = [
        {"role": "user", "content": "Where are we on the quarter close?"},
        {
            "role": "assistant",
            "content": "Two of the three tasks are done:\n\n- reconciliation of the ledgers\n- accruals\n\n"
            "The sign-off waits for you, I proposed the ticket.",
        },
    ]
    platform.proposals = [_proposal()]
    platform.pending([_pending_proposal(), _pending_action()])


SIZES = {"80": (80, 36), "160": (160, 44)}
#: Taller, so that the tree's pane shows the whole expanded run.
TALL = {"80": (80, 80), "160": (160, 76)}


@pytest.fixture
def utc(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The Live tab's ticker prints local times: pinned to UTC, as on CI, whatever the laptop's zone."""
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


@pytest.mark.parametrize("colour", ["colour", "no-color"])
@pytest.mark.parametrize("columns", ["80", "160"])
def test_the_workspace_snapshot_with_an_expanded_run(
    snap_compare: Any,
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    colour: str,
    columns: str,
) -> None:
    if colour == "no-color":
        monkeypatch.setenv("NO_COLOR", "1")
    _showcase(platform)
    platform.breakdown = {
        "call": 7,
        "at": _iso(NOW),
        "model": "anthropic/sonnet-4.5",
        "prompt_tokens": 40_000,
        "max_input_tokens": 200_000,
        "sections": {"system": 4_000, "messages": 36_000},
    }
    platform.agent_nodes = [
        _agent_node(RUN, None, "agent", tool_calls=3),
        _agent_node("toolu_a", RUN, "subagent", tool_calls=2),
        _agent_node("toolu_b", "toolu_a", "subagent", tool="Task", tool_calls=1, status="completed"),
    ]
    app = make_app(conversation=CID)

    async def settled(pilot: Any) -> None:
        await until(pilot, lambda: app.live and app.conversation is not None, "the workspace")
        await until(pilot, lambda: bool(app.pending), "the decisions")
        await put_cursor_on(pilot, "implement")
        await pilot.press("enter")
        await until(pilot, lambda: "Context: call 7" in screen_text(app), "the run's steps")
        await pilot.pause(0.3)

    assert snap_compare(app, terminal_size=TALL[columns], run_before=settled)


@pytest.mark.parametrize("colour", ["colour", "no-color"])
@pytest.mark.parametrize("columns", ["80", "160"])
def test_the_workspace_snapshot_on_a_failed_run_with_the_relaunch_dialog(
    snap_compare: Any,
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    colour: str,
    columns: str,
) -> None:
    if colour == "no-color":
        monkeypatch.setenv("NO_COLOR", "1")
    from tranibor_cli.workspace import FlightTree

    _showcase(platform)
    app = make_app(conversation=CID)

    async def settled(pilot: Any) -> None:
        await until(pilot, lambda: app.live and app.conversation is not None, "the workspace")
        await until(pilot, lambda: bool(app.pending), "the decisions")
        await put_cursor_on(pilot, "OPS-4")
        failed = next(
            n for n in app._by_key.values() if (n.data or {}).get("entry", {}).get("id") == "run-failed-0001"
        )
        app.query_one(FlightTree).move_cursor(failed, animate=False)
        await pilot.pause()
        await pilot.press("r", *"budget topped up")
        await pilot.pause(0.3)

    assert snap_compare(app, terminal_size=SIZES[columns], run_before=settled)


@pytest.mark.parametrize("colour", ["colour", "no-color"])
@pytest.mark.parametrize("columns", ["80", "160"])
@pytest.mark.parametrize("view", ["conversation", "activity", "projects", "decisions", "artefacts", "live"])
def test_the_workspace_snapshot(
    snap_compare: Any,
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    utc: None,
    colour: str,
    columns: str,
    view: str,
) -> None:
    from tranibor_cli import live_app

    if colour == "no-color":
        monkeypatch.setenv("NO_COLOR", "1")
    # The Live tab is drawn against pinned clocks and without motion: a snapshot is one instant.
    monkeypatch.setenv("TRANIBOR_NO_MOTION", "1")
    monkeypatch.setattr(live_app, "now", lambda: NOW)
    monkeypatch.setattr(live_app, "mono", lambda: 1000.0)
    _showcase(platform)
    # What the stream says to the Live tab: FIN-12 runs, FIN-9 failed (its reason is a word on the token).
    if view == "live":
        platform.hold = [
            ("activity.upsert", _entry(RUN)),
            (
                "activity.upsert",
                _entry(
                    "run-bad",
                    work_item_id="wi-9",
                    work_item_key="FIN-9",
                    status="failed",
                    ended_at=_iso(NOW),
                    failure={"reason": "loop", "summary": "The same tool call five times."},
                ),
            ),
        ]
    app = make_app(conversation=CID)

    async def settled(pilot: Any) -> None:
        await until(pilot, lambda: app.live and app.conversation is not None, "the workspace")
        await until(pilot, lambda: bool(app.pending), "the decisions")
        # The header's counts and amount come from their own reads: a loaded CI runner draws them late.
        await until(pilot, lambda: bool(app.board.in_flight), "what runs")
        await until(pilot, lambda: app.today.usd is not None or app.today.eur is not None, "today's spend")
        await show(pilot, view)
        if view == "live":
            await until(pilot, lambda: drawn(app) and flow(app).connection == "live", "the live flow")
            await until(
                pilot, lambda: any(c["status"] == "failed" for c in flow(app).view["cards"]), "the failure"
            )
        await pilot.pause(0.3)

    assert snap_compare(app, terminal_size=SIZES[columns], run_before=settled)


@pytest.mark.parametrize("colour", ["colour", "no-color"])
@pytest.mark.parametrize("columns", ["80", "160"])
@pytest.mark.parametrize("depth", [1, 2, 3])
def test_the_projects_tab_snapshot_at_each_depth(
    snap_compare: Any,
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    colour: str,
    columns: str,
    depth: int,
) -> None:
    if colour == "no-color":
        monkeypatch.setenv("NO_COLOR", "1")
    _showcase(platform)
    platform.currency("EUR")
    app = make_app(conversation=CID)
    shown = {1: "FIN-9", 2: "backend", 3: "Read the totals code"}

    async def settled(pilot: Any) -> None:
        await until(pilot, lambda: app.live and app.projects is not None, "the workspace")
        await until(pilot, lambda: bool(app.pending), "the decisions")
        await show(pilot, "projects")
        for level in range(1, depth + 1):
            await pilot.press("enter")
            await until(pilot, lambda key=shown[level]: key in screen_text(app), f"depth {level}")
        await pilot.pause(0.3)

    assert snap_compare(app, terminal_size=SIZES[columns], run_before=settled)


# ─────────────────────────────── the palette (S67-24) ───────────────────────────────


async def _palette(pilot: Any, query: str = "") -> None:
    """Ctrl-K, then the query typed: leaves the palette open on what it narrowed to."""
    await pilot.press("ctrl+k")
    await until(pilot, lambda: "Enter chooses · Up and Down move" in screen_text(pilot.app), "the palette")
    if query:
        await pilot.press(*query)
        await pilot.pause()


def _palette_lines(app: Any) -> list[str]:
    return [
        line
        for line in screen_text(app).splitlines()
        if re.search(r"\b(tab|command|project|item|assistant|organisation)\b", line)
    ]


async def test_ctrl_k_opens_the_palette_from_every_tab_and_escape_closes_it(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        for name in ("conversation", "activity", "projects", "decisions", "artefacts", "live"):
            await show(pilot, name)
            await _palette(pilot)
            await pilot.press("escape")
            await pilot.pause()
            assert "Up and Down move" not in screen_text(app), name
            assert app.current_view == name


async def test_ctrl_k_in_the_composer_does_not_delete_what_is_typed(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await pilot.press(*"hello")
        await pilot.press("home", "ctrl+k")
        await until(pilot, lambda: "Up and Down move" in screen_text(app), "the palette")
        await pilot.press("escape")
        await pilot.pause()
        assert app.query_one("#prompt").value == "hello"


async def test_the_palette_lists_every_kind_with_the_key_that_also_reaches_it(platform: Platform) -> None:
    platform.assistants(
        [
            {"org": "acme", "slug": "finance", "name": "Finance", "status": "ready"},
            {"org": "acme", "slug": "legal", "name": "Legal", "status": "ready"},
        ]
    )
    platform.currency("EUR")
    platform.router.get(f"{V1}/orgs").mock(
        return_value=Response(
            200,
            json={
                "items": [{"slug": "acme", "currency": "EUR"}, {"slug": "globex"}],
                "meta": {"next_cursor": None, "has_more": False},
            },
        )
    )
    app = make_app()
    async with app.run_test(size=(160, 50)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: app.projects is not None and "globex" in app.organisations, "the lists")
        entries = app.palette_entries()
        kinds = {e.kind for e in entries}
        assert kinds == {"tab", "command", "project", "item", "assistant", "organisation"}
        labels = {e.label for e in entries}
        assert {"Billing API", "Docs site", "FIN-12", "finance Finance", "legal Legal", "globex"} <= labels
        assert "acme" not in labels  # the organisation the person is in is not a place to go to
        assert all(e.reach for e in entries)
        # Nothing is only in the palette: a command's key is bound, a tab's digit is bound.
        bound = {b.key for b in type(app).BINDINGS if isinstance(b, Binding)}
        from tranibor_cli.workspace import FlightTree

        tree_keys = {b.key for b in FlightTree.BINDINGS if isinstance(b, Binding)}
        assert {"x", "r"} <= tree_keys  # the keys of the stop and relaunch commands
        for entry in entries:
            if entry.kind == "tab":
                assert entry.reach.removeprefix("key ") in bound, entry
            elif entry.kind == "command" and entry.reach.startswith("/"):
                assert entry.reach == "/attach --ticket"  # a typed command of the composer (S85-19)
            elif entry.kind == "command" and entry.reach not in tree_keys:
                assert entry.reach.lower().replace("esc", "escape").replace("-", "+") in bound, entry
            elif entry.kind == "assistant":
                assert "ctrl+a" in bound
        assert "ctrl+k" in bound
        await _palette(pilot)
        shown = screen_text(app)
        assert "F2" in shown and "Ctrl-N" in shown and "key 3" in shown


async def test_a_tab_is_reached_by_name_with_a_few_letters(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _palette(pilot, "artf")
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_view == "artefacts"
        assert "Up and Down move" not in screen_text(app)


async def test_a_project_is_opened_by_name_then_an_item_by_its_key(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: app.projects is not None, "the projects")
        await _palette(pilot, "billing")
        await pilot.press("enter")
        await until(pilot, lambda: "FIN-9" in screen_text(app), "the project's items")
        assert app.current_view == "projects" and app.depth == 1
        await _palette(pilot, "fin9")
        await pilot.press("enter")
        await until(pilot, lambda: app.depth == 2 and "backend" in screen_text(app), "the item's runs")
        assert app.item is not None and app.item["tracker_key"] == "FIN-9"


async def test_the_items_columns_never_touch_even_with_a_long_key(platform: Platform) -> None:
    """#2049: a key longer than the column ran into the state, the state into the spend."""
    long_key = "TMP-S67-PROOF-9"
    title = "Which RFC defines the Retry-After header and what are its two value forms? " * 3
    platform.items = [_work_item("wi-long", long_key, title, "brief_to_approve", 0.12)]
    app = make_app()
    async with app.run_test(size=(140, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: app.projects is not None, "the projects")
        await _palette(pilot, "billing")
        await pilot.press("enter")
        await until(pilot, lambda: long_key in screen_text(app), "the project's items")
        # The list is the left pane: the context pane to its right repeats the key.
        pane = [line.split("│")[0] for line in screen_text(app).splitlines()]
        lines = [line for line in pane if long_key in line]
        assert len(lines) == 1, lines
        assert "forms?" not in " ".join(pane), "the title is cut to one line, not wrapped under the header"
        assert re.search(rf"{long_key} {{2,}}brief to approve {{2,}}\S+ {{2,}}Which RFC", lines[0]), lines[0]
        header = next(line for line in pane if "state" in line and "spend" in line)
        assert re.search(r"item {2,}state {2,}spend {2,}title", header), header


async def test_an_item_on_the_board_is_reached_from_another_tab(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: app.projects is not None, "the projects")
        await show(pilot, "decisions")
        await _palette(pilot, "fin12")
        await pilot.press("enter")
        await until(pilot, lambda: app.depth == 2 and app.item_runs is not None, "the item's runs")
        assert app.current_view == "projects" and app.item is not None
        assert app.item["tracker_key"] == "FIN-12"


async def test_an_assistant_is_chosen_by_name(platform: Platform) -> None:
    platform.assistants(
        [
            {"org": "acme", "slug": "finance", "name": "Finance", "status": "ready"},
            {"org": "acme", "slug": "legal", "name": "Legal", "status": "ready"},
        ]
    )
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        assert app.assistant is None
        await _palette(pilot, "legal")
        await pilot.press("enter")
        await pilot.pause()
        assert app.assistant == "legal"
        assert "legal" in screen_text(app)


async def test_another_organisation_is_chosen_by_name_and_read_again(platform: Platform) -> None:
    platform.router.get(f"{V1}/orgs").mock(
        return_value=Response(
            200,
            json={
                "items": [{"slug": "acme", "currency": "EUR"}, {"slug": "globex", "currency": "USD"}],
                "meta": {"next_cursor": None, "has_more": False},
            },
        )
    )
    platform.router.get(f"{V1}/orgs/globex/activity").mock(
        return_value=Response(200, json=platform.contract("ActivityList", {"in_flight": [], "finished": []}))
    )
    platform.router.get(f"{V1}/orgs/globex/activity/stream").mock(return_value=Response(200, text=""))
    platform.router.get(f"{V1}/orgs/globex/projects").mock(
        return_value=Response(200, json={"items": [], "meta": {"has_more": False}})
    )
    platform.router.get(f"{V1}/orgs/globex/costs").mock(return_value=Response(403, json={"detail": "no"}))
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: "globex" in app.organisations, "the organisations")
        assert "acme" in screen_text(app)
        await _palette(pilot, "globex")
        await pilot.press("enter")
        await until(pilot, lambda: app.organisation == "globex" and app.projects == [], "globex read")
        assert "globex" in screen_text(app) and "acme" not in screen_text(app)
        assert app.board.in_flight == {}
        assert app.currency == "USD"


async def test_the_stop_command_asks_for_a_reason_like_the_key(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await show(pilot, "decisions")
        await _palette(pilot, "stop")
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_view == "activity"
        assert "Stop run run-a1b2c3d4" in screen_text(app)
        await pilot.press(*"wrong branch", "enter")
        await until(pilot, lambda: bool(platform.stops), "the stop")
    assert platform.stops == [(f"/api/v1/runs/{RUN}/cancel", {"reason": "wrong branch"})]


async def test_the_new_conversation_command_starts_one(platform: Platform) -> None:
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await until(pilot, lambda: app.conversation is not None, "the conversation")
        await show(pilot, "activity")
        await _palette(pilot, "new conv")
        await pilot.press("enter")
        await pilot.pause()
        assert app.conversation is None and app.conversation_id is None
        assert app.current_view == "conversation"


async def test_the_decide_command_says_when_nothing_waits(platform: Platform) -> None:
    platform.pending([])
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _palette(pilot, "decide")
        await pilot.press("enter")
        await pilot.pause()
        assert "nothing waits for you" in [n.message for n in app._notifications]


async def test_a_query_nothing_is_called_like_says_so_and_enter_does_nothing(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _palette(pilot, "zzzq")
        assert "nothing is called like that" in screen_text(app)
        await pilot.press("enter")
        await pilot.pause()
        assert "Up and Down move" in screen_text(app)  # still open
        assert app.current_view == "conversation"


async def test_up_and_down_move_the_choice_and_the_best_match_is_first(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _palette(pilot, "act")
        await pilot.press("enter")
        await pilot.pause()
        assert app.current_view == "activity"  # "Activity" before "Cancel the turn", "Stop the run…"
        await _palette(pilot, "act")
        await pilot.press("down", "enter")
        await pilot.pause()
        assert app.current_view != "activity" or "Up and Down move" not in screen_text(app)


async def test_the_palette_key_does_nothing_over_a_dialog(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await put_cursor_on(pilot, "implement")
        await pilot.press("x")
        await pilot.pause()
        assert "Stop run" in screen_text(app)
        await pilot.press("ctrl+k")
        await pilot.pause()
        assert "Up and Down move" not in screen_text(app) and "Stop run" in screen_text(app)


async def test_the_footer_keeps_every_key_and_shows_the_palette(platform: Platform) -> None:
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        # The footer is drawn after the first refresh: a loaded runner read an empty last line.
        await until(pilot, lambda: "Quit" in screen_text(app).splitlines()[-1], "the footer")
        footer = screen_text(app).splitlines()[-1]
        assert "Palette" in footer and "Decide" in footer and "New" in footer and "Quit" in footer


@pytest.mark.parametrize("colour", ["colour", "no-color"])
@pytest.mark.parametrize("columns", ["80", "160"])
@pytest.mark.parametrize("query", ["", "fin"], ids=["empty", "typed"])
def test_the_palette_snapshot(
    snap_compare: Any,
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    colour: str,
    columns: str,
    query: str,
) -> None:
    if colour == "no-color":
        monkeypatch.setenv("NO_COLOR", "1")
    _showcase(platform)
    platform.assistants(
        [
            {"org": "acme", "slug": "finance", "name": "Finance", "status": "ready"},
            {"org": "acme", "slug": "legal", "name": "Legal", "status": "ready"},
        ]
    )
    platform.router.get(f"{V1}/orgs").mock(
        return_value=Response(
            200,
            json={
                "items": [{"slug": "acme", "currency": "EUR"}, {"slug": "globex", "currency": "USD"}],
                "meta": {"next_cursor": None, "has_more": False},
            },
        )
    )
    app = make_app(conversation=CID)

    async def settled(pilot: Any) -> None:
        await until(pilot, lambda: app.live and app.projects is not None, "the workspace")
        await until(pilot, lambda: bool(app.pending) and "globex" in app.organisations, "the lists")
        await _palette(pilot, query)
        await pilot.pause(0.3)

    assert snap_compare(app, terminal_size=SIZES[columns], run_before=settled)


# ─────────────────────────── the entry points (ADR 0154 §3, §8) ───────────────────────────


def test_a_bare_tranibor_piped_prints_the_help() -> None:
    from tranibor_cli.main import app

    result = CliRunner().invoke(app, [])  # the runner's stdin and stdout are not terminals
    assert result.exit_code == 0, result.output
    assert (
        "Usage:" in result.output
        and "COMMAND" in result.output
        and "activity" in result.output
        and "chat" in result.output
    )


def test_a_bare_tranibor_in_a_terminal_opens_the_workspace(monkeypatch: pytest.MonkeyPatch) -> None:
    from tranibor_cli import chat
    from tranibor_cli.main import app

    opened: list[str] = []
    monkeypatch.setattr(chat, "interactive", lambda: True)
    monkeypatch.setattr(chat, "open_workspace", lambda **kw: opened.append("workspace"))
    assert CliRunner().invoke(app, []).exit_code == 0
    assert opened == ["workspace"]
    opened.clear()
    assert CliRunner().invoke(app, ["activity", "--help"]).exit_code == 0
    assert opened == [], "a command is never replaced by the workspace"


def test_interactive_needs_both_standard_input_and_output_to_be_terminals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from tranibor_cli import chat

    class Stream:
        def __init__(self, tty: bool) -> None:
            self.tty = tty

        def isatty(self) -> bool:
            return self.tty

    for stdin, stdout, expected in [(True, True, True), (True, False, False), (False, True, False)]:
        monkeypatch.setattr(sys, "stdin", Stream(stdin))
        monkeypatch.setattr(sys, "stdout", Stream(stdout))
        assert chat.interactive() is expected


def test_chat_refuses_to_run_without_a_terminal() -> None:
    from tranibor_cli.main import app

    result = CliRunner().invoke(app, ["chat"])
    assert result.exit_code == 1 and "needs a terminal" in result.output


def test_version_and_the_other_commands_import_no_textual_module() -> None:
    code = (
        "import sys\n"
        "from tranibor_cli.main import app\n"
        "from typer.testing import CliRunner\n"
        "for words in (['--version'], ['activity', '--help'], ['ask', '--help'], ['live', '--help']):\n"
        "    assert CliRunner().invoke(app, words).exit_code == 0\n"
        "print(sorted(m for m in sys.modules if m.split('.')[0] == 'textual'))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "[]", done.stdout


def test_the_workspace_module_is_the_only_one_importing_textual() -> None:
    source = Path(__file__).parents[1] / "src" / "tranibor_cli"
    importing = sorted(
        path.name
        for path in source.glob("*.py")
        if any(line.startswith(("import textual", "from textual")) for line in path.read_text().splitlines())
    )
    assert importing == ["live_app.py", "workspace.py"]


async def test_a_read_that_lands_after_the_workspace_closed_draws_nothing(platform: Platform) -> None:
    """A journal or activity read can finish while the app tears down: drawing then is a no-op, not a crash
    (seen on CI as `NoMatches: FlightTree` at the end of a test)."""
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
    app.draw_tree()  # the widgets are gone


async def _open_projects(pilot: Any) -> Any:
    app = pilot.app
    await until(pilot, lambda: app.projects is not None, "the projects")
    await show(pilot, "projects")
    await until(pilot, lambda: "Docs site" in screen_text(app), "the projects listed")
    return app


async def test_the_projects_tab_lists_every_project_even_one_with_no_activity(platform: Platform) -> None:
    platform.currency("EUR")  # a project's month is in euros: an organisation in euros shows it as given
    platform.pending([_pending_action()])
    async with make_app().run_test(size=(160, 40)) as pilot:
        app = await _open_projects(pilot)
        text = screen_text(app)
        assert re.search(r"Billing API +1 +1 +€41\.50", text)
        assert re.search(r"Docs site +0 +0 +€0\.00", text)
        assert "Projects" in text
        assert "Billing API" in pane(app) and "budget" in pane(app)
        await pilot.press("down")
        assert "Docs site" in pane(app)


async def test_enter_goes_down_to_items_then_runs_then_steps_and_backspace_goes_back_up(
    platform: Platform,
) -> None:
    platform.currency("EUR")  # a project's month is in euros: an organisation in euros shows it as given
    async with make_app().run_test(size=(160, 40)) as pilot:
        app = await _open_projects(pilot)
        await pilot.press("enter")
        await until(pilot, lambda: "FIN-12" in screen_text(app), "the items")
        text = screen_text(app)
        assert "Projects › Billing API" in text and "Fix the totals rounding" in text
        assert "€12.50" in text and "FIN-9" in text
        await pilot.press("enter")
        await until(pilot, lambda: "implement" in screen_text(app), "the runs")
        assert "Projects › Billing API › FIN-12" in screen_text(app)
        assert "● running" in screen_text(app) and "#2" in screen_text(app)
        await pilot.press("enter")
        await until(pilot, lambda: "Read the totals code" in screen_text(app), "the steps")
        assert "Projects › Billing API › FIN-12 › implement #2" in screen_text(app)
        await pilot.press("backspace")
        assert "Projects › Billing API › FIN-12" in screen_text(app) and "#2" in screen_text(app)
        assert "Read the totals code" not in screen_text(app)
        await pilot.press("escape")
        assert "Fix the totals rounding" in screen_text(app) and app.depth == 1
        await pilot.press("backspace")
        assert app.depth == 0 and "Docs site" in screen_text(app)


async def test_escape_at_the_top_of_projects_still_cancels_nothing_and_stays(platform: Platform) -> None:
    platform.currency("EUR")  # a project's month is in euros: an organisation in euros shows it as given
    async with make_app().run_test(size=(160, 40)) as pilot:
        app = await _open_projects(pilot)
        await pilot.press("escape", "backspace")
        assert app.depth == 0 and app.current_view == "projects"


async def test_a_project_with_no_work_item_says_so(platform: Platform) -> None:
    platform.currency("EUR")  # a project's month is in euros: an organisation in euros shows it as given
    async with make_app().run_test(size=(160, 40)) as pilot:
        app = await _open_projects(pilot)
        await pilot.press("down", "enter")
        await until(pilot, lambda: "no work item yet" in screen_text(app), "the empty project")


async def test_an_unreadable_projects_route_is_said_not_shown_empty(platform: Platform) -> None:
    platform.currency("EUR")  # a project's month is in euros: an organisation in euros shows it as given
    platform.projects_status = 403
    async with make_app().run_test(size=(160, 40)) as pilot:
        await pilot.pause()
        await show(pilot, "projects")
        await until(pilot, lambda: "not readable" in screen_text(pilot.app), "the refusal")


async def test_the_amounts_follow_the_organisations_currency(platform: Platform) -> None:
    platform.currency("EUR")
    async with make_app(conversation=CID).run_test(size=(160, 40)) as pilot:
        app = pilot.app
        await until(pilot, lambda: app.live and app.conversation is not None, "the workspace")
        text = screen_text(app)
        assert "€1.11 today" in text and "$" not in text.split("today")[0].splitlines()[-1]


@pytest.mark.parametrize("late", ["tree highlight", "option highlight", "a read that lands", "resize"])
async def test_a_message_handled_after_the_screens_are_gone_does_nothing(
    platform: Platform, late: str
) -> None:
    """#2306: a `NodeHighlighted` / `OptionHighlighted` still queued as `run_test` leaves its context is
    handled once the screen stack is empty; refreshing the bindings then raised `ScreenStackError`. The
    teardown is reproduced without a race: the message is built while the app runs and handled after it
    exited, as a late one is. A read that lands (`redraw`) and a resize, handled as late, raised too."""
    from textual import events
    from textual.geometry import Size
    from textual.widgets import OptionList, Tree
    from textual.widgets.option_list import Option

    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        tree_moved = Tree.NodeHighlighted(app.query_one(Tree).root)
        option_moved = OptionList.OptionHighlighted(app.query_one("#decisions", OptionList), Option("x"), 0)
        handlers: dict[str, Callable[[], None]] = {
            "tree highlight": lambda: app.selection_moved(tree_moved),
            "option highlight": lambda: app.selection_moved(option_moved),
            "a read that lands": app.redraw,
            "resize": lambda: app.on_resize(events.Resize(Size(80, 24), Size(80, 24))),
        }
    assert not app.screen_stack  # the state the late message lands in
    handlers[late]()  # raised (`ScreenStackError`, or `NoMatches` for the redraw) before the guard


async def test_an_unreadable_currency_keeps_each_amounts_own_symbol(platform: Platform) -> None:
    platform.currency(None)
    async with make_app(conversation=CID).run_test(size=(160, 40)) as pilot:
        app = pilot.app
        await until(pilot, lambda: app.live and app.conversation is not None, "the workspace")
        assert "today" in screen_text(app) and "€1.11 today" in screen_text(app)


async def test_a_queued_runs_wait_ticks_with_the_clock(
    platform: Platform, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1980: a queued run showed a fixed `33s` (a previous attempt's `ended_at`) while others ticked."""
    from tranibor_cli import activity

    waiting = _entry(
        "run-queued-0001",
        status="queued",
        work_item_key="FIN-13",
        started_at=_iso(NOW - timedelta(hours=2, minutes=4)),
        ended_at=_iso(NOW - timedelta(hours=2, minutes=3, seconds=27)),
    )
    platform.in_flight = [waiting]
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await show(pilot, "activity")
        assert "waiting 2h04m" in screen_text(app)
        monkeypatch.setattr(activity, "clock", lambda: NOW + timedelta(minutes=3))
        app.tick()
        await pilot.pause()
        assert "waiting 2h07m" in screen_text(app)


# ─────────────────────── handing files to a work item (S85-19, ADR 0201) ───────────────────────


def _launched(item_id: str, key: str, executed_at: str) -> dict[str, Any]:
    return _proposal(f"act-{item_id}") | {
        "kind": "launch",
        "status": "executed",
        "need": "launch",
        "operation": "start",
        "summary": f"File {key}",
        "target": {"project": "billing-api", "workflow": "offer-comparison"},
        "result": {"work_item_id": item_id, "work_item_key": key, "project": "billing-api"},
        "executed_at": executed_at,
    }


def _handed_route(platform: Platform, item_id: str, *, status: int = 201, detail: str = "") -> respx.Route:
    body: Any = [
        {
            "name": "offer.csv",
            "type": "csv",
            "kind": "file",
            "media_type": "text/csv",
            "version": 1,
            "digest": "sha256:" + "0" * 64,
            "size": 4,
            "produced_by": {"run_id": "person:u-1"},
            "handed_by": "person",
        }
    ]
    if status != 201:
        body = {"title": "Unprocessable", "detail": detail}
    return platform.router.post(f"{V1}/work-items/{item_id}/files").mock(
        return_value=Response(status, json=body)
    )


async def _type_in_composer(pilot: Any, text: str) -> None:
    await show(pilot, "conversation")
    pilot.app.query_one("#prompt").focus()
    await pilot.press(*text, "enter")


async def test_attach_in_the_composer_hands_the_file_to_the_last_confirmed_launch(
    platform: Platform, tmp_path: Path
) -> None:
    platform.proposals = [
        _launched("wi-old", "FIN-1", "2026-11-12T09:00:00Z"),
        _launched("wi-77", "FIN-77", "2026-11-12T09:30:00Z"),
        _proposal("act-open"),  # proposed, not confirmed: not a focus
    ]
    sent = _handed_route(platform, "wi-77")
    offer = tmp_path / "offer.csv"
    offer.write_bytes(b"a,b\n")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach --ticket {offer}")
        await until(pilot, lambda: sent.called, "the files route")
        await until(pilot, lambda: "handed to FIN-77" in app.outcome, "the outcome")
    body = sent.calls.last.request.content
    assert b'name="files"; filename="offer.csv"' in body and b"a,b\n" in body
    assert not [c for c in platform.router.calls if "/conversations/conv-7/messages" in str(c.request.url)]


async def test_attach_with_nothing_in_focus_says_so_and_sends_nothing(
    platform: Platform, tmp_path: Path
) -> None:
    sent = _handed_route(platform, "wi-12")
    offer = tmp_path / "offer.csv"
    offer.write_bytes(b"x")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach --ticket {offer}")
        await until(pilot, lambda: "no work item in focus" in app.outcome, "the refusal")
        assert "without it they go to the discussion" in app.outcome
    assert not sent.called


async def test_the_palette_hands_a_file_to_the_work_item_under_the_projects_cursor(
    platform: Platform, tmp_path: Path
) -> None:
    sent = _handed_route(platform, "wi-12")
    offer = tmp_path / "offer.csv"
    offer.write_bytes(b"a,b\n")
    platform.currency("EUR")
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await _open_projects(pilot)
        await pilot.press("enter")
        await until(pilot, lambda: "FIN-12" in screen_text(app), "the items")
        await _palette(pilot, "attach")
        await pilot.press("enter")
        await until(pilot, lambda: "Hand files to FIN-12" in screen_text(app), "the path dialog")
        await pilot.press(*str(offer), "enter")
        await until(pilot, lambda: sent.called, "the files route")
        await until(pilot, lambda: "handed to FIN-12" in app.outcome, "the outcome")
    assert b'filename="offer.csv"' in sent.calls.last.request.content


async def test_a_refused_attach_shows_the_apis_words_and_a_missing_file_sends_nothing(
    platform: Platform, tmp_path: Path
) -> None:
    platform.proposals = [_launched("wi-77", "FIN-77", "2026-11-12T09:30:00Z")]
    sent = _handed_route(
        platform,
        "wi-77",
        status=422,
        detail="workflow `x` takes no file from a person (no `metadata.attachments`)",
    )
    offer = tmp_path / "offer.csv"
    offer.write_bytes(b"x")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach --ticket {tmp_path}/absent.csv")
        await until(pilot, lambda: "absent.csv: no such file" in app.outcome, "the local refusal")
        assert not sent.called
        await _type_in_composer(pilot, f"/attach --ticket {offer}")
        await until(pilot, lambda: "takes no file from a person" in app.outcome, "the API's refusal")
        assert app.outcome.startswith("422")


async def test_attach_quotes_let_a_path_hold_spaces(platform: Platform, tmp_path: Path) -> None:
    platform.proposals = [_launched("wi-77", "FIN-77", "2026-11-12T09:30:00Z")]
    sent = _handed_route(platform, "wi-77")
    offer = tmp_path / "my offer.csv"
    offer.write_bytes(b"x")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f'/attach --ticket "{offer}"')
        await until(pilot, lambda: sent.called, "the files route")
    assert b'filename="my offer.csv"' in sent.calls.last.request.content


# ───────────────── /attach: the discussion by default, --ticket for the work item (S63-70) ─────────────────


def _discussion_files(platform: Platform, held: list[str] | None = None) -> tuple[respx.Route, respx.Route]:
    """`GET` and `POST /me/conversations/{id}/files`: the list held, then the list after an upload."""

    def one(file_id: str, name: str) -> dict[str, Any]:
        return {
            "id": file_id,
            "filename": name,
            "size": 4,
            "created_at": "2026-12-02T09:00:00Z",
            "state": "ready",
            "title": name,
        }

    before = [one(f, f"{f}.md") for f in held or []]
    listing = platform.router.get(f"{V1}/me/conversations/{CID}/files").mock(
        return_value=Response(200, json=platform.contract("ConversationFileList", {"items": before}))
    )
    after = platform.contract("ConversationFileList", {"items": [*before, one("file-new", "notes.md")]})
    sent = platform.router.post(f"{V1}/me/conversations/{CID}/files").mock(
        return_value=Response(201, json=after)
    )
    return listing, sent


async def test_attach_goes_to_the_discussion_by_default_and_its_id_rides_the_next_message(
    platform: Platform, tmp_path: Path
) -> None:
    listing, sent = _discussion_files(platform)
    ticket = _handed_route(platform, "wi-77")
    platform.proposals = [_launched("wi-77", "FIN-77", "2026-11-12T09:30:00Z")]
    notes = tmp_path / "notes.md"
    notes.write_bytes(b"# a\n")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach {notes}")
        await until(pilot, lambda: "added to the discussion" in app.outcome, "the outcome")
        assert not platform.sent_turns, "the file alone sends no message"
        await _type_in_composer(pilot, "what is in it?")
        await until(pilot, lambda: bool(platform.sent_turns), "the turn")
        await _type_in_composer(pilot, "and again?")
        await until(pilot, lambda: len(platform.sent_turns) == 2, "the second turn")
    body = sent.calls.last.request.content
    assert b'name="file"; filename="notes.md"' in body and b"# a\n" in body
    assert listing.called and not ticket.called
    assert platform.sent_turns[0] == {
        "input": "what is in it?",
        "stream": True,
        "events": ["steps", "sources"],
        "files": ["file-new"],
    }
    assert "files" not in platform.sent_turns[1], "a file rides one message only"


async def test_a_file_that_fails_after_another_went_up_still_queues_the_first_and_says_it_went_up(
    platform: Platform, tmp_path: Path
) -> None:
    listing, sent = _discussion_files(platform)
    first = platform.contract(
        "ConversationFileList",
        {
            "items": [
                {
                    "id": "file-1",
                    "filename": "one.md",
                    "size": 4,
                    "created_at": "2026-12-02T09:00:00Z",
                    "state": "ready",
                    "title": "one.md",
                }
            ]
        },
    )
    sent.mock(side_effect=[Response(201, json=first), Response(503, json={"detail": "converter down"})])
    platform.turn(_sse(_delta("Done."), ("response.completed", COMPLETED)))
    paths = []
    for name in ("one.md", "two.md", "three.md"):
        path = tmp_path / name
        path.write_bytes(b"x")
        paths.append(str(path))
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, "/attach " + " ".join(paths))
        await until(pilot, lambda: "went up before it" in app.outcome, "the outcome")
        assert "one.md" in app.outcome and "go with your next message" in app.outcome
        assert app.discussion_files == ["file-1"], "the file that went up is queued"
        assert "two.md: " in app.outcome, "the file that failed is named"
        assert "not sent: three.md" in app.outcome, "the file never tried is named"
        await _type_in_composer(pilot, "what is in it?")
        await until(pilot, lambda: bool(platform.sent_turns), "the turn")
    assert listing.called and sent.call_count == 2, "the third file is not tried after the second failed"
    assert platform.sent_turns[0]["files"] == ["file-1"]


async def test_a_lost_connection_during_an_upload_is_said_plainly_and_names_the_file(
    platform: Platform, tmp_path: Path
) -> None:
    _, sent = _discussion_files(platform)
    sent.mock(side_effect=httpx.ConnectError("[Errno 111] Connection refused"))
    path = tmp_path / "one.md"
    path.write_bytes(b"x")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach {path}")
        await until(pilot, lambda: "connection" in app.outcome, "the outcome")
        assert app.outcome.startswith("one.md: the connection to the platform was lost")
        assert "Errno" not in app.outcome, "the socket's own message is not shown"


async def test_attach_refuses_at_the_drop_a_type_a_size_and_a_twenty_first_file(
    platform: Platform, tmp_path: Path
) -> None:
    _, sent = _discussion_files(platform, held=[f"f{n}" for n in range(18)])
    image = tmp_path / "logo.png"
    image.write_bytes(b"x")
    big = tmp_path / "big.pdf"
    big.write_bytes(b"x" * (10 * 1024 * 1024 + 1))
    fine = tmp_path / "fine.md"
    fine.write_bytes(b"x")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach {image}")
        await until(pilot, lambda: "logo.png: a discussion reads" in app.outcome, "the type refusal")
        await _type_in_composer(pilot, f"/attach {big}")
        await until(pilot, lambda: "a discussion takes" in app.outcome, "the size refusal")
        await _type_in_composer(pilot, f"/attach {fine} {fine} {fine}")
        await until(pilot, lambda: "holds 20 files at most" in app.outcome, "the count refusal")
    assert not sent.called, "nothing is uploaded when the drop is refused"


async def test_attach_before_any_message_opens_the_discussion_and_adds_the_file(
    platform: Platform, tmp_path: Path
) -> None:
    _, sent = _discussion_files(platform)
    notes = tmp_path / "notes.md"
    notes.write_bytes(b"x")
    app = make_app()
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach {notes}")
        await until(pilot, lambda: "added to the discussion" in app.outcome, "the outcome")
    assert platform.resolved.call_count == 1 and sent.called


async def test_files_attached_in_one_discussion_do_not_ride_a_message_of_another(
    platform: Platform, tmp_path: Path
) -> None:
    _discussion_files(platform)
    platform.turn(_sse(_delta("Done."), ("response.completed", COMPLETED)))
    notes = tmp_path / "notes.md"
    notes.write_bytes(b"x")
    app = make_app(conversation=CID)
    async with app.run_test(size=(160, 40)) as pilot:
        await ready(pilot)
        await _type_in_composer(pilot, f"/attach {notes}")
        await until(pilot, lambda: "added to the discussion" in app.outcome, "the outcome")
        await pilot.press("ctrl+n")
        await pilot.press(*"hello", "enter")
        await until(pilot, lambda: bool(platform.sent_turns), "the turn")
    assert "files" not in platform.sent_turns[0]
