---
id: connector.cd.argocd
title: Read Argo CD while a project is provisioned
applies_to: {connector: cd/argocd}
audience: operator
version: 4
reviewed: 2026-12-16
vendor_docs:
  - {title: "Argo CD: local accounts and API tokens", url: "https://argo-cd.readthedocs.io/en/stable/operator-manual/user-management/"}
  - {title: "Argo CD: RBAC", url: "https://argo-cd.readthedocs.io/en/stable/operator-manual/rbac/"}
  - {title: "Argo CD: project roles and their tokens", url: "https://argo-cd.readthedocs.io/en/stable/user-guide/projects/#project-roles"}
egress: []
values: []
fields:
  base_url: "what you type in the browser to open Argo CD, without a path: https://argocd.example.com"
  gitops_repo: "leave it blank: only the removed release train wrote to this repository"
  path_prefix: "leave it blank: only the removed release train read it"
  app_pattern: "leave it blank: not read yet"
  token: "the API token of the account made for Tranibor in Argo CD (step 3 of the setup procedure); it starts with eyJ"
---

## Before you start

**Is this the connector you need?** It serves one thing: the provisioning step `argocd.wait_synced`, which some
project templates declare. When such a project is created, it reads the health of the project's own Argo CD
application and fails if the application is missing or degraded.

| You want | What to set up |
| :-- | :-- |
| Deploy with Argo CD once a person approved, from a workflow | the `gitops-argocd` plugin (Library, Plugins), not this connector |
| Agents that read applications, explain a drift, or sync after an approval | the same plugin |
| A project template whose provisioning names `argocd.wait_synced` | this connector |

The release train, which promoted through this connector, was removed. A workflow deploys with the action effect
`gitops.sync`, through the plugin.

**What you need at hand:**

- The right to edit two ConfigMaps of Argo CD, `argocd-cm` and `argocd-rbac-cm`, or someone who has it.
- The `argocd` command line, signed in as an administrator: `argocd login argocd.example.com`.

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

### 2. Give it the right to read your applications

Open the rights, and **add** these two lines at the end of `policy.csv`. Keep what is already there: it holds
everybody's rights.

```sh
kubectl -n argocd edit configmap argocd-rbac-cm
```

```yaml
data:
  policy.csv: |
    p, role:tranibor, applications, get, shop/*, allow
    g, tranibor, role:tranibor
```

The first line lets a role read every application of the project `shop`; the second gives that role to the
account. Repeat the first line for each other project.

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

## Permissions

| Who | Right | What for |
| :-- | :-- | :-- |
| the Argo CD account | `applications, get` on your project | the test, and the health of the application |

Do not give the account `create`, `update`, `delete` or `*`: nothing here writes to Argo CD.

## In Tranibor

Project settings, **Connections**, **CD**, type **Argo CD**. Two values are enough:

| Field | Example | Where it comes from |
| :-- | :-- | :-- |
| **Argo CD address** (`base_url`) | `https://argocd.example.com` | your browser's address bar, without what follows the host |
| **token** | `eyJhbGciOi…` | step 3 |
| **GitOps repository**, **Applications directory**, **Application name pattern** | blank | nothing reads them any more |

## Test it

Press **Test**. It checks the address, then that the token is accepted and sees at least one application; the
answer gives the version of Argo CD and the number of applications.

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
| the provisioning says `is not synced: Missing` | Argo CD has no application of that name yet | look at the application in Argo CD, then resume the provisioning |
