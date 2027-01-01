"""The examples must validate against both the JSON Schemas and the Python models.

This test is what prevents drift between `schemas/*.json`, `openapi.yaml` and `tranibor_contracts.*`.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import tranibor_contracts as contracts
import yaml
from jsonschema import Draft202012Validator, RefResolver
from tranibor_contracts import (
    ChatEvent,
    ContextPack,
    ContextPolicy,
    DecisionRecord,
    DemoHistory,
    Finding,
    HumanDecision,
    InboundEvent,
    ModelRef,
    Policy,
    ProjectConfig,
    RenderCheck,
    StageInput,
    StageResult,
    ToolScripts,
    ToolsPolicy,
    ToolsRef,
    Workflow,
)
from tranibor_contracts.stage import MAX_CONCURRENT_TOOL_CALLS

SCHEMAS = contracts.schemas_dir()
EXAMPLES = SCHEMAS / "examples"


def _validator(schema_name: str) -> Draft202012Validator:
    schema = contracts.load_schema(schema_name)
    store = {}
    for name in contracts.SCHEMA_FILES:
        sub = contracts.load_schema(name)
        store[sub["$id"]] = sub
        store[name] = sub
    resolver = RefResolver(base_uri=schema["$id"], referrer=schema, store=store)
    return Draft202012Validator(schema, resolver=resolver)


def _load(example: str) -> Any:
    with (EXAMPLES / example).open(encoding="utf-8") as fh:
        return json.load(fh)


def test_all_declared_schemas_exist() -> None:
    for name in contracts.SCHEMA_FILES:
        assert (SCHEMAS / name).exists(), name
    on_disk = {p.name for p in SCHEMAS.glob("*.json")}
    assert on_disk == set(contracts.SCHEMA_FILES), "SCHEMA_FILES and schemas/ have diverged"


@pytest.mark.parametrize(
    ("example", "schema_name"),
    [
        ("workflow.default-simple.json", "workflow.schema.json"),
        ("workflow.onboarding-actions.json", "workflow.schema.json"),
        ("policy.solo.json", "policy.schema.json"),
        ("project.example.json", "project.schema.json"),
        ("stage-input.example.json", "stage-input.schema.json"),
        ("stage-input.code-agent.example.json", "stage-input.schema.json"),
        ("stage-input.remote.example.json", "stage-input.schema.json"),
        ("stage-input.hosted.example.json", "stage-input.schema.json"),
        ("stage-input.prompt.example.json", "stage-input.schema.json"),
        ("stage-input.multi-repository.example.json", "stage-input.schema.json"),
        ("stage-result.example.json", "stage-result.schema.json"),
        ("finding.example.json", "finding.schema.json"),
        ("inbound-event.example.json", "inbound-event.schema.json"),
        ("human-decision.example.json", "human-decision.schema.json"),
        ("decision-record.example.json", "decision-record.schema.json"),
        ("context-pack.example.json", "context-pack.schema.json"),
        ("demo-history.example.json", "demo-history.schema.json"),
        ("chat-event.example.json", "chat-event.schema.json"),
        ("event.example.json", "event.schema.json"),
        ("ui-manifest.example.json", "ui-manifest.schema.json"),
        ("plugin.example.json", "plugin.schema.json"),
        ("app.example.json", "app.schema.json"),
        ("mailbox-message.example.json", "mailbox-message.schema.json"),
        ("plugin-server.example.json", "plugin-server.schema.json"),
        ("plugin-index.example.json", "plugin-index.schema.json"),
        ("plugin-evals.example.json", "plugin-evals.schema.json"),
        ("plugin-tracker-profile.example.json", "plugin-tracker-profile.schema.json"),
        ("plugin-profile.example.json", "plugin-profile.schema.json"),
        ("assistant.example.json", "assistant.schema.json"),
        ("conversation-evals.example.json", "conversation-evals.schema.json"),
        ("chat-event.example.json", "chat-event.schema.json"),
        ("web-push-payload.example.json", "web-push-payload.schema.json"),
        ("artifact-records.example.json", "artifact-records.schema.json"),
        ("recipe-parameters.example.json", "recipe-parameters.schema.json"),
        ("notice-webhook.example.json", "notice-webhook.schema.json"),
        ("agent-export.example.json", "agent-export.schema.json"),
        ("render-check.example.json", "render-check.schema.json"),
    ],
)
def test_example_matches_json_schema(example: str, schema_name: str) -> None:
    errors = sorted(_validator(schema_name).iter_errors(_load(example)), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{list(e.path)}: {e.message}" for e in errors)


@pytest.mark.parametrize(
    ("example", "model"),
    [
        ("workflow.default-simple.json", Workflow),
        ("workflow.onboarding-actions.json", Workflow),
        ("policy.solo.json", Policy),
        ("project.example.json", ProjectConfig),
        ("stage-input.example.json", StageInput),
        ("stage-input.code-agent.example.json", StageInput),
        ("stage-input.remote.example.json", StageInput),
        ("stage-input.hosted.example.json", StageInput),
        ("stage-input.prompt.example.json", StageInput),
        ("stage-input.multi-repository.example.json", StageInput),
        ("stage-result.example.json", StageResult),
        ("finding.example.json", Finding),
        ("inbound-event.example.json", InboundEvent),
        ("human-decision.example.json", HumanDecision),
        ("decision-record.example.json", DecisionRecord),
        ("context-pack.example.json", ContextPack),
        ("demo-history.example.json", DemoHistory),
        ("chat-event.example.json", ChatEvent),
        ("render-check.example.json", RenderCheck),
    ],
)
def test_example_matches_python_model(example: str, model: type) -> None:
    raw = _load(example)
    obj = model.model_validate(raw)
    dumped = obj.model_dump(mode="json", by_alias=True, exclude_none=True)
    # The model must not lose any key the example fills in.
    missing = {k for k, v in raw.items() if v is not None} - set(dumped)
    assert not missing, f"keys lost by {model.__name__}: {missing}"


def _nested_model(annotation: Any) -> type | None:
    """The Pydantic model hidden behind `X | None`, `list[X]`, `dict[str, X]`, otherwise None."""
    import typing

    from pydantic import BaseModel

    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    for arg in typing.get_args(annotation):
        found = _nested_model(arg)
        if found is not None:
            return found
    return None


def _schema_fields(node: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The properties of an object node, following `anyOf`/`oneOf` (a nullable field)."""
    if "properties" in node:
        return dict(node["properties"])
    for combination in ("anyOf", "oneOf", "allOf"):
        for branch in node.get(combination, []):
            if isinstance(branch, dict) and "properties" in branch:
                return dict(branch["properties"])
    return {}


class _Annotated:
    """A computed field's return type, read as a field's annotation."""

    def __init__(self, annotation: Any) -> None:
        self.annotation = annotation


def _compare(trail: str, node: dict[str, Any], model: type, gaps: list[str]) -> None:
    schema_fields = _schema_fields(node)
    if not schema_fields:
        return
    model_fields: dict[str, Any] = {
        (info.alias or name): info
        for name, info in model.model_fields.items()  # type: ignore[attr-defined]
        if info.exclude is not True  # read from a stored document, never written: the schema left it out
    }
    # A field the model derives and writes (a `delivery` section, ADR 0181 C2) is declared by the schema too.
    computed = {
        name: info.return_type
        for name, info in model.model_computed_fields.items()  # type: ignore[attr-defined]
    }
    model_fields.update({name: _Annotated(annotation) for name, annotation in computed.items()})
    missing_from_schema = set(model_fields) - set(schema_fields)
    # A plugin's section a model reads but does not write (`x-plugin`, ADR 0181 C2): a property of it.
    missing_from_model = {
        name
        for name in set(schema_fields) - set(model_fields)
        if not (schema_fields[name].get("x-plugin") and isinstance(getattr(model, name, None), property))
    }
    for name in sorted(missing_from_schema):
        gaps.append(f"{trail}.{name} : in the model {model.__name__}, absent from the schema")
    for name in sorted(missing_from_model):
        gaps.append(f"{trail}.{name} : in the schema, absent from the model {model.__name__}")
    for name in sorted(set(schema_fields) & set(model_fields)):
        sub_model = _nested_model(model_fields[name].annotation)
        if sub_model is not None:
            _compare(f"{trail}.{name}", schema_fields[name], sub_model, gaps)


@pytest.mark.parametrize(
    ("schema_name", "model"),
    [
        ("stage-result.schema.json", StageResult),
        ("stage-input.schema.json", StageInput),
        ("finding.schema.json", Finding),
        ("human-decision.schema.json", HumanDecision),
        ("policy.schema.json", Policy),
        ("chat-event.schema.json", ChatEvent),
        ("render-check.schema.json", RenderCheck),
    ],
)
def test_schema_and_model_declare_the_same_fields(schema_name: str, model: type) -> None:
    """The examples are not enough to prevent drift: they only exercise the fields they carry.
    A field added to the Python model and forgotten in the schema therefore passed every check:
    it happened on 2026-09-24 with `Evidence.facts`, which the schema rejected
    (`additionalProperties: false`) while the model accepted it. Here the declarations are
    compared, not an example."""
    gaps: list[str] = []
    _compare(schema_name.split(".", maxsplit=1)[0], contracts.load_schema(schema_name), model, gaps)
    assert not gaps, "\n".join(gaps)


