# SPDX-License-Identifier: Apache-2.0
# ruff: noqa: S608 - the policies are composed from the names written in this module, never from input
"""The wall by project (S112-11, ADR 0393): what PostgreSQL lets a session limited to one project read and
write, table by table.

`db/session.py` sets `app.current_project` (`limit_to_project`); each table below that is not `none` has a
RESTRICTIVE policy `<table>_project_wall` that holds only while it is set: unset, nothing changes. The
policies of the organisation and of a person stay as they were, and both must pass.

A new table gets a verdict here, or `test_every_table_has_a_verdict` fails; a wall also needs a migration.
The migration holds its own copy of these policies, and `test_rls_postgres.py` compares the two.

The verdicts:

- `own`: the row's project is the stated one;
- `shared`: a definition of the organisation or of one project: the organisation's is read, never written;
- `rows`: a project or none: a row with none is the organisation's and is hidden;
- `through`: the project is the parent's: what the parent's own wall lets the session see;
- `named`: the project is named by the row's id, slug or name, not by a `project_id`;
- `person`: a person's own, whatever the project;
- `closed`: nothing is read or written;
- `appended`: written, never read;
- `none`: no wall, for the reason given.

An INSERT or an UPDATE is also refused when a foreign key of the row leads to a row the session does not see
(`references`): a child of this project is never attached to the other one's parent.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Final

#: True when no project is stated: the first words of every policy, so that the wall costs a session without
#: one a test of a setting and nothing else.
UNSET: Final = "coalesce(current_setting('app.current_project', true), '') = ''"
PROJECT: Final = "current_setting('app.current_project', true)"
ME: Final = "current_setting('app.current_user', true)"

VERDICTS: Final = ("own", "shared", "rows", "through", "named", "person", "closed", "appended", "none")


@dataclass(frozen=True, slots=True)
class Wall:
    verdict: str
    why: str
    #: What a row must meet to be read. None: no wall.
    read: str | None = None
    #: What a row written must meet. None: no wall.
    check: str | None = None
    #: What an existing row must meet to be updated or deleted, when that is narrower than `read`.
    change: str | None = None
    #: The columns that say which project the row is of.
    links: tuple[str, ...] = ()
    #: The foreign keys checked on a write, each with its table.
    references: tuple[tuple[str, str], ...] = ()
    #: Whether the organisation's own rows (of no project) are read.
    organisations_rows: bool = False

    @property
    def reads_of(self) -> frozenset[str]:
        """Whose rows a session limited to `mine` reads: `mine`, the `org`anisation's, or nobody's."""
        if self.verdict in {"closed", "appended"}:
            return frozenset()
        return frozenset({"mine", "org"} if self.organisations_rows else {"mine"})

    @property
    def writes_of(self) -> frozenset[str]:
        if self.verdict in {"closed", "appended"} or self.change == "false":
            return frozenset()
        return frozenset({"mine"})

    @property
    def inserts_anything(self) -> bool:
        return self.check == "true"


def _referenced(table: str, predicate: str, references: tuple[tuple[str, str], ...]) -> str:
    seen = [
        f"({table}.{column} IS NULL OR EXISTS (SELECT 1 FROM {parent} p WHERE p.id = {table}.{column}))"
        for column, parent in references
    ]
    return " AND ".join([f"({predicate})", *seen])


def _walled(  # noqa: PLR0913 - a wall has that many sides
    table: str,
    verdict: str,
    why: str,
    read: str,
    *,
    write: str | None = None,
    change: str | None = None,
    links: tuple[str, ...] = (),
    references: tuple[tuple[str, str], ...] = (),
    organisations_rows: bool = False,
) -> Wall:
    return Wall(
        verdict,
        why,
        read=read,
        check=_referenced(table, write if write is not None else read, references),
        change=change,
        links=links,
        references=references,
        organisations_rows=organisations_rows,
    )


def _own(table: str, *references: tuple[str, str], why: str = "one project's rows") -> Wall:
    return _walled(
        table, "own", why, f"{table}.project_id = {PROJECT}", links=("project_id",), references=references
    )


def _rows(
    table: str, *references: tuple[str, str], why: str = "a row with no project is the organisation's"
) -> Wall:
    return replace(_own(table, *references, why=why), verdict="rows")


def _shared(table: str, *references: tuple[str, str], column: str = "project_id", why: str) -> Wall:
    mine = f"{table}.{column} = {PROJECT}"
    return _walled(
        table,
        "shared",
        why,
        f"{table}.{column} IS NULL OR {mine}",
        write=mine,
        change=mine,
        links=(column,),
        references=references,
        organisations_rows=True,
    )


def _exists(table: str, column: str, parent: str, condition: str = "") -> str:
    return f"EXISTS (SELECT 1 FROM {parent} p WHERE p.id = {table}.{column}{condition})"


def _through(
    table: str,
    *parents: tuple[str, str],
    also: tuple[tuple[str, str], ...] = (),
    why: str = "its parent is one project's",
) -> Wall:
    """Visible when one of `parents` is. Each parent named is also a reference of a write."""
    read = " OR ".join(_exists(table, column, parent) for column, parent in parents)
    keys = tuple((column, parent) for column, parent in parents) if len(parents) > 1 else ()
    return _walled(
        table,
        "through",
        why,
        read,
        links=tuple(column for column, _ in parents),
        references=(*keys, *also),
    )


def _definition(
    table: str, column: str, parent: str, project: str = "project_id", also: tuple[tuple[str, str], ...] = ()
) -> Wall:
    """A part of a shared definition: read as the definition is, written only when it is this project's."""
    mine = _exists(table, column, parent, f" AND p.{project} = {PROJECT}")
    return _walled(
        table,
        "through",
        "a part of a definition of the organisation or of one project",
        _exists(table, column, parent),
        write=mine,
        change=mine,
        links=(column,),
        references=also,
        organisations_rows=True,
    )


