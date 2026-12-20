# tranibor-software-delivery

The extension of the `software-delivery` plugin ([ADR 0181](../../docs/adr/0181-the-contracts-speak-no-trade.md)):
the code software delivery needs inside the platform's processes. The plugin's content (agents, skills,
procedures) is published from the publishing identity's agents repository (`tranibor_core.publishing`).

Since round C2 it holds the twelve gates that read a diff, a pipeline or a pull request, and the context
provider `delivery` whose facts they judge. The published API and worker images install it; the
`tranibor.plugins` entry point `software-delivery` registers it at start-up.

It deploys through a GitOps provider without an agent ([ADR 0302](../../docs/adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md)):
the planned effect `gitops.sync` and the guarantee `applications_healthy` (`gitops_sync.py`).

The release train is gone: its workflow `ReleaseTrain`, its activities and their recorded histories were deleted
by S58-30d, once a 0.33 worker had ended the trains still running. What reads a version, a policy or a journey
stored with a train stays in the core (`docs/development.md`, "What a removed release train leaves in the code").
