"""The application implements exactly the contract: the same paths, the same operations."""

from __future__ import annotations

from typing import Any

import tranibor_contracts as contracts

PREFIX = "/api/v1"

# Contract-first (ADR 0001): operations the contract declares before the API serves them. Each entry
# names the story that implements it; an entry the API does serve must be removed from here.
CONTRACT_ONLY: dict[str, str] = {
    # S87-08 (ADR 0228 §4): a personal installation's sign-in, by door (S87-13 served the phone's pairing).
    "listMyPasskeys": "S87-14",
    "registerMyPasskey": "S87-14",
    "startMyPasskeyRegistration": "S87-14",
    "deleteMyPasskey": "S87-14",
    "startPasskeySignIn": "S87-14",
    "signInWithPasskey": "S87-14",
    # S87-08 (ADR 0226 §11): a runner-placed turn's answer, streamed from its deltas.
    "postAgentSessionTurnDeltas": "S87-37",
}
CONTRACT_ONLY_PATHS: set[str] = {
    "/me/passkeys",
    "/me/passkeys/options",
    "/me/passkeys/{id}",
    "/auth/passkey/options",
    "/auth/passkey",
    "/internal/agent-sessions/{id}/turns/{turn_id}/deltas",
}
VERBS = {"get", "post", "put", "patch", "delete"}


def _absent_plugins() -> set[str]:
    """The plugins `openapi.yaml` marks operations for (`x-plugin`) whose extension this environment lacks.

    Their operations are served by the extension (ADR 0181, round D: the release train's routes are the
    `software-delivery` plugin's): where it is installed they are served like the core's, where it is not
    (the `core-without-plugins` job) none of them is.
    """
    from importlib import metadata

    installed = {point.name for point in metadata.entry_points(group="choregos.plugins")}
    marked = {
        str(op.get("x-plugin") or item.get("x-plugin"))
        for item in contracts.load_openapi()["paths"].values()
        for verb, op in item.items()
        if verb in VERBS and (op.get("x-plugin") or item.get("x-plugin"))
    }
    return marked - installed


def _plugin_absent_operations() -> tuple[set[str], set[str]]:
    """(operation ids, paths) of the absent plugins' operations; a path is theirs if all of it is."""
    absent = _absent_plugins()
    ids: set[str] = set()
    paths: set[str] = set()
    for path, operations in contracts.load_openapi()["paths"].items():
        verbs = [op for verb, op in operations.items() if verb in VERBS]
        theirs = [op for op in verbs if (op.get("x-plugin") or operations.get("x-plugin")) in absent]
        ids |= {op["operationId"] for op in theirs}
        if verbs and len(theirs) == len(verbs):
            paths.add(path)
    return ids, paths


def _app_paths(spec: dict[str, Any]) -> set[str]:
    out = set()
    for path in spec["paths"]:
        if path.startswith(PREFIX):
            out.add(path.removeprefix(PREFIX))
        else:
            out.add(path)
    return out


async def test_paths_match_contract(app: Any) -> None:
    spec = app.openapi()
    _, absent_paths = _plugin_absent_operations()
    declared = set(contracts.load_openapi()["paths"]) - absent_paths
    implemented = _app_paths(spec)
    missing = declared - implemented - CONTRACT_ONLY_PATHS
    extra = implemented - declared
    assert not missing, f"contract paths not implemented: {sorted(missing)}"
    assert not extra, f"implemented paths outside the contract: {sorted(extra)}"


async def test_operation_ids_match_contract(app: Any) -> None:
    spec = app.openapi()
    absent_ids, _ = _plugin_absent_operations()
    declared = {
        op["operationId"]
        for path in contracts.load_openapi()["paths"].values()
        for verb, op in path.items()
        if verb in VERBS
    } - absent_ids
    implemented = {
        op["operationId"]
        for path in spec["paths"].values()
        for verb, op in path.items()
        if verb in {"get", "post", "put", "patch", "delete"} and "operationId" in op
    }
    assert declared - set(CONTRACT_ONLY) == implemented, (
        f"manquants : {sorted(declared - implemented - set(CONTRACT_ONLY))} ; "
        f"en trop : {sorted(implemented - declared)}"
    )
    served = sorted(set(CONTRACT_ONLY) & implemented)
    assert not served, f"served now, remove from CONTRACT_ONLY: {served}"


async def test_health_endpoints(client: Any) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = await client.get("/readyz")
    assert ready.status_code == 200


#: What a decision the sole member of a personal installation took alone carries (ADR 0228 §3, S87-11).
SOLE_MEMBER_MARKS = ("sole_member", "rule_asked")


def test_the_sole_member_s_marks_are_optional_fields_the_contract_names() -> None:
    """A settlement, a release vote and an action's decision entry the sole member took alone carry
    `sole_member` and `rule_asked`. The contract names them, optional (an addition, ADR 0168), and the DTOs
    answer them only when they are set, so every other answer is the one the contract gave before them."""
    from datetime import UTC, datetime

    from jsonschema import Draft202012Validator
    from tranibor_api.schemas.actions import ActionSettlementDto
    from tranibor_api.schemas.agents import AgentReleaseVote

    components = contracts.load_openapi()["components"]
    schemas = components["schemas"]
    entry = schemas["Action"]["properties"]["decisions"]["items"]
    vote_schema = schemas["AgentRelease"]["properties"]["decisions"]["items"]
    for where, schema in (("ActionSettlement", schemas["ActionSettlement"]), ("Action.decisions", entry),
                          ("AgentRelease.decisions", vote_schema)):  # fmt: skip
        for mark in SOLE_MEMBER_MARKS:
            assert mark in schema["properties"], f"{where} does not name `{mark}`"
            assert mark not in schema.get("required", []), f"{where} makes `{mark}` required: a break"
    # Every field a DTO answers is one the contract names, and the contract names nothing the DTO lacks.
    assert set(ActionSettlementDto.model_fields) == set(schemas["ActionSettlement"]["properties"])
    assert set(AgentReleaseVote.model_fields) == set(vote_schema["properties"])

    at = datetime(2026, 11, 27, tzinfo=UTC)
    settled: dict[str, Any] = {
        "position": 0,
        "outcome": "made",
        "by": "me@home.test",
        "at": at,
        "note": "seen",
    }
    voted: dict[str, Any] = {"by": "me@home.test", "decision": "approve", "at": at}
    alone: dict[str, Any] = {"sole_member": True, "rule_asked": ["separation_of_duties"]}
    cases: list[tuple[str, dict[str, Any], Any, Any]] = [
        ("ActionSettlement", {"$ref": "#/components/schemas/ActionSettlement"},
         ActionSettlementDto(**settled), ActionSettlementDto(**settled, **alone)),
        ("AgentRelease.decisions", vote_schema,
         AgentReleaseVote(**voted), AgentReleaseVote(**voted, **alone)),
    ]  # fmt: skip
    for name, schema, plain, marked in cases:
        validator = Draft202012Validator({"components": components, **schema})
        answered = plain.model_dump(mode="json")
        assert not set(SOLE_MEMBER_MARKS) & set(answered), f"{name}: an unmarked answer carries no mark"
        assert plain.model_dump_json() == plain.model_dump_json(exclude=set(SOLE_MEMBER_MARKS)), name
        validator.validate(answered)
        answered = marked.model_dump(mode="json")
        assert {mark: answered[mark] for mark in SOLE_MEMBER_MARKS} == alone, name
        validator.validate(answered)
