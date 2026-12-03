"""One test per readiness item and state (S40-06): pure functions over `Facts`, no database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from tranibor_adapters.executor.aca import AcaExecutor
from tranibor_adapters.executor.agent_sandbox import runtime_class_refusal
from tranibor_adapters.executor.tekton import TektonExecutor
from tranibor_api.services.readiness import (
    ConnectorFact,
    Facts,
    ObjectStoreFact,
    RuntimeFact,
    TemplateWorkflowFact,
    evaluate,
    isolation_fact,
    item_agent_isolation,
    item_backend,
    item_budgets,
    item_connector_secrets,
    item_connectors,
    item_first_work_item,
    item_github_app,
    item_mcp_gateway,
    item_models,
    item_notifications,
    item_object_store,
    item_people,
    item_provisioned,
    item_runtime_class,
    item_stale_tests,
    item_tools,
    item_workflow,
    item_workflow_catalogue,
    item_workflow_template,
    runtime_fact,
)
from tranibor_contracts import Policy, ProjectConfig
from tranibor_core.agent_isolation import agent_isolation_refusal, unisolated_agent_refusal

NOW = datetime(2026, 10, 16, 12, 0, tzinfo=UTC)


def facts(**changes: Any) -> Facts:
    config = changes.pop("config", None) or ProjectConfig.model_validate({"slug": "dev", "org": "northwind"})
    base: dict[str, Any] = {
        "slug": "dev",
        "status": "active",
        "provision_failure": None,
        "config": config,
        "workflows": ("dev-simple",),
        "default_workflow": "dev-simple",
        "requirements": (),
        "connectors": {},
        "provided": frozenset({"runtime", "gateway", "memory", "tracker"}),
        "now": NOW,
    }
    return Facts(**{**base, **changes})


def connector(kind: str, type_: str = "argocd", status: str = "ok", **changes: Any) -> ConnectorFact:
    fields: dict[str, Any] = {
        "kind": kind,
        "type": type_,
        "status": status,
        "last_check_at": NOW - timedelta(hours=1),
        "last_error": None,
        "config": {},
    }
    return ConnectorFact(**{**fields, **changes})


def states(items: list[Any]) -> dict[str, str]:
    return {i.id: i.state for i in items}


# ── provisioning, workflow ──


def test_a_draft_project_is_to_do_and_names_the_failing_step() -> None:
    (item,) = item_provisioned(facts(status="draft", provision_failure="argocd.wait_synced: timeout"))
    assert item.state == "todo" and "argocd.wait_synced: timeout" in item.detail
    assert item_provisioned(facts())[0].state == "done"
    assert item_provisioned(facts(status="provisioning"))[0].state == "todo"


def test_an_inactive_project_points_at_the_gesture_that_activates_it() -> None:
    (draft,) = item_provisioned(facts(status="draft"))
    assert draft.fix.href == "/p/dev/settings#general" and "activate it" in draft.detail
    (suspended,) = item_provisioned(facts(status="suspended"))
    assert "resume it" in suspended.detail


def test_no_active_workflow_is_to_do_and_no_default_is_to_check() -> None:
    assert item_workflow(facts(workflows=(), default_workflow=None))[0].state == "todo"
    assert item_workflow(facts(default_workflow=None))[0].state == "check"
    assert item_workflow(facts())[0].state == "done"


# ── connectors ──


def test_a_demo_cd_is_to_check_not_done() -> None:
    f = facts(
        requirements=(("cd", ("a release train needs it",)),), connectors={"cd": connector("cd", "demo")}
    )
    assert states(item_connectors(f)) == {"connector-cd": "check"}


def test_a_required_cd_without_connector_is_to_do() -> None:
    """The client-side list said "done" for any capability with a default type, a fake included."""
    f = facts(requirements=(("cd", ("a release train needs it",)),))
    (item,) = item_connectors(f)
    assert item.state == "todo" and item.fix.by == "project_owner"


def test_runtime_provided_by_the_deployment_is_done() -> None:
    f = facts(requirements=(("runtime", ("agents run somewhere",)),))
    (item,) = item_connectors(f)
    assert item.state == "done" and item.fix.by == "platform_operator"
    assert "provided by the platform" in item.detail


def test_a_connector_is_done_when_its_last_test_passed_to_check_when_never_tested_to_do_when_failed() -> None:
    required = (("scm", ("an agent works in a repository",)),)
    ok = facts(requirements=required, connectors={"scm": connector("scm", "github", "ok")})
    never = facts(requirements=required, connectors={"scm": connector("scm", "github", "unknown")})
    broken = facts(
        requirements=required,
        connectors={"scm": connector("scm", "github", "error", last_error="403 Resource not accessible")},
    )
    assert item_connectors(ok)[0].state == "done"
    assert item_connectors(never)[0].state == "check"
    failed = item_connectors(broken)[0]
    assert failed.state == "todo" and "403 Resource not accessible" in failed.detail


def test_a_missing_secret_is_to_do_and_a_set_one_is_done() -> None:
    missing = connector("notify", "slack", secrets_expected=("bot_token",))
    present = connector(
        "notify", "slack", secrets_expected=("bot_token",), secrets_set=frozenset({"bot_token"})
    )
    assert states(item_connector_secrets(facts(connectors={"notify": missing}))) == {
        "connector-notify-secrets": "todo"
    }
    assert states(item_connector_secrets(facts(connectors={"notify": present}))) == {
        "connector-notify-secrets": "done"
    }
    assert item_connector_secrets(facts(connectors={"scm": connector("scm", "github")})) == []


def test_a_required_gateway_lists_the_direct_mcp_connectors() -> None:
    items = item_mcp_gateway(facts(mcp_gateway_mode="required", direct_mcp_connectors=("crm", "wiki")))
    [item] = items
    assert (item.id, item.section, item.state) == ("mcp_gateway", "connections", "todo")
    assert "crm" in item.detail and "wiki" in item.detail
    assert item.fix.href == "/connectors/installed" and item.fix.by == "org_admin"
    assert states(item_mcp_gateway(facts(mcp_gateway_mode="required"))) == {"mcp_gateway": "done"}


def test_an_off_gateway_is_a_check() -> None:
    assert states(item_mcp_gateway(facts(mcp_gateway_mode="off"))) == {"mcp_gateway": "check"}


def test_no_gateway_no_item() -> None:
    assert item_mcp_gateway(facts(direct_mcp_connectors=("crm",))) == []
    assert "mcp_gateway" not in states(evaluate(facts()).items)


def test_stale_test_is_to_check() -> None:
    old = connector("scm", "github", last_check_at=NOW - timedelta(days=8))
    fresh = connector("cd", "argocd", last_check_at=NOW - timedelta(days=6))
    broken = connector("ci", "tekton", "error", last_check_at=NOW - timedelta(days=30))
    got = states(item_stale_tests(facts(connectors={"scm": old, "cd": fresh, "ci": broken})))
    assert got == {"connector-scm-stale": "check"}, (
        "only a passing test that is old; a failing one is already to do"
    )


def test_a_github_owner_without_a_claimed_installation_is_to_do() -> None:
    owners = (("scm", "stranger", False), ("tracker", "northwind", True))
    got = states(item_github_app(facts(github_app=True, github_owners=owners)))
    assert got == {"github-app-scm": "todo", "github-app-tracker": "done"}
    assert states(item_github_app(facts(github_app=False, github_owners=owners))) == {
        "github-app-scm": "not_needed",
        "github-app-tracker": "not_needed",
    }


# ── repository, backend, models, budgets ──


def test_a_backend_the_deployment_does_not_enable_is_to_do() -> None:
    config = ProjectConfig.model_validate(
        {"slug": "dev", "org": "northwind", "agent": {"default_backend": "opencode"}}
    )
    assert item_backend(facts(config=config, usable_backends=frozenset({"claude-code"})))[0].state == "todo"
    assert item_backend(facts(config=config, usable_backends=frozenset({"opencode"})))[0].state == "done"


def test_an_unresolvable_profile_is_to_do() -> None:
    assert item_models(facts(profiles_used=2, profiles_unknown=("creative",)))[0].state == "todo"


def test_an_unproven_pairing_is_to_check_unless_unvalidated_is_allowed() -> None:
    f = facts(profiles_used=1, profiles_unvalidated=("standard",))
    assert item_models(f)[0].state == "check"
    allowed = ProjectConfig.model_validate(
        {"slug": "dev", "org": "northwind", "models": {"allow_unvalidated": True}}
    )
    assert (
        item_models(facts(profiles_used=1, profiles_unvalidated=("standard",), config=allowed))[0].state
        == "done"
    )
    assert item_models(facts())[0].state == "not_needed", "no workflow names a profile"
    assert item_models(facts(profiles_used=1))[0].state == "done"


def test_budgets_are_checked_until_both_are_set() -> None:
    assert item_budgets(facts())[0].state == "check"
    assert item_budgets(facts(ticket_budget_set=True))[0].state == "check"
    assert item_budgets(facts(ticket_budget_set=True, daily_budget_set=True))[0].state == "done"


# ── people, notifications, tools, first item ──


def test_an_unknown_human_group_is_to_check() -> None:
    got = states(item_people(facts(has_owner=True, unknown_groups=("release-captains",))))
    assert got == {"people-owner": "done", "people-group-release-captains": "check"}
    group = item_people(facts(has_owner=True, unknown_groups=("pm",)))[1]
    assert group.fix.by == "external", "an identity provider's group is not ours to create"


def test_a_release_train_without_a_captain_is_to_do() -> None:
    assert states(item_people(facts(has_owner=True, has_release_train=True))) == {
        "people-owner": "done",
        "people-release-captain": "todo",
    }
    assert "people-release-captain" not in states(item_people(facts(has_owner=True))), "no train, no captain"
    assert item_people(facts())[0].state == "todo", "nobody owns the project"


def test_a_train_without_notify_is_to_do() -> None:
    (item,) = item_notifications(facts(has_release_train=True))
    assert item.state == "todo" and item.section == "notifications"


def test_announcements_without_a_train_are_only_to_check() -> None:
    assert item_notifications(facts(announces=True))[0].state == "check"
    assert item_notifications(facts())[0].state == "not_needed"


def test_a_notify_connector_without_a_channel_is_to_do_then_done_with_one() -> None:
    slack = connector("notify", "slack", "ok")
    assert item_notifications(facts(has_release_train=True, connectors={"notify": slack}))[0].state == "todo"
    with_channel = ProjectConfig.model_validate(
        {"slug": "dev", "org": "northwind", "notify": {"slack_channel": "#choregos"}}
    )
    got = item_notifications(facts(has_release_train=True, connectors={"notify": slack}, config=with_channel))
    assert got[0].state == "done"
    untested = connector("notify", "slack", "unknown")
    got = item_notifications(
        facts(has_release_train=True, connectors={"notify": untested}, config=with_channel)
    )
    assert got[0].state == "check"


def test_tools_are_informational_never_to_do() -> None:
    assert item_tools(facts())[0].state == "done"
    opened = ProjectConfig.model_validate({"slug": "dev", "org": "northwind", "tools": ["*"]})
    assert "whole catalogue" in item_tools(facts(config=opened))[0].detail


def test_a_first_request_is_checked_until_one_is_filed() -> None:
    assert item_first_work_item(facts())[0].state == "check"
    assert item_first_work_item(facts(work_items=3))[0].state == "done"


# ── the whole ──


def test_ready_means_no_item_is_to_do_and_the_summary_counts_the_states() -> None:
    ok = facts(has_owner=True, work_items=1, ticket_budget_set=True, daily_budget_set=True)
    result = evaluate(ok)
    assert result.ready is True and result.summary.todo == 0
    assert result.summary.done + result.summary.check == len(
        [i for i in result.items if i.state != "not_needed"]
    )
    broken = evaluate(facts(status="draft", has_owner=True))
    assert broken.ready is False and broken.summary.todo == 1
    assert all(
        i.fix.by in {"project_owner", "org_admin", "platform_operator", "external"} for i in broken.items
    )
    assert len({i.id for i in broken.items}) == len(broken.items), "item ids are unique"


# ── object store (S38-13c) ──


def test_a_workflow_with_no_file_output_asks_nothing_of_the_object_store() -> None:
    assert item_object_store(facts()) == []


def test_a_file_output_and_a_store_that_fails_its_probe_is_to_do_naming_the_cause() -> None:
    failed = ObjectStoreFact(error="object store https://s3.example: the store refused the credentials")
    (item,) = item_object_store(facts(file_outputs=("bars", "report"), object_store=failed))
    assert item.state == "todo" and item.fix.by == "platform_operator"
    assert "`bars`" in item.detail and "refused the credentials" in item.detail


def test_a_file_output_and_a_store_that_answers_is_done() -> None:
    (item,) = item_object_store(facts(file_outputs=("bars",), object_store=ObjectStoreFact()))
    assert item.state == "done"


# ── warm pool runtime (S38-13d) ──


def _policy(runtime: str) -> Policy:
    return Policy.model_validate({"metadata": {"name": "p", "version": "1"}, "sandbox": {"runtime": runtime}})


@pytest.fixture
def real_deployment(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("TRANIBOR_FAKES", "0")
    monkeypatch.setenv("TRANIBOR_EXECUTOR_KIND", "agent_sandbox")
    monkeypatch.delenv("TRANIBOR_RUNNER_RUNTIME_CLASS", raising=False)
    monkeypatch.delenv("TRANIBOR_SANDBOX_WARM_POOL", raising=False)
    return monkeypatch


def test_the_executor_and_the_readiness_item_share_one_comparison() -> None:
    assert runtime_class_refusal("gvisor", "gvisor", "pool") is None
    assert runtime_class_refusal(None, "gvisor", "pool") is None
    message = runtime_class_refusal("gvisor", "", "pool")
    assert message is not None and "`gvisor`" in message and "cluster default" in message
    assert "runner.runtimeClass" in message


def test_a_gvisor_policy_on_a_pool_with_the_cluster_default_is_to_do(
    real_deployment: pytest.MonkeyPatch,
) -> None:
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", "")
    fact = runtime_fact({}, _policy("gvisor"))
    assert fact is not None and fact.refusal is not None
    (item,) = item_runtime_class(facts(runtime=fact))
    assert item.state == "todo" and item.fix.by == "platform_operator"
    for wanted in (
        "sandbox.runtime: gvisor",
        "tranibor-runner",  # the warm pool, renamed in 0.30.0 (ADR 0226, R9b)
        "the cluster default",
        "runner.runtimeClass",
    ):
        assert wanted in item.detail
    assert evaluate(facts(runtime=fact)).ready is False


def test_a_gvisor_policy_on_a_gvisor_pool_is_done(real_deployment: pytest.MonkeyPatch) -> None:
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", "gvisor")
    (item,) = item_runtime_class(facts(runtime=runtime_fact({}, _policy("gvisor"))))
    assert item.state == "done"


def test_nothing_is_judged_when_it_cannot_be_judged(real_deployment: pytest.MonkeyPatch) -> None:
    """No false alarm: a policy that asks nothing, an executor that is not the warm pool, fakes,
    and a deployment that never said which RuntimeClass its pool runs."""
    gvisor, default = _policy("gvisor"), _policy("default")
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", "")
    assert runtime_fact({}, default) is None
    real_deployment.setenv("TRANIBOR_EXECUTOR_KIND", "k8s_job")
    assert runtime_fact({}, gvisor) is None, "a Job sets runtimeClassName per run"
    real_deployment.setenv("TRANIBOR_EXECUTOR_KIND", "agent_sandbox")
    job = connector("runtime", "k8s_job")
    assert runtime_fact({"runtime": job}, gvisor) is None, "the project's own runtime connector decides"
    real_deployment.setenv("TRANIBOR_FAKES", "1")
    assert runtime_fact({}, gvisor) is None
    real_deployment.setenv("TRANIBOR_FAKES", "0")
    real_deployment.delenv("TRANIBOR_RUNNER_RUNTIME_CLASS")
    assert runtime_fact({}, gvisor) is None, "unknown pool runtime: no judgment"
    assert item_runtime_class(facts()) == []


def test_a_sandbox_connector_with_its_own_runtime_class_is_judged_on_it(
    real_deployment: pytest.MonkeyPatch,
) -> None:
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", "")
    pool = connector("runtime", "agent_sandbox", config={"runtime_class": "gvisor", "warm_pool": "mine"})
    fact = runtime_fact({"runtime": pool}, _policy("gvisor"))
    assert fact == RuntimeFact("gvisor", None)


@pytest.mark.parametrize("executor", ["k8s_job", "tekton"])
@pytest.mark.parametrize("deployment", ["kata-vm-isolation", "runc"])
def test_a_gvisor_policy_on_a_job_executor_without_gvisor_is_to_do(
    real_deployment: pytest.MonkeyPatch, executor: str, deployment: str
) -> None:
    """Finding #2349: a Job or a PipelineRun names the class per run, and a `gvisor` policy on AKS (Kata) or
    EKS (runc) is refused at the run's start; the readiness says it before the first run."""
    real_deployment.setenv("TRANIBOR_EXECUTOR_KIND", executor)
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", deployment)
    fact = runtime_fact({}, _policy("gvisor"))
    assert fact is not None and fact.refusal is not None and fact.executor == executor
    (item,) = item_runtime_class(facts(runtime=fact))
    assert item.state == "todo" and item.fix.by == "platform_operator"
    assert item.title == "Agent pods run the policy's runtime"
    for wanted in (
        f"`{executor}`",
        "sandbox.runtime: gvisor",
        f"`{deployment}`",
        "global.runner.runtimeClass",
    ):
        assert wanted in item.detail, item.detail
    assert evaluate(facts(runtime=fact)).ready is False
    connector_runtime = runtime_fact({"runtime": connector("runtime", executor)}, _policy("gvisor"))
    assert connector_runtime == fact, "the project's own runtime connector is judged the same way"


