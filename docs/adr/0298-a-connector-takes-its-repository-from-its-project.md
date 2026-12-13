# 0298 — A connector takes its repository from its project

- **Status**: accepted, 2026-12-13; stories S58-24 and S58-25; amends
  [ADR 0073](0073-github-app-installations-are-discovered-not-typed.md) (the repository of a GitHub connector is
  picked: it is now taken from the project first), builds on
  [ADR 0124](0124-a-project-may-hold-several-repositories-a-work-item-works-on-one.md) and
  [ADR 0275](0275-a-work-item-changes-any-of-its-projects-repositories.md)
- **Concerns**: `tranibor_adapters.project_repository`, the specs of `scm/github`, `ci/github-actions`,
  `cd/argocd`, `tracker/github-issues`, `routers/connectors.py`, `services/connector_health.py`, the
  orchestrator's `load_project`, `services/project_connectors.py`, the console's connector form and card, the
  project creation form

## Context

A project declares its repositories when it is created (`delivery.repo`, `delivery.repositories`). The SCM
connector then asked for one again, as a required field, and took a single repository where the project may hold
ten. The value served two things only: choosing the installation of the project's own adapter, and the
connection test. A run works on the repositories of its work item (`scm_for`, the run's git token), never on the
connector's. On the first production instance every project with a GitHub SCM held a copy of its primary
repository there.

A copy also goes stale: changing the project's primary left the connector testing, and pinned to, the former one.

## Decision

1. **The project is where a repository is declared.** A connector type says in its `config_schema` where its
   repository comes from: `x-from-project`, the path of a URL in the project's configuration
   (`delivery.repo.url`, or `delivery.gitops.repo_url` for Argo CD). The property is no longer required.
2. **Computed, never copied.** The value is filled each time the connector is read: on save, on test, when a run
   loads its project, in the readiness. The stored row keeps what was sent. The connector follows its project.
3. **A named repository wins.** A connector that names one keeps it (issues kept in another repository, a CI of
   its own). One on another host (`api_url`) always names its own.
4. **The SCM is tested on every repository of the project** (`x-covers: delivery.repositories`): one check each,
   named after it. A repository the App cannot read makes the connector fail, where it read "connected".
5. **The isolation of ADR 0073 holds.** The owner of a repository taken from the project must have an installation
   this organisation claimed: refused on save (422), and on a test as in a run (`pin_for_runtime`), so that
   declaring somebody else's repository in a project does not say whether it exists.
6. **Nothing to take it from is refused on save**, naming the two ways out.
7. **A project is born with the connector that needs nothing more.** A type says so in its spec
   (`from_the_start`, `scm/github` today: no secret, no field but the repository). `create_project_as`, shared by
   the console, the API and Ask, creates and tests it when the organisation claimed an installation on the owner of
   the primary repository. Otherwise the project is created without it: the creation is never refused for this.
   The console's form picks the repositories among those the App sees and offers to install it on an account.
   It holds and shows full URLs: a short `owner/repo` names no forge, so it is refused rather than read as GitHub's.

## Alternatives rejected

- **Filling the form with the project's repository**: one field less to type, the same copy to go stale.
- **Removing the field**: the API accepts it today, and a tracker or a CI may live in another repository.
- **A migration that empties the copies**: not needed. The console shows a copy of the project's repository as the
  project's, and drops it at the next save.

## Consequences

- GitLab and Azure DevOps types still hold their own address: they need a secret, so they are set by hand. Their
  form proposes what the project's repository URL says.
- A connector that read "connected" may read "failing" at its next test, when the App was not given one of the
  project's other repositories: a run on it would have failed.
- Changing a project's repository does not test its connectors again: their state is the last test's.
