"""The application implements exactly the contract: the same paths, the same operations."""

from __future__ import annotations

from typing import Any

import tranibor_contracts as contracts

PREFIX = "/api/v1"

# Contract-first (ADR 0001): operations the contract declares before the API serves them. Each entry
# names the story that implements it; an entry the API does serve must be removed from here.
CONTRACT_ONLY: dict[str, str] = {
    # apps (ADR 0391-0396, S112-10)
    "getMyApp": "S112-25",
    "readAppScreen": "S112-25",
    "readAppBlock": "S112-25",
    "readAppItem": "S112-25",
    "readAppItemFile": "S112-25",
    "decideInApp": "S112-26",
    "startFromApp": "S112-26",
    "uploadToApp": "S112-26",
    "transcribeInApp": "S112-33",
    "streamAppEvents": "S112-27",
    "openAppPage": "S112-40",
    "listMyAppPushSubscriptions": "S112-27",
    "registerMyAppPushSubscription": "S112-27",
    "deleteMyAppPushSubscription": "S112-27",
    "readMyAppAccount": "S112-45",
    "listMyAppQuestions": "S112-67",
    "answerMyAppQuestion": "S112-67",
    "endMyAppSession": "S112-22",
    "signOutOfApp": "S112-22",
    "registerMyAppDevice": "S112-51",
    "reportPhoneEvents": "S112-51",
    "claimPhoneMessages": "S112-52",
    "reportPhoneMessage": "S112-52",
    "startAppConversation": "S112-46",
    "readAppConversation": "S112-46",
    "sendAppMessage": "S112-46",
    "readPublicApp": "S112-23",
    "readAppManifest": "S112-23",
    "readAppIcon": "S112-23",
    "joinApp": "S112-23",
    "askAppSignInCode": "S112-23",
    "signInToApp": "S112-23",
    "listInstallableApps": "S112-24",
    "listAppInstallations": "S112-24",
    "installApp": "S112-24",
    "getAppInstallation": "S112-24",
    "updateAppInstallation": "S112-24",
    "removeAppInstallation": "S112-24",
    "listAppPeople": "S112-23",
    "inviteToApp": "S112-23",
    "revokeAppInvitation": "S112-23",
    "removeAppPerson": "S112-23",
    "listAppRollouts": "S112-43",
    "startAppRollout": "S112-43",
    "getAppRollout": "S112-43",
    "controlAppRollout": "S112-43",
    "exportAppCustomer": "S112-45",
    "getAppExport": "S112-45",
    "downloadAppExport": "S112-45",
    "downloadAppUsage": "S112-47",
    "listModelRequests": "S106-42 (ADR 0384)",
    "createModelRequest": "S106-42 (ADR 0384)",
    "approveModelRequest": "S106-42 (ADR 0384)",
    "refuseModelRequest": "S106-42 (ADR 0384)",
    "withdrawModelRequest": "S106-42 (ADR 0384)",
}
CONTRACT_ONLY_PATHS: set[str] = {
    # apps (ADR 0391-0396, S112-10)
    "/me/apps/{org}/{app}",  # S112-25
    "/me/apps/{org}/{app}/screens/{screen}",  # S112-25
    "/me/apps/{org}/{app}/screens/{screen}/blocks/{block}",  # S112-25
    "/me/apps/{org}/{app}/items/{item}",  # S112-25
    "/me/apps/{org}/{app}/items/{item}/files/{file}",  # S112-25
    "/me/apps/{org}/{app}/items/{item}/decisions",  # S112-26
    "/me/apps/{org}/{app}/starts",  # S112-26
    "/me/apps/{org}/{app}/uploads",  # S112-26
    "/me/apps/{org}/{app}/transcriptions",  # S112-33
    "/me/apps/{org}/{app}/events/stream",  # S112-27
    "/me/apps/{org}/{app}/screens/{screen}/page",  # S112-40
    "/me/apps/{org}/{app}/push-subscriptions",  # S112-27
    "/me/apps/{org}/{app}/push-subscriptions/{id}",  # S112-27
    "/me/apps/{org}/{app}/account",  # S112-45
    "/me/apps/{org}/{app}/questions",  # S112-67
    "/me/apps/{org}/{app}/questions/{id}",  # S112-67
    "/me/apps/{org}/{app}/sessions/{id}",  # S112-22
    "/me/apps/{org}/{app}/sign-out",  # S112-22
    "/me/apps/{org}/{app}/device",  # S112-51
    "/me/apps/{org}/{app}/device/events",  # S112-51
    "/me/apps/{org}/{app}/device/outbox/claims",  # S112-52
    "/me/apps/{org}/{app}/device/outbox/{message}/report",  # S112-52
    "/me/apps/{org}/{app}/conversations",  # S112-46
    "/me/apps/{org}/{app}/conversations/{id}",  # S112-46
    "/me/apps/{org}/{app}/conversations/{id}/messages",  # S112-46
    "/public/apps/{org}/{app}",  # S112-23
    "/public/apps/{org}/{app}/manifest",  # S112-23
    "/public/apps/{org}/{app}/icon",  # S112-23
    "/public/apps/{org}/{app}/join",  # S112-23
    "/public/apps/{org}/{app}/sign-in-codes",  # S112-23
    "/public/apps/{org}/{app}/sign-in",  # S112-23
    "/orgs/{org}/app-catalogue",  # S112-24
    "/orgs/{org}/apps",  # S112-24
    "/orgs/{org}/apps/{app}",  # S112-24
    "/orgs/{org}/apps/{app}/people",  # S112-23
    "/orgs/{org}/apps/{app}/invitations",  # S112-23
    "/orgs/{org}/apps/{app}/invitations/{id}",  # S112-23
    "/orgs/{org}/apps/{app}/people/{id}",  # S112-23
    "/orgs/{org}/app-rollouts",  # S112-43
    "/orgs/{org}/app-rollouts/{id}",  # S112-43
    "/orgs/{org}/app-rollouts/{id}/control",  # S112-43
    "/orgs/{org}/apps/{app}/exports",  # S112-45
    "/orgs/{org}/apps/{app}/exports/{id}",  # S112-45
    "/orgs/{org}/apps/{app}/exports/{id}/file",  # S112-45
    "/orgs/{org}/app-usage",  # S112-47
    "/orgs/{org}/models/requests",
    "/orgs/{org}/models/requests/{request_id}/approve",
    "/orgs/{org}/models/requests/{request_id}/refuse",
    "/orgs/{org}/models/requests/{request_id}/withdraw",
}
VERBS = {"get", "post", "put", "patch", "delete"}
#: Contract-first for an input (ADR 0001): a body property or a query parameter the contract declares on an
#: operation the API already serves, before the API honours it. Until the story named serves it, the API
#: refuses it (422) rather than ignore it. The story that serves it removes the entry and the refusal.
CONTRACT_ONLY_INPUTS: dict[tuple[str, str], str] = {
    ("listUsableModels", "include"): "S106-41 (ADR 0384)",
    ("updateModelCatalogueEntry", "granted_projects"): "S106-41 (ADR 0384)",
}