def test_event_schema_knows_every_emitted_type() -> None:
    """`EventType` is what the platform EMITS; the schema, what a consumer accepts.

    They had diverged without anything turning red: `workflow_failed` and `tool.called` were
    emitted, and a consumer validating against the schema rejected them.
    """
    from tranibor_contracts.enums import EventType

    # An open list since round D of ADR 0181: the schema holds the pattern and names the core's types.
    node = contracts.load_schema("event.schema.json")["properties"]["type"]
    assert all(re.fullmatch(node["pattern"], t.value) and t.value in node["description"] for t in EventType)


def test_openapi_is_coherent() -> None:
    spec = contracts.load_openapi()
    assert spec["openapi"].startswith("3.1")
    operations = [
        op["operationId"]
        for path in spec["paths"].values()
        for verb, op in path.items()
        if verb in {"get", "post", "put", "patch", "delete"}
    ]
    assert len(operations) == len(set(operations)), "duplicate operationId"
    # Every internal reference points to an existing component.
    text = json.dumps(spec)
    for ref in {r for r in _iter_refs(spec) if r.startswith("#/")}:
        node: Any = spec
        for part in ref.removeprefix("#/").split("/"):
            assert part in node, f"broken reference: {ref}"
            node = node[part]
    assert "tranibor" in text


def test_openapi_external_refs_exist() -> None:
    spec = contracts.load_openapi()
    for ref in {r for r in _iter_refs(spec) if r.startswith("./")}:
        target = Path(contracts.contracts_dir() / ref.removeprefix("./"))
        assert target.exists(), f"referenced schema missing: {ref}"


def _iter_refs(node: Any) -> list[str]:
    out: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref" and isinstance(value, str):
                out.append(value)
            else:
                out.extend(_iter_refs(value))
    elif isinstance(node, list):
        for item in node:
            out.extend(_iter_refs(item))
    return out


def test_stage_result_helpers() -> None:
    result = StageResult.failure("agent injoignable", reason="agent_error")
    assert not result.ok
    assert result.status == "failed"
    assert ContextPack.empty("q").is_empty()


# ───────────────────────── context reduction (S37-02, ADR 0055) ─────────────────────────


def test_a_policy_without_context_reduces_nothing() -> None:
    policy = Policy.model_validate(_load("policy.solo.json"))
    assert "context" not in _load("policy.solo.json")
    for role in ("implement", "review", "triage"):
        assert not policy.context.for_role(role).active
    stage_input = StageInput.model_validate(_load("stage-input.example.json"))
    assert not stage_input.context.active


def test_a_role_override_changes_that_role_only() -> None:
    raw = _load("policy.solo.json") | {
        "context": {
            "shell_filter": "rtk",
            "compression": "headroom",
            "headroom_profile": "balanced",
            "on_unavailable": "fail",
            "rtk_exclude_commands": ["git diff"],
            "per_role": {"review": {"compression": "none"}},
        }
    }
    assert not list(_validator("policy.schema.json").iter_errors(raw))
    context = Policy.model_validate(raw).context
    implement, review = context.for_role("implement"), context.for_role("review")
    assert (implement.shell_filter, implement.compression) == ("rtk", "headroom")
    assert (review.shell_filter, review.compression) == ("rtk", "none")
    assert review.headroom_profile == "balanced" and review.on_unavailable == "fail"
    assert review.rtk_exclude_commands == ["git diff"]


def test_the_context_schema_and_model_declare_the_same_fields() -> None:
    """The `context` block, overrides included; the whole policy is compared above."""
    gaps: list[str] = []
    node = contracts.load_schema("policy.schema.json")["properties"]["context"]
    _compare("policy.context", node, ContextPolicy, gaps)
    assert not gaps, "\n".join(gaps)


def test_an_unknown_reduction_is_refused_by_the_schema_and_the_model() -> None:
    raw = _load("policy.solo.json") | {"context": {"compression": "zip"}}
    assert list(_validator("policy.schema.json").iter_errors(raw))
    with pytest.raises(ValueError, match="compression"):
        Policy.model_validate(raw)


# ───────────────────────── tool scripts (S57-05, ADR 0122) ─────────────────────────


def test_a_policy_without_tools_offers_no_scripts() -> None:
    assert "tools" not in _load("policy.solo.json")
    policy = Policy.model_validate(_load("policy.solo.json"))
    assert policy.tools.scripts is None, "it says nothing (S57-15)"
    assert policy.tools.max_concurrent_calls == 4
    for role in ("implement", "review", "triage"):
        assert policy.tools.for_role(role) is None
        assert policy.tools.said_for(role) is None
    stage_input = StageInput.model_validate(_load("stage-input.example.json"))
    assert stage_input.tools.scripts is None


def test_a_role_override_turns_scripts_off_or_bounds_them_for_that_role_only() -> None:
    raw = _load("policy.solo.json") | {
        "tools": {
            "scripts": "offer",
            "max_concurrent_calls": 4,
            "per_role": {"review": {"scripts": "off"}, "triage": {"max_concurrent_calls": 2}},
        }
    }
    assert not list(_validator("policy.schema.json").iter_errors(raw))
    tools = Policy.model_validate(raw).tools
    assert tools.for_role("review") is None
    assert tools.for_role("implement") == ToolScripts(max_concurrent_calls=4)
    assert tools.for_role("triage") == ToolScripts(max_concurrent_calls=2)
    only = Policy.model_validate(
        _load("policy.solo.json") | {"tools": {"per_role": {"plan": {"scripts": "offer"}}}}
    )
    assert only.tools.for_role("plan") == ToolScripts(max_concurrent_calls=4)
    assert only.tools.for_role("implement") is None, "the project's `off` holds for the other roles"


def test_what_the_policy_says_for_a_role_wins_over_the_agent_s_default() -> None:
    """S57-15 (ADR 0122 §9): the agent's default applies only where the policy says nothing for the role."""
    silent = ToolsPolicy()
    assert silent.for_role("implement", default="offer") == ToolScripts(max_concurrent_calls=4)
    assert silent.for_role("implement", default="off") is None
    assert silent.for_role("implement") is None, "no default: off, as before"
    said_off = ToolsPolicy.model_validate({"scripts": "off"})
    assert said_off.said_for("implement") == "off"
    assert said_off.for_role("implement", default="offer") is None, "an explicit off beats the agent's offer"
    said_offer = ToolsPolicy.model_validate({"scripts": "offer", "max_concurrent_calls": 3})
    assert said_offer.for_role("implement") == ToolScripts(max_concurrent_calls=3), "as before S57-15"
    assert said_offer.for_role("implement", default="off") == ToolScripts(max_concurrent_calls=3)
    per_role = ToolsPolicy.model_validate(
        {
            "per_role": {
                "review": {"scripts": "off"},
                "plan": {"scripts": "offer"},
                "triage": {"max_concurrent_calls": 2},
            }
        }
    )
    assert per_role.for_role("review", default="offer") is None, "the role's own off beats the agent's offer"
    assert per_role.for_role("plan", default="off") == ToolScripts(max_concurrent_calls=4)
    assert per_role.said_for("triage") is None, "a bound alone says nothing of the door"
    assert per_role.for_role("triage", default="offer") == ToolScripts(max_concurrent_calls=2)
    assert per_role.for_role("implement", default="offer") == ToolScripts(max_concurrent_calls=4)


def test_a_stored_policy_means_what_it_meant() -> None:
    """S57-15 changes the default of `tools.scripts` from `off` to "says nothing", and nothing a stored
    policy says: a document stored by 0.23.0 to 0.24.0 (`model_dump(exclude_none=True)` with the old default
    written out) still says `off`; one stored before 0.23.0 (no `tools`) or by 0.24.1 without `scripts` says
    nothing, and without an agent's default both are off, as they were. A policy that does not write
    `scripts` is stored without it, and one that writes `off` keeps it."""
    as_0_24_0 = _load("policy.solo.json") | {
        "tools": {"scripts": "off", "max_concurrent_calls": 4, "per_role": {}}
    }
    old = Policy.model_validate(as_0_24_0).tools
    assert old.said_for("implement") == "off" and old.for_role("implement", default="offer") is None
    before_tools = Policy.model_validate(_load("policy.solo.json")).tools
    assert before_tools.said_for("implement") is None and before_tools.for_role("implement") is None
    silent = Policy.model_validate(_load("policy.solo.json") | {"tools": {"max_concurrent_calls": 2}})
    stored = silent.model_dump(mode="json", exclude_none=True)["tools"]
    assert stored == {"max_concurrent_calls": 2, "per_role": {}}, "`None` is never written out"
    assert (
        Policy.model_validate(_load("policy.solo.json") | {"tools": stored}).tools.said_for("implement")
        is None
    )
    explicit = Policy.model_validate(_load("policy.solo.json") | {"tools": {"scripts": "off"}})
    assert explicit.model_dump(mode="json", exclude_none=True)["tools"]["scripts"] == "off"
    for document in (as_0_24_0, _load("policy.solo.json") | {"tools": stored}):
        assert not list(_validator("policy.schema.json").iter_errors(document))
    nulled = _load("policy.solo.json") | {"tools": {"scripts": None}}
    assert not list(_validator("policy.schema.json").iter_errors(nulled)), "a full dump writes `null`"
    assert Policy.model_validate(nulled).tools.said_for("implement") is None


