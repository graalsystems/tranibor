# SPDX-License-Identifier: Apache-2.0
# ruff: noqa: S608 - the policies are composed from the names written in this module, never from input
"""The wall by project (S112-11, ADR 0393): what PostgreSQL lets a session limited to one project read and
write, table by table.

`db/session.py` sets `app.current_project` (`limit_to_project`); each table below has a
RESTRICTIVE policy `<table>_project_wall` that holds only while it is set: unset, nothing changes. The
policies of the organisation and of a person stay as they were, and both must pass.

Every table has a verdict: a session limited to a project writes
the rows of that project, a person's own, and the few tables of `WRITTEN_BY_AN_APP`. A new table gets a
verdict here, or `test_every_table_has_a_verdict` fails; it also needs a migration.
The migration holds its own copy of these policies and triggers, and `test_rls_postgres.py` compares the two.

The verdicts:

- `own`: the row's project is the stated one;
- `shared`: a definition of the organisation or of one project: the organisation's is read, never written;
- `rows`: a project or none: a row with none is the organisation's and is hidden;
- `through`: the project is the parent's: what the parent's own wall lets the session see;
- `named`: the project is named by the row's id, slug or name, not by a `project_id`;
- `person`: a person's own, whatever the project;
- `closed`: nothing is read or written;
- `appended`: written, never read;
- `read`: the organisation's or the platform's: read as before, never written;
- `trigger`: read as before, written by the database's own trigger only.

An INSERT or an UPDATE is also refused when a foreign key of the row leads to a row the session does not see
(`references`): a child of this project is never attached to the other one's parent. The same holds for an id
written as text, which no foreign key covers (`JUDGED`); those nobody checks are in `UNCHECKED_REFERENCES`.

A name unique in the organisation would tell, by the refusal of the key, what another project holds: what
holds one is not made under the wall (`inserts`) and is not renamed there (`FROZEN`, a trigger).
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

VERDICTS: Final = (
    "own",
    "shared",
    "rows",
    "through",
    "named",
    "person",
    "closed",
    "appended",
    "read",
    "trigger",
)


@dataclass(frozen=True, slots=True)
class Wall:
    verdict: str
    why: str
    #: What a row must meet to be read.
    read: str
    #: What a row written must meet.
    check: str
    #: What an existing row must meet to be updated or deleted, when that is narrower than `read`.
    change: str | None = None
    #: The columns that say which project the row is of.
    links: tuple[str, ...] = ()
    #: The foreign keys checked on a write, each with its table.
    references: tuple[tuple[str, str], ...] = ()
    #: Whether the organisation's own rows (of no project) are read.
    organisations_rows: bool = False
    #: The columns held as text that a write is checked on (`JUDGED`).
    judged: tuple[str, ...] = ()
    #: What a row must meet to be deleted, when nothing else says it.
    delete: str | None = None
    #: Whether a row is ever made under the wall.
    inserts: bool = True

    @property
    def reads_of(self) -> frozenset[str]:
        """Whose rows a session limited to `mine` reads: `mine`, the `org`anisation's, or nobody's."""
        if self.verdict in {"closed", "appended"}:
            return frozenset()
        if self.verdict in {"read", "trigger"}:
            return frozenset({"mine", "theirs", "org"})
        return frozenset({"mine", "org"} if self.organisations_rows else {"mine"})

    @property
    def writes_of(self) -> frozenset[str]:
        if self.verdict in {"closed", "appended", "read", "trigger"} or self.change == "false":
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


def _read(why: str) -> Wall:
    return Wall("read", why, read="true", check="false", change="false", organisations_rows=True)


def _chain_heads() -> Wall:
    """The journal's trigger moves a chain's head on each entry; a statement of the session's own does not
    (`pg_trigger_depth` is 0 there)."""
    inside = "pg_trigger_depth() > 0"
    return Wall(
        "trigger",
        "one sequence number and hash per chain, moved by the journal's trigger",
        read="true",
        check=inside,
        change=inside,
        delete="false",
        organisations_rows=True,
    )


def _slug_is(table: str, slug: str) -> str:
    """The stated project is the one of the row's organisation whose slug is `slug`."""
    return (
        f"EXISTS (SELECT 1 FROM projects p WHERE p.id = {PROJECT} "
        f"AND p.org_id = {table}.org_id AND p.slug = {slug})"
    )


