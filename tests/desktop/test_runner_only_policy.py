"""The policy the desktop app writes for a hosted runner (S89-88) is a document the daemon's loader accepts.

The Rust test `the_policy_is_the_document_the_daemon_reads` compares what `runner_only::policy_document`
builds with this golden file; here the daemon's own loader reads the same file, in docker mode with runs
enabled and no endpoint, and the schema's closed shape holds.
"""

from __future__ import annotations

import json
from pathlib import Path

import jsonschema
from tranibor_outpost import policy

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "apps/desktop/src-tauri/tests/golden/runner_only_policy.json"


def test_the_golden_policy_is_a_document_of_the_policy_schema() -> None:
    schema = json.loads((ROOT / "packages/contracts/schemas/outpost-policy.schema.json").read_text("utf-8"))
    jsonschema.Draft202012Validator(schema).validate(json.loads(GOLDEN.read_text("utf-8")))


def test_the_daemons_loader_accepts_it_and_runs_in_docker_with_no_endpoint(tmp_path: Path) -> None:
    loaded = policy.load(GOLDEN, tmp_path)
    assert loaded.runs is not None and loaded.runs.enabled and loaded.runs.mode == "docker"
    assert not loaded.endpoints
    assert loaded.control_plane == "https://door.tranibor.example.com"