@pytest.mark.parametrize("executor", ["k8s_job", "tekton"])
def test_a_policy_its_job_executor_can_honour_is_done_naming_the_class(
    real_deployment: pytest.MonkeyPatch, executor: str
) -> None:
    real_deployment.setenv("TRANIBOR_EXECUTOR_KIND", executor)
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", "kata-vm-isolation")
    (item,) = item_runtime_class(facts(runtime=runtime_fact({}, _policy("kata"))))
    assert item.state == "done" and "`kata-vm-isolation`" in item.detail
    if executor == "k8s_job":  # Tekton does not run under gVisor (#2361): the test below
        real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", "gvisor")
        (item,) = item_runtime_class(facts(runtime=runtime_fact({}, _policy("gvisor"))))
        assert item.state == "done" and "`gvisor`" in item.detail
        fact = runtime_fact({}, _policy("kata"))
        assert fact is not None and fact.refusal is not None and "sandbox.runtime: kata" in fact.refusal


@pytest.mark.parametrize(
    ("deployment", "policy"),
    [("gvisor", "default"), ("runsc", "default"), ("gvisor", "gvisor"), ("", "gvisor"), (None, "gvisor")],
)
def test_tekton_whose_pods_would_run_under_gvisor_is_to_do(
    real_deployment: pytest.MonkeyPatch, deployment: str | None, policy: str
) -> None:
    """#2361: every step of Tekton's agent stage fails under gVisor, whether the deployment names the class
    or a `gvisor` policy makes the pod name it; the readiness says so before the first run."""
    real_deployment.setenv("TRANIBOR_EXECUTOR_KIND", "tekton")
    if deployment is not None:
        real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", deployment)
    fact = runtime_fact({}, _policy(policy))
    assert fact is not None and fact.refusal is not None and fact.executor == "tekton"
    (item,) = item_runtime_class(facts(runtime=fact))
    assert item.state == "todo" and item.fix.by == "platform_operator"
    for wanted in ("`tekton`", "#2361", "runc or Kata"):
        assert wanted in item.detail, item.detail
    assert evaluate(facts(runtime=fact)).ready is False