def test_the_tools_schema_and_model_declare_the_same_fields() -> None:
    """The policy's `tools` block, overrides included, and the stage input's `tools.scripts`; the whole
    policy and stage input are compared above."""
    gaps: list[str] = []
    _compare(
        "policy.tools", contracts.load_schema("policy.schema.json")["properties"]["tools"], ToolsPolicy, gaps
    )
    _compare(
        "stage-input.tools",
        contracts.load_schema("stage-input.schema.json")["properties"]["tools"],
        ToolsRef,
        gaps,
    )
    assert not gaps, "\n".join(gaps)
    node = contracts.load_schema("policy.schema.json")["properties"]["tools"]["properties"]
    assert set(node) == {"scripts", "max_concurrent_calls", "per_role"}
    assert "default" not in node["scripts"] and ToolsPolicy().scripts is None, "absent: it says nothing"
    assert node["scripts"]["enum"] == ["off", "offer", None]
    bound = node["max_concurrent_calls"]
    assert (bound["minimum"], bound["maximum"], bound["default"]) == (1, MAX_CONCURRENT_TOOL_CALLS, 4)
    scripts = contracts.load_schema("stage-input.schema.json")["properties"]["tools"]["properties"]["scripts"]
    assert scripts["properties"]["max_concurrent_calls"]["maximum"] == MAX_CONCURRENT_TOOL_CALLS


@pytest.mark.parametrize(
    "tools",
    [
        {"scripts": "on"},
        {"scripts": True},
        {"max_concurrent_calls": 0},
        {"max_concurrent_calls": 17},
        {"per_role": {"review": {"scripts": "always"}}},
        {"per_role": {"review": {"max_concurrent_calls": 32}}},
        {"bridge": "on"},
    ],
)
def test_a_tools_value_outside_the_contract_is_refused_by_the_schema_and_the_model(
    tools: dict[str, Any],
) -> None:
    raw = _load("policy.solo.json") | {"tools": tools}
    assert list(_validator("policy.schema.json").iter_errors(raw))
    with pytest.raises(ValueError, match="tools"):
        Policy.model_validate(raw)


def test_a_stage_input_with_tool_scripts_validates_against_the_schema_and_the_model() -> None:
    raw = _load("stage-input.example.json")
    raw["tools"] = {**raw.get("tools", {}), "scripts": {"max_concurrent_calls": 3}}
    assert not list(_validator("stage-input.schema.json").iter_errors(raw))
    assert StageInput.model_validate(raw).tools.scripts == ToolScripts(max_concurrent_calls=3)
    raw["tools"]["scripts"] = {"max_concurrent_calls": 3, "mode": "offer"}
    assert list(_validator("stage-input.schema.json").iter_errors(raw)), "off is absent, not a mode"
    with pytest.raises(ValueError, match="mode"):
        StageInput.model_validate(raw)


def test_an_unquoted_off_in_a_yaml_policy_reads_as_off() -> None:
    """YAML 1.1 (PyYAML) reads `scripts: off` as false: what the author wrote is `off`."""
    import yaml

    raw = yaml.safe_load("tools:\n  scripts: off\n  per_role:\n    review: { scripts: off }\n")
    assert raw["tools"]["scripts"] is False, "the YAML reading this test is about"
    tools = Policy.model_validate(_load("policy.solo.json") | raw).tools
    assert tools.scripts == "off" and tools.per_role["review"].scripts == "off"
    with pytest.raises(ValueError, match="scripts"):
        Policy.model_validate(_load("policy.solo.json") | {"tools": {"scripts": True}})


def _edition_validator() -> Draft202012Validator:
    spec = contracts.load_openapi()
    schema = spec["paths"]["/edition"]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    return Draft202012Validator(schema)


def test_the_edition_schema_accepts_the_community_and_the_enterprise_shapes() -> None:
    validator = _edition_validator()
    base = {"edition": "community", "features": [], "version": "0.17.16"}
    validator.validate(base)  # an older core, without the two new fields, stays valid
    validator.validate({**base, "publisher": None, "edition_version": None})
    validator.validate({**base, "edition": "enterprise", "publisher": "Acme", "edition_version": "0.2.0"})
    # the about panel's fields: all optional, so an older core stays valid
    validator.validate(
        {**base, "licence": "Apache-2.0", "edition_licence": None, "build": {"revision": None}}
    )
    validator.validate(
        {
            **base,
            "edition": "enterprise",
            "licence": "Apache-2.0",
            "edition_licence": "Acme Corp EULA",
            "build": {"revision": "0123abc"},
        }
    )
    # whether pages run (ADR 0301), optional like the rest
    validator.validate({**base, "pages": {"available": True, "reason": None}})
    validator.validate({**base, "pages": {"available": False, "reason": "no_content_origin"}})


@pytest.mark.parametrize(
    "extra",
    [
        {"publisher": 3},
        {"edition_version": 3},
        {"publisher": "x" * 81},
        {"edition_licence": 3},
        {"edition_licence": "x" * 81},
        {"licence": 3},
        {"build": {}},
        {"build": {"revision": "NOT-A-SHA"}},
        {"build": {"revision": "abc"}},
        {"pages": {"available": False}},
        {"pages": {"available": "no", "reason": None}},
        {"pages": {"available": False, "reason": "because"}},
    ],
)
def test_the_edition_schema_refuses_a_malformed_publisher_or_version(extra: dict[str, Any]) -> None:
    from jsonschema import ValidationError

    with pytest.raises(ValidationError):
        _edition_validator().validate({"edition": "community", "features": [], "version": "1", **extra})


def test_stage_input_carries_the_resolved_memories() -> None:
    """S40-11: the example holds two memories, the model reads them, the schema refuses unknown fields."""
    example = _load("stage-input.example.json")
    assert [m["label"] for m in example["memories"]] == ["global:security-lessons", "project:shared"]
    parsed = contracts.StageInput.model_validate(example)
    assert [(m.label, m.mode) for m in parsed.memories] == [
        ("global:security-lessons", "read"),
        ("project:shared", "write"),
    ]
    bad = {**example, "memories": [{**example["memories"][0], "surprise": 1}]}
    assert list(_validator("stage-input.schema.json").iter_errors(bad))
    # Before S40-11 a stage input had none: the field defaults to an empty list.
    legacy = {k: v for k, v in example.items() if k != "memories"}
    assert contracts.StageInput.model_validate(legacy).memories == []


def test_a_context_pack_item_may_name_its_memory() -> None:
    item = contracts.MemoryItem(kind="decision", subject="s", content="c", memory="global:lessons")
    assert item.memory == "global:lessons"
    assert contracts.MemoryItem(kind="decision", subject="s", content="c").memory is None
    pack = _load("context-pack.example.json")
    pack["memories"][0]["memory"] = "global:lessons"
    assert not list(_validator("context-pack.schema.json").iter_errors(pack))


def test_the_network_fields_exist_in_the_models_and_the_schemas_with_the_same_defaults() -> None:
    """ADR 0070: `NetworkPolicy` grew a deny list, rates and a built-in web tools switch; `Permissions`
    carries them to the runner. A default that differs between model and schema would make the two
    disagree on what an old file means."""
    from tranibor_contracts import Permissions
    from tranibor_contracts.policy import NetworkPolicy

    policy_props = contracts.load_schema("policy.schema.json")["properties"]["sandbox"]["properties"][
        "network"
    ]["properties"]
    assert set(policy_props) == set(NetworkPolicy.model_fields)
    defaults = NetworkPolicy()
    assert defaults.deny_domains == [] and defaults.builtin_web_tools == "allow"
    assert defaults.per_host_per_minute is None and defaults.per_run_per_minute is None
    assert policy_props["builtin_web_tools"]["default"] == defaults.builtin_web_tools

    perms = contracts.load_schema("stage-input.schema.json")["properties"]["permissions"]["properties"]
    for name in ("deny_domains", "egress", "builtin_web_tools"):
        assert name in perms and name in Permissions.model_fields
    fresh = Permissions()
    assert fresh.egress == "unlisted" and fresh.builtin_web_tools is True and fresh.deny_domains == []
    assert perms["egress"]["default"] == "unlisted" and perms["builtin_web_tools"]["default"] is True


