# SPDX-License-Identifier: Apache-2.0
"""The orchestrator's activities: everything that touches the outside world.

They are idempotent, typed, and never call a model directly.
"""

from __future__ import annotations

from . import (
    actions,
    agent_places,
    agent_session,
    app_rollout,
    children,
    decision,
    evals,
    execution,
    findings,
    gates,
    hosted_build,
    knowledge,
    lent_account,
    mailbox,
    memory,
    outcome,
    provisioning,
    publications,
    render_check,
    schedules,
    stage,
    step_effects,
    suspension,
    tracker,
)

ALL_ACTIVITIES = [
    knowledge.sync_knowledge_source,
    knowledge.plan_distillation,
    knowledge.distill_part,
    knowledge.submit_distillation_batch,
    knowledge.collect_distillation_batch,
    knowledge.reduce_distillation,
    knowledge.publish_distillation,
    knowledge.fail_distillation,
    knowledge.plan_audit,
    knowledge.submit_audit_batch,
    knowledge.collect_audit_batch,
    knowledge.judge_audit,
    knowledge.record_audit,
    knowledge.fail_audit,
    hosted_build.claim_hosted_build,
    hosted_build.build_hosted_image,
    hosted_build.record_hosted_build,
    lent_account.check_account,
    lent_account.serve_lent_turn,
    render_check.check_render,
    agent_session.start_session_pod,
    agent_session.stop_session_pod,
    actions.load_action,
    actions.execute_effect,
    actions.compensate_effect,
    actions.close_action,
    actions.propose_transition_action,
    actions.action_state,
    actions.awaited_actions_of_run,
    actions.mark_awaiting_evidence,
    actions.doubt_effect,
    actions.settle_late_evidence,
    # The French names stay registered: recorded histories and workflows in flight use them
    # (S34-02). Same implementation.
    actions.charger_l_action,  # lang: fr-ok
    actions.executer_l_effet,  # lang: fr-ok
    actions.compenser_l_effet,  # lang: fr-ok
    actions.cloturer_l_action,  # lang: fr-ok
    actions.proposer_l_action_de_transition,  # lang: fr-ok
    actions.etat_de_l_action,  # lang: fr-ok
    actions.marquer_l_attente,  # lang: fr-ok
    stage.prepare_stage,
    agent_places.ask_for_a_place,  # a run beyond its organisation's limit waits (ADR 0379)
    execution.start_run,
    execution.await_run,
    execution.cancel_run,
    suspension.suspend_run,
    suspension.release_suspended_run,
    suspension.resume_run,
    outcome.collect_spend,
    outcome.record_run_outcome,
    # A decision step (ADR 0121): no run, a call to the gateway's decision route.
    decision.decide,
    # The transition taken after a recorded step, on its ledger records (ADR 0121 §6).
    decision.note_transition_taken,
    tracker.mirror_state,
    tracker.update_status_comment,
    tracker.record_status_comment_missed,
    publications.publish_step_output,
    publications.record_output_not_published,
    tracker.note_held_step,
    tracker.create_human_request,
    tracker.close_human_request,
    tracker.notify,
    tracker.close_out,
    tracker.reconcile_tracker,
    mailbox.poll_mailboxes,
    schedules.fire_schedules,
    children.spawn_children,
    children.children_state,
    gates.evaluate_gates,
    # `open_pull_request`, `enqueue_merge`, `ensure_branch`, `collect_run_artifacts` and
    # `check_scope_violations` are the `software-delivery` plugin's (ADR 0181, round D), registered by its
    # extension; `stand_ins` answers `collect_run_artifacts` where it is not installed.
    # An extension's `does:` (ADR 0181): the core's own effects keep their activities above.
    step_effects.run_step_effect,
    findings.triage_finding,
    findings.finding_quality_ratio,
    provisioning.load_template_steps,
    provisioning.run_provision_step,
    provisioning.finish_provisioning,
    app_rollout.plan_app_rollout_wave,
    app_rollout.move_app_customer,
    memory.ingest_sources,
    memory.ingest_alert,
    memory.write_run_lesson,
    memory.accept_pending_facts,
    memory.memory_ab_report,
    evals.list_fixtures,
    evals.run_eval_cell,
    evals.publish_matrix,
    evals.seed_eval_ticket,
    evals.judge_eval_run,
    evals.summarize_eval_cell,
]

__all__ = [
    "ALL_ACTIVITIES",
    "decision",
    "evals",
    "execution",
    "findings",
    "gates",
    "memory",
    "outcome",
    "provisioning",
    "schedules",
    "stage",
    "tracker",
]
