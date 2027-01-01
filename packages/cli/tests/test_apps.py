# SPDX-License-Identifier: Apache-2.0
"""`tranibor app preview` and `tranibor app example` (S112-42): the fixture drawn by a local server, what a
save changes, and who may ask. That the preview draws what the API draws is compared in
`apps/api/tests/test_app_preview.py`."""

from __future__ import annotations

import http.client
import json
import shutil
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from tranibor_cli.app_server import Preview, Server
from tranibor_cli.app_world import World, load
from tranibor_cli.main import app as cli
from tranibor_core.plugins import load_directory
from typer.testing import CliRunner

FIXTURE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "plugins" / "field-desk"
APP = "apps/field-desk.yaml"
BASE = "/api/v1/me/apps/preview/field-desk"


@pytest.fixture
def plugin(tmp_path: Path) -> Path:
    return Path(shutil.copytree(FIXTURE, tmp_path / "field-desk"))


@pytest.fixture
def said() -> list[str]:
    return []


@pytest.fixture
def server(plugin: Path, said: list[str]) -> Iterator[Server]:
    running = Server(Preview(plugin, lambda: load(plugin), said.append))
    thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()


def ask(
    server: Server,
    path: str,
    *,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    host: str | None = None,
) -> tuple[int, dict[str, str], bytes]:
    """One request as written: `http.client` neither normalises the path nor adds an `Origin`."""
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    try:
        connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        connection.putheader("Host", host or server.authority)
        for name, value in (headers or {}).items():
            connection.putheader(name, value)
        if body is not None:
            connection.putheader("Content-Length", str(len(body)))
        connection.endheaders(body)
        answer = connection.getresponse()
        return answer.status, dict(answer.getheaders()), answer.read()
    finally:
        connection.close()


def read(server: Server, path: str) -> Any:
    status, _, body = ask(server, path)
    assert status == 200, (path, status, body)
    return json.loads(body)


def post(server: Server, path: str, value: Any) -> tuple[int, Any]:
    status, _, body = ask(server, path, method="POST", body=json.dumps(value).encode())
    return status, json.loads(body)


def test_preview_answers_the_fixture(server: Server) -> None:
    me = read(server, BASE)
    assert (me["name"], me["customer"], me["role"]) == ("Field desk", "Dupont Plumbing", "owner")
    assert [(s["id"], s["waiting"]) for s in me["screens"]] == [
        ("today", 0),
        ("reminders", 2),
        ("new-quote", 0),
    ]
    due, requests = read(server, f"{BASE}/screens/today")["blocks"]
    assert due["value"] == {"value": 600.5, "format": "money"}
    assert [card["title"] for card in requests["cards"]] == ["Alex"]
    assert [photo["name"] for photo in requests["cards"][0]["photos"]] == ["boiler.png", "leak.jpg"]
    (to_send,) = read(server, f"{BASE}/screens/reminders")["blocks"]
    assert [card["title"] for card in to_send["cards"]] == ["Morgan", "Camille"]
    card = to_send["cards"][1]
    assert [choice["id"] for choice in card["choices"]] == ["send", "leave"]
    assert card["choices"][0]["values"] == {"message": "A first reminder."}
    (document,) = card["documents"]
    at = f"{BASE}/items/{card['item']}/files/{document['id']}?screen=reminders&block=to-send"
    status, headers, data = ask(server, at)
    assert (status, headers["Content-Type"], data[:5]) == (200, "application/pdf", b"%PDF-")
    status, _, page = ask(server, "/a/preview/field-desk/s/reminders")
    assert status == 200 and b"/_preview/app.js" in page
    for name in ("app.js", "app.css", "geist.woff2", "LICENSES.txt"):
        assert ask(server, f"/_preview/{name}")[0] == 200, name
    status, _, icon = ask(server, "/api/v1/public/apps/preview/field-desk/icon")
    assert (status, icon) == (200, (FIXTURE / "apps" / "field-desk" / "icon.png").read_bytes())
    assert read(server, "/_preview/state")["pages"] == {"new-quote": "apps/field-desk/new-quote.html"}


