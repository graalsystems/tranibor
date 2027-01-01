# SPDX-License-Identifier: Apache-2.0
"""The tables of apps, and a wall by project (S112-11, ADR 0392, 0393)

Thirteen new tables, all under forced RLS on the organisation (`app_grants` and `app_devices` also read by their
owner); columns on `user_sessions`, `push_subscriptions`, `agent_sessions` and `human_requests`, for this story
and the ones after it; and on PostgreSQL one RESTRICTIVE policy `<table>_project_wall` per walled table, which
holds only while `app.current_project` is set. `model_profiles` and `webhook_deliveries` had no RLS: it is
enabled and forced on them, with a policy that lets everything through, so that their wall can hold.

The verdicts are `tranibor_api/db/project_wall.py`. They are copied here, as a migration must not move with the
application; `test_rls_postgres.py` compares the two.

On PostgreSQL it runs in two parts, so that no lock that stops reads or writes is held for longer than a
change of the catalogue (the previous release serves meanwhile, and `user_sessions` is written at every
sign-in):

1. in one transaction: the new tables with their organisation's policies, the new columns (nullable) and
   their foreign keys `NOT VALID` (no row read). It locks the altered tables until it commits;
   `lock_timeout` bounds how long a lock is waited for;
2. outside a transaction, one statement at a time, each holding its lock for itself only: the wall's
   policies and triggers, table by table; then the indexes on the tables that were there, `CONCURRENTLY`;
   then `VALIDATE CONSTRAINT`, which lets the table be read and written while it reads it. A wall half
   built holds nobody back: no code states a project before this migration has ended.

A run stopped in the second part has committed the first: the next one finds `app_installations` and does the
second again. The downgrade drops the policies, the triggers, the columns and the tables, with their rows, in
one transaction.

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
NEWLY_FORCED = (
    "model_profiles",
    "webhook_deliveries",
    "agent_backends",
    "org_slug_aliases",
    "retention_passes",
    "templates",
)

UNSET = "coalesce(current_setting('app.current_project', true), '') = ''"
PROJECT = "current_setting('app.current_project', true)"
ME = "current_setting('app.current_user', true)"

#: The project is the row's own `project_id`; then the foreign keys checked on a write.
OWN: dict[str, tuple[tuple[str, str], ...]] = {
    "actions": (("work_item_id", "work_items"),),
    "agent_evaluations": (("agent_id", "agents"),),
    "agent_sessions": (("app_installation_id", "app_installations"),),
    "app_installations": (),
    "app_phone_messages": (
        ("installation_id", "app_installations"),
        ("action_id", "actions"),
        ("device_id", "app_devices"),
    ),
    "assistant_launch_bindings": (),
    "change_requests": (("work_item_id", "work_items"),),
    "code_sessions": (("work_item_id", "work_items"),),
    "connectors": (),
    "decision_records": (("work_item_id", "work_items"), ("run_id", "runs")),
    "erased_projects": (),
    "event_proposals": (),
    "findings": (
        ("origin_work_item_id", "work_items"),
        ("origin_run_id", "runs"),
        ("created_work_item_id", "work_items"),
    ),
    "human_requests": (("work_item_id", "work_items"),),
    "machine_accounts": (),
    "mail_cursors": (("connector_id", "org_connectors"),),
    "memory_ingestions": (),
    "model_catalogue_grants": (("request_id", "model_requests"),),
    "model_requests": (),
    "network_decisions": (("run_id", "runs"),),
    "org_connector_projects": (("connector_id", "org_connectors"),),
    "policies": (),
    "project_agents": (("agent_id", "agents"),),
    "project_operation_policies": (("operation_id", "connector_operations"),),
    "received_events": (("work_item_id", "work_items"),),
    "releases": (),
    "run_capability_grants": (("run_id", "runs"),),
    "runs": (("work_item_id", "work_items"),),
    "trigger_tokens": (),
    "work_item_dependencies": (("work_item_id", "work_items"), ("blocked_by_id", "work_items")),
    "work_item_messages": (("work_item_id", "work_items"),),
    "work_item_responsibility": (
        ("work_item_id", "work_items"),
        ("agreement_id", "standing_acceptances"),
    ),
    "work_items": (
        ("workflow_def_id", "workflow_defs"),
        ("policy_id", "policies"),
        ("responsible_agreement_id", "standing_acceptances"),
    ),
    "workflow_defs": (),
    "write_batches": (("work_item_id", "work_items"),),
    "agent_promotion_requests": (("agent_id", "agents"),),
    "api_tokens": (),
    "events": (("work_item_id", "work_items"),),
    "gateway_keys": (),
    "memberships": (),
    "memory_facts": (("memory_store_id", "memory_stores"),),
    "outpost_calls": (("connector_id", "org_connectors"),),
    "outpost_runs": (),
    "place_notices": (),
    "skill_share_requests": (("skill_id", "scoped_skills"),),
}

#: The organisation's (NULL, read only) or one project's: the column, then the keys checked.
SHARED: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "agents": ("project_id", ()),
    "model_profiles": ("project_id", ()),
    "org_connectors": ("exclusive_project_id", ()),
    "scoped_skills": ("project_id", ()),
}

#: Read when a parent is: the parents, then the other keys checked.
THROUGH: dict[str, tuple[tuple[tuple[str, str], ...], tuple[tuple[str, str], ...]]] = {
    "a2a_push_configs": ((("work_item_id", "work_items"),), ()),
    "action_effects": ((("action_id", "actions"),), ()),
    "agent_session_events": ((("session_id", "agent_sessions"),), ()),
    "app_devices": ((("installation_id", "app_installations"),), ()),
    "app_exports": ((("installation_id", "app_installations"),), ()),
    "app_grants": ((("installation_id", "app_installations"),), ()),
    "app_invitations": ((("installation_id", "app_installations"),), ()),
    "app_requests": ((("installation_id", "app_installations"),), ()),
    "app_rollout_steps": ((("installation_id", "app_installations"),), ()),
    "app_sign_in_codes": ((("installation_id", "app_installations"),), ()),
    "app_uploads": ((("installation_id", "app_installations"),), ()),
    "artifact_page_openings": ((("head_id", "artifact_heads"),), (("revision_id", "artifacts"),)),
    "artifact_reads": ((("head_id", "artifact_heads"),), ()),
    "artifact_records": ((("head_id", "artifact_heads"),), ()),
    "artifact_schedules": ((("artifact_id", "artifact_heads"),), ()),
    "artifacts": ((("work_item_id", "work_items"), ("head_id", "artifact_heads")), ()),
    "conversation_actions": ((("conversation_id", "agent_sessions"),), ()),
    "conversation_feedback": ((("session_id", "agent_sessions"),), ()),
    "conversation_interfaces": ((("conversation_id", "agent_sessions"),), ()),
    "conversation_sources": (
        (("conversation_id", "agent_sessions"),),
        (("document_id", "knowledge_documents"),),
    ),
    "deployments": ((("release_id", "releases"),), ()),
    "hand_off_receipts": ((("work_item_id", "work_items"),), ()),
    "output_publications": ((("work_item_id", "work_items"),), ()),
    "push_deliveries": ((("subscription_id", "push_subscriptions"),), ()),
    "push_subscriptions": ((("installation_id", "app_installations"),), ()),
    "run_events": ((("run_id", "runs"),), ()),
    "tool_offers": ((("artifact_id", "artifact_heads"),), ()),
    "write_batch_lines": ((("batch_id", "write_batches"),), ()),
    "assistant_knowledge_bindings": ((("knowledge_base_id", "knowledge_bases"),), ()),
    "knowledge_chunks": (
        (("knowledge_base_id", "knowledge_bases"),),
        (("document_id", "knowledge_documents"),),
    ),
    "knowledge_conflicts": (
        (("knowledge_base_id", "knowledge_bases"),),
        (("document_a_id", "knowledge_documents"), ("document_b_id", "knowledge_documents")),
    ),
    "knowledge_distillation_parts": ((("knowledge_base_id", "knowledge_bases"),), ()),
    "knowledge_documents": (
        (("knowledge_base_id", "knowledge_bases"),),
        (("source_id", "knowledge_sources"),),
    ),
    "knowledge_grants": ((("knowledge_base_id", "knowledge_bases"),), ()),
    "knowledge_ocr_pages": ((("knowledge_base_id", "knowledge_bases"),), ()),
    "knowledge_seed_tombstones": ((("knowledge_base_id", "knowledge_bases"),), ()),
    "knowledge_sources": ((("knowledge_base_id", "knowledge_bases"),), ()),
    "knowledge_update_proposals": ((("knowledge_base_id", "knowledge_bases"),), ()),
    "user_avatars": ((("user_id", "users"),), ()),
}

#: A part of a definition: column, parent, the parent's project column, the other keys checked.
DEFINITION: dict[str, tuple[str, str, str, tuple[tuple[str, str], ...]]] = {
    "agent_credentials": ("agent_id", "agents", "project_id", ()),
    "agent_notifications": ("agent_id", "agents", "project_id", (("related_agent_id", "agents"),)),
    "agent_releases": ("agent_id", "agents", "project_id", ()),
    "agent_stars": ("agent_id", "agents", "project_id", ()),
    "agent_suite_checks": ("agent_id", "agents", "project_id", ()),
    "agent_versions": ("agent_id", "agents", "project_id", ()),
    "agent_watches": ("agent_id", "agents", "project_id", ()),
    "automation_grants": ("connector_id", "org_connectors", "exclusive_project_id", ()),
    "connector_operations": ("connector_id", "org_connectors", "exclusive_project_id", ()),
    "scoped_skill_versions": ("skill_id", "scoped_skills", "project_id", ()),
}

#: A person's own: the column, then the keys checked.
PERSON: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "artifact_grants": ("owner_user_id", ()),
    "assistant_reads": ("user_id", ()),
    "chat_events": ("user_id", ()),
    "connected_accounts": ("user_id", ()),
    "delegations": ("user_id", (("artifact_id", "artifact_heads"),)),
    "event_rules": ("user_id", ()),
    "lent_accounts": ("user_id", ()),
    "linked_accounts": ("user_id", ()),
    "notice_channels": ("user_id", ()),
    "passkeys": ("user_id", ()),
    "task_events": ("user_id", ()),
    "task_subscriptions": ("user_id", ()),
    "usage_activity": ("user_id", ()),
}

#: Nothing is read or written.
CLOSED = (
    "app_rollouts",
    "github_installations",
    "mcp_server_requests",
    "org_workflows",
    "outpost_enrolments",
    "remote_credentials",
    "device_authorizations",
    "passkey_challenges",
)

#: Written, never read.
APPENDED = (
    "audit_log",
    "object_deletions",
)

#: The organisation's and the platform's: read, never written.
READ = (
    "agent_backends",
    "assistant_installations",
    "assistant_tool_bindings",
    "audit_checkpoints",
    "audit_export_cursors",
    "github_app_registrations",
    "hosted_builds",
    "installation",
    "model_catalogue",
    "model_providers",
    "org_group_members",
    "org_groups",
    "org_plugin_approvals",
    "org_plugin_files",
    "org_plugins",
    "org_saml_idps",
    "org_slug_aliases",
    "org_space_policies",
    "organizations",
    "owner_tickets",
    "retention_passes",
    "runner_capacity_reports",
    "saml_consumed_assertions",
    "skill_versions",
    "skills",
    "temporal_data_keys",
    "templates",
    "usage_months",
)

#: The others, as written: what is read, what a write must meet, what an update or a delete must.
LITERAL: dict[str, tuple[str, str, str | None]] = {
    "memory_stores": (
        (
            "memory_stores.project_id = current_setting('app.current_project', true) OR "
            "(memory_stores.project_id IS NULL AND memory_stores.projects::jsonb <@ coalesce((SELECT "
            "jsonb_build_array(p.slug) FROM projects p WHERE p.id = "
            "current_setting('app.current_project', true)), '[]'::jsonb))"
        ),
        "(memory_stores.project_id = current_setting('app.current_project', true))",
        "memory_stores.project_id = current_setting('app.current_project', true)",
    ),
    # The journal's trigger moves a chain's head; a statement of the session's own does not.
    "audit_chain_heads": ("true", "pg_trigger_depth() > 0", "pg_trigger_depth() > 0"),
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
    "standing_acceptances": (
        (
            "standing_acceptances.project_id IS NULL OR "
            "standing_acceptances.project_id = current_setting('app.current_project', true)"
        ),
        "(false)",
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
        ("split_part(webhook_deliveries.delivery_id, ':', 1) = current_setting('app.current_project', true)"),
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

#: What a value written in a text column that names a row of a project must meet. NULL always passes.
JUDGED: dict[tuple[str, str], str] = {
    ("actions", "run_id"): (
        "EXISTS (SELECT 1 FROM runs p WHERE p.id = actions.run_id)"
    ),
    ("agent_sessions", "scope_ref"): (
        "agent_sessions.scope_ref = current_setting('app.current_project', true) OR EXISTS (SELECT 1 "
        "FROM work_items p WHERE p.id = agent_sessions.scope_ref)"
    ),
    ("app_devices", "session_id"): (
        "EXISTS (SELECT 1 FROM user_sessions s WHERE s.id = app_devices.session_id AND s.user_id = "
        "app_devices.user_id AND s.app_installation_id = app_devices.installation_id)"
    ),
    ("artifact_schedules", "last_work_item_id"): (
        "EXISTS (SELECT 1 FROM work_items p WHERE p.id = artifact_schedules.last_work_item_id)"
    ),
    ("artifacts", "run_id"): (
        "EXISTS (SELECT 1 FROM runs p WHERE p.id = artifacts.run_id) OR artifacts.run_id LIKE "
        "'person:%' OR artifacts.run_id LIKE 'task:%' OR artifacts.run_id LIKE 'interpreter:held:%' "
        "OR (artifacts.run_id LIKE 'a2a:%' AND EXISTS (SELECT 1 FROM work_items p WHERE p.id = "
        "substr(artifacts.run_id, 5))) OR (artifacts.run_id LIKE 'work-item:%' AND EXISTS (SELECT 1 "
        "FROM work_items p WHERE p.id = substr(artifacts.run_id, 11))) OR (artifacts.run_id LIKE "
        "'assistant:%' AND EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = "
        "substr(artifacts.run_id, 11))) OR EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = "
        "artifacts.run_id)"
    ),
    ("decision_records", "project_slug"): (
        "EXISTS (SELECT 1 FROM projects p WHERE p.slug = decision_records.project_slug)"
    ),
    ("event_proposals", "work_item_id"): (
        "EXISTS (SELECT 1 FROM work_items p WHERE p.id = event_proposals.work_item_id)"
    ),
    ("gateway_keys", "run_id"): (
        "EXISTS (SELECT 1 FROM runs p WHERE p.id = gateway_keys.run_id) OR (gateway_keys.run_id LIKE "
        "'turn:%' AND EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = "
        "split_part(gateway_keys.run_id, ':', 2))) OR (gateway_keys.run_id LIKE 'session:%' AND "
        "EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = substr(gateway_keys.run_id, 9))) OR "
        "(gateway_keys.run_id LIKE 'code:%' AND EXISTS (SELECT 1 FROM code_sessions p WHERE p.id = "
        "substr(gateway_keys.run_id, 6))) OR gateway_keys.run_id LIKE 'note:%'"
    ),
    ("hand_off_receipts", "run_id"): (
        "EXISTS (SELECT 1 FROM runs p WHERE p.id = hand_off_receipts.run_id)"
    ),
    ("human_requests", "spent_by"): (
        "EXISTS (SELECT 1 FROM actions p WHERE p.id = human_requests.spent_by)"
    ),
    ("outpost_calls", "action_id"): (
        "EXISTS (SELECT 1 FROM actions p WHERE p.id = outpost_calls.action_id)"
    ),
    ("outpost_calls", "run_id"): (
        "EXISTS (SELECT 1 FROM runs p WHERE p.id = outpost_calls.run_id)"
    ),
    ("outpost_runs", "conversation_id"): (
        "EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = outpost_runs.conversation_id)"
    ),
    ("outpost_runs", "project_slug"): (
        "EXISTS (SELECT 1 FROM projects p WHERE p.slug = outpost_runs.project_slug)"
    ),
    ("push_subscriptions", "session_id"): (
        "EXISTS (SELECT 1 FROM user_sessions s WHERE s.id = push_subscriptions.session_id AND "
        "s.user_id = push_subscriptions.user_id AND (s.app_installation_id IS NULL OR "
        "s.app_installation_id = push_subscriptions.installation_id))"
    ),
    ("run_capability_grants", "request_id"): (
        "EXISTS (SELECT 1 FROM human_requests p WHERE p.id = run_capability_grants.request_id)"
    ),
    ("write_batch_lines", "action_id"): (
        "EXISTS (SELECT 1 FROM actions p WHERE p.id = write_batch_lines.action_id)"
    ),
    ("write_batches", "run_id"): (
        "EXISTS (SELECT 1 FROM runs p WHERE p.id = write_batches.run_id)"
    ),
}

#: What a row must meet to be deleted, when nothing else says it.
DELETE = {"audit_chain_heads": "false", "users": "false", "user_sessions": "false"}
#: What holds a name unique in the organisation: never made under the wall.
NEVER_MADE = (
    "agents",
    "app_installations",
    "erased_projects",
    "knowledge_bases",
    "memory_stores",
    "org_connectors",
)
#: The names unique in the organisation, not changed under the wall.
FROZEN = {
    "agents": ("slug",),
    "app_installations": ("slug", "request_key"),
    "erased_projects": ("slug",),
    "knowledge_bases": ("slug",),
    "memory_stores": ("slug", "owner_key"),
    "org_connectors": ("name",),
    "projects": ("slug",),
}
FREEZE = "tranibor_project_wall_frozen"
FREEZE_FUNCTION = f"""
CREATE OR REPLACE FUNCTION {FREEZE}() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF coalesce(current_setting('app.current_project', true), '') <> '' THEN
    RAISE EXCEPTION 'a name of % is not changed by a session limited to a project', TG_TABLE_NAME
      USING ERRCODE = '42501';
  END IF;
  RETURN NEW;
