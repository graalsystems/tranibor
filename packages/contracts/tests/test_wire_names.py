"""The wire names (ADR 0226). Round R7's window closed in 0.34.0: the former names are neither read nor
written; what still reads a former `apiVersion` is `tranibor_contracts.recorded`."""

from __future__ import annotations

import pathlib

import pytest
from pydantic import ValidationError
from tranibor_contracts import Policy, Workflow, delivery, recorded, wire
from tranibor_contracts.open_lists import STORED


def test_a_header_is_read_under_its_new_name_only() -> None:
    assert wire.header("Secret") == "X-Tranibor-Secret"
    assert wire.read_header({"x-tranibor-secret": "new", "x-choregos-secret": "old"}, "Secret") == "new"
    assert wire.read_header({"X-Choregos-Secret": "old"}, "Secret") == "", "the former name is not read"
    assert wire.read_header({"X-Choregos-Secret": "old", "X-Tranibor-Secret": ""}, "Secret") == ""
    assert wire.read_header({}, "Secret", "none") == "none"
    for gone in ("former_header", "both_headers", "with_twin_headers", "header_names"):
        assert not hasattr(wire, gone), gone


def test_the_access_key_of_a_tool_is_read_under_its_new_name_only() -> None:
    assert wire.read_access({"x-tranibor-access": "write", "x-choregos-access": "read"}) == "write"
    assert wire.read_access({"x-choregos-access": "approval"}) is None
    assert wire.PLATFORM_KEY_PREFIXES == ("x-tranibor-",)


def test_only_the_new_api_versions_are_the_platform_s() -> None:
    assert wire.is_api_version("tranibor/v1") and not wire.is_api_version("choregos/v1")
    assert wire.is_kube_api_version("tranibor.dev/v1alpha1")
    assert not wire.is_kube_api_version("choregos.dev/v1alpha1")
    assert wire.API_VERSION == "tranibor/v1" and wire.KUBE_API_VERSION == "tranibor.dev/v1alpha1"


_WORKFLOW = {
    "kind": "Workflow",
    "metadata": {"name": "w", "version": 1},
    "actors": {"owner": {"type": "human", "group": "po"}},
    "states": {"inbox": {"display": "Inbox"}, "done": {"display": "Done", "terminal": True}},
    "transitions": [{"id": "t1", "from": "inbox", "to": "done", "by": "owner"}],
}


def test_a_document_sent_under_the_former_api_version_is_refused() -> None:
    with pytest.raises(ValidationError, match="tranibor/v1"):
        Workflow.model_validate({**_WORKFLOW, "apiVersion": "choregos/v1"})
    with pytest.raises(ValidationError, match="tranibor/v1"):
        Policy.model_validate({"apiVersion": "choregos/v1", "metadata": {"name": "p", "version": 1}})


def test_a_stored_or_recorded_document_under_the_former_api_version_is_still_read() -> None:
    """A stored workflow version is never rewritten (a work item pins its digest), and a running workflow's
    history carries its definition as it was written: the interpreter reads both in the stored context."""
    stored = Workflow.model_validate({**_WORKFLOW, "apiVersion": "choregos/v1"}, context={STORED: True})
    assert stored.apiVersion == "tranibor/v1"
    policy = Policy.model_validate(
        {"apiVersion": "choregos/v1", "metadata": {"name": "p", "version": 1}}, context={STORED: True}
    )
    assert policy.apiVersion == "tranibor/v1"
    assert recorded.fold_api_version({"apiVersion": "choregos/v1", "kind": "Plugin"}) == {
        "apiVersion": "tranibor/v1",
        "kind": "Plugin",
    }
    assert recorded.fold_api_version({"apiVersion": "v2"}) == {"apiVersion": "v2"}


def test_labels_are_read_under_the_new_family_only() -> None:
    assert wire.read_label({"choregos.dev/org": "old"}, "org") is None
    assert wire.read_label({"tranibor.dev/org": "new", "choregos.dev/org": "old"}, "org") == "new"
    assert wire.read_label({"choregos/run-id": "r"}, "run-id", domain=False) is None
    assert wire.read_label({"tranibor/run-id": "r"}, "run-id", domain=False) == "r"
    assert wire.read_label(None, "org") is None


def test_a_group_is_emitted_new_only_and_still_read_under_the_former_prefix() -> None:
    """The platform's own producers emit `tranibor:` only since 0.34.0; the former prefix is still read,
    because the chart's embedded identity provider imported its realm's groups under it (stored state)."""
    assert wire.group("acme", "architects") == "tranibor:acme:architects"
    assert wire.group_org_and_name("tranibor:acme:architects") == ("acme", "architects")
    assert wire.group_org_and_name("choregos:acme:architects") == ("acme", "architects")
    assert wire.group_org_and_name("architects") is None
    assert wire.group_org_and_name("tranibor:acme") is None
    assert wire.strip_group_prefix("choregos:acme:x") == "acme:x"
    assert not hasattr(wire, "group_names"), "nothing emits the former prefix any more"