def _memory_stores() -> Wall:
    """`projects` lists who an organisation's store is shared with: a list of slugs, which are customers'."""
    wall = _shared("memory_stores", why="a store of the organisation is read when it names no other project")
    only_this_one = (
        "memory_stores.projects::jsonb <@ coalesce((SELECT jsonb_build_array(p.slug) FROM projects p "
        f"WHERE p.id = {PROJECT}), '[]'::jsonb)"
    )
    return replace(
        wall,
        read=(
            f"memory_stores.project_id = {PROJECT} OR (memory_stores.project_id IS NULL AND {only_this_one})"
        ),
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
        # The cascade of a person's row ignores policies: it would take their grants in other projects.
        delete="false",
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
        # A session is ended by `revoked_at`; a deleted one would take the devices it holds with it.
        delete="false",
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


def _standing_acceptances() -> Wall:
    """Read, so that a work item accepted through one is still written under the wall. Never locked nor
    written: its ceiling counts the person's work items in every project, which such a session does not see,
    so nothing opened from an app is accepted in advance (`services/standing_acceptances.py` locks the row
    first)."""
    return _walled(
        "standing_acceptances",
        "shared",
        "a person gives one in the console, for one project or for all those they maintain",
        f"standing_acceptances.project_id IS NULL OR standing_acceptances.project_id = {PROJECT}",
        write="false",
        change="false",
        links=("project_id",),
        organisations_rows=True,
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

_DECLARED: Final[Mapping[str, Wall]] = {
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
    "work_item_responsibility": _own(
        "work_item_responsibility",
        ("work_item_id", "work_items"),
        ("agreement_id", "standing_acceptances"),
    ),
    "work_items": _own(
        "work_items",
        ("workflow_def_id", "workflow_defs"),
        ("policy_id", "policies"),
        ("responsible_agreement_id", "standing_acceptances"),
    ),
    "workflow_defs": _own("workflow_defs"),
    "write_batches": _own("write_batches", ("work_item_id", "work_items")),
    # --- the organisation's, or one project's -------------------------------------------------------------
    "agents": _shared("agents", why="an agent of the organisation is every project's to use"),
    "memory_stores": _memory_stores(),
    "model_profiles": _shared("model_profiles", why="a profile of the organisation is every project's"),
    "org_connectors": _shared("org_connectors", column="exclusive_project_id", why=_INSTALLATIONS),
    "scoped_skills": _shared("scoped_skills", why="a person's own skill follows them into any project"),
    "standing_acceptances": _standing_acceptances(),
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
    # --- the organisation's and the platform's: read, never written ---------------------------------------
    "agent_backends": _read("the engines of the platform: no organisation, no project"),
    "assistant_installations": _read("an assistant is installed for the organisation, not for a project"),
    "assistant_tool_bindings": _read(
        "restrictions of an organisation's assistant: hiding one would open what it closes"
    ),
    "audit_chain_heads": _chain_heads(),
    "audit_checkpoints": _read("signed hashes of the journal, with no content of a row"),
    "audit_export_cursors": _read("where each export of the journal was, a number and a hash"),
    "github_app_registrations": _read("the platform's own applications at GitHub"),
    "hosted_builds": _read("an organisation's agent images, built from its agents' source"),
    "installation": _read("one row: what kind of deployment this is"),
    "model_catalogue": _read("the models an organisation offers, with their prices"),
    "model_providers": _read("the organisation's or the platform's providers of models"),
    "org_group_members": _read("who of the organisation is in its groups; an app's people are in none"),
    "org_groups": _read("the organisation's own groups of its people"),
    "org_plugin_approvals": _read("the organisation's requests and decisions about plugins"),
    "org_plugin_files": _read("the files of the organisation's plugins, the same for every customer"),
    "org_plugins": _read("the plugins the organisation installed, the same for every customer"),
    "org_saml_idps": _read("the organisation's identity provider"),
    "org_slug_aliases": _read("the organisation's former names"),
    "org_space_policies": _read("the organisation's limits on its members' own spaces"),
    "organizations": _read("the organisation's own settings"),
    "owner_tickets": _read("ids of one-time tickets and when they expire"),
    "retention_passes": _read("counts of what each cleaning pass of the platform deleted"),
    "runner_capacity_reports": _read("what each executor of the platform holds, in counts"),
    "saml_consumed_assertions": _read("ids of assertions already used"),
    "skill_versions": _read("the organisation's catalogue of skills, offered to every project"),
    "skills": _read("the organisation's catalogue of skills, offered to every project"),
    "temporal_data_keys": _read("an organisation's wrapped encryption keys"),
    "templates": _read("the platform's project templates, published by its administrator"),
    "usage_months": _read("an organisation's frozen counts of a month: numbers, no name of a project"),
}


def _named_by(column: str, parent: str, prefix: str = "") -> str:
    """`column` is `prefix` followed by the id of a row of `parent` the session sees."""
    if not prefix:
        return f"EXISTS (SELECT 1 FROM {parent} p WHERE p.id = {column})"
    return (
        f"({column} LIKE '{prefix}%' AND EXISTS (SELECT 1 FROM {parent} p "
        f"WHERE p.id = substr({column}, {len(prefix) + 1})))"
    )


def _own_session(table: str, console: bool) -> str:
    """A session of the row's person, of the row's installation (or, when `console`, their console's). The
    session is read under its own wall, so only its person hangs a row on it."""
    of_this_app = f"s.app_installation_id = {table}.installation_id"
    if console:
        of_this_app = f"(s.app_installation_id IS NULL OR {of_this_app})"
    return (
        f"EXISTS (SELECT 1 FROM user_sessions s WHERE s.id = {table}.session_id "
        f"AND s.user_id = {table}.user_id AND {of_this_app})"
    )


#: The text columns that name a row of a project, with what a value written must meet. NULL always passes.
JUDGED: Final[Mapping[tuple[str, str], str]] = {
    ("actions", "run_id"): _named_by("actions.run_id", "runs"),
    ("agent_sessions", "scope_ref"): f"agent_sessions.scope_ref = {PROJECT} OR "
    + _named_by("agent_sessions.scope_ref", "work_items"),
    ("app_devices", "session_id"): _own_session("app_devices", console=False),
    ("artifact_schedules", "last_work_item_id"): _named_by(
        "artifact_schedules.last_work_item_id", "work_items"
    ),
    # A step's run, or who else wrote the revision (`services/artifacts.py`, `services/person_artifacts.py`).
    ("artifacts", "run_id"): " OR ".join(
        (
            _named_by("artifacts.run_id", "runs"),
            "artifacts.run_id LIKE 'person:%'",
            "artifacts.run_id LIKE 'task:%'",
            "artifacts.run_id LIKE 'interpreter:held:%'",
            _named_by("artifacts.run_id", "work_items", "a2a:"),
            _named_by("artifacts.run_id", "work_items", "work-item:"),
            _named_by("artifacts.run_id", "agent_sessions", "assistant:"),
            _named_by("artifacts.run_id", "agent_sessions"),
        )
    ),
    ("decision_records", "project_slug"): (
        "EXISTS (SELECT 1 FROM projects p WHERE p.slug = decision_records.project_slug)"
    ),
    ("event_proposals", "work_item_id"): _named_by("event_proposals.work_item_id", "work_items"),
    # A run's key, or a discussion's, a turn's or a code session's: each is read back by this value.
    ("gateway_keys", "run_id"): " OR ".join(
        (
            _named_by("gateway_keys.run_id", "runs"),
            "(gateway_keys.run_id LIKE 'turn:%' AND EXISTS (SELECT 1 FROM agent_sessions p "
            "WHERE p.id = split_part(gateway_keys.run_id, ':', 2)))",
            _named_by("gateway_keys.run_id", "agent_sessions", "session:"),
            _named_by("gateway_keys.run_id", "code_sessions", "code:"),
            "gateway_keys.run_id LIKE 'note:%'",  # a dictated note's own id, which names no row
        )
    ),
    ("hand_off_receipts", "run_id"): _named_by("hand_off_receipts.run_id", "runs"),
    ("human_requests", "spent_by"): _named_by("human_requests.spent_by", "actions"),
    ("outpost_calls", "action_id"): _named_by("outpost_calls.action_id", "actions"),
    ("outpost_calls", "run_id"): _named_by("outpost_calls.run_id", "runs"),
    ("outpost_runs", "conversation_id"): _named_by("outpost_runs.conversation_id", "agent_sessions"),
    ("outpost_runs", "project_slug"): (
        "EXISTS (SELECT 1 FROM projects p WHERE p.slug = outpost_runs.project_slug)"
    ),
    ("push_subscriptions", "session_id"): _own_session("push_subscriptions", console=True),
    ("run_capability_grants", "request_id"): _named_by("run_capability_grants.request_id", "human_requests"),
    ("write_batch_lines", "action_id"): _named_by("write_batch_lines.action_id", "actions"),
    ("write_batches", "run_id"): _named_by("write_batches.run_id", "runs"),
}


def _judge(table: str, wall: Wall) -> Wall:
    found = {column: condition for (name, column), condition in JUDGED.items() if name == table}
    if not found:
        return wall
    checks = [f"({table}.{column} IS NULL OR {condition})" for column, condition in found.items()]
    return replace(wall, check=" AND ".join([wall.check, *checks]), judged=tuple(found))


#: What holds a name unique in the organisation: never made under the wall.
_NEVER_MADE: Final = (
    "agents",
    "app_installations",
    "erased_projects",
    "knowledge_bases",
    "memory_stores",
    "org_connectors",
)
WALLS: Final[Mapping[str, Wall]] = {
    table: _judge(table, replace(wall, inserts=False) if table in _NEVER_MADE else wall)
    for table, wall in _DECLARED.items()
}

#: The names unique in the organisation, not changed under the wall (a trigger, `frozen`).
FROZEN: Final[Mapping[str, tuple[str, ...]]] = {
    "agents": ("slug",),
    "app_installations": ("slug", "request_key"),
    "erased_projects": ("slug",),
    "knowledge_bases": ("slug",),
    "memory_stores": ("slug", "owner_key"),
    "org_connectors": ("name",),
    "projects": ("slug",),
}

#: What a session limited to a project writes beside the rows of its project: each with the stories of S112
#: whose routes need it. Every other table of the organisation or the platform is read only; a story that
#: needs a write there does it outside the wall, or changes this list and the migration.
WRITTEN_BY_AN_APP: Final[Mapping[str, str]] = {
    "audit_log": "every act of an app is journaled (S112-23, 26, 27, 33, 45, 46, 51, 52, 64, 67)",
    "audit_chain_heads": "the journal's trigger moves the head with each entry (S112-26 and after)",
    "object_deletions": "a file replaced or expired queues its key (S112-26 uploads, S112-45)",
    "personal_notices": "a notice is queued for somebody else (S112-27, S112-52)",
    "users": "a person changes their own row, never deletes it (S112-23, S112-67)",
    "user_sessions": "signing out and ending a session, by `revoked_at` (S112-22)",
}

#: Ids and names held as text, or foreign keys, that a write does not check, each with the reason.
UNCHECKED_REFERENCES: Final[Mapping[tuple[str, str], str]] = {
    ("a2a_push_configs", "api_token_id"): "the caller's token is often bound to no project",
    ("agent_credentials", "api_token_id"): "an agent's token is often bound to no project",
    ("agents", "forked_from_agent_id"): "a policy of `agents` cannot read `agents`",
    ("app_rollout_steps", "rollout_id"): "a pass is closed to every session limited to a project",
    ("artifact_grants", "head_id"): "`artifact_heads` reads the grants: a policy cannot read it back",
    ("org_connectors", "outpost_id"): "`outposts` is read through the connectors: it cannot be read back",
    ("outpost_calls", "outpost_id"): "the connector, which is checked, says which outpost",
    ("outpost_calls", "instance_id"): "an instance is seen only by a session that names its outpost",
    ("outpost_runs", "outpost_id"): "an outpost is seen through a connector, which a run needs none of",
    ("outpost_runs", "instance_id"): "an instance is seen only by a session that names its outpost",
    ("user_sessions", "passkey_id"): "the person's own passkey, on their own session",
    ("user_sessions", "reauth_passkey_id"): "the person's own passkey, on their own session",
    # Keys of the organisation's assistants and of persons' own rows.
    ("agent_sessions", "installation_id"): "an assistant is installed for the organisation, not a project",
    ("artifact_heads", "installation_id"): "an assistant is installed for the organisation, not a project",
    ("tool_offers", "installation_id"): "an assistant is installed for the organisation, not a project",
    ("cost_ledger", "installation_id"): "an assistant is installed for the organisation, not a project",
    ("artifact_heads", "source_subscription_id"): "a task subscription is a person's, of no project",
    ("artifact_heads", "taken_offer_id"): "`tool_offers` reads `artifact_heads`: it cannot be read back",
    ("agent_sessions", "gateway_key_id"): "a key is revoked and purged while its holder is still written; "
    "its id is random and no walled read shows another project's",
    ("code_sessions", "gateway_key_id"): "a key is purged while its holder is still written",
    ("runs", "gateway_key_id"): "a key is purged while its run is still written",
    ("code_sessions", "mcp_token_id"): "the person's own token, bound to the project by what mints it",
    ("user_sessions", "runner_enrolment_id"): "enrolments are closed to a walled session",
    ("a2a_push_configs", "config_id"): "the caller's own name for the config, of one work item",
    ("a2a_push_configs", "cursor_event_id"): "an event is purged with age; read only to be compared",
    # Labels, and the ids of people and of what is outside the database.
    ("actions", "origin"): "who prepared the action, a label",
    ("agent_sessions", "origin"): "where the conversation began, a label",
    ("cost_ledger", "origin"): "what a line's call came from, attribution only",
    ("knowledge_documents", "origin"): "written here or copied from a plugin, a label",
    ("workflow_defs", "origin"): "the catalogue entry a workflow was adopted from",
    ("projects", "app_person_id"): "a person, written from the caller at installation and never again",
    ("projects", "template_ref"): "the name of the template the project was made from",
    ("decision_records", "transition_id"): "a step of the workflow, by its name",
    ("human_requests", "transition_id"): "a step of the workflow, by its name",
    ("runs", "transition_id"): "a step of the workflow, by its name",
    ("runs", "executor_ref"): "the executor's own name for the run, written by the orchestrator",
    ("agent_sessions", "user_id"): "a person, who is of no project",
    ("conversation_actions", "user_id"): "a person, who is of no project",
    ("conversation_feedback", "user_id"): "a person, who is of no project",
    ("conversation_interfaces", "user_id"): "a person, who is of no project",
    ("cost_ledger", "user_id"): "a person, who is of no project",
    ("automation_grants", "user_ids"): "persons, on a grant a walled session never writes",
    ("artifact_grants", "subject"): "a person or a group, on the person's own artifact",
    ("knowledge_grants", "subject"): "a person or a group, not a row of a project",
    ("connected_accounts", "subject"): "the person's own name in another system",
    ("agent_credentials", "client_id"): "the client's own name, in another system",
    ("app_installations", "reference"): "a partner's number for a customer; the row is not made here",
    ("memory_facts", "external_id"): "the id a memory service gave the fact",
    ("gateway_keys", "key_id"): "the key's own id in the gateway",
    ("org_secrets", "kek_id"): "which key sealed the value",
    ("outpost_calls", "arguments_kek_id"): "which key sealed the value",
    ("outpost_calls", "answer_key_kek_id"): "which key sealed the value",
    ("outpost_calls", "answer_key"): "a public key",
    ("outpost_instances", "signing_key"): "a public key",
    ("outpost_instances", "sealing_key"): "a public key",
    ("outpost_runs", "work_item_key"): "a key, read within the checked `project_slug`",
    # Text that shows or deduplicates, and is not followed to another row.
    ("agent_sessions", "agent_slug"): "a name, resolved again in the session's own project",
    ("conversation_feedback", "agent_slug"): "a name, shown",
    ("cost_ledger", "agent_slug"): "a name, grouped on",
    ("artifacts", "agent_slug"): "a name, shown",
    ("memory_facts", "agent_slug"): "a name, shown",
    ("network_decisions", "agent_slug"): "a name, shown",
    ("runs", "agent_slug"): "a name, resolved again in the run's own project",
    ("agents", "forked_from_slug"): "a name, shown",
    ("app_installations", "request_key"): "the caller's idempotency key; the row is not made under the wall",
    ("app_requests", "key"): "the caller's idempotency key, unique per installation and person",
    ("app_phone_messages", "effect_key"): "composed by the server from the action's own effect",
    ("action_effects", "key"): "composed by the server from its own action",
    ("write_batch_lines", "key"): "a line's own key in its batch",
    ("write_batch_lines", "action_key"): "composed by the server from its own batch",
    ("knowledge_conflicts", "key"): "composed by the server from two documents of one base",
    ("knowledge_conflicts", "subject"): "what two documents disagree on, shown",
    ("memory_facts", "subject"): "what a fact is about, searched in its own store",
    ("memory_stores", "subject_key"): "a person's subject; the row is not made under the wall",
    ("memory_stores", "owner_key"): "frozen, and the row is not made under the wall",
    ("memory_stores", "projects"): "who the organisation shares it with: a walled session never writes it",
    ("knowledge_bases", "projects"): "who the base is shared with: read with a base of this project only",
    ("events", "subject"): "a label of an event, shown",
    ("budget_alerts", "period_key"): "a date written as text",
    ("artifact_records", "record_id"): "the record's own id, chosen by the page that writes it",
    ("decision_records", "work_item_key"): "a label beside the checked `work_item_id`",
    ("received_events", "work_item_key"): "a label beside the checked `work_item_id`",
    ("received_events", "delivery_id"): "the sender's id of a delivery, of this project's rows",
    ("work_item_messages", "source_id"): "the sender's id of a delivery, unique per project",
    ("work_items", "app_person_id"): "a person, written by the platform from the caller's own gesture",
    ("work_items", "tracker_key"): "the work item's own key, unique per project",
    ("work_items", "temporal_wf_id"): "composed by the server from the row's own project and key",
    ("actions", "temporal_wf_id"): "composed by the server from the action's own id",
    ("place_notices", "reference"): "the server's own row id, of the notice's project",
    ("push_deliveries", "reference"): "the server's own, per subscription",
    ("personal_notices", "reference"): "read by its person only",
    ("deployments", "cd_ref"): "a name in the delivery system",
    # Addresses of secrets and files: written by the server, never taken from a client of an app.
    ("connectors", "secret_ref"): "chosen by the server or an administrator, never by an app's route",
    ("connectors", "secret_refs"): "chosen by the server or an administrator, never by an app's route",
    ("org_connectors", "secret_refs"): "chosen by an administrator, never by an app's route",
    ("app_exports", "storage_key"): "composed by the server from the row's own ids",
    ("app_uploads", "storage_key"): "composed by the server from the row's own ids",
    ("artifacts", "storage_key"): "composed by the server from the holder's own ids",
    ("knowledge_documents", "object_key"): "composed by the server from the document's own ids",
    ("knowledge_documents", "source_ref"): "where a source of this base read it",
    # A person's own rows: nobody else reads where they point.
    ("assistant_reads", "conversation_id"): "a person's own row, read by that person",
    ("assistant_reads", "work_item_key"): "a person's own row, read by that person",
    ("assistant_reads", "subject_key"): "a person's own row, read by that person",
    ("assistant_reads", "delegation_id"): "a person's own row, read by that person",
    ("chat_events", "event_id"): "a person's own row, read by that person",
    ("chat_events", "rule_id"): "a person's own row, read by that person",
    ("connected_accounts", "secret_ref"): "the person's own secret",
    ("delegations", "secret_ref"): "the person's own secret",
    ("event_proposals", "event_id"): "the sender's id of an event, of the person's own rule",
    ("event_proposals", "rule_id"): "the person's own rule",
    ("lent_accounts", "project_ids"): "the person's own choice of projects, read for that person",
    ("lent_accounts", "check_id"): "the person's own check",
    ("linked_accounts", "external_id"): "the person's own id in another system",
    ("passkeys", "credential_id"): "the person's own credential",
    ("passkeys", "rp_id"): "an address of the platform",
    ("task_events", "event_id"): "a person's own row, read by that person",
    ("task_events", "work_item_key"): "a person's own row, read by that person",
    ("task_subscriptions", "delegation_id"): "the person's own delegation",
}


def statements(table: str) -> list[str]:
    """The `CREATE POLICY` statements of `table`'s wall."""
    wall = WALLS.get(table)
    if wall is None:
        return []

    def holds(predicate: str) -> str:
        return f"({UNSET} OR ({predicate}))"

    create = f"CREATE POLICY {table}_project_wall"
    written = [f"{create} ON {table} AS RESTRICTIVE USING {holds(wall.read)} WITH CHECK {holds(wall.check)}"]
    if wall.change is not None:
        written.append(
            f"{create}_update ON {table} AS RESTRICTIVE FOR UPDATE "
            f"USING {holds(wall.change)} WITH CHECK {holds(wall.check)}"
        )
    delete = wall.delete or wall.change
    if delete is not None:
        written.append(f"{create}_delete ON {table} AS RESTRICTIVE FOR DELETE USING {holds(delete)}")
    if not wall.inserts:
        written.append(f"{create}_insert ON {table} AS RESTRICTIVE FOR INSERT WITH CHECK {holds('false')}")
    return written


#: The function of the triggers that keep a name under the wall (`FROZEN`).
FREEZE: Final = "tranibor_project_wall_frozen"


def frozen(table: str) -> str:
    """The `CREATE TRIGGER` statement that refuses a change of `table`'s frozen names under the wall."""
    columns = FROZEN[table]
    changed = " OR ".join(f"OLD.{column} IS DISTINCT FROM NEW.{column}" for column in columns)
    return (
        f"CREATE TRIGGER {table}_project_wall_frozen BEFORE UPDATE OF {', '.join(columns)} ON {table} "
        f"FOR EACH ROW WHEN ({changed}) EXECUTE FUNCTION {FREEZE}()"
    )