def test_the_policy_and_a_stage_input_with_the_new_network_keys_validate_against_the_schemas() -> None:
    policy = _load("policy.solo.json")
    policy["sandbox"]["network"].update(
        {"deny_domains": ["x.example"], "per_host_per_minute": 30, "builtin_web_tools": "deny"}
    )
    assert not list(_validator("policy.schema.json").iter_errors(policy))
    Policy.model_validate(policy)
    policy["sandbox"]["network"]["per_host_per_minute"] = 0
    assert list(_validator("policy.schema.json").iter_errors(policy))

    stage = _load("stage-input.example.json")
    stage["permissions"].update(
        {"deny_domains": ["x.example"], "egress": "listed", "builtin_web_tools": False}
    )
    assert not list(_validator("stage-input.schema.json").iter_errors(stage))
    StageInput.model_validate(stage)


def test_a_missed_status_comment_is_an_event_of_the_work_item() -> None:
    """S62-20: once the status comment is best-effort (S62-17), a comment the tracker did not take is
    published, so a person sees why the board may lag."""
    from tranibor_contracts.enums import EventType

    missed = "tranibor.workitem.status_comment_missed"
    assert EventType.WORKITEM_STATUS_COMMENT_MISSED.value == missed
    assert missed in contracts.load_schema("event.schema.json")["properties"]["type"]["description"]


def test_what_a_workflow_publishes_is_an_event_of_the_work_item() -> None:
    """S95-12: an output a workflow shared with an audience, and one it did not, with the reason."""
    from tranibor_contracts.enums import EventType

    said = contracts.load_schema("event.schema.json")["properties"]["type"]["description"]
    for member, name in (
        (EventType.WORKITEM_OUTPUT_PUBLISHED, "tranibor.workitem.output_published"),
        (EventType.WORKITEM_OUTPUT_NOT_PUBLISHED, "tranibor.workitem.output_not_published"),
        (EventType.WORKITEM_START_WHEN_UNBLOCKED, "tranibor.workitem.start_when_unblocked"),
    ):
        assert member.value == name and name in said


def test_a_comment_on_a_work_item_is_an_event_of_it() -> None:
    from tranibor_contracts.enums import EventType

    assert EventType.WORKITEM_COMMENTED.value == "tranibor.workitem.commented"
    said = contracts.load_schema("event.schema.json")["properties"]["type"]["description"]
    assert EventType.WORKITEM_COMMENTED.value in said


def test_the_network_denied_event_is_declared_and_the_openapi_names_the_four_operations() -> None:
    from tranibor_contracts.enums import EventType

    assert EventType.NETWORK_DENIED.value == "tranibor.network.denied"
    assert (
        "tranibor.network.denied"
        in contracts.load_schema("event.schema.json")["properties"]["type"]["description"]
    )
    spec = contracts.load_openapi()
    operations = {
        op["operationId"]
        for path in spec["paths"].values()
        for verb, op in path.items()
        if verb in {"get", "post"}
    }
    assert {
        "getRunNetwork",
        "postRunNetworkDecisions",
        "getProjectNetwork",
        "getNetworkActivity",
    } <= operations
    agent = spec["components"]["schemas"]["AgentSpec"]["properties"]["network"]
    assert agent == {"$ref": "#/components/schemas/AgentNetwork"}


def test_admin_section_block_permission_is_optional_and_a_string() -> None:
    """S42-02: every block kind may carry its own permission; a non-string is refused."""
    validator = _validator("ui-manifest.schema.json")
    section = _load("ui-manifest.example.json")
    assert any("permission" in block for block in section["blocks"])
    assert not list(validator.iter_errors(section))
    for block in section["blocks"]:
        broken = {**section, "blocks": [{**block, "permission": 7}]}
        assert list(validator.iter_errors(broken)), block["kind"]
    bare = {
        **section,
        "blocks": [{k: v for k, v in b.items() if k != "permission"} for b in section["blocks"]],
    }
    assert not list(validator.iter_errors(bare))


def test_an_asset_property_names_where_its_file_goes() -> None:
    """S42-13: `format: asset` needs an `x-upload` path; accept and size limits are typed."""
    validator = _validator("ui-manifest.schema.json")
    section = _load("ui-manifest.example.json")
    form = section["blocks"][0]
    asset = form["schema"]["properties"]["badge"]
    assert asset["format"] == "asset"
    assert not list(validator.iter_errors(section))

    def with_badge(badge: dict) -> dict:
        schema = {**form["schema"], "properties": {"badge": badge}}
        return {**section, "blocks": [{**form, "schema": schema}]}

    without_upload = {k: v for k, v in asset.items() if k != "x-upload"}
    assert list(validator.iter_errors(with_badge(without_upload)))
    assert list(validator.iter_errors(with_badge({**asset, "x-upload": "https://elsewhere/up"})))
    assert list(validator.iter_errors(with_badge({**asset, "x-max-bytes": 0})))
    assert list(validator.iter_errors(with_badge({**asset, "x-accept": ["png"]})))
    assert list(validator.iter_errors(with_badge({**asset, "type": "object"})))
    # A plain string property is untouched.
    assert not list(validator.iter_errors(with_badge({"type": "string"})))


def test_an_asset_property_may_say_where_its_file_is_described_and_downloaded() -> None:
    """S95-21: `x-details` and `x-download` are optional relative paths, `{org}` and `{ref}` their only
    placeholders."""
    validator = _validator("ui-manifest.schema.json")
    section = _load("ui-manifest.example.json")
    form = section["blocks"][0]
    asset = form["schema"]["properties"]["badge"]

    def with_badge(badge: dict) -> dict:
        schema = {**form["schema"], "properties": {"badge": badge}}
        return {**section, "blocks": [{**form, "schema": schema}]}

    served = {
        "x-details": "/orgs/{org}/files/{ref}/details",
        "x-download": "/orgs/{org}/files/{ref}",
    }
    assert not list(validator.iter_errors(with_badge({**asset, **served})))
    for key in served:
        assert not list(validator.iter_errors(with_badge({**asset, key: "/orgs/{org}/badge/meta"})))
        for refused in ("https://elsewhere/{ref}", "files/{ref}", "/orgs/{org}/files/{id}", "/files/{ref", 7):
            assert list(validator.iter_errors(with_badge({**asset, key: refused}))), (key, refused)


def test_a_section_completes_a_page_of_the_core_and_carries_its_texts() -> None:
    """S95-18: `page` is a closed list, `texts` a map of texts per language other than English."""
    validator = _validator("ui-manifest.schema.json")
    section = _load("ui-manifest.example.json")
    french = {"settings": "r\u00e9glages"}
    assert not list(validator.iter_errors({**section, "page": "artifacts", "texts": {"fr": french}}))
    for refused in (
        {"page": "members"},
        {"texts": {}},
        {"texts": {"fr": {}}},
        {"texts": {"en": french}},
        {"texts": {"fr": {"settings": ""}}},
        {"texts": {"fr": {"settings": {"title": "no"}}}},
    ):
        assert list(validator.iter_errors({**section, **refused})), refused


def test_a_form_block_declares_read_only_facts_and_exclusions() -> None:
    """#2955, #2956: `facts` (read-only values) and `excludes` (titles of sibling forms) on a form block."""
    validator = _validator("ui-manifest.schema.json")
    section = _load("ui-manifest.example.json")
    form = section["blocks"][0]
    assert form["facts"] == [{"key": "base_url", "label": "SCIM base URL", "format": "url"}]
    assert not list(validator.iter_errors(section))

    def with_form(**extra: Any) -> dict[str, Any]:
        return {**section, "blocks": [{**form, **extra}, *section["blocks"][1:]]}

    assert not list(validator.iter_errors(with_form(excludes=["tokens"])))
    for fact in (
        {"key": "k"},
        {"label": "l"},
        {"key": "k", "label": "l", "format": "html"},
        {"key": "k", "label": "l", "x": 1},
    ):
        assert list(validator.iter_errors(with_form(facts=[fact]))), fact
    for state in ("text", "code", "url", "state"):
        assert not list(validator.iter_errors(with_form(facts=[{"key": "k", "label": "l", "format": state}])))
    assert list(validator.iter_errors(with_form(facts=[])))
    assert list(validator.iter_errors(with_form(excludes=[])))
    assert list(validator.iter_errors(with_form(excludes=[""])))
    assert list(validator.iter_errors(with_form(excludes=["a", "a"])))
    table = section["blocks"][1]
    assert list(validator.iter_errors({**section, "blocks": [{**table, "facts": form["facts"]}]}))


def test_the_web_search_schema_and_model_declare_the_same_fields() -> None:
    """ADR 0083: the project's narrowing of web_search, in the schema as in the model."""
    from tranibor_contracts.policy import WebSearchPolicy

    gaps: list[str] = []
    node = contracts.load_schema("policy.schema.json")["properties"]["web_search"]
    _compare("policy.web_search", node, WebSearchPolicy, gaps)
    assert not gaps, "\n".join(gaps)
    raw = _load("policy.solo.json") | {"web_search": {"allow_query_reuse": "maybe"}}
    assert list(_validator("policy.schema.json").iter_errors(raw))
    with pytest.raises(ValueError, match="allow_query_reuse"):
        Policy.model_validate(raw)