def _of_app(table: str, *also: tuple[str, str]) -> Wall:
    return _through(table, ("installation_id", "app_installations"), also=also)


def _of_base(table: str, *also: tuple[str, str]) -> Wall:
    return _through(table, ("knowledge_base_id", "knowledge_bases"), also=also)


def _person(table: str, column: str = "user_id") -> Wall:
    return _walled(table, "person", "a person's own rows", f"{table}.{column} = {ME}", links=(column,))


def _closed(table: str, why: str) -> Wall:
    return Wall("closed", why, read="false", check="false")


def _appended(table: str, why: str) -> Wall:
    return Wall("appended", why, read="false", check="true")


def _none(why: str) -> Wall:
    return Wall("none", why)


def _slug_is(table: str, slug: str) -> str:
    """The stated project is the one of the row's organisation whose slug is `slug`."""
    return (
        f"EXISTS (SELECT 1 FROM projects p WHERE p.id = {PROJECT} "
        f"AND p.org_id = {table}.org_id AND p.slug = {slug})"
    )


def _secrets() -> Wall:
    """A sealed value says whose it is in its name (`secret_store.py` and what calls it)."""
    part = "split_part(org_secrets.name, '/', {})".format
    connector = f"SELECT 1 FROM org_connectors c WHERE c.org_id = org_secrets.org_id AND c.name = {part(2)}"
    mine = {
        "project": _slug_is("org_secrets", part(2)),
        "connector": f"EXISTS ({connector} AND c.exclusive_project_id = {PROJECT})",
        "user": f"{part(2)} = {ME}",
        "agent-session": f"EXISTS (SELECT 1 FROM agent_sessions p WHERE p.id = {part(2)})",
        "run": f"EXISTS (SELECT 1 FROM runs p WHERE p.id = {part(2)})",
        "notices": f"{part(2)} = {PROJECT}",
        "a2a": f"EXISTS (SELECT 1 FROM a2a_push_configs p WHERE p.id = {part(3)})",
        "outpost": f"EXISTS (SELECT 1 FROM outpost_calls p WHERE p.id = {part(4)})",
    }

    def cases(mapping: Mapping[str, str], otherwise: str) -> str:
        whens = " ".join(f"WHEN '{prefix}' THEN {condition}" for prefix, condition in mapping.items())
        return f"CASE {part(1)} {whens} ELSE {otherwise} END"

    # A remote agent's credential is called by runs, never by an app's session; what else is not
    # listed is the organisation's (a gateway's signing key, a model's), read and never written.
    read = {**mine, "connector": f"EXISTS ({connector})", "remote": "false"}
    return Wall(
        "named",
        "the name of a secret says whose it is",
        read=cases(read, "true"),
        check=cases(mine, "false"),
        change=cases(mine, "false"),
        links=("name",),
        organisations_rows=True,
    )


