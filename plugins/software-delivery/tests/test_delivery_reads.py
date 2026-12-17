"""A run's diff and a project's DORA metrics are the plugin's (ADR 0181, round D).

`getRunDiff` and `getProjectDora` left the core's `runs` and `costs` routers for
`tranibor_software_delivery.api`, served through `extensions.declare_router`.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tranibor_software_delivery.extension import register

ROOT = Path(__file__).resolve().parents[3]
READS = {"getRunDiff", "getProjectDora"}


def _operation_ids(app: Any) -> set[str]:
    return {
        operation["operationId"]
        for item in app.openapi()["paths"].values()
        for method, operation in item.items()
        if method in {"get", "post", "put", "patch", "delete"} and "operationId" in operation
    }


@pytest.fixture
def without_the_extension(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A deployment whose extension declares no route."""
    from tranibor_api.extensions import reset
    from tranibor_software_delivery import extension

    reset()
    monkeypatch.setattr(extension, "declare_api_parts", lambda: None)
    try:
        yield
    finally:
        monkeypatch.undo()
        reset()
        register()


def test_the_api_serves_the_diff_and_the_dora_metrics_through_the_extension() -> None:
    from tranibor_api.main import create_app

    app = create_app()
    assert _operation_ids(app) >= READS
    tags = {
        operation["operationId"]: operation["tags"]
        for item in app.openapi()["paths"].values()
        for operation in item.values()
        if isinstance(operation, dict) and operation.get("operationId") in READS
    }
    assert tags == {"getRunDiff": ["runs"], "getProjectDora": ["costs"]}


def test_without_the_extension_the_api_serves_neither(without_the_extension: None) -> None:
    from tranibor_api.main import create_app

    assert not READS & _operation_ids(create_app())


def test_the_core_s_routers_hold_neither() -> None:
    source = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "apps" / "api" / "src" / "tranibor_api" / "routers").rglob("*.py")
    )
    assert not [op for op in READS if f'operation_id="{op}"' in source]
