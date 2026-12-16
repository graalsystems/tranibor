---
id: connector.cd.argocd
title: Promote through Argo CD
applies_to: {connector: cd/argocd}
audience: operator
version: 4
reviewed: 2026-12-14
vendor_docs:
  - {title: "Argo CD: local accounts and API tokens", url: "https://argo-cd.readthedocs.io/en/stable/operator-manual/user-management/"}
  - {title: "Argo CD: RBAC", url: "https://argo-cd.readthedocs.io/en/stable/operator-manual/rbac/"}
  - {title: "Argo CD: project roles and their tokens", url: "https://argo-cd.readthedocs.io/en/stable/user-guide/projects/#project-roles"}
  - {title: "Argo CD: webhook notifications", url: "https://argo-cd.readthedocs.io/en/stable/operator-manual/notifications/services/webhook/"}
egress: []
values: []
fields:
  base_url: "what you type in the browser to open Argo CD, without a path: https://argocd.example.com"
  gitops_repo: "owner/repo of the repository Argo CD deploys from, acme/gitops; blank for the one the project declares"
  path_prefix: "the directory of that repository that holds one folder per application; blank for apps"
  app_pattern: "leave it blank: not read yet"
  token: "the API token of the account made for Tranibor in Argo CD (step 3 of the setup procedure); it starts with eyJ"
---

## Before you start

**Is this the connector you need?** It serves one thing: the **release train**, the workflow step that
opens a promotion pull request, then follows the health of the applications.

| You want | What to set up |
| :-- | :-- |
| A release train that promotes through a GitOps repository | this connector |
| Agents that read applications, explain a drift, or sync after an approval | the `gitops-argocd` plugin (Library, Plugins), not this connector |

If no workflow of your project has a `train` step, this connector has no effect.

**What the GitOps repository must look like.** Tranibor changes the image tag in one file per application
and environment, in a pull request. It never runs `kubectl apply`: Argo CD deploys what you merge.

```text
apps/billing/overlays/staging/kustomization.yaml
apps/billing/overlays/prod/kustomization.yaml
```

- The layout is Kustomize, with a `newTag:` under `images:`. A Helm chart and its values are **not**
  supported: the pull request would deploy nothing.
- The tag written is the release's own, for example `R-2026.12.14-1`: your images must exist under it.

**What you need at hand:**

- The right to edit two ConfigMaps of Argo CD, `argocd-cm` and `argocd-rbac-cm`, or someone who has it.
- The `argocd` command line, signed in as an administrator: `argocd login argocd.example.com`.
- The platform's GitHub App installed on the GitOps repository.

## At Argo CD

Make an account for Tranibor alone: its rights stay small, and you can revoke it without touching anybody
else. These steps were run on Argo CD 3.3. They suppose Argo CD runs in the namespace `argocd` and your
applications belong to the Argo CD project `shop`: put your own names.

### 1. Create the account

`apiKey` means that the account holds tokens and cannot sign in to the Argo CD screens.

```sh
kubectl -n argocd patch configmap argocd-cm --type merge \
  -p '{"data":{"accounts.tranibor":"apiKey"}}'
```

Check: `argocd account list` shows `tranibor`, enabled, with `apiKey`.

If Argo CD is itself installed from git or by Helm, write the same line there instead (with the Helm chart,
under `configs.cm`): a change made by hand would be undone.

### 2. Give it the right to read your applications and roll them back

Open the rights, and **add** these three lines at the end of `policy.csv`. Keep what is already there: it holds
everybody's rights.

```sh
kubectl -n argocd edit configmap argocd-rbac-cm
```

```yaml
data:
  policy.csv: |
    p, role:tranibor, applications, get, shop/*, allow
    p, role:tranibor, applications, sync, shop/*, allow
    g, tranibor, role:tranibor
```

The first line lets a role read every application of the project `shop`, the second roll one back to its
previous deployment (Argo CD counts a rollback as a sync); the third gives that role to the account. Repeat
the first two lines for each other project.

Check: `argocd admin settings rbac can tranibor get applications 'shop/billing' --namespace argocd` answers
`Yes`.

### 3. Create the token

```sh
argocd account generate-token \
  --account tranibor --id tranibor --expires-in 2160h
```

It is shown **once**: copy it, it goes in the **token** field. This one lasts 90 days (`2160h`); note the date.
To replace it, generate another with a new `--id`, save it here, press **Test**, then remove the old one:
`argocd account delete-token --account tranibor tranibor`.

**You may not edit these ConfigMaps?** The owner of the Argo CD project can do without steps 1 to 3, with a role
of the project that holds its own token:

```sh
argocd proj role create shop tranibor
argocd proj role add-policy shop tranibor \
  --action get --permission allow --object '*'
argocd proj role create-token shop tranibor --expires-in 2160h
```

