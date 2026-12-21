"""A model marked `fromUpstream` takes its prices and its provider's model from its upstream (ADR 0345).

The chart renders the mark, the init container and the script; the script (`files/fill_from_upstream.py`)
reads the upstream's `/model/info` and fills each marked model, or stops the pod from starting.
"""

from __future__ import annotations

import importlib.util
import json
import pathlib
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import ModuleType
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
SCRIPT = CHART / "charts" / "litellm" / "files" / "fill_from_upstream.py"
L = "litellm"
GATEWAY = "http://gw.inference.svc:4000"
KEY = "sk-test-upstream"  # gitleaks:allow


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("fill_from_upstream", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fill_from_upstream = _script()


def _model(**over: Any) -> dict[str, Any]:
    return {
        "alias": "platform/claude-opus",
        "model": "anthropic/tranibor-claude-opus",
        "apiBase": GATEWAY,
        "apiKeyEnv": "PLATFORM_LLM_KEY",
        "fromUpstream": True,
        **over,
    }


def _render(tmp_path: pathlib.Path, models: list[dict[str, Any]]) -> subprocess.CompletedProcess[str]:
    values = tmp_path / "v.yaml"
    values.write_text(
        yaml.safe_dump(
            {
                L: {
                    "extraSecretEnv": [
                        {"name": "PLATFORM_LLM_KEY", "secretName": "gw", "key": "platform-llm-key"}
                    ],
                    "models": models,
                }
            }
        )
    )
    cmd = ["helm", "template", "c", str(CHART), "--set", "global.gateway.embedded=true", "-f", str(values)]
    return subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=120)


def _docs(out: subprocess.CompletedProcess[str]) -> dict[str, dict[str, Any]]:
    assert out.returncode == 0, out.stderr
    return {
        d["kind"]: d
        for d in yaml.safe_load_all(out.stdout)
        if d and d.get("metadata", {}).get("name") == "c-litellm"
    }


helm = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


@helm
def test_a_model_read_from_its_upstream_is_marked_and_the_pod_reads_it_before_starting(
    tmp_path: pathlib.Path,
) -> None:
    embed = _model(
        alias="platform/embed",
        model="openai/tranibor-embed",
        mode="embedding",
        modelInfo={"provider_model": "openai/text-embedding-3-small"},
    )
    docs = _docs(_render(tmp_path, [_model(), embed]))
    data = docs["ConfigMap"]["data"]
    opus, embedding = yaml.safe_load(data["config.yaml"])["model_list"]
    assert opus["model_info"] == {"tranibor_from_upstream": True}
    assert opus["litellm_params"] == {
        "model": "anthropic/tranibor-claude-opus",
        "api_base": GATEWAY,
        "api_key": "os.environ/PLATFORM_LLM_KEY",
    }
    assert embedding["model_info"] == {
        "tranibor_from_upstream": True,
        "mode": "embedding",
        "provider_model": "openai/text-embedding-3-small",
    }
    assert data["fill_from_upstream.py"].strip() == SCRIPT.read_text().strip()
    pod = docs["Deployment"]["spec"]["template"]["spec"]
    (init,) = pod["initContainers"]
    assert init["command"] == ["python", "/etc/litellm/fill_from_upstream.py", "/etc/litellm", "/run/litellm"]
    assert init["image"] == pod["containers"][0]["image"]
    assert [e["name"] for e in init["env"]] == ["PLATFORM_LLM_KEY"]
    assert init["securityContext"]["capabilities"] == {"drop": ["ALL"]}
    litellm = pod["containers"][0]
    assert litellm["args"][:2] == ["--config", "/run/litellm/config.yaml"]
    assert {"name": "filled", "mountPath": "/run/litellm"} in litellm["volumeMounts"]
    assert {"name": "filled", "emptyDir": {"sizeLimit": "16Mi"}} in pod["volumes"]


@helm
def test_without_a_model_read_from_its_upstream_nothing_changes(tmp_path: pathlib.Path) -> None:
    local = {"alias": "platform/standard", "model": "openai/gpt-5.5", "inputCostPerToken": 1e-6}
    docs = _docs(_render(tmp_path, [local]))
    assert "fill_from_upstream.py" not in docs["ConfigMap"]["data"]
    pod = docs["Deployment"]["spec"]["template"]["spec"]
    assert "initContainers" not in pod
    assert pod["containers"][0]["args"][:2] == ["--config", "/etc/litellm/config.yaml"]
    assert [v["name"] for v in pod["volumes"]] == ["config"]