def test_a_decision_moves_the_example_item_and_a_start_adds_one(server: Server) -> None:
    card = read(server, f"{BASE}/screens/reminders/blocks/to-send")["cards"][1]
    decisions = f"{BASE}/items/{card['item']}/decisions"
    body = {
        "screen": "reminders",
        "block": "to-send",
        "choice": "send",
        "request_id": card["request_id"],
        "seen": card["seen"],
        "values": {"message": "Changed."},
    }
    status, problem = post(server, decisions, {**body, "seen": "sha256:0"})
    assert (status, problem["code"], problem["card"]["item"]) == (409, "changed_since", card["item"])
    status, problem = post(server, decisions, {**body, "values": {"message": 3}})
    assert (status, problem["errors"][0]["loc"]) == (422, ["values", "message"])
    status, receipt = post(server, decisions, body)
    assert (status, receipt["card"]["status"], receipt["card"]["choices"]) == (200, "working", [])
    left = read(server, f"{BASE}/screens/reminders/blocks/to-send")["cards"]
    assert [one["title"] for one in left] == ["Morgan"]
    status, problem = post(server, decisions, body)
    assert status == 404, problem

    boundary = "x"
    photo = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.jpg"\r\n'
        f"Content-Type: image/jpeg\r\n\r\nabc\r\n--{boundary}--\r\n"
    ).encode()
    kind = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    status, _, answer = ask(server, f"{BASE}/uploads", method="POST", body=photo, headers=kind)
    assert status == 201
    started = {
        "screen": "new-quote",
        "block": "dictate",
        "values": {"client": "Kim", "notes": "A tap."},
        "uploads": [json.loads(answer)["id"]],
    }
    status, receipt = post(server, f"{BASE}/starts", started)
    assert (status, receipt["done"]) == (201, "The quote is being prepared")
    status, problem = post(server, f"{BASE}/starts", {**started, "values": {}})
    assert (status, problem["errors"][0]["msg"]) == (422, "'client' is a required property")


@pytest.mark.parametrize(
    ("headers", "host"),
    [
        ({}, "evil.example"),
        ({}, "localhost:{port}"),
        ({}, "127.0.0.1:1"),
        ({"Origin": "https://evil.example"}, None),
        ({"Origin": "null"}, None),
        ({"Origin": "http://127.0.0.1:1"}, None),
        ({"Sec-Fetch-Site": "cross-site"}, None),
        ({"Sec-Fetch-Site": "same-site"}, None),
    ],
)
def test_another_page_of_the_browser_can_neither_read_nor_drive_it(
    server: Server, headers: dict[str, str], host: str | None
) -> None:
    port = server.server_address[1]
    for method, path in (("GET", BASE), ("GET", "/_preview/state"), ("POST", f"{BASE}/starts")):
        body = b"{}" if method == "POST" else None
        status, answered, _ = ask(
            server, path, method=method, body=body, headers=headers, host=host and host.format(port=port)
        )
        assert status == 403, (method, path)
        assert "Access-Control-Allow-Origin" not in answered


def test_it_serves_its_own_files_and_no_path_of_the_disk(server: Server, plugin: Path) -> None:
    assert server.server_address[0] == "127.0.0.1"
    own = {"Origin": f"http://{server.authority}", "Sec-Fetch-Site": "same-origin"}
    assert ask(server, BASE, headers=own)[0] == 200
    for path in (
        "/_preview/../app_server.py",
        "/_preview/%2e%2e%2fapp_server.py",
        "/_preview//etc/passwd",
        "/plugin.yaml",
        "/apps/field-desk.yaml",
        "/a/preview/field-desk/../../plugin.yaml",
        "/api/v1/me/apps/preview/field-desk/../../../plugin.yaml",
        "/a/preview/field-desk/s/a/b",
    ):
        status, _, body = ask(server, path)
        assert status in (403, 404) and b"apiVersion" not in body and b"SPDX" not in body, path


def test_a_bad_save_shows_the_error_and_the_next_one_clears_it(
    server: Server, plugin: Path, said: list[str]
) -> None:
    good = (plugin / APP).read_text(encoding="utf-8")
    first = read(server, "/_preview/state")
    assert first["problems"] == []
    line = next(n for n, text in enumerate(good.splitlines(), 1) if "opens: reminders" in text)

    (plugin / APP).write_text(good.replace("opens: reminders", "opens: nowhere"), encoding="utf-8")
    bad = read(server, "/_preview/state")
    assert bad["version"] > first["version"]
    (problem,) = bad["problems"]
    assert (problem["file"], problem["line"]) == (APP, line)
    assert "`nowhere` is not a screen of the app" in problem["message"]
    assert said[-1].startswith(f"{APP}:{line}: ")
    assert ask(server, BASE)[0] == 503

    (plugin / APP).write_text(good.replace("title: Today", "title: [Today", 1), encoding="utf-8")
    broken = read(server, "/_preview/state")["problems"]
    assert broken[0]["file"] == APP and broken[0]["line"] > 1

    example = plugin / "examples" / "apps" / "field-desk.yaml"
    (plugin / APP).write_text(good, encoding="utf-8")
    kept = example.read_text(encoding="utf-8")
    example.write_text(kept.replace("state: dropped", "state: gone"), encoding="utf-8")
    (problem,) = read(server, "/_preview/state")["problems"]
    wrong = next(n for n, text in enumerate(kept.splitlines(), 1) if "state: dropped" in text)
    assert (problem["file"], problem["line"]) == ("examples/apps/field-desk.yaml", wrong)

    example.write_text(kept, encoding="utf-8")
    cleared = read(server, "/_preview/state")
    assert cleared["problems"] == [] and cleared["version"] > bad["version"]
    assert said[-1] == "reloaded"
    assert read(server, BASE)["screens"][0]["title"] == "Today"


