# tranibor-software-delivery

The extension of the `software-delivery` plugin ([ADR 0181](../../docs/adr/0181-the-contracts-speak-no-trade.md)):
the code software delivery needs inside the platform's processes. The plugin's content (agents, skills,
procedures) is published from the publishing identity's agents repository (`tranibor_core.publishing`).

Since round C2 it holds the twelve gates that read a diff, a pipeline or a pull request, and the context
provider `delivery` whose facts they judge. The published API and worker images install it; the
`tranibor.plugins` entry point `software-delivery` registers it at start-up.

It deploys through a GitOps provider without an agent ([ADR 0302](../../docs/adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)):
the planned effect `gitops.sync` and the guarantee `applications_healthy` (`gitops_sync.py`).

What is left of the release train (`train/`) only drains: the workflow `ReleaseTrain` and its activities, which
the orchestrator's workers carry through the worker seam (`tranibor_core.worker_parts`) so that a train that
had left finishes and the recorded histories replay. Nothing starts one, and the worker ends the ones that run
when it starts (`train/retire.py`).
