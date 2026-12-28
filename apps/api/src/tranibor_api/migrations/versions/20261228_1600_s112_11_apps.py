# SPDX-License-Identifier: Apache-2.0
"""The tables of apps, and a wall by project (S112-11, ADR 0392, 0393)

Thirteen new tables, all under forced RLS on the organisation (`app_grants` and `app_devices` also read by their
owner); columns on `user_sessions`, `push_subscriptions`, `agent_sessions` and `human_requests`, for this story
and the ones after it; and on PostgreSQL one RESTRICTIVE policy `<table>_project_wall` per walled table, which
holds only while `app.current_project` is set. `model_profiles` and `webhook_deliveries` had no RLS: it is
enabled and forced on them, with a policy that lets everything through, so that their wall can hold.

The verdicts are `tranibor_api/db/project_wall.py`. They are copied here, as a migration must not move with the
application; `test_rls_postgres.py` compares the two.

No existing row is read or rewritten: the added columns are nullable, their foreign keys are validated against
columns that are all NULL. The statements on the existing tables take locks that stop their writes, and most
reads, for the time of a catalogue change; `lock_timeout` bounds how long one is waited for, and every policy is
created in the same transaction. The downgrade drops the policies, the columns and the tables, with their rows.

Revision ID: e7a14c9b2d35
Revises: b5e2c8a4f190
Create Date: 2026-12-28 16:00:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e7a14c9b2d35"
down_revision: str | None = "b5e2c8a4f190"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
NEW_TABLES = (
    "app_rollouts",
    "app_installations",
    "app_exports",
    "app_grants",
    "app_invitations",
    "app_requests",
    "app_rollout_steps",
    "app_sign_in_codes",
    "app_uploads",
    "mail_cursors",
    "app_devices",
    "work_item_messages",
    "app_phone_messages",
)
#: Also read by their owner, with no organisation: a person's own grants and phones.
OWNED = ("app_grants", "app_devices")
#: Had no row-level security: a permissive policy keeps them as they were.
NEWLY_FORCED = ("model_profiles", "webhook_deliveries")

UNSET = "coalesce(current_setting('app.current_project', true), '') = ''"
PROJECT = "current_setting('app.current_project', true)"
ME = "current_setting('app.current_user', true)"

#: The project is the row's own `project_id`; then the foreign keys checked on a write.
OWN: dict[str, tuple[tuple[str, str], ...]] = {
    "actions": (('work_item_id', 'work_items'),),
    "agent_evaluations": (('agent_id', 'agents'),),
    "agent_sessions": (('app_installation_id', 'app_installations'),),
    "app_installations": (),
    "app_phone_messages": (('installation_id', 'app_installations'), ('action_id', 'actions'), ('device_id', 'app_devices')),
    "assistant_launch_bindings": (),
    "change_requests": (('work_item_id', 'work_items'),),
    "code_sessions": (('work_item_id', 'work_items'),),
    "connectors": (),
    "decision_records": (('work_item_id', 'work_items'), ('run_id', 'runs')),
    "erased_projects": (),
    "event_proposals": (),
    "findings": (('origin_work_item_id', 'work_items'), ('origin_run_id', 'runs'), ('created_work_item_id', 'work_items')),
    "human_requests": (('work_item_id', 'work_items'),),
    "machine_accounts": (),
    "mail_cursors": (('connector_id', 'org_connectors'),),
    "memory_ingestions": (),
    "model_catalogue_grants": (('request_id', 'model_requests'),),
    "model_requests": (),
    "network_decisions": (('run_id', 'runs'),),
    "org_connector_projects": (('connector_id', 'org_connectors'),),
    "policies": (),
    "project_agents": (('agent_id', 'agents'),),
    "project_operation_policies": (('operation_id', 'connector_operations'),),
    "received_events": (('work_item_id', 'work_items'),),
    "releases": (),
    "run_capability_grants": (('run_id', 'runs'),),
    "runs": (('work_item_id', 'work_items'),),
    "trigger_tokens": (),
    "work_item_dependencies": (('work_item_id', 'work_items'), ('blocked_by_id', 'work_items')),
    "work_item_messages": (('work_item_id', 'work_items'),),
    "work_item_responsibility": (('work_item_id', 'work_items'),),
    "work_items": (('workflow_def_id', 'workflow_defs'), ('policy_id', 'policies')),
    "workflow_defs": (),
    "write_batches": (('work_item_id', 'work_items'),),
    "agent_promotion_requests": (('agent_id', 'agents'),),
    "api_tokens": (),
    "events": (('work_item_id', 'work_items'),),
    "gateway_keys": (),
    "memberships": (),
    "memory_facts": (('memory_store_id', 'memory_stores'),),
    "outpost_calls": (('connector_id', 'org_connectors'),),
    "outpost_runs": (),
    "place_notices": (),
    "skill_share_requests": (('skill_id', 'scoped_skills'),),
}

#: The organisation's (NULL, read only) or one project's: the column, then the keys checked.
SHARED: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "agents": ('project_id', ()),
    "memory_stores": ('project_id', ()),
    "model_profiles": ('project_id', ()),
    "org_connectors": ('exclusive_project_id', ()),
    "scoped_skills": ('project_id', ()),
}

#: Read when a parent is: the parents, then the other keys checked.
THROUGH: dict[str, tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]] = {
    "a2a_push_configs": ((('work_item_id', 'work_items'),), ()),
    "action_effects": ((('action_id', 'actions'),), ()),
    "agent_session_events": ((('session_id', 'agent_sessions'),), ()),
    "app_devices": ((('installation_id', 'app_installations'),), ()),
    "app_exports": ((('installation_id', 'app_installations'),), ()),
    "app_grants": ((('installation_id', 'app_installations'),), ()),
    "app_invitations": ((('installation_id', 'app_installations'),), ()),
    "app_requests": ((('installation_id', 'app_installations'),), ()),
    "app_rollout_steps": ((('installation_id', 'app_installations'),), ()),
    "app_sign_in_codes": ((('installation_id', 'app_installations'),), ()),
    "app_uploads": ((('installation_id', 'app_installations'),), ()),
    "artifact_page_openings": ((('head_id', 'artifact_heads'),), (('revision_id', 'artifacts'),)),
    "artifact_reads": ((('head_id', 'artifact_heads'),), ()),
    "artifact_records": ((('head_id', 'artifact_heads'),), ()),
    "artifact_schedules": ((('artifact_id', 'artifact_heads'),), ()),
    "artifacts": ((('work_item_id', 'work_items'), ('head_id', 'artifact_heads')), ()),
    "conversation_actions": ((('conversation_id', 'agent_sessions'),), ()),
    "conversation_feedback": ((('session_id', 'agent_sessions'),), ()),
    "conversation_interfaces": ((('conversation_id', 'agent_sessions'),), ()),
    "conversation_sources": ((('conversation_id', 'agent_sessions'),), (('document_id', 'knowledge_documents'),)),
    "deployments": ((('release_id', 'releases'),), ()),
    "hand_off_receipts": ((('work_item_id', 'work_items'),), ()),
    "output_publications": ((('work_item_id', 'work_items'),), ()),
    "push_deliveries": ((('subscription_id', 'push_subscriptions'),), ()),
    "push_subscriptions": ((('installation_id', 'app_installations'),), ()),
    "run_events": ((('run_id', 'runs'),), ()),
    "tool_offers": ((('artifact_id', 'artifact_heads'),), ()),
    "write_batch_lines": ((('batch_id', 'write_batches'),), ()),
    "assistant_knowledge_bindings": ((('knowledge_base_id', 'knowledge_bases'),), ()),
    "knowledge_chunks": ((('knowledge_base_id', 'knowledge_bases'),), (('document_id', 'knowledge_documents'),)),
    "knowledge_conflicts": ((('knowledge_base_id', 'knowledge_bases'),), (('document_a_id', 'knowledge_documents'), ('document_b_id', 'knowledge_documents'))),
    "knowledge_distillation_parts": ((('knowledge_base_id', 'knowledge_bases'),), ()),
    "knowledge_documents": ((('knowledge_base_id', 'knowledge_bases'),), (('source_id', 'knowledge_sources'),)),
    "knowledge_grants": ((('knowledge_base_id', 'knowledge_bases'),), ()),
    "knowledge_ocr_pages": ((('knowledge_base_id', 'knowledge_bases'),), ()),
    "knowledge_seed_tombstones": ((('knowledge_base_id', 'knowledge_bases'),), ()),
    "knowledge_sources": ((('knowledge_base_id', 'knowledge_bases'),), ()),
    "knowledge_update_proposals": ((('knowledge_base_id', 'knowledge_bases'),), ()),
    "user_avatars": ((('user_id', 'users'),), ()),
}

#: A part of a definition: column, parent, the parent's project column, the other keys checked.
DEFINITION: dict[str, tuple[str, str, str, tuple[tuple[str, str], ...]]] = {
    "agent_credentials": ('agent_id', 'agents', 'project_id', ()),
    "agent_notifications": ('agent_id', 'agents', 'project_id', (('related_agent_id', 'agents'),)),
    "agent_releases": ('agent_id', 'agents', 'project_id', ()),
    "agent_stars": ('agent_id', 'agents', 'project_id', ()),
    "agent_suite_checks": ('agent_id', 'agents', 'project_id', ()),
    "agent_versions": ('agent_id', 'agents', 'project_id', ()),
    "agent_watches": ('agent_id', 'agents', 'project_id', ()),
    "automation_grants": ('connector_id', 'org_connectors', 'exclusive_project_id', ()),
    "connector_operations": ('connector_id', 'org_connectors', 'exclusive_project_id', ()),
    "scoped_skill_versions": ('skill_id', 'scoped_skills', 'project_id', ()),
}

#: A person's own: the column, then the keys checked.
PERSON: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "artifact_grants": ('owner_user_id', ()),
    "assistant_reads": ('user_id', ()),
    "chat_events": ('user_id', ()),
    "connected_accounts": ('user_id', ()),
    "delegations": ('user_id', (('artifact_id', 'artifact_heads'),)),
    "event_rules": ('user_id', ()),
    "lent_accounts": ('user_id', ()),
    "linked_accounts": ('user_id', ()),
    "notice_channels": ('user_id', ()),
    "passkeys": ('user_id', ()),
    "task_events": ('user_id', ()),
    "task_subscriptions": ('user_id', ()),
    "usage_activity": ('user_id', ()),
}

#: Nothing is read or written.
CLOSED = ("app_rollouts", "github_installations", "mcp_server_requests", "org_workflows", "outpost_enrolments", "remote_credentials", "device_authorizations", "passkey_challenges",)

#: Written, never read.
APPENDED = ("audit_log", "object_deletions",)

#: The others, as written: what is read, what a write must meet, what an update or a delete must.
LITERAL: dict[str, tuple[str, str, str | None]] = {
    "cost_ledger": (
        (
            "cost_ledger.project_id = current_setting('app.current_project', true) AND "
            "(cost_ledger.subject_project_id IS NULL OR cost_ledger.subject_project_id = "
            "current_setting('app.current_project', true))"
        ),
        (
            "(cost_ledger.project_id = current_setting('app.current_project', true) AND "
            "(cost_ledger.subject_project_id IS NULL OR cost_ledger.subject_project_id = "
            "current_setting('app.current_project', true))) AND (cost_ledger.work_item_id IS NULL OR "
            "EXISTS (SELECT 1 FROM work_items p WHERE p.id = cost_ledger.work_item_id)) AND "
            "(cost_ledger.run_id IS NULL OR EXISTS (SELECT 1 FROM runs p WHERE p.id = "
            "cost_ledger.run_id)) AND (cost_ledger.session_id IS NULL OR EXISTS (SELECT 1 FROM "
            "agent_sessions p WHERE p.id = cost_ledger.session_id)) AND (cost_ledger.code_session_id IS"
            " NULL OR EXISTS (SELECT 1 FROM code_sessions p WHERE p.id = cost_ledger.code_session_id))"
        ),
        None,
    ),
    "artifact_heads": (
        (
            "EXISTS (SELECT 1 FROM work_items p WHERE p.id = artifact_heads.source_work_item_id) OR "
            "EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = artifact_heads.origin)"
        ),
        (
            "((EXISTS (SELECT 1 FROM work_items p WHERE p.id = artifact_heads.source_work_item_id) OR "
            "EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = artifact_heads.origin)) AND "
            "(artifact_heads.origin NOT LIKE '________-____-____-____-____________' OR EXISTS (SELECT 1"
            " FROM agent_sessions p WHERE p.id = artifact_heads.origin))) AND "
            "(artifact_heads.source_work_item_id IS NULL OR EXISTS (SELECT 1 FROM work_items p WHERE "
            "p.id = artifact_heads.source_work_item_id))"
        ),
        None,
    ),
    "outpost_instances": (
        "EXISTS (SELECT 1 FROM outposts p WHERE p.id = outpost_instances.outpost_id)",
        "false",
        "false",
    ),
    "memory_profiles": (
        (
            "EXISTS (SELECT 1 FROM memory_stores p WHERE p.id = memory_profiles.memory_store_id AND "
            "p.project_id = current_setting('app.current_project', true))"
        ),
        (
            "(EXISTS (SELECT 1 FROM memory_stores p WHERE p.id = memory_profiles.memory_store_id AND "
            "p.project_id = current_setting('app.current_project', true)))"
        ),
        None,
    ),
    "outposts": (
        "EXISTS (SELECT 1 FROM org_connectors c WHERE c.outpost_id = outposts.id)",
        "false",
        "false",
    ),
    "projects": (
        "projects.id = current_setting('app.current_project', true)",
        "(projects.id = current_setting('app.current_project', true))",
        None,
    ),
    "knowledge_bases": (
        (
            "EXISTS (SELECT 1 FROM projects p WHERE p.id = current_setting('app.current_project', true)"
            " AND p.org_id = knowledge_bases.org_id AND p.slug = knowledge_bases.owner_project)"
        ),
        (
            "(EXISTS (SELECT 1 FROM projects p WHERE p.id = current_setting('app.current_project', "
            "true) AND p.org_id = knowledge_bases.org_id AND p.slug = knowledge_bases.owner_project))"
        ),
        None,
    ),
    "budget_alerts": (
        (
            "budget_alerts.scope = 'project' AND EXISTS (SELECT 1 FROM projects p WHERE p.id = "
            "current_setting('app.current_project', true) AND p.org_id = budget_alerts.org_id AND "
            "p.slug = budget_alerts.subject)"
        ),
        (
            "(budget_alerts.scope = 'project' AND EXISTS (SELECT 1 FROM projects p WHERE p.id = "
            "current_setting('app.current_project', true) AND p.org_id = budget_alerts.org_id AND "
            "p.slug = budget_alerts.subject))"
        ),
        None,
    ),
    "org_secrets": (
        (
            "CASE split_part(org_secrets.name, '/', 1) WHEN 'project' THEN EXISTS (SELECT 1 FROM "
            "projects p WHERE p.id = current_setting('app.current_project', true) AND p.org_id = "
            "org_secrets.org_id AND p.slug = split_part(org_secrets.name, '/', 2)) WHEN 'connector' "
            "THEN EXISTS (SELECT 1 FROM org_connectors c WHERE c.org_id = org_secrets.org_id AND c.name"
            " = split_part(org_secrets.name, '/', 2)) WHEN 'user' THEN split_part(org_secrets.name, "
            "'/', 2) = current_setting('app.current_user', true) WHEN 'agent-session' THEN EXISTS "
            "(SELECT 1 FROM agent_sessions p WHERE p.id = split_part(org_secrets.name, '/', 2)) WHEN "
            "'run' THEN EXISTS (SELECT 1 FROM runs p WHERE p.id = split_part(org_secrets.name, '/', 2))"
            " WHEN 'notices' THEN split_part(org_secrets.name, '/', 2) = "
            "current_setting('app.current_project', true) WHEN 'a2a' THEN EXISTS (SELECT 1 FROM "
            "a2a_push_configs p WHERE p.id = split_part(org_secrets.name, '/', 3)) WHEN 'outpost' THEN "
            "EXISTS (SELECT 1 FROM outpost_calls p WHERE p.id = split_part(org_secrets.name, '/', 4)) "
            "WHEN 'remote' THEN false ELSE true END"
        ),
        (
            "CASE split_part(org_secrets.name, '/', 1) WHEN 'project' THEN EXISTS (SELECT 1 FROM "
            "projects p WHERE p.id = current_setting('app.current_project', true) AND p.org_id = "
            "org_secrets.org_id AND p.slug = split_part(org_secrets.name, '/', 2)) WHEN 'connector' "
            "THEN EXISTS (SELECT 1 FROM org_connectors c WHERE c.org_id = org_secrets.org_id AND c.name"
            " = split_part(org_secrets.name, '/', 2) AND c.exclusive_project_id = "
            "current_setting('app.current_project', true)) WHEN 'user' THEN "
            "split_part(org_secrets.name, '/', 2) = current_setting('app.current_user', true) WHEN "
            "'agent-session' THEN EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = "
            "split_part(org_secrets.name, '/', 2)) WHEN 'run' THEN EXISTS (SELECT 1 FROM runs p WHERE "
            "p.id = split_part(org_secrets.name, '/', 2)) WHEN 'notices' THEN "
            "split_part(org_secrets.name, '/', 2) = current_setting('app.current_project', true) WHEN "
            "'a2a' THEN EXISTS (SELECT 1 FROM a2a_push_configs p WHERE p.id = "
            "split_part(org_secrets.name, '/', 3)) WHEN 'outpost' THEN EXISTS (SELECT 1 FROM "
            "outpost_calls p WHERE p.id = split_part(org_secrets.name, '/', 4)) ELSE false END"
        ),
        (
            "CASE split_part(org_secrets.name, '/', 1) WHEN 'project' THEN EXISTS (SELECT 1 FROM "
            "projects p WHERE p.id = current_setting('app.current_project', true) AND p.org_id = "
            "org_secrets.org_id AND p.slug = split_part(org_secrets.name, '/', 2)) WHEN 'connector' "
            "THEN EXISTS (SELECT 1 FROM org_connectors c WHERE c.org_id = org_secrets.org_id AND c.name"
            " = split_part(org_secrets.name, '/', 2) AND c.exclusive_project_id = "
            "current_setting('app.current_project', true)) WHEN 'user' THEN "
            "split_part(org_secrets.name, '/', 2) = current_setting('app.current_user', true) WHEN "
            "'agent-session' THEN EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = "
            "split_part(org_secrets.name, '/', 2)) WHEN 'run' THEN EXISTS (SELECT 1 FROM runs p WHERE "
            "p.id = split_part(org_secrets.name, '/', 2)) WHEN 'notices' THEN "
            "split_part(org_secrets.name, '/', 2) = current_setting('app.current_project', true) WHEN "
            "'a2a' THEN EXISTS (SELECT 1 FROM a2a_push_configs p WHERE p.id = "
            "split_part(org_secrets.name, '/', 3)) WHEN 'outpost' THEN EXISTS (SELECT 1 FROM "
            "outpost_calls p WHERE p.id = split_part(org_secrets.name, '/', 4)) ELSE false END"
        ),
    ),
    "org_egress_rules": (
        (
            "org_egress_rules.status = 'allowed' AND (org_egress_rules.origin NOT LIKE "
            "'org-connector:%' OR EXISTS (SELECT 1 FROM org_connectors c WHERE c.org_id = "
            "org_egress_rules.org_id AND 'org-connector:' || c.name = org_egress_rules.origin))"
        ),
        "false",
        "false",
    ),
    "webhook_deliveries": (
        (
            "split_part(webhook_deliveries.delivery_id, ':', 1) = "
            "current_setting('app.current_project', true)"
        ),
        (
            "(split_part(webhook_deliveries.delivery_id, ':', 1) = "
            "current_setting('app.current_project', true))"
        ),
        None,
    ),
    "personal_notices": (
        "personal_notices.user_id = current_setting('app.current_user', true)",
        "true",
        None,
    ),
    "users": (
        (
            "users.id = current_setting('app.current_user', true) OR EXISTS (SELECT 1 FROM memberships "
            "m WHERE m.user_id = users.id AND m.project_id = current_setting('app.current_project', "
            "true)) OR EXISTS (SELECT 1 FROM app_grants g WHERE g.user_id = users.id)"
        ),
        "users.id = current_setting('app.current_user', true)",
        "users.id = current_setting('app.current_user', true)",
    ),
    "user_sessions": (
        (
            "user_sessions.user_id = current_setting('app.current_user', true) AND "
            "(user_sessions.app_installation_id IS NULL OR EXISTS (SELECT 1 FROM app_installations p "
            "WHERE p.id = user_sessions.app_installation_id))"
        ),
        (
            "user_sessions.user_id = current_setting('app.current_user', true) AND "
            "(user_sessions.app_installation_id IS NULL OR EXISTS (SELECT 1 FROM app_installations p "
            "WHERE p.id = user_sessions.app_installation_id))"
        ),
        None,
    ),
}

def _exists(table: str, column: str, parent: str, condition: str = "") -> str:
    return f"EXISTS (SELECT 1 FROM {parent} p WHERE p.id = {table}.{column}{condition})"


def _checked(table: str, predicate: str, references: tuple[tuple[str, str], ...]) -> str:
    seen = [f"({table}.{c} IS NULL OR {_exists(table, c, parent)})" for c, parent in references]
    return " AND ".join([f"({predicate})", *seen])


def _walls() -> dict[str, tuple[str, str, str | None]]:
    """Table → what is read, what a write must meet, and what an update or a delete must when narrower."""
    walls: dict[str, tuple[str, str, str | None]] = {}
    for table, references in OWN.items():
        mine = f"{table}.project_id = {PROJECT}"
        walls[table] = (mine, _checked(table, mine, references), None)
    for table, (column, references) in SHARED.items():
        mine = f"{table}.{column} = {PROJECT}"
        walls[table] = (f"{table}.{column} IS NULL OR {mine}", _checked(table, mine, references), mine)
    for table, (parents, also) in THROUGH.items():
        read = " OR ".join(_exists(table, column, parent) for column, parent in parents)
        keys = parents if len(parents) > 1 else ()
        walls[table] = (read, _checked(table, read, (*keys, *also)), None)
    for table, (column, parent, project, also) in DEFINITION.items():
        mine = _exists(table, column, parent, f" AND p.{project} = {PROJECT}")
        walls[table] = (_exists(table, column, parent), _checked(table, mine, also), mine)
    for table, (column, references) in PERSON.items():
        mine = f"{table}.{column} = {ME}"
        walls[table] = (mine, _checked(table, mine, references), None)
    walls.update({table: ("false", "false", None) for table in CLOSED})
    walls.update({table: ("false", "true", None) for table in APPENDED})
    walls.update(LITERAL)
    return walls


def _wall(table: str, read: str, check: str, change: str | None) -> None:
    def holds(predicate: str) -> str:
        return f"({UNSET} OR ({predicate}))"

    create = f"CREATE POLICY {table}_project_wall"
    op.execute(f"{create} ON {table} AS RESTRICTIVE USING {holds(read)} WITH CHECK {holds(check)}")
    if change is not None:
        op.execute(
            f"{create}_update ON {table} AS RESTRICTIVE FOR UPDATE "
            f"USING {holds(change)} WITH CHECK {holds(check)}"
        )
        op.execute(f"{create}_delete ON {table} AS RESTRICTIVE FOR DELETE USING {holds(change)}")


def _by_organisation(table: str) -> None:
    scope = "'*' = ANY(choregos_current_orgs()) OR choregos_org_slug(org_id) = ANY(choregos_current_orgs())"
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    if table in OWNED:
        own = f"{scope} OR user_id = choregos_utilisateur_courant()"
        op.execute(f"CREATE POLICY {table}_org_isolation ON {table} USING ({own}) WITH CHECK ({scope})")
        # `USING` also says which rows an UPDATE or a DELETE reaches: the owner reads, the scope writes.
        for command in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE POLICY {table}_org_{command.lower()} ON {table} AS RESTRICTIVE FOR {command} "
                f"USING ({scope})"
            )
    else:
        op.execute(f"CREATE POLICY {table}_org_isolation ON {table} USING ({scope})")


def upgrade() -> None:
    on_postgresql = op.get_bind().dialect.name == "postgresql"
    waits = op.get_bind().scalar(sa.text("SHOW lock_timeout")) if on_postgresql else ""
    if on_postgresql:
        op.execute("SET LOCAL lock_timeout = '10s'")
    op.create_table(
        "app_rollouts",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("app", sa.String(length=129), nullable=False),
        sa.Column("to_version", sa.String(length=128), nullable=False),
        sa.Column("to_digest", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="planned", nullable=False),
        sa.Column("first", JSON, nullable=False),
        sa.Column("started_by", sa.String(length=36), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('planned', 'running', 'waiting', 'stopped', 'done')",
            name=op.f("ck_app_rollouts_status"),
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_rollouts_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["started_by"], ["users.id"], name=op.f("fk_app_rollouts_started_by_users"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_rollouts")),
    )
    op.create_index(op.f("ix_app_rollouts_org_id"), "app_rollouts", ["org_id"], unique=False)
    op.create_index(op.f("ix_app_rollouts_started_by"), "app_rollouts", ["started_by"], unique=False)
    op.create_index(
        "uq_app_rollouts_live",
        "app_rollouts",
        ["org_id", "app"],
        unique=True,
        postgresql_where=sa.text("status IN ('planned', 'running', 'waiting')"),
        sqlite_where=sa.text("status IN ('planned', 'running', 'waiting')"),
    )
    op.create_table(
        "app_installations",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=63), nullable=False),
        sa.Column("plugin", sa.String(length=64), nullable=False),
        sa.Column("app_name", sa.String(length=64), nullable=False),
        sa.Column("plugin_version", sa.String(length=128), nullable=False),
        sa.Column("plugin_digest", sa.String(length=80), nullable=False),
        sa.Column("pins", JSON, nullable=False),
        sa.Column("customer", sa.String(length=120), nullable=False),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("settings", JSON, nullable=False),
        sa.Column("look", JSON, nullable=True),
        sa.Column("language", sa.String(length=8), server_default="en", nullable=False),
        sa.Column("time_zone", sa.String(length=64), server_default="UTC", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="incomplete", nullable=False),
        sa.Column("missing", JSON, nullable=False),
        sa.Column("suspended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("phone_messages_monthly", sa.Integer(), nullable=True),
        sa.Column("events_day", sa.Date(), nullable=True),
        sa.Column("events_today", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("request_key", sa.String(length=80), nullable=True),
        sa.Column("request_digest", sa.String(length=80), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('incomplete', 'ready')", name=op.f("ck_app_installations_status")),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_app_installations_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_installations_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_app_installations_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_installations")),
        sa.UniqueConstraint("org_id", "request_key", name="uq_app_installations_request"),
        sa.UniqueConstraint("org_id", "slug", name="uq_app_installations_org_id"),
        sa.UniqueConstraint("project_id", name="uq_app_installations_project_id"),
    )
    op.create_index(
        op.f("ix_app_installations_created_by"), "app_installations", ["created_by"], unique=False
    )
    op.create_index(op.f("ix_app_installations_org_id"), "app_installations", ["org_id"], unique=False)
    op.create_table(
        "app_exports",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="preparing", nullable=False),
        sa.Column("asked_by", sa.String(length=36), nullable=True),
        sa.Column("asked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("bytes", sa.BigInteger(), nullable=True),
        sa.Column("storage_key", sa.String(length=500), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('preparing', 'ready', 'failed', 'expired')", name=op.f("ck_app_exports_status")
        ),
        sa.ForeignKeyConstraint(
            ["asked_by"], ["users.id"], name=op.f("fk_app_exports_asked_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_exports_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_exports_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_exports")),
    )
    op.create_index(op.f("ix_app_exports_asked_by"), "app_exports", ["asked_by"], unique=False)
    op.create_index(op.f("ix_app_exports_installation_id"), "app_exports", ["installation_id"], unique=False)
    op.create_index(op.f("ix_app_exports_org_id"), "app_exports", ["org_id"], unique=False)
    op.create_table(
        "app_grants",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=64), nullable=False),
        sa.Column("granted_by", sa.String(length=36), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["granted_by"], ["users.id"], name=op.f("fk_app_grants_granted_by_users"), ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_grants_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_grants_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_app_grants_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_grants")),
    )
    op.create_index(op.f("ix_app_grants_granted_by"), "app_grants", ["granted_by"], unique=False)
    op.create_index(op.f("ix_app_grants_installation_id"), "app_grants", ["installation_id"], unique=False)
    op.create_index(op.f("ix_app_grants_org_id"), "app_grants", ["org_id"], unique=False)
    op.create_index(op.f("ix_app_grants_user_id"), "app_grants", ["user_id"], unique=False)
    op.create_index(
        "uq_app_grants_live",
        "app_grants",
        ["installation_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
        sqlite_where=sa.text("ended_at IS NULL"),
    )
    op.create_table(
        "app_invitations",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("display_name", sa.String(length=120), nullable=True),
        sa.Column("role", sa.String(length=64), nullable=False),
        sa.Column("token_sha256", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("accepted_by", sa.String(length=36), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invited_by", sa.String(length=36), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["accepted_by"],
            ["users.id"],
            name=op.f("fk_app_invitations_accepted_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_invitations_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by"],
            ["users.id"],
            name=op.f("fk_app_invitations_invited_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_invitations_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_invitations")),
        sa.UniqueConstraint("token_sha256", name="uq_app_invitations_token_sha256"),
    )
    op.create_index(op.f("ix_app_invitations_accepted_by"), "app_invitations", ["accepted_by"], unique=False)
    op.create_index(
        op.f("ix_app_invitations_installation_id"), "app_invitations", ["installation_id"], unique=False
    )
    op.create_index(op.f("ix_app_invitations_invited_by"), "app_invitations", ["invited_by"], unique=False)
    op.create_index(op.f("ix_app_invitations_org_id"), "app_invitations", ["org_id"], unique=False)
    op.create_table(
        "app_requests",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("digest", sa.String(length=80), nullable=False),
        sa.Column("answer", JSON, nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_requests_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_requests_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_app_requests_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_requests")),
        sa.UniqueConstraint("installation_id", "user_id", "key", name="uq_app_requests_installation_id"),
    )
    op.create_index(
        op.f("ix_app_requests_installation_id"), "app_requests", ["installation_id"], unique=False
    )
    op.create_index(op.f("ix_app_requests_org_id"), "app_requests", ["org_id"], unique=False)
    op.create_index(op.f("ix_app_requests_user_id"), "app_requests", ["user_id"], unique=False)
    op.create_table(
        "app_rollout_steps",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("rollout_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("first", sa.Boolean(), nullable=False),
        sa.Column("from_version", sa.String(length=128), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="planned", nullable=False),
        sa.Column("changes", JSON, nullable=False),
        sa.Column("blocked_by", JSON, nullable=False),
        sa.Column("missing", JSON, nullable=False),
        sa.Column("code", sa.String(length=32), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('planned', 'running', 'done', 'unchanged', 'failed', 'skipped')",
            name=op.f("ck_app_rollout_steps_status"),
        ),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_rollout_steps_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_rollout_steps_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["rollout_id"],
            ["app_rollouts.id"],
            name=op.f("fk_app_rollout_steps_rollout_id_app_rollouts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_rollout_steps")),
        sa.UniqueConstraint("rollout_id", "installation_id", name="uq_app_rollout_steps_rollout_id"),
    )
    op.create_index(
        op.f("ix_app_rollout_steps_installation_id"), "app_rollout_steps", ["installation_id"], unique=False
    )
    op.create_index(op.f("ix_app_rollout_steps_org_id"), "app_rollout_steps", ["org_id"], unique=False)
    op.create_index(
        op.f("ix_app_rollout_steps_rollout_id"), "app_rollout_steps", ["rollout_id"], unique=False
    )
    op.create_table(
        "app_sign_in_codes",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("code_sha256", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tries", sa.Integer(), server_default="0", nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_sign_in_codes_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_sign_in_codes_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_app_sign_in_codes_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_sign_in_codes")),
    )
    op.create_index(
        op.f("ix_app_sign_in_codes_installation_id"), "app_sign_in_codes", ["installation_id"], unique=False
    )
    op.create_index(op.f("ix_app_sign_in_codes_org_id"), "app_sign_in_codes", ["org_id"], unique=False)
    op.create_index(op.f("ix_app_sign_in_codes_user_id"), "app_sign_in_codes", ["user_id"], unique=False)
    op.create_table(
        "app_uploads",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("type", sa.String(length=127), nullable=False),
        sa.Column("digest", sa.String(length=80), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_by", sa.String(length=120), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_uploads_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_uploads_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_app_uploads_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_uploads")),
    )
    op.create_index(op.f("ix_app_uploads_installation_id"), "app_uploads", ["installation_id"], unique=False)
    op.create_index(op.f("ix_app_uploads_org_id"), "app_uploads", ["org_id"], unique=False)
    op.create_index(op.f("ix_app_uploads_user_id"), "app_uploads", ["user_id"], unique=False)
    op.create_table(
        "mail_cursors",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("trigger", sa.String(length=128), nullable=False),
        sa.Column("connector_id", sa.String(length=36), nullable=False),
        sa.Column("uid_validity", sa.BigInteger(), nullable=True),
        sa.Column("last_uid", sa.BigInteger(), nullable=True),
        sa.Column("failing_since", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["connector_id"],
            ["org_connectors.id"],
            name=op.f("fk_mail_cursors_connector_id_org_connectors"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_mail_cursors_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_mail_cursors_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_mail_cursors")),
        sa.UniqueConstraint("project_id", "trigger", name="uq_mail_cursors_project_id"),
    )
    op.create_index(op.f("ix_mail_cursors_connector_id"), "mail_cursors", ["connector_id"], unique=False)
    op.create_index(op.f("ix_mail_cursors_org_id"), "mail_cursors", ["org_id"], unique=False)
    op.create_table(
        "app_devices",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("messages", sa.Boolean(), nullable=False),
        sa.Column("missed_calls", sa.Boolean(), nullable=False),
        sa.Column("sends", sa.Boolean(), nullable=False),
        sa.Column("app_version", sa.String(length=32), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("events_hour", sa.DateTime(timezone=True), nullable=True),
        sa.Column("events_this_hour", sa.Integer(), server_default="0", nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_devices_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_devices_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["user_sessions.id"],
            name=op.f("fk_app_devices_session_id_user_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_app_devices_user_id_users"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_devices")),
        sa.UniqueConstraint("session_id", name="uq_app_devices_session_id"),
    )
    op.create_index(op.f("ix_app_devices_installation_id"), "app_devices", ["installation_id"], unique=False)
    op.create_index(op.f("ix_app_devices_org_id"), "app_devices", ["org_id"], unique=False)
    op.create_index(op.f("ix_app_devices_user_id"), "app_devices", ["user_id"], unique=False)
    op.create_table(
        "work_item_messages",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("work_item_id", sa.String(length=36), nullable=False),
        sa.Column("via", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.String(length=255), nullable=False),
        sa.Column("sender", sa.String(length=320), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "via IN ('message', 'call', 'mail', 'event')", name=op.f("ck_work_item_messages_via")
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_work_item_messages_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_work_item_messages_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["work_items.id"],
            name=op.f("fk_work_item_messages_work_item_id_work_items"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_work_item_messages")),
        sa.UniqueConstraint("project_id", "source_id", name="uq_work_item_messages_project_id"),
    )
    op.create_index(
        "ix_work_item_messages_item_at", "work_item_messages", ["work_item_id", "at"], unique=False
    )
    op.create_index(op.f("ix_work_item_messages_org_id"), "work_item_messages", ["org_id"], unique=False)
    op.create_table(
        "app_phone_messages",
        sa.Column("org_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("installation_id", sa.String(length=36), nullable=False),
        sa.Column("action_id", sa.String(length=36), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("effect_key", sa.String(length=200), nullable=False),
        sa.Column("decided_by", sa.String(length=36), nullable=True),
        sa.Column("to", sa.String(length=32), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("device_id", sa.String(length=36), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reported_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("detail", sa.String(length=200), nullable=True),
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'claimed', 'sent', 'failed', 'in_doubt', 'expired')",
            name=op.f("ck_app_phone_messages_status"),
        ),
        sa.ForeignKeyConstraint(
            ["action_id"],
            ["actions.id"],
            name=op.f("fk_app_phone_messages_action_id_actions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"],
            ["users.id"],
            name=op.f("fk_app_phone_messages_decided_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["app_devices.id"],
            name=op.f("fk_app_phone_messages_device_id_app_devices"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["installation_id"],
            ["app_installations.id"],
            name=op.f("fk_app_phone_messages_installation_id_app_installations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["org_id"],
            ["organizations.id"],
            name=op.f("fk_app_phone_messages_org_id_organizations"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_app_phone_messages_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_phone_messages")),
        sa.UniqueConstraint("effect_key", name="uq_app_phone_messages_effect_key"),
    )
    op.create_index(
        op.f("ix_app_phone_messages_action_id"), "app_phone_messages", ["action_id"], unique=False
    )
    op.create_index(
        op.f("ix_app_phone_messages_decided_by"), "app_phone_messages", ["decided_by"], unique=False
    )
    op.create_index(
        op.f("ix_app_phone_messages_device_id"), "app_phone_messages", ["device_id"], unique=False
    )
    op.create_index(
        op.f("ix_app_phone_messages_installation_id"), "app_phone_messages", ["installation_id"], unique=False
    )
    op.create_index(op.f("ix_app_phone_messages_org_id"), "app_phone_messages", ["org_id"], unique=False)
    op.create_index(
        op.f("ix_app_phone_messages_project_id"), "app_phone_messages", ["project_id"], unique=False
    )
    op.create_index(
        "ix_app_phone_messages_queue", "app_phone_messages", ["installation_id", "status"], unique=False
    )
    with op.batch_alter_table("agent_sessions") as batch:
        batch.add_column(sa.Column("app_installation_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("app_digest", sa.String(length=80), nullable=True))
        batch.create_foreign_key(
            "fk_agent_sessions_app_installation_id_app_installations",
            "app_installations",
            ["app_installation_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_agent_sessions_app_installation_id", ["app_installation_id"])
    with op.batch_alter_table("human_requests") as batch:
        batch.add_column(sa.Column("spent_by", sa.String(length=36), nullable=True))
    with op.batch_alter_table("push_subscriptions") as batch:
        batch.add_column(sa.Column("installation_id", sa.String(length=36), nullable=True))
        batch.create_foreign_key(
            "fk_push_subscriptions_installation_id_app_installations",
            "app_installations",
            ["installation_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_push_subscriptions_installation_id", ["installation_id"])
    with op.batch_alter_table("user_sessions") as batch:
        batch.add_column(sa.Column("app_installation_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("client", sa.String(length=16), nullable=True))
        batch.create_foreign_key(
            "fk_user_sessions_app_installation_id_app_installations",
            "app_installations",
            ["app_installation_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch.create_index("ix_user_sessions_app_installation_id", ["app_installation_id"])
    if not on_postgresql:
        return
    for table in NEW_TABLES:
        _by_organisation(table)
    for table in NEWLY_FORCED:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {table}_all ON {table} USING (true) WITH CHECK (true)")
    for table, (read, check, change) in _walls().items():
        _wall(table, read, check, change)
    # The revisions after this one run in the same transaction: they keep the wait they had.
    op.execute(f"SET LOCAL lock_timeout = '{waits}'")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        for table, (_, _, change) in _walls().items():
            for suffix in ("",) if change is None else ("", "_update", "_delete"):
                op.execute(f"DROP POLICY IF EXISTS {table}_project_wall{suffix} ON {table}")
        for table in NEWLY_FORCED:
            op.execute(f"DROP POLICY IF EXISTS {table}_all ON {table}")
            op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    with op.batch_alter_table("user_sessions") as batch:
        batch.drop_index("ix_user_sessions_app_installation_id")
        batch.drop_constraint("fk_user_sessions_app_installation_id_app_installations", type_="foreignkey")
        batch.drop_column("client")
        batch.drop_column("app_installation_id")
    with op.batch_alter_table("push_subscriptions") as batch:
        batch.drop_index("ix_push_subscriptions_installation_id")
        batch.drop_constraint("fk_push_subscriptions_installation_id_app_installations", type_="foreignkey")
        batch.drop_column("installation_id")
    with op.batch_alter_table("human_requests") as batch:
        batch.drop_column("spent_by")
    with op.batch_alter_table("agent_sessions") as batch:
        batch.drop_index("ix_agent_sessions_app_installation_id")
        batch.drop_constraint("fk_agent_sessions_app_installation_id_app_installations", type_="foreignkey")
        batch.drop_column("app_digest")
        batch.drop_column("app_installation_id")
    op.drop_table("app_phone_messages")
    op.drop_table("work_item_messages")
    op.drop_table("app_devices")
    op.drop_table("mail_cursors")
    op.drop_table("app_uploads")
    op.drop_table("app_sign_in_codes")
    op.drop_table("app_rollout_steps")
    op.drop_table("app_requests")
    op.drop_table("app_invitations")
    op.drop_table("app_grants")
    op.drop_table("app_exports")
    op.drop_table("app_installations")
    op.drop_table("app_rollouts")