END
$$
"""
#: The columns added to tables that were there, with their foreign key to `app_installations`: indexed and
#: checked outside the transaction, since each of these tables grows with use.
KEYED = (
    ("agent_sessions", "app_installation_id"),
    ("push_subscriptions", "installation_id"),
    ("user_sessions", "app_installation_id"),
)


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
    walls |= {table: ("false", "false", None) for table in CLOSED}
    walls |= {table: ("false", "true", None) for table in APPENDED}
    walls |= {table: ("true", "false", "false") for table in READ}
    walls |= LITERAL
    for (table, column), condition in JUDGED.items():
        read, check, change = walls[table]
        walls[table] = (read, f"{check} AND ({table}.{column} IS NULL OR {condition})", change)
    return walls


def _policies(table: str, change: str | None) -> list[str]:
    """The suffixes of the policies of `table`'s wall."""
    suffixes = [""]
    if change is not None:
        suffixes.append("_update")
    if DELETE.get(table, change) is not None:
        suffixes.append("_delete")
    if table in NEVER_MADE:
        suffixes.append("_insert")
    return suffixes


def _wall(table: str, read: str, check: str, change: str | None) -> None:
    def holds(predicate: str | None) -> str:
        return f"({UNSET} OR ({predicate}))"

    create = f"CREATE POLICY {table}_project_wall"
    written = {
        "": f"USING {holds(read)} WITH CHECK {holds(check)}",
        "_update": f"FOR UPDATE USING {holds(change)} WITH CHECK {holds(check)}",
        "_delete": f"FOR DELETE USING {holds(DELETE.get(table, change))}",
        "_insert": f"FOR INSERT WITH CHECK {holds('false')}",
    }
    for suffix in _policies(table, change):
        # Dropped first: a run that was stopped had made some of them.
        op.execute(f"DROP POLICY IF EXISTS {table}_project_wall{suffix} ON {table}")
        op.execute(f"{create}{suffix} ON {table} AS RESTRICTIVE {written[suffix]}")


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
    if op.get_bind().dialect.name != "postgresql":
        _schema(postgresql_=False)
        return
    waits = op.get_bind().scalar(sa.text("SHOW lock_timeout"))
    # Already there when a run stopped by a lock has committed the first part.
    if not sa.inspect(op.get_bind()).has_table("app_installations"):
        op.execute("SET LOCAL lock_timeout = '10s'")
        _schema(postgresql_=True)
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '10s'")
        _build_the_wall()
        _index_and_check()
        op.execute("RESET lock_timeout")
    # The revisions after this one run in the next transaction: they keep the wait they had.
    op.execute(f"SET LOCAL lock_timeout = '{waits}'")