def test_the_run_access_record_carries_an_optional_chain() -> None:
    """S40-22 (ADR 0077 §2): the chain is optional, and its initiator admits any `<kind>:<subject>`."""
    spec = contracts.load_openapi()
    access = spec["paths"]["/runs/{id}/access"]["get"]["responses"]["200"]["content"]["application/json"]
    schema = access["schema"]
    assert "chain" in schema["properties"] and "chain" not in schema["required"]
    validator = Draft202012Validator(schema)
    record: dict[str, Any] = {"events": 0, "refusals": 0, "access": []}
    assert not list(validator.iter_errors(record)), "a run recorded before S40-22 stays valid"
    for initiator in ("person:ada@example.org", "a2a:rovo", "schedule:nightly", None):
        chain = {
            "initiated_by": initiator,
            "runs": [
                {
                    "run_id": "T-1-plan-1",
                    "stage": "plan",
                    "agent_slug": "planner",
                    "agent_version": 3,
                    "inputs_from": [],
                },
                {
                    "run_id": "T-1-implement-1",
                    "stage": "implement",
                    "agent_slug": None,
                    "agent_version": None,
                    "inputs_from": ["T-1-plan-1"],
                },
            ],
        }
        assert not list(validator.iter_errors({**record, "chain": chain})), initiator
    broken = {**record, "chain": {"initiated_by": "person:ada@example.org", "runs": [{"run_id": "x"}]}}
    assert list(validator.iter_errors(broken)), "a run of the chain names its stage and its inputs"


def test_a_workflow_a2a_block_is_read_the_same_by_the_schema_and_the_model() -> None:
    """ADR 0078: a workflow opts in as an A2A skill; the schema and the model accept and refuse alike."""
    from tranibor_contracts import WorkflowA2a

    gaps: list[str] = []
    node = contracts.load_schema("workflow.schema.json")["$defs"]["a2a"]
    _compare("workflow.a2a", node, WorkflowA2a, gaps)
    assert not gaps, "\n".join(gaps)

    validator = _validator("workflow.schema.json")
    base = _load("workflow.default-simple.json")
    opted_in = base | {"a2a": {"skill": "triage", "description": "Triage a request"}}
    assert not list(validator.iter_errors(opted_in))
    a2a = Workflow.model_validate(opted_in).a2a
    assert a2a is not None and a2a.input_modes == ["text/plain"]
    assert Workflow.model_validate(base).a2a is None
    for bad in (
        {"skill": "triage"},
        {"skill": "triage", "description": "x", "secret": "y"},
        {"skill": "Triage!", "description": "x"},
        {"skill": "triage", "description": "x", "input_modes": []},
        {"skill": "triage", "description": "x", "input_modes": ["plain"]},
    ):
        assert list(validator.iter_errors(base | {"a2a": bad})), bad
        with pytest.raises(ValueError):
            Workflow.model_validate(base | {"a2a": bad})


def test_the_platform_executors_are_read_only_in_the_contract() -> None:
    """S42-07b: executors come from the deployment's environment; only the GET is part of the contract."""
    spec = contracts.load_openapi()
    operations = {
        m for m in spec["paths"]["/platform/executors"] if m in {"get", "put", "post", "patch", "delete"}
    }
    assert operations == {"get"}


def test_a_project_a2a_block_bounds_file_parts_the_same_in_the_schema_and_the_model() -> None:
    """ADR 0078 §6 (S40-23g): a project bounds the A2A file parts it takes, 10 MiB unless it says so."""
    from tranibor_contracts import A2A_MAX_FILE_BYTES_CEILING, A2A_MAX_FILE_BYTES_DEFAULT, A2aConfig

    gaps: list[str] = []
    node = contracts.load_schema("project.schema.json")["properties"]["a2a"]
    _compare("project.a2a", node, A2aConfig, gaps)
    assert not gaps, "\n".join(gaps)
    assert node["properties"]["max_file_bytes"]["default"] == A2A_MAX_FILE_BYTES_DEFAULT == 10 * 1024 * 1024
    assert node["properties"]["max_file_bytes"]["maximum"] == A2A_MAX_FILE_BYTES_CEILING

    validator = _validator("project.schema.json")
    base = _load("project.example.json")
    assert ProjectConfig.model_validate(base).a2a.max_file_bytes == A2A_MAX_FILE_BYTES_DEFAULT
    raised = base | {"a2a": {"max_file_bytes": 20 * 1024 * 1024}}
    assert not list(validator.iter_errors(raised))
    assert ProjectConfig.model_validate(raised).a2a.max_file_bytes == 20 * 1024 * 1024
    for bad in (
        {"max_file_bytes": 0},
        {"max_file_bytes": A2A_MAX_FILE_BYTES_CEILING + 1},
        {"max_file_bytes": "10MB"},
        {"max_file_bytes": 1024, "max_files": 3},
    ):
        assert list(validator.iter_errors(base | {"a2a": bad})), bad
        with pytest.raises(ValueError):
            ProjectConfig.model_validate(base | {"a2a": bad})


def test_a_knowledge_document_and_a_sync_summary_say_what_was_cut() -> None:
    """S42-09e: a spreadsheet read up to its row cap says so, per document and in the sync summary."""
    schemas = contracts.load_openapi()["components"]["schemas"]
    document = schemas["KnowledgeDocument"]["properties"]
    assert document["warnings"]["type"] == "array" and document["warnings"]["items"] == {"type": "string"}
    assert "warnings" not in schemas["KnowledgeDocument"]["required"]
    summary = schemas["KnowledgeSource"]["properties"]["last_summary"]["properties"]
    assert summary["truncated"]["type"] == "integer"
    assert summary["truncated_reasons"]["items"] == {"type": "string"}


def test_the_distillation_job_is_in_the_contract() -> None:
    """S42-10d: a distillation can be stopped and relaunched, keeps its last runs, and its spend is a
    cost kind of its own."""
    spec = contracts.load_openapi()
    paths = spec["paths"]
    stop = paths["/orgs/{org}/knowledge/{slug}/distill/stop"]["post"]
    relaunch = paths["/orgs/{org}/knowledge/{slug}/distill/relaunch"]["post"]
    assert stop["operationId"] == "stopKnowledgeDistillation"
    assert relaunch["operationId"] == "relaunchKnowledgeDistillation"
    assert relaunch["requestBody"]["required"] is False
    assert "409" in stop["responses"] and "409" in relaunch["responses"]
    run = spec["components"]["schemas"]["KnowledgeDistillRun"]
    assert {"status", "code", "requested_by", "stopped_by", "spent_usd", "parts_done"} <= set(
        run["properties"]
    )
    distillation = spec["components"]["schemas"]["KnowledgeBase"]["properties"]["distillation"]
    assert {"history", "stopped_by", "exclude", "max_usd"} <= set(distillation["properties"])
    assert distillation["properties"]["history"]["maxItems"] == 5
    # S93-07: the three fields an external base's `index` block adds are named, not additional.
    index = spec["components"]["schemas"]["KnowledgeBase"]["properties"]["index"]
    assert index["properties"]["restricted_documents"]["type"] == ["integer", "null"]
    assert index["properties"]["last_ingest_at"]["format"] == "date-time"
    assert index["properties"]["error"]["type"] == ["string", "null"]
    assert "external" in index["description"]
    # S93-08: a project's page declares the same four index fields as the organisation's.
    create = spec["components"]["schemas"]["KnowledgeBaseCreate"]["properties"]
    project_create = spec["components"]["schemas"]["ProjectKnowledgeBaseCreate"]["properties"]
    for field in ("index_backend", "index_connector", "index_config", "language"):
        # The description of `index_backend` adds who may use `external` from a project.
        same = {k: v for k, v in create[field].items() if k != "description"}
        assert {k: v for k, v in project_create[field].items() if k != "description"} == same, field
    assert create["index_backend"]["enum"] == ["builtin", "external"]
    base = spec["components"]["schemas"]["KnowledgeBase"]["properties"]
    assert base["index_backend"]["enum"] == ["builtin", "external"]
    for route in (
        "/projects/{id}/costs",
        "/projects/{id}/costs.csv",
        "/orgs/{org}/costs",
        "/orgs/{org}/costs.csv",
    ):
        kind = next(p for p in paths[route]["get"]["parameters"] if p.get("name") == "kind")
        # S89-08: a run on a person's own subscription books a line of its own (ADR 0264 §7).
        assert kind["schema"]["enum"] == ["model", "tool", "distill", "subscription"], route


def test_an_organisation_lists_the_slugs_it_had_and_an_alias_can_be_released() -> None:
    """ADR 0090: a rename keeps the old slug as an alias; the platform administrator can release one."""
    spec = contracts.load_openapi()
    org = spec["components"]["schemas"]["Org"]
    assert org["properties"]["aliases"]["items"] == {"type": "string"}
    assert "aliases" not in org["required"], "an older server that sends no aliases stays valid"
    release = spec["paths"]["/orgs/{org}/aliases/{alias}"]["delete"]
    assert release["operationId"] == "releaseOrgAlias"
    assert set(release["responses"]) == {"204", "403", "404"}


