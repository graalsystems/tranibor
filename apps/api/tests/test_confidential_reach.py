# SPDX-License-Identifier: Apache-2.0
"""What the filter of confidential projects reaches (ADR 0372): every table, and no SQL it cannot see.

The filter follows a table's `project_id` or its foreign keys to a project. What it cannot follow is written
here with the reason it is safe, and a new table, or a new query written as text, fails until it is judged.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import tranibor_api
from tranibor_api.db.base import Base
from tranibor_api.services import confidential

SOURCE = Path(tranibor_api.__file__).parent

#: The tables no foreign key ties to a project, by the reason the filter leaves them whole.
WHOLE: dict[str, str] = {
    "the installation's own state": """installation retention_passes runner_capacity_reports object_deletions
        owner_tickets webhook_deliveries temporal_data_keys agent_backends templates github_app_registrations
        saml_consumed_assertions""",
    "people, groups and sign-in": """users user_avatars user_sessions passkeys passkey_challenges
        device_authorizations org_groups org_group_members org_saml_idps connected_accounts
        linked_accounts""",
    "the organisation's settings and catalogues, shown by their own permission": """organizations
        org_slug_aliases org_connectors connector_operations org_egress_rules org_plugins org_plugin_files
        org_plugin_approvals org_secrets org_space_policies org_workflows model_catalogue model_providers
        mcp_server_requests remote_credentials github_installations hosted_builds skills skill_versions
        outposts outpost_enrolments outpost_instances automation_grants assistant_installations
        assistant_tool_bindings""",
    "the audit journal, whole for whoever may audit (ADR 0372 §3)": """audit_log audit_chain_heads
        audit_checkpoints audit_export_cursors""",
    "a person's own, read by that person: their notices, rules, delegations and lent account": """
        personal_notices notice_channels push_subscriptions push_deliveries chat_events event_rules
        delegations
        task_subscriptions task_events lent_accounts""",
    "what an assistant looked at, read for one discussion that was itself read": "assistant_reads",
    "what hangs from an artifact a person keeps and shares themselves": """artifact_grants artifact_reads
        artifact_records artifact_schedules tool_offers""",
    "the organisation's usage by month, counts without a project (ADR 0383)": "usage_activity usage_months",
    "a pass over an app's customers, the organisation's own (ADR 0396)": "app_rollouts",
}
#: The filter reads these by the project's slug, by a criterion of their own.
BY_SLUG = {"projects", "knowledge_bases", "budget_alerts"}
#: Functions with SQL written as text that names a mapped table: `file:function` → why no filter is missing.
TEXT_SQL = {
    "audit_chain.py:_links": "the audit journal, whole for whoever may audit",
    "knowledge/audit.py:_pgvectors": "one base, which its caller loaded through the ORM",
    "knowledge/index.py:_full_text": "the bases its caller loaded through the ORM (`visible_to`)",
    "knowledge/index.py:_nearest": "the bases its caller loaded through the ORM (`visible_to`)",
    "knowledge/index.py:index_in_session": "writes the index of one document, reads nothing for a person",
    "knowledge/index.py:fill_language": "writes the index of one document, reads nothing for a person",
}
#: Functions that act for a person and open a session of their own, which nothing armed.
OWN_SESSION = {
    "a2a/door.py:_reread": "identifies the caller again, which arms it",
    "routers/activity.py:stream_org_activity": "each entry is read under the reader's role on its project",
    "routers/agent_realtime.py:agent_realtime": "`current_principal` arms it",
    "routers/agent_realtime.py:_resume": "`current_principal` arms it",
    "routers/runs.py:run_events": "one run, whose project was checked before the stream",
    "services/activity_turns.py:turn_entries": "arms it",
    "services/apps/installations.py:provision": "the project an app manager just made; returns nothing",
    "services/apps/rollouts.py:_move": "the pass over an app's customers, the organisation's: `unfiltered`",
    "services/audit_download.py:stream": "the audit journal, whole for whoever may audit",
    "services/plugin_tracker.py:_auditor": "writes the audit journal",
    "services/suite_checks.py:settle": "plays an agent's suites, for the platform",
    "services/suite_checks.py:_apply": "applies their verdict to one agent",
    "services/turn_follow.py:start_turn": "a turn of the person's own discussion, whose tools arm theirs",
}


def _tables() -> set[str]:
    return {mapper.class_.__tablename__ for mapper in Base.registry.mappers}


def test_every_table_is_followed_to_its_project_or_says_why_it_is_not() -> None:
    whole = [name for names in WHOLE.values() for name in names.split()]
    assert len(whole) == len(set(whole))
    followed = {*BY_SLUG, *confidential.tied()}
    judged = {*whole, *confidential.NOT_FOLLOWED}
    assert followed & judged == set()
    assert sorted(_tables() - followed - judged) == [], "tie it to a project by a foreign key, or say why not"
    assert sorted(judged - _tables()) == [], "gone: take it off the list"


def _written_as_text() -> Iterator[tuple[str, str]]:
    """`file:function` and the words of each `text(...)` that names a mapped table after FROM, JOIN, INTO or
    UPDATE. An f-string is read by its constant parts."""
    names = "|".join(sorted(_tables(), key=len, reverse=True))
    reads = re.compile(rf"\b(?:FROM|JOIN|INTO|UPDATE)\s+(?:{names})\b", re.IGNORECASE)
    for file in sorted(SOURCE.rglob("*.py")):
        if "migrations" in file.parts:
            continue
        for function in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            said = " ".join(
                part.value
                for part in ast.walk(function)
                if isinstance(part, ast.Constant)
                and isinstance(part.value, str)
                and part.value != ast.get_docstring(function, clean=False)
            )
            calls = any(
                isinstance(call, ast.Call)
                and (getattr(call.func, "id", None) or getattr(call.func, "attr", None))
                in ("text", "exec_driver_sql")
                for call in ast.walk(function)
            )
            if calls and reads.search(said):
                yield f"{file.relative_to(SOURCE)}:{function.name}", said


def test_no_query_written_as_text_escapes_the_filter() -> None:
    found = {where for where, _ in _written_as_text()}
    assert sorted(found - set(TEXT_SQL)) == [], "write it with the ORM, or say why it needs no filter"
    assert sorted(set(TEXT_SQL) - found) == [], "gone: take it off the list"


def _calls(node: ast.AST, name: str) -> bool:
    called = [call.func for call in ast.walk(node) if isinstance(call, ast.Call)]
    return any(name in (getattr(f, "id", None), getattr(f, "attr", None)) for f in called)


def test_whoever_opens_a_session_of_their_own_for_a_person_is_judged() -> None:
    """The filter is armed on the request's session: another one, opened to answer the same person, is not."""
    people = {"principal", "reader", "caller"}
    found = set()
    for file in sorted(SOURCE.rglob("*.py")):
        # The outermost functions: a generator inside a route is the route's.
        tree = ast.parse(file.read_text(encoding="utf-8"))
        owners = [tree, *[node for node in tree.body if isinstance(node, ast.ClassDef)]]
        for function in [node for owner in owners for node in owner.body]:
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            named = {n.id for n in ast.walk(function) if isinstance(n, ast.Name)}
            named |= {a.arg for a in ast.walk(function) if isinstance(a, ast.arg)}
            if named & people and _calls(function, "session_scope"):
                where = f"{file.relative_to(SOURCE)}:{function.name}"
                found.add(where)
                if OWN_SESSION.get(where) == "arms it":
                    assert _calls(function, "arm"), where
    assert sorted(found - set(OWN_SESSION)) == [], "arm it (`confidential.arm`), or say why not"
    assert sorted(set(OWN_SESSION) - found) == [], "gone: take it off the list"
