"""Fills the models marked `fromUpstream` with what their upstream gateway says of them (ADR 0345).

Run by the embedded gateway's init container, before LiteLLM starts:

    python fill_from_upstream.py <config dir> <output dir>

It copies every file of the config dir (the config and the callbacks it loads) to the output dir, and
rewrites `config.yaml` there. For each model whose `model_info` carries `tranibor_from_upstream`, it asks
the model's `api_base` for `/model/info` with the model's own key, finds the upstream alias (the model's
name after its provider prefix: `anthropic/tranibor-claude-opus` → `tranibor-claude-opus`), and copies:

- its price sheet: every key with `cost` in its name, and `tiered_pricing`;
- its limits and capabilities: `max_*` and `supports_*`;
- `provider_model`: the provider's model behind the alias (`litellm_params.model` upstream).

A key the operator wrote in the model's `modelInfo` wins over the upstream's. A price that arrives as a
string (`"1e-08"`, YAML 1.1's reading of `toYaml`'s output, #2150) is turned into a number.

It fails closed: an upstream that does not answer, or does not list the alias, or lists it without an
input and an output price, stops the pod from starting. A model with no price counts nothing against a
run's budget (ADR 0004), and a wrong counter is worse than none. The pod that runs keeps running.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import yaml

MARK = "tranibor_from_upstream"
ATTEMPTS = 5
TIMEOUT_S = 15.0


def _wanted(key: str) -> bool:
    return "cost" in key or key == "tiered_pricing" or key.startswith(("max_", "supports_"))


def _number(value: Any) -> Any:
    """A price written as a string becomes a float; lists and mappings are walked."""
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return value
    if isinstance(value, list):
        return [_number(v) for v in value]
    if isinstance(value, dict):
        return {k: (v if k == "range" else _number(v)) for k, v in value.items()}
    return value


def _key(api_key: str | None) -> str:
    if api_key and api_key.startswith("os.environ/"):
        name = api_key.removeprefix("os.environ/")
        value = os.environ.get(name, "")
        if not value:
            raise SystemExit(f"fill_from_upstream: the variable {name} is empty")
        return value
    return api_key or ""


def fetch(api_base: str, api_key: str, *, attempts: int = ATTEMPTS, pause_s: float = 3.0) -> dict[str, Any]:
    """`GET <api_base>/model/info`, as the key sees it: `{alias: entry}`."""
    url = api_base.rstrip("/") + "/model/info"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})  # noqa: S310 - the operator's URL
    last = ""
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
                body = json.load(response)
            return {entry["model_name"]: entry for entry in body.get("data", [])}
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, KeyError) as error:
            last = f"{type(error).__name__}: {error}"
            if attempt < attempts:
                time.sleep(pause_s * attempt)
    raise SystemExit(f"fill_from_upstream: {url} did not answer after {attempts} attempts ({last})")


def facts(entry: dict[str, Any]) -> dict[str, Any]:
    """What a local model takes from its upstream entry."""
    info = dict(entry.get("model_info") or {})
    # The operator's own price lines upstream (`litellm_params`) win over the price sheet's.
    info.update(
        {k: v for k, v in (entry.get("litellm_params") or {}).items() if "cost" in k or k == "tiered_pricing"}
    )
    out = {k: _number(v) for k, v in info.items() if _wanted(k) and v is not None}
    model = (entry.get("litellm_params") or {}).get("model")
    if model:
        out["provider_model"] = model
    return out


def fill(config: dict[str, Any], fetcher: Any = fetch) -> list[str]:
    """Fills `config` in place; returns one line per filled model, for the pod's log."""
    seen: dict[tuple[str, str], dict[str, Any]] = {}
    lines: list[str] = []
    for model in config.get("model_list") or []:
        info = model.get("model_info") or {}
        if not info.pop(MARK, False):
            continue
        params = model["litellm_params"]
        alias = model["model_name"]
        api_base = params.get("api_base")
        if not api_base:
            raise SystemExit(f"fill_from_upstream: {alias} reads its upstream but has no api_base")
        api_key = _key(params.get("api_key"))
        upstream_name = params["model"].split("/", 1)[-1]
        if (api_base, api_key) not in seen:
            seen[(api_base, api_key)] = fetcher(api_base, api_key)
        listed = seen[(api_base, api_key)]
        if upstream_name not in listed:
            raise SystemExit(
                f"fill_from_upstream: {api_base} does not list {upstream_name} (for {alias}); "
                f"it lists {', '.join(sorted(listed)) or 'nothing'}"
            )
        upstream = facts(listed[upstream_name])
        for price in ("input_cost_per_token", "output_cost_per_token"):
            if not isinstance(upstream.get(price), (int, float)):
                raise SystemExit(f"fill_from_upstream: {upstream_name} has no {price} upstream (for {alias})")
        # What the operator wrote for this model wins (a vendor's name, a capability).
        model["model_info"] = {**upstream, **info}
        filled = model["model_info"]
        lines.append(
            f"{alias} <- {upstream_name}: {filled.get('provider_model')}, "
            f"{filled['input_cost_per_token']:.3g} / {filled['output_cost_per_token']:.3g} USD per token"
        )
    return lines


def main(argv: list[str]) -> int:
    source, target = Path(argv[1]), Path(argv[2])
    target.mkdir(parents=True, exist_ok=True)
    for path in source.iterdir():
        # A ConfigMap's files are symbolic links into `..data`; copy what they point to.
        if path.name.startswith(".."):
            continue
        if path.is_file():
            shutil.copyfile(path, target / path.name)
    config = yaml.safe_load((source / "config.yaml").read_text())
    for line in fill(config):
        print(f"fill_from_upstream: {line}", flush=True)
    (target / "config.yaml").write_text(yaml.safe_dump(config, sort_keys=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