def test_a_trigger_maps_a_payload_by_json_pointers() -> None:
    """S56-01 (ADR 0113): the schema and the model refuse the same triggers."""
    from tranibor_contracts import TriggerConfig

    gaps: list[str] = []
    node = contracts.load_schema("project.schema.json")["properties"]["triggers"]["items"]
    _compare("project.triggers", node, TriggerConfig, gaps)
    assert not gaps, "\n".join(gaps)

    validator = _validator("project.schema.json")
    base = _load("project.example.json")
    assert [t.name for t in ProjectConfig.model_validate(base).triggers] == ["incident"]
    good = {"name": "alert", "title": "{/alert/name}", "key": "/id", "fields": {"host": "/alert/host"}}
    assert not list(validator.iter_errors(base | {"triggers": [good]}))
    for bad in (
        good | {"key": "id"},
        good | {"fields": {"host": "alert.host"}},
        good | {"name": "Alert"},
        good | {"secret": "s3cret"},
        {"name": "alert"},
    ):
        assert list(validator.iter_errors(base | {"triggers": [bad]})), bad
        with pytest.raises(ValueError):
            ProjectConfig.model_validate(base | {"triggers": [bad]})
    with pytest.raises(ValueError, match="two triggers named `alert`"):
        ProjectConfig.model_validate(base | {"triggers": [good, good]})
    with pytest.raises(ValueError, match="not a JSON pointer placeholder"):
        TriggerConfig(name="alert", title="{/a~9}")


def test_a_trigger_filters_and_signs_and_a_start_rule_needs_a_condition() -> None:
    """S56-03 to S56-05 (ADR 0113): the schema and the model refuse the same configurations."""
    from tranibor_contracts import StartRule

    gaps: list[str] = []
    _compare(
        "project.start_rules",
        contracts.load_schema("project.schema.json")["properties"]["start_rules"]["items"],
        StartRule,
        gaps,
    )
    assert not gaps, "\n".join(gaps)
    validator = _validator("project.schema.json")
    base = _load("project.example.json")
    trigger = {"name": "alert", "title": "t"}
    good = base | {
        "triggers": [trigger | {"when": {"/state": ["1", "2"], "/kind": "outage"}, "auth": "signature"}],
        "start_rules": [{"item_type": "incident", "states": ["New"]}],
    }
    assert not list(validator.iter_errors(good))
    ProjectConfig.model_validate(good)
    for bad in (
        base | {"triggers": [trigger | {"when": {"state": "1"}}]},
        base | {"triggers": [trigger | {"when": {"/state": []}}]},
        base | {"triggers": [trigger | {"auth": "basic"}]},
        base | {"start_rules": [{}]},
        base | {"start_rules": [{"labels_any": []}]},
        base | {"start_rules": [{"status": "New"}]},
    ):
        assert list(validator.iter_errors(bad)), bad
        with pytest.raises(ValueError):
            ProjectConfig.model_validate(bad)


def _with_delivery(base: dict[str, Any], **section: Any) -> dict[str, Any]:
    """The example project with its `delivery` section changed (ADR 0181 C2)."""
    return base | {"delivery": base["delivery"] | section}


def test_a_project_s_repositories_are_declared_the_same_in_the_schema_and_the_model() -> None:
    """S58-01 (ADR 0124): the repositories beside the primary, in the schema as in the model, in the
    software-delivery plugin's section (ADR 0181 C2)."""
    from tranibor_contracts.delivery import NamedRepository, RepoConfig

    gaps: list[str] = []
    properties = contracts.load_schema("project.schema.json")["properties"]["delivery"]["properties"]
    _compare("project.delivery.repo", properties["repo"], RepoConfig, gaps)
    _compare("project.delivery.repositories", properties["repositories"]["items"], NamedRepository, gaps)
    assert not gaps, "\n".join(gaps)

    validator = _validator("project.schema.json")
    base = _load("project.example.json")
    diamctl = {"name": "diamctl", "url": "https://github.com/acme/diamctl.git", "test_command": "make test"}
    good = _with_delivery(base, repositories=[diamctl])
    assert not list(validator.iter_errors(good))
    assert ProjectConfig.model_validate(good).delivery_section.repositories[0].name == "diamctl"
    assert ProjectConfig.model_validate(base).delivery_section.repositories == [], "says nothing: holds one"
    for bad in (
        base | {"delivery": {"repositories": [diamctl]}},  # no primary
        _with_delivery(base, repositories=[diamctl | {"name": "Diamctl"}]),
        _with_delivery(base, repositories=[{"name": "diamctl"}]),
        _with_delivery(base, repositories=[diamctl | {"token": "s3cret"}]),
        _with_delivery(base, repo=base["delivery"]["repo"] | {"name": "not a slug"}),
    ):
        assert list(validator.iter_errors(bad)), bad
        with pytest.raises(ValueError):
            ProjectConfig.model_validate(bad)


def test_a_repository_name_designates_one_repository_and_a_url_has_one_name() -> None:
    """ADR 0124 §1: what the schema cannot say, the model refuses, naming the way out."""
    base = _load("project.example.json")
    primary = base["delivery"]["repo"]
    diamctl = {"name": "diamctl", "url": "https://github.com/acme/diamctl.git"}
    with pytest.raises(ValueError, match="two repositories named `diamctl`"):
        ProjectConfig.model_validate(
            _with_delivery(base, repositories=[diamctl, diamctl | {"url": "https://x/y.git"}])
        )
    with pytest.raises(ValueError, match=r"named `billing-api` after its URL: give `repo.name`"):
        ProjectConfig.model_validate(_with_delivery(base, repositories=[diamctl | {"name": "billing-api"}]))
    with pytest.raises(ValueError, match="one repository under two names"):
        ProjectConfig.model_validate(
            _with_delivery(
                base,
                repositories=[diamctl | {"name": "billing", "url": "https://github.com/ACME/billing-api/"}],
            )
        )
    with pytest.raises(ValueError, match=r"`delivery\.repositories` without `delivery\.repo`"):
        ProjectConfig.model_validate({"slug": "p", "org": "o", "delivery": {"repositories": [diamctl]}})
    named = ProjectConfig.model_validate(
        _with_delivery(base, repo=primary | {"name": "api"}, repositories=[diamctl | {"name": "billing-api"}])
    )
    assert named.delivery_section.repository_names() == ["api", "billing-api"], (
        "a named primary frees its name"
    )


def test_the_primary_is_named_after_its_url_and_a_branch_takes_its_repository_s_prefix() -> None:
    """ADR 0124 §1 and §4: names, lookups and branch names."""
    from tranibor_contracts.delivery import name_of_url

    assert name_of_url("https://github.com/acme/Infra.git") == "infra"
    assert name_of_url("git@github.com:acme/tranibor_deploy.git") == "tranibor-deploy"
    assert name_of_url("https://github.com/acme/..git") == "primary"
    config = ProjectConfig.model_validate(
        {
            "slug": "platform",
            "org": "acme",
            "delivery": {
                "repo": {"url": "https://github.com/acme/infra.git"},
                "repositories": [
                    {"name": "diamctl", "url": "https://github.com/acme/diamctl.git", "branch_prefix": "fix/"}
                ],
            },
        }
    )
    repos = config.delivery_section
    assert repos.primary_name == "infra"
    assert repos.repository_names() == ["infra", "diamctl"]
    assert repos.repository_named(None) is repos.repo
    assert repos.repository_named("infra") is repos.repo
    diamctl = repos.repository_named("diamctl")
    assert diamctl is not None and diamctl.url.endswith("/diamctl.git")
    assert repos.repository_named("fondation") is None
    assert repos.branch_for("PLAT-7") == "tranibor/PLAT-7", "the default prefix"
    assert repos.branch_for("PLAT-7", repo=diamctl) == "fix/PLAT-7"
    assert ProjectConfig.model_validate({"slug": "p", "org": "o"}).delivery_section.repository_names() == []


@pytest.mark.parametrize(
    ("tool", "valid"),
    [
        ("market_data__get_quote", True),
        ("launch__portfolio_review", True),
        ("launch_status", True),
        ("launch_statuses", False),
        ("get_quote", False),
        ("platform_whats_waiting", True),
        ("platform_get_work_item", True),
        ("knowledge_search", True),
        ("knowledge_list", True),
        ("knowledge_delete", False),
        ("Platform_whats_waiting", False),
        ("write_artifact", True),
        ("edit_artifact", True),
        ("delete_artifact", False),
        ("write_records", True),
        ("read_records", False),
    ],
)
def test_a_suite_names_a_need_operation_or_a_launch_tool(tool: str, valid: bool) -> None:
    """ADR 0158: a launch gives the agent `launch__<name>` and `launch_status`; a suite may name both, in an
    assertion and in the fakes' answers, and still refuses any other name without `__` (#1726). The
    platform's own tools, offered to every conversation (ADR 0235), have no need: a suite names them as the
    chat does, `platform_<reader>` and `knowledge_<op>`."""
    suite = _load("conversation-evals.example.json")
    case = suite["cases"][0]
    case["assert"] = {"must_call": [{"tool": tool, "before": "any"}]}
    case["tool_results"] = {tool: {"ok": True}}
    errors = list(_validator("conversation-evals.schema.json").iter_errors(suite))
    assert (not errors) is valid, [e.message for e in errors]


