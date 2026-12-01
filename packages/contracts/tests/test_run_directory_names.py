"""R9a of ADR 0226: the run directory and the stage documents' `schema` take the name `tranibor`.

Since 0.32.0 the former twins are gone: `.choregos/` is a repository's folder like any other (still denied
to agents by the default policy), and `choregos/<Name>/v1` is refused from an agent, a job or an API caller.
A stage document recorded before 0.30.0 (a run's input or result, a Temporal history) is still read as it
was written, by the models Temporal's data converter and the internal API deserialise it with (ADR 0008).
"""

from __future__ import annotations

import json

import pytest
import tranibor_contracts as contracts
from jsonschema import Draft202012Validator, RefResolver, ValidationError
from pydantic import ValidationError as ModelError
from tranibor_contracts import (
    STAGE_INPUT_SCHEMA,
    STAGE_RESULT_SCHEMA,
    ContextPack,
    Policy,
    StageInput,
    StageResult,
    wire,
)
from tranibor_contracts.demo_history import DemoHistory
from tranibor_contracts.policy import ScopePolicy
from tranibor_contracts.recorded import FORMER_STAGE_SCHEMAS
from tranibor_contracts.stage import CONTEXT_PACK_SCHEMA, refused_schema
from tranibor_contracts.wire import RUN_DIRECTORY, run_path, run_relative, schema_id

FORMER_IDS = sorted(FORMER_STAGE_SCHEMAS)


def _validator(schema_name: str) -> Draft202012Validator:
    schema = contracts.load_schema(schema_name)
    store = {}
    for name in contracts.SCHEMA_FILES:
        sub = contracts.load_schema(name)
        store[sub["$id"]] = sub
        store[name] = sub
    return Draft202012Validator(
        schema, resolver=RefResolver(base_uri=schema["$id"], referrer=schema, store=store)
    )


# ─── the run directory ───────────────────────────────────────────────────────────────────────────────


def test_the_run_directory_has_one_name() -> None:
    assert RUN_DIRECTORY == ".tranibor"
    assert run_path("result.json") == ".tranibor/result.json"
    for gone in ("FORMER_RUN_DIRECTORY", "RUN_DIRECTORIES", "run_paths", "schema_ids"):
        assert not hasattr(wire, gone), f"`wire.{gone}` came back: the window closed in 0.32.0"


def test_a_path_under_the_run_directory_is_the_runner_s() -> None:
    assert run_relative(".tranibor/result.json") == "result.json"
    assert run_relative("./.tranibor/outputs/deck.pptx") == "outputs/deck.pptx"
    assert run_relative(".tranibor") == ""


def test_a_path_outside_it_is_not() -> None:
    for path in (
        "src/a.py",
        ".tranibor-x/result.json",
        "docs/.tranibor/result.json",
        ".github/x",
        # The former name is a repository's own folder since 0.32.0.
        ".choregos",
        ".choregos/result.json",
        "./.choregos/outputs/deck.pptx",
    ):
        assert run_relative(path) is None, path


# ─── the contract's default deny_paths ───────────────────────────────────────────────────────────────


def test_the_default_deny_paths_still_hold_the_former_directory() -> None:
    """Kept after 0.32.0: it costs nothing, and keeps an agent out of a repository's former folder."""
    assert ScopePolicy().deny_paths == [".tranibor/**", ".choregos/**", ".github/workflows/**", "charts/**"]
    schema = contracts.load_schema("policy.schema.json")
    assert schema["properties"]["scope"]["properties"]["deny_paths"]["default"] == ScopePolicy().deny_paths
    policy = Policy.model_validate({"metadata": {"name": "p", "version": 1}})
    assert policy.scope.deny_paths[:2] == [".tranibor/**", ".choregos/**"]


# ─── the stage documents' schema ─────────────────────────────────────────────────────────────────────