def test_a_new_embedded_realm_names_its_groups_under_the_platforms_prefix() -> None:
    """The chart's realm says `tranibor:`. The former prefix stays read for the realms an earlier chart
    imported (once, never again): `GROUP_PREFIXES` loses it when operators have renamed their groups."""
    realm = (
        pathlib.Path(__file__).resolve().parents[3]
        / "charts/tranibor/charts/keycloak/templates/keycloak.yaml"
    )
    assert f'printf "{wire.GROUP_PREFIX}%s:%s"' in realm.read_text(encoding="utf-8")
    assert (wire.GROUP_PREFIX, f"{wire.FORMER_NAME}:") == wire.GROUP_PREFIXES


def test_a_cookie_has_its_new_name_only() -> None:
    assert wire.cookie("session") == "tranibor_session"
    for gone in ("former_cookie", "read_cookie", "cookie_names"):
        assert not hasattr(wire, gone), gone


def test_a_marker_is_written_and_found_under_its_new_name_only() -> None:
    assert wire.marker("origin") == "<!-- tranibor:origin -->"
    assert wire.marker("status", html=False) == "[tranibor:status]"
    assert not wire.has_marker("x <!-- choregos:origin --> y", "origin")
    assert wire.has_marker("<!-- tranibor:origin -->", "origin")
    assert not wire.has_marker("<!-- tranibor:delivered -->", "origin")
    assert not wire.has_marker(None, "origin")
    assert not wire.has_marker("[choregos:status] text", "status", html=False)
    assert wire.carries_marker("x\n<!-- tranibor:status -->\nnew", "<!-- tranibor:status -->")
    assert not wire.carries_marker("x\n<!-- choregos:status -->\nold", "<!-- tranibor:status -->")
    assert not wire.carries_marker(None, "<!-- tranibor:status -->")
    assert wire.ANY_MARKER.search("<!-- tranibor:human -->")
    assert not wire.ANY_MARKER.search("<!-- choregos:human -->")


def test_the_schemas_accept_the_new_api_version_only_and_name_themselves_tranibor() -> None:
    from tranibor_contracts import load_schema

    for name in ("workflow", "policy", "plugin", "plugin-index", "template", "assistant"):
        schema = load_schema(f"{name}.schema.json")
        assert schema["$id"].startswith(wire.SCHEMA_ID_BASE), name
        assert schema["properties"]["apiVersion"]["const"] == wire.API_VERSION, name


def test_the_a2a_extension_and_the_robots_tokens_are_the_new_ones_only() -> None:
    assert wire.A2A_SKILL_FIELDS_EXTENSION == "https://tranibor.dev/a2a/extensions/skill-fields/v1"
    assert wire.ROBOTS_TOKENS == ("TraniborKnowledge", "Tranibor")
    for gone in ("A2A_SKILL_FIELDS_EXTENSIONS", "FORMER_ROBOTS_TOKENS", "FORMER_PROBLEM_BASE"):
        assert not hasattr(wire, gone), gone


# ─── round R9c: what the product shows, posts and loads (ADR 0226) ──────────────────────────────────
# The former forms were read until 0.33.x; since 0.34.0 they are refused or ignored.


def test_the_a2a_block_is_written_and_read_under_the_new_key_only() -> None:
    assert wire.a2a_metadata({"state": "inbox"}) == {"tranibor": {"state": "inbox"}}
    assert wire.read_a2a_metadata({"tranibor": {"skill": "new"}, "choregos": {"skill": "old"}}) == {
        "skill": "new"
    }
    assert wire.read_a2a_metadata({"choregos": {"skill": "old"}}) == {}, "the former key is not read"
    assert wire.read_a2a_metadata({"tranibor": "not a block", "choregos": {"skill": "old"}}) == {}
    assert wire.read_a2a_metadata(None) == {}


def test_a_state_label_is_the_new_prefix_and_the_former_one_is_only_ever_removed() -> None:
    assert wire.state_label("inbox") == "tranibor:inbox"
    assert wire.is_state_label("tranibor:inbox") and wire.is_state_label("tranibor::implement")
    assert not wire.is_state_label("choregos:inbox") and not wire.is_state_label("choregos::implement")
    assert not wire.is_state_label("agent-ready") and not wire.is_state_label("source:tranibor")
    assert wire.is_former_state_label("choregos::implement") and not wire.is_former_state_label("agent-ready")
    assert wire.former_state_label("tranibor:inbox") == "choregos:inbox"
    assert wire.former_state_label("tranibor::implement") == "choregos::implement"
    assert wire.former_state_label("choregos:inbox") is None, "a former label has no former form"
    assert wire.former_state_label("agent-ready") is None