@pytest.mark.parametrize(
    ("rules", "valid"),
    [
        ({"must_write": [{}]}, True),
        (
            {"must_write": [{"layout": "page", "name": "margin", "contains": ["1 240"], "lacks": ["cdn"]}]},
            True,
        ),
        ({"must_write": [{"layout": "report", "contains": [{"regex": "\\b42\\b"}]}]}, True),
        ({"must_not_write": True}, True),
        ({"must_write": [{"layout": "Page"}]}, False),
        ({"must_write": [{"type": "page"}]}, False),
        ({"must_write": [{"contains": [""]}]}, False),
        ({"must_not_write": "yes"}, False),
    ],
)
def test_a_suite_asserts_on_the_artifacts_a_conversation_wrote(rules: dict[str, Any], valid: bool) -> None:
    """S97-02 (ADR 0309 §6): a case may assert that an artifact was written, of a layout, with words in its
    name and its content, or that none was; an unknown key or an empty pattern is refused. The change is
    additive: the example suite, which asserts none of it, stays valid."""
    suite = _load("conversation-evals.example.json")
    assert not list(_validator("conversation-evals.schema.json").iter_errors(suite))
    suite["cases"][0]["assert"] = rules
    errors = list(_validator("conversation-evals.schema.json").iter_errors(suite))
    assert (not errors) is valid, [e.message for e in errors]


@pytest.mark.parametrize(
    ("rules", "valid"),
    [
        ({"must_call": [{"tool": "orders__place_order", "arguments_match": {"required": ["lines"]}}]}, True),
        (
            {
                "must_not_call": [
                    {"tool": "orders__place_order", "arguments_match": {"not": {"required": ["x"]}}}
                ]
            },
            True,
        ),
        ({"must_call": [{"tool": "orders__place_order", "arguments_match": ["lines"]}]}, False),
        ({"must_not_call": [{"tool": "orders__place_order", "arguments_match": True}]}, False),
    ],
)
def test_a_case_may_say_the_shape_of_a_call_s_arguments(rules: dict[str, Any], valid: bool) -> None:
    """S63-163: `arguments_match` on `must_call` and `must_not_call` is a JSON Schema object; the change is
    additive, and the loader checks that the schema itself is one (`conversation_evals.shape_problems`)."""
    suite = _load("conversation-evals.example.json")
    suite["cases"][0]["assert"] = rules
    errors = list(_validator("conversation-evals.schema.json").iter_errors(suite))
    assert (not errors) is valid, [e.message for e in errors]


def _ref(spec: dict[str, Any], schema: dict[str, Any]) -> dict[str, Any]:
    node = schema
    while "$ref" in node:
        node = spec["components"]["schemas"][node["$ref"].rsplit("/", 1)[1]]
    return node


def test_a_developer_surface_sign_in_is_declared_contract_first() -> None:
    """S67-04a (ADR 0154 §6): the four device-flow operations, the session kind, nothing implicit."""
    spec = contracts.load_openapi()
    paths = spec["paths"]
    assert paths["/auth/device"]["post"]["operationId"] == "startDeviceSignIn"
    assert paths["/auth/device/token"]["post"]["operationId"] == "pollDeviceToken"
    assert paths["/auth/device/requests/{user_code}"]["get"]["operationId"] == "getDeviceRequest"
    decision = paths["/auth/device/requests/{user_code}/decision"]["post"]
    assert decision["operationId"] == "decideDeviceRequest"
    # The two calls a surface makes carry no credential (the codes are the proof); the console's two
    # carry the person's cookie only: a pasted API token or a surface session never approves a sign-in.
    assert paths["/auth/device"]["post"]["security"] == []
    assert paths["/auth/device/token"]["post"]["security"] == []
    assert paths["/auth/device/requests/{user_code}"]["get"]["security"] == [{"session": []}]
    assert decision["security"] == [{"session": []}]


def test_the_device_token_errors_are_the_ones_of_rfc_8628() -> None:
    spec = contracts.load_openapi()
    error = spec["components"]["schemas"]["DeviceTokenError"]
    assert set(error["properties"]["error"]["enum"]) >= {
        "authorization_pending",
        "slow_down",
        "expired_token",
        "access_denied",
    }
    poll = spec["paths"]["/auth/device/token"]["post"]["responses"]
    assert "400" in poll and "200" in poll
    ok = _ref(spec, poll["200"]["content"]["application/json"]["schema"])
    assert {"access_token", "session_id", "kind", "expires_in"} <= set(ok["required"])
    request = _ref(
        spec,
        spec["paths"]["/auth/device/token"]["post"]["requestBody"]["content"]["application/json"]["schema"],
    )
    assert request["properties"]["grant_type"]["enum"] == ["urn:ietf:params:oauth:grant-type:device_code"]


def test_a_session_has_a_kind_and_surfaces_are_cli_editor_or_runner() -> None:
    spec = contracts.load_openapi()
    schemas = spec["components"]["schemas"]
    session = schemas["BrowserSession"]
    assert session["properties"]["kind"]["enum"] == ["browser", "cli", "editor", "runner"]
    assert "kind" in session["required"]
    # S89-08: a personal runner's daemon may start a device sign-in (ADR 0262 §2); a phone never does, its
    # device authorization is created on the computer, already approved (ADR 0242 §4).
    start = schemas["DeviceAuthorizationRequest"]
    assert start["properties"]["client_kind"]["enum"] == ["cli", "editor", "runner"]
    assert schemas["DeviceToken"]["properties"]["kind"]["enum"] == ["cli", "editor", "runner"]
    # what the console's /device page reads names every kind a device authorization may hold
    request = schemas["DeviceRequest"]["properties"]["client_kind"]
    assert request["enum"] == ["cli", "editor", "browser", "runner"]
    # a surface session ends through the route that ends a browser one
    assert spec["paths"]["/me/sessions/{id}"]["delete"]["operationId"] == "endMySession"


def test_the_developer_surfaces_read_what_the_door_reads_and_what_waits_for_the_person() -> None:
    """S67-04b (ADR 0154 §4): G1, G2, G5, G6, G8 are in the contract, optional if older clients exist."""
    spec = contracts.load_openapi()
    schemas = spec["components"]["schemas"]
    # G1: the REST turn carries what the door's answer carries, none of it required.
    response = schemas["AgentResponse"]
    for name in ("citations", "pending_actions", "missing_accounts"):
        assert name in response["properties"] and name not in response["required"], name
    assert set(schemas["AgentPendingAction"]["required"]) == {"id", "summary", "confirm_url"}
    assert set(schemas["AgentMissingAccount"]["required"]) == {"need", "connect_url"}
    # A message says when it was written; optional and nullable, since old messages have no time.
    at = schemas["ConversationMessage"]["properties"]["at"]
    assert at["format"] == "date-time" and set(at["type"]) == {"string", "null"}
    assert "at" not in schemas["ConversationMessage"]["required"]
    # G2: a turn is followed from elsewhere and survives its client.
    assert schemas["ConversationMessageCreate"]["properties"]["detach"]["default"] is False
    events = spec["paths"]["/me/conversations/{conversation_id}/events"]["get"]
    assert events["operationId"] == "followMyConversationTurn"
    assert {p["name"] for p in events["parameters"]} == {"after_seq", "Last-Event-ID"}
    assert "text/event-stream" in events["responses"]["200"]["content"]
    # G8: what waits, four kinds, each with its decision route; and a work item offered (ADR 0247 §11).
    pending = schemas["PendingItem"]
    assert pending["properties"]["kind"]["enum"] == [
        "human_step",
        "governed_action",
        "conversation_action",
        "launch",
        "item_offered",
        "event_proposal",
    ]
    assert {"what", "where", "since", "decision"} <= set(pending["required"])
    assert spec["paths"]["/me/pending"]["get"]["operationId"] == "listMyPending"
    # G5: the run's nodes.
    node = schemas["RunAgentNode"]
    assert node["properties"]["kind"]["enum"] == ["agent", "subagent"]
    assert {"id", "kind", "status", "started_at", "tool_calls"} <= set(node["required"])
    assert spec["paths"]["/runs/{id}/agents"]["get"]["operationId"] == "listRunAgents"
    # G6: an entry names its work item's title, optionally.
    entry = schemas["ActivityEntry"]
    assert "work_item_title" in entry["properties"] and "work_item_title" not in entry["required"]