def test_the_stage_documents_are_written_with_the_new_id() -> None:
    assert schema_id("StageResult") == STAGE_RESULT_SCHEMA == "tranibor/StageResult/v1"
    assert schema_id("StageInput") == STAGE_INPUT_SCHEMA
    assert CONTEXT_PACK_SCHEMA == "tranibor/ContextPack/v1"
    assert set(FORMER_STAGE_SCHEMAS.values()) == {
        STAGE_INPUT_SCHEMA,
        STAGE_RESULT_SCHEMA,
        CONTEXT_PACK_SCHEMA,
    }
    result = StageResult(status="done", summary="ok")  # type: ignore[call-arg]
    assert result.model_dump(by_alias=True)["schema"] == "tranibor/StageResult/v1"
    assert ContextPack(query="q").model_dump(by_alias=True)["schema"] == "tranibor/ContextPack/v1"


@pytest.mark.parametrize(
    ("file", "name"),
    [
        ("stage-input.schema.json", "StageInput"),
        ("stage-result.schema.json", "StageResult"),
        ("context-pack.schema.json", "ContextPack"),
        ("demo-history.schema.json", "DemoHistory"),
    ],
)
def test_the_published_schemas_name_the_new_id_only(file: str, name: str) -> None:
    """What an agent, a job or a caller validates against: the former id is not in it any more."""
    assert contracts.load_schema(file)["properties"]["schema"] == {
        "const": schema_id(name),
        "description": f"`{schema_id(name)}` (ADR 0226)",
    }


def test_a_result_with_the_former_id_is_refused_by_the_schema_and_at_the_border() -> None:
    former = {"schema": "choregos/StageResult/v1", "status": "done", "summary": "ok"}
    with pytest.raises(ValidationError):
        _validator("stage-result.schema.json").validate(former)
    refusal = refused_schema(former)
    assert refusal is not None and "`tranibor/StageResult/v1`" in refusal and "0.32.0" in refusal
    assert refused_schema({**former, "schema": STAGE_RESULT_SCHEMA}) is None
    assert refused_schema({"status": "done"}) is None, "no `schema`: the runner fills it in"
    assert refused_schema(["not", "a", "document"]) is None


@pytest.mark.parametrize("schema", FORMER_IDS)
def test_a_document_recorded_before_0_30_is_read_and_keeps_its_id(schema: str) -> None:
    """A run's input, result or context pack in a Temporal history or the database: re-read and
    re-serialised, it is the same document (ADR 0008). This is the only place the former id is read."""
    document: StageInput | StageResult | ContextPack
    if schema.endswith("/StageResult/v1"):
        document = StageResult.model_validate({"schema": schema, "status": "done", "summary": "ok"})
    elif schema.endswith("/ContextPack/v1"):
        document = ContextPack.model_validate({"schema": schema, "query": "q"})
    else:
        example = json.loads((contracts.schemas_dir() / "examples" / "stage-input.example.json").read_text())
        document = StageInput.model_validate({**example, "schema": schema})
    assert document.model_dump(mode="json", by_alias=True, exclude_none=True)["schema"] == schema


def test_a_demo_history_with_the_former_id_is_refused() -> None:
    document = json.loads((contracts.schemas_dir() / "examples" / "demo-history.example.json").read_text())
    assert DemoHistory.model_validate(document).schema_ == "tranibor/DemoHistory/v1"
    _validator("demo-history.schema.json").validate(document)
    document["schema"] = "choregos/DemoHistory/v1"
    with pytest.raises(ModelError):
        DemoHistory.model_validate(document)
    with pytest.raises(ValidationError):
        _validator("demo-history.schema.json").validate(document)


@pytest.mark.parametrize(
    "schema", ["Choregos/StageResult/v1", "tranibor/StageResult/v2", "tranibor/StageInput/v1"]
)
def test_any_other_id_is_refused(schema: str) -> None:
    with pytest.raises(ModelError):
        StageResult.model_validate({"schema": schema, "status": "done", "summary": "ok"})
    with pytest.raises(ValidationError):
        _validator("stage-result.schema.json").validate({"schema": schema, "status": "done", "summary": "ok"})