def _users() -> Wall:
    seen = (
        f"users.id = {ME} "
        f"OR EXISTS (SELECT 1 FROM memberships m WHERE m.user_id = users.id AND m.project_id = {PROJECT}) "
        "OR EXISTS (SELECT 1 FROM app_grants g WHERE g.user_id = users.id)"
    )
    me = f"users.id = {ME}"
    return Wall(
        "person",
        "one reads oneself, the members of this project and the people of its app; one writes oneself",
        read=seen,
        check=me,
        change=me,
        links=("id",),
    )


def _outposts() -> Wall:
    used = "EXISTS (SELECT 1 FROM org_connectors c WHERE c.outpost_id = outposts.id)"
    return Wall(
        "through",
        "an outpost is the site a connector calls from: read with it, never written",
        read=used,
        check="false",
        change="false",
        organisations_rows=True,
    )


def _sessions() -> Wall:
    mine = (
        f"user_sessions.user_id = {ME} AND (user_sessions.app_installation_id IS NULL OR "
        + _exists("user_sessions", "app_installation_id", "app_installations")
        + ")"
    )
    return Wall(
        "person",
        "a person's own sessions; an app's only in its project",
        read=mine,
        check=mine,
        links=("app_installation_id",),
    )


def _egress() -> Wall:
    reserved = (
        "org_egress_rules.origin NOT LIKE 'org-connector:%' OR EXISTS (SELECT 1 FROM org_connectors c "
        "WHERE c.org_id = org_egress_rules.org_id "
        "AND 'org-connector:' || c.name = org_egress_rules.origin)"
    )
    return Wall(
        "named",
        "allowed hosts are read, a connector's with its connector; none is written",
        read=f"org_egress_rules.status = 'allowed' AND ({reserved})",
        check="false",
        change="false",
        links=("origin",),
        organisations_rows=True,
    )


def _heads() -> Wall:
    """A person's file is of its work item's project, or of the discussion's it was written in:
    `origin`, which is text, holds the discussion's id (`services/person_artifacts.py`). A value shaped as an
    id is written only when that discussion is this project's, so that no file is handed to the other one."""
    item = _exists("artifact_heads", "source_work_item_id", "work_items")
    discussion = _exists("artifact_heads", "origin", "agent_sessions")
    read = f"{item} OR {discussion}"
    return _walled(
        "artifact_heads",
        "through",
        "a file is of its work item's project, or of its discussion's",
        read,
        write=f"({read}) AND (artifact_heads.origin NOT LIKE '________-____-____-____-____________' "
        f"OR {discussion})",
        links=("source_work_item_id", "origin"),
        references=(("source_work_item_id", "work_items"),),
    )


def _knowledge_base() -> Wall:
    return _walled(
        "knowledge_bases",
        "named",
        "a base is one project's when it says so, else the organisation's and hidden",
        _slug_is("knowledge_bases", "knowledge_bases.owner_project"),
        links=("owner_project",),
    )


_INSTALLATIONS = (
    "a connector reserved to a project holds that customer's address, secret references and errors; "
    "one that is not reserved is the organisation's, which the project falls back on"
)