def _build_the_wall() -> None:
    for table, (read, check, change) in _walls().items():
        _wall(table, read, check, change)
    op.execute(FREEZE_FUNCTION)
    for table, columns in FROZEN.items():
        changed = " OR ".join(f"OLD.{column} IS DISTINCT FROM NEW.{column}" for column in columns)
        op.execute(f"DROP TRIGGER IF EXISTS {table}_project_wall_frozen ON {table}")
        op.execute(
            f"CREATE TRIGGER {table}_project_wall_frozen BEFORE UPDATE OF {', '.join(columns)} ON {table} "
            f"FOR EACH ROW WHEN ({changed}) EXECUTE FUNCTION {FREEZE}()"
        )


def _index_and_check() -> None:
    """Both read a whole table, and neither stops its reads or writes while it does."""
    op.execute("SET lock_timeout = '60s'")
    for table, column in KEYED:
        index = f"ix_{table}_{column}"
        # A build that was stopped leaves an index that is there and not usable.
        broken = op.get_bind().scalar(
            sa.text("SELECT 1 FROM pg_index WHERE indexrelid = to_regclass(:name) AND NOT indisvalid"),
            {"name": index},
        )
        if broken:
            op.execute(f"DROP INDEX CONCURRENTLY {index}")
        op.create_index(index, table, [column], postgresql_concurrently=True, if_not_exists=True)
    for table, column in KEYED:
        op.execute(f"ALTER TABLE {table} VALIDATE CONSTRAINT fk_{table}_{column}_app_installations")