@pytest.mark.parametrize("deployment", ["", "kata-vm-isolation", "runc"])
def test_tekton_under_runc_or_kata_with_no_policy_runtime_is_not_judged(
    real_deployment: pytest.MonkeyPatch, deployment: str
) -> None:
    real_deployment.setenv("TRANIBOR_EXECUTOR_KIND", "tekton")
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", deployment)
    assert runtime_fact({}, _policy("default")) is None


def test_a_kata_policy_on_a_warm_pool_of_the_cluster_default_is_to_do(
    real_deployment: pytest.MonkeyPatch,
) -> None:
    """The run names `kata` (#2349) and a sandbox cannot change runtime once made."""
    real_deployment.setenv("TRANIBOR_RUNNER_RUNTIME_CLASS", "")
    fact = runtime_fact({}, _policy("kata"))
    assert fact is not None and fact.refusal is not None and "`kata`" in fact.refusal


def _campaign(stored: str, shipped: str) -> TemplateWorkflowFact:
    return TemplateWorkflowFact("campaign", 1, stored, shipped, "./workflows/campaign.yaml")


def test_a_workflow_that_differs_from_what_its_template_ships_now_is_to_check_naming_both() -> None:
    old, new = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    f = facts(template="investment-research@0.1.0", template_workflows=(_campaign(old, new),))
    (item,) = item_workflow_template(f)
    assert item.id == "workflow-template" and item.state == "check" and item.fix.by == "project_owner"
    assert "`campaign` v1" in item.detail and "`./workflows/campaign.yaml`" in item.detail
    assert "a" * 12 in item.detail and "b" * 12 in item.detail
    assert "tranibor workflow push" in item.detail and "source: template" in item.detail
    assert item.fix.href == "/p/dev/workflows"


