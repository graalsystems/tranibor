"""Every path the platform or an agent asks of the gateway with a minted key is one the key may call.

`KEY_ROUTES` is an allowlist LiteLLM enforces with a 403: a path added elsewhere and forgotten there breaks
the runs that use it, and only on a real gateway. Each list of paths is read where it is kept.
"""

from __future__ import annotations

import pytest
from tranibor_adapters.decisions import systemone_url
from tranibor_adapters.gateway.litellm import DECISION_ROUTES, KEY_ROUTES, REALTIME_ROUTES
from tranibor_agent_sdk.llm import MODEL_PATHS
from tranibor_api.services.agent_realtime import realtime_url
from tranibor_api.services.agent_sessions import _DOORS
from tranibor_runner.backends.others import goose_gateway_env
from tranibor_runner.loopback import model as loopback

GATEWAY = "http://gateway"
BASES = (GATEWAY, f"{GATEWAY}/v1")


def _allows(routes: tuple[str, ...], path: str) -> bool:
    """LiteLLM's own rule (1.108.12, `_route_matches_allowed_route`)."""
    return any(path == route or path.startswith(f"{route}/") for route in routes)


def _path(url: str) -> str:
    return "/" + url.split("://", 1)[1].partition("/")[2].partition("?")[0]


@pytest.mark.parametrize("prefix", ["", "/v1"])
@pytest.mark.parametrize("path", MODEL_PATHS)
def test_a_coded_agent_s_model_paths(prefix: str, path: str) -> None:
    assert _allows(KEY_ROUTES, prefix + path)


@pytest.mark.parametrize("path", sorted(loopback.PATHS | loopback._UNCOUNTED))
def test_what_the_runner_forwards_for_a_container(path: str) -> None:
    assert _allows(KEY_ROUTES, f"/v1/{path}")


@pytest.mark.parametrize("version", ["v1", "v1beta"])
@pytest.mark.parametrize("action", ["generateContent", "streamGenerateContent", "countTokens"])
def test_what_gemini_cli_calls(version: str, action: str) -> None:
    path = f"{version}/models/platform%2Fstandard:{action}"
    assert loopback._GEMINI.match(path)
    assert _allows(KEY_ROUTES, f"/{path}")


@pytest.mark.parametrize("base", BASES)
def test_what_goose_calls(base: str) -> None:
    assert _allows(KEY_ROUTES, "/" + goose_gateway_env(base)["OPENAI_BASE_PATH"])


@pytest.mark.parametrize("base", BASES)
def test_a_decision_step_s_path_is_its_key_s_alone(base: str) -> None:
    path = _path(systemone_url(base))
    assert _allows(DECISION_ROUTES, path) and not _allows((*KEY_ROUTES, *REALTIME_ROUTES), path)


@pytest.mark.parametrize("base", BASES)
def test_a_voice_session_s_path_is_its_key_s_alone(base: str) -> None:
    path = _path(realtime_url(base, "platform/voice"))
    assert _allows(REALTIME_ROUTES, path) and not _allows((*KEY_ROUTES, *DECISION_ROUTES), path)


def test_an_agent_s_doors_are_the_gateway_s_paths() -> None:
    routes = (*KEY_ROUTES, *REALTIME_ROUTES)
    assert not [
        door for door in _DOORS.values() if not (_allows(routes, door) and _allows(routes, f"/v1{door}"))
    ]