def test_a_check_is_posted_under_the_new_name_and_a_former_chat_button_is_not_the_platform_s() -> None:
    assert wire.check_name("scope") == "tranibor/scope"
    assert wire.chat_action("approve") == "tranibor:approve"
    assert wire.chat_action_name("tranibor:approve") == "approve"
    assert wire.chat_action_name("choregos:open") is None
    assert wire.chat_action_name("someone-else") is None
    assert wire.MCP_CLIENT_NAME == "tranibor"
    assert wire.COMMAND_WORD == "tranibor"


def _distribution(root: pathlib.Path, name: str, groups: list[str]) -> None:
    info = root / f"{name}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n", encoding="utf-8")
    sections = "".join(f"[{group}]\n{name} = {name}:{group.split('.')[0]}\n" for group in groups)
    (info / "entry_points.txt").write_text(sections, encoding="utf-8")


def test_the_new_entry_point_group_is_read_and_a_name_registered_under_both_loads_once(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _distribution(tmp_path, "r9c_new", ["tranibor.r9c"])
    _distribution(tmp_path, "r9c_both", ["tranibor.r9c", "choregos.r9c"])
    monkeypatch.syspath_prepend(str(tmp_path))
    found = wire.entry_points("tranibor.r9c")
    assert sorted(p.name for p in found) == ["r9c_both", "r9c_new"], "each name once"
    assert next(p for p in found if p.name == "r9c_both").value == "r9c_both:tranibor", "from the new group"


def test_a_package_registered_under_the_former_group_only_is_refused_by_name(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _distribution(tmp_path, "r9c_new", ["tranibor.r9c"])
    _distribution(tmp_path, "r9c_former", ["choregos.r9c"])
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(wire.FormerEntryPointGroupError) as refused:
        wire.entry_points("tranibor.r9c")
    message = str(refused.value)
    assert "r9c_former (r9c_former:choregos)" in message and "r9c_new" not in message
    assert "`choregos.r9c`" in message and "Register it under `tranibor.r9c`" in message


def test_an_event_is_read_back_under_the_new_type_only() -> None:
    """The `events` rows written under the former prefix are rewritten by 0.34.0's migration; a type under the
    former prefix is refused like any type that does not match (ADR 0226, R9c)."""
    from pydantic import ValidationError
    from tranibor_contracts import EVENT_TYPES, ChoregosEvent, EventType, TraniborEvent
    from tranibor_contracts.open_lists import STORED

    assert EVENT_TYPES.check("tranibor.run.finished") is EventType.RUN_FINISHED
    event = TraniborEvent.model_validate(
        {"source": "/tranibor/api", "type": "tranibor.run.finished", "data": {}}
    )
    assert event.type == EventType.RUN_FINISHED == "tranibor.run.finished"
    assert TraniborEvent.emit(EventType.RUN_FINISHED).type == "tranibor.run.finished", "emitted new only"
    with pytest.raises(ValueError, match="unknown event type"):
        EVENT_TYPES.check("choregos.run.finished")
    with pytest.raises(ValidationError):
        TraniborEvent.model_validate(
            {"source": "/tranibor/api", "type": "choregos.run.finished", "data": {}}, context={STORED: True}
        )
    with pytest.raises(ValueError, match="must match"):
        EVENT_TYPES.declare("choregos.r9c.declared", plugin="r9c")
    assert ChoregosEvent is TraniborEvent, "the former class name is another round's (ADR 0226)"


@pytest.mark.parametrize(
    "branch", ["tranibor/123-credit-notes", "refs/heads/tranibor/123", "choregos/123-credit-notes"]
)
def test_a_work_branch_names_its_work_item_under_either_prefix(branch: str) -> None:
    """Every project created before the default moved keeps the `choregos/` its configuration states: its
    pull requests and CI runs still reach their work item."""
    assert delivery.work_item_number(branch) == "123"


@pytest.mark.parametrize(
    "branch", ["", None, "main", "fix/123", "tranibor/LEARNING-210", "netops/0123456789ab"]
)
def test_a_branch_without_a_number_under_the_prefix_names_no_work_item(branch: str | None) -> None:
    assert delivery.work_item_number(branch) is None


def test_a_new_repository_s_branches_begin_with_the_product_s_name() -> None:
    """The default moves; a prefix the configuration states, the former one included, is kept as it is."""
    url = "https://github.com/acme/billing.git"
    assert delivery.RepoConfig(url=url).branch_prefix == "tranibor/"
    assert delivery.RepoConfig(url=url, branch_prefix="choregos/").branch_prefix == "choregos/"