def test_a_workflow_equal_to_what_its_template_ships_is_done() -> None:
    same = "sha256:" + "c" * 64
    (item,) = item_workflow_template(
        facts(template="investment-research", template_workflows=(_campaign(same, same),))
    )
    assert item.state == "done" and "`campaign`" in item.detail


def test_no_template_or_no_workflow_it_still_ships_asks_nothing() -> None:
    assert item_workflow_template(facts()) == []
    assert item_workflow_template(facts(template="investment-research")) == []


def test_an_adopted_workflow_behind_its_catalogue_entry_is_to_check() -> None:
    assert item_workflow_catalogue(facts()) == [], "nothing adopted: nothing said"
    (current,) = item_workflow_catalogue(facts(adopted=(("requests", "core/default-request@1", 1),)))
    assert current.state == "done"
    (behind,) = item_workflow_catalogue(facts(adopted=(("requests", "core/default-request@1", 2),)))
    assert behind.state == "check" and "version 2 is offered" in behind.detail
    assert behind.fix.href == "/p/dev/workflows/library"
    (gone,) = item_workflow_catalogue(facts(adopted=(("ghostly", "org/ghostly@1", None),)))
    assert gone.state == "check" and "no longer offers" in gone.detail


# ADR 0146 §9 (S65-04d): the agent's own container ─────────────────────────────────────────