@helm
@pytest.mark.parametrize(
    ("over", "refusal"),
    [
        ({"inputCostPerToken": 1e-6}, "remove inputCostPerToken and outputCostPerToken"),
        (
            {"modelInfo": {"cache_read_input_token_cost": 1e-8}},
            "remove modelInfo.cache_read_input_token_cost",
        ),
        ({"modelInfo": {"tiered_pricing": []}}, "remove modelInfo.tiered_pricing"),
        ({"apiBase": ""}, "has no apiBase, nor upstream.apiBase"),
    ],
)
def test_a_model_read_from_its_upstream_carries_no_price_of_its_own(
    tmp_path: pathlib.Path, over: dict[str, Any], refusal: str
) -> None:
    out = _render(tmp_path, [_model(**over)])
    assert out.returncode != 0
    assert "platform/claude-opus reads its" in out.stderr and refusal in out.stderr, out.stderr


# What the platform's gateway answered on 2026-12-21 for two aliases, trimmed: the tiers' prices come back
# as strings (YAML 1.1's reading of `1e-08`, #2150), the sheet carries more than the operator wrote.
HAIKU = {
    "model_name": "tranibor-claude-haiku",
    "litellm_params": {
        "model": "anthropic/claude-haiku-5-5",
        "input_cost_per_token": 1e-07,
        "output_cost_per_token": 5e-07,
        "tiered_pricing": [
            {"range": [0, 100000], "input_cost_per_token": "1e-07", "cache_read_input_token_cost": "1e-08"},
            {"range": [100000, 1000000], "input_cost_per_token": "5e-07", "output_cost_per_token": 2.5e-06},
        ],
    },
    "model_info": {
        "id": "abc",
        "key": "claude-haiku-5-5",
        "description": "tranibor: Claude Haiku 5.5",
        "litellm_provider": "anthropic",
        "mode": "chat",
        "input_cost_per_token": 1e-07,
        "output_cost_per_token": 5e-07,
        "cache_read_input_token_cost": 1e-08,
        "input_cost_per_token_batches": 5e-08,
        "max_input_tokens": 1000000,
        "supports_vision": True,
        "supports_function_calling": True,
        "supported_openai_params": ["stream"],
        "output_cost_per_reasoning_token": None,
    },
}
DECIDE = {
    "model_name": "tranibor-decide",
    "litellm_params": {"model": "openai/gpt-6-luna"},
    "model_info": {
        "input_cost_per_token": 1e-07,
        "output_cost_per_token": 5e-07,
        "cache_read_input_token_cost": 1e-08,
    },
}


def _config(*models: dict[str, Any]) -> dict[str, Any]:
    return {"model_list": list(models), "general_settings": {"store_model_in_db": False}}


def _marked(alias: str, model: str, **info: Any) -> dict[str, Any]:
    return {
        "model_name": alias,
        "litellm_params": {"model": model, "api_base": GATEWAY, "api_key": "os.environ/PLATFORM_LLM_KEY"},
        "model_info": {"tranibor_from_upstream": True, **info},
    }


@pytest.fixture
def key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PLATFORM_LLM_KEY", KEY)


def _listing(*entries: dict[str, Any]) -> Any:
    calls: list[tuple[str, str]] = []

    def fetcher(api_base: str, api_key: str) -> dict[str, Any]:
        calls.append((api_base, api_key))
        return {e["model_name"]: e for e in entries}

    fetcher.calls = calls  # type: ignore[attr-defined]
    return fetcher