def test_refusing_a_proposed_action_carries_an_optional_reason() -> None:
    """S67-16a (ADR 0154 §7): a refusal may say why; callers written before it keep working."""
    spec = contracts.load_openapi()
    refuse = spec["paths"]["/me/conversations/{conversation_id}/actions/{action_id}/refuse"]["post"]
    assert refuse["operationId"] == "refuseMyConversationAction"
    body = refuse["requestBody"]
    assert body.get("required") is False
    assert body["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ConversationActionRefusal"
    }
    schemas = spec["components"]["schemas"]
    reason = schemas["ConversationActionRefusal"]["properties"]["reason"]
    assert schemas["ConversationActionRefusal"]["required"] == ["reason"]
    assert reason["minLength"] == 1 and reason["maxLength"] == 500
    action = schemas["ConversationAction"]
    assert "refusal_reason" in action["properties"] and "refusal_reason" not in action["required"]


# -- plugin profiles (ADR 0224, S86-01) --------------------------------------------------------------------


def _profile(**changes: Any) -> dict[str, Any]:
    profile = _load("plugin-profile.example.json")
    profile.update(changes)
    return profile


def _profile_errors(document: dict[str, Any]) -> list[str]:
    return [e.message for e in _validator("plugin-profile.schema.json").iter_errors(document)]


def _with_output(schema: dict[str, Any]) -> dict[str, Any]:
    profile = _profile()
    profile["tools"][0]["output"] = schema
    return profile


@pytest.mark.parametrize(
    "keyword",
    [
        {"oneOf": [{"type": "string"}, {"type": "integer"}]},
        {"anyOf": [{"type": "string"}]},
        {"allOf": [{"type": "string"}]},
        {"not": {"type": "string"}},
        {"if": {"type": "string"}, "then": {"minLength": 1}},
        {"patternProperties": {"^a": {"type": "string"}}},
        {"prefixItems": [{"type": "string"}]},
        {"type": "array", "items": [{"type": "string"}]},
        {"type": "object", "properties": {"a": {"$ref": "https://example.com/a.json"}}},
        {"enum": [{"a": 1}]},
        {"type": "string", "format": "hostname"},
        {"type": "text"},
        {"$ref": "#/$defs/note", "type": "object"},
    ],
)
def test_profile_refuses_what_is_outside_the_subset(keyword: dict[str, Any]) -> None:
    """The comparison of a server's schemas never has to guess: a keyword outside the subset is refused."""
    assert _profile_errors(_with_output(keyword))
    assert _profile_errors(_with_output({"type": "object", "properties": {"deep": keyword}}))


def test_profile_accepts_the_whole_subset() -> None:
    subset = {
        "type": ["string", "null"],
        "enum": ["a", "b", None],
        "const": "a",
        "minimum": 0,
        "maximum": 9,
        "minLength": 1,
        "maxLength": 3,
        "pattern": "^a",
        "format": "date",
        "description": "d",
        "title": "t",
    }
    assert not _profile_errors(_with_output(subset))
    assert not _profile_errors(_with_output({"$ref": "#/$defs/note", "description": "a note"}))


@pytest.mark.parametrize(
    "changes",
    [
        {"name": "Notes"},
        {"name": "n" * 33},
        {"name": "1notes"},
        {"version": "1"},
        {"version": 0},
        {"version": 1.5},
        {"tools": []},
        {"description": ""},
        {"unknown": True},
    ],
)
def test_profile_shape_is_closed(changes: dict[str, Any]) -> None:
    assert _profile_errors(_profile(**changes))


def test_profile_tool_states_its_access_and_its_schemas() -> None:
    for missing in ("access", "input", "output", "name"):
        profile = _profile()
        del profile["tools"][1][missing]
        assert _profile_errors(profile), missing


@pytest.mark.parametrize(
    ("name", "valid"),
    [
        ("notes/notes@1", True),
        ("dns/dns@12", True),
        ("a-b/c-d@3", True),
        ("tracker", True),
        ("notes@1", False),
        ("notes/notes", False),
        ("notes/notes@0", False),
        ("notes/Notes@1", False),
        ("notes/notes@1.2", False),
    ],
)
def test_server_implements_names_a_profile_or_tracker(name: str, valid: bool) -> None:
    server = _load("plugin-server.example.json")
    server["implements"] = [name]
    errors = list(_validator("plugin-server.schema.json").iter_errors(server))
    assert (not errors) is valid


def test_manifest_declares_profile_files() -> None:
    manifest = _load("plugin.example.json")
    assert manifest["contents"]["profiles"] == ["profiles/notes.yaml"]
    manifest["contents"]["profiles"] = ["/etc/passwd"]
    assert list(_validator("plugin.schema.json").iter_errors(manifest))


def test_a_server_tool_may_declare_an_output_schema() -> None:
    """S86-02: a server compares its `output_schema` with the profile's `output` (ADR 0224 §2)."""
    server = _load("plugin-server.example.json")
    assert any("output_schema" in op for op in server["operations"])
    server["operations"][0]["output_schema"] = "string"
    assert list(_validator("plugin-server.schema.json").iter_errors(server))


# ───────────────────────── ChatEvent v1 (S89-62, ADR 0245 §7) ─────────────────────────


def test_a_chat_event_has_no_field_for_a_token_or_a_header() -> None:
    """Closed on both sides: a token, a signature or a header put in the payload is refused, and neither
    the schema nor the model declares a field that could carry one."""
    raw = _load("chat-event.example.json")
    forbidden = ("token", "secret", "signature", "header", "authorization", "payload")
    names = set(ChatEvent.model_fields) | set(contracts.load_schema("chat-event.schema.json")["properties"])
    assert not [n for n in names if any(word in n for word in forbidden)]
    for extra in ({"token": "xoxb-1"}, {"headers": {"X-Slack-Signature": "v0=1"}}):
        assert list(_validator("chat-event.schema.json").iter_errors(raw | extra))
        with pytest.raises(ValueError, match="Extra inputs"):
            ChatEvent.model_validate(raw | extra)


def test_a_chat_text_is_bounded_and_a_person_without_an_instance_stays_without() -> None:
    raw = _load("chat-event.example.json")
    too_long = raw | {"text": "x" * 4001}
    assert list(_validator("chat-event.schema.json").iter_errors(too_long))
    with pytest.raises(ValueError, match="text"):
        ChatEvent.model_validate(too_long)
    bare = raw | {"addressed": [{"id": "U0GUEST", "why": "mentioned"}]}
    assert not list(_validator("chat-event.schema.json").iter_errors(bare))
    assert ChatEvent.model_validate(bare).addressed[0].instance is None, "never defaulted to the connector's"


# ───────────────────────────── apps (S112-10) ─────────────────────────────


def test_the_app_fixture_is_the_example() -> None:
    fixture = SCHEMAS.parents[2] / "tests/fixtures/plugins/field-desk/apps/field-desk.yaml"
    assert yaml.safe_load(fixture.read_text(encoding="utf-8")) == _load("app.example.json")


def test_a_manifest_without_apps_is_unchanged_and_an_older_contract_refuses_one_with_them() -> None:
    manifest = _load("plugin.example.json")
    assert "apps" not in manifest["contents"]
    _validator("plugin.schema.json").validate(manifest)
    manifest["contents"]["apps"] = ["apps/field-desk.yaml"]
    _validator("plugin.schema.json").validate(manifest)
    older = contracts.load_schema("plugin.schema.json")
    del older["properties"]["contents"]["properties"]["apps"]
    refused = list(Draft202012Validator(older).iter_errors(manifest))
    assert any("apps" in error.message for error in refused)


def test_a_server_names_hosts_alone_and_may_add_mail_fields() -> None:
    server = _load("plugin-server.example.json")
    validator = _validator("plugin-server.schema.json")
    server["egress"] = {"from_fields": ["url"], "mail_fields": ["mail_host"]}
    validator.validate(server)
    server["egress"] = {"hosts": ["a.example"], "mail_fields": ["mail_host"]}
    assert not validator.is_valid(server)


def test_new_project_and_stage_keys_are_written_only_when_said() -> None:
    project = _load("project.example.json")
    project["schedules"] = [{"name": "morning", "cron": "0 8 * * *", "title": "x"}]
    plain = ProjectConfig.model_validate(project).model_dump(mode="json")
    assert "time_zone" not in plain["schedules"][0]
    assert all("when_open" not in trigger for trigger in plain["triggers"])
    project["schedules"][0]["time_zone"] = "Europe/Paris"
    zoned = ProjectConfig.model_validate(project).model_dump(mode="json")
    assert zoned["schedules"][0]["time_zone"] == "Europe/Paris"
    project["schedules"][0]["time_zone"] = "Mars/Olympus"
    with pytest.raises(ValueError, match="time zone"):
        ProjectConfig.model_validate(project)
    assert "input_modalities" not in ModelRef(litellm_model="m", base_url="http://g").model_dump()
    assert ModelRef(litellm_model="m", base_url="http://g", input_modalities=["image"]).model_dump()[
        "input_modalities"
    ] == ["image"]


def test_a_person_may_decide_from_an_app() -> None:
    decision = _load("human-decision.example.json")
    decision["channel"] = "app"
    _validator("human-decision.schema.json").validate(decision)
    assert HumanDecision.model_validate(decision).channel == "app"