def _absent_plugins() -> set[str]:
    """The plugins `openapi.yaml` marks operations for (`x-plugin`) whose extension this environment lacks.

    Their operations are served by the extension (ADR 0181, round D: the release train's routes are the
    `software-delivery` plugin's): where it is installed they are served like the core's, where it is not
    (the `core-without-plugins` job) none of them is.
    """
    from tranibor_adapters import EXTENSION_GROUP
    from tranibor_contracts import wire

    installed = {point.name for point in wire.entry_points(EXTENSION_GROUP)}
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


def test_each_input_declared_before_it_is_served_is_the_contract_s() -> None:
    """`CONTRACT_ONLY_INPUTS` names a query parameter or a body property the contract declares, optional, on
    an operation the API serves: a stale or misspelt entry would excuse nothing."""
    spec = contracts.load_openapi()
    schemas = spec["components"]["schemas"]
    operations = {
        op["operationId"]: op for item in spec["paths"].values() for verb, op in item.items() if verb in VERBS
    }
    for (operation_id, name), story in CONTRACT_ONLY_INPUTS.items():
        assert operation_id in operations and operation_id not in CONTRACT_ONLY, (operation_id, story)
        operation = operations[operation_id]
        queried = {p.get("name"): p for p in operation.get("parameters", []) if p.get("in") == "query"}
        body = (
            operation.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema", {})
        )
        schema = schemas[body["$ref"].rsplit("/", 1)[-1]] if "$ref" in body else body
        if name in queried:
            assert not queried[name].get("required"), (operation_id, name)
        else:
            assert name in schema.get("properties", {}), f"{operation_id} declares no `{name}` ({story})"
            assert name not in schema.get("required", []), (operation_id, name)


async def test_health_endpoints(client: Any) -> None:
    assert (await client.get("/healthz")).json() == {"status": "ok"}
    ready = await client.get("/readyz")
    assert ready.status_code == 200


#: What a decision the sole member of a personal installation took alone carries (ADR 0242 §3, S89-11).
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


async def test_the_served_delivery_sections_keep_their_typed_shape(app: Any) -> None:
    """A section that drops its defaults when written does so field by field (`exclude_if`), never with a
    wrap serializer that the served OpenAPI reads as a bare object (S58-18, review of #2913)."""
    schemas = app.openapi()["components"]["schemas"]
    for name, fields in {
        "StageDelivery": {"repo", "repositories", "commands"},
        "ResultDelivery": {"branch", "commits", "repositories"},
        "ProjectDelivery": {"repo", "repositories", "work_item_scope", "merge_order"},
        "NamedRepository": {"name", "url", "access"},
    }.items():
        served = [v for k, v in schemas.items() if k == name or k.startswith(f"{name}-")]
        assert served, name
        for schema in served:
            assert fields <= set(schema.get("properties", {})), (name, schema)
