# SPDX-License-Identifier: Apache-2.0
"""What the `scm`, `ci` and `cd` connector types declare (ADR 0034): their display names, the schemas of their
configuration and their secret fields. They were the core's (`tranibor_adapters.specs`) until round D of
ADR 0181; the strings did not change, so a stored connector reads the same."""

from __future__ import annotations

from typing import Any

from tranibor_adapters.azure_devops import azure_egress, check_azure_pipelines, check_azure_repos
from tranibor_adapters.errors import ConfigurationError
from tranibor_adapters.registry import ConnectorTypeSpec
from tranibor_adapters.specs import _AZURE_CONNECTION, _DEMO_CONFIGURATION

from .verification import (
    VERIFICATION_AUTH,
    VERIFICATION_DEFAULT_ROLES,
    VERIFICATION_KIND,
    VERIFICATION_TYPE,
    check_verification_config,
)


def _object_schema(properties: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = list(required)
    return schema


def _check_github_scm(cfg: dict[str, Any]) -> None:
    """The merge commit signed off by the approver (ADR TRANIBOR-3) is made for a merge or a squash,
    never queued."""
    if not cfg.get("sign_off_merge"):
        return
    if cfg.get("merge_method", "SQUASH") == "REBASE":
        raise ConfigurationError(
            "`sign_off_merge` needs a merge commit message: a rebase has none, use `SQUASH` or `MERGE`"
        )
    if cfg.get("merge_queue", True):
        raise ConfigurationError(
            "`sign_off_merge` is refused with `merge_queue`: that GitHub's merge queue honours the commit "
            "message it is given is not established (ADR TRANIBOR-3). Set `merge_queue` to false"
        )


def _refuse_sign_off(name: str, then: Any = None) -> Any:
    """The check of a connector type with no `merge_sign_off` (ADR TRANIBOR-3): it refuses the option."""

    def check(cfg: dict[str, Any]) -> None:
        if cfg.get("sign_off_merge"):
            raise ConfigurationError(
                f"`sign_off_merge` is not available on {name}: only the GitHub connector signs the merge off"
            )
        if then is not None:
            then(cfg)

    return check


_TEXT: dict[str, Any] = {"type": "string"}
_INTEGER: dict[str, Any] = {"type": "integer"}

SPECS: dict[tuple[str, str], ConnectorTypeSpec] = {
    ("scm", "github"): ConnectorTypeSpec(
        "GitHub (App)",
        ("scm",),
        _object_schema(
            {
                "repo": {
                    "type": "string",
                    "format": "github-repo",
                    "description": "owner/repo, picked among the repositories the App can see; blank: the "
                    "project's",
                    "x-from-project": "delivery.repo.url",
                    "x-covers": "delivery.repositories",
                },
                "merge_queue": {"type": "boolean", "default": True},
                "merge_method": {
                    "type": "string",
                    "enum": ["MERGE", "SQUASH", "REBASE"],
                    "default": "SQUASH",
                },
                "sign_off_merge": {
                    "type": "boolean",
                    "default": False,
                    "description": "the merge commit ends with `Signed-off-by:` for each person who approved "
                    "the pull request at the commit merged, with the Git identity they declared (DCO). "
                    "Needs `merge_queue` off and a merge method other than REBASE",
                },
            },
        ),
        github_repository="repo",
        from_the_start=True,
        check_config=_check_github_scm,
    ),
    ("scm", "gitlab"): ConnectorTypeSpec(
        "GitLab",
        ("scm",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "default": "https://gitlab.com",
                    "description": "self-managed: its URL, with the path prefix if any "
                    "(https://tools.example.org/gitlab); GitLab 15.0 or later",
                },
                "ca_bundle": {
                    "type": "string",
                    "description": "self-managed only: the PEM file of the internal CA that signed the "
                    "instance's certificate (verification is never switched off)",
                },
                "project": _TEXT,
                "default_branch": {"type": "string", "default": "main"},
            },
            ("project",),
        ),
        ("token",),
        check_config=_refuse_sign_off("GitLab"),
    ),
    ("scm", "azure-repos"): ConnectorTypeSpec(
        "Azure DevOps Repos",
        ("scm",),
        _object_schema(
            {
                **_AZURE_CONNECTION,
                "repository": {
                    "type": "string",
                    "description": "the Azure Repos Git repository (name or id)",
                },
                "default_branch": {"type": "string", "default": "main"},
                "merge_strategy": {
                    "type": "string",
                    "enum": ["squash", "noFastForward", "rebase", "rebaseMerge"],
                    "default": "squash",
                    "description": "how a pull request is completed; auto-complete is never set and no "
                    "branch policy is bypassed",
                },
                "delete_source_branch": {"type": "boolean", "default": False},
            },
            ("base_url", "project", "repository"),
        ),
        ("pat", "client_secret", "run_token"),
        egress=azure_egress,
        check_config=_refuse_sign_off("Azure DevOps Repos", check_azure_repos),
    ),
    ("ci", "azure-pipelines"): ConnectorTypeSpec(
        "Azure Pipelines",
        ("ci",),
        _object_schema(
            {
                **_AZURE_CONNECTION,
                "repository": {
                    "type": "string",
                    "description": "optional: only the builds of this Azure Repos repository (name or id)",
                },
                "pipeline": {
                    "type": "string",
                    "description": "optional: the pipeline (name or id) whose builds are read and which is "
                    "queued when none is named",
                },
            },
            ("base_url", "project"),
        ),
        ("pat", "client_secret"),
        egress=azure_egress,
        check_config=check_azure_pipelines,
    ),
    ("ci", "tekton"): ConnectorTypeSpec(
        "Tekton Pipelines",
        ("ci",),
        _object_schema({"namespace": _TEXT, "pipeline": {"type": "string", "default": "choregos-ci"}}),
    ),
    ("ci", "gitlab"): ConnectorTypeSpec(
        "GitLab CI",
        ("ci",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "default": "https://gitlab.com",
                    "description": "self-managed: its URL, with the path prefix if any "
                    "(https://tools.example.org/gitlab); GitLab 15.0 or later",
                },
                "ca_bundle": {
                    "type": "string",
                    "description": "self-managed only: the PEM file of the internal CA that signed the "
                    "instance's certificate (verification is never switched off)",
                },
                "project": _TEXT,
            },
            ("project",),
        ),
        ("token",),
    ),
    ("ci", "jenkins"): ConnectorTypeSpec(
        "Jenkins",
        ("ci",),
        _object_schema(
            {
                "base_url": {"type": "string", "description": "the controller, https://jenkins.example.com"},
                "job": {
                    "type": "string",
                    "description": "the job's path, folder/app; the multibranch folder when `multibranch`",
                },
                "user": {"type": "string", "description": "the user the API token belongs to"},
                "multibranch": {"type": "boolean", "default": False},
                "ref_parameter": {
                    "type": "string",
                    "default": "BRANCH",
                    "description": "the build parameter that receives the ref (unused by a multibranch job)",
                },
                "parameters": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "build parameters sent with every trigger",
                },
                "crumb": {"type": "boolean", "default": True},
            },
            ("base_url", "job", "user"),
        ),
        ("token",),
    ),
    ("ci", "github-actions"): ConnectorTypeSpec(
        "GitHub Actions",
        ("ci",),
        _object_schema(
            {
                "repo": {
                    "type": "string",
                    "format": "github-repo",
                    "description": "owner/repo, picked among the repositories the App can see; blank: the "
                    "project's",
                    "x-from-project": "delivery.repo.url",
                },
                "workflow": {
                    "type": "string",
                    "description": "the workflow file (ci.yml) to dispatch and to read; empty reads them all",
                },
                "inputs": {
                    "type": "object",
                    "additionalProperties": {"type": "string"},
                    "description": "workflow_dispatch inputs sent with every trigger",
                },
                "api_url": {"type": "string", "default": "https://api.github.com"},
            },
        ),
        github_repository="repo",
    ),
    ("cd", "argocd"): ConnectorTypeSpec(
        "Argo CD, for the provisioning steps of a template (to deploy, use the plugin gitops-argocd)",
        ("cd",),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "title": "Argo CD address",
                    "description": "what you type in the browser to open Argo CD, without a path: "
                    "https://argocd.example.com",
                },
                "gitops_repo": {
                    "type": "string",
                    "title": "GitOps repository",
                    "description": "owner/repo of the GitOps repository; blank: the project's",
                    "x-from-project": "delivery.gitops.repo_url",
                },
                "path_prefix": {
                    "type": "string",
                    "title": "Applications directory",
                    "default": "apps",
                    "description": "the directory of the GitOps repository that holds one folder per "
                    "application; blank: apps",
                },
                "app_pattern": {
                    "type": "string",
                    "title": "Application name pattern",
                    "default": "{app}-{env}",
                    "description": "leave it blank: not read yet, applications are looked up under the names "
                    "the project lists",
                },
            },
        ),
        ("token",),
        # Argo CD writes its promotions to the GitOps repository through the App (`cd/argocd.py`).
        github_repository="gitops_repo",
    ),
    # A demonstration tenant's environment (S21-24): in memory, or served by the fakes' process. No
    # operation exposed: the provisioning steps of a template call it, never an agent.
    ("cd", "demo"): ConnectorTypeSpec(
        "demo deployment (in memory: demonstrations only, refused in staging and prod)",
        ("cd",),
        _DEMO_CONFIGURATION,
        secret_fields=("api_key",),
        dev_only=True,
    ),
    # A project's verification account (ADR 0312 §3): what its deployment-verification step signs in with
    # to read the application it checks. No operation: the platform's built-in `verification_fetch` sends the
    # request, with the sealed secret, for a run whose role the connector names: never to the pod.
    (VERIFICATION_KIND, VERIFICATION_TYPE): ConnectorTypeSpec(
        "Verification account: what the deployment check signs in with to read the application",
        (VERIFICATION_KIND,),
        _object_schema(
            {
                "base_url": {
                    "type": "string",
                    "title": "Application address",
                    "description": "the application the step checks, https://app.dev.example.com: "
                    "only addresses under it are read, signed in",
                },
                "auth": {
                    "type": "string",
                    "title": "How to sign in",
                    "enum": list(VERIFICATION_AUTH),
                    "default": "bearer",
                    "description": "bearer: the secret is a token, sent as `Authorization: Bearer`; basic: a "
                    "user name and the secret as its password; header: the secret in a header you name",
                },
                "username": {
                    "type": "string",
                    "title": "User name",
                    "description": "the test account's user name, for `basic` only",
                },
                "header": {
                    "type": "string",
                    "title": "Header",
                    "description": "the header that carries the secret, for `header` only: X-Api-Key",
                },
                "roles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "title": "Steps that may use it",
                    "default": list(VERIFICATION_DEFAULT_ROLES),
                    "description": "the roles of the steps that may sign in with it; blank: verify_prod",
                },
            },
            ("base_url",),
        ),
        ("secret",),
        check_config=check_verification_config,
    ),
}