### 4. Optional: let Argo CD announce health changes

Tranibor already asks Argo CD for the health of the applications. With this step Argo CD also tells it at
once, so a train stops sooner. Skip it to get started.

Store the platform's webhook secret (`TRANIBOR_GENERIC_WEBHOOK_SECRET`, ask whoever deployed the platform) in
the secret `argocd-notifications-secret`, under the key `tranibor-webhook-secret`. Then add to the ConfigMap
`argocd-notifications-cm`:

```yaml
data:
  service.webhook.tranibor: |
    url: {{webhook_url:argocd}}
    headers:
      - name: X-Tranibor-Secret
        value: $tranibor-webhook-secret
      - name: Content-Type
        value: application/json
  template.tranibor-health: |
    webhook:
      tranibor:
        method: POST
        body: |
          {
            "project": "{{index .app.metadata.labels "tranibor.io/project"}}",
            "env": "{{index .app.metadata.labels "tranibor.io/env"}}",
            "app": "{{.app.metadata.name}}",
            "health": "{{.app.status.health.status}}",
            "revision": "{{.app.status.sync.revision}}",
            "delivery_id": "{{.app.metadata.name}}-{{.app.status.health.status}}-{{.app.status.health.lastTransitionTime}}"
          }
  trigger.tranibor-health: |
    - when: app.status.health.status in ['Healthy', 'Degraded']
      oncePer: app.status.health.lastTransitionTime
      send: [tranibor-health]
```

Last, subscribe each application. The two labels say which Tranibor project (its slug) and which environment
of the train the application belongs to; without them the event is received and ignored.

```sh
kubectl -n argocd label application billing \
  tranibor.io/project=billing tranibor.io/env=prod
kubectl -n argocd annotate application billing \
  notifications.argoproj.io/subscribe.tranibor-health.tranibor=""
```

## Permissions

| Who | Right | What for |
| :-- | :-- | :-- |
| the Argo CD account | `applications, get` on your project | the test, and the health of the applications |
| the Argo CD account | `applications, sync` on your project | the rollback of a failed train |
| the GitHub App | `contents` and `pull_requests`, write, on the GitOps repository | the promotion pull request |

Do not give the account `create`, `update`, `delete` or `*`.

**The rollback** of a failed train takes each application back to the deployment before the current one, from
its Argo CD history. Argo CD refuses it for an application with automated sync, and there is nothing to go
back to before its second deployment: Tranibor then says so, and you revert the pull request instead.

## In Tranibor

Project settings, **Connections**, **CD**, type **Argo CD**. Two values are enough for most projects:

| Field | Example | Where it comes from |
| :-- | :-- | :-- |
| **Argo CD address** (`base_url`) | `https://argocd.example.com` | your browser's address bar, without what follows the host |
| **token** | `eyJhbGciOi…` | step 3 |
| **GitOps repository** (`gitops_repo`) | `acme/gitops` | blank when the project declares one |
| **Applications directory** (`path_prefix`) | `apps` | blank when the folders are under `apps/` |
| **Application name pattern** (`app_pattern`) | blank | not read yet |

**Which applications.** The names are the project's, in `delivery.gitops.apps`: by default one, the project's
slug. Each name must be **both** a folder of the GitOps repository and the name of an Argo CD application. No
screen edits that list yet: change it through the API, `PATCH {{api_url}}/api/v1/projects/<id>`.

## Test it

Press **Test**. It checks the address, then that the token is accepted and sees at least one application; the
answer gives the version of Argo CD and the number of applications. It does not check the GitOps repository: the
first promotion, on an application you can afford to break, does.

To check the token without Tranibor:

```sh
curl -H "Authorization: Bearer <token>" \
  https://argocd.example.com/api/v1/applications/billing
```

## When it fails

| What you see | Why | What to do |
| :-- | :-- | :-- |
| `401`, `no session information` | the token is wrong, incomplete, expired or deleted | generate another (step 3) |
| shows it no application | the account has no right on any application | check the two lines of step 2 and the project's name |
| `403`, `permission denied` on an application | no right on it, **or no application of that name**: Argo CD answers the same | compare with `argocd app list` |
| the test did not answer, or a connection error | the platform does not reach Argo CD: a private address, a closed network rule | ask whoever deployed the platform to open it |
| a certificate error | Argo CD's certificate is signed by an internal authority | serve one the platform trusts |
| no pull request | the GitHub App is not installed on the GitOps repository, or cannot write to it | install it there |
| a pull request that changes `releases/` only | no `kustomization.yaml` at the expected path | compare with the layout under **Before you start** |
| Argo CD's events do nothing | a missing label, or another secret | step 4 |