WALLS: Final[Mapping[str, Wall]] = {
    # --- one project's ------------------------------------------------------------------------------------
    "actions": _own("actions", ("work_item_id", "work_items")),
    "agent_evaluations": _own("agent_evaluations", ("agent_id", "agents")),
    "agent_sessions": _own("agent_sessions", ("app_installation_id", "app_installations")),
    "app_installations": _own("app_installations"),
    "app_phone_messages": _own(
        "app_phone_messages",
        ("installation_id", "app_installations"),
        ("action_id", "actions"),
        ("device_id", "app_devices"),
    ),
    "assistant_launch_bindings": _own("assistant_launch_bindings"),
    "change_requests": _own("change_requests", ("work_item_id", "work_items")),
    "code_sessions": _own("code_sessions", ("work_item_id", "work_items")),
    "connectors": _own("connectors"),
    "decision_records": _own("decision_records", ("work_item_id", "work_items"), ("run_id", "runs")),
    "erased_projects": _own("erased_projects"),
    "event_proposals": _own("event_proposals"),
    "findings": _own(
        "findings",
        ("origin_work_item_id", "work_items"),
        ("origin_run_id", "runs"),
        ("created_work_item_id", "work_items"),
    ),
    "human_requests": _own("human_requests", ("work_item_id", "work_items")),
    "machine_accounts": _own("machine_accounts"),
    "mail_cursors": _own("mail_cursors", ("connector_id", "org_connectors")),
    "memory_ingestions": _own("memory_ingestions"),
    "model_catalogue_grants": _own("model_catalogue_grants", ("request_id", "model_requests")),
    "model_requests": _own("model_requests"),
    "network_decisions": _own("network_decisions", ("run_id", "runs")),
    "org_connector_projects": _own("org_connector_projects", ("connector_id", "org_connectors")),
    "policies": _own("policies"),
    "project_agents": _own("project_agents", ("agent_id", "agents")),
    "project_operation_policies": _own(
        "project_operation_policies", ("operation_id", "connector_operations")
    ),
    "received_events": _own("received_events", ("work_item_id", "work_items")),
    "releases": _own("releases"),
    "run_capability_grants": _own("run_capability_grants", ("run_id", "runs")),
    "runs": _own("runs", ("work_item_id", "work_items")),
    "trigger_tokens": _own("trigger_tokens"),
    "work_item_dependencies": _own(
        "work_item_dependencies", ("work_item_id", "work_items"), ("blocked_by_id", "work_items")
    ),
    "work_item_messages": _own("work_item_messages", ("work_item_id", "work_items")),
    "work_item_responsibility": _own("work_item_responsibility", ("work_item_id", "work_items")),
    "work_items": _own("work_items", ("workflow_def_id", "workflow_defs"), ("policy_id", "policies")),
    "workflow_defs": _own("workflow_defs"),
    "write_batches": _own("write_batches", ("work_item_id", "work_items")),
    # --- the organisation's, or one project's -------------------------------------------------------------
    "agents": _shared("agents", why="an agent of the organisation is every project's to use"),
    "memory_stores": _shared("memory_stores", why="a store of the organisation is every project's to read"),
    "model_profiles": _shared("model_profiles", why="a profile of the organisation is every project's"),
    "org_connectors": _shared("org_connectors", column="exclusive_project_id", why=_INSTALLATIONS),
    "scoped_skills": _shared("scoped_skills", why="a person's own skill follows them into any project"),
    # --- a project, or none -------------------------------------------------------------------------------
    "agent_promotion_requests": _rows("agent_promotion_requests", ("agent_id", "agents")),
    "api_tokens": _rows("api_tokens", why="a token bound to no project opens none inside one"),
    "cost_ledger": _walled(
        "cost_ledger",
        "rows",
        "spend is one customer's figure; spend of no project is the organisation's",
        f"cost_ledger.project_id = {PROJECT} AND (cost_ledger.subject_project_id IS NULL "
        f"OR cost_ledger.subject_project_id = {PROJECT})",
        links=("project_id",),
        references=(
            ("work_item_id", "work_items"),
            ("run_id", "runs"),
            ("session_id", "agent_sessions"),
            ("code_session_id", "code_sessions"),
        ),
    ),
    "events": _rows("events", ("work_item_id", "work_items")),
    "gateway_keys": _rows("gateway_keys"),
    "memberships": _rows("memberships", why="who is on another customer's project is not for this one"),
    "memory_facts": _rows("memory_facts", ("memory_store_id", "memory_stores")),
    "outpost_calls": _rows("outpost_calls", ("connector_id", "org_connectors")),
    "outpost_runs": _rows("outpost_runs"),
    "place_notices": _rows("place_notices"),
    "skill_share_requests": _rows("skill_share_requests", ("skill_id", "scoped_skills")),
    # --- through a parent ---------------------------------------------------------------------------------
    "a2a_push_configs": _through("a2a_push_configs", ("work_item_id", "work_items")),
    "action_effects": _through("action_effects", ("action_id", "actions")),
    "agent_session_events": _through("agent_session_events", ("session_id", "agent_sessions")),
    "app_devices": _of_app("app_devices"),
    "app_exports": _of_app("app_exports"),
    "app_grants": _of_app("app_grants"),
    "app_invitations": _of_app("app_invitations"),
    "app_requests": _of_app("app_requests"),
    "app_rollout_steps": _of_app("app_rollout_steps"),
    "app_sign_in_codes": _of_app("app_sign_in_codes"),
    "app_uploads": _of_app("app_uploads"),
    "artifact_heads": _heads(),
    "artifact_page_openings": _through(
        "artifact_page_openings", ("head_id", "artifact_heads"), also=(("revision_id", "artifacts"),)
    ),
    "artifact_reads": _through("artifact_reads", ("head_id", "artifact_heads")),
    "artifact_records": _through("artifact_records", ("head_id", "artifact_heads")),
    "artifact_schedules": _through("artifact_schedules", ("artifact_id", "artifact_heads")),
    "artifacts": _through("artifacts", ("work_item_id", "work_items"), ("head_id", "artifact_heads")),
    "conversation_actions": _through("conversation_actions", ("conversation_id", "agent_sessions")),
    "conversation_feedback": _through("conversation_feedback", ("session_id", "agent_sessions")),
    "conversation_interfaces": _through("conversation_interfaces", ("conversation_id", "agent_sessions")),
    "conversation_sources": _through(
        "conversation_sources",
        ("conversation_id", "agent_sessions"),
        also=(("document_id", "knowledge_documents"),),
    ),
    "deployments": _through("deployments", ("release_id", "releases")),
    "hand_off_receipts": _through("hand_off_receipts", ("work_item_id", "work_items")),
    "output_publications": _through("output_publications", ("work_item_id", "work_items")),
    "outpost_instances": replace(
        _through("outpost_instances", ("outpost_id", "outposts")), change="false", check="false"
    ),
    "push_deliveries": _through("push_deliveries", ("subscription_id", "push_subscriptions")),
    "push_subscriptions": _through(
        "push_subscriptions",
        ("installation_id", "app_installations"),
        why="an app's subscription is its installation's; the console's is hidden",
    ),
    "run_events": _through("run_events", ("run_id", "runs")),
    "tool_offers": _through("tool_offers", ("artifact_id", "artifact_heads")),
    "write_batch_lines": _through("write_batch_lines", ("batch_id", "write_batches")),
    "assistant_knowledge_bindings": _of_base("assistant_knowledge_bindings"),
    "knowledge_chunks": _of_base("knowledge_chunks", ("document_id", "knowledge_documents")),
    "knowledge_conflicts": _of_base(
        "knowledge_conflicts",
        ("document_a_id", "knowledge_documents"),
        ("document_b_id", "knowledge_documents"),
    ),
    "knowledge_distillation_parts": _of_base("knowledge_distillation_parts"),
    "knowledge_documents": _of_base("knowledge_documents", ("source_id", "knowledge_sources")),
    "knowledge_grants": _of_base("knowledge_grants"),
    "knowledge_ocr_pages": _of_base("knowledge_ocr_pages"),
    "knowledge_seed_tombstones": _of_base("knowledge_seed_tombstones"),
    "knowledge_sources": _of_base("knowledge_sources"),
    "knowledge_update_proposals": _of_base("knowledge_update_proposals"),
    "user_avatars": _through("user_avatars", ("user_id", "users"), why="an avatar is read with its person"),
    "agent_credentials": _definition("agent_credentials", "agent_id", "agents"),
    "agent_notifications": _definition(
        "agent_notifications", "agent_id", "agents", also=(("related_agent_id", "agents"),)
    ),
    "agent_releases": _definition("agent_releases", "agent_id", "agents"),
    "agent_stars": _definition("agent_stars", "agent_id", "agents"),
    "agent_suite_checks": _definition("agent_suite_checks", "agent_id", "agents"),
    "agent_versions": _definition("agent_versions", "agent_id", "agents"),
    "agent_watches": _definition("agent_watches", "agent_id", "agents"),
    "automation_grants": _definition(
        "automation_grants", "connector_id", "org_connectors", "exclusive_project_id"
    ),
    "connector_operations": _definition(
        "connector_operations", "connector_id", "org_connectors", "exclusive_project_id"
    ),
    "scoped_skill_versions": _definition("scoped_skill_versions", "skill_id", "scoped_skills"),
    # What a store remembers about its subject is not a definition: only a project's store is read.
    "memory_profiles": _walled(
        "memory_profiles",
        "through",
        "what a project's store remembers",
        _exists("memory_profiles", "memory_store_id", "memory_stores", f" AND p.project_id = {PROJECT}"),
        links=("memory_store_id",),
    ),
    "outposts": _outposts(),
    # --- named --------------------------------------------------------------------------------------------
    "projects": _walled("projects", "named", "the project itself", f"projects.id = {PROJECT}", links=("id",)),
    "knowledge_bases": _knowledge_base(),
    "budget_alerts": _walled(
        "budget_alerts",
        "named",
        "an alert of a project names its slug; the organisation's and a person's are hidden",
        f"budget_alerts.scope = 'project' AND {_slug_is('budget_alerts', 'budget_alerts.subject')}",
        links=("subject",),
    ),
    "org_secrets": _secrets(),
    "org_egress_rules": _egress(),
    "webhook_deliveries": _walled(
        "webhook_deliveries",
        "named",
        "a trigger's delivery key starts with its project's id",
        f"split_part(webhook_deliveries.delivery_id, ':', 1) = {PROJECT}",
        links=("delivery_id",),
    ),
    # --- a person's ---------------------------------------------------------------------------------------
    "artifact_grants": _person("artifact_grants", "owner_user_id"),
    "assistant_reads": _person("assistant_reads"),
    "chat_events": _person("chat_events"),
    "connected_accounts": _person("connected_accounts"),
    "delegations": _walled(
        "delegations",
        "person",
        "a person's own rows",
        f"delegations.user_id = {ME}",
        links=("user_id",),
        references=(("artifact_id", "artifact_heads"),),
    ),
    "event_rules": _person("event_rules"),
    "lent_accounts": _person("lent_accounts"),
    "linked_accounts": _person("linked_accounts"),
    "notice_channels": _person("notice_channels"),
    "passkeys": _person("passkeys"),
    "task_events": _person("task_events"),
    "task_subscriptions": _person("task_subscriptions"),
    "usage_activity": _person("usage_activity"),
    # A notice is queued for someone else by the act that concerns them, which must not fail for it.
    "personal_notices": Wall(
        "person",
        "a person reads their own; anything may be queued for anyone",
        read=f"personal_notices.user_id = {ME}",
        check="true",
        links=("user_id",),
    ),
    "users": _users(),
    "user_sessions": _sessions(),
    # --- written, never read ------------------------------------------------------------------------------
    "audit_log": _appended("audit_log", "the journal names every customer; every act is still written in it"),
    "object_deletions": _appended("object_deletions", "the keys of files to delete, of every project"),
    # --- closed -------------------------------------------------------------------------------------------
    "app_rollouts": _closed("app_rollouts", "a pass names the customers it moves"),
    "github_installations": _closed("github_installations", "names accounts, which may be customers'"),
    "mcp_server_requests": _closed("mcp_server_requests", "free text of what was asked, for whom"),
    "org_workflows": _closed("org_workflows", "`shared_from` names the project a workflow came from"),
    "outpost_enrolments": _closed("outpost_enrolments", "enrolling a site is not an app's act"),
    "remote_credentials": _closed("remote_credentials", "names whom each was authorised as"),
    "device_authorizations": _closed("device_authorizations", "a sign-in of the developer surfaces"),
    "passkey_challenges": _closed("passkey_challenges", "a sign-in of the console"),
    # --- no wall ------------------------------------------------------------------------------------------
    "agent_backends": _none("the engines of the platform: no organisation, no project"),
    "assistant_installations": _none("an assistant is installed for the organisation, not for a project"),
    "assistant_tool_bindings": _none(
        "restrictions of an organisation's assistant: hiding one would open what it closes"
    ),
    "audit_chain_heads": _none("one sequence number and hash per chain"),
    "audit_checkpoints": _none("signed hashes of the journal, with no content of a row"),
    "audit_export_cursors": _none("where each export of the journal was, a number and a hash"),
    "github_app_registrations": _none("the platform's own applications at GitHub"),
    "hosted_builds": _none("an organisation's agent images, built from its agents' source"),
    "installation": _none("one row: what kind of deployment this is"),
    "model_catalogue": _none("the models an organisation offers, with their prices"),
    "model_providers": _none("the organisation's or the platform's providers of models"),
    "org_group_members": _none("who of the organisation is in its groups; an app's people are in none"),
    "org_groups": _none("the organisation's own groups of its people"),
    "org_plugin_approvals": _none("the organisation's requests and decisions about plugins"),
    "org_plugin_files": _none("the files of the organisation's plugins, the same for every customer"),
    "org_plugins": _none("the plugins the organisation installed, the same for every customer"),
    "org_saml_idps": _none("the organisation's identity provider"),
    "org_slug_aliases": _none("the organisation's former names"),
    "org_space_policies": _none("the organisation's limits on its members' own spaces"),
    "organizations": _none("the organisation's own settings"),
    "owner_tickets": _none("ids of one-time tickets and when they expire"),
    "retention_passes": _none("counts of what each cleaning pass of the platform deleted"),
    "runner_capacity_reports": _none("what each executor of the platform holds, in counts"),
    "saml_consumed_assertions": _none("ids of assertions already used"),
    "skill_versions": _none("the organisation's catalogue of skills, offered to every project"),
    "skills": _none("the organisation's catalogue of skills, offered to every project"),
    "temporal_data_keys": _none("an organisation's wrapped encryption keys"),
    "templates": _none("the platform's project templates, published by its administrator"),
    "usage_months": _none("an organisation's frozen counts of a month: numbers, no name of a project"),
}