@pytest.fixture
def isolated(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("TRANIBOR_FAKES", "0")
    monkeypatch.setenv("TRANIBOR_EXECUTOR_KIND", "agent_sandbox")
    monkeypatch.setenv("TRANIBOR_RUNNER_AGENT_ISOLATION", "container")
    return monkeypatch


def test_under_process_nothing_is_judged(isolated: pytest.MonkeyPatch) -> None:
    isolated.setenv("TRANIBOR_RUNNER_AGENT_ISOLATION", "process")
    assert isolation_fact({}) is None
    assert item_agent_isolation(facts(isolation=None)) == []


def test_under_the_fakes_nothing_is_judged(isolated: pytest.MonkeyPatch) -> None:
    isolated.setenv("TRANIBOR_FAKES", "1")
    assert isolation_fact({}) is None


def test_an_executor_that_cannot_isolate_is_to_do_with_the_sentence_start_raises(
    isolated: pytest.MonkeyPatch,
) -> None:
    # Every shipped executor isolates since S87-08: an ACA that cannot, as before it, is the example.
    isolated.setattr(AcaExecutor, "capabilities", frozenset())
    fact = isolation_fact({"runtime": connector("runtime", "aca")})
    assert fact is not None and fact.executor == "aca"
    assert fact.refusal == agent_isolation_refusal("container", "aca", AcaExecutor.capabilities)
    (item,) = item_agent_isolation(facts(isolation=fact))
    assert item.state == "todo" and item.fix.by == "platform_operator"
    assert "`aca`" in item.detail and "separate_agent" in item.detail
    assert evaluate(facts(isolation=fact)).ready is False


def test_a_warm_pool_rendered_with_the_agents_container_is_done(isolated: pytest.MonkeyPatch) -> None:
    fact = isolation_fact({})
    assert fact is not None and fact.executor == "agent_sandbox" and fact.refusal is None
    (item,) = item_agent_isolation(facts(isolation=fact))
    assert item.state == "done"
    assert "`agent_sandbox`" in item.detail


def test_tekton_starts_the_agents_container_itself_and_is_done(isolated: pytest.MonkeyPatch) -> None:
    """S87-05: the agent stage's Task carries the agent's sidecar; nothing is routed."""
    isolated.setenv("TRANIBOR_EXECUTOR_KIND", "tekton")
    isolated.setenv("TRANIBOR_CUSTOM_IMAGE_EXECUTOR", "k8s_job")
    fact = isolation_fact({})
    assert fact is not None and fact.executor == "tekton"
    assert fact.refusal is None and fact.routed_to is None
    (item,) = item_agent_isolation(facts(isolation=fact))
    assert item.state == "done" and "`tekton` executor starts the agent" in item.detail


@pytest.fixture
def tekton_without_the_sidecar(isolated: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """A Tekton that cannot start the agent's container, as before S87-05: what the second executor
    (S87-02) is for, and what an executor declaring nothing still gets."""
    isolated.setattr(TektonExecutor, "capabilities", frozenset())
    isolated.setenv("TRANIBOR_EXECUTOR_KIND", "tekton")
    return isolated


def test_an_executor_with_a_second_executor_that_isolates_is_done_naming_it(
    tekton_without_the_sidecar: pytest.MonkeyPatch,
) -> None:
    """S87-02: the chart renders `k8s_job` behind `tekton` under `container`; the run goes there."""
    tekton_without_the_sidecar.setenv("TRANIBOR_CUSTOM_IMAGE_EXECUTOR", "k8s_job")
    fact = isolation_fact({})
    assert fact is not None and fact.executor == "tekton"
    assert fact.refusal is None and fact.routed_to == "k8s_job"
    (item,) = item_agent_isolation(facts(isolation=fact))
    assert item.state == "done" and "`k8s_job`" in item.detail and "`tekton`" in item.detail


def test_without_a_second_executor_or_behind_one_that_cannot_it_is_to_do(
    tekton_without_the_sidecar: pytest.MonkeyPatch,
) -> None:
    tekton_without_the_sidecar.delenv("TRANIBOR_CUSTOM_IMAGE_EXECUTOR", raising=False)
    alone = isolation_fact({})
    assert alone is not None and alone.routed_to is None
    assert alone.refusal == agent_isolation_refusal("container", "tekton", frozenset())
    # Behind a second executor that cannot isolate either (an ACA as before S87-08).
    tekton_without_the_sidecar.setattr(AcaExecutor, "capabilities", frozenset())
    tekton_without_the_sidecar.setenv("TRANIBOR_CUSTOM_IMAGE_EXECUTOR", "aca")
    behind_aca = isolation_fact({})
    assert behind_aca is not None and behind_aca.routed_to is None and behind_aca.refusal == alone.refusal
    (item,) = item_agent_isolation(facts(isolation=behind_aca))
    assert item.state == "todo"


# ADR 0222: an unisolated agent in staging and prod ─────────────────────────────────────────


@pytest.mark.parametrize("environment", ["staging", "prod"])
def test_process_in_production_is_to_do_with_the_sentence_start_raises(
    isolated: pytest.MonkeyPatch, environment: str
) -> None:
    isolated.setenv("TRANIBOR_RUNNER_AGENT_ISOLATION", "process")
    isolated.setenv("TRANIBOR_ENV", environment)
    isolated.delenv("TRANIBOR_AGENT_ISOLATION", raising=False)
    fact = isolation_fact({"runtime": connector("runtime", "tekton")})
    assert fact is not None and fact.executor == "tekton" and fact.accepted is False
    assert fact.refusal == unisolated_agent_refusal(environment, "process", "tekton", accepted=False)
    (item,) = item_agent_isolation(facts(isolation=fact))
    assert item.state == "todo" and "TRANIBOR_AGENT_ISOLATION=none-accepted" in item.detail
    assert evaluate(facts(isolation=fact)).ready is False


def test_the_named_opt_out_is_a_check_not_a_silence(isolated: pytest.MonkeyPatch) -> None:
    isolated.setenv("TRANIBOR_RUNNER_AGENT_ISOLATION", "process")
    isolated.setenv("TRANIBOR_ENV", "prod")
    isolated.setenv("TRANIBOR_AGENT_ISOLATION", "none-accepted")
    fact = isolation_fact({"runtime": connector("runtime", "aca")})
    assert fact is not None and fact.accepted is True and fact.refusal is None
    (item,) = item_agent_isolation(facts(isolation=fact))
    assert item.state == "check" and "accepted it by name" in item.detail


def test_process_outside_production_is_still_not_judged(isolated: pytest.MonkeyPatch) -> None:
    isolated.setenv("TRANIBOR_RUNNER_AGENT_ISOLATION", "process")
    isolated.setenv("TRANIBOR_ENV", "dev")
    assert isolation_fact({}) is None