def _keyed(table: str, column: str, *others: sa.Column[str], postgresql_: bool) -> None:
    """The new columns of a table that was there, `column` naming an installation."""
    name = f"fk_{table}_{column}_app_installations"
    added = sa.Column(column, sa.String(length=36), nullable=True)
    if not postgresql_:
        with op.batch_alter_table(table) as batch:
            for new in (added, *others):
                batch.add_column(new)
            batch.create_foreign_key(name, "app_installations", [column], ["id"], ondelete="CASCADE")
            batch.create_index(f"ix_{table}_{column}", [column])
        return
    for new in (added, *others):
        op.add_column(table, new)
    op.execute(
        f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({column}) "
        "REFERENCES app_installations (id) ON DELETE CASCADE NOT VALID"
    )


def _schema(*, postgresql_: bool) -> None:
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
    with op.batch_alter_table("human_requests") as batch:
        batch.add_column(sa.Column("spent_by", sa.String(length=36), nullable=True))
    digest = sa.Column("app_digest", sa.String(length=80), nullable=True)
    _keyed("agent_sessions", "app_installation_id", digest, postgresql_=postgresql_)
    _keyed("push_subscriptions", "installation_id", postgresql_=postgresql_)
    client = sa.Column("client", sa.String(length=16), nullable=True)
    _keyed("user_sessions", "app_installation_id", client, postgresql_=postgresql_)
    if not postgresql_:
        return
    for table in NEW_TABLES:
        _by_organisation(table)
    for table in NEWLY_FORCED:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY {table}_all ON {table} USING (true) WITH CHECK (true)")


def downgrade() -> None:
    on_postgresql = op.get_bind().dialect.name == "postgresql"
    waits = op.get_bind().scalar(sa.text("SHOW lock_timeout")) if on_postgresql else ""
    if on_postgresql:
        op.execute("SET LOCAL lock_timeout = '10s'")
        for table in FROZEN:
            op.execute(f"DROP TRIGGER IF EXISTS {table}_project_wall_frozen ON {table}")
        op.execute(f"DROP FUNCTION IF EXISTS {FREEZE}()")
        for table, (_, _, change) in _walls().items():
            for suffix in _policies(table, change):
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
    if on_postgresql:
        op.execute(f"SET LOCAL lock_timeout = '{waits}'")
