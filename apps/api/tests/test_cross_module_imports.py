"""The API test modules import each other only through sources that stay put (S45-42).

The alphabetical slices that rename the API test files (S45-19 to S45-21) each rename a few modules.
A test module that imports a helper from a module another slice is about to rename breaks that slice's
import, and the failure shows up in a file the slice never touched. What two modules share lives in
`kits/` instead; the sources listed here are the test modules whose names are English and are not
renamed, so importing from them is safe. Test modules are never shimmed (rule g).
"""

from __future__ import annotations

import ast
import os
import pathlib
import subprocess
import sys

TESTS = pathlib.Path(__file__).resolve().parent

#: Test modules, under their final English names, that other test modules may import from.
ALLOWED_SOURCES = frozenset(
    {
        # #3021: the comment commands of every forge reuse the tracker tests' links, members and controls.
        # S102-03: a recipe's calls reuse the member secrets' server and fixtures.
        # S89-36, S89-37: the runner-placed turn tests reuse the platform conversation tests' helpers.
        # S89-66, S89-67, S89-77, S89-87: the event rules, proposals and chat triggers share the chat door's
        # S97-09b: the records tests reuse the sharing tests' people and fixtures.
        # S97-09c: the records roles' matrix plays on the records tests' page, people and fixtures.
        # S97-09e: a page's openings are proved on the records policies' scene, on PostgreSQL.
        # S97-09e: a page's records reuse the pages tests' change to an artifact's records.
        # S98: the parked abandon's tests replay the escalation tests' workflow and helpers.
        # and the rules' helpers.
        # S88-09: the knowledge audit's tests reuse the sources tests' SharePoint source.
        # #3530: the render checks' tests reuse the theme title font tests' fixtures.
        # ADR 0347 (#3507): a project's health tests reuse the MCP door readers' contributor and reader run.
        # S104-12: the MCP door's handoff tool reuses the handoff tests' work item and code session.
        # S112-27: what an app is told reuses the scene of the screens' tests.
        # S106-45: a discussion's granted models reuse the cheaper model tests' and the run grants' scenes.
        # S89-99: the agreements to accept in advance reuse the project rule tests' births and gestures.
        # S106: opening a model with a token reuses the model requests' catalogue entries and their reader.
        "test_a2a_guide",
        "test_a2a_inbound",
        "test_a2a_push",
        "test_a2a_replicas_and_limits",
        "test_action_relay",
        "test_agent_hosted_sessions",
        "test_agent_monthly_cap",
        "test_agent_realtime",
        "test_agent_release_channels",
        "test_agent_sessions",
        "test_artifact_pages",
        "test_artifact_records",
        "test_artifact_records_postgres",
        "test_assistant_cheaper_model",
        "test_assistant_task_events",
        "test_broker",
        "test_broker_result_bounds",
        "test_budget_alerts",
        "test_catalogue_provenance_migration",
        "test_chat_door",
        "test_contract_conformance",
        "test_conversation_actions",
        "test_conversation_follow",
        "test_conversation_launches",
        "test_conversation_runner_tokens",
        "test_default_responsible",
        "test_device_pairing",
        "test_escalation_decisions",
        "test_event_proposals",
        "test_event_rules",
        "test_hosted_sources",
        "test_human_task",
        "test_knowledge_distillation_passes",
        "test_knowledge_files",
        "test_knowledge_index",
        "test_knowledge_project_owned",
        "test_knowledge_rights",
        "test_knowledge_sources",
        "test_mcp_assistants",
        "test_mcp_door",
        "test_mcp_door_readers",
        "test_member_secrets",
        "test_migrations",
        "test_model_grants_run",
        "test_model_requests",
        "test_network_policy_api",
        "test_org_slug_aliases",
        "test_outbound_proxy",
        "test_page_title_font",
        "test_person_artifacts_sharing",
        "test_plugin_installer",
        "test_plugin_servers",
        "test_plugin_sources",
        "test_plugin_tracker",
        "test_remote_agents",
        "test_restricted_outputs",
        "test_run_transcript",
        "test_skill_catalogue",
        "test_skills_from_git",
        "test_standing_acceptances",
        "test_tool_offers",
        "test_tracker_assignee_responsible",
        "test_tracker_controls",
        "test_triggers",
        "test_web_fetch_tool",
        "test_web_search_tool",
        "test_work_item_handoff",
        "test_work_item_responsible_at_birth",
    }
)


def _test_sources(path: pathlib.Path) -> list[tuple[int, str]]:
    """The test modules `path` imports with a relative `from .test_X import` or `from . import test_X`."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.ImportFrom) or node.level != 1:
            continue
        if node.module:
            if node.module.startswith("test_"):
                found.append((node.lineno, node.module))
        else:
            found.extend((node.lineno, a.name) for a in node.names if a.name.startswith("test_"))
    return found


def test_test_modules_import_only_english_sources() -> None:
    offenders = sorted(
        f"{path.name}:{line} imports {source}"
        for path in TESTS.rglob("*.py")
        for line, source in _test_sources(path)
        if source not in ALLOWED_SOURCES
    )
    assert not offenders, "move the helper into apps/api/tests/kits/ and import it from there:\n" + "\n".join(
        offenders
    )


def test_postgres_switch_reads_the_english_variable() -> None:
    env = {k: v for k, v in os.environ.items() if "SUITE" not in k}
    env["TRANIBOR_TEST_SUITE_ON_POSTGRES"] = "1"
    # Whatever the directory pytest runs from, the package this module is imported as must resolve.
    package_root = TESTS
    for _ in (__package__ or "").split("."):
        package_root = package_root.parent
    env["PYTHONPATH"] = os.pathsep.join([str(package_root), *sys.path])
    code = f"import importlib; print(importlib.import_module('{__package__}.conftest').SUITE_ON_POSTGRES)"
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False)
    assert out.stdout.strip() == "True", out.stderr