def test_role_and_language_choose_what_is_seen(plugin: Path) -> None:
    office: World = load(plugin, role="office", language="fr")
    me = office.me()
    assert [s["title"] for s in me["screens"]] == ["Aujourd'hui", "New quote"]  # lang: fr-ok
    with pytest.raises(Exception, match="no role `boss`"):
        load(plugin, role="boss")


def test_from_an_empty_folder_to_a_screen_in_two_commands(tmp_path: Path) -> None:
    folder = tmp_path / "my-plugin"
    done = CliRunner().invoke(cli, ["app", "example", str(folder)])
    assert done.exit_code == 0, done.output
    assert load_directory(folder).warnings == ()
    world = load(folder)  # what `app preview` draws
    assert [s["waiting"] for s in world.me()["screens"]] == [2]
    cards = world.read_screen("today")["blocks"][0]["cards"]
    assert [card["title"] for card in cards] == ["Example name 1", "Example name 2"]


def test_example_writes_from_the_inputs_and_replaces_nothing_unasked(plugin: Path) -> None:
    written = plugin / "examples" / "apps" / "field-desk.yaml"
    again = CliRunner().invoke(cli, ["app", "example", str(plugin)])
    assert again.exit_code == 1 and "--force" in again.output
    forced = CliRunner().invoke(cli, ["app", "example", str(plugin), "--force"])
    assert forced.exit_code == 0, forced.output
    items = yaml.safe_load(written.read_text(encoding="utf-8"))["items"]
    assert {(i["workflow"], i["state"]) for i in items} == {("reminder", "drafted"), ("request", "open")}
    reminder = next(i for i in items if i["workflow"] == "reminder")
    assert set(reminder["fields"]) == {"client", "amount", "due_on", "message"}
    assert reminder["files"] == {"invoice": "pdf"}
    assert load(plugin).me()["screens"][1]["waiting"] == 2


def test_example_leaves_empty_what_the_app_writes_first() -> None:
    from tranibor_cli.apps import example_of
    from tranibor_core.dsl import parse_workflow

    workflow, _ = parse_workflow(
        """
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: note
  version: 1
  inputs: { type: object, properties: { name: { type: string }, message: { type: string } } }
actors: { owner: { type: human, group: owner } }
states: { drafted: { display: To send, kind: wait }, sent: { display: Sent, terminal: true } }
transitions: [{ id: t-send, from: drafted, to: sent, by: owner }]
"""
    )
    choice = {"transition": "t-send", "edit": [{"field": "message", "write": "Hello {fields.name}"}]}
    waiting = {"source": {"workflow": "note", "states": ["drafted"]}, "choices": [choice]}
    over = {"source": {"workflow": "note", "states": ["sent"]}}
    items = example_of({"screens": [{"blocks": [waiting, over]}]}, {"note": workflow})["items"]
    assert {i["state"]: "message" in i["fields"] for i in items} == {"drafted": False, "sent": True}


def test_example_data_is_not_packed_and_the_validator_says_when_it_is(plugin: Path) -> None:
    assert not any(ref.startswith("examples/") for ref in load_directory(plugin).files)
    manifest = plugin / "plugin.yaml"
    document = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    shipped = plugin / "examples" / "apps" / "skill"
    shipped.mkdir()
    (shipped / "SKILL.md").write_text("---\nname: skill\ndescription: A skill.\n---\nText.\n", "utf-8")
    document["contents"]["skills"] = ["examples/apps/skill"]
    manifest.write_text(yaml.safe_dump(document), encoding="utf-8")
    assert any("example data" in warning for warning in load_directory(plugin).warnings)


def test_preview_refuses_a_width_or_a_language_it_does_not_have(plugin: Path) -> None:
    for option in (["--width", "500"], ["--language", "de"]):
        refused = CliRunner().invoke(cli, ["app", "preview", str(plugin), "--no-open", *option])
        assert refused.exit_code == 1 and "one of" in refused.output


def test_a_width_frames_the_app(plugin: Path) -> None:
    framed = Server(Preview(plugin, lambda: load(plugin), lambda _: None), width=360)
    thread = threading.Thread(target=framed.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    try:
        status, _, page = ask(framed, "/")
        assert status == 200 and b"width:360px" in page and b'src="/a/preview/field-desk/s"' in page
    finally:
        framed.shutdown()
        framed.server_close()