#: Foreign keys from a walled table to a walled table that a write does not check, each with the reason.
UNCHECKED_REFERENCES: Final[Mapping[tuple[str, str], str]] = {
    ("a2a_push_configs", "api_token_id"): "the caller's token is often bound to no project",
    ("agent_credentials", "api_token_id"): "an agent's token is often bound to no project",
    ("agents", "forked_from_agent_id"): "a policy of `agents` cannot read `agents`",
    ("app_devices", "session_id"): "a session is its person's: a worker writes devices with no person",
    ("app_rollout_steps", "rollout_id"): "a pass is closed to every session limited to a project",
    ("artifact_grants", "head_id"): "`artifact_heads` reads the grants: a policy cannot read it back",
    ("org_connectors", "outpost_id"): "`outposts` is read through the connectors: it cannot be read back",
    ("outpost_calls", "outpost_id"): "the connector, which is checked, says which outpost",
    ("outpost_calls", "instance_id"): "an instance is seen only by a session that names its outpost",
    ("outpost_runs", "outpost_id"): "an outpost is seen through a connector, which a run needs none of",
    ("outpost_runs", "instance_id"): "an instance is seen only by a session that names its outpost",
    ("push_subscriptions", "session_id"): "a session is its person's: the sender updates rows without one",
    ("user_sessions", "passkey_id"): "the person's own passkey, on their own session",
    ("user_sessions", "reauth_passkey_id"): "the person's own passkey, on their own session",
}


def statements(table: str) -> list[str]:
    """The `CREATE POLICY` statements of `table`'s wall; none for a `none`."""
    wall = WALLS.get(table)
    if wall is None or wall.read is None:
        return []

    def holds(predicate: str | None) -> str:
        return f"({UNSET} OR ({predicate}))"

    create = f"CREATE POLICY {table}_project_wall"
    written = [f"{create} ON {table} AS RESTRICTIVE USING {holds(wall.read)} WITH CHECK {holds(wall.check)}"]
    if wall.change is not None:
        written.append(
            f"{create}_update ON {table} AS RESTRICTIVE FOR UPDATE "
            f"USING {holds(wall.change)} WITH CHECK {holds(wall.check)}"
        )
        written.append(f"{create}_delete ON {table} AS RESTRICTIVE FOR DELETE USING {holds(wall.change)}")
    return written
