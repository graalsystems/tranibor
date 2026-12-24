"""Web Push through the chart (ADR 0194 §2): the VAPID key by reference, from a Secret the operator made."""

from __future__ import annotations

import pathlib
import shutil
import subprocess
from typing import Any

import pytest
import yaml

CHART = pathlib.Path(__file__).resolve().parents[2] / "charts" / "tranibor"
KEY = "TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY"
SUBJECT = "TRANIBOR_WEB_PUSH_SUBJECT"

pytestmark = pytest.mark.skipif(shutil.which("helm") is None, reason="helm absent")


def _render(*sets: str) -> subprocess.CompletedProcess[str]:
    command = ["helm", "template", "tranibor", str(CHART)]
    for override in sets:
        command += ["--set-json", override]
    return subprocess.run(command, capture_output=True, text=True, check=False)


def _api(*sets: str) -> dict[str, Any]:
    rendered = _render(*sets)
    assert rendered.returncode == 0, rendered.stderr[-600:]
    for doc in yaml.safe_load_all(rendered.stdout):
        if doc and doc["kind"] == "Deployment" and doc["metadata"]["name"] == "tranibor-api":
            return doc["spec"]["template"]
    raise AssertionError("no API Deployment")


def _env(template: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {entry["name"]: entry for entry in template["spec"]["containers"][0]["env"]}


def test_without_a_secret_web_push_stays_off() -> None:
    env = _env(_api())
    assert KEY not in env and SUBJECT not in env


def test_a_secret_gives_the_api_the_key_by_reference() -> None:
    template = _api(
        'tranibor-api.webPush.existingSecret="push-keys"',
        'tranibor-api.webPush.subject="mailto:ops@acme.example"',
    )
    env = _env(template)
    assert env[KEY]["valueFrom"]["secretKeyRef"] == {"name": "push-keys", "key": "vapid-private-key"}
    assert env[SUBJECT]["value"] == "mailto:ops@acme.example"
    assert (
        template["metadata"]["annotations"]["checksum/config"]
        != _api()["metadata"]["annotations"]["checksum/config"]
    )


def test_the_entry_of_the_secret_is_a_value() -> None:
    env = _env(
        _api('tranibor-api.webPush.existingSecret="push-keys"', 'tranibor-api.webPush.privateKeyKey="vapid"')
    )
    assert env[KEY]["valueFrom"]["secretKeyRef"]["key"] == "vapid"


def test_a_contact_that_is_no_address_refuses_to_render() -> None:
    rendered = _render(
        'tranibor-api.webPush.existingSecret="push-keys"', 'tranibor-api.webPush.subject="ops"'
    )
    assert rendered.returncode != 0 and "webPush.subject" in rendered.stderr


def test_the_key_is_not_given_twice() -> None:
    rendered = _render(
        'tranibor-api.webPush.existingSecret="push-keys"',
        f'global.extraEnv=[{{"name":"{KEY}","value":"x"}}]',
    )
    assert rendered.returncode != 0 and "tranibor-api.webPush" in rendered.stderr
