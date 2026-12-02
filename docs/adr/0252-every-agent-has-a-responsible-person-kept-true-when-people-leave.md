# 0252 — Every agent has a responsible person, kept true when people leave

- **Status**: proposed, 2026-12-02, by the product owner's request of that day ("go with your
  recommendations", plan [PLAN-2026-11-29-agent-definition-and-approvals](../plan/PLAN-2026-11-29-agent-definition-and-approvals.md),
  decision D5, story S90-03)
- **Concerns**: `agents.owner_id` and what it means, `POST /orgs/{org}/agents/{slug}/owner`
  (`routers/agents/lifecycle.py`, `transferAgentOwnership`), `DELETE /orgs/{org}/members/{user_id}`
  (`routers/admin.py`), the role bindings, `services/agent_social.py` (`auto_watch`, `notify`), `/readiness`,
  the export of [ADR 0249](0249-an-agent-s-definition-is-exported-as-what-the-platform-enforces.md); amends
  [ADR 0061](0061-agent-ownership-scopes-and-forks.md) (ownership scopes) and leaves a seam for the enterprise
  edition ([ADR 0024](0024-two-editions.md))

## Context

Every agent has an `owner_id`, set to whoever created it whatever its scope (`routers/agents/registry.py:200`,
`routers/agents/lifecycle.py:279`), transferable by `POST /orgs/{org}/agents/{slug}/owner` to any member of the
organisation (audited `agent.transfer`), and the owner watches the agent until they say otherwise
(`auto_watch`). What the owner *answers for* is written nowhere: ADR 0061 §2 gives the right to change a project
agent to its project's `project_owner` and an organisation agent to the `org_admin`, and adds no `maintainer`
role. Checked on `main` at `52d4c22`:

- **A departure leaves the agent with nobody.** Removing a member (`DELETE /orgs/{org}/members/{user_id}`,
  `routers/admin.py:382-448`) deletes the membership row only. The agents they own keep an owner who is no longer
  in the organisation and who receives nothing. `User` has no deactivated state; the core learns of a departure
  only through that removal (SCIM deprovisioning is the enterprise edition's, and the core's seam
  `declare_session_validation`, `edition.py:175-186`, refuses sessions and reassigns nothing).
- **A transfer may name someone who cannot act.** The transfer checks membership only: a project agent can be
  handed to a member who may neither change nor stop it.
- **Nobody is named to a reader.** The export (ADR 0249) has a field for the responsible person and nothing true
  to put in it.

Others name one person: Entra Agent ID requires a *sponsor* for every agent and hands it to the sponsor's
manager when they leave; the Agent Manifest v1.0 requires an `owner` and a `stopping_authority`. Both are
declarations; ours must be kept true by the platform.

## Decision

1. **The owner is the agent's responsible person**, for every agent but the platform's common agents (which
   belong to the deployment). The column stays `owner_id`; the API and the console call it *responsible*. The
   responsible person:
   - is named in the export (ADR 0249) and on the agent's page;
   - always watches the agent at level `all` and cannot stop watching it while responsible;
   - is told, in their inbox (`agent_social.notify`), when the agent is **suspended** (a monthly budget reached,
     a stop), when a **publication or promotion is refused by its eval gate**, when an operation one of its
     versions is granted **drifts** ([ADR 0254](0254-a-tool-s-definition-is-pinned-whole-and-its-drift-is-looked-for-on-a-schedule.md)),
     and when they **become** responsible.
   Being responsible gives no right: what a person may do with the agent stays ADR 0061's matrix.

2. **Only someone who can act may be responsible.** A transfer, and every hand-over below, names a member who
   holds `Action.MANAGE` on the agent (`agent_governance.decide`): a `project_owner` of a project agent's project
   or an `org_admin`; an `org_admin` for an organisation agent; for a personal agent, its owner. Anything else is
   a `422` naming who may be.

3. **A departure hands the agents over in the same transaction.** When a member is removed from the organisation,
   or a change of their role bindings leaves them unable to manage an agent they are responsible for, each such
   agent is handed over before the change commits:
   - a **project** agent to a `project_owner` of its project, the one with the oldest membership first; with
     none, to an `org_admin`, oldest first;
   - an **organisation** agent to an `org_admin`, oldest first;
   - a **personal** agent loses its owner (`owner_id` null: its administrators are the organisation's, as
     `agent_governance` already reads a null owner) and is **orphaned**: `/readiness` lists it for an
     administrator to delete, fork or promote. It never ran in a workflow (ADR 0061 §3), so nothing stops.
   Each hand-over is audited `agent.transfer` with `reason: member_removed` (or `role_changed`) and the previous
   responsible person, and the new one is told (1). The order is deterministic so that two replicas, or a retry,
   pick the same person.

4. **Agents already orphaned are handed over once.** A data migration applies 3 to every agent whose owner is not
   a member who can manage it, audited with `reason: migration`.

5. **Who may stop an agent is computed, not declared.** The export and the agent's page list the roles that hold
   `Action.MANAGE` on it (the right `stopAgent` checks, `routers/agents/lifecycle.py:384`) and the responsible
   person; nobody writes a `stopping_authority`.

6. **A seam for a successor rule.** The hand-over target is chosen by one core function. The enterprise edition
   may register another through an `edition.*` seam (a person's manager from the directory, as Entra does), never
   by patching the core; whatever it returns must still satisfy 2, or the core's rule applies.

## Consequences

- An agent always has someone who hears about it, and a reader of the export sees a name that is a member able to
  act.
- Removing a member may answer with the list of agents handed over; the console shows it before the removal is
  confirmed.
- An organisation with no `org_admin` left would orphan its organisation agents: the membership removal that
  would remove the last `org_admin` is already refused, so the case does not arise from the API.

## Alternatives rejected

- **A `maintainer` role.** ADR 0061 refused it: the five roles are a contract enum, and `project_owner` already
  holds the right.
- **A list of responsible people.** One name answers "who do I call"; several answer nobody. Watchers already give
  others the notifications.
- **Suspending an agent whose responsible person left.** It would stop a team's workflow for a staffing change;
  the hand-over keeps it running and names who now answers.
- **The person's manager, as Entra does.** The core does not know managers; the seam (6) lets an edition that does
  supply them.