@pytest.mark.usefixtures("key")
def test_a_marked_model_takes_the_upstream_s_prices_limits_and_provider_model() -> None:
    config = _config(
        _marked("platform/cheap", "anthropic/tranibor-claude-haiku"),
        _marked("platform/decide", "openai/tranibor-decide"),
        _marked(
            "platform/embed", "anthropic/tranibor-claude-haiku", mode="chat", provider_model="vendor/own"
        ),
        {
            "model_name": "platform/local",
            "litellm_params": {"model": "openai/x"},
            "model_info": {"mode": "chat"},
        },
    )
    fetcher = _listing(HAIKU, DECIDE)
    lines = fill_from_upstream.fill(config, fetcher)
    cheap, decide, own, local = (m["model_info"] for m in config["model_list"])
    assert cheap == {
        "input_cost_per_token": 1e-07,
        "output_cost_per_token": 5e-07,
        "cache_read_input_token_cost": 1e-08,
        "input_cost_per_token_batches": 5e-08,
        "max_input_tokens": 1000000,
        "supports_vision": True,
        "supports_function_calling": True,
        "tiered_pricing": [
            {"range": [0, 100000], "input_cost_per_token": 1e-07, "cache_read_input_token_cost": 1e-08},
            {"range": [100000, 1000000], "input_cost_per_token": 5e-07, "output_cost_per_token": 2.5e-06},
        ],
        "provider_model": "anthropic/claude-haiku-5-5",
    }
    assert decide["cache_read_input_token_cost"] == 1e-08 and decide["provider_model"] == "openai/gpt-6-luna"
    # What the operator wrote wins; the mark is gone; an unmarked model is untouched.
    assert own["provider_model"] == "vendor/own" and own["mode"] == "chat"
    assert all("tranibor_from_upstream" not in m["model_info"] for m in config["model_list"])
    assert local == {"mode": "chat"}
    # One read per gateway and key, with the model's own key.
    assert fetcher.calls == [(GATEWAY, KEY)]
    assert (
        lines[0]
        == "platform/cheap <- tranibor-claude-haiku: anthropic/claude-haiku-5-5, 1e-07 / 5e-07 USD per token"
    )
    # LiteLLM reads every price as a number again.
    reread = yaml.safe_load(yaml.safe_dump(config))["model_list"][0]["model_info"]["tiered_pricing"]
    assert all(isinstance(v, float) for tier in reread for k, v in tier.items() if k != "range")


@pytest.mark.usefixtures("key")
@pytest.mark.parametrize(
    ("listed", "refusal"),
    [
        ((DECIDE,), "does not list tranibor-claude-haiku (for platform/cheap); it lists tranibor-decide"),
        (
            ({**HAIKU, "model_info": {"input_cost_per_token": 1e-07}, "litellm_params": {}},),
            "has no output_cost_per_token",
        ),
    ],
)
def test_an_alias_the_upstream_does_not_price_stops_the_pod(
    listed: tuple[dict[str, Any], ...], refusal: str
) -> None:
    config = _config(_marked("platform/cheap", "anthropic/tranibor-claude-haiku"))
    with pytest.raises(SystemExit, match=re.escape(refusal)):
        fill_from_upstream.fill(config, _listing(*listed))


def test_an_empty_key_stops_the_pod(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PLATFORM_LLM_KEY", raising=False)
    config = _config(_marked("platform/cheap", "anthropic/tranibor-claude-haiku"))
    with pytest.raises(SystemExit, match="the variable PLATFORM_LLM_KEY is empty"):
        fill_from_upstream.fill(config, _listing(HAIKU))


@pytest.fixture
def gateway() -> Iterator[tuple[str, list[str]]]:
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(f"{self.path} {self.headers.get('Authorization')}")
            body = json.dumps({"data": [HAIKU, DECIDE]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: Any) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()


def test_the_upstream_is_read_on_model_info_with_the_bearer(gateway: tuple[str, list[str]]) -> None:
    base, seen = gateway
    listed = fill_from_upstream.fetch(base + "/v1/", KEY)
    assert sorted(listed) == ["tranibor-claude-haiku", "tranibor-decide"]
    assert seen == [f"/v1/model/info Bearer {KEY}"]


def test_an_upstream_that_does_not_answer_stops_the_pod() -> None:
    with pytest.raises(SystemExit, match=r"http://127\.0\.0\.1:9/model/info did not answer after 2 attempts"):
        fill_from_upstream.fetch("http://127.0.0.1:9", KEY, attempts=2, pause_s=0)


def test_the_script_copies_the_callbacks_and_writes_the_filled_config(
    tmp_path: pathlib.Path, gateway: tuple[str, list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    base, _ = gateway
    monkeypatch.setenv("PLATFORM_LLM_KEY", KEY)
    source, target = tmp_path / "etc", tmp_path / "run"
    (source / "..2026_12_21").mkdir(parents=True)
    marked = _marked("platform/cheap", "anthropic/tranibor-claude-haiku")
    marked["litellm_params"]["api_base"] = base
    (source / "config.yaml").write_text(yaml.safe_dump(_config(marked)))
    (source / "guard.py").write_text("GUARD = 1\n")
    assert fill_from_upstream.main(["fill", str(source), str(target)]) == 0
    assert sorted(p.name for p in target.iterdir()) == ["config.yaml", "guard.py"]
    filled = yaml.safe_load((target / "config.yaml").read_text())
    assert filled["model_list"][0]["model_info"]["provider_model"] == "anthropic/claude-haiku-5-5"
    assert filled["general_settings"] == {"store_model_in_db": False}
