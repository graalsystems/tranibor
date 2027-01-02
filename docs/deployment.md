# Deployment

Tranibor ships as a Helm umbrella chart with four workloads — API, web, Temporal workers,
and an optional MCP tools sidecar — plus four dependencies it can either **embed** or
**consume**.

## Prerequisites

| | Minimum | Notes |
| :-- | :-- | :-- |
| Kubernetes | 1.29 | The chart declares `kubeVersion: ">=1.29.0-0"`: Helm and Argo CD refuse to render it for an older cluster, because the default agent isolation (`container`) runs the agent as a native sidecar. `spec.suspend` on Jobs (GA in 1.24) queues runs. A managed cluster: [On a managed cluster](#on-a-managed-cluster) |
| Kubernetes, for hosted agents | 1.29 | A hosted agent runs as a native sidecar; below 1.29 its versions are refused (`hosted_unsupported_cluster`, [hosted agents](hosted-agents.md)) |
| Helm | 3.12 | The chart is also published as an OCI artifact |
| PostgreSQL | 15 | Embedded single instance for a bench, an operator in production |
| Temporal | 1.22 | Embedded dev server for a bench, a cluster in production |
| An OIDC provider | — | Keycloak in our deployments; any OIDC issuer works |
| The agent-sandbox operator | v1.0.6 | **Required by default.** `global.runner.executor` defaults to `agent_sandbox`, and the chart refuses to render when the cluster lacks the `extensions.agents.x-k8s.io/v1beta1/SandboxTemplate` API; its CRDs are cluster-scoped, so a platform team installs it ([the `agent_sandbox` executor](#the-agent_sandbox-executor-the-default)). Not needed with `global.runner.executor: k8s_job` |
| External Secrets Operator | — | **Required by default.** `global.externalSecrets.enabled` is `true`: the chart renders an `ExternalSecret` (`external-secrets.io/v1` when the cluster serves it, else `v1beta1`; `global.externalSecrets.apiVersion` decides when set) against the `ClusterSecretStore` named by `global.externalSecrets.storeRef`. Optional with `global.externalSecrets.enabled: false`, when the tenant provides the Secrets itself ([Secrets](#secrets)) |
| An object store | — | Needed for **file artifacts** (decks, spreadsheets, images; `global.objectStore`; AWS S3, RustFS, MinIO, Ceph, Azure Blob Storage, Google Cloud Storage). Only the API talks to it. The chart renders without one; an in-memory store (`memory://` URL, or `TRANIBOR_FAKES=1`) is for a bench and is lost on restart |
| All of the above in one install | — | `values/all-in-one.yaml` embeds the OIDC provider and the object store, draws the Secrets and uses `k8s_job` ([All in one](#all-in-one)); a cluster then needs only a default StorageClass |
| Kyverno | 1.12 | **Optional for the chart**: nothing in the chart's default render needs it (`hostedCosignPolicy` renders a Kyverno `ClusterPolicy` only when switched on). Needed only to install the admission policies of `infra/policies` ("Installing the admission policies", under *Running agent stages*) |

Optional but recommended in production: a model gateway (LiteLLM), a memory service
(Ecphoria), Tekton for CI, Argo CD for CD, gVisor as a `RuntimeClass` for agent sandboxes.

## Before installing: check the cluster

The chart can only assume what the cluster gives: `helm template` and Argo CD render offline, where a
`lookup` answers nothing. `tranibor cluster check` asks the cluster itself, through your kubeconfig's
current context (or `--context`), before the first install:

```bash
tranibor cluster check -f my-values.yaml          # the settings come from the values you will install
tranibor cluster check --executor k8s_job --no-monitoring --json
```

| Check | Fails when | The fix it names |
| :-- | :-- | :-- |
| `kubernetes-version` | the API server is older than 1.29 (native sidecars: the agent's own container, hosted agents) | upgrade the control plane, then the nodes |
| `agent-sandbox-crds`, `agent-sandbox-version` | `executor: agent_sandbox` and the operator's `v1beta1` APIs are not served, or its controller is not the pinned v1.0.6 | install the pinned operator (`infra/operators/agent-sandbox`), or `global.runner.executor: k8s_job` |
| `runtime-class` | `global.runner.runtimeClass` names a class the cluster lacks (it lists the ones it has) | install the runtime and its class, or leave the setting empty |
| `default-storage-class` | no StorageClass is marked default | the `kubectl patch storageclass` line, or a provisioner |
| `monitoring-crds` | `monitoring.serviceMonitor` or `alerts` is on and the flavour's CRDs are absent | install the operator's CRDs, or turn both off |
| `network-policy-enforced` | the API server accepts a deny policy and the pod it denies still reaches a server pod | a CNI that enforces NetworkPolicy (Calico, Cilium, the provider's setting) |
| `egress-gate` | a new pod with the runner's labels and policy still reaches the gate's `target` at its deadline: every agent pod would exit 115 ([The egress gate](#the-egress-gate)) | the same engine, or a longer `deadlineSeconds` |
| `object-store` | given an endpoint (`--object-store-endpoint`, or `global.objectStore.endpoint` when not embedded), a pod cannot open a connection to it | the endpoint and the firewall between them |

A check that does not apply to the settings (another executor, no RuntimeClass, monitoring off, the gate
off, no endpoint) says `not applicable` and why. The command exits 1 when any check fails, 2 when it cannot
reach the API server.

The last three checks need pods, so the command creates one namespace of its own
(`tranibor-preflight-…`), a NetworkPolicy that mirrors `tranibor-runner-egress` (DNS to the resolver `networkPolicies.dns`
names in the values files given with `-f`, `kube-system` by default; nothing else), and three small pods admitted under the `restricted` Pod Security level: a server, a probe
under no policy (the baseline: without it, "denied" could mean "down"), and a probe with the runner pods'
labels, which runs the egress gate's own loop (three failed attempts in a row, one-second connection
timeouts, 0.25 s apart) against the gate's target, then against the server. The namespace is deleted at the
end, failure or not. The pods' image is `registry.k8s.io/e2e-test-images/agnhost:2.56`, the Kubernetes
project's network test image; `--probe-image` names a mirror where the nodes cannot pull it, and
`--read-only` starts no pod at all (the three checks are then not applicable). The account needs to read
the cluster's APIs, Deployments, RuntimeClasses and StorageClasses, and to create and delete a namespace.

What it was run on (2026-11-25, kind v0.30.0, node image v1.34.0): with kind's default `kindnet`,
`network-policy-enforced` fails ("NetworkPolicy is not enforced") and `egress-gate` fails (`1.1.1.1:443`
still reached after 30 s); with Calico v3.28.2 (as `make cluster-up` installs it), both pass, the gate
closed after 3.5 s with no attempt through. `tests/cluster/test_cluster_preflight.py` holds both outcomes.
A Helm test hook is not shipped: run from inside the release, the check would need a service account
allowed to create a namespace and to read cluster-scoped APIs, rights the chart grants nobody.

## Where the platform is proved

A kind of cluster is **supported** when its proof ran green in the last 30 days, **tested** when it ran
green once (longer ago, or without a recorded date), and **unknown** when it never ran. The table below is
written by `make docs-support` from `docs/support/clusters.yaml`, which holds each proof's date and evidence;
the word is computed from the date, never written by hand, and `tests/docs/test_support_matrix.py` refuses
this page when it differs from the record, and any page that calls a provider supported without a
`supported` entry. A managed cloud is not claimed before its proof (plan 2026-11-25, stream S87).

<!-- support-matrix:begin (generated by `make docs-support` from docs/support/clusters.yaml) -->

| Cluster | Distribution | Sandboxed runtime | NetworkPolicy engine | Executors | Last green proof | Word |
| :-- | :-- | :-- | :-- | :-- | :-- | :-- |
| The first operator's dev cluster (bare metal) | k3s 1.31 | gVisor (`gvisor` RuntimeClass) | Cilium 1.16 | `agent_sandbox`, `k8s_job` | 2026-11-21, 0.27.17: real agent runs on both executors, the agent's own container under gVisor, the egress gate, the operator's suspension and resumption (`docs/plan/status/S65.md`, `docs/adr/0146-the-runner-and-the-agent-do-not-share-a-container.md`) | **supported** |
| The first operator's production cluster (bare metal) | k3s 1.31 | gVisor (`gvisor` RuntimeClass) | Cilium 1.16 | `agent_sandbox`, `k8s_job` | 2026-11-20, 0.27.16: real agent runs on the warm pool and on k8s_job, the agent's own container under gVisor (`docs/plan/status/S65.md`, `docs/adr/0146-the-runner-and-the-agent-do-not-share-a-container.md`) | **supported** |
| kind (CI and development) | kind, Kubernetes 1.34.0 | runc | Calico 3.28.2 | `k8s_job` | 2026-11-27, chart 0.30.0 with S87-09, images built from that tree: tools/cluster-proof/proof.sh from a clean install - the preflight, the all-in-one chart (with tools/cluster-proof/small-node.yaml), an agent pod's reach, the object store, the egress gate's first packets, the agent's own container, one work item to approved (S87-09); before it, the outposts end to end and the hosted pods on k8s_job (S41-24) (`docs/plan/status/S87.md`, `docs/plan/status/S65.md`, `docs/plan/status/S41.md`) | **supported** |
| One k3s node (the single-node profile) | k3s v1.35.5 in k3d 5.9.0 | runc | k3s's embedded kube-router | `k8s_job` | 2026-11-18, main at c8cb64fdc: install, a work item to approved, backup, the node destroyed, restore (`tools/single-node/proof.sh`) (`docs/plan/status/S80.md`, [run](https://github.com/graalsystems/tranibor/actions/runs/44275902560)) | **supported** |
| Azure Container Apps, the ACA executor alone (no installation of the platform on Azure) | Container Apps jobs, Consumption environment | Container Apps | none | `aca` | 2026-11-25, 0.29.4 (runner image with `launcher --until-file`, built from this tree): the executor's own two-container job on a real subscription (francecentral), the agent's container out of the runner's secrets, the execution ending with the runner (S87-07, S87-08); the six earlier live tests of S13-05 (`docs/plan/status/S87.md`, `tests/live/test_aca_two_containers_live.py`, `docs/runbooks/aca-live.md`) | **supported** |
| Amazon EKS | — | — | — | — | never run | **unknown** |
| Google GKE | — | — | — | — | never run | **unknown** |
| Azure AKS | AKS 1.35.9, Azure Linux 3.0 nodes (2 x Standard_D4s_v3) | Kata (`kata-vm-isolation`, AKS pod sandboxing) | Cilium (Azure CNI powered by Cilium, overlay) | `k8s_job` | 2026-11-25, chart 0.29.4 with S87 (values/all-in-one.yaml + values/aks.yaml): tools/cluster-proof/proof.sh from a clean install - the preflight, the chart, an agent pod's reach, the egress gate's first packets under Kata, the agent's own container under Kata, one work item to approved (S87-13) (`docs/support/evidence/2026-11-25-aks.md`, `docs/plan/status/S87.md`) | **supported** |
| Red Hat OpenShift | — | — | — | — | never run | **unknown** |
| Scaleway Kapsule | — | — | — | — | never run | **unknown** |
| OVHcloud Managed Kubernetes | — | — | — | — | never run | **unknown** |

<!-- support-matrix:end -->

**The install proof.** `tools/cluster-proof/proof.sh`, given a kube context and the site's domain, runs the
preflight above, installs the chart (`values/all-in-one.yaml`, then a provider profile and the files you
give), checks from a pod with an agent's labels that the API, the gateway, the memory and the egress proxy
open and PostgreSQL, Temporal and the object store do not, writes, reads back and deletes an object through
the API's own object store settings, checks that an agent pod's first packet out is refused (the egress
gate), runs the agent-isolation probe under the deployment's RuntimeClass, and carries one work item to
`approved` (its agent simulated). Whatever the outcome it removes the release and its namespace
(`PROOF_KEEP=1` keeps them), keeps the evidence (and, on a failure, every pod's description and logs), and
archives it as `<PROOF_EVIDENCE>.tar.gz`. `tools/cluster-proof/cluster.sh up kind|k3d <name> <domain>` makes
a throwaway local cluster what a managed one gives (Calico on kind, k3s's own engine on k3d; a default
IngressClass; the site's names resolving from the pods to the ingress controller) and loads the images
of a commit (`PROOF_LOAD_IMAGES`, with `PROOF_IMAGE_TAG`). The profile is sized for 8 vCPU: on a 4 vCPU
node, add `tools/cluster-proof/small-node.yaml`, which lowers only the platform's CPU requests so that an
agent pod is scheduled beside it. The `cluster-proof` CI job runs both, on kind and on k3d.

## Install

```bash
helm upgrade --install tranibor oci://ghcr.io/graalsystems/charts/tranibor \
  --version 0.34.8 --namespace tranibor --create-namespace \
  -f my-values.yaml
```

Images are published under `ghcr.io/graalsystems/tranibor-{api,orchestrator,web,tools,runner,laya,outpost}`,
multi-arch and signed; the chart is published as `oci://ghcr.io/graalsystems/charts/tranibor` and, for the
window, under its former name `…/charts/choregos`, with the same content. The former image names,
`choregos-*`, carry the same digests for the ADR 0176 window (see "Upgrading past 0.27.13"); the chart's
defaults name the `tranibor-*` ones (see "Upgrading to 0.30.0: the chart takes the name tranibor").
The published packages are public: pulls are anonymous. The chart's `global.imageTag` follows the chart
version.

## On a managed cluster

What the chart assumes about a cluster is a setting, or follows the cluster (S87-16). **What follows
has not been run on EKS, GKE, AKS or OpenShift**: the provider values come from their
documentation, and the chart's tests render them (`tests/charts/test_cluster_assumptions.py`). Only a
run on each provider proves them; the support matrix says which have one.

| What | The setting | Default |
| :-- | :-- | :-- |
| The Kubernetes version | `kubeVersion: ">=1.29.0-0"` in `Chart.yaml`: Helm and Argo CD refuse an older cluster before anything is applied. `-0` admits the providers' suffixed versions (`v1.29.4-eks-…`, `v1.30.5-gke.…`) | — |
| The cluster's resolver | `networkPolicies.dns`: `namespace`, `podLabels` (its pods, as `matchLabels`), `cidrs` (addresses no namespace holds), `ports` (`[{port, protocol}]`, for every policy at once). An empty `namespace` with no `cidrs` fails the render. The policies the platform writes itself follow it too (#2277): the chart renders it into the ConfigMap `tranibor-dns-policy`, which the API and every worker read as `TRANIBOR_DNS_POLICY`, so a plugin server's NetworkPolicy (and its CiliumNetworkPolicy's `dns` rule) and a project namespace's `allow-platform-egress` and `tranibor-egress-out` open the same resolver. It is rendered whether or not `networkPolicies.enabled` is, and `global.extraEnv` may not set it | `kube-system`, every pod, no address; UDP 53 for the platform's own pods, UDP and TCP 53 for the runner pods, the egress proxy, the outposts' door and the builder (what each policy always opened). Written by code: UDP and TCP 53 for a plugin server, UDP 53 for a project namespace, and with Cilium CoreDNS's pods (`k8s-app: kube-dns`) on 53, as before |
| The Prometheus Operator's types | `monitoring.skipCrdCheck`: rendered when the cluster serves them, or when this says so for an offline render ([Verifying an installation](#verifying-an-installation)) | `false` |
| TLS on an Ingress | `tranibor-api.ingress.tls`, `tranibor-web.ingress.tls` (`kind: ingress`): the Ingress's `spec.tls`, as written | `[]` |
| The outposts door's timeouts | `global.outposts.door.ingressController` (`ingress-nginx` or `""`) and `global.outposts.door.annotations`, verbatim ([Outposts](#outposts-adrs-0147-0149)) | `ingress-nginx` |
| The External Secrets API | `global.externalSecrets.apiVersion`: `external-secrets.io/v1` or `…/v1beta1`; empty follows the cluster ([Secrets](#platform-secrets-from-vault-external-secrets-operator)) | empty: `v1` when served, else `v1beta1` |
| What the platform reaches outside the cluster | `networkPolicies.platformEgress`: egress rules, as written, for the platform's own pods (commented examples in `values.yaml`) | `[]`: the platform team opens it its own way |

**What to open, per provider.** The chart's policies deny egress by default. Beside DNS, the API and
the workers call the Kubernetes API server to start agent pods, and the platform reaches its managed
services (the database, the object store, the identity provider, the model gateway) wherever they
live. A NetworkPolicy names addresses, not hosts, and matches the API server's endpoint address after
the `kubernetes` Service is translated (some policy engines also want the Service's ClusterIP):

| Provider | DNS (`networkPolicies.dns`) | The API server (`platformEgress`, TCP 443) | Managed services |
| :-- | :-- | :-- | :-- |
| EKS | the defaults (CoreDNS in `kube-system`) | the cluster endpoint's private addresses (`kubectl get endpoints kubernetes`) | RDS on 5432, S3 and the identity provider on 443 (a VPC endpoint's addresses where there is one) |
| GKE | the defaults; with NodeLocal DNSCache, `cidrs: ["169.254.20.10/32"]` beside them | the control plane's endpoint (its private endpoint on a private cluster) | Cloud SQL on 5432 (its private IP), Cloud Storage on 443 |
| AKS | the defaults | the API server's FQDN, resolved to its addresses (on a private cluster, its private endpoint) | Azure Database for PostgreSQL on 5432, Blob storage on 443 (Azure Blob has no S3 API: the object store needs an S3-compatible service) |
| OpenShift | `namespace: openshift-dns`, `ports: [{port: 5353, protocol: UDP}, {port: 5353, protocol: TCP}]`: its DNS pods listen on 5353 | the API server's endpoint addresses on 6443 | as for the cluster's own network |

```yaml
# OpenShift, from its documentation (not run):
networkPolicies:
  dns:
    namespace: openshift-dns
    ports: [{ port: 5353, protocol: UDP }, { port: 5353, protocol: TCP }]
  platformEgress:
    - to: [{ ipBlock: { cidr: 203.0.113.10/32 } }]   # the API server's endpoint address
      ports: [{ protocol: TCP, port: 6443 }]
    - to: [{ ipBlock: { cidr: 10.20.0.0/24 } }]      # a managed PostgreSQL
      ports: [{ protocol: TCP, port: 5432 }]
global:
  outposts:
    door:
      ingressController: ""
      annotations: { haproxy.router.openshift.io/timeout: 60s }
```

Under another Ingress controller, the door's equivalents of ingress-nginx's read timeout and buffering
are that controller's: for example NGINX Inc.'s `nginx.org/proxy-read-timeout: "60s"` and
`nginx.org/proxy-buffering: "false"`, or OpenShift's router `haproxy.router.openshift.io/timeout: 60s`
(from their documentation, not run).

### Provider profiles

`charts/tranibor/values/{gke,eks,aks}.yaml` hold what differs per provider and nothing else, each value
commented with the cluster setting it relies on. A profile is layered on the all-in-one profile and before
the site's own file:

```bash
helm install tranibor charts/tranibor -n tranibor --create-namespace \
  -f charts/tranibor/values/all-in-one.yaml -f charts/tranibor/values/<gke|eks|aks>.yaml -f my-site.yaml
```

| Profile | Agent pods' RuntimeClass (`global.runner.runtimeClass`) | Routes | DNS, volumes | What the cluster needs | Proved |
| :-- | :-- | :-- | :-- | :-- | :-- |
| `gke.yaml` | `gvisor` (GKE Sandbox) | the API and the console as HTTPRoutes on the operator's Gateway (class `gke-l7-global-external-managed`); Keycloak through GKE's Ingress (annotation `kubernetes.io/ingress.class: gce`) | NodeLocal DNSCache's `169.254.20.10/32` beside kube-dns; the default `standard-rwo` | `--enable-dataplane-v2`, `--addons NodeLocalDNS`, `--gateway-api=standard`, a node pool with `--sandbox type=gvisor --image-type cos_containerd` beside a non-sandbox one | the render only |
| `eks.yaml` | `""`: runc, the cluster's default (EKS has no managed sandboxed runtime); the agent is separated by its own container | one ALB (`alb`, `target-type: ip`, one `group.name`) for the API, the console and Keycloak | the defaults; `gp2` for every volume (a cluster made on 1.30 or later has no default StorageClass) | the VPC CNI add-on with `{"enableNetworkPolicy": "true"}`, the AWS Load Balancer Controller, the EBS CSI driver add-on | the render only |
| `aks.yaml` | `kata-vm-isolation` (AKS pod sandboxing) | the application routing add-on's class, `webapprouting.kubernetes.azure.com` | the defaults; the default `managed-csi` | `--os-sku AzureLinux --workload-runtime KataVmIsolation`, `--network-dataplane cilium`, `az aks approuting enable` | the render, and installed on AKS 1.35 (S87-13) |

**What the tests prove** (`tests/charts/test_provider_profiles.py`): each profile renders on the all-in-one
profile and kubeconform accepts every object, strictly, with no schema skipped (the HTTPRoutes against a
pinned CRD catalogue); a profile that names a RuntimeClass puts it on the warm pool's template (the runner's
container and the agent's own container, one pod) and hands it to the API and every worker, from which a
`k8s_job` Job's pod takes it; and no profile changes `global.runner.agentIsolation` (`container`), its opt-out,
the executor or the egress gate. **What they do not prove**: that a GKE or EKS cluster runs the profile; no such
cluster ran it, and the support matrix above says so. The questions a run there answers first (S87-11, S87-12):
whether GKE Sandbox refuses or ignores the agent pods' `seccompProfile: RuntimeDefault`, the GKE Gateway's
health check of the API (`/` unless a HealthCheckPolicy says otherwise), Keycloak's behind GKE's Ingress, and
the VPC CNI's timing on a new agent pod's policy (the egress gate stays on).

## Dependencies: embedded or external

Each dependency has an `embedded` switch, in the spirit of the Bitnami charts. **The default
is external** for all four — a serious installation brings its own PostgreSQL operator,
Temporal cluster and gateway.

```yaml
global:
  database:
    embedded: false                 # true deploys a single-instance PostgreSQL
    host: choregos-pg-rw.choregos-data.svc
    port: 5432
    name: choregos
    user: choregos
    secretRef: choregos-db          # key `url`
    passwordSecret: ""              # or an operator secret holding only the password
  temporal:
    embedded: false
    address: temporal-frontend.choregos-temporal.svc:7233
    namespace: default
  gateway:
    embedded: false                 # true deploys LiteLLM
    url: http://litellm.choregos-gateway.svc:4000
    secretRef: choregos-gateway-secrets   # key `master-key`
    egressCidrs: []                 # embedded, under network policies: where LiteLLM calls its providers on 443
                                    # (`tranibor-litellm-egress`); empty = the Internet minus private ranges
  memory:
    embedded: false                 # true deploys Ecphoria
    url: http://ecphoria.choregos-memory.svc:8432
    tokenSecret: ""                 # key `token`, empty means no auth header
    scopedById: ""                  # the by-id memory tools: empty = on when embedded (Ecphoria >= 0.2.7), off when external
  objectStore:                      # file artifacts: decks, spreadsheets, images (ADR 0049)
    kind: s3                        # s3 (default), azure-blob or gcs (S87-17)
    url: s3://tranibor              # bucket and optional prefix (azblob://container/prefix, gs://bucket/prefix)
    endpoint: ""                    # an S3-compatible server (RustFS, MinIO); empty means AWS
    region: us-east-1
    secretRef: ""                   # keys `access-key`, `secret-key`; read by the API only
```

Only the API reads and writes the object store: a runner hands its files to the internal API
under its run token and never holds the store's keys. Under `TRANIBOR_FAKES=1` (or with a
`memory://` URL) the store is in memory and lost on restart.

Since 0.27 the API also deletes objects (the bytes of a task artifact when a person or a subject is erased,
and when the retention purge removes an expired one): the store's credentials need `s3:DeleteObject` on the
prefix. Without it an erasure of an assistant's data that holds a file artifact answers 502 and erases
nothing, and the purge keeps the expired rows and retries them at every pass.

An empty `endpoint` means AWS, and without `secretRef` the calls are unsigned: nothing fails at install, and
the first run that writes a file loses its run. The project's readiness (`object-store` item, `docs/usage.md`)
probes the bucket when a workflow declares a file output and names the cause.

#### The object store and the pod's identity (S87-17)

`global.objectStore.kind` picks the protocol, read as `TRANIBOR_OBJECT_STORE_KIND` for the API and the
workers (the two processes that read the store). Each kind takes keys from `secretRef` for a bench, or the
cloud identity of its pod, with no key in a Secret, for a managed cloud. The identity is bound through
`global.serviceAccount.annotations`, which the chart puts on the `tranibor-api` and `tranibor-orchestrator`
service accounts.

| `kind` | `url` | `endpoint` | `secretRef` keys (a bench) | Without `secretRef`: the pod's identity |
|:--|:--|:--|:--|:--|
| `s3` (default) | `s3://bucket/prefix` | empty for AWS; RustFS, MinIO, Ceph | `access-key`, `secret-key` | **EKS IRSA**: annotation `eks.amazonaws.com/role-arn`; EKS sets `AWS_ROLE_ARN` and `AWS_WEB_IDENTITY_TOKEN_FILE`, and the API exchanges the projected token at STS (`AssumeRoleWithWebIdentity`, regional endpoint, `AWS_ENDPOINT_URL_STS` overrides it). **EKS Pod Identity**: an association for the service account; EKS sets `AWS_CONTAINER_CREDENTIALS_FULL_URI` and `AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE`. Tried in that order |
| `azure-blob` | `azblob://container/prefix` | **required**: `https://<account>.blob.core.windows.net` | `account-key` or `sas-token` (both optional, the first present wins) | **Azure Workload Identity**: annotation `azure.workload.identity/client-id`; the chart labels the pods `azure.workload.identity/use: "true"` so that the webhook sets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_FEDERATED_TOKEN_FILE`. The managed identity needs `Storage Blob Data Contributor` on the container |
| `gcs` | `gs://bucket/prefix` | empty for Google's | refused: HMAC keys are the `s3` kind with `endpoint: https://storage.googleapis.com` | **GKE Workload Identity**: annotation `iam.gke.io/gcp-service-account`; the API asks the metadata server for the token. The Google service account needs `roles/storage.objectUser` on the bucket |

Temporary credentials (IRSA, Pod Identity) are signed with their session token, sent as
`x-amz-security-token`; every temporary credential or token is cached and fetched again five minutes
before it expires, and the projected token files are read again at each fetch. The readiness probe lists
at most one object under the prefix for `azure-blob` and `gcs` (it needs only the right to list, which the
roles above grant), and is a `HEAD` on the bucket for `s3`, as before.

The chart refuses a `url` whose scheme is not the kind's, `azure-blob` without `endpoint`, `gcs` with a
`secretRef`, `embedded: true` with another kind than `s3`, and `backup.objectStore: true` with another kind
than `s3` (the backup copies the store through rclone's S3 remote: back up a Blob container or a GCS bucket
with the cloud's own versioning or replication).

What this is proved by, and what it is not: the conformance suite (`tests/conformance/object_stores`) runs
the same contract against the in-memory fake and against an emulator of each protocol on every CI run, and,
with `TRANIBOR_TEST_OBJECT_STORE_DOCKER=1`, against **Azurite** (shared key, a wrong key refused),
**fake-gcs-server**, and **RustFS** with static keys and with temporary keys from its STS, signed with their
session token (the same keys without it, or with another one, are refused). The three identity flows are
proved against scripted transports only (`packages/adapters/tests/test_object_store_identity.py`): **no AWS,
Azure or Google account ran this**. Each cloud's identity is proved on its cluster by S87-11 to S87-13.

Turning all four on gives a self-contained bench on a single node:
`-f charts/tranibor/values/local.yaml`.

### The embedded Temporal as an operator runs it ([ADR 0195](adr/0195-the-core-ships-the-generic-deployment-an-operators-repository-keeps-its-values.md))

`global.temporal.embedded=true` renders the `tranibor-temporal` subchart, in one of two modes.

```yaml
global:
  temporal: { embedded: true, serviceName: temporal-frontend }
tranibor-temporal:
  mode: server                       # `dev` (start-dev, SQLite: a bench) or `server` (auto-setup, PostgreSQL)
  database:                          # `server` only; empty host/user/secret: `global.database`
    host: choregos-pg
    user: temporal
    passwordSecret: { name: temporal.choregos-pg.credentials.postgresql.acid.zalan.do, key: password }
    skipCreate: true                 # the operator's PostgreSQL already created `temporal` and `temporal_visibility`
    tls: { enabled: true }
  tls:
    enabled: true
    certManager: { enabled: true }   # self-signed issuer -> CA -> server and client certificates
```

- `dev`: `server start-dev` on SQLite. With `tls.enabled` it listens on 127.0.0.1:7234 and an nginx relay
  holds the pod's port 7233 with the server certificate (start-dev has no TLS option).
- `server`: `temporalio/auto-setup`, the four services in one pod, persistence on PostgreSQL. The pod holds
  no data: a restart cuts the workflows for about 30 s and the clients resume alone. The chart renders
  no Temporal claim, and the scheduled backup mounts none: Temporal's databases (`database.name`,
  `database.visibilityName`) are in the backup's `pg_dump` when they are on the embedded PostgreSQL, and
  backed up by whoever runs the PostgreSQL otherwise (the operator's, or `database.host`) (#2156).
  `server.numHistoryShards` is **immutable** once the database is initialised.
- A serious environment (`staging`, `prod`) refuses the embedded Temporal in `dev` mode only.
- **Adopting what already runs.** `global.temporal.serviceName` keeps the Service name clients dial;
  `persistence.existingClaim` keeps the SQLite volume (the chart then renders no claim and never touches
  it, and the scheduled backup and restore mount that claim too); `tls.serverSecretName`, `tls.clientSecretName` and `tls.certManager.namePrefix` keep the Secret and
  issuer names an earlier deployment created. Switching a running Temporal onto the chart is one
  Deployment replaced, never a database or a volume recreated: remove the old Deployment first (two
  SQLite writers corrupt the file), then let the chart's Deployment start on the same claim.
- `tranibor-temporal.tls.enabled` needs `global.temporal.tls.enabled`: the render refuses a TLS server whose
  clients would speak clear.
- **Mutual TLS on the embedded Temporal** (ADR 0183 point 5). `tranibor-temporal.tls.requireClientCert: true`
  refuses, at the handshake, a client with no certificate from the server Secret's `ca.crt`. In `dev` the
  relay verifies it (`ssl_verify_client`). In `server` mode the frontend and the internal services require
  it; they present the server certificate to each other, and so does the bootstrap CLI. The render refuses
  it without `tranibor-temporal.tls.enabled` and without `global.temporal.tls.mutual: true`, because the API
  and the workers would present nothing. With `certManager.enabled` the client Secret
  (`tls.clientSecretName`) already holds a `client auth` certificate from the same CA. Switch the clients
  first (`mutual: true`; a server that does not ask ignores the certificate), then the server. A client
  reads its certificate once, at start: a process that outlives its certificate (`certManager.duration`,
  90 days by default, renewed 30 days before) must be restarted.
- **The dev UI off the network.** `tranibor-temporal.ui.loopbackOnly: true` binds the UI to the pod's loopback
  and drops port 8233 from the pod and the Service. `kubectl port-forward` still reaches it, after Kubernetes
  has authenticated the person. The UI has no login, and its write actions (terminate, signal, reset) are on.
  With TLS, the readiness probe then runs `temporal operator cluster health` inside the pod, because the
  frontend is on loopback too. For the same reason, `ui.enabled: false` with TLS is no longer refused.
- **Adopting a Deployment and its labels** (#2150). The embedded Ecphoria and the web-search pieces take
  what a site's own manifests already name: `tranibor-ecphoria.deploymentName` (the volume keeps
  `persistence.existingClaim` and the Service `global.memory.serviceName`; Deployments of the web-search
  pieces follow `tranibor-websearch.names.*`), and, per piece (`tranibor-ecphoria`,
  `tranibor-websearch.searxng|firecrawl|redis|relay`), `selectorLabels` and `podLabels`. `selectorLabels`
  **replaces** the default `app.kubernetes.io/name: choregos-<piece>` + `app.kubernetes.io/instance` in the
  pods, the Deployment's selector and the Service's selector, so a site's NetworkPolicy keeps matching; a
  selector is immutable, so it must equal the live Deployment's. `podLabels` only adds labels to the pods.
  The chart's own NetworkPolicy towards an embedded Ecphoria follows its `app.kubernetes.io/name`.
  Unset, the render is what it always was.

### The embedded LiteLLM and Ecphoria in a serious environment ([ADR 0195](adr/0195-the-core-ships-the-generic-deployment-an-operators-repository-keeps-its-values.md))

`staging` and `prod` admit `global.gateway.embedded` and `global.memory.embedded` when they rest on no bench
dependency, as they admit the embedded Temporal in `server` mode:

- **The gateway** needs `global.database.embedded=false`: its database (`tranibor-litellm.database.name`,
  default `litellm`) is on the operator's PostgreSQL, the `global.database` server or
  `tranibor-litellm.database.host`. The operator creates that database; only the embedded PostgreSQL creates
  it at initdb. On the embedded PostgreSQL the render is refused and says
  `global.gateway.embedded (on global.database.embedded, the bench PostgreSQL)`.
- **The memory** needs `tranibor-ecphoria.persistence.enabled=true` (the default): its DuckDB and SQLite
  files live on the chart's claim `<release>-ecphoria` or on the adopted `persistence.existingClaim`. Without
  it the pod writes to an emptyDir that a restart wipes, and the render is refused. The chart's scheduled
  backup (`backup.enabled`) mounts the claim Ecphoria mounts, the adopted one included (S80-27), and its pod
  runs on Ecphoria's node, as the restore's does: a `ReadWriteOnce` volume is mounted by one node at a time.
  The backup therefore serves a multi-node cluster too, on a volume tied to a node as on a network volume.
- Every other refusal stands: the embedded PostgreSQL, the Temporal in `dev` mode, `global.devSecrets`,
  `global.devLogin.enabled`, `demoFakes.enabled` and the fakes.

**Moving a running piece from your own Argo application to the chart's.** The Service, Certificate, Issuer
and PersistentVolumeClaim the chart adopts (`serviceName`, `tls.*SecretName`, `tls.certManager.namePrefix`,
`persistence.existingClaim`) are still owned by your application until you remove them from it, and a sync
of that application with pruning deletes them: the PVC with the Temporal history or the memory's files.
Before the switch, annotate each live object your application will stop rendering:

```bash
kubectl -n <namespace> annotate pvc/<claim> service/<name> argocd.argoproj.io/sync-options=Prune=false
kubectl -n <namespace> annotate certificate/<name> issuer/<name> argocd.argoproj.io/sync-options=Prune=false
```

then remove them from your application, let the chart's application take them over, and drop the
annotation once the chart's application is their only owner.

**Budget reservation** (#2181, #2182). The embedded LiteLLM runs with `disable_budget_reservation: true`
(`tranibor-litellm.budgetReservation: false`, the default): a run key's budget is checked against its
recorded spend, not against the worst case of a call in flight (its input plus `max_tokens`), which at a
frontier model's price used up a few-cent budget and refused the agent's other calls. A run can pass its
budget by the calls in flight when it is reached; `true` restores the reservation, for a gateway whose
budgets sit far above one call's worst case.

**Call detail retention.** The embedded LiteLLM writes one row per model call in `LiteLLM_SpendLogs`
(database `litellm`) and by default never deletes any. `tranibor-litellm.spendLogs.retentionDays: 30` has
LiteLLM delete the rows older than 30 days every night (`spendLogs.cleanupCron`, UTC, default `17 3 * * *`),
in batches; no LiteLLM licence is needed, and the new value restarts the gateway. The platform loses nothing
by it: it reads a key's rows while the run, the turn or the session that holds the key is alive (12 hours at
most), books the result in its own cost ledger, and the key's spend and the budgets are columns of their own,
not sums of these rows. What goes is what only these rows hold: the per-call detail on the gateway's own
screens, and the source of a manual backfill of a cost the ledger missed. Deleting frees the space for new
rows but does not shrink the files on disk (`VACUUM FULL` does, and locks the table). Export first what you
want to keep.

**Price sheets.** `tranibor-litellm.models[].modelInfo` is rendered as written, with one change: a price
`toYaml` would write as `1e-08`, which LiteLLM's YAML 1.1 reader takes for a string, is written `1.0e-08`,
so every price of a sheet, `tiered_pricing` included, is a float. A model routed to an alias at
another gateway names the provider's model behind it in `modelInfo.provider_model`
(`anthropic/claude-sonnet-5-5`): the catalogue's sync reads it and the console shows that model, with the
alias beside it. It is the platform's own key, read by nothing else; LiteLLM's `base_model` is not used
for it because it also changes how LiteLLM prices a call.

**A model whose upstream is another LiteLLM reads its prices there** ([ADR 0345](adr/0345-a-model-behind-another-gateway-takes-its-prices-and-its-model-from-it.md)).
When the embedded gateway sends a model to an alias of another LiteLLM (a platform's own gateway), that
gateway already holds the model's price sheet and the provider's model behind the alias. Writing them a second
time in `tranibor-litellm.models` lets the two copies drift apart, and every change of model or price needs a
change on both sides. Mark the entry `fromUpstream: true` and give it no price:

```yaml
tranibor-litellm:
  extraSecretEnv:
    - { name: PLATFORM_LLM_KEY, secretName: gateway-secrets, key: platform-llm-key }
  models:
    - alias: platform/strong
      model: anthropic/tranibor-claude-opus        # the provider prefix, then the alias upstream
      apiBase: "http://litellm.inference.svc.cluster.local:4000"
      apiKeyEnv: PLATFORM_LLM_KEY
      fromUpstream: true
    - alias: platform/embed
      model: openai/tranibor-embed
      apiBase: "http://litellm.inference.svc.cluster.local:4000/v1"
      apiKeyEnv: PLATFORM_LLM_KEY
      mode: embedding
      fromUpstream: true
      modelInfo: { provider_model: openai/text-embedding-3-small }   # wins over the upstream's `azure/…`
```

At each start of the pod, an init container (`from-upstream`, the LiteLLM image) asks `<apiBase>/model/info`
with the model's own key, finds the alias (the model's name after its provider prefix) and writes into the
config LiteLLM loads: every price of its sheet (`*cost*` keys, `tiered_pricing`), its limits and capabilities
(`max_*`, `supports_*`), and `provider_model`, the upstream's `litellm_params.model`. A key written in the
entry's `modelInfo` wins (a vendor's name when the upstream names its host, as Azure for an OpenAI model).
The pod's log has one line per model: `fill_from_upstream: platform/strong <- tranibor-claude-opus:
anthropic/claude-opus-5-5, 4e-06 / 2e-05 USD per token`.

- **It fails closed.** An upstream that does not answer (five tries over half a minute), that does not list
  the alias, or lists it without an input and an output price, stops the new pod from starting: a model with
  no price counts nothing against a run's budget (ADR 0004). The pod already running keeps serving (one
  replica, and a rolling update starts the new pod before stopping the old).
- **The render refuses** an entry marked `fromUpstream` that also writes a price (`inputCostPerToken`,
  `outputCostPerToken`, a `*cost*` key or `tiered_pricing` in `modelInfo`), or that has no `apiBase`.
- **A change upstream applies at the next start** of the embedded gateway: each upgrade of the chart
  restarts it. To apply a change of price or of model at once:
  `kubectl -n <namespace> rollout restart deployment/<release>-litellm`.
- An entry without `fromUpstream` renders as before: a model served by a provider directly, or by a gateway
  that is not a LiteLLM, keeps its prices in the values.


### Serving a provider through the gateway ([ADR 0350](adr/0350-a-declared-provider-can-be-served-through-the-deployment-s-gateway.md), S106-03)

The embedded gateway can route every model of a provider, not only the aliases listed in
`tranibor-litellm.models`. Declare one route per provider:

```yaml
tranibor-litellm:
  extraSecretEnv:
    - { name: OPENROUTER_API_KEY, secretName: gateway-secrets, key: openrouter-key }
  providerRoutes:
    - prefix: openrouter            # lower-case letters, digits and dashes: models are named `openrouter/<model>`
      model: "openrouter/*"         # the gateway's provider pattern the prefix maps to
      apiKeyEnv: OPENROUTER_API_KEY # the NAME of the variable that holds the provider's key
      # apiBase: https://…          # optional: the provider's own endpoint
    - prefix: openrouter-zdr        # optional second route: the same models, only through endpoints that keep nothing
      model: "openrouter/*"         # the same pattern: the upstream receives the same model id as through the first
      apiKeyEnv: OPENROUTER_API_KEY # the same key variable
```

- **The key never appears in a manifest.** The route renders `api_key: os.environ/OPENROUTER_API_KEY` and
  nothing else. The variable is supplied by the chart's existing `extraSecretEnv` (a `{name, secretName, key}`
  entry per variable, read from a Secret you manage); a route does not inherit `upstream.apiBase` or the
  upstream's key.
- **The render refuses** a route without `prefix`, `model` or `apiKeyEnv`, a prefix that is not
  `[a-z0-9-]+`, two routes with the same prefix, and a prefix that is the first segment of an alias the chart
  renders (`platform`), which would shadow the deployment's own aliases. The message names the route.
- **A change of routes restarts the gateway** (it is part of the config checksum). With no route, nothing
  changes in the rendered config.
- **Reachable is not usable.** A route makes every model of that provider reachable by the gateway. A model
  is usable only once it is an enabled entry of an organisation's catalogue: a run key lists its models
  (ADR 0350). Entries arrive disabled; an administrator enables the ones the organisation accepts. The
  provider must also be declared in the console, so that the catalogue can discover its models; a wildcard
  route is never a catalogue entry itself.
- **The zero-retention route (`openrouter-zdr`, S106-21).** A model is served by an aggregator through several
  hosting endpoints, and "zero data retention" is a property of an *endpoint*. The second route sends the same
  models with a demand that the guard writes into every request: `provider: {"zdr": true, "data_collection":
  "deny"}`. The aggregator then reaches only endpoints that declare they keep nothing, or refuses the call when
  none exists. Whatever a client sends as `provider` (top level or in `extra_body`) is deleted first, so the forced
  object is the whole object: no `order`, `only`, `ignore` or `allow_fallbacks` of the caller's. On the plain
  `openrouter/…` route a client's `provider` is removed too: routing is the platform's. What this guarantees: the
  platform asks for it on each request, and its catalogue entries (`openrouter-zdr/<id>`) state zero retention and
  no training, with the assurance `declared`. What it does not: **the aggregator's word is not a contract** (an
  organisation's data policy admits such a model for `internal` data, never `secret`); a model with no qualifying
  endpoint is refused by the aggregator at call time; and an endpoint that retains data for safety review
  (`safety_retention`) may still be reached on an account that allows it (set the account to zero retention only).
  On a provider route the caller chooses the model through the model name only: fallback models, presets,
  plugins, server tools and routing preferences are removed by the guard, a client's `extra_body` is cut to an
  allowlist of answer-shaping keys, and a model name with a routing suffix (`:online`, `:nitro`, `:floor`) is refused.
  **The route requires the guard**: the prefix alone guarantees nothing, so the chart refuses to render the route
  while `tranibor-litellm.guardrail.enabled` is false. An entry under `openrouter-zdr/` is unusable until the
  gateway lists that route (the provider's test or refresh records it), with a sentence naming the missing route.
- **How the platform recognises a served provider.** The provider's test (and the daily refresh) reads the gateway's
  model listing and takes the provider as served when it holds `<prefix>/*` or at least one model named
  `<prefix>/…` (either prefix of the kind: `openrouter` or `openrouter-zdr`); a real gateway never lists the wildcard, it expands it into the names of its own price map. The
  gateway's own listing of a provider's models is ignored on purpose: the sync of the gateway skips every name under
  a provider's prefix, whose models come only from the provider's own sync (disabled on arrival). A row under the
  prefix that an earlier gateway sync created with no provider is left as it is, and the provider's sync reports it
  as a conflict.

### Prompt caching: which gateway aliases are Anthropic ([ADR 0189](adr/0189-the-platforms-own-model-calls-cache-a-stable-prefix.md), S63-128)

The platform marks a model call's system prompt and tool list with Anthropic cache breakpoints
(`cache_control: ephemeral`) only when the model is an Anthropic-family one, and an alias such as
`platform/standard` says nothing about its provider. A model whose name contains `claude`, `anthropic/` or
`anthropic.` is recognised by its name; any other alias gets **no breakpoint** (the body is sent as it
always was) unless the deployment lists it:

```yaml
global:
  promptCache:
    models: [platform/standard, platform/strong, platform/cheap, platform/aux]   # the aliases the gateway routes to Claude
```

The chart renders the list as `TRANIBOR_PROMPT_CACHE_MODELS` (comma separated) on the API, the workers and
the migration Job; it is empty by default, and `global.extraEnv` may not set the same variable once the list
is set. List only aliases the gateway routes to an Anthropic model (directly, through Bedrock or Vertex): a
breakpoint sent to another provider is stripped by LiteLLM, but a gateway that is not LiteLLM may refuse it.

What the cache did is measured, per assistant: `tranibor_assistant_prompt_tokens_total{org,assistant,kind}`
(`kind` is `fresh`, `cache_read` or `cache_write`; the three add up to the prompt tokens booked in the cost
ledger), the "Assistant prompt tokens" panels of the costs dashboard, and one `conversation.prompt_cache` log
line per turn (numbers only). A deployment whose alias is not listed shows `cache_read` at zero.

**A run's own calls do not read this list**: no pod of a run holds it. An agent's step knows the model the
gateway declares behind its alias (`litellm_params.model` in LiteLLM's `/model/info`), and that decides. Where
it is an Anthropic-family model, a `prompt` agent marks its system prompt and its last message, and opencode
is given the alias under a key that names the family, because it marks a prompt only when the model's key or id
contains `anthropic` or `claude` (the request still names the alias). `claude-code` marks its own calls. Read a
run's `tokens_cached` on its page: zero on a Claude model after a few turns means that the gateway declares an
alias with no family in its name.

Ask's tool list is built so that the cache holds from one turn to the next and from one member to the next
([ADR 0283](adr/0283-the-prompt-cache-holds-a-stable-prefix-of-tools.md)): the tools are sorted by tier (the
connectors' tools every member gets alike first, then what is stable for a discussion, then `draft_decision` and
the web tools), the breakpoints sit at the end of the first two tiers, on the system prompt and on the last
message of the history, and a restricted read no longer changes the list (the `exports_data` writes and the web
tools stay offered and are refused at the call). The gauge `tranibor_ask_tool_definition_tokens{org}` estimates
the tokens of the shared tier. The cache's TTL is Anthropic's 5 minutes; 1 hour is a later decision.

### Self-hosted web search ([ADR 0195](adr/0195-the-core-ships-the-generic-deployment-an-operators-repository-keeps-its-values.md))

`tranibor-websearch.enabled=true` deploys what the governed `web_search` tool (the `firecrawl` connector)
calls: SearXNG, a search-only Firecrawl (`POST /v1/search`; no scrape, crawl or browser) and its Redis,
which keeps nothing. `tranibor-websearch.relay.enabled=true` adds the egress proxy's relay (ADR 0091)
from the core API image; its Secret (`relay.secretName`) holds `api-token` and `client-token`, and the
chart only references it. Service names are `<release>-firecrawl`, `<release>-searxng`, ... or the ones
set in `tranibor-websearch.names.*`. Firecrawl has no authentication when self-hosted: open no network
path to it except from the platform's namespace, and none to the internet from its pod.

SearXNG asks the engines of `tranibor-websearch.searxng.engines` (default `bing`, `startpage`, `mojeek`,
`privacywall`, measured on a cluster's egress in #2183), and only those: each listed engine is loaded and
enabled, though upstream ships most of them off. Each one is a host its egress (or the relay's) must
reach on 443: `www.bing.com`, `www.startpage.com`, `www.mojeek.com`, `www.privacywall.org`. An entry may
be a map of SearXNG engine settings with its `name` (`{name: mojeek, timeout: 8}`).

Brave is not in the list on purpose (#2183, #2184): its engine in the pinned SearXNG returns result links
with no host (`http:///go/v1/<token>`, Brave now cloaks them; searxng/searxng#6967). The platform does not
pass such a hit on: `web_search` drops any result whose link names no host, so an agent may get fewer
than `max_results`. This is about the SearXNG engine; the `brave` connector (Brave Search API,
`api.search.brave.com`) is a different backend.

### Temporal over TLS, payloads encrypted ([ADR 0183](adr/0183-temporal-over-tls-payloads-encrypted.md))

Temporal keeps every workflow's inputs, results, signals and failure messages: ticket text, agents'
results, people's decisions. TLS is **off by default** (dev, kind, compose) and is switched on in the chart.
The payload codec is **on by default** ([ADR 0220](adr/0220-one-temporal-key-per-organisation-encryption-on-by-default.md)):
the API and every worker queue receive the same settings, because a payload one process encrypts must be
decrypted by the others.

```yaml
global:
  temporal:
    address: temporal-frontend.choregos-temporal.svc:7233
    tls:
      enabled: true
      secretName: temporal-client   # `ca.crt`; with `mutual: true` also `tls.crt` and `tls.key`
      mutual: true
      serverName: ""                # when the frontend's certificate does not name the address's host
    codec:
      enabled: true                 # the default
      secretName: temporal-codec    # empty: the chart draws `<release>-temporal-codec` (see below)
      key: keys                     # entry of the Secret: `k2:<base64 32 bytes>,k1:<...>`
      allowClear: false             # the explicit opt-out, see below
```

- The TLS Secret is mounted at `/etc/tranibor/temporal-tls`; a cert-manager `Certificate` issued by the
  CA the Temporal frontend trusts produces exactly `ca.crt`, `tls.crt` and `tls.key`.
- The codec Secret is mounted at `/etc/tranibor/temporal-codec`. Generate a key with
  `echo "k1:$(head -c 32 /dev/urandom | base64)"`. The **first** key encrypts, every listed key decrypts.
  To rotate: put the new key first, roll the API and the workers, and drop the old key only once no open
  workflow history still carries it (a payload under a key no longer listed fails with the key's name).
  **Losing the key loses the histories written under it**: keep it in the vault with the other platform
  secrets.
- **Nothing to configure for a first installation**: with no `secretName` the chart draws a master key
  (`v1:<base64>`) into the Secret `<release>-temporal-codec`, re-reads it on every upgrade (`lookup`) and keeps
  it when the release is uninstalled. Export it now and keep it with the platform's other secrets
  (`kubectl get secret <release>-temporal-codec -o jsonpath='{.data.keys}' | base64 -d`): **losing it loses the
  histories**. A renderer that cannot `lookup` (`helm template` piped to a GitOps tool) would draw a new key at each
  render: name a Secret there.
- **A key per organisation, derived** (ADR 0220): the keyring above is the *master* keyring. Each organisation's
  payloads are sealed under a key derived from the first master key and the organisation's id; the organisation's
  id is in the payload's metadata, so rotation works as above and nothing else is configured. Payloads of no
  organisation are under the master key. This is not a KMS: whoever holds the master key can derive every
  organisation's key.
- **A random data key per organisation, wrapped** ([ADR 0225](adr/0225-an-organisation-s-temporal-payloads-sit-under-its-own-wrapped-key-which-can-be-shredded.md)):
  when the deployment has a key wrapper (the `secrets-keks` entry the chart mounts as `TRANIBOR_SECRETS_KEKS` in the
  API **and** every worker, or the `vault-transit` extension's `TRANIBOR_VAULT_*` settings in both), the API and
  the workers seal an organisation's new payloads under its own data key, kept wrapped in the table
  `temporal_data_keys` (migration `31d9f2433719`). Nothing else is configured; the log line
  `temporal.data_keys.installed` says it is on, `temporal.data_keys.derived` that no wrapper was found and the
  derived keys above are used. `TRANIBOR_TEMPORAL_DATA_KEY_TTL_S` (default 300) bounds how long a process keeps an
  unwrapped key. Give the API and the workers the **same** wrapper: a worker without it cannot read a data-key
  payload and says so.
  - **Upgrading from ADR 0220**: nothing to do. Payloads already written (derived or master key) decode as before;
    an organisation's new payloads go under its data key. Rolling a worker back to a release before ADR 0225 cannot
    read those: roll forward. The derived-key payloads age out with their histories (the namespace's retention);
    until then they are not covered by shredding.
  - **Rotation**: `tranibor admin temporal-keys rotate --org <org>` gives an organisation a new data key (the old ones
    still open). A rotation of the wrapping key (`TRANIBOR_SECRETS_KEKS` with the new key first, or `vault write -f
    transit/keys/<key>/rotate`) is followed by `tranibor admin secrets rewrap`, which now re-wraps the data keys too.
  - **Shredding**: `tranibor admin temporal-keys shred --org <org> --reason "…"` destroys the organisation's data keys
    (`docs/security.md` lists what it does not erase). Terminate the organisation's open workflows first.
  - **Back up** both the database (the wrapped keys) and the wrapping key: losing either loses the histories sealed
    under data keys. Keep in mind that a database backup taken before a shredding still holds the wrapped keys.
- **Production refuses clear payloads.** With `global.environment: staging` or `prod`, `codec.enabled: false`
  is refused at render, and the API and the workers refuse to start with no keyring (outside the chart:
  `TRANIBOR_ENV=staging|prod` and no `TRANIBOR_TEMPORAL_CODEC_KEYS[_FILE]`), unless the opt-out is set:
  `global.temporal.codec.allowClear: true`, that is `TRANIBOR_TEMPORAL_ALLOW_CLEAR_PAYLOADS=true`. It is the
  operator saying that Temporal's histories may hold every ticket and decision in clear.
- **Upgrading a deployment that ran with the codec off**: the release that carries ADR 0220 turns it on. Histories already begun stay readable
  (clear payloads decode), the new payloads are encrypted, and a rollback to a worker without the codec could
  not read them: roll forward, or set `codec.enabled: false` (with `allowClear` in staging or prod) before
  the upgrade if encryption must wait.
- Switching the codec on in a running deployment is safe: payloads written in clear before stay readable.
  Switching it off again is not, while histories written with it are open.
- The Temporal UI shows encrypted payloads; no codec server is shipped. `tools/replay_record.py` refuses
  to archive a history while the codec is configured.
- Outside the chart, the variables are `TRANIBOR_TEMPORAL_TLS`, `TRANIBOR_TEMPORAL_TLS_CA_FILE`,
  `TRANIBOR_TEMPORAL_TLS_CERT_FILE`, `TRANIBOR_TEMPORAL_TLS_KEY_FILE`, `TRANIBOR_TEMPORAL_TLS_SERVER_NAME`,
  and `TRANIBOR_TEMPORAL_CODEC_KEYS` (the keys themselves) or `TRANIBOR_TEMPORAL_CODEC_KEYS_FILE`.
- The variable that opts out of the production refusal is `TRANIBOR_TEMPORAL_ALLOW_CLEAR_PAYLOADS`.
- The variable that bounds how long a process keeps an organisation's unwrapped data key is
  `TRANIBOR_TEMPORAL_DATA_KEY_TTL_S` (ADR 0225).

## Secrets

The chart never writes production secrets. It expects them to exist:

| Secret | Keys | Used by |
| :-- | :-- | :-- |
| `global.apiSecretRef` (default `choregos-api-secrets`) | `run-token-private-key`, `github-app-id`, `github-app-private-key` (the last two optional when the App is created from the console, [the GitHub App](#the-github-app)) | API **and** orchestrator |
| `global.apiSecretRef`, entries `session-secret`, `run-token-public-key`, `github-webhook-secret` | the session signing key (required, see below), the run-token public key (derived from the private one when absent), the GitHub webhook secret | API only |
| `global.apiSecretRef`, entry `session-secret-previous` (optional) | the previous session key during a rotation, `TRANIBOR_SESSION_SECRET_PREVIOUS`: verification only | API only |
| `global.apiSecretRef`, entries `github-app-client-id`, `github-app-client-secret` (optional) | the App's OAuth client: needed only to claim an installation when the instance has several organisations ([the GitHub App](#the-github-app)) | API |
| `global.apiSecretRef`, entry `secrets-keks` (optional) | `TRANIBOR_SECRETS_KEKS`, see below | API **and** orchestrator |
| `global.apiSecretRef`, entry `egress-report-key` (optional) | `TRANIBOR_EGRESS_REPORT_KEY`: the egress proxy's own key, a random string (48 characters or more). Its reports need it on top of the run's egress token, so an agent cannot rewrite its run's network counters ([ADR 0145](adr/0145-the-proxy-reports-with-a-key-the-agent-does-not-hold.md)); absent, the API logs `egress.report_key_missing` at start-up and accepts the egress token alone. Rotate it by replacing it and restarting the API and `choregos-egress` together | API **and** egress proxy |
| `global.oidc.secretRef` | `client-secret` | API |
| `global.database.secretRef` | `url` (or `passwordSecret` holding the password) | API, orchestrator |
| `global.gateway.secretRef` | `master-key` | orchestrator |
| `global.gateway.type` | `litellm` (default), `openai-compatible`, `direct`: the gateway adapter, as `TRANIBOR_GATEWAY_TYPE` | API, orchestrator |
| `global.memory.tokenSecret` | `token` | orchestrator |
| `global.objectStore.secretRef` | `access-key`, `secret-key` (`kind: s3`); `account-key` or `sas-token` (`kind: azure-blob`); none for `gcs`. Absent: the pod's cloud identity ([the object store and the pod's identity](#the-object-store-and-the-pods-identity-s87-17)) | API, workers |

`run-token-private-key` is the one to get right. The **orchestrator mints** run tokens and
the **API verifies** them, so both deployments read the same key. Give it only to the API and
every agent call comes back `Signature verification failed` — a message that blames the token
and never the missing key. Generate it with:

```bash
openssl ecparam -name prime256v1 -genkey -noout    # ES256 private key
```

The public key is derived from the private one when it is absent.

**The session secret** (`session-secret`, `TRANIBOR_SESSION_SECRET`) signs the session cookie and the
sign-in handshakes, and only the API reads it: the workers and the migrations Job never need it. It
is required. The API refuses to start when it is empty, whatever the environment, and on any deployed
instance (`global.environment` staging or prod, or a public or API URL served over https, whatever
`global.environment` says) when it is shorter than 32 bytes or is the default published in the
repository. A personal installation (`TRANIBOR_ENV=personal`, served over http on its loopback door) is
held to the same bound. The error names the variable. Generate one with:

```bash
openssl rand -base64 48
```

Each value signed with it carries a 256-bit tag bound to its purpose (session, OIDC state, OIDC
handshake, remote OAuth state and handshake, GitHub App creation state): a value signed for one
purpose is refused for another.
Only that tag is read: the 128-bit tag without a purpose of the session cookies issued before 0.21 was
accepted for one release after it, and is refused since (#1040).

**Sessions are recorded** (ADR 0130): each sign-in writes a `user_sessions` row, and the cookie names
it (`sid`). A person sees their sessions on *My account → Sessions* and ends one, or all the others;
signing out ends the session on the server too. A cookie whose session was ended is refused at its next
request. Cookies issued before the upgrade carry no `sid`: they hold until they expire (8 hours at most),
unlisted, unless their owner ends their other sessions.

To rotate it, move the old value to `session-secret-previous`, put the new one in `session-secret`,
redeploy, and remove `session-secret-previous` once `session_max_age_s` (8 hours) has passed: until
then a session signed with the old key still signs its holder in, and nothing new is signed with it.
On a deployed instance the previous key must also be at least 32 bytes. With an ExternalSecret, set
`tranibor-api.externalSecrets.sessionSecretPrevious: true` once the vault holds the property (a
missing property fails the whole ExternalSecret sync). Do not pass it through `global.extraEnv`: a
`TRANIBOR_SESSION_SECRET_PREVIOUS` there fails the render, because the API chart already sets it. The
sign-ins in flight at the deploy that adds the purposes (10 minutes at most) fail once and are
started again.

**The secrets key** (`secrets-keks`, [ADR 0058](adr/0058-connector-secrets-are-write-only-values.md)) seals
the connector secrets typed in the console. It is a list `id:base64`, the first entry sealing and the
others only opening: `k2:<base64 of 32 bytes>,k1:<...>`. Generate one:

```bash
python -c "import os,base64;print('k1:'+base64.b64encode(os.urandom(32)).decode())"
```

Both the API and the orchestrator read it (`global.secrets.keksSecretRef`, default `apiSecretRef`;
`global.secrets.keksKey`, default `secrets-keks`; the entry is optional in the pod spec). Without
it, `env:` references keep working, the API logs `secrets.key_missing` at start-up, and typing a
secret answers 409. Keep it in the vault: **losing it loses every sealed value**. To rotate, put the
new key first, redeploy, then run `tranibor admin secrets rewrap` (see
[the runbook](runbooks/secret-rotation.md#connector-secrets-key-secrets-keks)) before dropping the
old key, and drop it only once no database backup older than the rewrap can still be restored. `global.secrets.keksInExternalSecret: true` lists the entry in the chart's `ExternalSecret`
(turn it on once the key exists in the store: a missing remote property fails the whole object).

`global.devSecrets: true` makes the chart generate all of the above itself, the secrets key
included (drawn once, then re-read). It exists for a
bench and says so; never use it in production.

**Connector secrets by `env:NAME`.** Only for a key the operator owns: an organisation's own key (a
market-data key, a tracker token) is typed in the console and sealed under `secrets-keks`, never mapped
into the pods here, where any organisation's connector could name it (S39-06e). A secret a connector references (`secret_refs: {api_token:
env:CONNECTOR_JIRA_TOKEN}`) must be mapped into the API and worker pods (`global.extraEnv` with
`valueFrom: {secretKeyRef: …}`, from a Secret) under a name matching `global.secrets.envPattern` —
by default `^CONNECTOR_[A-Z0-9_]+$`, set as `TRANIBOR_SECRET_ENV_PATTERN`. Widen the pattern for your own naming; `TRANIBOR_*`,
`DATABASE_*`, `PG*`, `AWS_*`, `KUBERNETES_*` and `TEMPORAL_*` stay refused whatever it says. After
an upgrade, a stored reference outside the pattern stops resolving (the connector shows in error):
rename its variable or widen the pattern.

### Platform secrets from Vault (External Secrets Operator)

The chart's `ExternalSecret` (`global.externalSecrets.enabled`, on by default) builds `global.apiSecretRef`
from a `ClusterSecretStore` named `global.externalSecrets.storeRef` (default `choregos-cluster-store`),
reading the properties of the Vault KV v2 secret `choregos/api` (`session-secret`,
`run-token-private-key`, `github-app-private-key`, and `secrets-keks` when
`global.secrets.keksInExternalSecret` is on). The store is the operator's, installed with the External
Secrets Operator; this one reads Vault's KV v2 with the Kubernetes auth method:

```yaml
apiVersion: external-secrets.io/v1beta1
kind: ClusterSecretStore
metadata:
  name: choregos-cluster-store
spec:
  provider:
    vault:
      server: https://vault.example.com:8200
      path: secret            # the KV v2 mount; the chart reads `secret/data/choregos/api`
      version: v2
      # namespace: team-a     # Vault Enterprise
      caProvider: { type: ConfigMap, name: vault-ca, key: ca.crt, namespace: external-secrets }
      auth:
        kubernetes:
          mountPath: kubernetes
          role: external-secrets
          serviceAccountRef: { name: external-secrets, namespace: external-secrets }
```

The Vault side: a policy that reads only the platform's path, bound to the operator's service account.

```bash
vault policy write choregos-platform - <<'HCL'
path "secret/data/choregos/*" { capabilities = ["read"] }
HCL
vault write auth/kubernetes/role/external-secrets \
  bound_service_account_names=external-secrets bound_service_account_namespaces=external-secrets \
  policies=choregos-platform ttl=1h
vault kv put secret/choregos/api session-secret="$(openssl rand -base64 48)" run-token-private-key=@run-token.pem
```

The chart renders its `ExternalSecret` at the version the cluster serves: `external-secrets.io/v1` when
Argo CD or `helm install` says the cluster serves it, else `v1beta1` (an offline render, an operator
older than `v1`). Recent operators stop serving `v1beta1`; for an offline render aimed at one, set
`global.externalSecrets.apiVersion: external-secrets.io/v1` (or `…/v1beta1` to keep the older one
whatever the cluster says). The fields the chart writes are the same at both versions, and the store
above may be at either. A missing property fails the whole
`ExternalSecret` sync, so turn on the optional entries (`keksInExternalSecret`, `sessionSecretPrevious`) only
once Vault holds them. This path is checked by the chart's rendering tests; no External Secrets Operator
or Vault ran against it for this page.

### Connector secrets sealed under Vault Transit

Connector secrets typed in the console are sealed with an envelope whose data key is wrapped by a key
wrapper ([ADR 0103](adr/0103-secret-keks-sit-behind-a-key-wrapper.md)). With `TRANIBOR_SECRETS_KEKS` the
key-encryption key is in the deployment's environment; to keep it in Vault instead, install the extension
`plugins/vault-transit` (the distribution `tranibor-vault-transit`) in the API and worker images. The
core ships no Vault client, and without the extension nothing changes. The wheel is built from this
repository (`uv build --package tranibor-vault-transit`) and installed in an image derived FROM the
published API and worker images; the release workflow does not publish it.

```bash
vault secrets enable transit
vault write -f transit/keys/choregos type=aes256-gcm96      # name: at most 24 characters
vault policy write choregos-transit - <<'HCL'
path "transit/encrypt/choregos" { capabilities = ["update"] }
path "transit/decrypt/choregos" { capabilities = ["update"] }
path "transit/rewrap/choregos"  { capabilities = ["update"] }
path "transit/keys/choregos"    { capabilities = ["read"] }
HCL
vault write auth/kubernetes/role/choregos bound_service_account_names=tranibor-api,choregos-orchestrator \
  bound_service_account_namespaces=tranibor policies=choregos-transit ttl=1h
```

Then the API and the workers get the settings (`global.extraEnv`; the same list reaches both):

| Variable | Meaning |
| :-- | :-- |
| `TRANIBOR_VAULT_ADDR` | Vault's address; setting it enables the extension, an invalid setting stops the start |
| `TRANIBOR_VAULT_TRANSIT_KEY` | the transit key, `choregos` above |
| `TRANIBOR_VAULT_AUTH` | `kubernetes` (default), with `TRANIBOR_VAULT_K8S_ROLE` (and `_K8S_MOUNT`, `_K8S_JWT_PATH`), or `token` with `TRANIBOR_VAULT_TOKEN` or `TRANIBOR_VAULT_TOKEN_FILE` |
| `TRANIBOR_VAULT_TRANSIT_MOUNT`, `TRANIBOR_VAULT_NAMESPACE`, `TRANIBOR_VAULT_CACERT` | the engine's mount (`transit`), a Vault Enterprise namespace, a CA bundle |
| `TRANIBOR_VAULT_BIND_CONTEXT` | `true` when the key was created with `derived=true`: Vault itself then refuses a wrapped key moved to another row |

To move an installation that already has sealed secrets, keep `TRANIBOR_SECRETS_KEKS` set while you
roll out: it becomes the extension's legacy wrapper, so existing rows still open, then run
`tranibor admin secrets rewrap`. It answers the rows moved; run it again for `0`, and only then remove the
old keyring (the same backup rule as [the rotation runbook](runbooks/secret-rotation.md#connector-secrets-key-secrets-keks)).
To rotate the Vault key: `vault write -f transit/keys/choregos/rotate`, wait for the API's cache (30 s), run
`tranibor admin secrets rewrap` (it uses transit `rewrap`: the data keys never reach the platform), and raise
`min_decryption_version` only when it answers `0` and no backup older than the rewrap can be restored.

Know the limits: the key wrapper seam is synchronous, so each `put` and `get_many` holds the API's event
loop for one Vault round trip per secret (the HTTP client is async, on a private loop); Vault being down makes
typing and resolving connector secrets fail with `409`, not the rest of the API. Proved against a simulated Vault,
not a real one.

## The GitHub App

One App serves the deployment: the tracker, the pull requests, the checks and the run's git token go
through it, and whoever registers it on GitHub owns it. It comes from one of two places, and the first
wins ([ADR 0167](adr/0167-the-github-app-is-created-from-a-manifest.md)):

1. **The deployment's settings**: `github-app-id` and `github-app-private-key` (with
   `github-webhook-secret`, and `github-app-client-id` / `github-app-client-secret` for claims on an
   instance with several organisations) in `global.apiSecretRef`. When they name an App, it is the App.
2. **An App created from the console** (*Administration → GitHub App*), registered on github.com from a
   manifest the platform builds and stored sealed in the database. Only when the settings name none.

*Administration → GitHub App* says which one the instance acts as (`GET /api/v1/platform/github-app`).

### Create it from the console (GitHub App Manifest flow)

For a platform administrator, on an instance whose deployment names no App. It needs the secrets key
(`secrets-keks`, [below](#secrets)): the App's private key, webhook secret and client secret are sealed
with it, and without it the page refuses before anything is registered on GitHub.

1. *Administration → GitHub App*. Check the name (unique across GitHub, 34 characters at most; the page
   proposes one from the instance's host).
2. **Owner**: leave it empty for your personal account, or name a GitHub organisation you are an owner
   of. The owner owns the App on GitHub: choose the account of whoever operates this instance.
3. **Who may install it**, a choice with no default: **Private** installs only on the owner's account
   (enough when every repository belongs to it); **Public** lets any GitHub account install it, as each
   company using a shared instance does on its own account. The owner can change it later in the App's
   settings on GitHub.
4. Untick **GitHub can reach this instance** when GitHub cannot reach `<api_url>` (an instance behind a
   VPN): the webhook is registered inactive, and installations are still discovered by polling.
5. **Continue on GitHub**: GitHub shows the App it is about to register; confirm. It sends you back to the
   console within the hour (`?github_app=created`), and the App is the deployment's App from then on.
   Another replica of the API learns of it within a minute.
6. Install it on the repositories from a project's connectors (*Install on GitHub*), as below.

What the platform puts in the manifest, derived from the instance and the adapters, never typed:

| Manifest key | Value |
| :-- | :-- |
| `default_permissions` | Repository: `contents` write, `issues` write, `pull_requests` write, `checks` write, `metadata` read, `statuses` read, `actions` write; organisation: `organization_projects` write |
| `default_events` | `issues`, `issue_comment`, `projects_v2_item`, `pull_request`, `pull_request_review`, `check_suite`, `check_run`, `workflow_run` (`installation` and `installation_repositories` are delivered to every App; nobody subscribes to them) |
| `hook_attributes.url` | `<api_url>/api/v1/webhooks/github` |
| `callback_urls` | `<api_url>/api/v1/github/setup`: where GitHub sends a person after an installation |
| `request_oauth_on_install` | `true`: the person who installs authorises the App, the proof a claim needs on an instance with several organisations (no Setup URL then: GitHub uses the callback URL) |
| `redirect_url` | `<api_url>/api/v1/github/manifest/callback`: where GitHub sends the browser once the App is registered |
| `url` | `<public_url>`, the App's homepage |
| `public` | as chosen |

The permissions and events are the adapters' own list (`APP_PERMISSIONS`, `APP_EVENTS` in
`tranibor_adapters.github`), the one the GitHub procedures show; a test holds this table to it.
Add `workflows: write` on GitHub by hand only if agents edit `.github/workflows`.

**What is stored where.** One row of `github_app_registrations`, readable in the platform scope only:
the App's id, slug, name, owner, address, public flag and client id in clear, and one envelope sealed
under the active key of `TRANIBOR_SECRETS_KEKS` with the private key, the webhook secret GitHub
generated and the client secret. Nothing is written to the Kubernetes Secret. Creating and forgetting
are audited (`github_app.create`, `github_app.forget`).

**Rotating and forgetting.** `tranibor admin secrets rewrap` moves the App's envelope to a new key with
the connector secrets. *Forget this App* deletes the stored credentials; the App stays on GitHub, where
its owner deletes it (or keeps it and puts its id and a new private key in the deployment's settings,
which then win). Losing the secrets key loses the App's private key: generate a new one on GitHub and set
it in the deployment's settings, or forget the App and create another.

### Create it by hand

Register the App on github.com (*Settings → Developer settings → GitHub Apps → New GitHub App*, under the
account that will own it) with the values of the table above, generate a private key and a webhook secret,
and put `github-app-id`, `github-app-private-key` and `github-webhook-secret` (and, with the OAuth option,
`github-app-client-id` / `github-app-client-secret`) in `global.apiSecretRef`:

| Setting | Value |
| :-- | :-- |
| Permissions and events | As the manifest's table above |
| Webhook URL | `<api_url>/api/v1/webhooks/github` (needs a host GitHub can reach; discovery does not depend on it) |
| Where can this GitHub App be installed? | **Any account** if companies other than the App's owner use the deployment (a private App installs only on its owner's account) |
| Request user authorization (OAuth) during installation | **Tick it before a second organisation exists**, generate a client secret, and give `github-app-client-id` / `github-app-client-secret` to the API. Its **Callback URL** is `<api_url>/api/v1/github/setup` |
| Setup URL | Without the OAuth option only: `<api_url>/api/v1/github/setup`, with **Redirect on update** ticked. GitHub offers no Setup URL once the OAuth option is ticked |

The Setup URL is a browser page. A browser that comes back without a console session is sent to sign
in and then back to it, and an installation started on github.com rather than from the console lands on
the console without being claimed: on an instance with one organisation the next sync claims it, with
several the organisation installs it again from the console.

Nobody types an installation id ([ADR 0073](adr/0073-github-app-installations-are-discovered-not-typed.md)):
the console lists what the App sees, *Install on GitHub* sends the person to github.com and back through
the Setup URL, and the installation is **claimed** by the organisation that started the flow. On an
instance with one organisation every installation is claimed implicitly; with several, a claim is
refused (403, naming `TRANIBOR_GITHUB_APP_CLIENT_SECRET`) until the OAuth client is configured.

## Running agent stages

Agent stages run as disposable sandboxes. Which kind is `global.runner.executor`
([ADR 0072](adr/0072-agent-sandbox-is-the-runtime-of-a-real-deployment.md)): the API and the
workers read the same setting, and `agent_sandbox` is the default.

| Executor | Where it runs | Notes |
| :-- | :-- | :-- |
| `tekton` | A `PipelineRun` per stage | Only where written: `global.runner.executor: tekton`; under `container` the agent stage's Task carries the agent's own container as a sidecar |
| `k8s_job` | A `Job` per stage | Fewest moving parts; supports queueing |
| `aca` | Azure Container Apps job, the agent in a second container of the job (S87-08) | Verified against a real subscription, the agent's container included; runs outside the cluster, so it needs a [run door](#the-runs-api-and-the-run-door) |
| `local_docker` | A container on the host | Development only |
| `agent_sandbox` | A claimed sandbox from a warm pool (`kubernetes-sigs/agent-sandbox`) | **The default**; needs the operator (the chart fails at render without it); supports queueing |
```yaml
global:
  runner:
    executor: k8s_job
    # What a project may pick as its `runtime` connector. Empty: only `executor`.
    allowedExecutors: []
tranibor-orchestrator:
  runner:
    # Empty follows the executor: the release namespace for agent_sandbox,
    # `proj-{slug}-runners` for the others.
    namespacePattern: "proj-{slug}-runners"
    # Concurrent agent runs per namespace. Beyond it, the Job is created SUSPENDED: no pod,
    # no image pull, no quota taken, and it is admitted by class, then in arrival order
    # (ADR 0332). 0 = no cap.
    maxActive: 0
    # Concurrent `job` steps per namespace, apart from `maxActive` (ADR 0332). 0 = no cap.
    maxActiveJobs: 0
    # Agent slots ONE project holds at once in a shared namespace (ADR 0333). 0 = no share.
    maxActivePerProject: 0
    limits: { cpu: "2", memory: 4Gi }
    envFromSecrets: [agent-credentials]   # mounted by reference into each agent pod
```

`maxActive` is the knob that keeps a burst of tickets from becoming a burst of pods. It is a
**soft** cap: two runs can admit themselves in the same window and exceed it by one. See
[ADR 0013](adr/0013-agent-task-density.md) for the density reasoning (its "no warm pool" is
superseded by [ADR 0072](adr/0072-agent-sandbox-is-the-runtime-of-a-real-deployment.md)).

**The order of the queue** ([ADR 0332](adr/0332-the-run-of-a-work-item-further-along-is-admitted-first-and-a-job-step-takes-no-agent-slot.md)).
The orchestrator gives each run a class when it starts it, and the executor admits the first class
first, first come first served within a class: `further-along` (a person approved something of the work
item, an `approval` or a `task` in its current pass, or a run of it already succeeded), then `other` (a work
item's first step), then `finding` (a work item an agent opened as a finding that no person approved
anything of yet). A run admitted keeps its slot: nothing is preempted, and a resumed sandbox still comes
back at once. The class is a label on the run's objects (`tranibor/admission` on the run's Secret and its
claim, or on its Job), so `kubectl get secrets -l tranibor/admission=finding` lists the findings waiting.

**The jobs' own cap.** A `job` step ([ADR 0056](adr/0056-a-deterministic-step.md): a command, no model)
counts against `runner.maxActiveJobs` (`TRANIBOR_RUNNER_MAX_ACTIVE_JOBS` on every worker), never against
`maxActive`: it never waits behind the agents and never takes one of their slots (label `tranibor/slot:
job`). The default, `0`, is no ceiling: a job is short and holds no model session. Bound it when jobs are
heavy (a make's pod asks for more than a step's default), and size the namespace's quota for
`maxActive + maxActiveJobs` pods of `runner.limits`. The `single-node` and `all-in-one` profiles keep their
four runner pods: `maxActive: 3` and `maxActiveJobs: 1` (before ADR 0332 they ran `maxActive: 4`, jobs included).
Both caps are the deployment's: a `runtime` connector's `max_active` overrides the agents' cap for its
project, nothing overrides the jobs'.

**One project's share** ([ADR 0333](adr/0333-one-project-holds-at-most-its-share-of-a-shared-namespace-s-agent-slots.md)).
Under `agent_sandbox` every project runs in the release's namespace, so `maxActive` is shared by all of
them, and one project's burst can take every slot. `runner.maxActivePerProject`
(`TRANIBOR_RUNNER_MAX_ACTIVE_PER_PROJECT`) bounds the agent slots one project holds: a waiting run whose
project holds its share is passed over, and the slot goes to the next run in the order above, which the
share does not change. Its status says so (`its project holds 8 of its 8`). A fraction of `maxActive` (8
of 20) keeps a burst from starving the others; a project alone still gets no more than its share, even with
slots free. The project is a label, `tranibor/project`, on the run's Secret, claim or Job; a Secret written
before ADR 0333 names none and is never held back. `0`, the default, is no share. Under `k8s_job` it matters
only with a `namespacePattern` the projects share.

**An organisation's limit** ([ADR 0379](adr/0379-a-run-beyond-its-organisation-s-limit-of-agents-waits-for-a-place.md)).
An extension may limit how many agents of an organisation work at once, all its projects and executors
together; the core sets none. A run beyond it waits before it reaches the executor's queue, in the order above,
with no budget reserved and for as long as it takes: `queue_timeout_minutes` starts once it has its place. `job`
steps and `decision` steps are not counted, nor a run that waits, nor a sandbox suspended for a person's answer.
Raising `maxActive` does nothing for such a run: the capacity card says how many of the waiting runs are held
back by their organisation's limit (`queued_by_organisation_limit`).

**Seeing it** ([ADR 0340](adr/0340-the-console-shows-the-runs-capacity-and-who-holds-it.md)). The console's
Platform page opens with a "Run capacity" card (`GET /platform/capacity`): the runs holding an agent's or a
job's slot and the runs waiting, per project, with the longest wait, read from the runs themselves. The
platform's administrator also reads what the executor runs with: its caps, what one run's pod reserves and
may use (container by container), its workspace volume and storage class, its scratch spaces and its warm
pool. The `executor` worker reads them from its own settings and, under `agent_sandbox`, from the warm pool
and its template (the rights its Role already holds), and writes them to the database at its start and every
five minutes; a report older than ten minutes is shown stale. An organisation's administrator sees their own
projects' occupation and wait, and nothing of the instance's settings.

The report also carries the namespace's ResourceQuotas (allowed and taken: the real ceiling below
`maxActive`) and what the runs' pods use now, from the cluster's metrics API; the worker's Role reads
`resourcequotas` and `pods` of `metrics.k8s.io` in its namespace (a platform that lays this Role itself
adds both rules). The card groups them by resource, CPU, memory then storage: the whole namespace against its
quota, what one run takes and what all the runs use now. A storage class no run claims a volume on is named as
such, and its full quota is not shown as an alarm. The same figures are series on `/metrics` (`tranibor_runs_holding_slot`,
`tranibor_runs_waiting_for_slot`, `tranibor_run_oldest_wait_seconds`, `tranibor_run_admission_wait_seconds`,
`tranibor_runner_slots`, `tranibor_runner_namespace_quota`, `tranibor_runner_usage`), plotted by the chart's
`Tranibor — Capacity` dashboard (uid `tranibor-capacity`). `TraniborRunWaitingForSlot` fires when a
project's oldest queued run has waited 15 minutes; `TraniborCapacityReportStale` when the executor has not
reported for 30. Set `global.observability.capacityDashboardUrl` to that dashboard's address in your
Grafana and the card links to it.

`tranibor_runs_total` counts the runs by `status`, and by `cause` for one that did not succeed: `platform`,
`model`, `agent`, `budget`, `person` or `unknown` (the label is empty, hence absent, for the others). The
Temporal backlog alert, which keeps its name so that routes still match it, fires on more than 100 runs
waiting for a slot; it used to query a series nothing exported.

**What a project may pick.** The API knows the executor (`TRANIBOR_EXECUTOR_KIND`) and the
allowed list (`TRANIBOR_EXECUTORS_ALLOWED`, from `global.runner.allowedExecutors`). `GET
/platform/executors` answers from them, and `PUT /projects/{id}/connectors/runtime` refuses (422)
a type outside the list and names the allowed ones. It also refuses a configuration that sets
what only the deployment sets ([ADR 0172](adr/0172-a-connector-never-sets-what-the-deployment-sets.md)):
`kubernetes` (the API server and its credential), `env_from_secrets`, `image_pull_secrets` and
`service_account`. The pod's Secrets come from `runner.envFromSecrets`, its pull secrets from
`global.imagePullSecrets`, and it runs as the account the chart creates. A row stored with one of
these by an earlier version stops its project's stages with the same message: before upgrading, list
them and move their values to the chart —

```sql
select project_id, type, config from connectors
where kind = 'runtime'
  and config::jsonb ?| array['kubernetes', 'env_from_secrets', 'image_pull_secrets', 'service_account'];
```

A blank value (`""`, `[]`) sets nothing and stops nothing. Projects that need Secrets of their own get
them from runner namespaces of their own (`runner.namespacePattern`): the Secret has the same name in
each namespace, and each project's content.

**Upgrading from 0.17 or earlier**, which defaulted to Tekton: set
`global.runner.executor: tekton` to keep it. An override of only
`tranibor-orchestrator.runner.executor` fails the render and names the global setting.

Under a namespace `LimitRange`, set `runner.limits` **below** the per-container ceiling.
Above it, the pod is rejected and the Job waits without saying why.

### Images for jobs and for agents written in code

A `job` step ([ADR 0056](adr/0056-a-deterministic-step.md)) and an agent written in code
([ADR 0063](adr/0063-agents-written-in-code.md)) may run in their own image. Neither names a
reference: they name an image, and the operator maps names to references.

```yaml
global:
  images:
    jobs:
      investment-research: ghcr.io/graalsystems/tranibor-investment-research@sha256:…
      procurement: ghcr.io/graalsystems/tranibor-procurement@sha256:…
    agents: { ticket-triager: harbor.example.com/agents/ticket-triager@sha256:… }
    requireDigest: true     # the default: a tag-only reference stops the API and the workers at start-up
```

The chart renders them as `TRANIBOR_JOB_IMAGES`, `TRANIBOR_AGENT_IMAGES` and
`TRANIBOR_REQUIRE_IMAGE_DIGEST` on the API (which refuses a version naming an unknown image and lists
the names at `GET /platform/agent-images`, never the references) and on every orchestrator worker
(which resolves the name when the stage starts, and fails the step without a retry on an unknown one).
The chart maps no job image by default, so an operator names each one with its digest. A release
publishes four, signed, for `linux/amd64` and `linux/arm64`: `tranibor-investment-research` and
`tranibor-procurement` (the job commands of the two first-party plugins, each built from the same
release's runner), `tranibor-render-check` and `tranibor-make` (below). Map `procurement` to the digest of the release you run, and keep the two in step: a
job image carries the runner of its own release. To leave it out, omit the `procurement` key: the
plugin's job steps then fail without a retry on the unknown image name, and the API refuses a workflow
version that names it, while everything else keeps working. Never map it to an image built from another
release's runner.

An image built from an older runner (your own, built FROM a pinned `tranibor-runner`) still reads a step
that uses no feature added since: the API serves a run's `StageInput` without the optional fields the step
leaves empty, so a runner that forbids a key it does not know is not sent one
(`packages/core/tests/test_wire_compat.py` holds it against 0.32.0's published schema). A step that uses a
newer feature needs a newer runner; such a runner exits `11` (`INPUT_INVALID`, "is the runner older than the
API?"), never `10` ("StageInput not found").

To refuse an image that is too old before it runs, set `TRANIBOR_JOB_IMAGE_MIN_RUNNER_VERSION` on the
orchestrator workers (e.g. `0.23.0`; empty, the default, checks nothing). The runner a job image carries is
read from its tag (`name:0.22.0`, `name:0.22.0-quant@sha256:…`): tag each job image with the release it is
built FROM. A step on an image whose tag is older stops without a retry as `job_image_too_old`, naming the
image, its runner and the minimum, instead of crashing in its pod; an image whose tag is not a version
(digest alone, `latest`) is not refused, since the platform makes no registry call to read a label.
The render check ([ADR 0309](adr/0309-an-artifact-is-made-at-four-levels-dressed-by-the-design-system-and-checked-before-it-is-delivered.md)
§6, S97-04) opens a page or an Office file Ask wrote before it is delivered, in a pod of its own with no
network, never in the API. Its image is the job image named `render-check`: the same release's runner, a
headless Chromium, LibreOffice and Poppler, built with `packages/render-check/Dockerfile`
(`--build-arg RUNNER_IMAGE=<the runner's digest>`). A release publishes it as
`ghcr.io/graalsystems/tranibor-render-check:<version>`: map `render-check` to the digest of the release you run. Without that key nothing is opened, and every page
or Office file Ask writes is delivered as **not opened before delivery**, which the person sees.

The same image carries `tranibor-visuals` ([ADR 0399](adr/0399-a-step-draws-what-an-agent-wrote.md)), which a
workflow's `job` step runs with `image: render-check` to draw a carousel or a reel from what an agent wrote
([guide](site/use/visuals.md)). FFmpeg is in the image for it. Nothing more to map.

Ask's `make` task (ADR 0309 §5, S97-08) runs a script the person confirmed on the discussion's files, as a
job step with no network: its image is the job image named `make`, built with `packages/make/Dockerfile`
FROM the render check's image (`--build-arg RENDER_CHECK_IMAGE=<its digest>`), which adds pandas, openpyxl,
python-pptx, python-docx and XlsxWriter. A release publishes it as `ghcr.io/graalsystems/tranibor-make:<version>`,
built FROM that release's `tranibor-render-check`: map `make` to its digest. Without that key a make the person confirms fails on the unknown image name, and everything
else keeps working. Its pod gets 2 CPU and 3 GiB and an empty network, whatever the project or the
organisation opened for its runners. A make whose script declares parameters (ADR 0334 §5, S102-05: a form in
the closed subset of `tranibor_core.recipe_parameters`, a table of at most 8 columns and 200 rows included)
carries them and their values in its fields; `tranibor-make` checks the values against them, writes them to
`params.json` beside the script (`.tranibor/make/params.json`), and refuses to run the script on values that do
not fit, saying which. The values are kept beside the recipe, outside the script and its digest: the artifact's
owner changes them in the console (`PUT /artifacts/{id}/recipe/params`) with no model, and the next run, by hand
or on the schedule, takes them. The platform stores an accepted form with the order of its fields and of each
table's columns (`x-order`, S63-156), since PostgreSQL's `jsonb` keeps an object's keys in its own order, and
serves it in that order. Nothing for the operator to set.

**Pulling the job images ahead (#3531).** `render-check` and `make` weigh a few gigabytes, and the first pod of
either on a node after a release pulls it within its own time limit: the revision is then delivered not opened
before delivery. `tranibor-orchestrator.jobImages.prepull: true` (off by default) renders the DaemonSet
`tranibor-job-prepull`: one init container per image of `global.images.jobs`, each running `/bin/true` in place of
the image's entrypoint, then a `pause` container. Every node holds the images as soon as the release is applied
(`maxUnavailable: 100%`: all nodes pull at once, so size your registry for it).

```yaml
tranibor-orchestrator:
  jobImages:
    prepull: true
    # A registry of your own: mirror the pause image and name it here (it is pinned by digest by default).
    pauseImage: harbor.example.com/k8s/pause:3.10
```

It has the job pods' pull secrets (`global.imagePullSecrets`, which the pause image's registry must accept too)
and RuntimeClass, runs as non-root with a read-only root and no service account token, and no network policy
opens it anything (the node pulls). Like the job pods, it sets no node selector nor toleration, so a tainted
node is warmed by neither. Each node keeps the images' disk. Every image named must hold `/bin/true`, which any
image built FROM the runner does: one that does not leaves the pod in `Init:…Error` and the images named after
it unpulled. It warms the nodes, not a registry outage: an image the kubelet's garbage collection removes on a
full disk is pulled again by the next pod.

With or without it, a time limit that passes while the pod's container still waits for its image says so: a render
check is `not_checked` with *the check's container had not started: its image was most likely still being pulled*,
and a job step's `over N min` adds the same of its pod. A pod's status does not tell a pull from the rest of a
container's creation, hence *most likely*; a failed pull (`ErrImagePull`, `ImagePullBackOff`) is said as such. Only
`k8s_job` tells (the executor of a step that names its own image under the default `agent_sandbox`): a run on
`tekton`, `local_docker` or a person's runner says what it said before.

A recipe may name `tools` (ADR 0334 §1-2, S102-02): a list of `{connector, operations}`, at most 8
connectors and 32 operations, each a read its person may call in Ask (ADR 0282) or a write they may propose
there that the organisation's policy does not forbid (ADR 0334 §4, S102-04); a name outside that set is
refused before the run starts (`422`, problem code `recipe_tools_refused`, one error per name coded
`recipe_tool_not_offered`, or `recipe_tools_invalid` for a malformed list). The orchestrator then offers
the job step tool scripts (`tools.scripts` in its StageInput), and the runner serves the same tool bridge
an agent's scripts use, on a Unix socket under the run's directory (`.tranibor/bridge/tools.sock`, or a
private temporary directory when that path is longer than 100 bytes), never on TCP. It writes the generated
client to `.tranibor/tools/`, and gives the job command the socket's path in `TRANIBOR_TOOLS_SOCKET`, and
nothing else: the run token stays in the runner. `tranibor-make` copies the client beside the script and
runs it as `python -I -c <bootstrap> recipe.py`, the bootstrap putting the client's directory
(`TRANIBOR_TOOLS_DIR`) on `sys.path` before `runpy.run_path`; the script's environment names the socket and
that directory, no token, no address, and its network stays empty. The bridge refuses a name its run does
not list (`404`, journaled `tools.script.call` with `relayed: false`) before anything leaves the runner,
and the API lists and accepts only the recipe's tools: no catalogue tool, no web tool. Each call is
journaled with the origin `recipe` and the SHA-256 of the work item's script, read from the run whatever
the call claims, and a recipe's run makes 2,000 tool calls at most (`429` after). A read follows the one rule
of a recipe's reads ([security](security.md#a-recipes-calls-adr-0334-3-4-s102-03)): as the person who
started the run, in Ask's identity mode for that connector; a run nobody started by hand (a schedule's)
reaches only what needs no person (`identity_unavailable` otherwise, and its schedule stops), never under the
connector's own identity. A schedule's run also never makes, in the person's name, a read the policy forbids
or one of a connector kept off schedules ([usage](usage.md#what-a-schedule-may-read), ADR 0356): after an
upgrade, a schedule that reads such an operation stops at its next window, and a newly discovered operation is
born `forbidden`. A recipe that names no tools runs exactly as before: no socket, no client, no
variable.

A recipe names tools only where the organisation's administrator turned the setting **`automations`** on (ADR
0334 §8, S102-10): `PATCH /orgs/{org}` with `automations: "on"`, or *Administration › Automations*;
`null` goes back to the default, `off`, and a stored value that is not `on` reads as `off`. Off, a make that
names `tools` is refused before anything starts with `403 automations_off` and a sentence that names the
setting: the house assistant's proposal (its `run_task` is told the setting is off, and its refusal reads the
same sentence), a proposal confirmed after the setting was turned off, `POST /artifacts/{id}/again` and `PUT
/artifacts/{id}/schedule` of a recipe that names tools. A schedule set while it was on stops at its next window
and says why (`stopped`, its owner told); turning the setting on again does not restart it until its owner sets
it again. A run started while it was on is offered no tool once it is off. A make without tools is the same
either way. The automation's page (`GET /artifacts/{id}/recipe`, `automations`) says the setting is off instead
of offering to run or schedule it, and the administrators' grants of a service connector's reads (S102-09) are
kept and take effect only while it is on.

A recipe's **writes are proposed as one batch** (ADR 0334 §4, S102-04). During the run, a write its script
calls never reaches the server: the API records it in the run's batch (`write_batches`, one per run, created
at its first write) and answers `status_code` 202 with `result: {"status": "proposed", "batch", "line",
"key", "action_key", "message"}`, no action, which the generated client returns to the script as data. The
script gives each write the argument `key`, the source's id of the line (`422 write_key_missing` without
it); the platform takes it out of the operation's arguments unless the operation names a `key` of its own,
and keeps the line's `action_key`, the SHA-256 of the recipe's script digest, the connector, the operation
and the key. A key an earlier confirmed write already made is answered `200 {"status": "already_done"}` and
kept as an `already_done` line; past 200 writes the call is refused (`422 batch_full`) and the run proposes
nothing. When the make is delivered, the run's batch becomes one proposal, `waiting` for 7 days, or nothing
(`void`: the run failed, wanted more than 200 writes, or every line was already done); a run that wrote
nothing has no batch. Its owner alone reads and decides it: `GET /me/write-batches`, `GET
/me/write-batches/{id}`, `POST /me/write-batches/{id}/confirm` (a person's session authenticated less than
15 minutes before: `403 decision_requires_session`, `401 step_up_required`) and `POST
/me/write-batches/{id}/refuse`; anyone else is answered 404. The confirmation is each write's human gesture:
each line becomes a governed action whose id is derived from its `action_key`, approved by the decision
`{"by": <email>, "decision": "approve", "confirms": true}`, played by the `ActionWorkflow` once the
confirmation is committed, as the confirmer (their exchanged or consented token, their member secrets;
never the connector's own identity for a connector Ask calls as the person). A batch confirmed twice is
answered `409 batch_confirmed`; a key confirmed from two batches is one action; a failed or refused attempt
lets the key be played again by a later batch. A line refused at play (the policy forbids it since, it is no
longer offered) is `refused` with its sentence and does not stop the others; each line's `outcome` is its
action's (`written`, `failed`, `refused`, `in_doubt`, `playing`). The API's task loop expires a batch not
confirmed within 7 days (`expired`, its lines `not_played`) and voids a batch whose run never ended.

The house assistant **writes and revises a recipe by talking** (ADR 0334 §6, S102-07). Its instructions
(`plugins/ask/agents/ask.yaml`, "A repeated piece of work between sources") have it call each read in the
discussion first, then propose the `make` task with the script, its `tools` and its `parameters`. The proposal
names only the reads the discussion called, as the person, and the reads a column of its form takes its
values from (`options_from`), as the discussion's reads journal (`assistant_reads`) holds them: any other is
refused before the card (`422 recipe_tools_refused`, one error per name coded `recipe_tool_not_called`); a
write is not asked for, since calling one in a discussion proposes it. A make whose recipe changed (its
script, its tools or its form) is the next version of the same artifact of the discussion, carrying the new
recipe, even when what it made is byte for byte the same; the same recipe made again is no new version. A
revision proposed with the values the previous recipe ran with keeps the values the owner set in the form
since, when they still fit; a revision proposed with new values, confirmed on its card, makes them the
current ones. A change of a value alone is the form's (`PUT /artifacts/{id}/recipe/params`), never a make.
A revision is **an edit** (ADR 0341 §2, S102-17): instead of `script`, the proposal gives `script_edits`, an ordered
list of `{old, new}` (at most 50), and `summary`, one sentence of what the change does to the calculation (at most
300 characters, required with edits, optional with a whole script). The platform applies the edits in order to the
script of the latest revision a make wrote of the discussion's artifact, each `old` found exactly once in the
script as the edits before it left it (the rule of `edit_artifact`, `tranibor_core.text_edits`); `artifact` names
the artifact when the discussion's artifacts were made by more than one script. The proposal then goes on with the
edited `script`, under every rule a whole script meets: the run receives the whole edited script and its recipe's
digest is the edited script's. It is refused before any card (`422`, problem code) when both or neither of
`script` and `script_edits` are given (`script_or_edits`), on a first make (`no_script_to_edit`), when an `old` is
missing or found more than once (`script_edit_missing`, `script_edit_ambiguous`, naming `script_edits[i]`, the
refusal giving the script as it stands), when the edited script is empty or over 60,000 characters
(`script_too_long`) or unchanged (`script_unchanged`), and when the artifact is not named among several scripts
(`which_script`). The card shows the sentence and the unified diff the platform computed (`preview.script_change`,
cut at a line past 20,000 characters); the proposal keeps the base script's digest, and its confirmation answers
`409 revision_moved`, starting nothing, when a make changed that artifact's script since.
Every make's card shows **what tells two proposals apart** (S63-153): the sources its script reads (each
connector and its operations), its form with the values it would run with, and the script, folded
(`preview.recipe`, the script cut past 20,000 characters). A make proposed while another make of the same
discussion still waits **replaces** it: the earlier one becomes `replaced` (`result.replaced_by` names the new
one), its confirmation answers `409 action_replaced` and starts nothing, and the new card says "Replaces the
proposal of 10:36" (`preview.replaces`). A proposal already confirmed, refused or expired is left as it is.
Ask's artifact corpus measures it with C19 (`plugins/ask/evals/artifact-corpus.yaml`), a weekly copy between
two invented connectors. Nothing for the operator to set.

The artifact's page in the console is **the page of its automation** (ADR 0334 §1, §3, §6, S102-06): for any
artifact a make wrote, its owner reads `GET /artifacts/{id}/recipe` (404 to anyone else, `409 no_recipe`
without a recipe). It lists the recipe's revisions newest first, a revision being the versions in a row one
script made; `current_version` is the newest version a make wrote, whose recipe a run by hand runs, and
`scheduled_version` the one the schedule runs. A schedule runs the revision it was set on
(`artifact_schedules.version`, migration `7d3a5c1e9b20`): `PUT /artifacts/{id}/schedule` with `version` moves
it there, without it keeps its own, and a new schedule takes the newest; a revision the house assistant writes
later runs on the schedule only once its owner moves the schedule to it. A schedule set before S102-06 has no
version and runs the newest, as before. `POST /artifacts/{id}/again` with `{"version": n}` runs that
revision's recipe by hand, and what it makes is the newest version: an earlier revision is current again. A
version no make wrote is refused, `409 revision_not_a_recipe`, and stops a schedule pinned to it. For each
operation a revision names, the page says what a scheduled run does with it, by the rules that judge each
call: `reaches` (a read that needs no person behind it), `proposes` (a write, into the run's batch),
`needs_you` (a read in a person's mode with no delegation, or of a server that asks each member for a secret
of their own: the run stops at it and the schedule with it; a read the owner's delegation of the automation
covers is `reaches`, in their name, S102-12) or `not_offered` (not an operation the owner may
call in Ask now, or a write the policy forbids: a run that names it is refused at its start), each with its
sentence. `last_batch_id` names the last batch of its runs, which the page shows line by line and its owner
confirms there; a confirmation in a session older than 15 minutes goes through the sign-in again and back to
the page. Nothing for the operator to set.

Its owner reads **its runs** there too (ADR 0334 §9, S102-08): `GET /artifacts/{id}/runs` lists the last 50,
newest first, each make work item of their personal space that wrote one of its versions or ran it again,
whatever became of it. A run says how it started (`discussion`, `by_hand`, `schedule`, or `again` when its owner
ran it again from an earlier run's page, `POST /artifacts/{id}/again` with `{"after": run}`; 422 `not_a_run` for
a work item that is not one of its runs), the revision it ran (`version`) and the version it made, the values of
its parameters as they were, its state (`running`, `succeeded`, `failed`) and duration, how many reads were
answered, how many writes its batch proposed and left out as already done, its batch's state, and what went
wrong, in sentences the platform writes (the schedule's stop, a call with nobody behind it, the script's exit, a
batch over its bound, an end that is not a success). `GET /artifacts/{id}/runs/{run_id}` adds its tool calls from
the journal (`tranibor.tool.called` events with the origin `recipe`), grouped by operation and by the identity
they went out as (`person`, `member_secret`, `connector`, or none for a write proposed and a call refused before
it left): how many, how many were answered, refused or failed, the first and the last; never what they carried.
When it failed, it adds the last 200 lines its script printed, each masked as a job's output is. Both answer 404
to anyone but the owner, and to a work item that is not one of its runs; `/artifacts/{id}/runs/{run_id}` in the
console opens the artifact's page on that run. Its owner is told in person (ADR 0246, by Slack or e-mail as
their notices are) of a run of the artifact that failed (`automation_failed`: a run by hand or on its schedule;
the make a discussion asked for is told in its discussion), of its schedule stopped (`automation_stopped`), of a
batch proposed (`batch_proposed`) and of one that expires within a day (`batch_expiring`, queued by the task
loop's expiry sweep), and, while the artifact has a schedule that is on, of an agreement that ends soon
(`automation_agreement_ending`; the assistant's `email` notifier writes too only when none of the person's
connector channels can carry the notice). Each notice is a fixed sentence and a link to the page, never the artifact's title, the
script's output or a server's answer; each is queued once per run, stop or batch; and a batch decided, expired
or voided before its notice leaves is not told of.

Each image is built **from** the runner image: the runner is the entrypoint, the agent is a
subprocess. `requireDigest: false` is for a bench only. The `agent_sandbox` executor claims from one
warm pool built from the runner image: use `k8s_job` for steps that name their own image.

An image in a private registry project pulls with the same `global.imagePullSecrets` as the chart's
own pods (S51-09): the chart puts them on the runners' ServiceAccount (`tranibor-runner`) and hands their
names
to every worker (`TRANIBOR_RUNNER_IMAGE_PULL_SECRETS`), and the `k8s_job` executor names them in each
runner pod it creates — a job step's image and a hosted agent's container alike. A provisioned project's
runners namespace (`proj-<slug>-runners`) gets the same names on its runners' ServiceAccounts
(`gitops.write_project_manifests`, #1173), so a Tekton run there pulls too. Each secret must exist in the
namespace the runner pods run in (`runner.namespacePattern`): provisioning writes only the names to Git,
never a secret, so the tenant's base layer copies the pull secret into each runners namespace.

### How long an offline session lives

A standing delegation that reads by token exchange holds an offline token of your identity provider (ADR 0137),
and the provider may end its session before the days the person agreed to. Declare that bound and the platform
ends the delegation then, says so on the automation's page ("your identity provider ends the session then") and
reminds its owner before (ADR 0356 §8). The platform cannot read it from the provider.

| Setting | Chart value | Default | What it does |
| :-- | :-- | :-- | :-- |
| `TRANIBOR_OFFLINE_SESSION_MAX_DAYS` | `tranibor-api.offlineSessionMaxDays` | unset: unbounded | a number of days, at least 1: a delegation that holds an offline token ends at the sooner of its own end and of this many days after it was granted, one granted before the setting included |

With Keycloak it mirrors the realm attribute `offlineSessionMaxLifespan` (in seconds there: divide by 86400 and
round down), which applies only when `offlineSessionMaxLifespanEnabled` is on; leave the setting empty
otherwise. A delegation that holds no offline token (a connected account, the member's own token) is not
concerned. The reminders count from the sooner end.

### Registries for hosted agents

A hosted agent ([ADR 0080](adr/0080-hosted-prompt-and-voice-agents.md),
[hosted agents](hosted-agents.md)) names its own image by reference. The operator says where such a
reference may come from; the version stores the digest the registry served at publication.

```yaml
global:
  images:
    hostedRegistries: [ghcr.io/acme, registry.internal]   # the default, [], accepts no image source
    hostedCosign: "off"                                     # off | warn | enforce
    hostedCosignKeySecret: ""      # a Secret holding `cosign.pub`, or keyless:
    hostedCosignIdentity: ""       #   the certificate identity, a regular expression
    hostedCosignIssuer: ""         #   its OIDC issuer, a regular expression
    hostedCosignTlog: true         # false: skip Rekor, for a key whose signatures were never uploaded
    hostedCosignPolicy: false      # render the Kyverno ClusterPolicy `tranibor-hosted-images`
    hostedImageMirrors: {}         # registry prefix -> mirror prefix, for the pod's pull only (below)
```

Hosted agents need Kubernetes 1.29 or later. The chart renders the cluster's version as
`TRANIBOR_CLUSTER_VERSION` on the API, from `global.kubernetesVersion` or, empty, from the version Helm
renders for: the cluster's own on `helm install` and under Argo CD, Helm's built-in default under an
offline `helm template` (pass `--kube-version` or set `global.kubernetesVersion` there). The executor
also reads the API server's `/version` before it starts a hosted step.

The chart renders `TRANIBOR_HOSTED_REGISTRIES` and `TRANIBOR_HOSTED_COSIGN` on the API only. A prefix
matches by path segment. The API reads the manifest through the organisation's egress allowlist, so the
organisation must open the registry's host (and its token host, e.g. `ghcr.io` hands tokens from
`ghcr.io/token`). Pulls are anonymous: a private registry is not supported yet. The signature is cosign's,
by the key or the keyless identity above; `enforce` with neither refuses every image. The signer's
variables (`TRANIBOR_HOSTED_COSIGN_KEY`, `_IDENTITY`, `_ISSUER`, `_TLOG`) and the key's mount are on the
API only; [`hosted-agents.md`](hosted-agents.md#signatures-by-cosign-s41-14) says what is verified.

### The `agent_sandbox` executor (the default)

[ADR 0016](adr/0016-agent-sandbox-executor.md) adds an executor on
[`kubernetes-sigs/agent-sandbox`](https://github.com/kubernetes-sigs/agent-sandbox): a warm pool
of sandboxes that have never run anything, and a sandbox that can be suspended across a human
question. It needs the operator, whose CRDs are **cluster-scoped**: a platform team installs it,
a tenant of a shared cluster cannot. It is the default executor
([ADR 0072](adr/0072-agent-sandbox-is-the-runtime-of-a-real-deployment.md)): the chart checks at
render that `extensions.agents.x-k8s.io/v1beta1/SandboxTemplate` is among the cluster's API
versions (Argo CD and `helm install` pass them) and fails, naming the operator and
`global.runner.executor: k8s_job`, when it is not. An offline rendering passes
`--api-versions extensions.agents.x-k8s.io/v1beta1/SandboxTemplate` or sets
`runner.skipOperatorCheck: true`. The namespace's volume quota must cover
`sandbox.storage × (maxActive + warmPool.size + runs finished within the volume's lifetime +
sandboxes suspended while a person answers)`: a suspended sandbox takes no slot of `maxActive`, but keeps
its volume (#3298).

1. **The operator**, pinned to v1.0.6 (API `agents.x-k8s.io/v1beta1` and
   `extensions.agents.x-k8s.io/v1beta1`): `infra/bootstrap/agent-sandbox.yaml` is the Argo CD
   Application, `infra/operators/agent-sandbox/` the pinned source (upstream tag and controller
   image digest). Without Argo CD, the same thing by hand, once:
   `kubectl apply --server-side -k infra/operators/agent-sandbox`.
2. **The policy**: `infra/policies/sandbox-template.yaml` applies Kyverno's non-root rule to the
   pod a SandboxTemplate or a Sandbox describes, so a template that breaks it is refused where it
   is written, not pod after pod in the controller's log.
3. **The chart**:

```yaml
global:
  rbac: { jobRunner: true }           # or the platform grants the same verbs (see rbac-jobs.yaml)
  runner:
    executor: agent_sandbox           # the default, written here to make the choice visible
    runtimeClass: gvisor              # the template's RuntimeClass; "" = the cluster's
tranibor-orchestrator:
  runner:
    # namespacePattern empty = the release namespace: the template lives there
    warmPool: { size: 2 }             # sandboxes made in advance, never used, holding nothing
    sandbox: { storage: 10Gi, storageClassName: "", assignmentPort: 8765, ttlSecondsAfterFinished: 300 }
```

A finished run's sandbox keeps its workspace volume for `ttlSecondsAfterFinished` seconds, then
the controller deletes it. Until then the volume counts against the namespace's quota: size
`storage` × (runs finished in that window + warm pool) against it. At 3600, one ticket's six
stages filled the dev tenant's 10 PVCs / 50Gi, and the next claim found no volume.

#### The workspace volume: any storage class

Tranibor names no storage. `sandbox.storageClassName` picks the class of each sandbox's workspace volume
(empty: the cluster's default class), and the runner reads nothing of the class: whatever a storage puts
at a new volume's root (`lost+found` on ext4, `.snapshot` on an NFS filer, `.zfs`, `System Volume
Information`) is left alone, and the repository is checked out beside it. Only the runner's own trace, the
agent's copy of the repository it seeds in the tree, makes a replay keep a tree's files (#3330, then the
fix that ended the list of names).

What the class must give:

| Need | Why | What breaks without it |
| --- | --- | --- |
| `ReadWriteOnce`, `volumeMode: Filesystem` | the chart asks for both | the claim stays `Pending` |
| ownership by `fsGroup` (a CSI driver's `fsGroupPolicy: File`, or any in-tree volume) | the runner and the agent run as uid 1000, the volume is created as root | the runner cannot write the tree: the run fails at `prepare` |
| a bound per volume (a block device, or a file system with quotas) | one run must not fill a disk others use | an agent fills the node's disk: with `local-path`, the one the node's databases live on |
| a volume that follows the pod across nodes | a suspended sandbox resumes on any node | a node-local volume pins the sandbox to its node, which may be full when the person answers |

Measured on one cluster (2026-12-18, under gVisor, 5,000 small files written, then `git add` and a commit):
a block device (Ceph RBD, ext4) took 9 s, a shared file system (CephFS) 32 s; `git status` and `checkout`
took the same time on both. A block class is the better fit; a file system class works. In a public cloud,
the provider's block class fits as it is (`gp3` on EKS, `standard-rwo` or `premium-rwo` on GKE,
`managed-csi` on AKS); on premises, Ceph RBD, Longhorn or any CSI block driver. Check a class before a
release goes on it: one warm sandbox, then `kubectl exec <sandbox> -c agent -- sh -c 'id; ls -la
/workspace; touch /workspace/x'` must show uid 1000 writing.

The warm pool is rendered with `updateStrategy: Recreate`: when the template changes (an
upgrade changes the runner image), the controller deletes the unclaimed warm sandboxes and makes
new ones. With the operator's default, `OnReplenish`, a stale sandbox stays in the pool until a
claim takes it, so the first run after an upgrade ran in the previous version's runner.

The chart also renders `tranibor-runner-assignment`, a NetworkPolicy that lets only the
orchestrator's `executor` workers reach the assignment port. Where the platform lays the
namespace's NetworkPolicies and refuses a tenant's (an Argo CD AppProject that blacklists
`NetworkPolicy` fails the whole sync on that one object), set
`runner.sandbox.assignmentNetworkPolicy: false`: the platform must then close that port to every
other pod of the namespace itself. Otherwise any pod there can push first and hold a warm sandbox
until the real run gets a 409: it cannot read a run's token (the assignment is sealed to the
pod's key), but it can deny the run its sandbox.

Every pod an agent runs in carries the same labels, whichever executor started it (the warm pool's
template, `k8s_job`'s Jobs and the agent stage of `tekton`'s PipelineRuns): `app.kubernetes.io/name:
tranibor-runner`, `app.kubernetes.io/component: runner`, and `tranibor/sandbox: "true"` (since 0.34.0 under
these names alone, ADR 0226 R9b). A platform that holds agent pods with a policy of its own (a Cilium refusal
of everything but the API, the model gateway, the egress proxy and the memory, say) selects
`tranibor/sandbox: "true"`, as the chart's own policies do, and holds both. Up to 0.27.17 a `k8s_job` pod lacked that label and was outside
such a policy (finding #2082), and up to 0.30.0 a `tekton` agent stage's pod lacked all three (finding #2278);
`tests/charts/test_run_pod_labels.py` fails when the sets part again. On Tekton the labels are the agent
stage's embedded Task's `metadata.labels`, which Tekton gives its TaskRun and pod (a `podTemplate` takes no
labels); the clone's pod (the catalogue's `git-clone`, which runs nothing of the agent's and reaches the git
host) does not carry them.

How a run goes ([ADR 0053](adr/0053-agent-sandbox-as-built.md)): the executor writes the run's
token into a Secret owned by the run's `SandboxClaim`; the controller binds a warm sandbox to
the claim (or cold-starts one from the template when the pool is empty); once it is Ready, the
executor reads the public key the pod printed at boot (through the API server, `pods/log`), seals
the token and the run's environment to it, and pushes only that ciphertext; the pod opens it,
drops its key, and serves that one run for its whole life. Beyond `maxActive`, a run waits as its Secret alone, with no claim and no pod, and
is admitted by class, then in arrival order (ADR 0332, above); a `job` step in the pool's image waits for
`maxActiveJobs` instead. A policy that asks for a RuntimeClass the pool was not made with
is refused, never run without it. The same goes for the image: a pool's pods are made from one
image (`TRANIBOR_RUNNER_IMAGE`, or `pool_image` in the connector), so a step that names its own
image (a `job` with `image:`) is refused with a `ConfigurationError` instead of running in the
pool's image. A deployment on `agent_sandbox` sends such a step to a second executor,
`runner.customImageExecutor` (default `k8s_job`; empty keeps the refusal): the choice is made at
start on the step's image, and the run's executor kind, persisted per run, routes its status, logs
and cancel afterwards. Add `k8s_job` to `global.runner.allowedExecutors`. A run on the second
executor has that executor's capabilities (no suspension across a question).

**The services a project's steps need** ([ADR 0312](adr/0312-a-step-says-which-tests-it-could-not-run-its-sandbox-starts-the-services-they-need-and-a-deployment-check-signs-in-with-a-sealed-account.md) §2). A project may declare
`sandbox.services: ["postgres:16"]`; the deployment decides what it offers and where the images come from:

```yaml
tranibor-orchestrator:
  runner:
    sandboxServices:
      images:
        postgres: harbor.example/dockerhub/library/postgres   # your registry proxy, no tag
      cpu: 500m        # requests equal limits, per service
      memory: 512Mi
```

The tag is the version the project declares (`harbor.example/dockerhub/library/postgres:16`), never `latest`.

**A browser for a step that looks at a page** (ADR 0312, amendment of 2026-12-22). Offer `playwright` and a
step may declare `services: ["playwright:1.66.1"]` on its agent actor in its workflow; that step alone gets a
headless Chromium from Playwright's own image, driven over the Chrome DevTools Protocol at
`BROWSER_CDP_URL=http://127.0.0.1:9222`:

```yaml
tranibor-orchestrator:
  runner:
    sandboxServices:
      images:
        playwright: harbor.example/mcr/playwright   # your mirror of mcr.microsoft.com/playwright, no tag
```

The tag is `v<release>-noble` (`harbor.example/mcr/playwright:v1.66.1-noble`, about 2.5 GB, pulled once per
node). The browser runs as `pwuser` (1001) with `1` CPU and `1536Mi` of its own, whatever `cpu` and `memory`
say (they size the others), and reaches the pod's loopback and what the pod's network policy allows, no more.
A service is a native sidecar of the step's pod (Kubernetes ≥ 1.29), after the egress gate and the agent's
container and before the runner, which starts once its startup probe answers: the image's own non-root user
(999 for PostgreSQL), no privilege escalation, every capability dropped, the default seccomp profile, a
read-only root filesystem with `emptyDir` volumes for what it writes, no token, no secret and no workspace.
It listens on the pod's loopback only. Only `k8s_job` builds the pod per run: on `agent_sandbox` a run with
services goes to `runner.customImageExecutor`, and is refused when that is empty. With no `images`, nothing
is offered and a project's declaration starts nothing. The worker refuses to start on a name the catalogue
does not hold or an image that carries its own tag (`TRANIBOR_SANDBOX_SERVICE_IMAGES`).

A deployment on `tekton` under `global.runner.agentIsolation: container` gets the same second executor
(S87-02): Tekton runs any image, so a step is never routed for its image, only a run whose agent Tekton
cannot isolate, which goes to `runner.customImageExecutor` (`k8s_job` unless the values name another; empty
keeps the refusal). Since S87-05 Tekton isolates every agent itself (below), so the second executor takes
no run there; it stays rendered as the fallback, and `/readiness` names whichever executor isolates the run.

**Tekton's PipelineRun is self-contained** (S87-05). It carries its Pipeline inline (`pipelineSpec`): the
catalogue's `git-clone` Task by reference when the project has a repository, then the agent stage, whose
Task is inline too (`taskSpec`). Nothing of the agent stage is read from the runner namespace: no Task or
Pipeline is installed or copied there for the platform, so no older copy can run. Under `container` that
Task has the agent's own container as a sidecar, `agent`: the container `k8s_job` starts (uid 1001,
read-only root, every capability dropped, no Secret, no `envFrom`, `TMPDIR` and `HOME` at `/exchange`,
`tranibor-runner launcher` as its process), with the Task's workspace, which Tekton mounts in every step and
sidecar at `$(workspaces.source.path)` (the runner is told the same path, `TRANIBOR_WORKSPACE`), an
`emptyDir` `/exchange` shared with the runner's step and an `emptyDir` `/tmp` of its own. The runner's step
gets the environment `k8s_job`'s runner container gets, plus `TRANIBOR_RUNNER_AGENT_ISOLATION=container`
and the launcher's port. Tekton waits for a sidecar to be ready before the first step (its default,
`await-sidecar-readiness: "true"`; the sidecar's startup probe is the launcher listening) and stops it
after the last step; with Tekton's `enable-kubernetes-sidecar` feature flag (Kubernetes 1.29+) the sidecar
is a native one. The executor renders the same Task for either: Tekton's controller makes the difference.
Both were run on kind (runc) and on AKS (Kata) with Tekton Pipelines v1.6.0 (S87-06). Under gVisor
every step of the agent stage fails, `failed to load /tekton/bin/entrypoint: permission denied` (#2361):
Tekton copies its entrypoint with mode 0311 and gVisor starts a container's process only from a binary it
may read (`tests/cluster/test_gvisor_tekton_entrypoint.py`, in the `hosted-cluster` job),
so the pair is refused before any run: the chart does not render `global.runner.executor: tekton` with a
gVisor `runtimeClass` (`gvisor`, `runsc`), the executor refuses a run whose pod would name one (a
`sandbox.runtime: gvisor` policy on a deployment that names no class), `/readiness` lists `runtime-class`
as to do, and `tranibor cluster check` fails its RuntimeClass check. Keep gVisor with `k8s_job`.
A Tekton sidecar needs no Kubernetes version of its own,
so `tekton` does not refuse an older cluster as `k8s_job` does.

When an agent asks a question, its sandbox is **suspended** (pod gone, workspace volume kept)
and the answer resumes the same run in it: one run, not two. The policy bounds the wait:
`sandbox.suspend_max_hours` (default 24, `0` = never suspend); past it the sandbox is deleted
and the answer replays the stage. A suspended sandbox has no pod and **takes no runner slot**
(`maxActive` counts pods, #3298); the answer brings its pod back at once, even when every slot is
taken, so a person who answered never waits behind the queue (the soft cap is exceeded until a run
ends). It still holds its **workspace volume** (a PVC of `sandbox.storage`, 10Gi by default) until it
is resumed and ends or the bound passes: on a namespace with a PVC or storage quota, size the quota as
above, or the volume quota, not the cap, becomes the limit and a new claim does not bind. The workspace survives, and so does the agent's
conversation when the agent can reload it (ACP `loadSession`); otherwise the run journal says so
(`session/load.unsupported`) and the agent starts a new conversation in that workspace, with the
answer at the head of its prompt and a **recap of its own earlier work** before it (ADR 0223): its
stage and task, its last plan, its last messages, the names and outcomes of its last tool calls and
the question it asked, taken from the transcript the workspace kept, without calling a model, at most
8,000 characters, secrets masked and any excerpt the injection patterns flag withheld. The answer says who
gave it and when. A conversation that reloads gets no recap. The run's journal records
`session/recap` (sizes and sections, never the text).

The chart then renders a `SandboxTemplate` and a `SandboxWarmPool`, both named
`tranibor-runner` (the former pair, kept at size 0 for the window, is gone since 0.34.0: see the upgrade
notes of R9b). A warm sandbox's pod mounts no service account token and no secret: its
runner waits for one assignment, pushed by the executor after a claim has bound the sandbox to a
run. A per-project `namespacePattern` (`proj-{slug}-runners`) is refused at render time; the
provisioning does not write a template per project yet.

To prove it on a cluster that has the operator (non-destructive: one namespace of its own,
deleted afterwards), name that cluster explicitly:

```bash
TRANIBOR_CLUSTER_CONTEXT=<context> TRANIBOR_CLUSTER_ALLOW_SHARED=<context> make test-cluster
```

Each capability the executor announces (`queue`, `renew`, `snapshot`, `suspend`, `resume`) has a
test there marked `@pytest.mark.capability("agent_sandbox", …)`; CI refuses an executor that
announces a capability without one.

**Say what this installation can run.** A project created without an `agent` or `models`
section inherits the deployment's backend and model profiles; without them, it falls back to the
contract's defaults (`claude-code`, no profile), and a template's agents never reach a model on an
installation that serves another backend:

```yaml
global:
  agents:
    defaultBackend: opencode
    allowedBackends: [opencode]
    modelProfiles: { standard: platform/standard }   # profile → gateway model
```

These values, and `global.runner.allowedExecutors` / `TRANIBOR_EXECUTOR_KIND` for the executors,
are where backends and executors are configured; *Administration → Platform* only displays them
(its backend switch is enforced at stage start and feeds readiness; there is no `PUT /platform/executors`, S42-07b).

A project that names its own `agent` or `models` keeps them. When a runner pod dies before it can
report — an image it cannot pull, a backend it cannot reach — the run says so: the runner's exit
code and what it means (`30`: agent backend unreachable, `50`: a skill missing or with a wrong
digest, `60`: an input that does not match its digest, `80`: the context reduction the policy requires did not start, `90`: confinement required and the kernel cannot confine the agent, ADR 0094, `120`: the fakes are on in staging or prod…), or why the container never started.
An agent that fails before its first prompt is reported by the runner itself, with exit `30` and a
failed result whose reason says how: `agent_unreachable` (it could not be started, or did not answer
`initialize`), `agent_exited` (its process ended first: said when it ends, with its exit code, not after
the 60 s `initialize` timeout) or `agent_session_refused` (it answered `session/new` with an error); the
run's journal holds a `run.failed` event with the phase (`start`, `initialize`, `session`), the reason and
the agent's last error lines (#1986).

## Theme

The community edition serves one theme, its default (`GET /api/v1/theme`, public). Customising the
look (colours per mode, radii, title font, logo, product name, footer, default mode) is an
enterprise feature: an extension calls `tranibor_api.extensions.declare_theme_provider(fn)` with
`fn(session, org) -> dict | None` and the core validates what it returns (schema, then the
console's contrast budget on the effective colours). The colours are the graal design system's 101 roles
(`primary`, `primary-text`, `surface-1`, `foreground`…, as `#rrggbb` or `oklch(L C H)`), the theme carries
`schema_version: 1`, and it may `extends` a shipped theme (`graal`, `graal-night`); a theme written with the
former `--tranibor-*` role names (no `schema_version`) is still read, renamed and served in the new names
until 0.35.0 ([ADR 0299](adr/0299-the-console-s-look-comes-from-the-graal-design-system.md)). An invalid theme is replaced by the default
(`X-Tranibor-Theme: fallback`, with the violations in the API log); an extension can check a theme
itself with `tranibor_api.theme.validate_theme`. The radii a theme may set are `radius.control` (0 to 8 px),
`radius.surface` (0 to 12 px) and `radius.pill` (0 to 999 px, on badges, chips, counters and bars; absent
keeps them round, 0 makes them square; dots and avatars always stay round, S39-03d, ADR 0210). A theme cannot change the mono font, the layout or
the attribution line. Fonts and images are served by the API under `/api/v1/` so that the console's
CSP stays unchanged; hand files to a plugin with `tranibor-api.extraVolumes` (S39-03c). A page the platform
shows (an `html` artifact, a report) carries the title font too (S102-15): the content host reads each face
through the API's own public route, keeps a woff2 file of at most 512 KiB, and serves it at
`/libs/theme/<org>/<sha256>.woff2` with `--g-font-title` naming the family, so no font policy changes. A face
must therefore be readable at its `/api/v1/` path without a session, as the sign-in page reads it.
The console reads the instance theme on the server before drawing anything (`TRANIBOR_API_URL`,
1.5 s timeout, cached 60 s; any failure gives the default look) and applies it as CSS variables in
the page, so the first paint is already themed; the person's organisation theme replaces it right
after hydration. A person's own light/dark choice always wins over the theme's default mode. See
[ADR 0064](adr/0064-a-theme-is-data-the-console-applies.md).

An organisation's own look (S42-13) follows the person, not only the instance:
- When the person picks or is given an organisation, the console remembers its slug in
  `localStorage` (`choregos.org`) and in the non-HttpOnly cookie `tranibor_org`. The root layout
  reads the cookie and asks `GET /api/v1/theme?org=<slug>`, so the first paint, sign-in page
  included, already wears that organisation's name, logo, favicon, colours and footer. The cookie
  only SELECTS a public look: it grants nothing, a value that is not a slug (`[a-z0-9-]`, 63
  characters at most) is ignored, and the theme is memoised per organisation for 60 s in a
  bounded cache (32 entries).
- The footer sentence, the attribution line and the favicon follow the theme the client holds, so
  they change with the organisation once it is swapped in. The attribution to the publisher stays.
- A long product name is cut in the header and shows whole in a tooltip.
- A logo is a file the organisation uploads, never a URL (the console's CSP serves images from
  `'self'`, `data:` and `blob:` only). A theme editor in an edition offers it as a form field of
  `format: "asset"` (ADR 0032 addendum); the community core serves no organisation theme, so
  it has no such upload route.

## Playbooks and the tool catalogue

Both are brought by the deployment, as ConfigMaps, and both are optional.

```yaml
global:
  playbooks:
    configMap: tranibor-playbooks      # one key per role: <role>.md
    mountPath: /etc/tranibor/playbooks
  toolCatalog:
    configMap: tranibor-tools          # key: catalogue.yaml
    mountPath: /etc/tranibor/tools
    fileName: catalogue.yaml
    credentialsSecret: tranibor-tool-keys   # provider keys, injected into the API
```

Playbooks let a deployment replace **any** role prompt, including `implement`, without
touching the platform — that is what makes the engine usable outside software.

The tool catalogue declares third-party capabilities the platform uses **on behalf of** an
agent, with the provider credential staying server-side. Two kinds of entry:

```yaml
tools:
  # A plain HTTP API.
  - name: verifier_adresse
    description: Normalises a French postal address.
    provider: api-adresse-data-gouv
    input_schema: { type: object, required: [adresse], properties: { adresse: { type: string } } }
    http:
      method: GET
      url: https://api-adresse.data.gouv.fr/search/
      query: { q: "{{ adresse }}", limit: "1" }
    price_eur: 0.0

  # A tool from an MCP server OUTSIDE your organisation.
  - name: rechercher_entreprise          # the name YOUR agents see
    description: Looks a company up at a third-party provider.
    provider: annuaire-externe
    groups: [rh]                          # only projects in this group may use it
    input_schema: { type: object, required: [siren], properties: { siren: { type: string } } }
    mcp:
      url: https://mcp.provider.example/mcp
      tool: company_lookup                # the name THEY use
      headers: { Authorization: "Bearer {{ credential }}" }
    credential_env: FOURNISSEUR_MCP_KEY   # the variable name, never the key
    price_eur: 0.05
    result_max_bytes: 16384               # optional: how much of an answer the agent reads
```

`result_max_bytes` (at least 1024) replaces `TRANIBOR_BROKER_RESULT_MAX_BYTES` (64 KiB) for that
entry; `TRANIBOR_BROKER_RESULT_CEILING_BYTES` (1 MiB) bounds both, and an organisation's
per-operation caps on its connectors too ([usage](usage.md), S40-17).

`TRANIBOR_BROKER_PROFILE_TOOL_CAP` (16 by default, at least 1) bounds the tools one profile entry of an
agent's `mcp_servers` offers over all the instances that implement the profile; the ones left out are named
in the run's journal ([plugins](plugins.md#calling-a-profile), ADR 0224).

`TRANIBOR_ASK_SOURCE_TOOL_CAP` (200 by default, at least 1) bounds the tools the connectors an administrator
opened to the house assistant offer to one discussion turn, over all of them, taken round-robin across
connectors (ADR 0282). The ones left out are named on *Administration ›
Ask* ([plugins](plugins.md#the-house-assistant-and-the-organisations-mcp-servers), [ADR 0277](adr/0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)).

`TRANIBOR_ASK_DIRECT_TOOL_TOKENS` (30000 by default; 0 switches it off) is the estimated weight above which those
tools are no longer sent whole with every model call: the turn is offered one tool, `load_tools`, that names each
of them with one sentence, and the model loads the ones it needs. The same happens when there are more tools than
the cap, so none is left out. It concerns the platform's own loop; a personal runner's turn keeps the list and the
cap ([ADR 0296](adr/0296-past-a-size-ask-names-its-tools-in-an-index-and-loads-the-ones-it-needs.md)).

`TRANIBOR_TURN_SPEND_READBACK_TIMEOUT_S` (30 by default; 0 books at once what the loop measured) and
`TRANIBOR_TURN_SPEND_READBACK_STEP_S` (1.5 by default) bound how long a discussion turn's settlement waits for
the gateway to have written the turn's spend (LiteLLM writes it in batches, after the call), and the pause
between two reads. The wait is off the answer; the turn is booked once it shows, and the turn's key is revoked
after. Past the timeout the loop's own token count is booked and the turn's `turn.ended` event says `estimated`
([ADR 0289](adr/0289-a-discussion-turns-spend-is-read-back-once-the-gateway-has-written-it.md)).
A run's spend is read back the same way, by the orchestrator's `collect_spend`, when its runner counted the run's
tokens: `TRANIBOR_RUN_SPEND_READBACK_TIMEOUT_S` (30 by default; 0 reads once) and
`TRANIBOR_RUN_SPEND_READBACK_STEP_S` (1.5 by default), set on the orchestrator. Past the timeout the runner's own
count is booked, at the gateway's listed prices, and the run's tokens say `estimated` (#3069).

`TRANIBOR_ASK_PERSON_LISTING_TIMEOUT_S` (3 by default) bounds one `tools/list` that Ask makes as a person, for
a connector that declares `lists_per_person`; past it Ask offers the person's last good listing under 24 h old,
else every operation. `TRANIBOR_ASK_PERSON_LISTING_TTL_S` (600 by default) is how long what a server listed for a
person is kept, in the memory of each API replica: a discovery or an edit of the connector renews it with no
message between replicas, and a failed listing is kept 60 s. The series
`tranibor_ask_listing_undiscovered_total` counts the tools a person's listing named that the connector never
discovered ([ADR 0285](adr/0285-ask-offers-what-the-server-lists-for-the-person.md)).

### How a tool reaches the agent

An agent never calls a provider. It calls an MCP server that runs **in its own pod**, on
`localhost:7777`, and that server calls the platform's internal API with the run's token. The
platform makes the outbound call, with the provider credential, and writes a `kind=tool` line to
the cost ledger.

That local address is always announced, and somebody always serves it:

| Executor | Who serves `localhost:7777` |
|---|---|
| every executor | **the runner itself** (`runner/local_tools.py`), which starts the server when the announced address is local and nothing answers |

A sidecar, where one exists, keeps the port: the runner probes first and stands aside. A **non**-local
address is served by nobody automatically — that is a deployment providing its own server, and the
runner deliberately abstains.

Two things have to be true for an agent to actually get a tool, and both are easy to miss:

1. the deployment declares it in the catalogue (`global.toolCatalog.configMap`);
2. **the project declares that it uses it** (`tools:` in its configuration). The catalogue says
   what exists; the project says what it draws on. A tool that is in the catalogue and not in the
   project's list comes back `allowed: false`, and the agent correctly reports that it has no such
   tool — which is exactly what happened on the dev tenant on 2026-09-27, and cost an hour.

### The tool bridge

When a run is offered tool scripts (`tools.scripts` in its stage input,
[ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md)), the server on `localhost:7777` also
serves the **tool bridge** (`tranibor_tools_mcp/bridge.py`): a script the agent writes calls the run's tools
through it, holding no credential of its own.

| Route | What it does |
|---|---|
| `GET /bridge/v1/tools` | the run's tool list as `GET /internal/runs/{id}/tools` answers it, whole (`inputSchema`, `outputSchema`, `x-tranibor-access`) |
| `POST /bridge/v1/tools/{name}` | the body is the arguments (empty means `{}`), relayed to `POST /internal/runs/{id}/tools/{name}` with the run token, `X-Tranibor-Tool-Origin: script` and the request's `X-Tranibor-Script` (64 lowercase hexadecimal characters, else `400`); the API's answer comes back unchanged, status and bytes: a `200` carrying `{status_code, result, remaining, suspicions}`, or the API's problem with its own status (`404`, `409`, `429`, `400`) |
| `POST /bridge/v1/scripts` | `{"sha256", "text"}`: the script's text, journaled once per digest (`201` the first time, `200` after); a text over 64 KiB or a digest that is not the SHA-256 of the UTF-8 text is a `400` |

The bridge adds no rule: the API governs each call as it governs the model's. It bounds what it relays: at most
`max_concurrent_calls` (1-16, default 4) calls of the run at once, the next one waiting for a place rather than
refused; 60 s per call (a governed write waits up to 30 s on the API's side), after which it answers `504`; `502`
when the API cannot be reached; `413` for a request body over 1 MiB. Without `tools.scripts` the routes answer
`404`, as routes that do not exist.

It journals `tools.script` (`sha256`, `bytes`, `text`) and, for each relayed call, `tools.script.call` (`tool`;
`status_code`, the answer's own on a `200`, `202` for a proposal, the HTTP status otherwise; `duration_ms`;
`response_bytes`, what it handed back; `script_sha256`, or null; `action`, the id of the governed action a `202` proposal
created, when the API named one). The runner's own server writes them into the
run's journal and says `bridge: true` on its `tools.local` event. A `tranibor-tools` server started apart from the
runner (a deployment's own sidecar; Tekton's Task had one until S87-05) is not told its run's input: it reads it
from the API (`GET /internal/runs/{id}/input`, with the run token) on the bridge's first request, and posts its
events through `POST /internal/runs/{id}/events`, numbered from 1,000,000,000 so that they never take a number of
the runner's. The run's journal is ordered by number, so that server's events come after the runner's; each
carries its own time.

The runner also writes the client a script imports (S57-08, [ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md)
§3): `choregos_tools` under `$TMPDIR/choregos/tools`, outside the workspace and anew for each run, from the list
`GET /bridge/v1/tools` hands back (the runner reads it with its own client, so the same list whether it or a
server of its own serves the bridge); the package's code is `packages/runner/src/tranibor_runner/tool_client.py`,
copied, and only the per-server modules and the index are generated. The agent's environment gains
`TRANIBOR_TOOLS_DIR` (that directory), `TRANIBOR_TOOLS_BRIDGE` (`http://<the tool server's host:port>/bridge/v1`),
`PYTHONPATH` (the directory first, an existing value kept after it) and `TMPDIR` (the runner's temporary
directory, which the confinement lets the agent write), for every shell backend; its first prompt gains the
section "Calling tools from a script", after the agent's instructions and before the task (S57-11b), and the
journal says `tools.instructions` (`included`: the prompt holds it, `bytes`: its size). The runner creates `$TMPDIR/choregos/scripts`, where that section tells the agent
to write its scripts: its write guards (`GuardRails.check_write`, Claude Code's `check_scope.sh`) and the ACP
client's file system let the agent's file-write tool write beneath it — no `.` or `..` segment, no
secret-looking file —, and nowhere else outside the workspace, the client's directory included (#1365). The run's journal says `tools.client` (`written`, `tools`, `modules`, and
`error` when the tool list could not be read: the client is then written without modules, `call` reaching a
tool by its name); a client that cannot be written (`written: false`) leaves the run without it and without
the section (and without `tools.instructions`). A run that is not offered scripts gets none of it.

No new port and no new credential: the routes are on the port the agent's MCP client already uses, so the
confinement's port list is the same with and without scripts, and the run token stays with the runner (or the
sidecar), in no answer and no journal line. Each relayed call holds one API database connection for its whole
length (#1354): a run that scripts can hold `max_concurrent_calls` of them at once, besides its model's own calls.

### A catalogue tool that may write is not offered

Writes reach a third party only as governed actions (ADR 0034 §7), and a catalogue call is not one.
A catalogue tool **may write** when it is an http tool whose method is not `GET`, or a remote `mcp:`
tool. Unless the deployment declares `read_only: true` on the entry, such a tool is not listed in the
run's tool list, is shown `allowed: false` on the project's tools page, is left out of the observability
sources, and a direct call answers 409 `catalogue_write_refused` before any provider call or cost line.
`read_only: false` says the same as leaving it unset on a writer. The catalogue still loads: an old
catalogue does not stop the API from starting.

- A POST or MCP tool that only reads (a search, a lookup): add `read_only: true` to its entry.
- A tool that writes: declare the server as an organisation MCP connector. The broker serves its
  operations, each with its own policy, and its writes are governed. The tools of a plugin's server
  (ADR 0096) are such connectors, not catalogue entries, and are not affected by this rule.

### The rules that make an external MCP server safe to add

- **The run token never leaves the platform.** It authenticates the agent *to us*; handing it
  to a third party would hand over the ability to write into the platform — post a result,
  file a finding, widen a scope. The remote receives `credential_env`, a key that is only
  good for it. A test asserts the run token appears in neither the headers nor the body of
  the outgoing request.
- **You expose a subset, under your own names.** The catalogue names the remote tool
  (`mcp.tool`) separately from the name your agents see. Publish three tools of a server that
  offers sixty; the agent never sees the URL nor the remote name.
- **Each tool opens to groups.** `groups: [rh]` on the tool, `groups: [rh]` on the project.
  **Two locks that say different things**: the deployment says *who is entitled*, the project
  says *what it uses*. Without the first, the project's own list would be the only control —
  and the project team can edit it. A tool with no `groups` restricts nothing.
- **The list does not discover itself.** Tranibor never asks the remote server what it
  offers. The catalogue is written and reviewed in a pull request, and does not grow because
  a provider shipped something new.

A project declares what it calls in its own configuration (`tools: [verifier_adresse]`, or
`["*"]` for everything it is entitled to) and which groups it belongs to (`groups: [rh]`).
Both default to empty, which means **no tools at all**. See [ADR 0014](adr/0014-a-platform-held-tool-catalogue.md)
and `demo/tools/catalogue.yaml` for a working example that needs no key at all.

The catalogue's top-level key is `tools:`. The former key was removed in 0.24.0: a catalogue that
still uses it is refused (see "Upgrading to 0.24").

## Connecting an external knowledge index

A corpus too large for a built-in knowledge base (tens of thousands of pages, permissions that differ page by
page) lives in an index another system fills, and a base becomes a window on it
([ADR 0291](adr/0291-knowledge-at-scale-an-external-index-and-per-document-permissions.md)). The platform only
queries the index, through an **Ecphoria** index's documents API, and never writes to it; a document pipeline
you run extracts, cleans, resolves each document's permissions and loads it. This page is what the operator
sets up; the administrator's and the user's side is in [Usage](usage.md#a-knowledge-base-that-is-an-external-index).

**1. The connector.** An organisation administrator declares one connector per index: kind `knowledge-index`,
type `ecphoria` (**Connectors → Add**, family *Knowledge indexes*; `/connectors/installed/new?type=knowledge-index/ecphoria`):

| Field | What it is |
|:--|:--|
| `base_url` | The address of the index's HTTP API, reachable from the API pods (`http://index.<namespace>.svc:8432`, or an `https://` address) |
| `tenant` | The index's tenant that holds the documents (sent as `X-Ecphoria-Tenant`); empty: the key's own |
| `token` (secret) | A key of role **`service`**, typed once in the console (write-only, sealed: [ADR 0058](adr/0058-connector-secrets-are-write-only-values.md)) or given as a reference by an operator |

**2. The key, and why that role.** Only a key of role `service` may *assert the principals* of the person a
request is made for: that is how the index answers "what may this person read" with one key, instead of one key
per person. It follows that this key **can read as anyone**, so it is a high-value secret: give it to this
connector alone, rotate it as you rotate any service credential, and do not reuse a key that can also write. The index refuses a search or a read made with a key of another role (`403`); the
base's page then shows the index's refusal.

**3. Reachability.** The API pods open the connection (a search, a read, the page's counts), so the index's
address must resolve and be allowed from the API's namespace (the chart's network policies and the cluster's
DNS). No check of the organisation's egress allowlist
([ADR 0066](adr/0066-the-organisation-egress-allowlist.md)) was found on this path: the cluster's network policy is the gate. With an
`https://` index behind a **private CA**, the CA must be in the API's trust store. This deployment has no
setting of its own for that: the adapter uses the process's default trust (the image's system roots, or the
bundle `SSL_CERT_FILE` names). Mount your CA bundle into the API pod with `tranibor-api.extraVolumes` and
`extraVolumeMounts` (see "Extra volumes for the API") and point `SSL_CERT_FILE` at it with `global.extraEnv`;
that variable then applies to every outgoing HTTPS call of the API and the workers, not to this connector
alone. (`global.egress` and the audit export's `caFile` are other settings and do not apply here.)

**4. What the platform sends.** For each read it makes for a person, the platform sends their **principals**,
asserted in the request body (the vocabulary of ADR 0291); the index compares them exactly with each document's ACL:

| Principal | Where it comes from |
|:--|:--|
| `user:<e-mail, lower case>` | The e-mail the identity provider asserted at the person's sign-in, lower-cased by the platform |
| `group:<directory group id>` | Each organisation group of the person that a directory pushed with an external id (SCIM `externalId`); a group made in the console has none and is no principal |
| `atlassian:<account id>` | The person's linked Atlassian account, for a connector whose `url` is on `atlassian.com`; none when they linked none |
| the base's everyone principal (`org:all`) | `index_config.everyone_principal`, when the base names one: the principal every member holds in the index |

A read made for nobody (a schedule, a webhook) sends **no principal** and gets only the documents that carry no
restriction; the same holds when a person's sign-in gave no e-mail.

**5. What that trust rests on.** Per-document permissions are **as good as two things you operate**: (a) the
identity provider's e-mail, because `user:<e-mail>` is whatever it asserted at sign-in, so an IdP that lets a
person choose or change their address, or that does not verify it, lets that person hold another's principal; and
(b) the pipeline that wrote the ACLs, because the index enforces exactly what it was loaded with, and a
principal the pipeline could not resolve matches nobody (a document whose only principals are unresolved is
hidden from everyone). The platform adds no check of its
own on either, and a right withdrawn at the source reaches the index only when the pipeline refreshes it.

**6. When the index is down, or refuses the key.** A search over several bases still answers: the base whose
index did not answer is named in `unavailable` and the console, a conversation and the MCP door say the result
is incomplete; the other bases answer. A connector that is missing or whose key the index refused is a
configuration error: the base's page shows the reason in an error banner (instead of zeros), the console's
search of that base answers `502` with the reason to administrators, and a run or a conversation is only told
the index is not answering. Nothing is lost: the base is a pointer, so fixing the connector or the index is
enough.

## Network access: the egress allowlist and its ceiling

The organisation's administrator decides, in the console, which hosts the platform may call for
the organisation ([ADR 0066](adr/0066-the-organisation-egress-allowlist.md)), within the bounds of
its policy ceiling's `network` section ([ADR 0070](adr/0070-network-access-is-bounded-and-enforced-per-run.md),
amended: one model). What only the operator sets is one `global.egress` block — the keys below and
those of the per-run egress proxy (`enabled`, `denyDomains`…, further down) — rendered as `TRANIBOR_EGRESS_MODE`,
`TRANIBOR_EGRESS_CEILING` and `TRANIBOR_EGRESS_PLATFORM_CHANGE` on the API and every worker:

```yaml
global:
  egress:
    mode: enforce          # enforce | warn | off
    ceiling:               # mirror the cluster's network policy, per pod family
      api: [api.github.com, github.com]
      workers: [api.github.com, "*.atlassian.net"]
      runners: [github.com, pypi.org]
    platformChange:
      format: text         # cilium-fqdn | kubernetes-networkpolicy | text
      owner: "the platform team"
      entries: {api: api-github, workers: provisioning, runners: runner}   # opaque template data
      template: |
        platform/tenant-base/values-choregos-dev.yaml, entry `{{entry}}` (selector {{selector}}), add:
        {{#hosts}}  - {{.}}
        {{/hosts}}Reason: {{reason}} (requested by {{requested_by}}, origin {{origin}}).
      issueUrl: "https://github.com/ACME/platform/issues/new?title=egress%3A%20{{hosts_csv}}&body={{snippet_urlencoded}}"
```

- **`ceiling`** is what the cluster lets through. An absent or empty family is *unknown*: it is not
  checked and the organisation's list alone governs. Keep it in step with the cluster's policy:
  nothing verifies the mirror.
- **`template`** is mustache: `{{family}}`, `{{selector}}`, `{{entry}}`, `{{hosts_csv}}`,
  `{{ports}}`, `{{reason}}`, `{{origin}}`, `{{requested_by}}`, `{{#hosts}}…{{.}}…{{/hosts}}` and
  `{{#fqdns}}` (`matchName: "h"` lines). Without one, the console shows a neutral Cilium `toFQDNs`
  fragment per family. `issueUrl` takes the same placeholders, URL-encoded, plus
  `{{snippet_urlencoded}}`. Tranibor can prefill an issue; it cannot open a pull request.
- **`mode`**: `enforce` refuses a host the organisation has not allowed (and a call with no policy
  in context); `warn` logs `egress.would_refuse` and passes; the code default under
  `TRANIBOR_FAKES=1` is `warn` (and no process starts on the fakes in `staging` or `prod`).
- **Upgrading**: the migration seeds an `allowed` rule for every host an organisation already calls
  (connectors, web and git knowledge sources, skill sources). Review them in `/admin/egress`.

## An MCP gateway (ADR 0105)

An MCP gateway is another product, never part of this chart
([ADR 0105](adr/0105-choregos-consumes-an-mcp-gateway-it-never-is-one.md)). With the default
NetworkPolicies on, the chart still has to let the platform reach the one you run. The
`global.mcpGateway` block does that, and nothing else; a default render changes nothing.

| Key | Effect |
|---|---|
| `internalHosts` | Exact host names, rendered as `TRANIBOR_MCP_GATEWAY_INTERNAL_HOSTS` (a JSON list) on the API and the workers. The API refuses them as a run's destination, and the platform may call them. An unlisted host is called only when every address its name resolves to is public, at each call: a gateway reached by a public name that resolves to a private address (split-horizon DNS) is listed here. |
| `hosts` | Appended to the `api` and `workers` families of `global.egress.ceiling`, only when you declared those families (an undeclared family stays *unknown*; `runners` is never touched). |
| `namespace`, `podLabels` | In-cluster gateway: the policy `tranibor-mcp-gateway-egress` opens that namespace (and those pod labels). |
| `cidrs` | External gateway: one `ipBlock` per CIDR. |
| `ports` | TCP ports opened (default `[443]`). |

The policy is rendered when `namespace` or `cidrs` is set. It selects the API and orchestrator
pods only: the API calls the gateway to list tools, and an approved write runs in an orchestrator
worker. **Never the runners**: a run is untrusted code, and the gateway holds the credentials a run
must not reach, so the runner policy is unchanged and the API also denies the gateway's hosts to
runs. A plugin's server is run by the platform in-cluster, is never reached through the MCP gateway
and needs nothing from `global.mcpGateway` (see [Plugin servers](#plugin-servers)).

`internalHosts` is a separate list from `global.egress.denyDomains` on purpose: `denyDomains` also
bounds the platform's own calls, which must reach the gateway. Runs are kept off it by the API.

In-cluster gateway:

```yaml
global:
  mcpGateway:
    internalHosts: [gateway.mcp.svc.cluster.local]
    namespace: mcp
    podLabels: {app: gateway}
    ports: [8080]
```

External gateway:

```yaml
global:
  egress:
    ceiling:
      api: [api.github.com]
      workers: [api.github.com]
  mcpGateway:
    internalHosts: [gateway.example.test]
    hosts: [gateway.example.test]
    cidrs: [203.0.113.0/24]
```

## A customer's own host, end to end (ADR 0175, S74-04)

A customer who wants `agentic.client.com` to open the instance on its organisation points a CNAME at
the instance. Four things make it work, in this order; the chart does the third and nothing else.

1. **Claim the host in the console** (enterprise edition: the organisation's claims). The console shows a
   DNS TXT challenge: the customer creates `_choregos-challenge.agentic.client.com` with the token it
   shows. A host is served as the organisation's only once that proof is verified (within 30 seconds of
   the proof, and withdrawn as fast). Without the proof the host still answers, with the instance's own
   look and sign-in.
2. **DNS, on the customer's side**: `agentic.client.com. CNAME <the instance's host>.`, with no `AAAA` and
   no `CAA` record that excludes the issuer; the ingress's port 80 must be reachable from the Internet,
   because the certificate is issued by HTTP-01 (so: one certificate per host, never a wildcard).
3. **The chart value**, in `global.customHosts` (rendered by `templates/custom-hosts.yaml`):

   ```yaml
   global:
     customHosts:
       hosts: [agentic.client.com]
       kind: nginx-mergeable        # ingress | nginx-mergeable | httproute
       className: nginx
       certificate:
         issuerRef: { name: tranibor-issuer, kind: Issuer }   # the tenant's namespaced HTTP-01 Issuer
   ```

   | Value | Default | What it does |
   | :-- | :-- | :-- |
   | `hosts` | `[]` | bare lower-case DNS names, with a dot. No scheme, port, path or wildcard. A name the chart already routes (console, API, run door, outposts' door, `publicUrl`, `apiUrl`) fails the render, and so do two hosts that give the same object name |
   | `kind` | `ingress` | `ingress`: one Ingress per host (TLS, API paths, then the console). `nginx-mergeable`: NGINX Inc. (`nginx.org`) accepts one Ingress per host, so each host gets a **master** (host and TLS secret, no path) and two **minions** (the API's paths, the console's). `httproute`: one HTTPRoute per host on the Gateway; the Gateway listener and its certificate are then the operator's (a route cannot add a listener) |
   | `className` | `tranibor-api.ingress.className` | `ingressClassName` of the Ingresses |
   | `annotations`, `minionAnnotations` | `{}` | the Ingress's (the master's) own annotations, and the minions' (`kind: nginx-mergeable`). `nginx.org/mergeable-ingress-type` is the chart's and cannot be overridden |
   | `gateway`, `gatewayNamespace` | the API's | `kind: httproute` only |
   | `certificate.enabled` | `true` | one cert-manager `Certificate` per host, `tranibor-host-<host with dashes>`, whose secret `<name>-tls` the Ingress terminates TLS with. Off: bring the secrets |
   | `certificate.issuerRef` | name empty | the Issuer (name, kind `Issuer`, group). Required when `certificate.enabled`: the render fails without a name |

   The routes are the canonical host's: the API's paths (`/api`, `/mcp`, `/a2a`, `/healthz`, `/readyz`,
   `/downloads`, the OAuth metadata and the two install scripts), everything else to the console. A test
   (`tests/charts/test_custom_hosts.py`) fails if they drift from `tranibor-api`'s own route.
   **Guards are not weakened**: the hosts are added to `TRANIBOR_PUBLIC_HOSTS`, so the run's API
   (`/api/v1/internal`) is closed on them as on the canonical host **before** any proof, and the
   verified hosts follow at run time (origin guard, redirect targets), with no setting. The ingress must
   overwrite a client-supplied `X-Forwarded-Host` (NGINX Inc. sets it from the request's host by default; check your controller's behaviour, the chart cannot).
4. **The identity provider**: add `https://agentic.client.com/api/v1/auth/callback` to the valid redirect
   URIs of the Keycloak client `choregos` (and the host to its web origins; `platform-realm.json` of the
   infrastructure repository), or to the customer's own provider if the organisation has one. SAML
   organisations keep signing in on the canonical host.

What is **not** automated: the TXT proof, the CNAME, the Keycloak entry, and the Issuer itself (a
namespaced HTTP-01 Issuer for the tenant, with the policy exception for the solver pod, is the
infrastructure repository's: `docs/ACME-CUSTOMER-DOMAINS.md`). **With NGINX Inc.** the solver Ingress that
cert-manager creates for the challenge lands on a host that already belongs to the master: the Issuer's
HTTP-01 solver must make it a minion too
(`ingressTemplate.metadata.annotations: {nginx.org/mergeable-ingress-type: minion}`), or the controller
answers "All hosts are taken by other resources". That interaction, and whether the controller serves a
master whose TLS secret does not exist yet, are not proved by the chart's tests (no cluster): try one
host on dev first.

## The content host: where a page written by a model runs (ADR 0301)

An `html` artifact is a page a model wrote, with its scripts, and a `mermaid` one is drawn by a script. They
run in a frame of the console, and only from a host of their own, the **content host**. Nothing runs without
one, and nothing else changes: an `html` artifact stays a download and a diagram stays text.

**Why another host.** What a model writes follows what its sources told it, so the script of such a page is
treated as hostile. The frame is the first wall: the page has no origin, no storage, and a policy that opens no
connection. The host is the second, for the day the first one has a hole: the console's session cookie belongs
to the console's host alone (it has no `Domain`), so a browser never sends it to the content host, and a page
there is a stranger to the console and to the API.

**Which name.** Best, a name on **another registrable domain** than the console's (`example-content.net` beside
`app.example.com`): a browser then treats the two as different sites, which also covers what it decides per
site (a cookie some other application of yours sets for all of `example.com`, the process a page runs in). A
**sibling sub-domain** (`content.example.com`) is acceptable when that is what the deployment can have: the
platform sets no cookie for a whole domain, and a test refuses one. Never the console's host, the API's, or
one of them on another port: a browser sends a host's cookies to each of its ports.

**What to provide**, for `https://content.example.com`:

1. a **DNS** record for the name, to the same ingress as the API's;
2. a **certificate** for it. `kind: ingress`: in the Secret `tranibor-content-tls` of the release's namespace,
   which cert-manager fills when the Ingress carries your issuer's annotation. `kind: httproute`: on the
   Gateway, with a listener whose hostname covers the name (a route cannot add a listener);
3. the **value**:

   ```yaml
   global:
     contentOrigin: https://content.example.com
   tranibor-api:
     contentRoute:                      # `ingress.kind: ingress` only
       annotations:
         cert-manager.io/cluster-issuer: letsencrypt
       tlsSecretName: tranibor-content-tls
   ```

   | Value | Default | What it does |
   | :-- | :-- | :-- |
   | `global.contentOrigin` | `""` | the origin: `https://`, a lower-case DNS name, an optional port, nothing after it. Empty: no page runs |
   | `tranibor-api.contentRoute.annotations` | `{}` | the annotations of the Ingress `tranibor-content`. The API Ingress's are **not** copied to it: give it your issuer's, and a rate limit if you want one |
   | `tranibor-api.contentRoute.tlsSecretName` | `tranibor-content-tls` | the Secret of its certificate. Empty: no `tls` block, the controller's default certificate or a TLS terminated in front of it |

The chart then renders one more object, `tranibor-content`, of the kind, class and gateway of the API's route
(`tranibor-api.ingress`): the host to the API's Service for `/s`, `/p` and `/libs`, and no other path. It
tells the API and the console the origin (`TRANIBOR_CONTENT_ORIGIN`): the API to know the host, the console
to allow it, alone, in its policy's `frame-src`. Where the API's route is made outside the chart
(`tranibor-api.ingress.enabled: false`), make this one too; the variables are set in both cases. The proxy in
front must hand over `Host` as it received it: the API tells the content host by that header alone, and does
not read `X-Forwarded-Host` for it.

**What answers there.** The API's process, but none of its routes: the shell that frames a page (`/s/…`), the
page (`/p/…`) and the scripts and fonts the platform serves to pages (`/libs/…`, an organisation's title font
under `/libs/theme/…`), by GET and HEAD. Everything else is a
404, `/api`, `/mcp`, `/docs`, `/healthz` and `/metrics` included. No cookie is read or set, and nothing
redirects. A page's address carries a token, and the API cuts it (`/s/{token}`) in all it writes: its log, its
metrics and the server's own access line, however the process is started and whatever host the request came
under. Your ingress writes a log of its own, where the address is whole: it opens the page for a few minutes,
in its reader's session.
Probes are not concerned: they use the pod's address.

**What is refused.** The render fails, naming the value at fault, on an origin that is not one and on a host
that is also the console's, the API's, a custom host, a run door, the outposts' door, the identity provider's
(`global.oidc.issuer` or the embedded one), or under a wildcard of one of them. The API refuses to start on the
same, from its own settings, and on plain `http` anywhere but `localhost` and `127.0.0.1`. A name is compared
whatever its case, port and final dot. The chart cannot turn other letters into their `xn--` form, so once a
content origin is declared it asks for that form in every host; the API converts them itself. Both also refuse a
console address no policy can name (`global.publicUrl`, `TRANIBOR_PUBLIC_URL`): an IPv6 address, an underscore, a
final dot. An organisation that claims the content host as
its own (ADR 0175) is not served on it.

**How to know.** `GET /api/v1/edition` says `"pages": {"available": true, "reason": null}`, or `false` and
`no_content_origin`; the API logs `content_origin.declared` or `content_origin.none` when it starts. From
outside, `curl -i https://content.example.com/healthz` answers 404 (the ingress's or the API's), and the same
path on the API's host answers 200.

**On a laptop** (`docker compose up`) there is nothing to do: the console is `http://localhost:3000` and the
content origin is `http://127.0.0.1:8000`, the API's own listener under its other name. So call the API as
`http://localhost:8000`: under `127.0.0.1:8000` it answers the three paths above and a 404 to the rest. Open
the console as `localhost` as well. At `http://127.0.0.1:3000` it still answers, but a sign-in there ends on
`localhost`, its changes are refused as another origin's (as before), and it can frame no page. A personal
installation ([personal](personal.md)) is reached as `127.0.0.1`, so it has no second name to give: it
declares none and runs no page.

## Ask's applications: the starter

When what a person asks Ask for is software rather than an artifact (several related tables, a write to another
system, readers outside the organisation, an uptime someone answers for:
[ADR 0309](adr/0309-an-artifact-is-made-at-four-levels-dressed-by-the-design-system-and-checked-before-it-is-delivered.md)
§8, S97-10), Ask proposes an application: a repository started from the organisation's **starter**, delivered by a
workflow that delivers code, and a link the person keeps. Tranibor hosts none of it. The starter is the one setting
of Ask's installation, `application_starter`, the HTTPS address of a template repository on your forge:

```bash
curl -X PATCH "$TRANIBOR/orgs/$ORG/assistants/ask" -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"config": {"application_starter": "https://github.com/example/app-starter"}}'
```

Without it Ask proposes no application: it says in words that one is warranted, and offers what it can write. The
proposal is also offered only where the organisation lets a person start work (`start_workflows: person`) and the
person may file work items (the developer role, or above) in a project with an active workflow that delivers code
(an agent of it `needs: [scm]`) and asks for no field at its start.

An example starter, public and Apache-2.0, is
[`graalsystems/tranibor-app-starter`](https://github.com/graalsystems/tranibor-app-starter): a page in the design
system, an API with sign-in through any OpenID Connect issuer, SQLite with migrations run at start, a Helm chart
with its probes and a CI. Use it as it is, or copy it into your organisation and adapt it; mark your copy as a
template repository (Settings, General, "Template repository"), which starting from it requires. What a starter
must hold, so that the workflow's agents can deliver from it:

- the design system's packages (`@graalsystems/react`, `@graalsystems/tailwind` and a theme), so that an
  application looks like the artifacts the platform renders;
- an `AGENTS.md` that names the commands to build, test, lint and type-check, which the delivery's agents run;
- a CI that runs those commands on a pull request;
- a description of its deployment for the platform that runs your applications (a chart, or that platform's own
  file), with its health checks;
- the sign-in of your organisation's identity provider, and database migrations run at start, when it has data;
- no secret: an application reads its secrets from the platform that runs it.

**What happens on confirmation.** Starting the repository is the platform's one write to a forge here, through a
repository starter. On GitHub, the platform generates the repository from the template
(`POST /repos/{owner}/{starter}/generate`): under the starter's owner, with the name the proposal gave, **private**,
and with the starter's default branch only. Confirming the same proposal again, or a repository of that name already
generated from the same starter, answers that repository rather than a second one; a repository of that name that
was not started from the starter is refused.

**Which credential creates it.** The platform's GitHub App, through the installation your organisation claimed on
the starter's owner: the same installation whose tokens the delivery's runs clone and push with. Its token is
narrowed to `administration: write`, `contents: read` and `metadata: read`, issued for that one start and revoked
right after; it is never logged, and a person's lent subscription is never used. For it to work:

- the App holds the repository permissions **Administration: write** (creating a repository) and **Contents:
  read** (reading the template). Administration is not among the permissions the App asks for by default: add it
  to the App (its settings, Permissions), then accept the new permission on the installation of the starter's
  owner;
- the installation sees the starter repository;
- the project's source control is the GitHub App (its `scm` connector is GitHub's, on github.com), so that its
  delivery reaches the new repository.

When one of these does not hold, the confirmation answers 502 with a sentence and a code, and nothing is
created: `starter_forge_not_connected` (the project's source control is not the App),
`starter_owner_unclaimed` (no installation claimed on the starter's owner), `starter_not_permitted` (the
installation lacks Administration or may not create there), `starter_unreadable` (the starter is not a template
the App reads), `repository_name_taken`. A starter on another forge, or a deployment without a GitHub App, starts
nothing: the work item and the person's link say that the repository is to be started from the starter by a
person. In both cases the repository is not added to the project's repositories: a project administrator adds it
(ADR 0124) before the delivery's agents work in it.

## Outposts (ADRs 0147-0149)

An outpost is a place an organisation's administrator enrols, which only dials out to the platform
([ADR 0147](adr/0147-an-outpost-only-dials-out.md)): the platform never connects to it and stores no
address of it. Outposts are off unless you turn them on. What is in place is the platform's side of
the record (the tables, the `outpost:manage` right of the organisation's administrator and the
management API, `/api/v1/orgs/{org}/outposts…`), the door an outpost dials (`/outposts/v1`,
[ADR 0148](adr/0148-the-outpost-door-is-a-third-door-with-its-own-contract.md)): an instance enrols
there, is approved by a person, and polls; and the connector type that routes a tool call to one
(`mcp-outpost`, [ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md);
[Integrations](integrations.md#a-tool-server-at-an-outpost-adr-0149)). The daemon is a separate package
with a chart of its own (below).

This section holds the settings and the values. When to want an outpost, and when an organisation's
own MCP gateway serves better; what an outpost gives and what it does not; and each gesture of its
life, from the enrolment to the rotation of the door's key, are in [Outposts](outposts.md). The
guide for whoever runs an outpost in their own network is [Running an outpost](outpost-operator.md).

| Setting | Default | What it does |
| :-- | :-- | :-- |
| `TRANIBOR_OUTPOSTS` | `off` | `on`: the door is mounted, outposts can be created and enrolment tokens issued. `off`: the door is not served at all (a daemon meets a plain 404), creating an outpost or a token is refused (409 `outposts_disabled`), and what exists can still be listed, revoked and deleted. It is the one switch that stops every outpost. Read when the API starts: changing it takes a restart |
| `TRANIBOR_OUTPOSTS_DOOR_URL` | empty | the public origin of the outposts' door: a scheme and a host, no path (`https://outposts.example.com`). It is returned with each enrolment token as `control_plane`, which is what the outpost's operator writes in the policy file; a request an outpost signs binds its URL under that origin (`packages/contracts/outpost-door.yaml`). Give the door a hostname of its own: it is the one name an outpost's firewall opens |
| `TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY` | empty | **a secret.** The Ed25519 private key (PEM, PKCS#8) the door signs every call it hands over with ([ADR 0148](adr/0148-the-outpost-door-is-a-third-door-with-its-own-contract.md) §13). Only its public half is ever shown. Without it no enrolment token is issued (409 `door_key_missing`): an outpost makes only calls signed by a key it pins, so an instance enrolled with nothing to pin could never be handed anything |
| `TRANIBOR_OUTPOSTS_DOOR_ANNOUNCED_KEYS` | `[]` | public keys shown beside the one that signs, for a rotation, as a JSON list; three at most, since a policy file pins four keys. Each is the unpadded base64url of the key's 32 raw bytes |
| `TRANIBOR_OUTPOSTS_DOOR_RATE_PER_MINUTE` | `1200` | the most requests one instance sends the door in a minute, counted in memory and per replica: beyond it the door answers 429 `rate_limited` with `retry_after`. `0` lifts the limit. It bounds an instance that authenticated; requests that carry no valid signature are bounded at the entrance, by source |
| `TRANIBOR_OUTPOSTS_CALLS_IN_FLIGHT_PER_OUTPOST` | `128` | the most calls one outpost has in flight (placed, and not yet answered, refused or out of time). One more is refused where it is admitted, before anything is written |
| `TRANIBOR_OUTPOSTS_CALLS_IN_FLIGHT_PER_ORGANISATION` | `512` | the same bound over all the outposts of one organisation |
| `TRANIBOR_OUTPOSTS_CALLS_PER_MINUTE_PER_OUTPOST` | `600` | the most calls one outpost is handed in a minute: the calls placed in the last sixty seconds, counted from their rows where the next one is admitted, so every replica reads the same number. One more is refused before anything is written, and the caller is told to come back (a tool error `outpost_not_admitted`, 429) |
| `TRANIBOR_OUTPOSTS_CALLS_PER_MINUTE_PER_ORGANISATION` | `2400` | the same bound over all the outposts of one organisation |
| `TRANIBOR_PERSONAL_RUNNERS` | unset | whether a person may enrol their own machines as their personal runner, through `/api/v1/me/runners` ([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md) §2; [Outposts](outposts.md#a-persons-own-runner)). Unset, it follows the posture: on in a personal installation (`TRANIBOR_ENV=personal`), off everywhere else; `on` or `off` overrides it. Off, every route of `/me/runners` answers 404, and so does a device sign-in of kind `runner` (`tranibor-outpost personal enrol`, [ADR 0248](adr/0248-a-responsible-person-s-step-runs-at-their-runner.md) §10), which a personal installation also answers 404, on either door: its runner enrols with an owner ticket on the loopback door. An enrolment token still needs `TRANIBOR_OUTPOSTS` on and the door's signing key |
| `TRANIBOR_LENT_SUBSCRIPTIONS` | `false` | whether a person may lend their own model subscription to the platform's executors, for their own runs, by pasting what `claude setup-token` printed in *My account, My AI accounts* ([ADR 0297](adr/0297-a-person-may-lend-their-own-subscription-to-the-platform-s-executors-for-their-own-runs.md); [Security](security.md#a-subscription-a-person-lends-to-the-platforms-executors-adr-0297)). Off by default in every posture, a personal installation included. Off, nothing can be lent (`/api/v1/me/lent-subscriptions` answers 404), the account page shows no *My AI accounts* card and no lent token is read; a person whose token was sealed while it was on still sees it there and withdraws it. On, the token is sealed in `org_secrets` under the person's own name, which needs `TRANIBOR_SECRETS_KEKS` (409 without it). **Read the vendor's terms for your deployment before you turn it on**: the vendor's legal page says a developer may not collect, store or intermediate subscription credentials, while its authentication and GitHub Actions pages tell a person to keep the same token in a CI system's secret store; ADR 0297 reads a deployment as that secret store, for the person's own runs only, and records that this is a reading. An operator who hosts the platform for other organisations takes it with their own counsel. The API reads the variable today; the workers read it and the chart renders it (`global.lentSubscriptions.enabled`) with the run's side (S89-92), which is what opens a lent token for a run: without it the variable is set by hand in the API's environment, and no run uses a lent token |
| `TRANIBOR_CHAT_SOCKET` | unset | whether this replica holds a Slack Socket Mode connection for each `slack` chat connector whose `mode` is `socket` ([ADR 0273](adr/0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md) §6): it opens `apps.connections.open` with the connector's sealed `app_token`, acknowledges each envelope before processing it and hands it to the chat door's intake, so no public address is needed. Unset, it follows the posture: on in a personal installation (`TRANIBOR_ENV=personal`), off everywhere else; `on` or `off` overrides it. Off, no loop starts. Several replicas each hold a connection and an event is still routed once (the intake deduplicates on the vendor's event id). `TRANIBOR_CHAT_SOCKET_SCAN_S` (default 30) is how often connectors are looked at |

**With the chart.** `global.outposts` renders these settings, the door's route and, if you ask for it,
the door's own Deployment. Nothing of it is rendered while `global.outposts.enabled` is false, which
is the default.

```yaml
global:
  outposts:
    enabled: true
    callsInFlight: { perOutpost: 128, perOrganisation: 512 }
    door:
      hostnames: [outposts.example.com]   # the door's own; the origin is https://<the first one>
      signingKey:
        existingSecret: outposts-door-key # empty: the chart draws one, once
        key: signing-key
      announcedKeys: []                   # for a rotation
      ratePerMinute: 1200
      dedicated: false                    # true: a Deployment that serves the door alone
```

| Value (under `global.outposts`) | Default | What it renders |
| :-- | :-- | :-- |
| `enabled` | `false` | `TRANIBOR_OUTPOSTS=on` for the API and for every worker (whoever places a call reads the switch), the door's settings for the API, the door's route, and the alert rule below |
| `callsInFlight.perOutpost`, `.perOrganisation` | `128`, `512` | the two quotas, for the API and the workers |
| `door.hostnames` | `[]` | the hostnames of the route `tranibor-outposts-door`, which serves `/outposts` and nothing else, in the entry form of `tranibor-api.ingress` (an HTTPRoute or an Ingress, the API's class and gateway). A hostname that is also the console's (`tranibor-web.ingress.hostnames`, `global.publicUrl`), the API's (`tranibor-api.ingress.hostnames`, `global.apiUrl`) or a run door's fails the render: the one name an outpost's firewall opens is a name of its own |
| `door.url` | empty | `TRANIBOR_OUTPOSTS_DOOR_URL`. Empty: `https://` and the first hostname. Enabled with neither a hostname nor a URL, or with a URL that has a path, the render fails and names the value, before the API would refuse to start |
| `door.signingKey.existingSecret`, `.key` | empty, `signing-key` | the Secret the API (and the door's Deployment) reads `TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY` from, by reference and not optional. Empty: the chart's own Secret, below |
| `door.announcedKeys` | `[]` | `TRANIBOR_OUTPOSTS_DOOR_ANNOUNCED_KEYS`. A key that is not one, a key listed twice or a fourth one fails the render |
| `door.ratePerMinute` | `1200` | `TRANIBOR_OUTPOSTS_DOOR_RATE_PER_MINUTE`; `0` lifts the limit |
| `door.requestTimeout` | `60s` | the HTTPRoute's `timeouts.request` (Gateway API v1.2 and later); empty leaves the field out |
| `door.ingressController` | `ingress-nginx` | the controller whose timeout annotations the door's Ingress carries: `ingress-nginx` writes `nginx.ingress.kubernetes.io/proxy-read-timeout: "60"` and `…/proxy-buffering: "off"`; `""` writes none, for another controller. Any other value fails the render |
| `door.annotations` | `{}` | the door Ingress's own annotations, verbatim, over the controller's (a key given here wins): another controller's timeouts, its rate limit or source restriction. Up to 0.30.0 the two ingress-nginx annotations were this map's default; an installation that added keys to it renders the same annotations |
| `personalRunners.enabled`, `.runDoorHostnames` | `false`, `[]` | a person's own runner on this deployment, [below](#personal-runners-on-a-hosted-deployment). Off, and in the staging and prod presets, nothing of it is rendered |
| `door.dedicated` and what follows it | `false` | the door's own Deployment, below |

`global.extraEnv` may not set one of these variables once `global.outposts.enabled` is true: the
render fails and names it. While it is false, an installation that passed them through
`global.extraEnv` (the way before this chart rendered them) renders as before.

#### Personal runners on a hosted deployment

A person of an organisation may enrol their own machine as their runner and receive their runs there
([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md), [ADR 0248](adr/0248-a-responsible-person-s-step-runs-at-their-runner.md) §10).
A hosted deployment leaves it off: `tranibor-api` answers `/me/runners` and the device flow with 404, and the
`staging` and `prod` presets do not turn it on. An operator turns it on with a run door:

```yaml
global:
  outposts:
    enabled: true
    door: { hostnames: [outposts.example.com] }
    personalRunners:
      enabled: true
      runDoorHostnames: [runs.example.com]
```

| Value (under `global.outposts.personalRunners`) | Default | What it renders |
| :-- | :-- | :-- |
| `enabled` | `false` | `TRANIBOR_PERSONAL_RUNNERS=true` for the API, the workers and the door; the run doors for the workers (`TRANIBOR_RUN_DOOR_HOSTS`); `TRANIBOR_RUNNER_API_URL` for the API and the workers (`https://` and the first run door: the address written in the offer of a run or a conversation turn placed on a runner); and, with `door.dedicated`, `TRANIBOR_RUN_TOKEN_PRIVATE_KEY` for the door's Deployment, which mints the token of each run a runner claims (ADR 0262 §4). Off, the door's Deployment holds no run-token key |
| `runDoorHostnames` | `[]` | bare lower-case DNS names routed to the run's API alone (`tranibor-run-door`, as `tranibor-api.runDoor.hostnames`, which they add to) and written in `TRANIBOR_RUN_DOOR_HOSTS` of the API and the workers. A name the console, the API or the outposts' door has fails the render |

Enabled, the render stops and names the value unless `global.outposts.enabled` is true and a run door hostname
is given. The address written in each offer is the first run door over TLS (`TRANIBOR_RUNNER_API_URL`), and
`offer_run` refuses any other (`no_run_door`), the cluster's own address first, which a laptop's network may
resolve to anyone. `global.internalApiUrl` stays what the platform's own pods call, the in-cluster Service by
default: it is never written in a runner's offer, and need not be a run door. (Up to 0.31.13 the chart asked for
`global.internalApiUrl` to be the run door, which sent every in-cluster run through it; a deployment that set it
so may set it back.) `global.extraEnv` may not set `TRANIBOR_PERSONAL_RUNNERS`, `TRANIBOR_RUN_DOOR_HOSTS` or
`TRANIBOR_RUNNER_API_URL`.

**Where a run goes.** With the switch on, the workers put the outpost executor beside the platform's
(ADR 0262 §6, S89-89): a run placed on its work owner's runner, on their own subscription, is offered to that
runner, minted no token and no gateway key, and never started on the platform; every other run starts on the
platform's executor as before. Placement decides, per run, from the project's policy
(`sandbox.personal_runner`: `placement` `preferred` or `required`, `credential` listing `subscription`): a
project that says nothing keeps `never`, and nothing changes for it. With the switch off, a run a policy places
on a runner is still refused at its start (`subscription_needs_personal_runner`).

The chart does not prove the run door on a real ingress (S65-02).

**A subscription lent to the platform's executors** ([ADR 0297](adr/0297-a-person-may-lend-their-own-subscription-to-the-platform-s-executors-for-their-own-runs.md)). A person with no machine that
stays on may lend their own subscription instead, for their own runs:

```yaml
global:
  lentSubscriptions:
    enabled: true
```

| Value (under `global.lentSubscriptions`) | Default | What it renders |
| :-- | :-- | :-- |
| `enabled` | `false` | `TRANIBOR_LENT_SUBSCRIPTIONS=true` for the API (the account's "My AI accounts" and `/me/lent-subscriptions`) and for every worker (placement, and the start of a run). Off, the variable is not rendered |

It needs the secrets key (`TRANIBOR_SECRETS_KEKS`) and nothing else: no door, no hostname, and it does not
need personal runners. The staging and prod presets leave it off, and `global.extraEnv` may not set
`TRANIBOR_LENT_SUBSCRIPTIONS` once the chart does. What follows, for whoever turns it on:

- **Read the vendor's terms for your deployment first.** The token is the person's, made by the vendor's own
  `claude setup-token` for a machine that is not theirs, and it serves that person's runs only; the vendor's
  legal page also says a developer may not collect or store subscription credentials. ADR 0297 records how the
  two are read here, and that an operator who hosts the platform for other organisations takes that reading
  with their own counsel.
- **The person chooses where it serves, and the organisation whether it serves projects**
  ([ADR 0303](adr/0303-a-person-chooses-where-the-subscription-they-lent-serves.md)). In *My AI
  accounts* the person picks their personal space only (the default of an account lent before that record), the projects
  they name, or all their runs; no project's policy has to list it. Their personal space needs nothing else. For
  projects, an organisation administrator turns it on in *Administration, Settings*
  (`PATCH /orgs/{org}`, `project_subscriptions`; off by default): `unmasked_projects` for the projects whose policy
  masks neither secrets (`sandbox.llm_security_analyzer`, on by default) nor personal data (`content.pii`), or
  `every_project`. A model their provider does not serve, and a review `review.cross_backend` wants from another
  backend, stay on the gateway.
- **These runs are not masked, and cost nothing here.** Their model calls go to the vendor directly: no masking of
  secrets or personal data and no budget in USD, only the turn, minute and tool-call caps. Their tokens are counted from
  what the vendor's CLI says ([ADR 0304](adr/0304-a-subscription-run-s-tokens-and-its-plan-s-windows-come-from-the-vendor-s-cli.md)). An organisation that must always mask says so in its
  policy ceiling (`guardrails.secret_masking: required`, or `content.secrets: mask`; `content.pii` for personal data), which neither the person nor the switch lifts. Tell the members,
  before turning it on, that the project's content is then sent under their own plan's terms.
- **When the account stops answering** (its limit, a token refused) the run stops and asks its person, or, where they
  chose it, the stage runs again on the organisation's gateway and the account rests: after a limit until the full
  window of the plan is reset (an hour when the vendor did not name it), until it is replaced after a refusal.
- **A person may keep a part of their plan** (`reserve_percent`, ADR 0304 §3): once a window of it is that full, their
  next runs go to the organisation's gateway until the window is reset, and the organisation pays for them.
- **A person may ask whether their account answers** ([ADR 0306](adr/0306-a-person-asks-whether-the-account-they-lent-answers.md)).
  **Check**, and the connection of a token, start one pod on the executor of the person's own space, for a few seconds:
  the vendor's CLI answers one short prompt there. It is no run and costs the organisation nothing but the pod. It takes
  the runner's image of the same release; a warm sandbox of an earlier one fails the check.
- **A person may have Ask answer them on their account** ([ADR 0307](adr/0307-ask-answers-a-person-on-the-ai-account-they-lent.md)), off until
  they tick it. Each answer takes one pod of the project's executor for its duration, ten minutes at most, so size the
  warm pool (`agent_sandbox`) for the people who will: without a warm one, an answer waits for a pod to start, and fails
  after 60 seconds without one. The pod must be let out to the vendor's hosts, as a run's. The platform masks these
  turns itself, as the project's policy says; they spend no budget.
- **The run's pod reaches the vendor itself.** The model calls do not cross the gateway: the provider's hosts
  (`api.anthropic.com` among them) are added to that run's allowed hosts, and the cluster's own egress
  (network policies, an egress proxy) must let the runners' namespace reach them.
- **Where the token is.** Sealed in `org_secrets` under the person's name, and, while one of their runs lives,
  in that run's Secret in the runners' namespace, beside its run token; whoever can read that namespace's
  Secrets can read it. It is in no payload, no row, no log and no pod specification
  ([Security](security.md)).
- **Turning it off** stops placement from reading any lent token; a run already placed on one is refused at
  its start (`lent_subscriptions_off`). The sealed values stay until each person withdraws theirs.

Not proved: a run on a real cluster with the vendor's real CLI and a real token.

**The workers read the switch too.** A governed action's effect that calls a connector at an outpost
is played by the orchestrator, which places the call itself: with the switch off there, such an effect
is refused `outpost_paused`. The chart gives the switch and the quotas of calls in flight to every
worker for that reason (and the workers already hold `TRANIBOR_SECRETS_KEKS`). The workers hold no
`LISTEN` connection: a call a worker placed is read at its next look, up to 10 seconds after the
outpost answered. The two caps per minute (`TRANIBOR_OUTPOSTS_CALLS_PER_MINUTE_PER_OUTPOST`, 600, and
`TRANIBOR_OUTPOSTS_CALLS_PER_MINUTE_PER_ORGANISATION`, 2400) are not values of the chart yet: set them
with `global.extraEnv`, for the API and the workers alike.

**The signing key's Secret.** Either you create it and name it:

**Writes through an outpost** are played by the workers, delivered at most once, and may leave their
action `in_doubt` ([Security](security.md#a-connector-at-an-outpost)). A worker that stops between an
outpost's claim and the record of its answer loses nothing for fifteen minutes: the retry reads the
answer where the door stored it. After that the answer is gone and the action ends in doubt rather
than being sent again. Watch the actions in doubt (`GET /api/v1/projects/{id}/actions?status=in_doubt`,
or the `tranibor.action.failed` events whose `status` is `in_doubt`): a count that rises says the link
between an outpost and the platform loses answers. Upgrade the API and the workers together before an
administrator opens a write: a worker of an earlier version places no write through an outpost, and
the action fails saying so. The upgrade adds two columns to `connector_operations`
(`20261112_1300_operation_delivery_statements.py`), null and false on every existing row.

```bash
openssl genpkey -algorithm ed25519 -out door.pem          # PEM, PKCS#8: TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY
kubectl -n <namespace> create secret generic outposts-door-key --from-file signing-key=door.pem
openssl pkey -in door.pem -pubout -outform DER | tail -c 32 | basenc --base64url | tr -d '='   # its public half
```

or you leave `door.signingKey.existingSecret` empty and the chart draws a key at the first
installation, in the Secret `<release>-outposts-door`. That Secret is read back at every upgrade
(Helm's `lookup`), is `immutable`, and carries `helm.sh/resource-policy: keep`: no upgrade changes
the key, and an uninstall does not delete it. Every outpost pins its public half, so back it up.
`lookup` needs the cluster. **Under Argo CD, or any `helm template | kubectl apply`, the chart
cannot read the Secret back and would draw a new key at every render**; the immutable Secret makes
that apply fail instead of changing the key under every outpost. There, create the Secret yourself.

**The keys an operator pins.** `GET /api/v1/orgs/{org}/outposts/{slug}` and the answer that issues an
enrolment token both carry `door_keys`: the public half of the key that signs, then the announced
keys. Whoever runs the outpost copies them into the `door_keys` of its policy file, which is the only
place an outpost reads them from: nothing the platform sends later adds a key to that list or changes
it. `door_keys` is empty while the deployment has no signing key.

**Rotating the signing key** is an overlap that the operators of outposts take part in, in this order:

1. generate the next key and put its public half in `TRANIBOR_OUTPOSTS_DOOR_ANNOUNCED_KEYS`. The
   management API now shows both keys; each operator adds the new one to the policy file;
2. once every outpost pins it, make it `TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY` and move the former public
   key to the announced list. By the door's contract, an outpost that did not pin the new key makes
   none of the calls signed with it and refuses each with `signature_refused`;
3. when the operators have dropped the former key from their files, remove it from the announced list.

With the chart, each step is a change of values, and the key itself never changes in place: a Secret
is one key for its whole life (the chart's own is immutable).

1. Create a **second** Secret with the next key (the three commands above, under another name, say
   `outposts-door-key-2`), and set `global.outposts.door.announcedKeys` to its public half. Upgrade:
   the API restarts and shows both keys.
2. When every outpost pins the next key, set `global.outposts.door.signingKey.existingSecret` to
   `outposts-door-key-2` and `announcedKeys` to the FORMER public half. Upgrade: the door signs with
   the next key. The former Secret is no longer read; the chart's own one stays in the namespace,
   since it is kept. Leave it there until step 3 is done: it is the way back.
3. When the operators have dropped the former key, empty `announcedKeys`, upgrade, and delete the
   former Secret.

An outpost whose operator uses the `tranibor-outpost` chart follows by adding the next key to
`policy.door_keys` at step 1 and removing the former one after step 3: each change restarts its pods.

The API refuses to start on a door URL that is not an origin, on a signing key that is not an Ed25519
private key in PEM, and on an announced key that is not a public key in that spelling, is listed
twice, is the public half of the signing key, or is a fourth one
(`apps/api/tests/test_outposts_settings.py`). With `TRANIBOR_OUTPOSTS` on it also refuses to start
without `TRANIBOR_OUTPOSTS_DOOR_URL` or without `TRANIBOR_OUTPOSTS_DOOR_SIGNING_KEY`, naming the one
that is missing: a door could not compare the URL a request signs without the first, and no outpost
would make a call it handed over without the second (`apps/api/tests/test_outpost_door.py`).

**The door.** `/outposts/v1` is served at the root of the API, beside `/mcp` and `/a2a` and outside
`/api/v1` and the OpenAPI document: four `POST` routes, `enrol`, `poll`, `calls/{id}/answer` and
`calls/{id}/refuse` (`packages/contracts/outpost-door.yaml`). What whoever runs the platform has to
arrange for it:

- **A hostname of its own**, the one `TRANIBOR_OUTPOSTS_DOOR_URL` names, routed to `/outposts` and to
  nothing else. It is the one name an outpost's firewall opens (port 443, outbound), and the one you can
  rate-limit or restrict by source apart from the console's. The door compares the URL each request
  signs with that origin, never with the `Host` header: behind a proxy that rewrites the host, nothing
  changes. The chart renders this route from `global.outposts.door.hostnames`
  (`tests/charts/test_outpost_door_routed.py`); the DNS record and the certificate of that hostname
  are yours to arrange, as the console's are.
- **Long requests.** A poll waits up to 25 seconds before it answers with nothing. Give the route an
  idle timeout above that (30 seconds or more), and do not buffer the answer. The chart's HTTPRoute
  carries `timeouts.request` (60 seconds); its Ingress carries the timeout annotations of
  `global.outposts.door.ingressController` (ingress-nginx's by default): under another controller,
  set it to `""` and write that controller's equivalents in `global.outposts.door.annotations`
  (examples in [On a managed cluster](#on-a-managed-cluster)). While a poll waits it
  holds no database connection: a hundred waiting instances cost a hundred open requests and no pool
  (`apps/api/tests/test_outpost_long_poll_holds_no_connection.py`).
- **What the process that serves the door needs**: the database, as every API process; the signing
  key; `TRANIBOR_SECRETS_KEKS` (or the key wrapper your edition supplies), with which a call's arguments
  wait at rest until an instance claims them, and without which no call can be placed; and, on
  PostgreSQL, the `LISTEN` connection every replica already holds, which now also carries the
  outposts' wake-ups (channel `choregos_outpost_calls`, ids only). Where that connection is down, a
  poll still finds a call at its next look, 5 to 10 seconds later.
- **One poll per instance.** The slot is on the instance's row and is given back when the poll answers
  or its client goes away. If a replica is killed, the slots of the polls it held lapse within 30
  seconds; until then those instances read 409 `poll_conflict` with `retry_after`, and each raises one
  alert (below). Stop replicas gracefully.

**The alert to wire.** A second poll under a key that already has one waiting is what a stolen key
looks like. The door refuses it and writes the audit event `outpost.poll_conflict` in the
organisation's audit log, once a minute at most for an instance, under the actor kind `outpost`.
`/metrics` counts those events per organisation as `tranibor_outpost_poll_conflicts_total{org}`: alert
on its increase, and answer by revoking the instance
(`POST /api/v1/orgs/{org}/outposts/{slug}/instances/{instance_id}/revoke`), which holds from its next
request. With `monitoring.alerts` and outposts on, the chart ships the rule
`ChoregosOutpostPollConflict` (critical, per organisation) in its one rule group, in both monitoring
flavours. A daemon that restarts while the door still holds its former poll raises it too: read the
audit event before you revoke.

**Rotating the signing key also rotates the nonces.** The key that authenticates the door's nonces is
derived from the signing key. After a rotation a daemon's next request is refused once
(401 `stale_nonce`) with a fresh nonce, and it signs again: nothing to do. While replicas with the
former and the new key run side by side, a daemon may be refused a few times in a row.

**The door's own Deployment** (`global.outposts.door.dedicated: true`,
[ADR 0148](adr/0148-the-outpost-door-is-a-third-door-with-its-own-contract.md) §8). Polls wait by the
hundred. Split out, they take no worker and no pooled connection from the console and the runs: the
chart renders a Deployment `tranibor-outposts-door` from the API image, started as
`python -m tranibor_api.outposts` (`apps/api/src/tranibor_api/outposts/alone.py`), a Service of the
same name, a disruption budget, and the route then leads there.

| Value (under `global.outposts.door`) | Default | What it does |
| :-- | :-- | :-- |
| `dedicated` | `false` | false: the API serves the door. true: the Deployment below does, and the route leads to it |
| `replicas` | `2` | its replicas; `podDisruptionBudget.minAvailable` (1) keeps one through a drain |
| `pool.size`, `pool.maxOverflow`, `pool.timeoutSeconds` | `5`, `5`, `10` | this Deployment's own connection pool (`TRANIBOR_DB_POOL_SIZE`, `TRANIBOR_DB_MAX_OVERFLOW`): each replica holds at most `size + maxOverflow` connections. Add `replicas × (size + maxOverflow)` to what you size PostgreSQL's `max_connections` for |
| `terminationGracePeriodSeconds` | `45` | how long a pod has to stop. The process lets the polls it holds end by themselves, 30 seconds at most, then cancels what is left; a value that is not above 30 fails the render |
| `extraEnv` | `[]` | variables for this Deployment only. It does not receive `global.extraEnv`, which carries connector secrets |
| `resources` | 100m / 256Mi, 1 / 512Mi | its requests and limits |

- **What that process serves**: the four verbs, `/healthz` and `/readyz` (the database answers), and
  no other route of the API (`apps/api/tests/test_outpost_door_alone.py`). It listens for the
  outposts' wake-ups on its own `LISTEN` connection, and for nothing else of the platform's events.
- **What it holds**: the database's URL, the door's signing key, and `TRANIBOR_SECRETS_KEKS`. A
  database credential in a pod that faces other parties' machines is new, and it is all it holds: not
  the session secret, the run-token key, the gateway's key, the object store's or the identity
  provider's. It mounts no service account token.
- **Personal runners need the run-token key at the door.** Where `TRANIBOR_PERSONAL_RUNNERS` is on, the
  door mints the run token of each run a person's machine claims ([ADR 0262](adr/0262-a-person-s-own-machine-runs-that-person-s-runs.md)
  §4) with `TRANIBOR_RUN_TOKEN_PRIVATE_KEY`, the key the API verifies it with. Served alone without it,
  the door does not start in staging, prod or the personal posture. The chart does not give the door's
  own Deployment that key yet: run a deployment with personal runners on with `dedicated: false`, or pass
  the key through `extraEnv`.
- **The sweep stays in the API.** What ran out of time at an outpost nobody polls any more is closed
  by a loop that lists every outpost under the platform's scope, which the door never takes. The API
  runs it in both layouts, and the door's own process never does: keep the API running. At a person's
  runner it also loses an offer whose lease lapsed and closes its run (409 `run_closed` from then on).
- **The API still mounts the door**, in both layouts: `TRANIBOR_OUTPOSTS` is one switch. With the door
  split out no route leads to the API's copy from outside the cluster.
- **Network policies** (`networkPolicies.enabled`): the door's pods get a policy of their own,
  `tranibor-outposts-door-net`. They take requests from the entrance's namespace
  (`tranibor-api.ingress.gatewayNamespace`) and reach DNS and the database, nothing else; they are
  left out of the platform's own egress policy. Nothing in this chart opens a way to an outpost,
  because there is none to open: an outpost dials out.
- **Not there**: the door's own process exposes no `/metrics`. The poll-conflict series is the API's
  (it counts audit events), but the door's request counts are not in `http_requests_total` once it is
  split out.

### The outpost's side: the chart `tranibor-outpost`

Whoever runs an outpost installs the daemon in THEIR cluster with a chart of its own, published
beside the platform's (`oci://ghcr.io/graalsystems/charts/tranibor-outpost`). It is not a subchart
of this one and shares no value with it: its page is `charts/tranibor-outpost/README.md`, and a
complete example is `charts/tranibor-outpost/values/example.yaml`. What you hand its operator is
what the management API returns with an enrolment token: the door's origin (`policy.control_plane`),
the door's keys (`policy.door_keys`), and the token itself. Hand them
[Running an outpost](outpost-operator.md) with it: that page is written for them, and says first
that an outpost does not give data residency.

| Value | Default | What it does |
| :-- | :-- | :-- |
| `image.digest`, `image.tag` | empty | the daemon's image, by digest when one is given; else by tag, the chart's own version |
| `replicas` | `1` | instances of the outpost: a StatefulSet, each replica with a claim of its own for its keys, its journal and its audit log (`persistence.size`, `.storageClass`) |
| `policy.control_plane`, `policy.door_keys` | required | the door's origin and the keys the outpost obeys; without either the render fails and says where they come from |
| `policy.endpoints.<alias>` | `{}` | the policy file's own fields (`url`, `tools`, `writes`, `timeout_s`, `max_payload_kb`), plus `auth.secretName` and `auth.secretKey`: the credential is a Secret the operator creates, mounted as a file whose path the chart writes as `auth.from_file`. A credential typed as a value fails the render |
| `policy.concurrency`, `policy.audit.file` | `4`, `/var/log/choregos-outpost/audit.jsonl` | the ceiling of calls at once, and the local audit log, on the instance's claim |
| `enrolment.existingSecret`, `.key` | `<name>-enrolment`, `token` | the Secret that holds the single-use token. An init container enrols the instance only when it has no identity yet |
| `proxy.url` or `proxy.existingSecret`; `ca.configMap` or `ca.secret` | empty | the outbound proxy towards the door, and an authority to trust besides the system's |
| `graceSeconds`, `terminationGracePeriodSeconds` | `20`, `30` | how long calls in progress have to finish, and the pod's own period, which must be above it |
| `networkPolicy.enabled`, `.controlPlane.cidrs` | `true`, `[]` | egress to DNS, the door and the servers the endpoints name; no ingress at all. Without the door's addresses its port is opened to public addresses only, since a NetworkPolicy cannot name a host |
| `servers` | `[]` | MCP servers the operator chooses to run beside the daemon, each admitted to by the daemon's pods only ([ADR 0149](adr/0149-a-tool-may-live-at-an-outpost.md) §9). The platform deploys none |

The daemon's pod is locked down as a plugin server's is (no service account token, not root, a
read-only root filesystem, no capability), and only its state and its audit log are writable
(`tests/charts/test_outpost_chart.py`). An instance that exits with code 3 (the door no longer
serves its protocol) or 4 (revoked) restarts in a loop on purpose: the chart's notes say so.

## The model door

A code session ([ADR 0344](adr/0344-a-code-session-opens-a-person-s-coding-cli-on-a-project-under-a-key-of-its-own-and-hands-a-work-item-back.md))
runs the person's coding CLI on their own machine, and that CLI calls the embedded gateway with a key of
its own. The model door is how it reaches it: hostnames of their own, routed to the gateway's inference
paths and to nothing else. Both switches are off by default.

```yaml
global:
  gateway:
    embedded: true            # the door routes to the embedded gateway, and refuses to render without it
  codeSessions:
    enabled: true             # the first switch: the API's routes and the workers' sweep
    modelDoor:
      hostnames: [models.example.com]   # the second: no hostname, no door
      # url: https://models.example.com   # empty: https://<the first hostname>
```

- **What it exposes.** `/v1/messages`, `/v1/messages/count_tokens`, `/v1/chat/completions` and `/v1/models`,
  each matched exactly, in a route named `tranibor-model-door` of the same kind, class and gateway as the
  API's (`tranibor-api.ingress`: `httproute` or `ingress`). A path beside those (`/v1/messages/batches`, a
  model by its id) is not routed either. The gateway's guard answers 403 to a token count when the key's
  requests are masked, since LiteLLM would send the text to the provider unmasked; the CLI then estimates.
- **What it refuses.** The gateway's administration: `/key`, `/team`, `/spend`, `/model`, `/ui` and every other
  path are not routed under these hostnames, so a key opened for a session can spend and cannot manage.
  A hostname that is also the console's, the API's, a run door's, the outposts' door's or a custom host's
  fails the render, naming both values: a door is a name of its own.
- **The two switches.** `global.codeSessions.enabled` sets `TRANIBOR_CODE_SESSIONS=true` for the API and the
  workers. `modelDoor.hostnames` (or `modelDoor.url`) sets `TRANIBOR_MODEL_DOOR_URL`, which the API names
  to the CLI. With the first on and no door, a session on the organisation's key is refused (409
  `model_door_not_configured`) and a session on the person's lent subscription still opens. Off, nothing is
  rendered and no process is told, whatever the hostnames say.
- **TLS.** The session's key travels in the `Authorization` header: serve the hostnames over TLS. On
  `httproute` the Gateway's listener carries it; on `ingress`, the API's `tranibor-api.ingress.tls` and the
  controller's own certificate for the new names. The chart does not issue the certificate.
- **The developers' machines.** They must reach the door's hostnames on 443, from wherever they work: a
  corporate proxy or firewall that allows the console and not the door breaks `tranibor code`.
  Nothing here opens an inbound path to a machine: it dials out.
- **A rate limit at the edge.** The chart sets none. A key is capped by its budget and its lifetime, not by
  its request rate: set a limit on the door's own route, apart from the console's. On `ingress`, in
  `global.codeSessions.modelDoor.annotations` (for ingress-nginx, `nginx.ingress.kubernetes.io/limit-rpm`, a
  read timeout above the longest generation); on `httproute`, in the Gateway's own policy for the route, and
  `modelDoor.requestTimeout` for the request's.
- **The gateway's network policy.** With `networkPolicies.enabled` the gateway's pods admit the namespace of
  the API's entrance (`tranibor-api.ingress.gatewayNamespace`) on port 4000 while the door is on
  (`tranibor-model-door-ingress`), and not otherwise.

What this does not prove: the door on a real ingress, with a real certificate and a real CLI (S104-10);
`tests/charts/test_model_door.py` renders the chart and reads the routes.

## Signed checkpoints of the audit log

([ADR 0363](adr/0363-the-audit-log-is-signed-on-a-schedule-and-outlives-the-organisation-it-belongs-to.md),
[ADR 0182](adr/0182-the-audit-log-is-a-hash-chain-the-database-keeps.md).) A rewrite of a whole audit chain, hashes
recomputed, is seen only against a checkpoint signed with a key the database does not hold, or kept outside it.
The chart signs on a schedule once you give it a key. It is off by default, and PostgreSQL only.

**Create the key**, on a machine of yours, and keep a copy where the cluster cannot reach:

```bash
openssl genpkey -algorithm ed25519 -out audit-checkpoint.pem
# The public key, as `--trust` takes it (base64url). Give it to whoever will verify.
openssl pkey -in audit-checkpoint.pem -pubout -outform DER | tail -c 32 | basenc --base64url | tr -d '='
kubectl -n tranibor create secret generic tranibor-audit-checkpoint --from-file=key.pem=audit-checkpoint.pem
```

```yaml
global:
  auditCheckpoint:
    enabled: true
    secretName: tranibor-audit-checkpoint
    schedule: "17 3 * * 0"   # weekly
    maxAgeSeconds: 691200    # the alert: 8 days
```

The CronJob `tranibor-audit-checkpoint` runs `tranibor-admin audit checkpoint`; it alone mounts the Secret. For each
chain it verifies every entry, signs the last one, stores the checkpoint, writes it into the chain as an
`audit.checkpoint` entry (so the SIEM export carries it away) and prints it as one JSON line. **Keep those lines
outside the database**: ship the pod's log, or copy it (`kubectl -n tranibor logs job/<name>`). A chain that does
not verify is not signed and the Job fails. To run it now: `kubectl -n tranibor create job --from=cronjob/tranibor-audit-checkpoint checkpoint-now`.

**Watch it**: `tranibor_audit_checkpoint_timestamp_seconds` is when the least recently signed chain was last signed;
`TraniborAuditCheckpointOld` fires past `maxAgeSeconds`. `tranibor-admin audit verify` says, per chain, the last
signed checkpoint and its age (`last_signed_at` with `--json`).

**Rotate the key**: replace the Secret's content, and add the former public key to
`global.auditCheckpoint.trustedKeys` (without it every chain with a former checkpoint is refused, not signed). Keep
every former public key as long as its checkpoints matter.

**Verification by a third party.** They need the public key(s), the anchor lines, and either access to
`tranibor-admin audit verify --anchor anchors.jsonl --trust <public key>`, or the exported entries and no Tranibor at
all. Each anchor line is Ed25519-signed over the compact JSON of `at`, `chain`, `hash`, `seq` and `v` with sorted keys:

```python
import base64, json, sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

def b64(value):
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))

public = Ed25519PublicKey.from_public_bytes(b64(sys.argv[1]))  # the key YOU were given
for line in open(sys.argv[2]):
    anchor = json.loads(line)
    signed = {k: anchor[k] for k in ("at", "chain", "hash", "seq", "v")}
    public.verify(b64(anchor["signature"]), json.dumps(signed, sort_keys=True, separators=(",", ":")).encode())
    print("signed:", anchor["chain"], anchor["seq"], anchor["hash"])  # `org` is a label, not signed
```

Then the entry at that `seq` of the chain (from the SIEM, or from an export) must have that `hash`, and every entry
must satisfy `hash = sha256(prev_hash + canonical)` and link to the one before it.

**What it does not protect against**: see the ADR. In short: whoever reads the Secret can sign; `verify` without
`--trust` accepts any key; entries after the last checkpoint are not yet covered.

## Deleting an organisation keeps its audit log

([ADR 0363](adr/0363-the-audit-log-is-signed-on-a-schedule-and-outlives-the-organisation-it-belongs-to.md).) An
organisation's audit log is deleted with it. An installation whose extension deletes organisations first writes the
whole chain to the object store, under `audit-farewell/<organisation id>/<time>/audit-00001.ndjson` (20 000 entries
per part), in the [SIEM export's format](#siem-export-of-the-audit-log), and records `org.delete` in the platform's
chain with `audit_sha256`, `audit_entries`, `audit_last_seq`, `audit_last_hash` and `audit_parts`. The deletion is
refused (409 `audit_export_required`, nothing deleted) when the store cannot keep the file; deleting without it is
an explicit choice of whoever asks, and `org.delete` then says `audit_exported: false`.

The file holds what the log held, actors and payloads included: give the prefix the retention and the access your
policy asks for. Nothing in the platform deletes it. Check it with no Tranibor at all: the SHA-256 of the parts
concatenated is `audit_sha256`, and the chain verifies line by line:

```python
import hashlib, json, sys

digest, previous = hashlib.sha256(), None
for path in sorted(sys.argv[1:]):
    data = open(path, "rb").read()
    digest.update(data)
    for line in data.decode().split("\n"):
        if not line:
            continue
        entry = json.loads(line)
        assert previous is None or entry["prev_hash"] == previous, f"entry {entry['seq']} does not link"
        computed = hashlib.sha256((entry["prev_hash"] + entry["canonical"]).encode()).hexdigest()
        assert computed == entry["hash"], f"entry {entry['seq']} was altered"
        previous = entry["hash"]
print(digest.hexdigest(), previous)
```

`canonical` repeats the entry's columns: compare them with it if you read the columns. A log that retention pruned
starts after the pruned entries. PostgreSQL only: SQLite keeps no chain, and its file has no hashes.

## SIEM export of the audit log

([ADR 0207](adr/0207-the-audit-chains-are-shipped-to-a-siem-from-a-durable-cursor.md), S80-05b.) The audit
log's hash chains ([ADR 0182](adr/0182-the-audit-log-is-a-hash-chain-the-database-keeps.md)) can be shipped
to a SIEM. It is off, and PostgreSQL only (SQLite keeps no chain). One sink per deployment; each API replica
runs the loop, a lock on the chain's cursor lets one of them ship a chain at a time.

```yaml
global:
  auditExport:
    enabled: true
    sink: https                  # https | syslog
    format: splunk-hec           # https: webhook | splunk-hec | elastic-bulk; syslog: rfc5424 | cef
    url: https://splunk.example:8088/services/collector/event
    index: tranibor_audit        # Splunk's index (not `audit`: Splunk's own `_audit` collides), or the Elastic index
    token:
      secretRef: siem-token      # a Secret you create; the token is read by reference, never written here
      key: audit-export-token
      scheme: Splunk             # Authorization: Splunk <token>; Elastic wants ApiKey, a webhook Bearer
    egress:
      cidrs: [10.20.0.0/24]      # with networkPolicies.enabled: the API may reach the sink, and only it
```

A syslog sink: `sink: syslog`, `syslog: {host: siem.example, port: 6514}`, `format: cef` for CEF. A CA that
is not in the system's roots is a path in the API pod (`caFile`, mounted with
[`tranibor-api.extraVolumes`](#extra-volumes-for-the-api)). `organisations: [a, b]` limits the export to
those slugs (default: every organisation) and `platform: false` leaves the platform's chain out (sign-ins,
tokens).

What a receiver gets: one event per entry, in the order of `seq` within its chain, **at least once**.
Every event carries `org`, `org_id`, `seq`, `prev_hash`, `hash`, the entry's fields and `canonical`; keep the
last `hash` of each chain and check `sha256(prev_hash + canonical) == hash` and `prev_hash == the last hash`.
A repeat has the same `seq` and `hash`. Elastic and OpenSearch documents are named `<org id>:<seq>`, so a
repeat overwrites its first copy. Splunk HEC and a webhook can show a repeat: deduplicate on `(org_id, seq)`.

Operating it. The cursors are the rows of `audit_export_cursors`, one per sink name and chain. Changing
`name` ships everything again from entry 1; deleting a cursor does the same for its chain. A receiver that is
down stretches the wait between passes (doubling, to five minutes) and nothing is lost: the cursor stays.
`/metrics` carries `tranibor_audit_export_lag_entries{sink}` (entries written and not yet accepted, the same
on every replica), `tranibor_audit_export_progress_timestamp_seconds{sink}` (when a cursor last moved),
`tranibor_audit_export_events_total` and `tranibor_audit_export_failures_total` (per process). Logs:
`audit.export.shipped`, `audit.export.failed`, `audit.export.pass_failed` and
`audit.export.chain_discontinuity` (the entry after a cursor does not follow the one the cursor stands on).
With `monitoring.alerts` on, the alert `ChoregosAuditExportStalled` fires when entries wait and no cursor has
moved for half an hour.
A setting the API cannot build a sink from (a plain `http://` URL, an unknown format) stops it at start.

An installed extension may keep further destinations of its own, each with its own cursors
([ADR 0360](adr/0360-an-extension-may-ship-the-audit-log-to-several-destinations-and-the-retention-waits-for-each.md)).
They appear in the same metrics, one `sink` per destination, and the audit's retention waits for each of them.
They leave from the API: with `networkPolicies.enabled`, list their addresses in `auditExport.egress.cidrs` and set
`auditExport.egress.always: true` if the sink above stays off.

Not part of this: checkpoints signed on a schedule, a migration role distinct
from the API's own, and the chain in `GET /audit`. Run against real receivers on 2026-11-25: OpenSearch 2.19.8
(security plugin on, demo TLS) through the `elastic-bulk` format, syslog-ng 4.13.0 over TLS, and Splunk
Enterprise 9.4.2 through HEC over TLS. The webhook and Elastic Cloud have not been run at all.

A tested recipe, OpenSearch with its security plugin on (a self-signed CA is the usual case, hence `caFile`).
`token` is the base64 of `user:password` and `scheme` is `Basic` (with an API key, `scheme: ApiKey`). The run applied
the same settings as `TRANIBOR_AUDIT_EXPORT_*` environment variables; the chart renders them, and rendering was not
part of the run. The URL may end in `/_bulk` or not:

```yaml
global:
  auditExport:
    enabled: true
    sink: https
    format: elastic-bulk
    url: https://opensearch.example:9200/_bulk
    index: tranibor-audit
    caFile: /etc/siem/root-ca.pem       # mounted with tranibor-api.extraVolumes
    token: { secretRef: siem-token, key: audit-export-token, scheme: Basic }
```

The index then holds one document per entry, named `platform:<seq>` or `<org id>:<seq>`, with `seq`, `prev_hash`,
`hash` and `canonical`. To check a chain from OpenSearch alone: read the documents of one `org_id`, sort by `seq`,
and check that `seq` is contiguous, that the first `prev_hash` is 64 zeros, that
`sha256(prev_hash + canonical) == hash` and that each `prev_hash` is the previous `hash`. For syslog, a collector
must read RFC 5425 octet-counted frames (syslog-ng's `syslog()` source does; its `network()` source with
`flags(syslog-protocol)` did not split them) and trust the CA you give in `caFile`.


A tested recipe, Splunk Enterprise 9.4.2 (the `splunk/splunk` image, trial licence) through HEC with TLS on. In
Splunk, create an index (`tranibor_audit`; `audit` cannot be created, it collides with `_audit`), enable HEC with
`enableSSL = 1` and a `serverCert` whose subject alternative name is the host the API dials, and create a token
whose allowed `indexes` include it. The event's `sourcetype` is `choregos:audit`, its `source` is `choregos`
(`source` of the settings) and its `_raw` is the event's JSON. A token with no right to the index is refused
by HEC (`Incorrect index`, code 7, HTTP 400), which the exporter reports as a failed batch and retries. The
run applied the same settings as `TRANIBOR_AUDIT_EXPORT_*` environment variables; the chart renders them, and
rendering was not part of the run:

```yaml
global:
  auditExport:
    enabled: true
    sink: https
    format: splunk-hec
    url: https://splunk.example:8088/services/collector/event
    index: tranibor_audit
    caFile: /etc/siem/root-ca.pem       # the CA of HEC's certificate, mounted with tranibor-api.extraVolumes
    token: { secretRef: siem-token, key: audit-export-token, scheme: Splunk }
```

To check the chains from Splunk alone, search the index over all time
(`search index=tranibor_audit sourcetype="choregos:audit" | table _raw`, through
`/services/search/jobs/export` with `output_mode=json`), parse each `_raw`, group by `org_id`, drop repeats on
`(org_id, seq)` (Splunk keeps both copies of a repeat), sort by `seq` and run the OpenSearch check above.
HEC is not given an acknowledgement (`useACK` is off): a `200` means Splunk queued the batch, not that it
indexed it, so a Splunk that is killed (or runs out of disk) with batches still queued can lose them after the
cursor moved. The chain shows it as a missing `seq`; to ship a chain again, delete its cursor and deduplicate.


## Retention of the audit log

([ADR 0221](adr/0221-the-audit-log-forgets-a-verified-prefix-behind-a-checkpoint-written-first.md), S80-05c.) The
audit log keeps every entry **unless you set a rule**: off by default, so an upgrade deletes nothing. PostgreSQL
only. The chart has no value for it yet; set the API's environment with `global.extraEnv`:

| Setting | Default | Meaning |
|:--|:--|:--|
| `TRANIBOR_AUDIT_RETENTION_DAYS` | `0` | Remove entries older than this many days from the front of each chain. `0` keeps for ever; otherwise at least `30` (the API refuses to start below). |
| `TRANIBOR_AUDIT_RETENTION_ORGS` | `{}` | A longer rule per organisation, JSON object slug to days (`{"acme": 2555}`). Never shorter than the deployment's; refused while the deployment's rule is off. |
| `TRANIBOR_AUDIT_RETENTION_INTERVAL_S` | `3600` | Seconds between two passes, in every API replica. |
| `TRANIBOR_AUDIT_RETENTION_BATCH` | `5000` | Most entries one transaction removes (it holds the chain's head, which writers wait for); each batch has its own checkpoint. |

What is removed: the longest prefix of a chain that is older than the rule, **passes the hash-chain walk**, and,
when `TRANIBOR_AUDIT_EXPORT` is on and covers the chain, **has been accepted by the SIEM sink** (its cursor is
the ceiling; no cursor, nothing removed). A sink that is down therefore holds retention back and the log grows:
watch `ChoregosAuditExportStalled` and `tranibor_audit_retention_held_back_total`. Entries that do not verify are
never removed, and `tranibor-admin audit verify` shows the break. Before each delete a `prune` checkpoint
(the last removed entry's `seq` and `hash`, the count, the rule) is written and an `audit.retention.prune` entry
records it in the chain; `tranibor-admin audit verify` walks what remains from the checkpoint and says how far
retention went. Removed entries are no longer evidence in the database: keep the SIEM's copy as long as your
policy requires. Do not rename the export (`TRANIBOR_AUDIT_EXPORT_NAME`) or delete cursors on a pruned log: the
export would ship it again from entry 1 and log `audit.export.chain_discontinuity`.

`tranibor-admin audit prune --dry-run` says what the next pass would remove; without `--dry-run` it applies the
rule once. `/metrics`: `tranibor_audit_retention_pruned_entries_total`, `tranibor_audit_retention_held_back_total`,
`tranibor_audit_retention_failures_total` (per process). Logs: `audit.retention.pruned`, `.held_back`,
`.chain_broken`, `.failed`.

## Data retention

([ADR 0358](adr/0358-what-a-run-did-is-in-the-audit-log-and-its-detail-has-a-retention-rule.md).) What grows with
use stays **unless you set a rule**: off by default, so an upgrade removes nothing. Each ended run is summarised
in the audit log (`run.finish`: agent, status, model, figures, writes by operation; no content, and nobody named
for a personal space). Rules are chart values, in days, `0` keeping for ever:

| Value (`global.dataRetention.`) | Variable (`TRANIBOR_`) | What | Floor |
|:--|:--|:--|:--|
| `runDetailDays` | `DATA_RETENTION_RUN_DETAIL_DAYS` | A run's journal and transcript; only for runs whose `run.finish` is written; gate verdicts stay | 30 |
| `eventsDays` | `DATA_RETENTION_EVENTS_DAYS` | Platform events | 30 |
| `webhookDays` | `DATA_RETENTION_WEBHOOK_DAYS` | Webhook deliveries | 7 |
| `receivedEventsDays` | `DATA_RETENTION_RECEIVED_DAYS` | Events received from outside | 30 |
| `networkDecisionsDays` | `DATA_RETENTION_NETWORK_DAYS` | Network decisions of runs | 30 |
| `assistantReadsDays` | `DATA_RETENTION_ASSISTANT_READS_DAYS` | Assistants' tool reads | 90 |
| `intervalSeconds`, `batch` | `DATA_RETENTION_INTERVAL_S`, `DATA_RETENTION_BATCH` | Between two passes (3600), rows per statement (1000) | |
| `compaction.enabled`, `compaction.afterHours` | `DATA_COMPACTION`, `DATA_COMPACTION_AFTER_HOURS` | Compact an ended run's journal (off; 24 h): text fragments merged, final state of each tool call kept, the transcript reads the same | |

Before setting a rule, count what it would remove, with the variable set for the command:
`tranibor-admin data prune --dry-run`. Removed rows are gone: a removed run detail leaves no transcript, and the
context breakdown, access report and recaps computed from it are empty. The audit log has its own rule
([above](#retention-of-the-audit-log)) and the cost ledger none. PostgreSQL gives a removed row's space back to
the table, not to the disk, until `VACUUM FULL`.

The console's **Administration → Data retention** page (platform administrators) shows each kind's size,
estimated rows, oldest entry, rule and last pass. Metrics: `tranibor_data_retention_deleted_rows_total{kind}`,
`tranibor_data_retention_failures_total{kind}`, `tranibor_data_retention_last_pass_timestamp_seconds`,
`tranibor_run_summaries_total` and `tranibor_run_summary_failures_total`.

## Web Push: the browsers of the people

A person can have a browser told what waits for them (ADR 0194). It is off until the installation has a VAPID
key. Make a P-256 key, put it in a Secret of your own, and name the Secret:

```sh
openssl ecparam -name prime256v1 -genkey -noout -out vapid.pem
kubectl -n <namespace> create secret generic tranibor-web-push --from-file=vapid-private-key=vapid.pem
rm vapid.pem
```

```yaml
tranibor-api:
  webPush:
    existingSecret: tranibor-web-push
    # privateKeyKey: vapid-private-key   # the Secret's entry
    subject: mailto:platform@example.com  # the push services' contact; empty: the public URL
```

The API sends to the push services of the browsers (HTTPS, port 443): its network must reach them. Keep the key:
a new one orphans every device already enrolled. A deployment that set
`TRANIBOR_WEB_PUSH_VAPID_PRIVATE_KEY` through `global.extraEnv` keeps working, and must remove it before naming
a Secret here (two values for one name are refused).

## Usage by month

([ADR 0383](adr/0383-an-organisation-s-usage-is-recorded-by-month-and-a-finished-month-is-closed.md), stream S110.)
Each organisation has figures per UTC month: people active, the peak of agents running at the same instant,
agent-hours, work ended and model spend. [The usage page](usage.md#usage-by-month) says what each one counts and
who reads it. A loop in every API replica closes a month two days after its end. Nothing has to be turned on;
the recording begins when this version starts, and the months before it read as `unknown`. The chart has no
value for the two settings; set the API's environment with `global.extraEnv`:

| Setting | Default | Meaning |
|:--|:--|:--|
| `TRANIBOR_USAGE_ACTIVITY_RETENTION_MONTHS` | `25` | How many finished months the rows that say who was active are kept, at least `1`. A month not yet closed keeps its rows. The closed figures name nobody and are kept whatever this says. |
| `TRANIBOR_USAGE_INTERVAL_S` | `3600` | Seconds between two passes of the loop, in every API replica. |

`/metrics` gives the open month, read from the database at most every ten minutes, with the organisation's slug as
`org` and never a person: `tranibor_usage_active_people{org}`, `tranibor_usage_active_people_by_door{org,door}`,
`tranibor_usage_peak_agents{org}`, `tranibor_usage_agent_hours{org}`. They start again from zero with each month.
Logs: `usage.pass`, `usage.month_not_closed` (the month stays open and the next pass tries again),
`usage.pass_failed`.

## Extra volumes for the API

`tranibor-api.extraVolumes` and `tranibor-api.extraVolumeMounts` are appended verbatim to the
API pod and container, so a deployment can hand files to a plugin without forking the chart:

```yaml
tranibor-api:
  extraVolumes: [{ name: theme, configMap: { name: my-theme } }]
  extraVolumeMounts: [{ name: theme, mountPath: /etc/tranibor/theme, readOnly: true }]
```

A volume named like one the chart owns (`tmp`, `catalogue`, `workflow-templates`, `playbooks`, `mcp-catalogue`)
fails at render.

### The skills catalogue: egress for git delivery

A `bundled` skill of the skills catalogue is in the image and needs no network. A `git` entry (a
copyleft licence, a high-risk skill) is fetched at its pinned commit from **`codeload.github.com`**, as
the existing *Import from a repository* is: the API pod's egress must allow that host (an egress rule
in your network policy). `tranibor-api.egressHosts` is only the hint the console shows (`egress:
undeclared` on a `git` entry when the list is set and lacks `codeload.github.com`); it restricts
nothing. Without the egress rule, installing a bundled skill still works and a git one answers `502`.

### The MCP server catalogue: egress and your own entries

The image ships a catalogue of well-known MCP servers ([ADR 0065](adr/0065-catalogues-of-mcp-servers-and-skills.md));
an administrator installs an entry from *Connectors → MCP servers* (it then appears under *Connectors → Installed*). Two chart values
belong to the deployment:

- `tranibor-api.egressHosts` (a list, `*.` wildcards allowed) declares the hosts the API pod may
  reach. It becomes `TRANIBOR_API_EGRESS_HOSTS` and **restricts nothing**: your network policy
  does. The catalogue uses it to tell an administrator, before a silent timeout, that a server's host
  (`mcp.notion.com`) is `undeclared`. Keep it equal to the egress allowlist of the namespace, and add
  a host there (an egress rule, then here) before enabling a server that needs it. Empty: the
  catalogue says `unknown` and warns about nothing.
- `tranibor-api.mcpCatalogueExtra` is the name of a ConfigMap holding a `catalogue.yaml`
  (`entries: [...]`, the fields of the shipped catalogue) that lists **your own** MCP servers, merged
  after the shipped ones and shown as `site` entries. An id already in the shipped catalogue is
  refused, not shadowed, and a malformed file makes the catalogue answer `422` naming the entry. An
  entry for a server each organisation runs at its own address leaves `remote` null and declares what
  its install asks (finding #953); the settings fill the template's placeholders, once each, a `url` one
  first:

  ```yaml
  entries:
    - id: our-crawler
      title: Our crawler
      description: The crawler each team runs for itself.
      publisher: Platform team
      official: false
      reference: false
      transport: remote
      remote: null
      remote_template:
        url: "{base_url}/mcp"
        protocol: streamable-http
        refused_domains: [crawler-cloud.example]   # never the vendor's cloud
      required_settings:
        - { name: base_url, title: Your instance, kind: url }
      auth: none
      categories: [search]
  ```
- `tranibor-api.mcpCatalogue.feed` keeps the shipped list newer than the image
  ([ADR 0263](adr/0263-the-mcp-catalogue-may-follow-a-signed-feed-between-releases.md)). **Off by
  default**: the API then never downloads it. With `enabled: true`, each API replica downloads the
  project's signed bundle (`url`, by default the `catalogue-feed` pre-release of the repository, and
  `url` + `.sig`) shortly after start and about every 24 hours
  (`TRANIBOR_MCP_CATALOGUE_FEED_REFRESH_HOURS`), and serves it only when its Ed25519 signature
  verifies under the key pinned in the code, it holds only a catalogue and icons, it honours this
  release's schema and it is newer than the image's list. Anything else (unreachable, refused, older)
  keeps the image's list and is said under *Library → MCP servers* and in the API's logs
  (`mcp_catalogue.feed.*`). The last verified bundle is kept in `TRANIBOR_MCP_CATALOGUE_FEED_CACHE`
  (`/tmp/tranibor-mcp-catalogue`, per replica) and read back at start. When `egressHosts` is set, the
  feed's host (and GitHub's asset hosts `objects.githubusercontent.com`,
  `release-assets.githubusercontent.com` for a github.com URL) are added to it; open them in your
  network policy too. An air-gapped deployment keeps it off, or points `url` at an internal mirror,
  re-signed with its own key given as `publicKey` (base64 of the 32-byte Ed25519 public key).
- **Connector discovery on a schedule** (ADR 0254 §4): each API replica looks every minute for the MCP
  connectors whose last discovery is older than `TRANIBOR_CONNECTOR_DISCOVERY_INTERVAL_S` (21600, six hours, by
  default; at least 900, else the API refuses to start; `0` turns the schedule off) and discovers them again,
  one at a time under a PostgreSQL advisory lock, so that a changed tool closes within that interval. An
  organisation may lengthen its own interval, never shorten it.

A server that authenticates per user with OAuth is listed but cannot be installed yet, and a server
that runs as a local process (stdio) is listed with what to run: neither is something an install
button can do.

## Site notes on the setup procedures

The console shows a setup procedure beside every "add" form (a connector, a knowledge source, an
external agent): what to create at the vendor, then where to paste what, with this platform's webhook
and callback addresses. They ship with the platform ([`procedures/`](procedures/README.md),
[ADR 0067](adr/0067-a-procedure-per-connector-and-agent-type.md)). A deployment adds what is true only
here: who registers an Entra app on this platform, where an egress change is requested, how secrets
are handled.

Put one Markdown file per procedure in a ConfigMap and name it in the API's values:

```yaml
tranibor-api:
  proceduresExtra: tranibor-procedures   # a ConfigMap; mounted read-only at /etc/tranibor/procedures
```

- `<id>.site.md` appends an **On this platform** section to the procedure `<id>`
  (`connector.documents.sharepoint.site.md`). Plain Markdown, no front matter; a leading
  `## On this platform` heading is dropped. Placeholders such as `{{api_url}}` work. A link must be
  `https` and appear in the procedure's `vendor_docs`, otherwise the file is refused.
- `<new-id>.md` adds a whole procedure for a type the platform does not know (a plugin's), with the
  front matter of the shipped ones. It cannot replace a shipped id.

A refused file is logged (`procedures.file.refused`) and skipped: the API still starts and the other
files still apply. A plugin can supply the same directory through a `tranibor.procedures` entry point
whose value is a path. Outside the chart, the setting is `TRANIBOR_PROCEDURES_EXTRA`.

## Where the console's help links point

The console's **Help** entry, in the top bar, and the "Learn more" links of its pages open the user
documentation, `https://graal.systems/en/docs/agentic-platform` by default. An installation that cannot reach it
(air-gapped) or serves its own copy sets `TRANIBOR_DOCS_URL` on the API, with the chart's `extraEnv`:

```yaml
global:
  extraEnv:
    - name: TRANIBOR_DOCS_URL
      value: https://docs.intranet.example/tranibor
```

The API serves it as `docs_url` in `GET /edition`, without its trailing slash; the console appends the
page's path to it (`/integrate/a2a`, `/cli/install`…). A value that is not an `http(s)` address is
ignored and the public site is used.

## The documentation of the deployment's other products

Ask and the MCP door answer from the documentation of the version of Tranibor that runs
([ADR 0150](adr/0150-the-instance-serves-its-own-documentation-over-mcp.md)). A product installed beside it that
publishes its own is read the same way:

```yaml
tranibor-api:
  productDocs:
    warehouse: https://warehouse.example.com/documentation.json   # an id, and the address of the file
```

**Every organisation of the deployment reads it**: name only a documentation everyone may read. Each API replica reads
the address at start and every fifteen minutes (`TRANIBOR_PRODUCT_DOCS_REFRESH_S`, 60 at least) and keeps the pages in
memory; nothing is written to the database. A product that is updated is followed within that time. When it does not
answer, or answers something else, what was read stays and the API logs `product_docs.unreachable` or
`product_docs.refused` with the reason; a redirect is not followed. Open the host in the API's network policy; when
`egressHosts` is set, it is added to it. Outside the chart, the setting is `TRANIBOR_PRODUCT_DOCS`, a JSON object.

The file is JSON, at most 10 MB:

```json
{
  "format": "product-documentation/1",
  "title": "Acme Warehouse",
  "url": "https://docs.example.com/warehouse",
  "revision": "a digest or a version: it changes with the pages",
  "pages": [{ "path": "guides/first-job.md", "markdown": "# A first job\n..." }],
  "names": { "language": "French", "names": { "New connection": ["..."] } }
}
```

`url` is where the same pages are public (`<url>/guides/first-job`), for the links of an answer. The pages are searched by
words, in English. `names` is optional: what the product's console shows, in another language, where the pages put an
English name in bold.

## Plugins

A plugin packages agents, skills, templates, evals, procedures and MCP servers in one signed format
([ADR 0093](adr/0093-an-agent-ships-as-a-plugin.md), [writing one](plugins.md)). The deployment says
where plugins come from, which ones every organisation gets, and which ones are baked into the image:

```yaml
global:
  plugins:
    sources:                      # the chart's default: the platform's own agents
      - name: tranibor
        index: oci://ghcr.io/graalsystems/tranibor-agents/index:latest   # or https://…/index.yaml
        trust:                    # a keyless cosign signer (regular expressions, matched whole)…
          identity: https://github\.com/graalsystems/tranibor-agents/\.github/workflows/publish\.yml@refs/heads/main
          issuer: https://token\.actions\.githubusercontent\.com
          # key: /etc/tranibor/plugins-keys/acme.pub   # …or a public key, mounted with api.extraVolumes
        egress: []                # hosts its fetches may reach beyond the index's own
    defaultPlugins:               # the chart's default: the built-in agents (ADR 0093 §6)
      - { source: tranibor, name: software-delivery, version: "^1.0", preapproved: true }
      - { source: tranibor, name: netops, version: "^1.0", preapproved: true }
      - { source: tranibor, name: authoring, version: "^1.0", preapproved: true }
      - { source: tranibor, name: mcp-clients, version: "^1.0", preapproved: true }
      - { source: tranibor, name: requests, version: "^1.0" }
    offline: /opt/choregos/plugins   # plugins baked into the image: air-gapped, demo, CI
```

The chart renders these values into the ConfigMap `tranibor-plugins`, mounted read-only in the API at
`/etc/tranibor/plugins/plugins.yaml` and named by `TRANIBOR_PLUGINS_CONFIG`. By default they install the
platform's own agents — `software-delivery`, `netops`, `authoring`, `mcp-clients` and `requests` of
[`graalsystems/tranibor-agents`](https://github.com/graalsystems/tranibor-agents) — from the image's
offline directory, where the API image ships them pinned by `plugins.lock`: no network is needed at
start-up. `defaultPlugins: []` installs none (the agent catalogue still offers them, one by one);
`sources: []`, `defaultPlugins: []` and `offline: ""` render nothing at all. A source without `trust`
refuses to render; there is no unsigned source.

**At start-up**, the API reads the file before it serves anything. A file it cannot read, an invalid
source, a default plugin naming an undeclared source, an `offline` directory that does not exist in the
image, or two different offline directories (`offline` here and `TRANIBOR_PLUGINS_OFFLINE` in the
image's environment; set one) stop the API with a message naming the setting, rather than a 500 at the
first install.

**The house assistant ships with the core** (ADR 0236, S63-86). The API installs `ask` in every organisation
whatever the operator's `offline` directory holds: it takes the operator's copy when that directory carries
`ask`, else the one in the image's own plugin directory (`TRANIBOR_PLUGINS_BUNDLED`),
under the same checks (`plugins.lock`, content digest, `core` range). Only `ask` is read from there: no other
bundled plugin becomes installable, and an `offline` directory built from your own plugin list needs no
`ask` in it. `TRANIBOR_ASK_INSTALL_STOPPED=true` still installs it stopped. **It also follows the core**
(ADR 0352, S63-159): at every start-up an `ask` still as the platform installed it is upgraded to the newer
version the deployment supplies, within the same major version, keeping its audience, overrides, stopped state
and bindings. An administrator who wants to stay on a version sends `hold: true` with the upgrade (`POST /orgs/{org}/plugins/ask/upgrade`; `hold: false` releases it); an uninstalled one is
not brought back; a downgrade never happens.

**Default plugins.** Once started, the API installs each `defaultPlugins` entry in every organisation,
in the background (a slow registry never holds the readiness probe), and in each organisation created
later, in the background too, right after `POST /orgs` has answered (the new organisation is listed at
once, its plugins arrive within minutes; a replica stopped meanwhile leaves the rest to the next
start-up's pass):

- it is idempotent: an organisation that has the plugin, at any version, is left alone; running it
  again changes nothing. Moving to a newer version stays an administrator's gesture (an upgrade);
- each replica runs it, one organisation at a time under a PostgreSQL advisory lock: two replicas
  starting together take turns, and the second finds everything done;
- every fetch passes the same checks as an administrator's install (index, signature, pinned commit,
  digest, `plugins.lock`, contents, core range). A plugin that fails is logged
  (`plugin.default.failed`) and the others go on;
- a default plugin the gate sends to a second administrator (one that brings an MCP server, or a
  high-risk skill) is **not** installed by the platform: it waits for an administrator's approval. It is
  logged (`plugin.default.pending_approval`) and listed by `GET /api/v1/orgs/{org}/plugin-approvals`
  with `default: true`; any administrator of the organisation approves it there;
- **unless the source lists the plugin in `approval.single`** (ADR 0231 option A, signed OCI releases
  only): the reconcile installs it and the audit records `plugin.approval.waived`, see
  [plugins](plugins.md#one-administrator-for-the-plugins-the-operator-lists-adr-0231-option-a);
- **or the deployment turned the second approval off** (`global.plugins.secondApproval: false`, see
  [plugins](plugins.md#turning-the-second-approval-off-adr-0322)): default plugins keep their own rules, this switch
  governs an administrator's install and upgrade;
- **or the entry says `preapproved: true`**: listing it so is your approval, given through the
  review of this deployment's values. The plugin is installed and the audit trail records
  `plugin.default.preapproved` with the gate's reasons and `approved_by: deployment configuration`. The
  API offers no such flag. The default `software-delivery` needs it: its `madr-4` skill links to
  adr.github.io and is rated high risk;
- a default of a declared source is taken from the offline directory when it holds a version inside the
  requested range (`from_offline` in `plugin.default.installed`), and recorded under its source, which
  serves later upgrades.

**Upgrading from 0.20.** The built-in agents left the core: the migration `b8d0f2a4c6e1` rewrites
their provenance (`catalogue:<slug>@<v>` → `plugin:<plugin>/<slug>@<v>`) and records an `org_plugins`
row (source `tranibor`) for each plugin an organisation held agents of, so upgrades keep reaching them; an
agent the organisation changed is still offered updates, never overwritten. A deployment that keeps
`defaultPlugins: []` and no `northwind` source still lists the agents in the catalogue; upgrading those rows
then needs the `northwind` source declared.

What the reconcile installed is listed with `default: true` and `installed_by: null`. The summary of
each pass is the log line `plugin.default.reconciled` (installed, waiting, failed).

**Egress.** Fetches go through the API's egress guard, opened for each source's own hosts within the
deployment's ceiling (`global.egress`); the API's network policy must also let it reach the index and
registry hosts (`tranibor-api.egressHosts` documents them for the catalogues).

### Plugin servers

A plugin's MCP server runs in the cluster, started by the API ([ADR 0096](adr/0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md),
[what a server must do](plugins.md#servers)). Off by default: a plugin that brings one is refused.

```yaml
global:
  plugins:
    servers:
      enabled: true
      namespace: { name: choregos-plugins, create: false }   # create: true renders the Namespace too
      registries: [ghcr.io/graalsystems/tranibor-agents]   # where a server's image may come from
      runtimeClass: ""          # empty: global.runner.runtimeClass, else the cluster's runtime
      egress: networkpolicy     # or cilium: a CiliumNetworkPolicy names the exact hosts
      resources: { limits: { cpu: 500m, memory: 512Mi } }
      imageMirrors: {}          # registry prefix -> mirror prefix, for the pull only (below)
      # imagePullSecrets: []    # unset: global.imagePullSecrets; the Secrets live in the servers' namespace
      rbac: true                # false: the platform lays the Role and RoleBinding down itself
      privateCidrs: []          # private ranges a server may reach (below); empty: none, the default
      privateCidrsByOrg: {}     # multi-organisation: organisation slug -> its CIDRs, e.g. { northwind: [10.20.0.0/16] }
```

**Private ranges (opt-in, [ADR 0224](adr/0224-a-plugin-server-implements-a-profile-a-plugin-declares-and-runs-as-named-instances.md) §6a).**
By default a server reaches public addresses only, and a host typed in a plugin's configuration that
resolves to a private address is refused (422). To let servers reach a controller on a private network,
list its range in `privateCidrs`: a host that resolves inside it is admitted, within the organisation's
network bounds, and the server's NetworkPolicy opens that host's address and port only (`toCIDR` with
`egress: cilium`). Link-local, metadata (`169.254.169.254`, `fd00:ec2::254`, `100.100.100.200`) and loopback
ranges are refused whatever is listed, and the API does not start on one. A deployment with several
organisations (the enterprise edition's `multi_org`) must bind every listed CIDR to one organisation in
`privateCidrsByOrg`, keyed by its slug (a former slug, ADR 0090, still matches): the API refuses to start
otherwise, and an organisation never gets another's range. The address is the one resolved when the server
is provisioned or reconciled.

With `enabled`, the chart renders a Role in that namespace (Deployments, Services, NetworkPolicies,
Secrets; CiliumNetworkPolicies with `egress: cilium`) bound to the API's ServiceAccount, nothing
cluster-wide, and opens the platform's egress towards the namespace. The namespace must not be the
release's. Per organisation and server the API writes a Deployment, a Service, a NetworkPolicy and a
Secret, named `<server>-<hash of the organisation>` and labelled `tranibor.dev/plugin`,
`tranibor.dev/server`, `tranibor.dev/org`.

The server's NetworkPolicy admits, on its port and from the release's namespace, the three kinds of
callers a server has (#2192): the **API** (`app.kubernetes.io/name: tranibor-api` or, by default until
0.32.0, `choregos-api`: the broker, discovery, the connector test, the webhook) and the **orchestrator's
workers** (`tranibor-orchestrator` or `choregos-orchestrator`, every
queue: the `tracker` queue polls and writes a `tracker/plugin`, the `orchestrator` queue plays a governed
action's `connector.call`, and every activity builds its project's adapters). A runner pod is never
admitted. A platform that writes its own policies for the servers' namespace (a tenant baseline that
denies ingress by default) opens the same three to the servers' pods; NetworkPolicies add up, so the
API's own policy is enough wherever nothing else denies. A server already running takes the wider policy
at its next reconcile (a change of its connector's configuration).

What stays with the operator: the namespace (unless `create`), the registry allowlist in two places —
`registries` here and the prefix of the Kyverno policy `tranibor-plugin-server-images`
(`infra/policies/plugin-servers.yaml`, the namespace name too if it is not `choregos-plugins`) — and,
for `cilium`, a cluster that runs Cilium with its DNS proxy. Signatures follow `images.hostedCosign`
and its signer.

**A cluster that admits only its own registry.** `hostedImageMirrors` maps a prefix of
`hostedRegistries` to its mirror, by the rule of the plugin servers' `imageMirrors` (below): the
publication checks the declared image (prefix, digest, signature), and the pod the executor creates
pulls the mirror's reference, **same digest**. The run's record keeps the declared reference. The chart
renders `TRANIBOR_HOSTED_IMAGE_MIRRORS` on the orchestrator's workers, which create the pods; a mirror
that is not a prefix stops them at start-up. `hostedCosignPolicy` covers the mirrors' prefixes too.

**A cluster that admits only its mirror** (S80-20). `imageMirrors` maps a registry or repository
prefix to the mirror's, matched by path segment, the longest first:

```yaml
imageMirrors:
  ghcr.io/graalsystems/tranibor-agents: harbor.example/ghcr-proxy/graalsystems/tranibor-agents
```

The API checks the image the plugin declares (`registries`, digest, signature: the publisher signed
that reference) and writes the mirror's reference, **same digest**, into the Deployment: the content
the mirror serves is the content that was signed, or the pull fails. `registries` keeps naming the
declared prefix, not the mirror's. A mirror that is not a prefix (no registry host, a tag, a digest)
stops the API at start-up. A private mirror needs `imagePullSecrets`, Secrets of the servers'
namespace (unset: `global.imagePullSecrets`, which must then exist there too). A Kyverno policy that
judges the servers' pods (`tranibor-plugin-server-images`, or the platform's own) must admit the
mirror's prefix.

**A platform that lays the Role down** (`rbac: false`, as `rbac.jobRunner: false`). The chart then
renders neither the Role nor the RoleBinding; the platform grants, in the servers' namespace, to the
ServiceAccount `tranibor-api` of the release's namespace:

| API group | Resources | Verbs |
|:--|:--|:--|
| `""` | `secrets`, `services` | get, list, create, update, patch, delete |
| `apps` | `deployments` | get, list, create, update, patch, delete |
| `networking.k8s.io` | `networkpolicies` | get, list, create, update, patch, delete |
| `cilium.io` (with `egress: cilium`) | `ciliumnetworkpolicies` | get, list, create, update, patch, delete |

`tests/charts/test_plugin_servers_chart.py` holds this table to the template's rules.

## Public and private repositories in one project ([TRANIBOR-1](adr/TRANIBOR-1-a-change-set-never-carries-private-content-into-a-public-pull-request.md))

A work item may change several repositories (ADR 0275), and `delivery.work_item_scope` still defaults to `all`.
When a change set has two repositories or more, the platform asks each forge whether the repository is public
(`public`, `private`, or `unknown` when the forge fails, stalls for more than 5 s or the adapter cannot say;
`internal` on GitLab counts as private). A pull request that anyone may read (public or unknown) while another
member of the set is not known public carries only the tracker key as its title, and a body of the key, a
notice and the console link, with no link to the other pull requests. A private pull request, a set that is
public or private throughout, and a work item on one repository keep the text they always had.

- **Unknown is treated as possibly private**: a project whose forge calls fail gets the short text on every
  pull request, never the specification. A rise in `repo_visibility_unknown` log lines points at the forge or
  its token.
- **A project that mixes public and private repositories, or whose visibility the forge does not report,
  should know** that only the pull request's title, body and links are covered so far: commit messages,
  comments, check runs and review requests are not redacted, and a title already published is not rewritten.
  Until those follow, narrowing a mixed project's work items to one repository (`work_item_scope: primary`)
  remains the stronger choice.

## Multi-tenant installations

For a tenant that may not create cluster-scoped resources:

```yaml
global:
  rbac:
    clusterScoped: false    # no ClusterRole is rendered
    jobRunner: false        # the platform grants the Job-launching Role, not the tenant
  externalSecrets:
    enabled: false          # secrets come from the tenant's own vault integration
```

## Replacing the API's pods

A discussion's answer is computed by the API pod that received the message. A pod that is told to stop (a
new version, a node drained) waits `preStopSeconds` (5) for the Service to stop sending to it, takes no new
turn (a message that still reaches it is answered 503 `api_restarting`, and `/readyz` answers 503), and lets
the running turns finish for `turnDrainSeconds` (300). It then stops those left: their spend is booked, the
discussion is free at once, the person's message stays with a note that the turn stopped, and "Try again"
runs it on another pod. These settings and `terminationGracePeriodSeconds` (360) are under
`tranibor-api.shutdown`; the render fails when the grace period is shorter than the two waits and 45 seconds.

A rolling update starts the new pods first and does not wait for the old ones to end, so it takes no longer;
a node drain waits for them. A pod killed without being told (out of memory, a lost node) still leaves its
discussions locked until the turn's lease ends, 30 minutes at most. A server started with `uvicorn` instead of
`python -m tranibor_api.serve` closes its listeners before it waits. The egress proxy's and the gateway's pods
have the same treatment, described [below](#replacing-the-egress-proxys-and-the-embedded-gateways-pods-adr-tranibor-24).

### Replacing the egress proxy's and the embedded gateway's pods ([ADR TRANIBOR-24](adr/TRANIBOR-24-a-replaced-egress-proxy-or-gateway-pod-lets-its-calls-in-progress-finish.md))

The egress proxy (`global.egress`) carries every agent's calls to the outside, and the embedded LiteLLM
(`global.gateway.embedded`) carries every model answer. Before ADR TRANIBOR-24 a replaced pod of either cut the calls in
progress: the proxy closed every tunnel on the signal, the gateway was killed 30 seconds after it, and the
step that held the call failed or began again.

A proxy pod that is told to stop waits `preStopSeconds` (5), then answers every new connection 503 with
`Retry-After: 1` (and `/readyz` answers 503; `/healthz` stays 200), lets the open tunnels end for
`drainSeconds` (300), then closes those left, so the client sees the end rather than a silence, logs how many
it closed (`egress drained`, with `closed`, `finished` and `refused`) and posts its journal. The gateway pod
waits `preStopSeconds` and then keeps its open streams until it ends or the grace period does: LiteLLM has
no drain setting the chart can pass, so for it the grace period is the bound.

| Setting | Default |
|:--|:--|
| `global.egress.shutdown.preStopSeconds` / `drainSeconds` / `terminationGracePeriodSeconds` | 5 / 300 / 360 |
| `tranibor-litellm.shutdown.preStopSeconds` / `drainSeconds` / `terminationGracePeriodSeconds` | 5 / 300 / 360 |

The render fails when a grace period is below `preStopSeconds + drainSeconds + 45`. `drainSeconds: 0` gives
the old behaviour for the proxy. A call that lasts longer than `drainSeconds` is still cut: raise both numbers
for a deployment whose model answers or downloads run longer.

What an update does to the agents at work:

- **What goes on.** The calls open when the pod is told to stop finish inside the bound: a download, a clone,
  a package install, an external MCP stream through the proxy; a model answer through the gateway. New
  connections go to the new pod: the 5 second `preStop` runs before the signal, which is what lets the
  Service's endpoints follow, so a clone, `pip` or `npm` does not meet the old pod at its edge; `/readyz` is a
  second guard. Git, `pip` and `npm` do not retry a `CONNECT` answered 503, so the `Retry-After` is not what
  protects them. The API's pods and the workers are unchanged ([above](#replacing-the-apis-pods)).
- **What is made again.** A call still open when the bound ends is closed, and the harness makes it again
  from the start: the tokens of the first attempt are paid for nothing. A 503 at the drain's edge is retried
  by the clients that retry. The runner's own retries of a push, a clone and a result are not part of this
  change.
- **What is still lost.** A pod killed without being told (out of memory, a lost node); a call longer than
  the grace period; a harness on a person's own subscription whose model calls go out through the proxy: it
  has the same drain on the chart, but this was **not measured**.

What it costs:

- A rolling update does not wait for the old pod, but the old pod keeps its `resources.requests` and `limits`
  until it is gone: a namespace quota needs room for two proxy pods and two gateway pods for up to six minutes.
  A node drain waits for the pod, up to the grace period.
- Upgrading from an older chart restarts the API's pods once more than before: their `checksum/config`
  annotation changes, even with the egress off.
- The proxy checks a run's rights when a tunnel is opened, not again while it is open: a run whose rights are
  withdrawn keeps a tunnel already open until it ends or the bound closes it.
- A proxy image older than this chart ignores `/readyz` and answers 200: the pod is then taken out of the
  Service by the signal only, and the old image closes its tunnels on it. A new image under an older chart
  keeps `/healthz` and drains with its default bound of 0 (the environment variable is
  `TRANIBOR_EGRESS_DRAIN_SECONDS`; the chart always passes it). The compose bundles pass none and keep 0.

The personal installation (the CLI's local bundle and `deploy/personal/compose.yaml`) is unchanged on purpose:
it sets no `TRANIBOR_EGRESS_DRAIN_SECONDS`, so the proxy's drain is 0 and it closes its tunnels at once and
posts its journal, as before. The code default is not 300 because Compose stops a service after 10 seconds by
default and would kill the proxy before its last post. To give it a drain, set `TRANIBOR_EGRESS_DRAIN_SECONDS`
on the proxy service and a `stop_grace_period` of at least that many seconds plus 45.

## The files of a discussion

A file given to a discussion is at most `TRANIBOR_DISCUSSION_FILE_MAX_MIB` (25 by default, 50 at most), 20 per
discussion. The API holds one file at a time in memory and converts one at a time per process; a large PDF
takes several times its size while it is converted, so raise the pod's memory limit with the setting. An
ingress in front of the API must let that body through (ingress-nginx refuses past 1 MiB unless
`proxy-body-size` says more). The console and the terminal refuse a file past 25 MiB before sending it, so a
higher value serves API clients only; a lower one is refused by the API. A CSV or TSV file is read as a table,
its first `TRANIBOR_KNOWLEDGE_XLSX_ROWS_PER_SHEET` rows (2 000) and 100 columns. Nothing reads by OCR in a
discussion: a scanned page is named as not read.

## Database migrations

Alembic runs as a Helm hook before the API starts, through `python -m tranibor_api.migrate`
(`upgrade heads`: the core, then the branch of any installed plugin that ships a schema):

```yaml
tranibor-api:
  migrations:
    hook: pre-install,pre-upgrade    # post-install,post-upgrade when the database is EMBEDDED
    waitForDatabaseSeconds: 300      # an init container waits for it
```

When the database is embedded it does not exist before the release, so the hook must run
*after* install — that is the one value to remember. The API only creates the schema by
itself on SQLite, a development convenience; on PostgreSQL the migrations are the single
source, and a test compares them against the models on every run.

On an upgrade the previous release still serves while the Job runs, and a migration may need a table its requests
hold. It waits at most 5 seconds for a lock, then the run starts again, up to five times in about a minute: the
Job's log says `migration_waits_for_a_lock`, and nothing was changed, since a run is one transaction. Any other
error fails the Job at once. A Job that fails on `lock_not_available` or `deadlock_detected` after that met a long
transaction: end it (`pg_stat_activity`), then upgrade again.

## A single node

A supported installation on ONE machine running k3s, with a nightly backup ([ADR 0184](adr/0184-a-supported-single-node-installation.md)).
It is the bench's chart, not the bench: production environment, the site's own secrets and identity
provider, and a backup without which the chart refuses to render.

**The machine.** 8 vCPU, 32 GiB of memory, 250 GB of SSD, a recent Linux with k3s
(`curl -sfL https://get.k3s.io | sh -`; k3s brings Traefik and the `local-path` volumes). The platform
requests 2 CPU and 6 GiB; up to four agent runs at once take at most 2 CPU and 4 GiB each.

**What the chart embeds** (and backs up): PostgreSQL with pgvector, Temporal (one process on SQLite),
the LiteLLM gateway, the Ecphoria memory. **What the site brings**:

| What | Where it goes |
| :-- | :-- |
| An OIDC provider (people sign in through it; there is no development sign-in) | `global.oidc.*`, secret `choregos-oidc` |
| The application secrets (run-token key, session secret, `secrets-keks`), kept in the site's vault | secret `choregos-api-secrets`, [Secrets](#secrets) |
| The model provider's key | `tranibor-litellm.upstream.apiKeySecret` |
| An S3 bucket **off the machine** for the backups | `backup.target.s3.*`, secret `choregos-backup-target` (`access-key`, `secret-key`) |
| An object store, if workflows produce files | `global.objectStore.*`, then `backup.objectStore: true` |

```bash
helm install tranibor charts/tranibor -n tranibor --create-namespace \
  -f charts/tranibor/values/single-node.yaml -f my-site.yaml
```

`my-site.yaml` sets `global.domain`, `global.publicUrl`, `global.apiUrl`, the hostnames of
`tranibor-api.ingress` and `tranibor-web.ingress`, `global.oidc`, `global.bootstrap` and
`backup.target.s3.{url,endpoint,region}`.

**The backup.** The CronJob `<release>-backup` (`tranibor-backup` here) runs every night at 02:00 UTC (`backup.schedule`) and
writes one directory per run: a `pg_dump -Fc --create` of every database (Temporal's included in
`server` mode), an online copy of Temporal's SQLite file in `dev` mode, the memory as Ecphoria backs it up itself while it runs
(`/api/v1/admin/backup`, S80-41), the object store when asked, a `MANIFEST` and a
`COMPLETE` marker; it keeps the 7 newest complete backups (`backup.keep`). To take one now:
`kubectl -n tranibor create job --from=cronjob/tranibor-backup backup-now`. A `volume` target
(`backup.target.kind: volume`) is accepted, and is a backup only if that volume is not on the
machine's own disk. Restore: [the runbook](runbooks/single-node-restore.md), `tools/single-node/restore.sh`.

**The agents are confined** (S80-07c). Agent stages run as Jobs in the release namespace
(`k8s_job`; there is no agent-sandbox operator), beside the embedded dependencies. The chart's
NetworkPolicies, rendered for that layout, let an agent pod reach DNS, the API, the model gateway, the
memory and the per-run egress proxy (`global.egress.enabled`), and nothing else: not PostgreSQL, not
Temporal, not the outside except through the proxy, which asks the API which hosts that run may reach.
PostgreSQL and Temporal also admit only the platform's pods that use them. The platform's own pods go
out freely (`networkPolicies.platformEgress`: the OIDC provider, the model provider, the Kubernetes
API, the backup bucket). The chart refuses the profile with `networkPolicies.enabled` or
`global.egress.enabled` off. k3s enforces NetworkPolicies unless it was started with
`--disable-network-policy`: do not start it so, or the isolation is gone without a word (the proof
checks it).

**The egress gate** (S80-07f, [the egress gate](#the-egress-gate)). k3s applies a new pod's egress
NetworkPolicy 1.2 to 5.2 s after its containers start (measured, #1854): in that window an agent pod
reaches the outside directly. So every agent pod's first init container is a gate that lets nothing
else of the pod start until a direct connection out is refused. The profile keeps it on, and the chart
refuses `tranibor-orchestrator.runner.egressGate.enabled: false` with it.

**What it does not have**, said before anyone signs:

- no high availability: the machine is a single point of failure, and a reboot or a k3s upgrade is a
  downtime;
- a recovery point of 24 hours: what happened since the last backup is lost on a restore;
- the egress proxy never reaches a private address: a git host or a tracker on the site's LAN is out
  of an agent's reach (the platform's own pods reach it);
- the backup holds no application secret: restoring without the same `secrets-keks` opens no sealed
  connector secret.

**The proof.** `tools/single-node/proof.sh` installs from a blank node (k3s in Docker with k3d, or
k3s itself on a throwaway VM with `PROOF_CLUSTER=k3s`), checks from a pod with an agent's labels that
the API, the gateway, the memory and the egress proxy open and PostgreSQL and Temporal do not, starts
an agent pod built by the `k8s_job` executor itself and checks that its first direct connection out is
refused (and, as a control, that the same pod without the gate gets out), takes
one work item to `approved` (its agent simulated), backs up, destroys the node, installs on a new one, restores, and reads the work item
back. It is not yet run every night by CI; `docs/plan/STATUS.md` says when it last ran. To prove an
unreleased commit, build its images (`make images`, tagged under the chart's registry) and pass them
with `PROOF_IMPORT_IMAGES` and `PROOF_IMAGE_TAG`: k3d imports them into each new node. On a
workstation whose Docker disk is large but more than 85 % used, `PROOF_EVICTION=2%` lowers the
kubelet's hard eviction thresholds, without which the node reports disk pressure and runs no pod.

### The egress gate

**Why.** A NetworkPolicy is only as good as the program that enforces it, and not every one enforces it
from a pod's first packet. k3s's embedded kube-router builds a pod's firewall chain only once it has read
the pod's IP in the API, then rewrites the whole table: measured on k3d (k3s v1.35.5), a new pod with a
namespace-wide default-deny already in place reached `1.1.1.1:443` directly in 15 starts out of 15, for
1.15 to 5.16 s (median 4.08 s), and as long as a failed sync lasts if one fails. Cilium programs the pod
before its containers start: 10 starts out of 10 refused from the first attempt on a Cilium 1.16 cluster,
under runc and under gVisor. A hosted agent's container (ADR 0080) runs its author's code from its first
instant, before the runner.

**What it does.** Every pod that runs agent code gets, as its FIRST init container, `egress-gate`: the
`k8s_job` pod (before the ADR 0146 agent container and a hosted agent's sidecar) and the `agent_sandbox`
template (before the ADR 0146 agent container). On `tekton` it is the agent stage's FIRST step,
`egress-gate` (finding #2278): a Tekton `podTemplate` takes no init containers, and Tekton runs a Task's
steps in order, so the runner's step starts only once the gate exited 0. The agent's sidecar under
`container` starts with the pod, before the gate ends, as Tekton starts sidecars before the first step: it
holds only the launcher, which runs nothing of the agent's until the runner's step asks it. It runs from the runner's image (`python -m tranibor_core.egress_gate`), tries a
direct TCP connection to `target` again and again, and exits 0 once three attempts in a row did not
connect (refused, reset, unreachable or timed out: a REJECT rule answers like a closed port, a DROP rule
like a dead host). An attempt that connects starts the count again. Still open after
`deadlineSeconds`, it exits **115** (`EGRESS_OPEN`): the pod fails, the agent never starts, and the run
fails with `egress gate exited with 115 … (phase: isolation)` (a warm sandbox's pod fails and the pool
replaces it). The runner journals what the gate measured as `egress.gate` (`waited_s`, `open_attempts`,
`open_at_s`).

```yaml
tranibor-orchestrator:
  runner:
    egressGate:
      enabled: true          # the default; the single-node profile refuses false
      target: "1.1.1.1:443"  # a destination the runner pods' egress policy forbids
      deadlineSeconds: 30
```

**Its price.** Under kube-router, the window itself (1 to 5 s per pod). Under Cilium, which drops
rather than refuses, three connection timeouts: about 3.5 s per pod (none for a warm sandbox, which
waits before it is claimed). Starting Python adds well under a second.

**What to know about the target.** It must be a listener that accepts a connection whenever the path to
it is open: a destination that is down looks closed, and the gate would let the pod go on without having
proved anything. It must also be something the runner pods' policy forbids; a target the policy allows
holds every pod until its deadline. A node with no route out at all (an **air-gapped** site, or a site
firewall that drops the target) passes at once: no attempt connects, which is the same safe state for
this gate (nothing leaves the pod directly), but the gate then says nothing about the NetworkPolicy
itself. On such a site, point `target` at an address of the site's network that answers and that the
runner pods' policy refuses.

**When to turn it off.** Where nothing forbids a direct way out on purpose: a laptop bench without
NetworkPolicies (`values/local.yaml` turns it off). A cluster whose engine enforces from the first packet
(Cilium, measured) may turn it off to save the seconds; it stays on by default because it also turns a
cluster that enforces nothing (k3s started with `--disable-network-policy`, a CNI without NetworkPolicy
support, a policy engine that failed) into refused runs rather than unfenced agents. Not covered: the
Tekton executor's pods (opt-in clusters with Tekton), the ACA and local Docker executors (no
NetworkPolicy), and a policy that regresses after the gate passed.

## A single-node bench in twenty minutes

The bench runs real agents on a one-node kind cluster, with every dependency embedded. It
needs Docker, kind, kubectl, helm, and a node with 4 CPUs and 8 GB to spare. The first run
spends most of its twenty minutes building images.

```bash
make demo-up        # kind cluster, namespace, in-cluster git, ConfigMaps, the chart
make demo-images    # builds local/tranibor-*:demo and LOADS them into the kind node
kubectl -n tranibor create secret generic platform-llm-key --from-literal=api-key=sk-ant-…
kubectl -n tranibor rollout restart deploy/tranibor-litellm
make demo-seed      # two projects, five tickets, one Temporal workflow per ticket
make demo-status    # ticket states and the cost ledger
```

Two things are easy to miss and cost an afternoon each:

- **The images are local.** `demo/values-demo.yaml` sets `imagePullPolicy: Never`; without
  `make demo-images` every pod sits in `ErrImageNeverPull`.
- **The gateway needs a provider key.** The embedded LiteLLM mints one capped key per run and
  meters the spend — that is the only configuration in which the cost per ticket is a
  measured number. Without a provider key the bench can run in *direct* mode (the agent
  brings its own credentials) and **nothing is metered or capped** beyond turns and minutes;
  `demo/README.md` shows how, and says so.

What to expect: the three code tickets reach `done` in about ten minutes, the two HR
tickets reach `a_valider` in about five, the ledger shows non-zero tokens and euros under
`kind=model` and at least one `kind=tool` row (the HR agent verifies an address through the
catalogue). A ticket still in its initial state after fifteen minutes is not waiting — it is
dead; `temporal workflow describe` says why. `demo/README.md` has the rest, including what
this bench does **not** prove.

**Hardened runtime for agent pods.** `global.runner.runtimeClass` (gVisor, Kata; `""` = the cluster's) applies to every agent pod. A project policy's `sandbox.runtime` names a family, never a class: `gvisor` runs under the deployment's class when it is a gVisor class (`gvisor`, `runsc`), `kata` when it is a Kata class (`kata`, `kata-<flavour>`, so `kata-vm-isolation` on AKS), and either is refused at the run's start, with the sentence on the run and the work item escalated, when the deployment's class is of another family or is runc (a pod naming a class the cluster lacks is never admitted, and the run waited for its timeout); with no class set, the pod names the family itself (`gvisor`, `kata`), so a project can still ask for gVisor on a cluster that has it without making it every pod's (`tranibor_core.runtime_class`, finding #2349). It is the RuntimeClass of the `agent_sandbox` warm pool's template and reaches the API and every worker (`TRANIBOR_RUNNER_RUNTIME_CLASS`); it is deliberately not set by default. An install that sets only `tranibor-orchestrator.runner.runtimeClass` renders as before, but the API is then told nothing and cannot judge a gVisor policy (no `runtime-class` item, no false alarm); both set must agree, else the render is refused. With `global.runner.runtimeClass` set, a project whose policy asks for gVisor (or Kata) on a pool that does not run it, or on a deployment on `k8s_job` or `tekton` whose class is not of that family, sees a `runtime-class` item in its readiness (`docs/usage.md`) instead of a run stuck in `queued`. The strict Kyverno rule in `infra/policies/pod-security.yaml` refuses any pod of a platform or project namespace without a non-root, seccomp-profiled security context — the chart's own pods are checked against it by `tests/charts`.

**Installing the admission policies.** `kubectl apply -k infra/policies` installs the five default ClusterPolicies; they need Kyverno ≥ 1.12 and the agent-sandbox operator's CRDs, nothing else (`tests/charts/test_policies_install_on_a_bare_cluster.py`). Where Tekton runs (`global.runner.executor: tekton`), add `kubectl apply -k infra/policies/tekton`: its `PipelineRun` rule is kept apart because Kyverno refuses a whole policy whose kinds the cluster does not know.

**Context reduction kill switch.** `tranibor-orchestrator.runner.contextReduction.enabled: false` (env `TRANIBOR_CONTEXT_REDUCTION=off`) refuses rtk and headroom to every run, whatever a project's policy asks ([ADR 0055](adr/0055-fewer-tokens-per-run.md)). Left at `true`, each policy decides, and a policy without `context` reduces nothing.

**Tool scripts: the organisation decides, the deployment sets the default and keeps a brake.** Each organisation switches tool scripts for its runs ([ADR 0122](adr/0122-an-agent-may-call-its-run-s-tools-from-a-script.md) §6, amended 2026-11-05, S57-05b): its administrator sets `tool_scripts` to `enabled` or `disabled` with `PATCH /orgs/{org}` (or on *Administration → Settings*), or to `null` to follow the deployment. Two orchestrator values, read by every worker:

| Value | Env | Default | Meaning |
|:--|:--|:--|:--|
| `tranibor-orchestrator.runner.toolScripts.enabled` | `TRANIBOR_TOOL_SCRIPTS` | `false` | The **default** of an organisation that does not choose. `false`: its runs are offered no tool bridge; `true`: its ceiling and each project's policy decide, and a policy without `tools` offers nothing. An organisation's `enabled` or `disabled` wins over it. |
| `tranibor-orchestrator.runner.toolScripts.allowed` | `TRANIBOR_TOOL_SCRIPTS_ALLOWED` | `true` | The **hard brake**. `false`: no run of any organisation is offered tool scripts, whatever its setting says. |

Before S57-05b, `enabled: false` refused tool scripts to every run; it now only sets the default, and an organisation administrator can enable them for their organisation. To keep them refused everywhere — while the runner image predates the bridge (S57-07: an older runner refuses a stage input that carries `tools.scripts`), or in an emergency — set `allowed: false`. The API does not know these values: the console says "the deployment's default" without saying which.

## All in one

A cluster with nothing but Kubernetes (1.29 or later is advised) and a **default StorageClass** gets a working
platform from one `helm install` ([ADR 0208](adr/0208-the-chart-deploys-every-solution-the-platform-requires-in-one-install.md)).
The profile `charts/tranibor/values/all-in-one.yaml` embeds, beside the PostgreSQL (pgvector), Temporal, LiteLLM
and Ecphoria the chart already carried, the two pieces a bare cluster lacked:

| Prerequisite (table above) | In all-in-one mode |
|:--|:--|
| An OIDC provider | **Keycloak** (`tranibor-keycloak`): one replica, its database `keycloak` in the embedded PostgreSQL, a realm `choregos` with a confidential client for the console (`choregos`), a public client for the CLI (the console's client id followed by `-cli`, device grant), the `groups` claim in the form `tranibor:<org>:<role>` (a realm imported before this form keeps its former group names, which the platform still reads: [rename them](#upgrading-past-0344-the-embedded-identity-providers-groups-take-the-name-tranibor)), the five role groups of the bootstrap organisation, and one administrator (the first of `global.bootstrap.admins`, in `tranibor:<org>:org-admins`). Served at `https://auth.<global.domain>` by its own Ingress |
| An S3-compatible object store | **RustFS** (`tranibor-objectstore`): one replica, one volume, an S3 API on 9000 (no Service for its console), and a hook Job that makes the bucket of `global.objectStore.url` |
| The agent-sandbox operator | **Not installed**: its CRDs are cluster-scoped, which a chart installed into a namespace cannot lay down. The profile falls back to the `k8s_job` executor (each agent stage is a Job of the release namespace) and `NOTES.txt` says so. Install `infra/operators/agent-sandbox` and set `global.runner.executor: agent_sandbox` to use the operator |
| External Secrets Operator | **Off** (`global.externalSecrets.enabled: false`, and the render refuses it on). The chart draws every Secret itself: `choregos-api-secrets` (session secret, run-token signing key, connector-secret key, egress report key), `choregos-oidc` (the client secret, shared by the realm and the API), `choregos-object-store` (access and secret keys), the PostgreSQL, gateway and memory Secrets, and `<release>-keycloak` (the master realm's `admin-password` and the platform administrator's `realm-admin-password`). Each is drawn once and **re-read** on upgrades |
| Kyverno | Optional, unchanged: not needed |
| The egress proxy and NetworkPolicies | **On**, with the egress gate; the object store and Keycloak are walled like the PostgreSQL (the store admits only the API, the backup and its bucket Job; a runner reaches neither) |

```bash
helm install tranibor oci://ghcr.io/graalsystems/charts/tranibor --version 0.34.8 \
  -n tranibor --create-namespace \
  -f values/all-in-one.yaml -f my-site.yaml     # all-in-one.yaml is in charts/tranibor/values/ of the chart
```

`my-site.yaml` sets what only you know: `global.domain`, `global.publicUrl`, `global.apiUrl`, the two ingresses'
`hostnames` (and `className` when the cluster has no default IngressClass), `global.bootstrap.org` and
`global.bootstrap.admins` (the render is refused without them: nobody could otherwise sign in and create the first
organisation), and the model provider's key (`tranibor-litellm.upstream`). The DNS name `auth.<domain>` must resolve
**from inside the cluster too**: the API reads the issuer's discovery document there (`tranibor-keycloak.ingress.hostname`
changes the host; `tranibor-api.hostAliases` is the escape where DNS cannot).

After the install: `kubectl -n tranibor get secret tranibor-keycloak -o jsonpath='{.data.realm-admin-password}' | base64 -d`
gives the administrator's password; sign in at `global.publicUrl` as the first bootstrap admin.

**Each piece is overridable**, so a customer brings their own:

| Bring your own | Set |
|:--|:--|
| Keycloak or another OIDC provider | `global.oidc.embedded: false`, `global.oidc.generateSecret: false`, `global.oidc.issuer`, `clientId`, `secretRef` (your Secret) |
| An S3 | `global.objectStore.embedded: false`, `generateSecret: false`, `url`, `endpoint`, `secretRef` |
| A PostgreSQL | `global.database.embedded: false`, `secretRef`; the embedded Keycloak then needs `tranibor-keycloak.database.host` and `secretRef` (the database `keycloak` made by you) |
| Temporal, the gateway, the memory | their `embedded` switches, as in [Dependencies](#dependencies-embedded-or-external) |

**Sizing.** One node of 8 vCPU, 32 GiB and 250 GB is the same as the single-node profile, plus Keycloak
(requests 250m and 768 MiB, limit 2 GiB) and RustFS (requests 100m and 256 MiB, 20 GiB volume); the PostgreSQL volume
is 50 GiB, the backup volume 50 GiB. The volumes use the default StorageClass.

**What one node serves.** The only load measurement is [Load testing](load-testing.md): one API process on 4 shared vCPUs, in fakes mode, answered about 13 requests per second of the console's read mix before slowing (the board's p95 passed one second at about 10 concurrent users). It says nothing about the 8 vCPU profile above, a cluster, real models or high availability: size from your own run of `tools/load/single_node_load.py`, not from that page.

**What is not production-grade.** Single replicas everywhere, no high availability, no rolling upgrade of the
volumes' owners (`Recreate`). The recovery point is the backup interval (24 h), and the backup lands on a volume
of the same cluster until `backup.target` points off it (`kind: s3`). The backup pod mounts the embedded volumes
beside their owners: it runs on the memory's node, and nothing ties it to the node of a `dev` mode Temporal, so
on a multi-node cluster the two may not be reachable together. The realm is imported **once**,
at Keycloak's first start: later changes to `tranibor-keycloak.realm` do not alter a realm that exists. The
NetworkPolicies need a CNI that enforces them (the egress gate holds every agent pod until a direct connection out
is refused, and holds forever where nothing refuses it). `RustFS` and `Keycloak`'s images are pinned by tag and digest
(`tranibor-objectstore.image`, `tranibor-keycloak.image`); RustFS names its user instead of numbering it, so an
admission policy that demands a numeric `runAsUser` needs `tranibor-objectstore.podSecurityContext`.

**What was verified.** The render, by `tests/charts/test_all_in_one.py`: the objects, the wiring between them, the
guards, the pins, and that an install without the mode renders what it did. Installed on a real cluster on
2026-11-25: AKS 1.35.9 with `values/aks.yaml` (Kata, Cilium), three times by `tools/cluster-proof/proof.sh`
(S87-13). The first install found two defects, fixed since: RustFS could not write its Azure Disk volume (no
`fsGroup`), and the PostgreSQL policy did not admit Keycloak. From a clean install the profile came up on its own,
Keycloak imported the realm (its discovery document answered the API), RustFS started and its bucket Job completed, an agent pod reached what a run uses and not the database
or Temporal, the egress gate held its first packets, and a work item went to `approved`. **Not proven**: signing
in through the realm in a browser (the proof opens its session as the single-node proof does), a backup and
restore on a multi-node cluster (the backup pod mounts volumes beside their owners), a real model.

## The first organisation, and the first token

A fresh database has no organisation and no member. The chart bootstraps both:

```yaml
global:
  bootstrap:
    org: acme
    orgName: ACME
    admins: "alice@acme.example,bob@acme.example"
```

At every start the API creates the organisation if it is missing and gives those people
`org_admin` on it; it never touches what already exists. They can then create other
organisations (`POST /orgs`, `tranibor orgs create`) and invite members.

`global.bootstrap.org` is the **slug** of the first organisation and `orgName` its display name:
name them for the installation (there is no default organisation, neither in the chart nor in the
CLI). The console shows the organisation a person last picked, else the first one `GET /orgs`
returns; `NEXT_PUBLIC_DEFAULT_ORG` is a build-time variable of the image and the chart does not set it.

The bootstrap **never renames** an organisation that exists: changing `bootstrap.org` on a running
instance creates a second organisation (refused on the community edition, which holds one). To
rename, call `PATCH /api/v1/orgs/<slug>` with `{"name": "…"}` (an organisation administrator), or
`{"slug": "…"}` (a platform administrator, who need not be a member). The old slug stays an
alias of the organisation (ADR 0090): the IdP groups (`tranibor:<old>:<group>`), every MCP address
(`/mcp/projects/<old>:<project>`), every copied console URL, `bootstrap.org` and `oidc.defaultOrg`
keep resolving to it, so a restart does not create a second organisation. Update them when convenient,
not before the rename. The memory tenant (`org:<key>`) never changes. A platform administrator frees an
alias with `DELETE /api/v1/orgs/<slug>/aliases/<alias>`.

**The posture is recorded at the first start** ([ADR 0242](adr/0242-a-personal-installation-is-one-person-s-production.md)).
Before the bootstrap, the API writes the database's one `installation` row: `personal` when
`TRANIBOR_ENV=personal`, `organisation` for every other environment, and nothing changes it afterwards. A
database recorded `personal` is never served under another `TRANIBOR_ENV`, nor the reverse: the API refuses
to start, and says which. `tranibor-admin orgs bootstrap`, run on a database the API never started, records
the row itself from its own `TRANIBOR_ENV` before it writes a membership: run it with the installation's
`TRANIBOR_ENV`. In the personal posture the installation holds one person: the database refuses a
membership for a second one, whatever writes it (a route answers 409 with the code `one_person`), a machine
account excepted, and refuses to turn a machine account that holds a membership into a second person
(`users.is_service` set to false); the API also refuses to start when more than one person holds a
membership, when `TRANIBOR_BOOTSTRAP_ADMINS` names more than one address, and on SQLite
(`apps/api/src/tranibor_api/personal_installation.py`). Outside the personal posture the row is only recorded.

The CLI and CI authenticate with API tokens, which a person issues for themselves once
logged in (`POST /me/tokens`, `tranibor tokens create`). Before anyone has logged in, the
first token comes from the server side:

```bash
kubectl -n tranibor exec deploy/tranibor-api -- tranibor-admin tokens create --email alice@acme.example
tranibor login --api-url https://api.tranibor.example --token chg_… --org acme
```

A person signs the CLI in as themselves with `tranibor login` (no token to paste): the console's `/device` page
approves a short code, and the CLI holds a session of that person, listed and ended under My account (ADR 0154
§6). Its limits are settings of the API: `TRANIBOR_SURFACE_SESSION_IDLE_S` (7 days without a request, sliding),
`TRANIBOR_SURFACE_SESSION_MAX_AGE_S` (30 days in all), `TRANIBOR_DEVICE_CODE_TTL_S` (600 s to approve a code) and
`TRANIBOR_DEVICE_POLL_INTERVAL_S` (5 s between polls; a faster poll is told `slow_down`). A request that names an
organisation is approved only by a member of it, and, for an account bound to a tenant's own identity provider
(ADR 0108), only by that tenant's.

Sessions and personal API tokens hold only while their person's last sign-in through the identity provider is
recent enough ([ADR 0321](adr/0321-a-person-s-sessions-and-tokens-hold-while-the-identity-provider-still-vouches-for-them.md)):
`TRANIBOR_SESSION_IDP_MAX_AGE_S` (default 604800, 7 days) for every session, the CLI's included, and
`TRANIBOR_API_TOKEN_IDP_MAX_AGE_DAYS` (default 30) for personal tokens, CI's included. Past it the API answers 401
with the `code` `idp_sign_in_required`, and the person signs in to the console once: the same session and tokens
then hold again. A value of 0 turns a limit off. Machine accounts' tokens and a personal installation's owner are
not concerned. At the upgrade to the release that adds it, a person already bound to a provider is taken as last
checked at their last sign-in: someone who has not signed in for 30 days signs in once before their tokens work.
The platform's identity page shows both values.

A project with no repository takes its requests from Tranibor itself:

```bash
tranibor projects create staffing --name "Staffing"            # no --repo: tracker `internal`
tranibor items create staffing --title "Data PM for 6 months" --size M
```

## HTTPS behind a platform-issued certificate

An instance has **one host**: `global.publicUrl` (the console) and `global.apiUrl` (the API) are
what the API builds everything from, namely the OIDC `redirect_uri`
(`<apiUrl>/api/v1/auth/callback`), the MCP OAuth resource metadata, the commands on the
Connect my assistant page and the links in notifications. Serve it over HTTPS by putting TLS on the
ingress (the certificate comes from the platform, or from cert-manager) and by setting both
URLs to `https://…`. With `kind: httproute` the TLS is the Gateway's listener's; with `kind: ingress`,
`tranibor-api.ingress.tls` and `tranibor-web.ingress.tls` are each Ingress's `spec.tls`, as written
(`[{secretName: tranibor-tls, hosts: [api.example.com]}]`), and nothing is rendered when they are empty. Nothing else follows from the chart: the console's CSP and CORS are derived
from the same two values.

The session cookie and the sign-in handshake cookie are `Secure` when `TRANIBOR_ENV` is
`staging` or `prod`, **or when `publicUrl` or `apiUrl` starts with `https://`**, in any
environment. A dev tenant served over HTTPS therefore never sends its session cookie in clear;
a bench on `http://localhost` keeps working because its cookie is not `Secure`. A browser only
returns a `Secure` cookie over HTTPS, so a deployment whose URLs say `https` but whose ingress
still answers on plain HTTP cannot sign in: redirect HTTP to HTTPS at the ingress. When you move
a deployment to a new host, register the new `<apiUrl>/api/v1/auth/callback` at the identity
provider before switching, and keep the old one until the old host only redirects.

## Identity: what the OIDC provider must give us

Any OIDC issuer works: the API reads `<issuer>/.well-known/openid-configuration` and uses
PKCE (S256) with a signed, single-use `state` and a `nonce`. Register a confidential client with the
redirect URI `<api_url>/api/v1/auth/callback` and the scopes `openid profile email groups`.

Discovery is **required**, and the document's `issuer` must equal `global.oidc.issuer`. When it cannot be
read, or names another issuer, the sign-in answers 503 and tries again on the next attempt (ADR 0100);
there is no guess at a Keycloak layout any more. A provider that publishes no discovery document is
configured with its three endpoints instead: `tranibor-api.oidcEndpoints.authorization`, `.token` and
`.userinfo` (all three or none; the render fails otherwise). A per-organisation provider (ADR 0108) follows
the same rules with its own `issuer` and endpoints.

The userinfo answer must give `sub` and `email`. A sign-in is bound to `sub`: a returning subject keeps its
account even when its e-mail changed, and an existing account is linked by e-mail only while it is not bound
to another subject. A provider that says `email_verified: false` never links an existing account by e-mail
(`tranibor-api.oidcRequireEmailVerified`, default `true`; a provider that omits the claim, such as Entra ID,
is accepted); it also refuses a new account for such an address and keeps a returning account's stored
address. An account bound to another subject is refused, except that a per-organisation provider re-links
an address of its own domains (audited `user.relink`), so an organisation can move to its own provider.
Each sign-in records the issuer beside the subject (`users.oidc_issuer`). A subject is unique within its
issuer only: the same subject presented by another issuer than the recorded one is not that account, and
is treated like an account bound elsewhere (moved by an open re-link window for the address it holds,
refused otherwise); an account whose issuer was never recorded is found by its subject. When you **change the instance's
identity provider** (every subject changes), accounts follow through a time-boxed re-link window:
[Changing the identity provider](#changing-the-identity-provider). When the token endpoint returns an ID token, its `iss`, `aud` and `nonce` must match the
sign-in and its `sub` must equal userinfo's; otherwise the sign-in is refused (401).

Roles come from **groups**, and a group names its organisation:

| Group in the IdP | Role in Tranibor |
|---|---|
| `tranibor:<org>:org-admins` | `org_admin` on `<org>` |
| `tranibor:<org>:product-owners` | `project_owner` |
| `tranibor:<org>:approvers` | `approver` |
| `tranibor:<org>:contributors` | `contributor` |
| `tranibor:<org>:viewers` | `viewer` |

`approvers` and `contributors` are the neutral names of the former `release-captains` and `developers`
([ADR 0181](adr/0181-the-contracts-speak-no-trade.md) round C1), which give no role since 0.29.0.

The same claim carries an organisation's **human groups** (ADR 0052): a workflow's
`group: architects` is matched by a member carrying `architects` or `tranibor:<org>:architects`
(the one mapper prefix `tranibor:<org>:` serves roles and human groups). A group namespaced for
another organisation never counts. The groups are stored as sent.

Unprefixed groups (`contributors`, `org-admins`) apply only when `global.oidc.defaultOrg`
names the organisation they belong to; otherwise they are ignored. Before 2026-09-24 a
group granted its role on **every** organisation of the instance.

**Row-level security is fail-closed.** Every request declares the organisations it may
see (from the caller's memberships, or `*` for the platform's own processes), and a session
that declares nothing sees nothing. Two consequences for the operator: the API **must not
connect as a PostgreSQL superuser** — a superuser ignores row-level security, so the API
refuses to start that way in `staging` and `prod` — and the embedded PostgreSQL therefore
creates a non-superuser role (`global.database.appUser`, `choregos_app`) at initdb. For a
volume created before 2026-09-24, create that role by hand and transfer ownership of the
schema to it (`docs/development.md` shows the statements).

**pgvector, for the knowledge index** ([ADR 0051](adr/0051-knowledge-bases.md)). A knowledge base
served as an index ranks with full-text search and, when the `vector` extension exists in the
application database, with embeddings too (`hybrid`). The extension is not trusted, so the
application role cannot create it: create it as a superuser — CloudNativePG's
`bootstrap.initdb.postInitApplicationSQL` (not `postInitSQL`, which runs in the `postgres`
database); the embedded chart's image (`pgvector/pgvector:0.8.1-pg16`) does it at initdb. Without
it nothing breaks: the index serves full-text only and the knowledge page says so. For an existing
database: `CREATE EXTENSION vector;` as a superuser, then `ALTER TABLE knowledge_chunks ADD COLUMN
embedding_vec vector;` as the owner of the schema, then **reindex** each index base.

**A document the index refused** (#3370). With the embedding model not enabled for the usage `embed` in
the organisation's catalogue (*Admin → Models*), indexing a document raises `ModelNotAllowedError`. The
document is then `index_failed`, not `ready`, with the catalogue's sentence in its `error`; the base's
page, its documents list (the *Failed* filter) and `tranibor knowledge apply` show it, and the base's
`index.embedding_refusal` and its banner say it before any upload. `tranibor knowledge eval` says that
a base has no passages instead of printing a recall of 0.0. Enable `embed` for the model, then reindex the base:
its `index_failed` documents are indexed again and go back to `ready`.

**Checking the sign-in configuration from the console.** *Admin → Identity* shows a read-only card,
"How people sign in to this instance", for the platform administrator, as grouped lists (OpenID Connect,
MCP OAuth, sessions and bootstrap) with a copy button on the identifiers: the OIDC issuer, client id and
discovery URL, whether the client secret is set (never its value), the redirect URI to register at the
identity provider (`<apiUrl>/api/v1/auth/callback`), the MCP door's OAuth issuer, audience and registered
clients, the session lifetime, the development login switch, and the bootstrap organisation and the
number of bootstrap administrators (never their e-mails). It is the answer of
`GET /api/v1/platform/identity`. Nothing is editable there: the values come from the chart
(`global.oidc`, `global.mcp.oauth`), and a row marked `default` was not set by the deployment. When
`oidc.issuer` reads "not configured", the instance still runs on the built-in development issuer.

**An organisation with its own identity provider** ([ADR 0108](adr/0108-each-organisation-signs-in-with-its-own-identity-provider.md)).
The settings above are the instance's provider. A tenant that brings its own (OIDC or SAML) is configured
in the edition that declares a sign-in resolver, not in the chart; the card's row "Organisations' own
identity providers" says whether one is declared. Its members sign in from the console's sign-in page by
typing their work address (its domain picks the provider) or through the link `/login?org=<slug>`. The
tenant registers the same redirect URI, `<apiUrl>/api/v1/auth/callback`. A tenant's provider signs in only
addresses on the domains its tenant owns, and grants roles on that tenant only.

**A host an organisation owns** (ADR 0175, S74-02; the edition's claims table decides which hosts are
verified). Signing in there uses the redirect URI `https://<host>/api/v1/auth/callback`: the operator adds
it, for each verified host, to the instance provider's client (for the platform Keycloak client `choregos`,
`valid_redirect_uris` in `platform-realm.json` of the infrastructure repository, and the host to its web
origins), and a tenant with its own provider registers it there. Without it the provider refuses the sign-in
and nothing else changes. The ingress must route the host's `/api` to the API (or to the console, whose
relay forwards `X-Forwarded-Host`) and must overwrite any `X-Forwarded-Host` a client sent. The allowlists
(origins, run-API guard) need no setting: they follow the verified claims within 30 seconds. SAML
organisations sign in on `<apiUrl>`.

**Development login** (`/auth/login?as=<email>`, no IdP) is off by default, refused by the
API itself in `staging` and `prod`, and turned on only by `values/local.yaml`
(`global.devLogin.enabled`, `global.devLogin.adminEmails`).

**API tokens** for the CLI and CI are issued by the person who will use them:
`POST /me/tokens` (or *Admin → Tokens*), shown once, expiring after 90 days by default.

## Changing the identity provider

An account is bound to its provider's subject (`sub`), and a subject only means something at its issuer.
When the instance moves to another OIDC provider (another product, another realm, a provider that
federates the previous one), every person gets a new subject, and without a re-link their first sign-in
through the new provider finds no account: it is refused ("this e-mail belongs to another identity at the
provider"), or creates an empty account for an address the instance does not know. The accounts, their
memberships, the runs, decisions and approvals they recorded and the audit trail would be orphaned.

A **re-link window** moves them ([ADR 0164](adr/0164-a-change-of-identity-provider-re-links-accounts-in-a-time-boxed-window.md)).
Until `tranibor-api.oidcRelinkUntil` (`TRANIBOR_OIDC_RELINK_UNTIL`, an ISO 8601 instant at most 31 days
ahead, UTC when it names no zone), a sign-in through the instance's provider whose subject is unknown moves
an account to that subject when:

- the provider asserts the address with `email_verified: true` (an omitted claim is not enough), and
- exactly **one** account is bound to another issuer's subject (or to a subject whose issuer was never
  recorded) with that address, letter case aside.

The account keeps its id: everything that names it follows. Its subject and issuer become the new
provider's, and its address follows the provider's spelling. Each move is audited as `user.relink`, with the
previous subject and issuer, in the sign-in's own transaction; a second sign-in moves nothing more. The
window refuses an account already bound to a subject of the new provider (an account is never moved twice),
two accounts with one address (both, until you resolve them), a tenant's member (its own provider re-links
it) and a machine account. Once the window is closed, such a sign-in is refused again.

A provider that keeps the subjects (the same realm served under another host name, a realm imported with
its user ids) needs no window: set the new issuer, and each account follows its subject at its next sign-in.

**Before the day.**

1. At the new provider, register the confidential client with the redirect URI
   `<apiUrl>/api/v1/auth/callback` (the new `apiUrl` if the instance's host name changes in the same
   deployment), the scopes `openid profile email groups`, and the same `tranibor:<org>:<group>` groups.
   Make the addresses arrive **verified** and **equal** to the accounts' addresses. A provider that
   federates the previous one must pass its addresses on as verified (Keycloak: the identity provider's
   *Trust Email*); a provider that never asserts `email_verified` (Entra ID omits it by default) cannot be
   the target of a window.
2. Plan, while the instance still signs in with the old provider:

   ```bash
   tranibor admin identity relink --issuer https://new-idp.example.com/realms/acme
   ```

   (`--json` gives the whole plan; it is `GET /api/v1/platform/identity/relink?issuer=…`, for the platform
   administrator, and it changes nothing.) It sorts every account: **to re-link** (moved at its first
   sign-in), **ambiguous** (refused: another account carries the same address, letter case aside),
   already on that issuer, **without a subject** (an invitation never used: linked by address at its first
   sign-in, window or not) and **not concerned** (development subjects, tenants' members, machine
   accounts). Resolve every ambiguous pair before the day: decide which account is the person's, and give
   the other one an address nobody uses, or merge the two (ADR 0325): **Identity**, "People's accounts" in the
   console, or `PATCH /api/v1/platform/users/{id}` (`{"email": "..."}`: stored in lower case, 409 `email_taken`
   while another account holds it) and `POST /api/v1/platform/users/{id}/merge-into/{target}` (`?dry_run=true`
   first: it reports, per table, what moves, what ends and what stays). A merge moves the source's memberships
   (the highest role of the two is kept), groups, personal space, rules, notices, artifacts, runner and
   responsibilities to the target, ends its tokens, sessions, passkeys, connected accounts, lent subscriptions
   and delegations instead of moving them, and retires it (no subject, an address at `merged.invalid`). It is
   audited (`user.merge`, `user.email.change`) and refused for machine accounts and for merging into oneself. Then plan again until `ambiguous` is empty. Check that the addresses listed to re-link are the ones the new provider
   will assert.
3. Rehearse it on a non-production instance first, the same way. The proof to look for: `tranibor whoami`
   shows the same user id before and after a person's first sign-in through the new provider, and their
   runs and approvals are still theirs.

**On the day**, in one deployment:

4. Set `global.oidc.issuer`, `global.oidc.clientId` and the `client-secret` of `global.oidc.secretRef` to
   the new provider's, and open the window with an end:

   ```yaml
   tranibor-api:
     oidcRelinkUntil: "2026-12-15T00:00:00Z"   # at most 31 days ahead
   ```

   A date further than 31 days fails the API's start; the former switch `oidcRelinkVerifiedEmail: true`
   fails the render.
5. Check: *Admin → Identity* shows the new issuer and "Re-link window: open until …";
   `tranibor admin identity relink` (no `--issuer`: the configured one) says `re-link window: open`.
6. People sign in. Each move is in the audit log (`user.relink`); run the plan again to watch the accounts
   to re-link go down.

**Closing.**

7. When nobody is left to re-link, or at the end you chose, remove `oidcRelinkUntil` (a passed date is
   already a closed window; removing it keeps the configuration honest). An account still listed to re-link
   belongs to someone who did not sign in during the window: open another window when they come back, or
   leave them refused, which is the safe default.

**What does not follow.** API tokens and machine accounts are bound to the account, not to the subject:
they keep working. A browser session opened before the change lasts until it expires (8 hours at most).
Tokens issued by the old provider are not accepted by the new one: the MCP door's OAuth clients sign in
again (when `global.mcp.oauth` uses the console's issuer), and a standing delegation's offline token is
renewed by its owner. An organisation's own provider (ADR 0108) is not concerned. A person whose address
changed at the new provider gets a new, empty account at the first sign-in, and the old account stays
listed to re-link: align the address at the provider before the day.

## Verifying an installation

```bash
kubectl -n tranibor get pods                      # API, web, four worker queues
kubectl -n tranibor logs deploy/tranibor-api      # structured JSON logs
curl -s https://<api-host>/healthz                # {"status":"ok"}
```

A scrape object, alerting rules and eight Grafana dashboards ship with the chart. The API
exposes `/metrics` (Prometheus text format, computed from the database), and a test keeps
the dashboards and rules honest: they may only name metrics the API actually exports.

How long calls take is counted in each API process, and starts again from zero with it:

- `tranibor_http_request_seconds{method,route}`: a request the API received, by its route's template (`unmatched`
  when none matched). A stream counts up to its first byte.
- `tranibor_connector_call_seconds{connector,tool,origin,outcome}`: a tool call to a connector. `origin` is `run`,
  `ask` (a discussion or its tasks), `action` (a call an action or a rule plays) or `platform` (what the platform
  reads by itself, such as a mailbox); `outcome` is `ok`, `error`,
  `cancelled` or `refused` (it reached no server: a network rule, a rate, an account not connected). Past 400 tools
  a process counts the next ones as `other`. Two organisations' connectors of one name are counted together.
- `tranibor_mcp_tool_seconds{tool,outcome}`: a tool called through the platform's own MCP server (`/mcp`).

No label holds an address, an argument, a result, a person or an organisation. The `Tranibor — Calls` dashboard (uid
`tranibor-calls`) names the slowest routes and tools and what takes the API's time; `TraniborApiSlow` fires when more
than one request in ten has taken over 2.5 seconds for a quarter of an hour, probes and the MCP server apart.

Each replica recomputes its series every `TRANIBOR_METRICS_REFRESH_SECONDS` (15). The ones that add up
the whole history, whose cost grows with it (runs by state, spend and prompt tokens since the start,
permission denials, poll conflicts, first-pass rate), are recomputed every
`TRANIBOR_METRICS_HISTORY_REFRESH_SECONDS` (300) and served unchanged in between.

**Pick the flavour your platform actually runs.** `monitoring.flavour` is `prometheus` by
default and renders `ServiceMonitor` and `PrometheusRule` (`monitoring.coreos.com/v1`). Set it
to `victoriametrics` to render `VMServiceScrape` and a single `VMRule`
(`operator.victoriametrics.com/v1beta1`) instead:

```yaml
monitoring:
  flavour: victoriametrics
```

**Each object is rendered only when the cluster serves its type.** On a cluster without the operator, a
`ServiceMonitor` fails the whole install (`no matches for kind`). Argo CD and `helm install` tell the
chart which types the cluster serves; an offline `helm template` does not, and leaves the scrape object
and the rules out (`helm install` then says so in its notes). An offline render aimed at a cluster that
has the operator sets `monitoring.skipCrdCheck: true`; `monitoring.serviceMonitor` and
`monitoring.alerts` still switch each one off. Up to 0.30.0 they were rendered whatever the cluster
served: a pipeline that renders offline and applies the result loses them until it sets
`skipCrdCheck` (`tests/charts/test_cluster_assumptions.py`).

This is not cosmetic. An operator does not see a kind it does not know, so on a
VictoriaMetrics platform a `ServiceMonitor` is an **inert object**: nothing is scraped, no
alert is ever evaluated, and the namespace looks monitored. That is exactly what happened to
a real tenant on 2026-09-26. The alert rules themselves are written once and served to both
flavours, and a test fails if they ever diverge. An unknown flavour stops the render and names
itself.

### Traces (OpenTelemetry GenAI, ADR 0018)

Off by default. A process sends spans only when the standard `OTEL_EXPORTER_OTLP_ENDPOINT` (or
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT`) is set, over OTLP/HTTP, batched; the other `OTEL_*` variables
of the SDK apply. `global.tracing.otlpEndpoint` sets it on the API, each worker, the migration Job
and the embedded gateway (S40-20b); `tranibor-allow-platform` already lets them reach port 4318 in
the collector's namespace. The collector the bootstrap installs (`infra/bootstrap/otel-collector.yaml`) listens
at `http://otel-collector.monitoring.svc:4318`, sends every span to Tempo and derives the span
metrics of the `Tranibor — Traces` dashboard. An install that set the variable through
`global.extraEnv` still renders, as long as `global.tracing.otlpEndpoint` is empty.

```yaml
global:
  tracing:
    otlpEndpoint: http://otel-collector.monitoring.svc:4318
    tempoUrl: http://tempo.monitoring.svc:3200   # the nightly ledger-vs-trace job (S40-20c)
```

The network policies open port 4318 and Tempo's query port in the namespace each address names
(`<service>.<namespace>.svc…`), `monitoring` when the host names none (S40-20e). A platform that
already runs Tempo needs no collector of its own: Tempo receives OTLP itself. One operator's dev
tenant points both values at `tempo.tempo.svc.cluster.local` (ports 4318 and 3200); its chart network
policies are off and the tenant's own policies open those two ports to the API, the workers, the
gateway and the drift job only, never to the agent pods (#946): `choregos-egress-traces-otlp` and
`choregos-egress-traces-query`, applied on dev on 2026-10-26.

Without the collector, the `Tranibor — Traces` dashboard reads Tempo's own span metrics (S40-20f):
each panel has two targets, the collector's (`traces_span_metrics_*`, latency in milliseconds,
`service_name`) and Tempo's metrics generator's (`traces_spanmetrics_*`, latency in seconds,
`service`), and an install has data in one of the two. Tempo must run the `span-metrics` processor
with the collector's dimensions, or the panels that break down by model, stage or tool draw nothing:

```yaml
# Tempo's configuration (grafana/tempo chart: `tempo.metricsGenerator.processor`)
metrics_generator:
  processor:
    span_metrics:
      dimensions: [gen_ai.operation.name, gen_ai.request.model, gen_ai.provider.name, project, stage, error.type]
overrides:
  defaults:
    metrics_generator:
      processors: [service-graphs, span-metrics]
```

On that tenant, Tempo is the platform's own, deployed by its infrastructure repository.

`global.tracing.tempoUrl` renders the CronJob `tranibor-trace-drift` (`api.traceDrift.schedule`,
03:17 by default) and a network policy that opens that port to its pods only. Each
night it reads the runs whose spend was collected in the last 24 hours (`api.traceDrift.hours`),
leaving out the last 30 minutes (`settleMinutes`, spans arrive late), and compares each run's model
tokens in the ledger with the usage on the gateway's spans of its trace (input and output, within
`TRANIBOR_TRACE_DRIFT_TOLERANCE`, 1 % of the ledger's figure by default). The ledger is never
corrected (ADR 0004). A drift is a platform audit line `trace.drift` (no organisation, so only a
platform session reads it: `GET /audit` as a platform administrator), written once per run; a run
whose trace has no gateway usage is counted as `missing` and not recorded, since a trace may be
sampled or dropped. The job prints its counts as one JSON line and fails only when Tempo answers
with an error. Run it by hand with `python -m tranibor_api.trace_drift --hours 72`.

`api.modelCatalogueRefresh.enabled` (off by default) renders the CronJob `tranibor-model-catalogue-refresh`
(`api.modelCatalogueRefresh.schedule`, 03:17 by default). Each night, for each organisation, it re-reads the
models of the deployment's gateway and of each declared provider (the organisation's own and the platform's)
that is enabled, has a key and did not fail its last test, **and from which the organisation already holds
catalogue entries**: a provider an administrator never synced is not read, because discovering its models stays
a human gesture. A platform provider is listed once per run however many organisations use it, and whether the
deployment's gateway serves it (`served_through`) is read again first. The job **enables nothing**: a new model
arrives disabled whatever its source and whatever the catalogue's mode, and an administrator's `enabled`, tags, price and data-handling
overrides are never touched. It writes one audit line `models.catalogue.refresh` per organisation and source
(`added`, `missing`, `seen`, `conflicts`, `prices_changed`), with the system as actor. It prints one JSON line
per item and fails (exit 1, after trying every item) when at least one item errored; an error never carries a
key. Run it by hand with `python -m tranibor_api.model_refresh`.

The agent pods are not given the endpoint, and `tranibor-runner-egress` does not open the
collector to them (#946): they run the agent's code, which could otherwise forge the gateway's
spans, and so a false drift, or carry data out past the run's egress proxy. The runner's
`invoke_agent` span is therefore not exported. Relaying it through the API, which would stamp the
run's ids itself, is not decided; do not open the collector in the runner's policy to get it.

The gateway's spans: the embedded LiteLLM loads `choregos_llm_spans` (`litellm_settings.callbacks`),
and each model call made with a run's key becomes `chat <model>` (or `embeddings`,
`text_completion`), a child of the run's stage span, with the provider, the requested and answering
model, the provider's token counts and, on a failure, `error.type`. The run comes from the key's
metadata, never from the request; a call made with a key that names no run has no span.

The same callback measures what fills an ACP CLI's context (ADR 0141 §4): for a run of `claude-code`,
`codex`, `gemini-cli`, `goose`, `opencode` or `copilot-cli`, it splits each call's request into the
parts the runner registered (paragraph digests, never the text) and `backend`, scales them to the
call's `prompt_tokens`, and posts at most one breakdown per 5 seconds per run to the API's internal
routes, each signed for its run with the gateway's master key. The embedded LiteLLM gets
`TRANIBOR_CONTEXT_API_URL` (`global.internalApiUrl` + `/api/v1/internal`) and the NetworkPolicy
`tranibor-litellm-to-api`. An external LiteLLM measures nothing unless it loads the callback and sets
`TRANIBOR_CONTEXT_API_URL` and `LITELLM_MASTER_KEY` (the same key as the API's
`TRANIBOR_GATEWAY_MASTER_KEY`) itself; an ACP CLI's run then says "not measurable" until its first
breakdown.

A run is one trace. Its root is the orchestrator's `invoke_workflow <stage>` span, which lasts as
long as the wait for the run; the runner's `invoke_agent <backend>` span (the agent's session) and
the API's `execute_tool <tool>` spans (each call of the tool route — catalogue, plugin, broker,
`web_fetch`, `web_search`, refused calls included) are its children. The trace and root span ids are
derived from the run id, so the three processes agree without a lookup; the runner receives them in
`StageInput.trace_parent`. Every span carries `run_id`, `project`, `work_item` and `stage`, the keys
of the JSON logs. A span never carries a prompt, a tool's arguments or its result.

Traces are for reading. No gate, budget or decision reads one, and a collector that is down only
loses spans: the ledger stays the record of spend, the run journal the record of what happened.

### Bringing your own workflow templates

```yaml
global:
  workflowTemplates:
    configMap: mes-templates      # keys are <name>.yaml
    mountPath: /etc/tranibor/workflow-templates
```

Mounted into **both** the API and the orchestrator, and `TRANIBOR_WORKFLOW_TEMPLATES_DIR` points
at it. Both, deliberately: the orchestrator runs the steps, but the API loads a workflow
definition and serves the template catalogue. Mounting it on one of them would give two processes
that do not know the same templates, and the disagreement would surface when someone creates a
project — far from the cause.

A deployment template wins over a shipped one of the same name. See
[Shipping a workflow template from outside this tree](development.md).

### A private registry

```yaml
global:
  imagePullSecrets: [harbor-prive]
```

Every pod the chart renders carries it — the four Tranibor components **and** the embedded
dependencies, because a platform that admits a single registry sends every image through it, not
only ours. The runner pods the chart does not render carry it too: the `agent_sandbox` template, the
runners' ServiceAccounts and every `k8s_job` runner pod, so a job step's own image pulls
from the same registry (S51-09). The secret must already exist in the namespace; on a shared platform it is usually the
tenant's base layer that creates it from a secret store, not this chart.

Without the value, no pod declares one. A test renders the chart both ways and fails if a new
pod is added without it.

A component can come from **another registry** than `global.imageRegistry` — the enterprise
edition serves its API and orchestrator images from a private project, the rest comes from the
core:

```yaml
tranibor-api:
  image: { registry: harbor.example.org/choregos-ee, repository: choregos-api-ee }
tranibor-orchestrator:
  image: { registry: harbor.example.org/choregos-ee, repository: choregos-orchestrator-ee }
```

The migration job follows the API's image. An image from another registry is another image:
`global.imageDigest` does not apply to it — pin it with its own `image.digest`.
`tests/charts/test_image_per_component.py` renders both.

### Demonstration fakes (`demoFakes`)

`demoFakes.enabled: true` deploys **one** pod — the API image, `python -m
tranibor_adapters.fakes.server` — serving the fakes of the HR scenario: MCP endpoints for the device
manager, the carrier, the badge readers and the supplier's agent
(`http://tranibor-demo-fakes:8090/{mdm,shipping,access_control,supplier}/mcp`), and a fake
Microsoft Graph (`…/graph/v1.0`, `…/login`). One replica is the point: the API runs two and the
orchestrator is apart, and in-memory fakes would show each process its own directory. The network
policy opens that pod to the platform; `demoFakes.tokenSecret` (a secret reference) protects it
further. A demonstration: the chart refuses it in `staging` and `prod`. `trials/hr/` plays the HR
scenario against it.

Before it listens, the server loads the desks of the installed extensions (since 0.28.1): measured on
the 0.28.1 API image, 34 s at 200m of CPU, 12 s at 500m, 6 s at one CPU, longer with more extensions
(the enterprise edition's image). The pod therefore has a startup probe on `/healthz`
(`demoFakes.startupProbe`: 36 tries 5 s apart, 180 s) before the liveness probe applies, and a CPU
limit of 500m (`demoFakes.resources`); it has the deployment's `TRANIBOR_ENV`, which an extension may read. A deployment that raised the limit to keep the 0.28.1 pod from
being killed by its liveness probe (#2139) can return to the defaults.

### Which edition am I running?

```bash
curl -s https://<api-host>/edition
{"edition":"community","features":[],"version":"0.34.8","publisher":null,"edition_version":null}
```

`version` is the core's. `publisher` and `edition_version` are announced by the edition's plugin:
on the enterprise edition they say who publishes it and which version of the plugin runs
(`"publisher":"Example Corp","edition_version":"0.2.0"`), and the admin page and the footer show
them. They are `null` on the community edition, and absent from an older core.

Three more fields feed the console's **About** entry (sidebar, bottom left; the mobile menu has
it too):

| Field | Meaning |
|---|---|
| `licence` | the licence of the core (`Apache-2.0`) |
| `edition_licence` | the licence the edition's extension announces through `declare(..., licence=...)`; `null` on the community edition |
| `build.revision` | the source commit the running image was built from, or `null` |

`build.revision` comes from the `TRANIBOR_BUILD_REVISION` environment variable, which the API and
worker images set from their `REVISION` build argument (`--build-arg REVISION=$(git rev-parse HEAD)`;
the CI and release workflows pass the commit). An image built by hand without it reports `null`,
and so does a value that is not a 7 to 40 character lowercase hexadecimal commit id. **`/edition` is
public** (the sign-in page reads it), so the revision is public too: a commit id of an open source
repository, but a deployment that does not want to say which commit it runs sets the variable to
an empty string.

This repository is the **community edition**: Apache-2.0, and **one organisation**. Creating a
second one is refused with a 409 that names the decision behind it
([ADR 0024](adr/0024-two-editions.md)). That is not an arbitrary cap — multi-tenancy is not
finished here, thirteen tables are still outside row-level security, and a single-organisation
install is exposed to none of it because there is nothing to cross.

The **enterprise edition** unlocks multiple organisations *and finishes the isolation*. It is
published separately, and it declares itself at start-up; the core never assumes it is there,
which is why the default is the most restrictive one.

**Where the identity boundary lies (decision D5, 2026-11-15; [ADR 0024](adr/0024-two-editions.md),
amendment).** SAML sign-in for the instance's organisation, re-authentication for the gestures that need
one, and the revocation of sessions (a person's own, and an administrator's for their own organisation)
**belong to the community edition**; SCIM provisioning and the deprovisioning it drives, several
organisations, per-organisation ceilings and identity providers, platform administrators and
white-labelling stay in the enterprise edition. **This is decided, not delivered**: today the community core
has OIDC, the session rows and the owner's own revocation; SAML, SAML's authentication time and the
administrator's revocation of an organisation's sessions are still served by the enterprise edition until the
code moves. This page changes to the present tense when it does.

The rights check runs **before** the edition check on purpose: a developer gets `403` and
learns nothing about the edition or the number of organisations. A product limit is not
explained to someone who has no right to meet it.

#### Announcing an edition, and why the chart refuses a half-announcement

`global.edition` (default `community`) is what the *deployment* claims. It reaches every process
as `TRANIBOR_EDITION`, and `/metrics` carries it as `tranibor_edition_info{edition,version}` — so
a dashboard from three weeks ago still says which edition produced its numbers, which `/edition`
cannot do.

The claim and the reality are two different things, and they used to be unrelated. The edition
that *runs* is declared at start-up by the enterprise plugin; the chart value is a declaration by
a human. Set `global.edition: enterprise` on community images and you used to get a platform that
starts, looks healthy, serves metrics — and refuses the second organisation weeks later, a symptom
with no visible connection to its cause. Two guards now close that gap:

| Where | What it refuses | Why there |
|---|---|---|
| `helm template` | `edition: enterprise` with no `global.imagePullSecrets` | the enterprise images live in a private registry; that pull secret **is** the access control in phase 1 ([ADR 0024](adr/0024-two-editions.md), decision 5). Without it the pods sit in `ImagePullBackOff`, which never names the cause |
| API start-up | `TRANIBOR_EDITION=enterprise` while no extension declared itself | the image is the community one, or `choregos-ee` is not installed, or its `tranibor.plugins` entry point does not call `declare`. The refusal names all three |

The reverse is **not** refused: a deployment that announces nothing and loads the enterprise
plugin is simply one that forgot to say so, and denying it start-up would help no one. `/edition`
and the metric tell the truth either way.

### Row-level security covers identity (0.11)

Since 0.11, organisations, memberships, users and API tokens are under row-level security like the
rest: a session scoped to one organisation reads neither the name nor the members of another. Nothing
to configure — but the API must connect with a **non-superuser** role (a superuser ignores RLS), which
the chart already assumes.

### Webhook secrets

`TRANIBOR_GITHUB_WEBHOOK_SECRET` signs GitHub deliveries (HMAC). `TRANIBOR_GENERIC_WEBHOOK_SECRET` is
the shared secret of every other webhook — Argo CD, Alertmanager, Jira, GitLab, Azure DevOps Boards, Repos
and Pipelines (the password of the service hook's basic authentication, or an `X-Tranibor-Secret` header),
Jenkins (`…/api/v1/webhooks/jenkins`, the secret in `X-Tranibor-Secret` or `?token=`), ServiceNow
(`…/api/v1/webhooks/servicenow`, the secret in `X-Tranibor-Secret`; a ServiceNow tracker connector's own
`webhook_secret` is accepted too, and then routes to that connector's projects only, ADR 0228) and **Tekton since
0.10.1**: Tekton's CloudEvents sink is configured by URL and cannot add a header, so the secret goes in
the sink URL, `…/api/v1/webhooks/tekton?token=<secret>` (the former spelling was removed in 0.24.0,
see "Upgrading to 0.24"). A tool that serves the tracker profile itself
(`…/api/v1/webhooks/trackers/<project id>`, [ADR
0378](adr/0378-an-in-house-tool-is-a-project-s-tracker-by-serving-the-tracker-profile-at-its-url.md)) uses none of
these: it verifies its own deliveries, as a plugin's server does. On any deployed instance (`staging` or `prod`, or any instance served over https whatever its
`TRANIBOR_ENV`), an unsigned GitHub or Tekton webhook, whose secret is not configured, is refused with a 401;
only a local http instance accepts it.

`TRANIBOR_GITLAB_WEBHOOK_SECRET` (optional, the `gitlab-webhook-secret` entry of the API secret; with an
ExternalSecret, `tranibor-api.externalSecrets.gitlabWebhookSecret: true` once the vault holds the property) is
GitLab's own webhook token. `…/api/v1/webhooks/gitlab` accepts it beside the shared secret, and it is the only
one under which a verified member's `/tranibor pause|resume|stop` note runs ([ADR
0161](adr/0161-a-member-links-their-forge-accounts.md), amendment of 2026-12-10): the shared secret is held by
every unsigned sender above, so a GitLab delivery under it carries events, never a command. Give this token to
the GitLab webhooks only (the project's or group's **Secret token**).

### When a secret is not a secret

The API **refuses to start** if any setting holds the literal string `<no value>` (or `<nil>`).
That is what a Go template — Helm, or the Infisical operator — writes when the variable it
references does not exist: it renders the words instead of failing. Ten characters that look
like a value.

This is not hypothetical. On 2026-09-26 a tenant ran with `GATEWAY_MASTER_KEY` and
`PLATFORM_LLM_KEY` both set to `<no value>`: every pod was `1/1 Running`, the namespace looked
healthy, and the upstream gateway answered `401 LiteLLM Virtual Key expected. Received=<no
value>` on the first model call. Nothing said the key had never resolved.

If the API refuses to start with `réglages non résolus`, fix the source of the secret — the key
is missing where it is stored, not where it is read.

## Upgrading past 0.34.12: another agent reads a specification, and the offline software-delivery plugin is 1.5.0

**The core ships `software-delivery` 1.5.0 offline, instead of 1.3.0.** It brings `spec-reviewer`, which
reads a specification with the code before a person approves it.

- **Fifteen of its agents' documents change**: an organisation that installed the plugin is **offered** the
  upgrade, and nothing changes an installed agent until someone accepts it. A new organisation receives 1.5.0.
- `dev-feature` 5 and `dev-complex` 6 (template `github-software-delivery` 1.3.0) need `spec-reviewer`: a
  project that adopts either takes the plugin's upgrade first. A project keeps the workflow it stores.
- A work item takes one or two readings more before its approval, about 0.33 USD each with a mid-range
  model, and at most one correction, about 0.51 USD: check the work items' budgets.

## Upgrading past 0.34.12: a person's assistant may accept a work item for them

Nothing to do: it is off. With `tranibor-api.tokensMayAcceptWorkItems: true` (`TRANIBOR_TOKENS_MAY_ACCEPT_WORK_ITEMS`), a
person's own API token may accept the work items offered to them, and the MCP door offers `accept_work_item`. It lends
their subscription, never their rights nor their machine
([ADR 0405](adr/0405-a-person-s-own-token-may-accept-what-they-are-offered-and-lends-their-subscription-only.md)). A stolen token could
then spend that subscription: weigh it before turning it on. A migration adds `work_items.responsible_by_token`.

## Upgrading past 0.34.12: an API token no longer opens a model

Enabling a model of the catalogue, granting it to a project, adding it enabled, going from `curated` to `open` and
deleting a disabled entry are refused to an API token, an administrator's included (`403`,
`decision_requires_session`; [ADR 0384](adr/0384-a-model-may-be-enabled-for-some-projects-and-asked-for.md)). The
console is unchanged, and a token may still close a model.

If a script of yours opens models, set `tranibor-api.tokensMayOpenModels: true` (`TRANIBOR_TOKENS_MAY_OPEN_MODELS`)
before upgrading. To know, look in the audit log for `models.catalogue.add`, `models.catalogue.update`,
`models.catalogue.delete`, `models.catalogue.settings` and `model.grant.added` written by a token.

## Upgrading past 0.34.12: an image that pins its runner moves with the release

A step whose transition has no guarantee that reads the repository's commands now says so to the runner
(`transition.checks_unread`, [ADR 0400](adr/0400-a-step-that-changed-no-file-runs-the-repository-s-commands-only-when-a-guarantee-reads-them.md)),
and a work item that has an image names what its model reads (`input_modalities`). A runner of 0.34.12 or older refuses
both and exits `11` (`INPUT_INVALID`). The first is common: it takes no new setting to meet it.

Before upgrading, raise every runner or job image you pin (`TRANIBOR_RUNNER_IMAGE`, `TRANIBOR_JOB_IMAGES`, your own
images built FROM `tranibor-runner`) to the release you install, in the same change. A deployment that pins none has
nothing to do.

## Upgrading past 0.34.12: what an open work item nobody holds becomes, and how to go back

Within ten minutes of the upgrade, every open work item nobody holds is offered to its project's tech lead
([ADR 0403](adr/0403-an-open-work-item-always-has-a-responsible-person.md)). Nobody is notified, and nothing is accepted
for them. A project chooses another rule in its settings, under People.

0.34.12 does not read what this writes: a work item given by the rule answers an error there, and so does every list
that holds it, until the last replica is replaced. Keep the rolling update short. To go back to 0.34.12, once the last
pod of the newer release (API and orchestrator) has stopped:

```sql
begin;
select set_config('app.current_orgs', '*', true);
update work_items set responsible_source = 'door' where responsible_source = 'default';
update projects set config = (config::jsonb - 'responsibility')::json where config::jsonb ? 'responsibility';
commit;
```

The second update forgets the rule of the projects that chose one; the others never store it. The history of a work
item that the rule gave (`GET /work-items/{id}/responsibility`) stays unreadable in 0.34.12: that table is append-only.

## Upgrading past 0.34.12: a step waits out a restart, and a push that failed ends the step `failed`

A rolling update of the egress proxy or of the API no longer costs a running agent its work
([ADR 0402](adr/0402-a-step-waits-out-a-platform-restart-for-its-clone-its-push-and-its-result.md)). The runner tries
again a clone, a fetch or a push that the network cut, for up to about five minutes, and the result and the journal's
last batch until the API answers, for about two and a half minutes. Nothing is configured: the schedules are the
runner's. Update the orchestrator first (it is harmless alone), then the runner image.

Three changes are visible:

- **A step whose push failed for good now ends `failed`, reason `push_failed`**, where it used to end `done` with
  "(push refused: …)" in its summary. It counts an attempt. A step that cannot push now fails after its attempts instead
  of passing nothing downstream. Watch for `push_failed`: it is where a push used to be lost silently.
- **Exit 36 (`CLONE_UNREACHABLE`)**: the runner could not reach the repository's host before the agent started, through
  the whole retry. The orchestrator closes the run as a `platform_error` and gives the attempt back, at most
  `PLATFORM_RETRIES` (3) times, as for exit 35. An older orchestrator reads 36 as a plain failed run (an attempt, as
  before). A host that does not resolve (a mistyped repository URL) is read as the network's: it waits about five minutes
  per attempt before it counts.
- **A failed `ls-remote` or fetch of the work branch stops the run** (exit 36 or 20), where it used to start the agent
  from the base and collide with the earlier steps' work at the push.

To rehearse it on a staging cluster, restart the egress proxy and the API while a step runs: the step ends `done` with
`git.retry` events in its journal, and no run closes "the runner ended without posting a result". Rolling the runner
back needs no migration: results and events already recorded are idempotent.

## Upgrading past 0.34.12: a project's memory and gateway connectors no longer set the tenant or the credential

A project's `memory` connector no longer sets `tenant`: the memory works in the project's own tenant, and
`PUT /projects/{id}/connectors/memory` refuses (422) a configuration that sets it
([TRANIBOR-9](adr/TRANIBOR-9-a-project-connector-does-not-set-the-deployments-tenant-or-credential.md)). A row stored
before is not refused: its `tenant` is no longer read. An organisation's `memory` connector may still name its tenant.

The deployment's credential (`TRANIBOR_MEMORY_TOKEN`, `TRANIBOR_GATEWAY_MASTER_KEY`) is sent to the deployment's address
(`TRANIBOR_MEMORY_URL`, `TRANIBOR_GATEWAY_URL`) only. A `memory` (`ecphoria`) or `gateway` (`litellm`,
`openai-compatible`) connector that declares another `base_url` brings its own secret (`token`, `master_key`,
`api_key`); without one it is built with no credential. Before upgrading, list the stored rows that change —

```sql
select project_id, kind, type, config from connectors
where kind in ('memory', 'gateway')
  and (config::jsonb ->> 'base_url' <> '' or config::jsonb ->> 'tenant' <> '');
```

and give each connector with its own address a secret of its own (`secret_values`). A blank value sets nothing. A
project with no `memory` or `gateway` connector changes nothing.

## Upgrading past 0.34.10: the SIEM export and the egress proxy say Tranibor

Only a deployment with `global.auditExport.enabled: true` has something to do. A receiver that filters on the
former name must take the new one **before** the upgrade:

| What the receiver sees | Before | Now | Keep the former one |
|---|---|---|---|
| The label on every event | `choregos` | `tranibor` | `global.auditExport.source: choregos` |
| The default Elastic index | `choregos-audit` | `tranibor-audit` | `global.auditExport.index: choregos-audit` |
| Splunk's `sourcetype` | `choregos:audit` | `tranibor:audit` | No setting: accept both |
| The CEF header | `CEF:0`, vendor and product under the former name | `CEF:0\|Tranibor\|Tranibor` | No setting: accept both |
| Syslog's application name and structured-data id | `choregos-audit`, `choregos-audit@32473` | `tranibor-audit`, `tranibor-audit@32473` | No setting: accept both |

The tag of the event's shape stays `choregos.audit.export/1`: archives already written carry it, and the shape did
not change. The cursors do not move, so nothing is shipped twice.

A refusal of the egress proxy now begins with `tranibor-egress:`. The branches of a live evaluation begin with
`tranibor-evals/`; those named `choregos-evals/` can be deleted from the evaluation repository.

## Upgrading past 0.34.6: a new project's branches begin with `tranibor/`

A repository whose configuration states no `branch_prefix` now gets `tranibor/` instead of the former name
([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md)). **A project that already exists does
not change**: its configuration stores the prefix it was created with. The webhooks of GitHub, GitLab, Azure
DevOps and Jenkins read the work item's number under either prefix, so its open pull requests are still followed.

To move an existing project, set *Branch prefix* in its settings, for each of its repositories, **when none of its
work items has an open branch**: the platform computes a work item's branch from the prefix at each step, and a
work item under way would start again on a new, empty branch. A branch protection rule or a CI filter of yours
that names the former prefix moves at the same time.

## Upgrading past 0.34.6: the search takes what is typed in its body

The organisation's search is now `POST /api/v1/orgs/{org}/search` with `{"q": "…", "limit": 5}` in
the body; the former `GET …/search?q=` answers `405`
([ADR 0266](adr/0266-the-console-searches-every-kind-in-one-request-and-asks-from-the-same-box.md)).
What the search box sends, a question for the assistant included, no longer reaches an ingress's or a
proxy's access log. **A console tab opened before the upgrade** gets a `405` on every search until it is
reloaded. **A script or an integration that called the `GET`** sends the same two fields as a JSON body
instead. Until a release is upgraded, an operator who logs query strings at the ingress can mask the
`q` parameter of that route.

## Upgrading past 0.34.4: the embedded identity provider's groups take the name tranibor

A realm the chart imports from now on names its groups `tranibor:<org>:<role>`
([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), issue #2550). **A realm that already
exists is not touched**: Keycloak imports a realm only when it is absent. The upgrade restarts Keycloak once (the
realm file changed) and nobody's groups or roles change. The platform reads a namespaced group under either
prefix, for a role, a workflow step, an assistant's audience and owners, or a grant.

Rename the groups when you like, **after** this upgrade: an earlier release compares an assistant's audience and
owner groups as they are written. A rename in place keeps each group's identifier, its members and its role
mappings. A member's next sign-in states the new name, and until then the former one reads the same. First move
whatever else reads these names (another application on the same realm, a claim mapping of yours). Set the
release and namespace of your install, and the realm if you renamed it (`tranibor-keycloak.realm.name`):

```bash
release=tranibor; namespace=tranibor
former=choregos; realm=$former
kubectl -n "$namespace" exec -i "deploy/$release-keycloak" -- bash -s -- "$realm" "$former" <<'SCRIPT'
set -eu
kcadm() { /opt/keycloak/bin/kcadm.sh "$@" --config /tmp/kcadm.config; }
trap 'rm -f /tmp/kcadm.config' EXIT
kcadm config credentials --server http://localhost:8080 --realm master --user admin --password "$KC_BOOTSTRAP_ADMIN_PASSWORD"
groups=$(kcadm get groups -r "$1" -q max=1000 --fields id,name --format csv --noquotes)
while IFS=, read -r id name; do
  case "$name" in
    "$2":*) kcadm update "groups/$id" -r "$1" -s "name=tranibor:${name#*:}" </dev/null
            echo "$name -> tranibor:${name#*:}" ;;
  esac
done <<<"$groups"
kcadm get groups -r "$1" -q max=1000 --fields name --format csv --noquotes
SCRIPT
```

It renames the top-level groups, which is where the chart puts them, and can be run again. A sub-group of yours is
renamed in the console. It signs in as the master realm's `admin` with the password the chart drew; if you changed
that password, pass yours to `config credentials`.

**The project label, for a namespace provisioned before 0.30.0.** Such a namespace, never provisioned again,
carries only the former `project` label. The policies of `infra/policies/` still accept it, so nothing is refused
today. To give each of those namespaces the label the platform writes now:

```bash
former=choregos
kubectl get namespaces -l "$former/project,!tranibor/project" \
  -o jsonpath="{range .items[*]}{.metadata.name}{' '}{.metadata.labels.$former/project}{'\n'}{end}" |
while read -r ns project; do kubectl label namespace "$ns" "tranibor/project=$project"; done
```

This labels the namespace alone. The pods and jobs inside take their labels from what created them: provision the
project again so that its egress proxy and its other objects carry `tranibor/project` too.

## Upgrading past 0.33.5: the release train's workflow is deleted

([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md), S58-30d.) No database
migration runs. The workers no longer register the `ReleaseTrain` workflow nor its sixteen activities
(`load_train_config`, `promote`, `apply_terraform` ...), and no longer end the running trains when they start.

- **Upgrade through a 0.33 release first** if you come from 0.32 or earlier. A 0.33 worker ends every train still
  running when it starts ([Upgrading past 0.32.10](#upgrading-past-03210-the-release-train-is-gone)); this release
  does not. Check that none is left before you upgrade: with the Temporal CLI,
  `temporal workflow count --query "WorkflowType='ReleaseTrain' AND ExecutionStatus='Running'"` answers `0`.
- A `ReleaseTrain` execution still running past the upgrade has no workflow to run on: its next task fails on the
  worker (*workflow type not registered*) and Temporal retries it until you terminate it
  (`temporal workflow terminate --workflow-id train-<project>-<env>`). Nothing it would have deployed is played.
- **Work items pinned to a workflow version that names a train do not change**: the interpreter still hands the
  train's step to a person, as since 0.32.10. Migrate them to a version that deploys without a train.
- The `releases` and `deployments` the trains wrote stay, and so do their DORA figures and the journeys that show
  their departures.

## The local install's default release is the latest published one

(#3713.) The defaults of `TRANIBOR_VERSION` (`compose.yaml`) and `TRANIBOR_RUNNER_VERSION` (`compose.yaml`,
`.env.example`) name the latest **published** release, not the repository's version. `tools/bump_version.py` sets the
version before the tag and leaves them alone, since the images do not exist yet. When the release has published and
signed every image, its last job runs `tools/local_install_pin.py`, which opens (or updates) one pull request on the
branch `release/local-install`. That pull request starts no CI by itself (it is opened with the workflow's own token):
close and reopen it, then merge it. If the job fails, the release stands; run
`python3 tools/local_install_pin.py <x.y.z>` and open the pull request by hand.

So a checkout of `main`, or of a release's tag, may pull the release before it. To run a given release exactly, set
`TRANIBOR_VERSION` and `TRANIBOR_RUNNER_VERSION` to it in `.env`; `docker compose up --build` builds the platform from
the checkout instead.

## Upgrading past 0.33.2: `docker compose up` pulls the release's images instead of building them

(#3219.) Each platform service of `compose.yaml` now names the release's image beside its `build:`: the API, the
migrations and the seed `ghcr.io/graalsystems/tranibor-api-local` (the production API image under another name), the workers `tranibor-orchestrator-local` and the console
`tranibor-web-local`, all at `TRANIBOR_VERSION` (the latest published release, see "the local install's default
release" below; set it in `.env` to pin another). Without a `pull_policy`, Compose tries to pull first and builds from source if the registry does
not have the image. The three `-local` images are pulled or built together, never mixed (the API's schema and the
workers stay one version): once a release has published them, the first `up` pulls (no account needed) and is ready in the time
a download takes; before that, it builds as it always did. `docker compose up --build` forces the build from your working
copy. The two `-local` images are new, published beside `tranibor-web` and `tranibor-orchestrator`, which do not change:
the production console is still built without development sign-in, and the production workers without the Docker CLI.
`web-local` is `docker/web.Dockerfile` built with development sign-in and the demo project (`/p/demo`) and the API at
`http://api:8000`, because Next.js bakes `NEXT_PUBLIC_*` when it builds; the API itself refuses development sign-in
outside `dev` and `test`.

The pulled console does not prefill the email: it asks for the administrator's (`TRANIBOR_ADMIN_EMAIL`, default as in
`compose.yaml`). A console you build (`up --build`) fills it in, including a `TRANIBOR_ADMIN_EMAIL` of your own. Build
too for a TLS-inspecting proxy and for any change of your own. The CI's `local-install` job runs the from-source path.
Nothing to migrate: the volumes are the same.

## Upgrading past 0.32.10: a step's prompt holds the spec and the plan it declares

(#909, ADR 0077 §4.) An agent step's prompt embedded the work item's `spec_markdown` and `plan_markdown` whatever
its transition declared, while `get_ticket` already served them only to a step that declares them. Now the prompt
holds each one only when the transition names it in `inputs`:

```yaml
  - id: t-implement
    from: planned
    to: implemented
    by: developer
    inputs: [spec_markdown, plan_markdown, test_report]
```

- **Work items already running** keep both in every step's prompt to their end: the rule is decided when a work
  item's interpreter starts (`workflow.patched` id `prompt-documents-declared`). A work item whose interpreter is
  started again from the database (a restart after its workflow failed) follows the rule from then on.
- **The shipped templates** (the core's, `templates/`) declare them on every agent step that runs once they exist.
  **A copy a project stored** before the upgrade is not rewritten, and neither is a workflow an organisation wrote:
  add `spec_markdown` and `plan_markdown` to the `inputs` of each agent step that should read them, and publish
  the new version. The workflow page's documents list shows which steps read each one.
- **Catalogue agents.** The context block every catalogue agent's instructions start with no longer repeats the
  spec and the plan in its `Input:` sections (it shows them under their own headings), so every internal agent's
  digest moves once: an installed agent is offered the update in the agent catalogue. Until it is updated, a step
  that declares the spec shows it twice in its prompt; nothing else changes.

## Upgrading past 0.32.10: the cost export's CSV names its columns in English

(#1601.) The spend report's CSV export (`GET /projects/{id}/costs.csv`, `GET /orgs/{org}/costs.csv`, the
**Export CSV** button of the spend pages) wrote four French names. They are now English, at the same
position:

| Up to 0.32.9 | After |
| --- | --- |
| `cout_usd` | `cost_usd` |
| `cout_eur` | `cost_eur` |
| `tokens_caches` | `tokens_cached` |
| `budget_quotidien_usd` (the budget line) | `daily_budget_usd` |
| file `couts-<org>-<grouping>-<date>.csv` | file `costs-<org>-<grouping>-<date>.csv` |

A spreadsheet, a script or an invoice template that reads the export **by column name** or looks for the
budget line by its label must read the new names; one that reads by position is unaffected. The other
columns (`tokens_in`, `tokens_out`, `runs`, `tokens_cache_write`, `imported_usd`, `cost_<currency>`) do not
change.

## Upgrading past 0.32.10: `docker compose up` pulls the runner of its own release

(#2086.) The default `TRANIBOR_RUNNER_VERSION` of `compose.yaml` and `.env.example` now follows the releases (it
stood at `0.29.3`): the latest published one (#3713). The first run after the upgrade
pulls that runner image and the `procurement` job image of the same release. A `TRANIBOR_RUNNER_VERSION` pinned in
your `.env` still wins: remove it to follow the release.
## Upgrading past 0.32.10: the run's API has a port of its own

([ADR 0319](adr/0319-the-run-s-api-has-a-listener-of-its-own.md), #1061.) No database migration runs. The API now
listens on a second port, `global.internalApiPort` (default `8001`), which serves `/api/v1/internal/*` (the run's API)
and nothing else. The public port (8000) refuses that prefix with the 404 of an unknown route, and the runners'
NetworkPolicy opens the second port and not the first. The reason: under the default `trustedProxyCidrs` a runner pod
was a trusted proxy, and could spend a provider's webhook budget (see [Rate limits](#rate-limits-on-sign-in-and-webhooks)).

**What the chart does for you**

- `global.internalApiUrl`, when empty, becomes `http://tranibor-api:8001`: the workers, the API, the egress proxy,
  LiteLLM's callback and the outbound relay call it. The run door's route (`tranibor-api.runDoor.hostnames`) goes to
  the internal port. The Service `tranibor-api` (and the former name of it, which stays) carries both ports.
- A NetworkPolicy `tranibor-api-ingress` admits the entrance (`gateway`) and the monitoring to the public port, the
  platform's own pods to both, and runner pods to the internal port alone. `tranibor-allow-ingress` no longer selects
  the API's pods.

**What you may have to do**

| If | Then |
| :-- | :-- |
| you wrote `global.internalApiUrl` with the Service's port (`http://tranibor-api.<ns>.svc:8000`) | change it to `:8001`, or empty it. An address that names the public port is refused there: a run's first call ends it |
| runs in flight when you upgrade (a suspended sandbox can wait days) | they were told `:8000`. Set `--set tranibor-api.internalListener.alsoOnPublicPort=true` for the upgrade: the public port serves the run's API again (the API logs `internal_api.on_public_port`) and the runners' policy stays open to it. **Turn it off once those runs have ended**: while it is on, a runner can again reach the public port |
| runners run in namespaces of their own (`k8s_job`, `tekton`) | list them in `networkPolicies.runnerNamespaces`: each is admitted to the internal port, and nothing else of the API |
| your own NetworkPolicies, mesh policies or Cilium rules select the API's port | the API has a second container port, `internal`; admit the runners to it and not to `http` |
| you want the single listener of before | `--set global.internalApiPort=0`: nothing is rendered for the second port and every address stays as it was |

The compose installs (`docker compose up`, the personal bundle) keep one listener: their runs call the public port,
and there is no network policy to tell their addresses apart. Do not set `TRANIBOR_INTERNAL_PORT` there.

## Upgrading past 0.32.10: the release train is gone

([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md), S58-30c.) No database
migration runs. If no project of yours ever took a release train, only the list at the end may concern you.

**Before you upgrade**

- Move every workflow off its train ([how](#upgrading-past-0325-the-release-train-is-deprecated)). To find them, list
  the projects whose `has_release_train` is true (`GET /orgs/{org}/projects`) while the API still says it.
- Let the departures under way finish (`tranibor trains status <project>`), so that nothing below has to.

**What happens to a train that is still open**

- Each time a worker starts, it ends the trains that still run. One that collects, soaks in staging or waits for its
  approval **stops, and nothing reaches the environment**. One that already deploys **finishes**: promotion,
  verification or rollback. It tells its work items, then ends.
- A train that hands over to a fresh run of itself at that very moment, or that an old worker boards during a rolling
  upgrade, is ended by the next worker that starts. Restart the workers once when the upgrade is over.
- A release whose train no longer exists stays in the database as it was left, `collecting` or `departing`. Nothing
  waits for it, the DORA figures count ended deployments only, and you need not repair it.

**What happens to a work item pinned to a workflow that takes a train**

- It keeps its version, and its page, its history and its journey still read. Nothing rewrites a stored workflow.
- When it **reaches** the train's step, it goes to the workflow's question state with a request that says why. In a
  workflow with no such state it holds where it is, paused.
- When it was **waiting** for its train, it waits two more hours at most, the time of a last departure, then goes to a
  person the same way.
- **Migrate it** to a version that deploys without a train, move it on, or stop it. Answering the request without
  migrating brings it back to the same step, and to you. A paused work item is migrated first, then resumed.

**What is refused, ignored or missing from now on**

| What | Now | What to do |
| :-- | :-- | :-- |
| The operations `listReleases`, `getRelease`, `getTrainStatus`, `departTrain`, `freezeTrain`, `unfreezeTrain`, `approveRelease`, `abortRelease` | 404 | Nothing replaces them: the deployment is an action of the work item. |
| `has_release_train`, `trains_pending` in a project and its statistics | Gone from the answers | A client generated from the contract is generated again. |
| `tranibor trains`, and the console's **Trains** page and column | Gone | The approval is in the inbox, under **Approvals** and on the work item. |
| `POST /webhooks/argocd` | 404 | Remove the notification webhook from Argo CD: only the train read it. |
| `delivery.release_train` in a policy | A policy that carries it loads, and the section is ignored: saving one refuses nothing and logs `policy.not_enforced` with the code `policy.release_train_ignored` | Remove it when you next edit the policy. |
| `via` and `train` in the JSON schema of a workflow | Gone: an editor that reads the schema underlines them | Write [the action](usage.md#deploy-with-argo-cd). |
| A `cd` connector | No workflow asks for one. It stays for the provisioning steps `gitops.write_project_manifests` and `argocd.wait_synced` | Keep it if your project templates provision with it, else delete it. |
| An Atlantis apply on the pull request of an infrastructure change | The train played it at its departure, nobody does now | Apply it from the pull request, or give the workflow an action that does. |
| The roles **Developer** and **Release captain** | The same permissions: those of the second were the train's. The rank still tells them apart where a rule asks for an `approver` | Nothing. |
| The readiness item `people-release-captain` | Gone; `notifications` no longer blocks a project | Nothing. |
| The series `tranibor_releases_total`, `tranibor_train_frozen`, `tranibor_train_status` and their `choregos_*` twins, the alert `ChoregosTrainFrozen`, its runbook and the dashboard `trains.json` | Gone; the lead time panel is on the platform's dashboard | Remove them from your own dashboards, rules and silences. |
| An extension that calls `declare_carrier` or `declare_project_figure` | The functions are gone | Drop the call. |

## Upgrading past 0.32.8: red tests no longer fail a step that cannot write

After each step the runner runs the project's test, lint and typecheck commands, and red tests fail the step.
Two cases change (S59-24, S59-25):

- an agent with `workspace: none` no longer runs them. They ran in an empty folder and failed there;
- an agent with `workspace: read` still runs them and reports the result, but red tests no longer fail its
  step: its verdict and the transition's guarantees decide.

If a workflow counted on a reviewer's step failing when the tests are red, add `evidence_present` to that
transition. Nothing changes for an agent that writes.

## Upgrading past 0.32.7: a workflow that takes a release train is no longer published

([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md), S58-30b.) 0.32.6 and 0.32.7 warn;
the next version refuses.

- Publishing, restoring or importing a workflow with `via: release_train` is refused
  (`workflow.release_train_retired`), and the message says what to write instead.
- **A version already published keeps its work items**, until the train itself is gone
  ([above](#upgrading-past-03210-the-release-train-is-gone)): leave the train before that.
- On the workflow's map, the transition's panel offers **Take it off the release train**, then **Deploy with Argo CD**.
  What the train did and where it goes is told [below](#upgrading-past-0325-the-release-train-is-deprecated).

To find what is left before you upgrade, list the projects whose `has_release_train` is true
(`GET /orgs/{org}/projects`).

## Upgrading past 0.32.7: the MCP door no longer announces `mcp:admin` by itself

With `global.mcp.oauth.enabled`, clients that signed in through the identity provider asked for `mcp:admin`, which
the door announced; an identity provider without that scope refused the whole sign-in (`invalid_scope`). The door
now announces `mcp:read` and `mcp:write`. If your identity provider grants `mcp:admin` and your administrators use
it through OAuth, set `global.mcp.oauth.adminScope: true`. Tokens minted in Tranibor are unaffected
([ADR 0271](adr/0271-an-administrator-administers-through-the-mcp-door-under-a-scope-of-its-own.md), amendment).

## Upgrading past 0.32.7: a deployment by Argo CD is recorded

([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md), S58-30a.) Nothing to do:
no migration, no setting. Once its guarantee `applications_healthy` rules on it, a deployment by `gitops.sync` counts in
the four **DORA figures** of its project and reaches its memory, as a train's release did:

- one approved action is one deployment, whatever the number of applications it syncs;
- it **succeeded** when every application runs what was approved and is healthy, and **failed** when the guarantee refused
  it. A failed one counts in the change failure rate, and the time to restore runs until the next that succeeds;
- its environment is `prod` when the transition leads to a production state, else the name of that state;
- a transition without `applications_healthy`, or that ends at its `timeout_hours` while a rollout still progresses,
  records nothing.

The deployments made before the upgrade are not added.

## Upgrading past 0.32.6: a deployment may declare a content origin

([ADR 0301](adr/0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md), S95-14.)
One optional value, `global.contentOrigin` (`TRANIBOR_CONTENT_ORIGIN`), names the host a page written by a
model is served from: [The content host](#the-content-host-where-a-page-written-by-a-model-runs-adr-0301).
Left empty, the chart renders what it rendered before and no pod restarts for it.

| What | What happens | What to do |
| :-- | :-- | :-- |
| Pages (`html`) and diagrams (`mermaid`) | With the origin declared, they run in the console, in a frame, for every organisation, when the person's words and the model are all they were made from: the setting `artifacts.pages` is `not_sourced` until an administrator chooses another in **Admin** > **Artifacts**. `all` also runs those made from a connector, a knowledge base, the web, a ticket or a workflow's step, which can then send out what they show. Without the origin, a page stays a download and a diagram stays text. | Choose a name, its DNS record and its certificate. Read [what a page that runs can do](security.md#a-page-a-model-wrote-and-what-it-can-do) first; an organisation that wants none sets **Web pages and diagrams** to **Never run**. |
| `docker compose up` | The API answers under `127.0.0.1:8000` as the content host: three paths, and a 404 to the rest. | Call it as `http://localhost:8000`, the address the documentation has always given. A health check of yours inside the API's container uses `localhost` too. |
| `global.extraEnv` | `TRANIBOR_CONTENT_ORIGIN` there fails the render: the route and the console need it as well. | Set `global.contentOrigin`. |

## Upgrading past 0.32.6: a person's MCP client lists and reads their artifacts

([ADR 0295](adr/0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md) §8, S95-09.)
The MCP door gains two reads, `list_my_artifacts` and `read_my_artifact`: the documents, slides and sheets a
person holds, and the published version of those shared with them ([integrations.md](integrations.md)).

| What | What happens | What to do |
| :-- | :-- | :-- |
| A person's token with `mcp:read`, `mcp:write` or `mcp:admin`, not bound to a project | **Tokens already issued gain the two reads**: the client that holds one lists and reads that person's artifacts, private ones included. | A person who does not want a client to read them binds its token to a project (a bound token has neither tool), or revokes it. |
| An external agent attached to such a token (ADR 0033) | Nothing: it has neither tool, whatever patterns its version holds (`*`, `list_*`, `read_*`), and also when its version names no tool of the door. | To give them, name each in full among the door's tools in the version's `mcp_servers`: `list_my_artifacts`, `read_my_artifact`. |
| `read_artifact` (a work item's artefact) | The same arguments and the same structured result. In the text, the tags around the content carry a marker drawn for each answer (`<artifact-9f2c…>` in place of `<artifact>`), so that the content cannot close them. | A script that cut the text at `<artifact>` reads `content` in the structured result instead. |

## Documents' originals in the object store

([ADR 0365](adr/0365-the-originals-of-documents-may-live-in-the-object-store.md).) A knowledge document and a
discussion's file keep the bytes they were given. By default they are in PostgreSQL. With
`TRANIBOR_KNOWLEDGE_ORIGINALS_IN_OBJECT_STORE=true` (the chart's `global.extraEnv`) new ones go to
`global.objectStore`, under `knowledge/<organisation id>/`, and only their key and SHA-256 stay in the row.

**Before turning it on**, in this order:

1. Upgrade every replica: an older one cannot read an original that is in the store.
2. **Back the bucket up with the database.** From then on a `pg_dump` alone does not hold these files: set
   `backup.objectStore: true` (an S3 store), or use your cloud's versioning or replication. A database restored
   without the bucket keeps each document's text and search and loses the files themselves: no re-conversion,
   no OCR, no image in a discussion. Restore both together.
3. Set the variable. The API needs `s3:DeleteObject` as for artifacts.

**Moving what is already there** (from an API pod):

```bash
tranibor-admin originals move            # a dry run: documents and bytes that would move
tranibor-admin originals move --apply    # stop it when you like, run it again
tranibor-admin originals restore --apply # the way back, required before going down a version
```

Each object is read back and compared before its column is cleared; a document that fails is named, stays in
PostgreSQL, and the command exits 1. The database reuses the space after autovacuum and returns it to the disk
only after `VACUUM FULL knowledge_documents` (which locks the table); the dumps shrink at once.

A deleted document's object goes within a minute (`TRANIBOR_KNOWLEDGE_ORIGINALS_SWEEP_INTERVAL_S`); a store
that refuses is asked again, ten minutes apart at most (`originals.delete_failed` in the log, `object_deletions` in the database).
`tranibor-admin originals sweep` runs one pass by hand.

**When an erasure is final.** An erased original cannot be read through the platform once the erasure has
committed, and leaves the live store within a minute. A bucket is usually copied elsewhere with versions kept
for some time: the file is finally gone only when those versions expire, as is already true of your database
backups. You choose that delay (30 days is a common choice): a lifecycle rule that expires noncurrent versions
and left-over delete markers, and the retention of the copies. Restoring a copy older than an erasure brings the
file back: replay the erasures asked since (the audit log lists them). With versioning on, nothing changes for
the platform: a deleted key reads as absent and no key is used twice.

## Upgrading past 0.32.6: kept artifacts live in the object store, and its backup is yours to turn on

([ADR 0295](adr/0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md)
§2, §6, §12 and §14; S95-02 to S95-11.) Until this version the object store held what a run produced, and a
discussion with an assistant left nothing behind it once its retention had passed. From this version a person
**keeps** what an assistant wrote for them, or shares it, and the artifact then outlives its discussion
(`GET /api/v1/me/artifacts`): nothing regenerates it. It is state, and it is in two places.

| Where | What | Backed up by |
| :-- | :-- | :-- |
| PostgreSQL | The heads (`artifact_heads`), every revision's row (`artifacts`), the grants and the first-read marks, and the **content of an inline revision** (Markdown, JSON: `artifacts.content`). What Ask writes in this version is Markdown: it is here. | The database's backup: the chart's `pg_dump` when the PostgreSQL is embedded and `backup.enabled` is on, yours otherwise. |
| The object store (`global.objectStore`) | The **bytes of a file revision** (a PDF, an image, an Office file), one object per content, under `orgs/<org>/people/<user>/artifacts/<head>/<sha256>` (ids, never a name or an e-mail address). The service stores them; no tool of this version writes one yet. A work item's files stay where they were (ADR 0049 §3). | **Nothing, unless you turn it on.** See below. |
| Nowhere | An export (`.../export?format=pptx\|docx\|xlsx\|md`) is laid out on demand and held in the API's memory for ten minutes at most: it is never stored, so there is none to back up and none to erase. | — |

**The object store's backup is the deployment's to turn on.** The chart's defaults are `backup.enabled: false`
and `backup.objectStore: false`: with them, nothing the chart installs copies the bucket.

| Profile | `backup.enabled` | `backup.objectStore` | What to do |
| :-- | :-- | :-- | :-- |
| The chart's defaults | `false` | `false` | Back the bucket up yourself, or set both to `true` (the copy goes through rclone's S3 remote: `global.objectStore.kind: s3` and a `global.objectStore.secretRef`, or the chart refuses to render). Give `backup.target.s3.url` another bucket: a target inside the bucket (or prefix) it copies would copy every earlier backup, and the chart refuses it. |
| [A single node](#a-single-node) (`values/single-node.yaml`) | `true` | `false` | Set `backup.objectStore: true` once `global.objectStore` is set: the nightly backup then carries the bucket beside the database. |
| [All in one](#all-in-one) (`values/all-in-one.yaml`) | `true` | `true` | Nothing for the copy; point `backup.target` off the cluster, as that section says. |
| An Azure Blob container or a GCS bucket | any | refused when `true` | The cloud's own versioning, soft delete or replication. |

The chart configures **no versioning and no lifecycle rule** on a bucket, the embedded one included (its Job
creates the bucket and nothing else): a deleted or overwritten object is gone unless the store itself keeps
versions. Back the database and the bucket up **together**: the rows name the objects by digest, and the
chart's backup takes both in one run.

**What a lost bucket loses.** The bytes of every file revision, of work items and of people alike. The rows
stay in PostgreSQL and still say what existed (name, version, digest, size, who owns it, who reads it); their
content can no longer be read, and nothing rebuilds it. Inline revisions are untouched. The other way round,
a database restored to a moment before the bucket's holds no row for the objects written since (no erasure
will find them: they are to be removed from the bucket by hand) and names objects erased since.

**Erasure reaches the object store, and only its current objects.** Erasing an artifact (its owner's
`DELETE /api/v1/artifacts/{id}`, the erasure by user, the erasure by subject, the retention) deletes the
objects first and the rows after; a store that refuses answers 502, deletes no row, and the erasure is asked
again. What the platform cannot reach is yours to bound:

- **A versioned bucket** keeps the earlier versions of a deleted object behind a delete marker. Add a
  lifecycle rule that expires noncurrent versions within the delay your erasure commitments allow.
- **A backup** taken before an erasure still holds the erased rows and bytes until it rotates out
  (`backup.keep` nightly backups, 7 by default, for the chart's). Restoring it brings them back: replay the
  erasures asked since (the audit log lists them: `assistant.erasure.by_user`, `assistant.erase.by_subject`,
  `artifact.erase`).

**What else this version changes for an operator.**

| What | What happens | What to do |
| :-- | :-- | :-- |
| The erasure by user (`DELETE /api/v1/me/assistants/{org}/{slug}`) | Also erases the artifacts the installation's discussions wrote for the person, **kept or not, shared or not**, the grants on them, the grants that name the person on other people's artifacts and their first-read marks; and **every copy of a ticket's output the person holds in the organisation**, whichever assistant is asked, since a copy belongs to none (S95-11); its receipt counts them under `others` (`artifacts`, `artifact_copies`, `artifact_revisions`, `artifact_files`, `artifact_grants`, `artifact_grants_received`, `artifact_reads`). Someone **removed from the organisation** may still ask it for what they left there: everyone else is refused with the same 403, whatever exists. | Tell a person who has several assistants that the copies go with the first erasure, and what each assistant wrote with its own. Tell a person who leaves that their kept artifacts stay until they erase them, and that they need their sign-in for it: nobody else's request erases a person's artifacts, and no erasure on a departed person's behalf exists in this version. |
| The erasure by subject (`POST /api/v1/orgs/{org}/assistants/{slug}/erasure`) | Also deletes the revisions of people's artifacts written in a discussion **from its first read about the subject on** (the reads journal), kept or shared included; an artifact whose published version goes is published to nobody until its owner publishes another. An artifact that keeps earlier revisions loses its title and its layout, and is called by its name until it is written again. It also deletes the copies people hold of the outputs of the task runs that read about the subject, whoever holds them. `export` says how many (`person_artifact_revisions`), never their content. | Know that audit rows are never rewritten: those written earlier (`artifact.write`, `artifact.share` and the like) keep the artifact's name, which may hold the subject's, until the audit log's retention. The match is the discussion and the moment, not the text: a revision written before the first read stays, even if a person typed the subject's name into it. |
| The retention pass | Also erases an artifact nobody kept whose discussion no longer exists, 30 days after its last write (the state a keep undone during a deletion could leave). A store that refuses leaves it for the next pass, with a `person_artifacts.orphan_kept` log line. It also erases the copies of tickets' outputs whose owner has held no role in the organisation for 30 days (`left_copies` in its log line): nobody has read them since that day, and the ticket keeps the original. | A person whose membership ended by mistake finds their copies when they are back within the 30 days, shared with nobody: they share again. Later, they share the output again from the ticket. |
| Uninstalling an assistant | Both erasures are the installation's: once it is uninstalled they answer 404 (403 to someone removed from the organisation), as they already did for its conversations, and the artifacts people kept from it stay. | Before uninstalling, tell its people to erase what they want gone. Afterwards each of them still erases theirs one by one (`DELETE /api/v1/artifacts/{id}`, or the console's Artifacts page). |
| `artifact_heads.installation_id` (migration `5e2a8c4d9f17`) | A head remembers which assistant's discussion wrote it, so that the erasures find it once the discussion is gone. The migration fills it from the discussions that still exist. A head whose discussion was already deleted when the migration ran (only a deployment that followed `main` between these stories can hold one) has none: the erasures by user and by subject do not reach it. | Its owner sees it in `GET /api/v1/me/artifacts` and erases it with `DELETE /api/v1/artifacts/{id}`. |
| `artifact_heads.source_work_item_id`, `artifact_heads.owner_left_at` and `artifacts.source_version` (migration `8d4b2f6e1a35`) | A person who reads a ticket may share one of its outputs: they then hold a copy, whose file is under their own key in the object store. Additive; going down deletes the copies' rows, not their files. Deleting a ticket's row directly in the database deletes its copies' rows and leaves their files too. | Nothing. To undo the version, erase the copies first (`DELETE /api/v1/artifacts/{id}`), or remove their files by hand. |
| A workflow may publish an output by itself (`publish:` on a transition, S95-12; table `output_publications`, migration `5e9a3c7d1b48`) | Nothing until a workflow declares it. The orchestrator's worker then copies a published file in the object store, with the credentials it already has. | The chart's embedded store admits the orchestrator's pods. A network policy of yours in front of another store must let them in beside the API's. |

## Upgrading past 0.32.5: the release train is deprecated

([ADR 0302](adr/0302-a-deployment-is-an-approved-action-the-platform-plays-not-a-train.md).) Nothing breaks: a project that
uses a release train keeps its workflow, its policy, its `cd` connector and its trains page. A later release
[removes the train](#upgrading-past-03210-the-release-train-is-gone). What changes:

- **No shipped workflow takes a train.** `default-simple`, `full-auto`, `dev-fix`, `refactoring`,
  `dependency-upgrade` and `dev-simple` end at the merge. `advanced`, `dev-feature`, `hotfix`,
  `vulnerability-fix`, `dev-complex` and `governed-delivery` deploy with Argo CD. A project keeps the version it has
  until someone publishes the new one.
- **No `cd` connector is asked for** by these workflows. The organisation installs the plugin `gitops-argocd` once
  instead ([Deploy with Argo CD](usage.md#deploy-with-argo-cd)).
- **A project whose workflow deploys with Argo CD is not ready without that connector**: its readiness says so, and
  who installs it.
- **A workflow that ends at its merge closes its issue** in the tracker, with a comment naming the pull request. It
  stayed open before: only a delivery by a train closed it. `study`, whose decision record is merged, does it too.
- **Publishing a workflow with `via: release_train` warns** (`workflow.release_train_deprecated`).

Up to 0.32.7, the **DORA figures** and the memory's deployments read the train's releases only. A later version reads
the deployments by `gitops.sync` too: [see above](#upgrading-past-0327-a-deployment-by-argo-cd-is-recorded).

To leave a train: install `gitops-argocd` and make it available to the project; name the applications in
`delivery.gitops.apps`; on the workflow's map, take the transition off the train and fill in **Deploy with Argo CD**;
publish. What the train did and where it goes: the schedule and the windows become Argo CD **sync windows**, the canary
**Argo Rollouts**, the approval the action's own, and the rollback a decision a person takes. Let the train finish
or abort its batch first: a work item that waits in it waits for that train.

## Upgrading past 0.32.2: each project routes its own notices

([ADR 0294](adr/0294-notices-go-through-open-providers-and-each-project-routes-its-own.md).) A project that names a
channel or addresses keeps them. Five things change.

- **No channel is invented.** A Slack connector with a bot token posted to `#choregos` when neither the project nor the
  connector named a channel. It now posts nowhere, and the notice is recorded `unrouted`. Set `channel` on the
  connector, or `notify.slack_channel` on the project.
- **The organisation's events leave the projects.** An agent's monthly budget and the memory's weekly report go
  nowhere until an administrator gives them a destination (`PUT /orgs/{org}/notice-rules`). The inbox still shows the budget.
- **A message carries a title and a link.** A finding's excerpt of evidence, a rollback's reason and a
  deployment's list of work items stay in the console.
- **Notices leave from the API's pods**, no longer from the orchestrator's, within a minute or so. A network policy
  that opened Slack, Teams or the SMTP relay for the orchestrator alone must open it for the API. The organisation's
  egress list applies to the Teams webhook.
- **The connector is what sends.** `TRANIBOR_SLACK_TOKEN` or `TRANIBOR_SLACK_WEBHOOK` on the orchestrator, without a
  `notify` connector on the project, sends nothing any more: declare the connector.

## Upgrading past 0.30.1: a standing task's run is `subscriber:<email>`, and reads a restricted base only under its delegation

([ADR 0273](adr/0273-a-member-proves-their-chat-accounts-and-an-event-is-addressed-to-one-person.md) §12, S89-59.)
A run of an assistant's task that the person did not start at the door — a `schedule` window, a `poll` object,
an event posted to the task door (`trigger`) — is no longer started by `person:<email>` but by a new initiator
kind, `subscriber:<email>`: the person's standing subscription, while they were away. A click
(`POST /me/assistants/{org}/{slug}/tasks/{task}/run`, or the conversation's `run_task`) keeps `person:<email>`.
No migration rewrites anything: work items and runs opened before the upgrade keep `person:<email>`.

| What | What happens | What to do |
| :-- | :-- | :-- |
| A scheduled, polled or event-driven task run whose agent reads a **restricted** knowledge base | Served the base only while the task's standing delegation ([ADR 0137](adr/0137-a-standing-read-only-delegation.md)), named by the work item's `documents.task.delegation_id`, is that person's, for that task, and holds at the read (`assistant_delegations.check`: not revoked, not expired, the person still in the audience, the needs unchanged). Without one the run acts for nobody: its step stops at stage start with `KnowledgeRefused`, the sentence naming "a standing task or rule of `<email>`" and why, and the run's read door (`/internal/runs/{id}/knowledge`) answers 404. A task declared `delegation: none` has no delegation, so its standing runs read no restricted base any more. | For a task that must read a restricted base on its schedule, declare it `delegation: read_only` and have each subscriber agree to it (`POST /me/delegations`); otherwise run it on demand. A fan-out child follows its parent, under the same delegation. |
| The access chain, the console | `GET /runs/{id}/access` shows `subscriber:<email>` as the initiator; the console reads it as "a standing task or rule of `<email>`". | A script that matched `person:` to find a person's task runs also matches `subscriber:`. |
| A member's profile (`GET /orgs/{org}/members/{id}/profile`) | A `subscriber:<email>` run counts as that person's, beside their `person:` and `mcp:` runs: it is their work, on their subscription and budget. Task runs live in the person's personal space, which a profile never lists (ADR 0134), so the list changes only where such a run lands in a team project. | Nothing. |
| Delegated reads in production | ADR 0137 is still proposed, so whether a `subscriber` run may read under a delegation in production waits on its acceptance; the mechanism described here ships, and no switch turns it off. | Leave restricted bases out of standing tasks until your organisation has accepted ADR 0137. |

## Upgrading past 0.30.0: what the chart assumes about the cluster follows it

S87-16 ([On a managed cluster](#on-a-managed-cluster)). Rendered with the cluster's API versions, as Argo
CD and `helm install` render, the default values render what they rendered before, policies byte for
byte. What changes:

- **Kubernetes 1.29 or later.** The chart declares `kubeVersion: ">=1.29.0-0"`: Helm and Argo CD refuse
  to render it for an older cluster.
- **An offline render leaves the monitoring objects out.** `ServiceMonitor` and `PrometheusRule` (or
  `VMServiceScrape` and `VMRule`) are rendered only when the cluster serves their type. A pipeline that
  runs `helm template` without the cluster's API versions and applies the result sets
  `monitoring.skipCrdCheck: true` to keep them.
- **The ExternalSecret follows the cluster.** It is rendered at `external-secrets.io/v1` where the cluster
  serves that version; `global.externalSecrets.apiVersion: external-secrets.io/v1beta1` keeps the former.
- **The door's ingress-nginx annotations moved** from the default of `global.outposts.door.annotations` to
  `global.outposts.door.ingressController: ingress-nginx`. An installation that added keys to the map
  renders the same annotations; one that removed the two (`key: null`) for another controller now sets
  `ingressController: ""`, or carries them again, unread by its controller.

## Upgrading past 0.30.0: a deployment on Tekton runs its agent steps isolated

A deployment on `tekton` with `global.runner.agentIsolation: container` (the default) had every run refused
(`agent_isolation_unavailable`): Tekton could not start the agent's container. The agent stage's Task now carries
it as a sidecar, inline in each PipelineRun (S87-05), and the chart also renders a second executor for `tekton`
under `container`, `tranibor-orchestrator.runner.customImageExecutor`, for a run Tekton could not isolate
(S87-02; with this version, none).

| What | What happens | What to do |
| :-- | :-- | :-- |
| A deployment on `tekton` under `container` | Its runs start as PipelineRuns whose agent stage has two containers: the runner's step requests `tranibor-orchestrator.runner.ownResources` (250m and 512Mi by default) and the agent's sidecar the run's requests, so a namespace quota sees more requested per run, and a LimitRange judges each container. `/readiness` says `agent-isolation` is done. Tekton Chains signs the PipelineRun as before. Not yet run on a cluster (S87-06). | Check the runner namespace's quota and LimitRange. Keep `await-sidecar-readiness` at its default (`"true"`). |
| A deployment on `tekton` under `process` | Unchanged: no sidecar, every run on Tekton (in staging and prod only with `acceptUnisolatedAgent`). | Nothing; or switch to `container` to isolate the agent. |
| The `Pipeline` `choregos-agent` (a name the rename to tranibor kept) or a Task copied from the `tranibor-agent-stage-task` ConfigMap (`choregos-agent-stage` before 0.30.0) in a runner namespace | No longer run: the PipelineRun carries its own. The chart no longer publishes the `tranibor-agent-stage-task` ConfigMap (`tranibor-tools.publishTask` is gone), and the template no longer ships `tekton/pipeline-agent.yaml` nor `tekton/agent-stage.yaml`. | Delete them from the namespaces. Keep the catalogue's `git-clone` Task there. |
| A `runtime` connector of type `tekton` whose configuration names `pipeline` | Ignored: there is no Pipeline to name. | Remove the field when next editing the connector. |
| The `tranibor-tools` sidecar the reference Task carried | Gone: the runner serves `localhost:7777` itself, as on every other executor. | Nothing. |

## Upgrading past 0.30.0: a Container Apps job runs the agent in its own container

A deployment on `aca` with `global.runner.agentIsolation: container` (the default) had every run refused
(`agent_isolation_unavailable`). Measured on a real subscription (S87-07): the containers of a job's replica
share loopback and an `EmptyDir`, each has its own process namespace, and an execution ends only once every
container has ended. The job now carries the agent's container beside the runner's (S87-08):

| What | What happens | What to do |
| :-- | :-- | :-- |
| A deployment on `aca` under `container` | Each job has two containers: `runner` (0.5 vCPU, 1Gi, the run's secrets) and `agent` (the step's resources, `launcher --until-file /exchange/.runner-done`, no secret), sharing a `workspace` and an `exchange` `EmptyDir`. The runner writes its exit code to the done file and the launcher ends with it: a launcher that kept serving held the execution open until its timeout, then reported it `Failed`. | Run a runner image that carries `launcher --until-file` (the release after 0.29.4); an older image's launcher refuses the option and the run fails at once. |
| The agent's uid on `aca` | The image's own `USER`, the same as the runner's (1000): Container Apps has no `securityContext`. What keeps the run's credentials from the agent is its own process namespace and a container given no secret; a file the runner leaves in `/workspace` or `/exchange` is writable by the agent, as on the other executors through the shared group. | Nothing; an agent image with its own `USER` gives it another uid. |
| A deployment on `aca` under `process` | Unchanged: one container (in staging and prod only with `acceptUnisolatedAgent`). | Nothing; or switch to `container`. |

## Upgrading to 0.34.0: the chart reads only its own keys (ADR 0226, R6)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R6.) The window that
"Upgrading to 0.30.0: the chart takes the name tranibor" below kept open from 0.30.0 to 0.33.x closes: the
chart no longer reads its former values keys, and no longer renders the API's former Service.

| What | Up to 0.33.x | From 0.34.0 |
| :-- | :-- | :-- |
| The values keys `choregos-api`, `choregos-web`, `choregos-orchestrator`, `choregos-tools`, `choregos-postgresql`, `choregos-temporal`, `choregos-litellm`, `choregos-ecphoria`, `choregos-laya`, `choregos-websearch`, `choregos-objectstore`, `choregos-keycloak` | Read beside `tranibor-<component>`, a setting under both names refused | **Refused**: a values file or a `--set` that still sets one fails to render, `choregos-api is no longer read: it is the former name of tranibor-api … Move its settings under tranibor-api`. Helm would otherwise ignore the key without a word and drop its settings. The web search's switch is read from `tranibor-websearch.enabled` only |
| The Service `choregos-api` | Rendered beside `tranibor-api`, on the same pods, for the runs in flight | **Not rendered**: `helm upgrade` (or a sync that prunes) deletes it. A `global.internalApiUrl` that names it (`http://choregos-api:8000`, `http://choregos-api.<ns>.svc…`) fails to render and names `tranibor-api` |
| The egress proxy's default `TRANIBOR_EGRESS_API_URL` outside the chart | `http://choregos-api:8000/api/v1` | `http://tranibor-api:8000/api/v1` (the chart always set it from `global.internalApiUrl`) |

**Before you upgrade:**

1. Rename every top-level `choregos-<component>:` of your values files to `tranibor-<component>:`, and
   every `--set choregos-<component>.` to `--set tranibor-<component>.`, wherever they are written: the
   values files, an Argo CD Application's `helm.values` and `helm.parameters`, a script, a CI job.
   `grep -rnE '(^|--set[= ]?)choregos-[a-z]+' <your values and scripts>` finds them. `helm template`
   with your values tells you before the upgrade does.
2. Move whatever of yours still names the Service `choregos-api` to `tranibor-api`: a
   `global.internalApiUrl`, a relay's API address, a NetworkPolicy, an Ingress or a route, a monitoring
   rule.
3. Let the runs started before your upgrade to 0.30.0 end: they were given `http://choregos-api:8000` and
   call back there until they end, a suspended sandbox perhaps days later; from 0.34.0 that call finds
   no Service and the run fails. `kubectl get pods -A -l choregos/sandbox=true
   --sort-by=.metadata.creationTimestamp` lists the run pods oldest first. A run started on 0.30.0 or
   later was given `tranibor-api` and is not concerned.

**What keeps its name.** This round does not move what "Upgrading to 0.30.0: the chart takes the name
tranibor" keeps for other reasons (its table "What keeps the former name, and why"): the outpost's
StatefulSet and its claims, the default Secret names (stored state, ADR 0226 §6), the objects and labels
of round R9b, the alerts and the dashboards' uids. The workers still carry their queue under both label
names: a policy of yours may select the former one, and its removal will be announced in its own
upgrade notes.

## Upgrading to 0.34.0: the commands and files answer only to tranibor (ADR 0226, R5)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R5.) 0.34.0 closes the
window that "Upgrading to 0.30.0: the commands and files take the name tranibor" below opened: the former
names of the commands and of the CLI's files are no longer released, installed, served or read. **Before
upgrading**, move every script, runbook, Job, unit and repository off them; the table says what each now does.

| What | Since 0.34.0 | What to do before upgrading |
| :-- | :-- | :-- |
| The CLI's files under `choregos-<platform>` | No longer attached to the GitHub release (with their cosign bundles) nor listed in `SHA256SUMS`, which gives each digest once; the instance's `/downloads/cli/` answers a 404 that names the files it holds | A script that downloads a binary by name asks for `tranibor-<platform>` |
| The install scripts (`/cli/install.sh`, `/cli/install.ps1`) | They install `tranibor` alone: no link under the former name beside it on Linux and macOS, no `.cmd` on Windows, and the former default folder is no longer cleaned up. An instance released before 0.30.0 (`--url`, `TRANIBOR_URL`), whose manifest lists only the former file names, is refused: "has no binary for …" | Type `tranibor`. Delete the link or `.cmd` an earlier install left beside it (it still points at `tranibor` until you do), and the former folder if it is still on your `PATH` |
| `tranibor self update` | Refuses a manifest that names the platform's file under the former name (an instance released before 0.30.0), and replaces nothing | Upgrade the instance first |
| The images' commands, and the CLI package's entry point | The former names (`choregos-admin`, `-api`, `-orchestrator`, `-runner`, `-outpost`, `-tools`, and the CLI's `choregos`) are no longer installed: a call to one is `command not found`. The images start the `tranibor-*` commands, as since 0.30.0 | A runbook, a Job, a pipeline step or a systemd unit moves to `tranibor-admin`, `tranibor-runner`, `tranibor-outpost`…; a person types `tranibor` |
| The CLI's former profile, `~/.config/choregos/config.json` | Never read: a CLI with only that file is not signed in, and says so once on stderr | Run `tranibor login` (it writes `~/.config/tranibor/config.json`), then delete the former file, which holds a token |
| A repository's former directory (its `workflow.yaml`, `policy.yaml`) | Never read: `tranibor workflow validate`, `show` and `push` without a path, in a repository that has only the former file, stop with the move to make | `git mv .choregos .tranibor` and commit, or name the file. The policies' `deny_paths` still keep agents out of the former directory (round R9a decides when that goes) |

**Unchanged by this round**: the directory a run's workspace uses between the runner and the agent (R9a);
the API image's former CLI directory, a link to `/opt/tranibor/cli/` (R9b); the investment-research
plugin's former command (R9c); every stored name ADR 0226 §6 keeps (Secret names, the outpost
StatefulSet, the outpost protocol's `typ` and `Upgrade` values).

## Upgrading to 0.34.0: the run workspace and the stage results answer to tranibor only (ADR 0226, R9a)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R9a.) The window the
0.30.0 section below opened is closed: the runner lays down and reads the step's files under `.tranibor/` only,
and the stage documents an agent, a job or a caller sends carry `tranibor/<Name>/v1` only. Under the former
name, `.choregos/` is a folder of the repository like any other.

| What | From 0.34.0 | What to do before upgrading |
| :-- | :-- | :-- |
| What the runner lays down for an agent or a job to read: `task.md`, `context.md`, `allowed_paths.txt`, `fields.json`, `inputs/` | Written under `.tranibor/` only: no copy under `.choregos/` | Rebuild an agent or a job image that reads `.choregos/` (an agent SDK or a job image before 0.30.0): it finds no task, and its step fails |
| What the agent or the job writes: `result.json`, `job.json`, `outputs/` | Read under `.tranibor/` only. A result left only at `.choregos/result.json` is missing: the agent is asked to repair it, told that `.choregos/result.json` is not read and where to write it. A deliverable in `.choregos/outputs/` is not collected | The same |
| The runner's own files: the journal, the agent's session | A journal or a session a runner of 0.29 left under `.choregos/` is no longer taken over: a run waiting on a person since before 0.30.0 starts a fresh session and journal when it resumes | Let such runs finish on 0.33.x first, or accept the fresh start |
| `.choregos/` in a step's workspace | A repository path: judged by the scope and the policy, committed when changed, brought back from a hosted container under the same rules | Nothing |
| The guard rails, the scope check, Claude Code's scope hook, the hosted workspace | Only `.tranibor/` is the runner's. Under the presets' and the contract's default policy, `.choregos/**` stays in `scope.deny_paths`: an agent's write there (an old SDK's `.choregos/result.json` included) is refused, not committed | A policy that lists its own `deny_paths` and wants the same keeps `.choregos/**` in its list |
| The agent SDK (`tranibor-agent-sdk`, the release that ships with 0.34.0) | Reads and writes `.tranibor/` only, the result with `tranibor/StageResult/v1` only: it needs a runner of 0.30.0 or later | Nothing for a platform of 0.30.0 or later |
| The shipped job images (`tranibor-procurement`, `choregos-quant`) | `.tranibor/` only | Nothing |
| The `schema` of `StageInput`, `StageResult`, `ContextPack` and the demo history document | Their JSON Schemas (`packages/contracts`) name `tranibor/<Name>/v1` only. The runner refuses a result that writes `choregos/StageResult/v1` and sends it back to the agent, as does the MCP tool `validate_result`; `POST /projects/{id}/demo-history` refuses `choregos/DemoHistory/v1` (`422`) | An agent that writes its result itself writes `tranibor/StageResult/v1`, or leaves `schema` out. A demo history file says `tranibor/DemoHistory/v1` |
| A document stored before 0.30.0: a run's input, result or context pack in the database, a stage input or result in a Temporal history | Still read as it was written, with its `choregos/<Name>/v1`, and never rewritten: the internal contracts' models (`StageInput`, `StageResult`, `ContextPack`) are what Temporal's data converter and the internal API deserialise them with, so a replay stays deterministic (ADR 0008; `tranibor_contracts.recorded.FORMER_STAGE_SCHEMAS`) | Nothing |
| The write scope of a `workspace: read` run recorded before 0.30.0 (`.choregos/outputs/**` in `runs.allowed_paths`) | Still recognised as read-only: stored state (ADR 0226 §6), and forgetting it would let the policy's automatic grant widen such a run's scope | Nothing |

## Upgrading to 0.34.0: what the product shows, posts and loads no longer reads the former name (ADR 0226, R9c)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R9c.) 0.30.0 gave each name the
platform shows to a person or exchanges with a tracker, a chat tool, a plugin or an event subscriber its
`tranibor` twin, and read and posted the former one beside it for two minors (the 0.30.0 R9c table below). 0.34.0
closes that window: the former names below are **neither read nor written**. Upgrade from 0.33.x (a database at
0.29.x or earlier first goes through 0.30.x to 0.33.x), and do the third column **before** upgrading.

| Family | What 0.34.0 no longer does | Before upgrading |
| :-- | :-- | :-- |
| The A2A metadata block `metadata.choregos` | The task, its artefacts and a push configuration carry `metadata.tranibor` only; a message's `metadata.choregos.skill` is not read (the door answers as if no skill were named); `tranibor a2a` and a remote A2A step read and send `metadata.tranibor` only. | Make your A2A clients read `metadata.tranibor` and name the skill in `metadata.skill` or `metadata.tranibor.skill`. A remote A2A step aimed at a Tranibor before 0.30.0 no longer names its skill: upgrade that platform first. |
| The tracker command `/choregos <verb>` | Plain text on GitHub, GitLab, Jira and Azure Boards: no decision, no control. | Type `/tranibor <verb>`, and update the comment templates and bots that post the former. |
| Tracker state labels `choregos:<state>` (GitLab `choregos::<state>`) | Not the platform's state any more: nothing reads them and nothing writes them, and GitHub's state change no longer drops every label under that prefix. One former form is still **removed**, never added: on each state change the former form of the previous state's label and of the new one (`choregos:<previous>`, `choregos:<state>`), and a previous label a workflow still declares under the former prefix. An issue last moved before 0.30.0 still carries its state as `choregos:<state>`, and removing a label is harmless, while leaving it would show two states on the issue. | Rename the `choregos:` labels your own workflows declare to `tranibor:`; move tracker filters and automations to `tranibor:`. |
| `source:choregos` on an issue the platform files | Only `source:tranibor` is written. | Move saved searches and automations to `source:tranibor`. |
| Check runs `choregos/scope`, `choregos/evidence` (GitHub) and commit statuses of genre `choregos` (Azure Repos) | Only `tranibor/scope`, `tranibor/evidence` (genre `tranibor`) are posted. A branch protection or branch policy that still requires the former names **blocks every pull request**. | Make branch protections and policies require `tranibor/scope` and `tranibor/evidence`. |
| Slack buttons' `action_id` `choregos:<action>` | Not the platform's (`wire.chat_action_name` answers none). | A Slack app of yours that handles the buttons reads `tranibor:`. |
| Event types `choregos.<object>.<event>` and the source `/choregos/api` | The migration `adb964c7b22c` rewrites the type of every `events` row written before 0.30.0 to its `tranibor.` name, once (idempotent; the audit log is not touched), so no query matches the former spelling any more. A notification, a stored event or an extension's declared type under `choregos.` is **refused** like any type outside the pattern `^tranibor(\.[a-z][a-z0-9_]*)+$`, and an eval case whose `security_event` names a `choregos.` type fails, naming the new type, rather than counting zero. | Make a subscriber that compares the type (an SSE listener named after it, a filter) compare `tranibor.*`; rename the `choregos.` types an extension of yours declares and an eval case names. |
| Python entry-point groups `choregos.plugins`, `choregos.migrations`, `choregos.procedures` | Not loaded. A package that registers a name under a former group only is **refused by name**: the API, the worker and the migrations (`python -m tranibor_api.migrate`) stop with a message that names the package, the former group and the group to register under, rather than start without it. A package registered under both loads once, from `tranibor.*`. | Register your plugins (`graalsystems/tranibor-agents`, an in-house extension) under `tranibor.plugins`, `tranibor.migrations`, `tranibor.procedures`, and reinstall them. |
| The console's browser storage `choregos.*` | The head script no longer moves the keys: a browser that has not opened the console since before 0.30.0 starts from the defaults (theme, sidebar, organisation; a workflow draft kept under the former key is not shown). The former keys stay in the browser, unread. | Nothing; a person who kept a draft in such a browser opens the console on 0.33.x once first. |
| The embedded assistant's `postMessage` source `"choregos.assistant"` and the popup's `choregos.embed.signed-in` | Each event is posted **once**, with `source: "tranibor.assistant"`; the frame takes only `tranibor.embed.signed-in` from the sign-in popup. | Make the host page check `event.data.source === "tranibor.assistant"`. |
| `tranibor outposts token`'s mention of `choregos-outpost` | The CLI prints `tranibor-outpost enrol` only. | Nothing: an outpost image of 0.30.0 or later has the command. |
| The Claude Code plugin and its marketplace, `choregos@choregos` | The marketplace and the plugin are named `tranibor` (`tranibor@tranibor`), its MCP server `tranibor` and its skill `tranibor`. An install under the former name stops updating. | Re-install it (below). |

**Re-installing the Claude Code plugin.** In Claude Code, run:

```text
/plugin uninstall choregos@choregos
/plugin marketplace remove choregos
/plugin marketplace add graalsystems/tranibor
/plugin install tranibor@tranibor
```

Claude Code asks again for the MCP URL and the token (they were stored under the former plugin's name). A
permission rule that names the former server's tools (`mcp__plugin_choregos_choregos__…`) names
`mcp__plugin_tranibor_tranibor__…` from now on.

**The investment-research job command answers only to `tranibor-quant`**: the core ships the plugin's
0.1.8 offline (`plugins/offline/investment-research-0.1.8.tar.gz`, `apiVersion: tranibor/v1`), whose
template runs `command: [tranibor-quant, …]`, and the job image no longer installs `choregos-quant`. A
workflow a project published before 0.30.0 still runs `choregos-quant` and fails with "not found": publish a
new version of it with the three job commands set to `tranibor-quant` (`PUT /projects/{id}/workflows/campaign`),
or from the plugin's template.

**What keeps its former name, and why**: the local demo's administrator `admin@choregos.local`, the Slack notifier's default channel `#choregos`,
the audit chain's `choregos.audit/1` and the A2A task ids' namespace keep theirs for the reasons the 0.30.0 R9c
notes give (stored state, or an input to a hash).

## Upgrading to 0.34.0: the former Python package names and environment variables are gone (ADR 0176, R2 and R4)

([ADR 0176](adr/0176-the-core-is-named-tranibor.md), rounds R2 and R4.) The import aliases `choregos_<x>`
and the adoption of the `CHOREGOS_*` variables were kept for a deprecation window while the enterprise
edition and the plugins moved; they have, and 0.34.0 removes both. A process imports `tranibor_<x>` and
reads `TRANIBOR_*`, and nothing else.

| What | No longer, from 0.34.0 | What to do before upgrading |
| :-- | :-- | :-- |
| The import names `choregos_<x>` (`choregos_api`, `choregos_core`…) and the distributions `choregos-<x>` | Not released (the release's wheels are the `tranibor-*` ones only), not installed in the API image (nor in an image built FROM it), and `import choregos_api` fails with `ModuleNotFoundError`; `python -m choregos_<x>.<module>` fails the same way | Import `tranibor_<x>` (`grep -rnE 'choregos_(api\|core\|contracts\|adapters\|runner\|tools_mcp\|playbooks\|cli\|orchestrator\|agent_sdk\|outpost)\b'` finds what is left), run `python -m tranibor_<x>.<module>`, and install the `tranibor-*` wheels only <!-- compat-ok --> |
| A variable set under its former name, `CHOREGOS_<NAME>`, in a values file, a `.env`, a compose file, an image's `ENV` | Not read: from 0.27.17 to 0.33.x each was adopted as `TRANIBOR_<NAME>` when a process started; now its value reaches no setting, which keeps its default. A process that finds one says so once at start-up (logger `tranibor.env`: `… is no longer read since 0.34.0 (ADR 0176 R4): set TRANIBOR_<NAME> instead`) and changes nothing. A Kubernetes service link (a Service named `choregos-*`) is not reported | On 0.33.x, look in the logs of the API, the workers, the runners and the outposts for `is deprecated: set TRANIBOR_`: each line names a variable still set under its former name. Rename each one, `global.extraEnv` entries included: the chart still renders an entry under the name it was written with, and no process reads the former one any more |
| What the platform hands another process: a run's runner and job (`TRANIBOR_RUN_ID`, `TRANIBOR_API_URL`, `TRANIBOR_RUN_TOKEN`, `TRANIBOR_WORKSPACE`, `TRANIBOR_PROJECT`, `TRANIBOR_WORK_ITEM`…), an agent written in code (`TRANIBOR_MAX_TURNS`), a hosted agent's container (`TRANIBOR_MCP_URL`…), a plugin server's Secret (`TRANIBOR_SERVER_TOKEN`, `TRANIBOR_INSTANCE_NAME`) | Given under the `TRANIBOR_*` name only, by every executor (`k8s_job`, `agent_sandbox`, `tekton`, `aca`, `local_docker`); the former twin of each is no longer written | A job command, an agent image or a plugin server image of yours that reads a former name reads the `TRANIBOR_*` one ([plugins](plugins.md#what-the-server-must-do)): a plugin server that reads only the former token name refuses to start |
| The install scripts (`/cli/install.sh`, `/cli/install.ps1`) | Read `TRANIBOR_INSTALL_PREFIX`, `TRANIBOR_URL` and `TRANIBOR_INSTALL_DIR` only | A script that sets one of them under its former prefix sets the `TRANIBOR_*` name |
| The gateway's span callback, the console's image build | The callback reads `TRANIBOR_CONTEXT_API_URL` only (the chart sets it); `docker/web.Dockerfile` takes the build argument `TRANIBOR_API_URL` only | A build that passes the API's address under its former name passes `TRANIBOR_API_URL` |

**What stays, on purpose.** The former prefix is still the platform's where a name is refused: a hosted
agent version's `env`, a plugin server's configuration and fake variables, and the in-process server
registry refuse `CHOREGOS_*` as they refuse `TRANIBOR_*`, since an image built on an earlier SDK may still
read it. The runner keeps every former run variable out of the agent's, the checks' and the jobs'
environment: a worker of 0.33.x, during the rolling upgrade, still hands the runner each credential under
both names. Not in this change: the chart's own handling of a former name in `global.extraEnv` (ADR 0226,
R9b), the workspace's name `choregos-workspace`, and the console scripts' former names (ADR 0226, R5).

## Upgrading to 0.34.0: the names the chart and the code share have one name (ADR 0226, R9b)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R9b.) The window that
0.30.0 opened closes: what the chart, the platform's code and provisioning named under both names is
named, written and read under `tranibor` alone. Where an operator could be surprised, the former name is
**refused** at render time or by the API, with the name to write, rather than ignored.

| What | Since 0.34.0 | Before upgrading |
| :-- | :-- | :-- |
| The runners' ServiceAccount | `tranibor-runner` alone, rendered by the chart and by provisioning. The `k8s_job` and `tekton` executors name it (or the account the deployment configured) without asking the namespace: the lookup, its five-minute memory of the former answer and the Role's `get` on service accounts are gone, and `choregos-runner` is neither rendered nor named | Provision every project again on 0.33.x (any change of its policy or connectors does it), so each runners namespace has `tranibor-runner`; a namespace whose runners' account you manage by hand gets a `tranibor-runner`, with the same pull secrets and annotations |
| The warm pool | The SandboxTemplate and SandboxWarmPool `tranibor-runner` alone. The former pair is no longer rendered, nor `runner.sandbox.formerPool` read (`false` still renders; `true` is refused). A runtime connector whose `warm_pool` is `choregos-runner` is refused (`start`, and the readiness page), with the name to write | Wait until `kubectl -n <ns> get sandboxclaims -o jsonpath='{.items[*].spec.warmPoolRef.name}'` lists no `choregos-runner`: a sandbox suspended in the former pool does not resume after the upgrade. Clear or rename a connector's `warm_pool: choregos-runner` |
| The egress proxy | The Service `tranibor-egress` alone, in the release namespace and in every project's; provisioning's proxy pods are labelled `app.kubernetes.io/name: tranibor-egress` (its policy `tranibor-egress-out` selects them, which it did not do while they carried the former value). The default `tranibor-orchestrator.runner.egressProxy` is `http://tranibor-egress.{namespace}.svc:3128`; a value that names `choregos-egress` is refused | Provision every project again on 0.33.x, and set `runner.egressProxy` to the new address if you had set it. Provisioning on 0.34.0 changes the selector of each project's `tranibor-egress` Deployment, which Kubernetes does not change in place: delete that Deployment before the sync, or sync with `Replace=true` |
| The pods' `app.kubernetes.io/name` and `app.kubernetes.io/part-of` | `tranibor-api`, `tranibor-orchestrator`, `tranibor-web`, `tranibor-egress`…, `part-of: tranibor`, the only values: `global.labelValues` is gone (`tranibor` still renders, any other value is refused). The chart's policies, the plugin servers' policies, a platform change's selectors and the ServiceMonitor select the new value alone. The runners' pods are `app.kubernetes.io/name: tranibor-runner`, written by the code | On 0.33.x, move your NetworkPolicies, Cilium policies, log and metric queries to the `tranibor-*` values (or to `app.kubernetes.io/component`), then set `global.labelValues: tranibor` and let the pods roll: upgraded from the former values, the previous release's pods are outside the new policies while they are replaced (the embedded PostgreSQL and Temporal refuse them for that minute). A deployment that already runs with `tranibor` has nothing to do |
| The runners' policies | The chart holds run pods by `tranibor/sandbox: "true"`, which every run pod has carried since 0.30.0, rather than by name: a run started by 0.33.x, still running across the upgrade, carries the former name and stays held by `tranibor-runner-egress` and out of `tranibor-allow-platform` | Nothing |
| The run's labels | `tranibor/sandbox` and `tranibor/run-id` on a run pod, `tranibor/queued` on a queued run's Secret, `tranibor/assigned-at` on a claim: written and read under these keys alone. The executor selects Jobs, pods and claims by `tranibor/run-id`. A worker of 0.34.0 deletes the former `choregos/queued` and `choregos/assigned-at` where it changes the new key, so a 0.33.x worker still running during the rolling upgrade, which read the former key first, does not read a stale value | Move a run-pod policy of yours to `tranibor/sandbox: "true"` |
| The variables | An entry `CHOREGOS_X` of `global.extraEnv` (or of the door's `extraEnv`) is refused at render time, with `TRANIBOR_X`: the processes no longer read the former names (ADR 0176 R4 closes in the same release) | Rename your `extraEnv` entries to `TRANIBOR_*` |
| The mount paths | The chart's files under `/etc/tranibor/` only: the second, read-only mount under `/etc/choregos/` is gone, and a value that names a path under `/etc/choregos/` is refused at render time | Move a plugin source's `key:`, or a variable of yours, from `/etc/choregos/…` to `/etc/tranibor/…` |
| The CLI in the API image | `/opt/tranibor/cli/` only: the link `/opt/choregos/cli` and the API's fallback to it are gone | A `TRANIBOR_CLI_DIR` or a volume that names `/opt/choregos/cli` moves to `/opt/tranibor/cli` |
| The Kyverno exception | The chart's PolicyException `tranibor-buildkitd` names `tranibor-pod-security` alone | Delete the former `choregos-*` ClusterPolicies (the list in the 0.30.0 notes below): left installed, `choregos-pod-security` refuses the builder, which no exception covers any more |
| The metrics | Each series under its `tranibor_*` name alone: the `choregos_*` twins are no longer served | Move your dashboards, recording rules and alerts to `tranibor_*`; the history before 0.30.0 stays under `choregos_*` in your time-series database |

**What this round keeps, and why**: the ServiceAccount `choregos-orchestrator` the workers run as and the
executor's binding to it (beside `tranibor-orchestrator`), the alerts and their rule group, the dashboards'
uids and the default namespaces of external dependencies and of the platform, which the R9b table of 0.30.0
below lists as kept, move in a later release, announced in its notes. The labels of the Jobs, Secrets,
PipelineRuns and claims (`choregos/run-id`, `choregos/project`, `choregos/work-item`) are round R7's, and
the workers' `choregos/queue` round R6's: each leaves in its own change.

## Upgrading to 0.34.0: the wire names are tranibor only (ADR 0226, R7)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R7.) The window that 0.30.0
opened (see "Upgrading to 0.30.0: the wire names take the name tranibor" below) closes: the platform no longer
reads, writes or sends twice the former wire names. Upgrade from 0.30.x to 0.33.x, never from an earlier release:
every object those releases wrote already carries the new names.

| Family | No longer read | No longer written or sent | Do before upgrading |
| :-- | :-- | :-- | :-- |
| HTTP headers `X-Choregos-*` | A webhook, a trigger, an assistant task event, the egress report, the embed frame and the run's tool and output routes read `X-Tranibor-<Name>` only: a sender of `X-Choregos-Secret` (or `-Token`, `-Signature`) alone gets `401`. | The A2A push notifications, the assistant task webhook deliveries, a plugin server's `User-Token`, a tracker delivery relayed to a plugin's tracker server (relayed as received), the API's `Digest`, `Theme` and `Host-Org` response headers, the egress proxy's report and the tool client's calls carry `X-Tranibor-*` only. | Every sender you configured sends `X-Tranibor-*`; every receiver of a signed delivery checks `X-Tranibor-Signature`. |
| Tool access key `x-choregos-access` | An extension's tool that still declares it is **refused** when the run's tools are listed (`500 Plugin tool refused`, naming `x-tranibor-access`), rather than taken for a `write`. | `getRunTools` lists `x-tranibor-access` only. | Declare `x-tranibor-access`. |
| `apiVersion: choregos/v1` | Refused on a document a person sends: a workflow or a policy through the API or the CLI, a template uploaded to the API, a knowledge manifest. A workflow published again as its template or plugin ships it (`source: template`, `plugin` or `catalogue`) is read as shipped. **Still read**, as `tranibor/v1`, where it cannot be rewritten: a workflow or a policy the platform stored (a work item pins a workflow's digest, which ignores the name), a running workflow's definition in its Temporal history (replays stay deterministic), and the documents of a plugin's archive or a template's folder (the content plugins the core ships offline were signed under it), including a published plugin index. | Nothing writes it. | Rewrite your manifests, workflows and policies to `tranibor/v1`. |
| Identity provider groups `choregos:<org>:<group>` | **Still read**: the chart's embedded identity provider imports its realm's groups under that prefix, once, and a realm already imported keeps them (rename them: [Upgrading past 0.34.4](#upgrading-past-0344-the-embedded-identity-providers-groups-take-the-name-tranibor)). | The SAML sign-in, the development sign-in and the organisation's own groups emit `tranibor:<org>:<group>` only. | An edition's group mapper reads `tranibor:<org>:<group>`. |
| Cookies `choregos_*` | A browser holding only a former cookie is not moved: a former session is signed out once, a handshake begun before the upgrade starts again, and the console's `choregos_org` no longer picks a theme. | Nothing sets or clears a former cookie. | Nothing: 0.30.x to 0.33.x moved every browser that came by. |
| Tracker markers `choregos:*` | A status comment, a description block or a firewall rule written under the former marker is no longer found: an item whose status comment still carries it (one nobody touched since 0.29) gets a new one once. | A plugin's tracker server is handed `tranibor:status`: an item whose note still carries the former marker gets a new note once. | Nothing. |
| Labels `choregos/run-id`, `choregos/project`, `choregos/work-item`, `choregos/sha`, `choregos.dev/*` | The executors select Jobs, pods and sandbox claims on `tranibor/run-id`; the Tekton connector finds a commit's PipelineRuns by `tranibor/sha` and maps `tranibor/project`, `tranibor/work-item`, `tranibor/run-id` only. | The Jobs, Secrets, PipelineRuns, sandbox claims, ACA tags, GitOps manifests (namespaces, quotas, Argo CD applications, the kustomization's `commonLabels`) and plugin servers' objects carry the new family only (plugin servers' pods roll once). **Kept**: the egress proxy Deployment's selector, and its pods' labels, keep the `choregos/project` key they were created with in 0.30 and 0.31, because a selector cannot change. The runner pod's own labels and the sandbox's queue labels are round R9b's. | Move policies, network policies and dashboards that select on the former family; label your PipelineRuns `tranibor/sha`. A project namespace provisioned before 0.30.0 and never provisioned again carries only `choregos/project`: the Kyverno policies of `infra/policies/` still accept either key, a policy of yours may not. |
| The A2A extension URI, the problem types, the web fetch | The CLI reads the skill-fields extension under `https://tranibor.dev/a2a/extensions/skill-fields/v1` only. | The agent card announces the new URI only; every problem type is `https://tranibor.dev/problems/…` (the three left under the former base, `no-cli-bundled`, `cli-bundle-unusable` and `egress-required`, move too); the web fetch sends `User-Agent: Tranibor/<version> (+contact)` and the knowledge crawler `TraniborKnowledge/1.0`, and `robots.txt` is read for the new tokens only. | Compare problem types and the extension URI by the new names; a `robots.txt` that keys on the former tokens applies no more. |

## Upgrading to 0.30.0: the commands and files take the name tranibor (ADR 0226, R5)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R5.) The commands a person
or a script types, and the files the CLI and a repository keep, are named `tranibor`. Each former name keeps
working for the window of ADR 0226 §1: it is read (or still installed, or still served) for two minor
versions from the release that ships this change, and removed in the minor after, in a PR of its own. This
change ships in 0.30.0: the former names work through 0.31.x and go in 0.32.0. Nothing an installation, a script or a repository does today stops
working on upgrade.

| What | From this release | The former name, for the window | What to do |
| :-- | :-- | :-- | :-- |
| The native CLI's files (release assets, the API image's `/opt/tranibor/cli/`, the manifest) | `tranibor-<platform>`: `tranibor-linux-x86_64`, `-linux-arm64`, `-macos-arm64`, `-macos-x86_64`, `-windows-x86_64.exe`; the manifest lists these names | The GitHub release also attaches each file under `choregos-<platform>` (the same bytes, with its cosign bundle), `SHA256SUMS` gives each digest under both names, and the instance serves `/downloads/cli/choregos-<platform>` as the same file | A script that downloads a binary by name moves to `tranibor-<platform>` |
| The command the install scripts put on the PATH (`/cli/install.sh`, `/cli/install.ps1`) | `tranibor` (`~/.local/bin/tranibor`; on Windows `%LOCALAPPDATA%\Programs\tranibor\tranibor.exe`) | `choregos` beside it: a link to `tranibor` (a `choregos.cmd` on Windows), which replaces the binary an earlier install left; on Windows the `choregos.exe` of the former default folder is removed, so `choregos` finds the new binary | Run the install script again, or `choregos self update` (it replaces the binary it runs from, whatever its name). Type `tranibor` from now on |
| `self update` | Accepts the instance's file under either name | An instance released before this change lists `choregos-<platform>` and still updates the CLI | Nothing |
| The images' commands | `tranibor-admin`, `tranibor-api`, `tranibor-orchestrator`, `tranibor-runner`, `tranibor-outpost`, `tranibor-tools`; the images start the new ones (the runner's and the outpost's entrypoints, the tools sidecar's command) | `choregos-admin`, `choregos-api`, `choregos-orchestrator`, `choregos-runner`, `choregos-outpost`, `choregos-tools`, installed beside them on the same functions (the runner image links both names into `/usr/local/bin`) | A runbook, a Job or a pipeline that runs `choregos-admin …` or `choregos-runner run` moves to the new name |
| The CLI's profile | `~/.config/tranibor/config.json`; `tranibor login` writes it | `~/.config/choregos/config.json` is read when the new file is absent and `TRANIBOR_CONFIG` names no other file; it is never written again | Nothing: the next `tranibor login` writes the new file. Delete the former one once you have signed in again, as it holds a token |
| The workflow a repository declares | `.tranibor/workflow.yaml` (and `.tranibor/policy.yaml`); `tranibor workflow validate`, `show` and `push` read it when no path is given, and a template's scaffold pull request writes `.tranibor/` | `.choregos/workflow.yaml` is read when the repository has no `.tranibor/workflow.yaml` | Move the files with `git mv .choregos .tranibor` when convenient. The policy presets and the templates' policies deny agents both `.tranibor/**` and `.choregos/**` |
| The version check's state, the native CLI's unpacked files | `~/.cache/tranibor/` | The former `~/.cache/choregos/` is no longer read: the next command checks the instance's version once more, and the binary unpacks itself once more | Delete `~/.cache/choregos/` if you like |

**Not in this round** (they keep their former names, each to move in a later round of ADR 0226 with its own
window): the directory a run's workspace uses between the runner and the agent or the job (it moves in R9a,
"the run workspace and the stage results" below); the chart and the objects it renders (R6, the next section); the headers, manifests' `apiVersion`, labels, groups and cookies (R7); the documentation's pages (R8).

## Upgrading to 0.30.0: the chart takes the name tranibor (ADR 0226, R6)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R6.) The chart, its
subcharts, the objects it renders and its values keys take the name `tranibor`. The former names are
read for a window of **two minor versions** from this release (0.30.x and 0.31.x), then go in 0.32.0.
What holds data keeps its name, and so do the Secret names the chart defaults to.

**The chart's address.** The directories are `charts/tranibor` and `charts/tranibor-outpost`, the charts
are named `tranibor` and `tranibor-outpost`, the only names a release publishes since 0.29.4 ("Upgrading
past 0.29.4" below). A deployment that takes the chart from this repository by path (an Argo CD `source.path`, a
vendored copy) changes the path from charts/choregos to `charts/tranibor`. The Helm release's name, the namespace,
the database and its role are deployment values and stay what each deployment chose.

**The values keys.** A component is set under `tranibor-<component>`. The former key was read too, for the
window (0.30.x to 0.33.x), and rendered the same objects; 0.34.0 refuses it ("Upgrading to 0.34.0: the
chart reads only its own keys" above):

| The key from now on | The former key, read in 0.30.x to 0.33.x, refused from 0.34.0 |
| :-- | :-- |
| `tranibor-api`, `tranibor-web`, `tranibor-orchestrator`, `tranibor-tools` | `choregos-api`, `choregos-web`, `choregos-orchestrator`, `choregos-tools` |
| `tranibor-postgresql`, `tranibor-temporal`, `tranibor-litellm`, `tranibor-ecphoria`, `tranibor-laya` | `choregos-postgresql`, `choregos-temporal`, `choregos-litellm`, `choregos-ecphoria`, `choregos-laya` |
| `tranibor-websearch`, `tranibor-objectstore`, `tranibor-keycloak` | `choregos-websearch`, `choregos-objectstore`, `choregos-keycloak` |

A values file may be moved key by key: what is left under a former key and what moved are both read. A
setting written under **both** names (`tranibor-api.replicaCount` and `choregos-api.replicaCount`, or a
map under one name and a key inside it under the other) **refuses to render**, and the message names
both: keep the new one. The chart's own `values.yaml` holds each component's defaults under its
directory's name (`api:`, `web:`, `orchestrator:`…); those blocks are the chart's, not a place for a
deployment's values. To move a values file: rename each top-level `choregos-<component>:` to
`tranibor-<component>:`, and each `--set choregos-<component>.` to `--set tranibor-<component>.`.

**The renamed objects.** Every object the chart named `choregos-*` is now `tranibor-*`: the API's,
the console's and the workers' Deployments (`tranibor-api`, `tranibor-web`,
`tranibor-orchestrator-<queue>`), their Services, ServiceAccounts, budgets, routes and Ingresses, the
migration Job and its ServiceAccount, the ConfigMaps (`tranibor-plugins`, `tranibor-dashboard-*`), the
NetworkPolicies (`tranibor-allow-platform`, `tranibor-runner-egress`…), the builder, the outposts' door,
the demonstration fakes, the trace-drift CronJob, the custom hosts' objects (`tranibor-host-<host>`,
whose certificates cert-manager issues once more under the new name), the Kyverno policy the chart
renders (`tranibor-hosted-images`), the ServiceMonitor and the PrometheusRule (`tranibor`). A
`helm upgrade` (or an Argo CD sync that prunes) **creates the new objects and deletes the former ones**:
each Deployment is replaced rather than rolled, so its pods restart once, without the protection of a
disruption budget (the budget is a new object too). Plan the upgrade as you would a restart of the
platform. Objects named after the release (`<release>-litellm`, `<release>-temporal`, `<release>-keycloak`,
the drawn Secrets `<release>-gateway`, `<release>-memory`…) do not change.

**The in-cluster addresses follow.** The API's Service is `tranibor-api`, so the default
`global.internalApiUrl` is `http://tranibor-api:8001`, the run's API on its own port ([ADR 0319](adr/0319-the-run-s-api-has-a-listener-of-its-own.md)); the builder is dialled at `tcp://tranibor-buildkitd:1234`;
the routes send the console to `tranibor-web` and the door to `tranibor-outposts-door`. **The former
`choregos-api` Service is kept for the window** (not rendered from 0.34.0), on the same pods (and not scraped twice): a run that
started before the upgrade was given `http://choregos-api:8000` and calls back there until it ends, a
suspended sandbox perhaps days later, and a `global.internalApiUrl`, a NetworkPolicy or a relay of yours
that names `choregos-api` keeps working. Move them to `tranibor-api` within the window. Anything else of
yours that names a renamed object (an Ingress or a monitoring rule that names `choregos-web`, a script
that runs `kubectl logs deploy/choregos-api`) moves to the new name with the upgrade.

**Bind the new ServiceAccounts before you upgrade.** The API runs as the ServiceAccount `tranibor-api`
and the migration Job as `tranibor-migrations`; the chart no longer renders `choregos-api` nor
`choregos-migrations`, and no value brings them back. A right granted outside the chart by the
account's name follows only if you move it: the Vault role (`bound_service_account_names`, see
[Connector secrets sealed under Vault Transit](#connector-secrets-sealed-under-vault-transit)), the Role you lay down for the plugin servers with
`rbac: false`, a cloud workload identity, an admission policy's exception, a NetworkPolicy that selects
the account. **Add `tranibor-api` and `tranibor-migrations` beside the former names before the upgrade**,
and drop the former names after it: an upgrade with the binding left on `choregos-api` starts an API
that cannot read its secrets nor deploy a plugin server, and a pod an admission exception no longer
covers is refused. A binding by namespace rather than by name is not affected.

**What keeps the former name, and why:**

| Object | Kept because | Until |
| :-- | :-- | :-- |
| ServiceAccount `choregos-runner` | Rendered beside `tranibor-runner` (R9b): a project namespace provisioned before 0.30.0 has only it, and a Job or a suspended sandbox started there runs as it | 0.32.0 |
| SandboxTemplate and SandboxWarmPool `choregos-runner` | Rendered beside `tranibor-runner`, the pool at size 0 (R9b): the template's claim template holds the workspaces of suspended sandboxes, and their claims name the pool | `runner.sandbox.formerPool: false` once no claim names it; 0.32.0 |
| ServiceAccounts `choregos-api` and `choregos-migrations` | Not kept: the API and the migration Job run as `tranibor-api` and `tranibor-migrations`, a pod runs as one account. Bind the new names first (above) | Renamed in 0.30.0 |
| ServiceAccount `choregos-orchestrator` | The workers still run as it: a project namespace provisioned before 0.30.0 binds the executor's Role to it alone (R9b binds `tranibor-orchestrator` beside it) | A later release, once every project is provisioned again |
| Service `choregos-egress` | A second name of `tranibor-egress` on the same pods, in the release namespace and every project's (R9b): a namespace provisioned before 0.30.0 has only it, so the default `tranibor-orchestrator.runner.egressProxy` (`http://choregos-egress.{namespace}.svc:3128`) keeps naming it | 0.32.0 |
| The pods' `app.kubernetes.io/name` and `app.kubernetes.io/part-of` values (`choregos-api`, `choregos`…) | A label has one value and your NetworkPolicies may select it; `global.labelValues: tranibor` moves them (R9b). The runners' pods keep `choregos-runner` (the code writes it), and a StatefulSet named after the release its selector | 0.32.0 |
| The default Secret names: `choregos-api-secrets` (`global.apiSecretRef`), `choregos-db` (`global.database.secretRef`), `choregos-gateway-secrets` (`global.gateway.secretRef`), `choregos-oidc` (`global.oidc.secretRef`), `choregos-object-store` (all-in-one), `choregos-backup-target` (single-node), `choregos-netops-cilium-reader` (`netops.ciliumReader.name`, and its token Secret), and the ExternalSecret that targets `global.apiSecretRef` | Stored state (ADR 0226 §6), see below | A later, documented migration; never in place |
| The ExternalSecret's remote key `choregos/api` | It is a path in your secret store | Your store's own move |
| The alerts' names (`ChoregosApi5xxErrors`…) and the rule group `choregos.platform` | Alertmanager routes, silences and inhibitions match `alertname`, and `rule_group` filters the rules' own series; a twin would fire every alert twice (R9b) | A later release, announced in its upgrade notes |
| The dashboards' uids (`choregos-runners`…) | Grafana's links and bookmarks name a dashboard by its uid; a new uid is a new dashboard (R9b) | A later release |

The chart's variables are `TRANIBOR_*`, its mount paths `/etc/tranibor/…` and its Kyverno policies
`tranibor-*` since R9b (the next sections); the Keycloak realm, client and groups, and the default
namespaces of external dependencies (`choregos-data`, `choregos-plugins`…) stay deployment values.

**What holds data keeps its name.** The platform's claims and StatefulSets are named after the release
and do not move: `<release>-postgresql` (its claim `data-<release>-postgresql-0`, its selector unchanged),
`<release>-temporal`, `<release>-ecphoria`, `<release>-objectstore`, `<release>-backup`. The **outpost's**
StatefulSet keeps its name, `<release>-choregos-outpost` (or the release's, when it holds that name),
and so its claims `data-<release>-choregos-outpost-<n>`, which hold each instance's keys, journal and
audit log: renamed, every instance would start on an empty volume, as a new instance to enrol and
approve. The outpost's other objects (its ServiceAccount, ConfigMap, NetworkPolicies and servers) are
`<release>-tranibor-outpost[-…]`. To give the StatefulSet the new name, move the claims first, one
outpost at a time:

1. Stop the instances: `kubectl -n <ns> scale statefulset <release>-choregos-outpost --replicas=0`.
2. For each instance `<n>`, copy its claim to the new name, for example as a clone where the storage
   class supports it: a PersistentVolumeClaim `data-<release>-tranibor-outpost-<n>` with
   `dataSource: { kind: PersistentVolumeClaim, name: data-<release>-choregos-outpost-<n> }` and the same
   size, access modes and storage class (or a volume snapshot restored under that name).
3. Set `persistence.statefulSetName: <release>-tranibor-outpost` and upgrade the release: the former
   StatefulSet is deleted (its claims are not), the new one's pods take the copied claims.
4. Check that each instance kept its identity (`kubectl -n <ns> exec <release>-tranibor-outpost-<n> -c
   outpost -- tranibor-outpost doctor`: the same fingerprint, no new enrolment pending), then delete the
   former claims.

**The default Secret names keep their former names.** A Secret name is stored state ([ADR
0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md) §6), like a claim: a deployment
provided the Secret under that name (a sealed secret, a vault operator, `kubectl create secret`), or the
chart drew it once and re-reads it under that name on every upgrade (`global.devSecrets`, the all-in-one
profile). Renamed in place, the first would leave the pods waiting for a Secret that does not exist
(`CreateContainerConfigError`), and a renderer that does not read the cluster (`helm template`, Argo CD)
would find no former Secret to re-read and draw new keys, `secrets-keks` among them, which seals every
stored connector secret: those would become unreadable. So `global.apiSecretRef`,
`global.database.secretRef`, `global.gateway.secretRef`, `global.oidc.secretRef`, the profiles'
`global.objectStore.secretRef` and `backup.target.s3.secretRef`, and `netops.ciliumReader.name` keep their
defaults (`choregos-api-secrets`, `choregos-db`, …), and `tests/charts/test_secret_names_are_stored_state.py`
pins every Secret name the chart reads or draws. The defaults change only by a later, documented
migration, never in place.

A deployment that wants `tranibor-*` names copies each Secret under its new name first, for example
`kubectl -n <ns> get secret choregos-api-secrets -o json | jq '.metadata = {name: "tranibor-api-secrets"}' | kubectl -n <ns> apply -f -`,
then sets the new names in its values (`global.apiSecretRef: tranibor-api-secrets`, and so on), and
deletes the former Secrets once the platform runs on the copies. With External Secrets
(`global.externalSecrets.enabled`), setting `global.apiSecretRef` renames the ExternalSecret and its
target, which syncs from the same remote key.

**The images.** The chart's defaults name the images `tranibor-*` (`tranibor-api`, `tranibor-web`,
`tranibor-orchestrator`, `tranibor-tools`, `tranibor-laya`, `tranibor-outpost`, and the runners'
`tranibor-orchestrator.runner.image: tranibor-runner`), the only names a release publishes since 0.29.4.
A values file that sets `image.repository` keeps what it sets; an admission
policy must admit `tranibor-*` (`infra/policies/images.yaml` does).

**The labels and the policies.** The workers carry their queue under both label names, `tranibor/queue`
and `choregos/queue`; the new Deployments and budgets select `tranibor/queue`, and the policy that lets
the executor workers reach a warm sandbox admits either. `infra/policies` judges the namespaces `tranibor`
and `tranibor-*` as it judges `choregos` and `choregos-*`, and takes a project's object labelled
`tranibor/project` or `choregos/project`. Apply them before you install into a namespace named after
`tranibor`.

## Upgrading to 0.30.0: the wire names take the name tranibor (ADR 0226, R7)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R7.) Every name the platform puts on the wire or in a tracker gets its `tranibor` twin. From
the release that ships this round (0.30.0) the platform **reads both** names and **writes the new one**; where a
reader of the former name may still be on the other side (a receiver you wrote, a plugin server, a site's
`robots.txt`, an edition's group mapper) it sends both. The former names are read **until 0.32.0** and removed in
that minor, in their own change ("Upgrading to 0.34.0: the wire names are tranibor only" above says what
is kept). Nothing that worked the day before the upgrade stops working the day after.

| Family | Accepted on input | Written / sent | Before 0.32.0 |
| :-- | :-- | :-- | :-- |
| HTTP headers `X-Choregos-*` (`Secret`, `Token`, `Signature`, `Digest`, `Embed`, `Egress-Key`, `Tool-Origin`, `Script`, `User-Token`, `Event-Id`, `Theme`, `Host-Org`) | `X-Tranibor-<Name>` first, else `X-Choregos-<Name>`, on every route that reads one (the webhooks, the triggers, the assistant task events, the egress report, the embed frame, the run's tool and output routes). A signature is computed the same way under either name. | `X-Tranibor-<Name>`. **Both names, same value**, on: the A2A push notifications and the assistant task webhook deliveries (`Signature`, `Event-Id`), a plugin server's `User-Token`, a tracker delivery relayed to a plugin's tracker server (each `X-*-` header under both names), the API's response headers (`Digest`, `Theme`, `Host-Org`), the egress proxy's report and the tool client's calls (an API of the previous release during a rolling upgrade). | Change every sender you configured (Jira Automation, Azure DevOps service hooks, Argo CD notifications, Jenkins, Alertmanager, trigger callers, task event senders) to `X-Tranibor-*`; make every receiver of a signed delivery check `X-Tranibor-Signature`. |
| The tool list's access key `x-choregos-access` | An extension's tool may declare `x-tranibor-access` or the former key. | `getRunTools` lists both keys with the same value. | An extension declares `x-tranibor-access`. |
| Manifests `apiVersion: choregos/v1` | `tranibor/v1` and `choregos/v1` (workflow, policy, plugin, plugin index, template, assistant, knowledge manifest). A stored document is read as it was written, and a workflow's checksum does not change with the name: a work item pinned to it still finds it. | `tranibor/v1`: the shipped templates and presets, the plugin index, the local demo. The schemas' `$id` are `https://tranibor.dev/schemas/*`. | Rewrite your manifests to `tranibor/v1`. |
| Identity provider groups `choregos:<org>:<group>` | `tranibor:<org>:<group>` and the former prefix, for roles, a human step's group, approvals and member profiles. | The SAML sign-in, the development sign-in and the organisation's own groups emit **both** prefixes (an edition's mapper may read only the former). | Rename the groups at the identity provider (or the claim mapping) to `tranibor:<org>:<group>`. |
| Cookies `choregos_session`, `choregos_oidc`, `choregos_saml`, `choregos_remote_oauth`, `choregos_forge_link`, `choregos_consent`, `choregos_org` | The former cookie is read under the new name when the new one is absent. | `tranibor_*`. The session is set again under `tranibor_session` and the former cleared, so nobody is signed out; a handshake cookie is cleared once read. A session cookie name set in `TRANIBOR_SESSION_COOKIE` is yours and is not renamed. The console writes `tranibor_org` and clears `choregos_org`. | Nothing: browsers move at their next request. |
| Tracker markers `<!-- choregos:status -->`, `[choregos:status]`, `choregos:delivered`, `choregos:already-fixed`, `choregos:fields`, the pfSense rule marker `[choregos:<hash>]` | A comment, a description block or a firewall rule written under the former marker is found and rewritten in place (a replayed action finds its rule: no double effect). | `tranibor:*`. A plugin's tracker server is still handed the former bare marker (`choregos:status`): it finds its notes by the exact marker, and every note written before carries it. | Nothing on your side. |
| Labels `choregos/run-id`, `choregos/project`, `choregos/work-item`, `choregos.dev/plugin`, `choregos.dev/server`, `choregos.dev/org` | A PipelineRun labelled `tranibor/sha` or `choregos/sha` (and the run, project and work item labels) is found and mapped. | Both families on the Jobs, Secrets, PipelineRuns, sandbox claims, ACA tags and GitOps manifests the platform writes, and on plugin servers' objects (their pods roll once on the upgrade). Selectors keep the former key for the window: every object carries it. The runner pod's own labels (`choregos/sandbox`) and the sandbox's (`choregos/queued`, `choregos/assigned-at`) get their twins in round R9b. | Move policies, network policies and dashboards that select on `choregos.dev/*` or `choregos/*` to the new family; label your PipelineRuns `tranibor/sha`. |
| The MCP door's `serverInfo.name`, the A2A extension URI, the problem types, the web fetch | — | `serverInfo.name` is `tranibor`. The agent card announces the skill-fields extension under `https://tranibor.dev/a2a/extensions/skill-fields/v1` **and** the former `https://choregos.dev/…` URI; the CLI reads either. Problem types are `https://tranibor.dev/problems/…`. The web fetch sends `User-Agent: Tranibor/<version> Choregos/<version> (+contact)` and the knowledge crawler `TraniborKnowledge/1.0 ChoregosKnowledge/1.0`; a page is read only when `robots.txt` allows **every** token, new and former, and the longest `Crawl-delay` wins. | Compare problem types and the extension URI by the new names. |

**What does not change**: the A2A task ids (their UUID namespace is an input to a hash, renamed in the code only,
its value kept), the session signing domain, the Temporal task queues and workflow types, the database names and the
sealed-secret paths (ADR 0226 §6: stored state moves by a documented migration, never by a rename).
## Upgrading past 0.29.4: the images and charts have one name, `tranibor-*`

**The former names are no longer published** (S75-05, step (e) of [ADR
0176](adr/0176-the-core-is-named-tranibor.md) R3). From the first release after 0.29.4, a release pushes
and signs each image as `ghcr.io/graalsystems/tranibor-{api,orchestrator,web,tools,runner,laya,outpost}`
only, and each chart as `oci://ghcr.io/graalsystems/charts/tranibor` and `…/tranibor-outpost` only; `main`
pushes its per-commit images under `tranibor-*` only. The versions already published under
`choregos-*` (0.29.4 and before) stay where they are and keep their signatures.

- **The chart's defaults name the new images**: `choregos-api.image.repository` is `tranibor-api`, and
  likewise `web`, `orchestrator`, `tools`, `laya`, the web search's `api`, the outpost chart's image and
  `choregos-orchestrator.runner.image` (`tranibor-runner`); the orchestrator's own default runner image
  is `tranibor-runner` too. If your values still set `choregos-<component>`, change them to
  `tranibor-<component>`, or remove them to take the default; a release after 0.29.4 under the former
  name does not exist and the pod would not pull. A private registry into which you copy the releases
  copies the `tranibor-*` names.
- **Pull the chart as `tranibor`** (`helm upgrade --install <release> oci://ghcr.io/graalsystems/charts/tranibor`).
  The objects it renders are the same as under `choregos`: the objects' names do not follow the chart's,
  so a release moves from one address to the other with no change in the cluster. A vendored copy
  renders byte for byte the same objects (checked on 0.29.4, dev and prod values of the first operator).
- **Admission policies**: `infra/policies/images.yaml` still admits `choregos-*` beside the seven
  `tranibor-*` components, so that a pod still running a former-name image is not refused by a policy
  applied before its upgrade. It drops them in a later release, once this one is deployed; drop them from
  your own policies after you have moved.
- **Not renamed by this step**: the native CLI files keep their names, `choregos-<platform>` (the install
  scripts and the self-update know only those; a second name needs the manifest to carry it first), and
  the Helm release name, namespace and database names are your deployment's values.

## Upgrading past 0.29.4: the policy ceiling's diff caps and the software stage roles are the plugin's

[ADR 0181](adr/0181-the-contracts-speak-no-trade.md) moves two more groups into the `software-delivery`
plugin (S83-12, S83-13), without a window.

| What | What happens | What to do |
| :-- | :-- | :-- |
| The organisation's policy ceiling `scope.max_diff_files`, `scope.max_diff_lines` | Only `delivery.scope.*` of the ceiling, which caps the policy's `delivery.scope.*`. The migration `6eb670a63a1b` rewrites `organizations.settings.policy_ceiling`; its downgrade moves the caps back. `PUT /orgs/{org}/policy-ceiling` with a former cap is refused (`422`, naming the section). The audit log keeps each ceiling as it was written. | A script or a client that writes the ceiling writes `delivery.scope`. |
| The stage roles `fix_ci`, `address_review`, `release_notes`, `verify_prod` | No longer members of `StageRole` nor of the playbooks' `KNOWN_ROLES`: the plugin's extension declares them, with their playbooks (`tranibor_software_delivery/roles/`). The strings do not change, so no row is rewritten: stored workflows, `runs.stage_role` and recorded histories keep them. `release_notes_markdown` is no longer a named field of a step's outputs; it is read as any output, under its name. | Where the plugin's extension is absent, a workflow naming one of these roles without an `agent:` is published with the warning `role.playbook_not_found`, and its step fails for lack of a playbook: install the plugin, or bring the playbook (`TRANIBOR_PLAYBOOKS_DIR`). A Python import of `StageRole.FIX_CI` (and the three others) fails. |

## Upgrading to 0.30.0: the run workspace and the stage results take the name tranibor (ADR 0226, R9a)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R9a.) The directory the runner
keeps a step's files in, inside the step's sandbox, is `.tranibor/`; the documents the runner and the
orchestrator exchange carry `schema: tranibor/<Name>/v1`. Agents, the agent SDK and job images built outside
this repository may still know only `.choregos/` and `choregos/StageResult/v1`: both keep working until 0.32.0.

| What | From 0.30.0 | The former name, until 0.32.0 | What to do |
| :-- | :-- | :-- | :-- |
| What the runner lays down for the agent or the job to read: `task.md`, `context.md`, `allowed_paths.txt`, `fields.json`, `inputs/` | Written under `.tranibor/` | **Also copied** under `.choregos/`, as real files (no symbolic link: the runner follows none, and some volumes refuse them) | Read `.tranibor/` |
| What the agent or the job writes: `result.json`, `job.json`, `outputs/` | Read under `.tranibor/` first | Read under `.choregos/` when `.tranibor/` holds none; a deliverable present in both folders is taken from `.tranibor/outputs/` | Write `.tranibor/` |
| The runner's own files: the journal, the agent's session, the knowledge bases, the skills a backend does not read, Claude Code's scope hook | `.tranibor/` only | A journal or a session a runner of 0.29 left in a workspace kept across a person's answer is taken over from `.choregos/` | Nothing |
| The guard rails, the scope check, Claude Code's scope hook, the hosted workspace, the pull request | Both directories are the runner's: the agent may write only `result.json` and `outputs/` under either; nothing under either is committed, pushed, charged to the agent's scope or brought back from a hosted container but `outputs/` | — | Nothing |
| The agent SDK (`tranibor-agent-sdk` 0.30.0) | Reads and writes `.tranibor/`, the result with `tranibor/StageResult/v1` | Under a runner before 0.30.0 (only `.choregos/` was laid down) it reads and writes `.choregos/`, the result with `choregos/StageResult/v1`, the only id that runner reads | Rebuild your agent images with the new SDK when convenient |
| The shipped job images (`tranibor-procurement`, `choregos-quant`) | `.tranibor/` | `.choregos/` under a runner before 0.30.0, the same way | Nothing |
| The policy's default `scope.deny_paths`, the presets | `.tranibor/**`, `.choregos/**`, `.github/workflows/**`, `charts/**` | `.choregos/**` stays in the list | A policy that lists its own `deny_paths` adds `.tranibor/**` |
| The write scope of a `workspace: read` run | `.tranibor/outputs/**` | A run recorded before the upgrade with `.choregos/outputs/**` is still read-only: it never widens its scope | Nothing |
| The `schema` of `StageInput`, `StageResult`, `ContextPack` and the demo history document | `tranibor/<Name>/v1` | `choregos/<Name>/v1` is accepted on input until 0.35.0. A document stored before the upgrade (a run's input and result, a Temporal history) is read as it was written and keeps its id: replay stays deterministic (ADR 0008) | An agent that writes its result itself writes `tranibor/StageResult/v1`, or leaves `schema` out (the runner fills it in) |

The A2A task id namespace, the Temporal task queues and workflow types and the stored documents are not renamed
(ADR 0226 §6). The former directory, its copies and the former ids on input are removed in 0.34.0, in their own
change (the 0.34.0 section above): a stored document keeps its id, a read-only scope recorded before 0.30.0 stays
read-only, and the default `deny_paths` keep `.choregos/**`.

## Upgrading to 0.30.0: the names the chart and the code share take the name tranibor (ADR 0226, R9b)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R9b.) R6 renamed what the
chart alone owns; this round renames what the chart, the platform's code and provisioning name **together**:
the runners' service account and warm pool, the egress proxy, the orchestrator's binding, the pods' labels,
the variables, the mount paths, the Kyverno policies and the metrics. The rule is the same: from 0.30.0 the
platform **reads both** names and **writes the new one**, and writes both where a reader of the former one
may be outside the repository; the former names are read **until 0.32.0** and go in that minor, in a change
of their own. Where a third party keys on a name and a twin cannot work, the name stays, with its reason and
the move that will take it (the last table). Nothing that worked the day before the upgrade stops working
the day after.

| What | From 0.30.0 | The former name, for the window | What to do |
| :-- | :-- | :-- | :-- |
| The runners' ServiceAccount | `tranibor-runner`, rendered by the chart in the release namespace and by provisioning in each project's runners namespace. The `k8s_job` and `tekton` executors run a pod as `tranibor-runner` where the namespace has it, else as `choregos-runner`: they ask the namespace first (the Role now grants `get` on service accounts) and read a refusal as "absent", since a Role written before 0.30.0 grants nothing on them; the answer is kept, the former one for five minutes only, so a namespace provisioned again moves without a restart | `choregos-runner`, rendered beside it with the same pull secrets: a namespace provisioned before 0.30.0 has only it, and a Job or a sandbox started before the upgrade runs as it | Provision each project again within the window (any change of its policy or connectors does it); a namespace whose runners' account you manage by hand gets a `tranibor-runner` beside it, with the same pull secrets and annotations |
| The warm pool | The SandboxTemplate and SandboxWarmPool `tranibor-runner` (and the template's service account); new claims name it. A runtime connector whose `warm_pool` holds the form's former default, `choregos-runner`, is read as the default | The former pair `choregos-runner`, the pool at **size 0**: the claim template holds the workspace of every sandbox suspended before the upgrade, and their claims name the pool. Nothing new is warmed from it; a suspended sandbox resumes from it | Once `kubectl -n <ns> get sandboxclaims -o jsonpath='{.items[*].spec.warmPoolRef.name}'` lists no `choregos-runner`, set `tranibor-orchestrator.runner.sandbox.formerPool: false`. 0.32.0 removes the pair |
| The executor's binding | Provisioning binds each project's `choregos-executor` Role to `tranibor-orchestrator` **and** `choregos-orchestrator` of the platform's namespace, and opens the runners towards the API there. That namespace is the release's (`TRANIBOR_PLATFORM_NAMESPACE`, which the chart sets), no longer a constant: a release installed outside `choregos-system` had runners namespaces bound to, and opened towards, a namespace that does not exist | The workers keep running as `choregos-orchestrator`, which every namespace provisioned before 0.30.0 binds alone | Provision every project again within the window; a later release moves the workers to `tranibor-orchestrator` |
| The egress proxy | The chart's Deployment `tranibor-egress`, and provisioning's in each project; each answers as the Service `tranibor-egress` and, on the same pods, `choregos-egress`. The runners' policies admit the proxy's pods under either value of their name. The all-in-one and single-node profiles name `http://tranibor-egress.{namespace}.svc:3128` (their runners live in the release namespace, which has both) | The Service `choregos-egress`: a run started before the upgrade, or a suspended sandbox, was given it, and a project namespace provisioned before 0.30.0 has only it, so the default `tranibor-orchestrator.runner.egressProxy` keeps `http://choregos-egress.{namespace}.svc:3128` | Once every project has been provisioned again, set `runner.egressProxy` to `http://tranibor-egress.{namespace}.svc:3128`; a policy of yours that names the proxy's Deployment follows it |
| The builder's address | The API's default `buildkit_address` is `tcp://tranibor-buildkitd:1234`, the daemon the chart renders since R6 (the chart sets the address whenever it deploys one) | — | A builder of your own named `choregos-buildkitd` that the platform found by the default: set `global.images.buildkitAddress` |
| The pods' `app.kubernetes.io/name` and `app.kubernetes.io/part-of` | `global.labelValues: tranibor` gives the platform's own pods `tranibor-api`, `tranibor-orchestrator`, `tranibor-web`, `tranibor-egress`…, `part-of: tranibor`. The chart's policies, the egress family selectors of a platform change (`app.kubernetes.io/name in (tranibor-api,choregos-api)`), the plugin servers' policies and the ServiceMonitor admit either value; the Deployments, Services and budgets select on `app.kubernetes.io/component` (and the instance and the queue), so the switch rolls the pods and recreates nothing | `former`, the default: a label has one value, and your NetworkPolicies, Cilium policies, log and metric queries may select `choregos-api` | Make your own selectors admit either value (`app.kubernetes.io/name in (tranibor-api, choregos-api)`, or `app.kubernetes.io/component`), then set `global.labelValues: tranibor`. 0.32.0 makes it the only value. The runners' pods keep `choregos-runner`, and a StatefulSet named after the release keeps its selector |
| The run's labels | Every run pod carries `tranibor/sandbox: "true"` and `tranibor/run-id`; a queued run's Secret `tranibor/queued`, a claim's push the annotation `tranibor/assigned-at` | Written beside each, `choregos/sandbox`, `choregos/run-id`, `choregos/queued`, `choregos/assigned-at`; the executor reads the **former** first, since every worker writes it (the previous release's too, during the rolling upgrade), and the chart's run-pod policy selects it | Move a run-pod policy of yours to `tranibor/sandbox: "true"` |
| The variables | The chart renders `TRANIBOR_*` everywhere (the API, the workers, the migration Job, the door, the warm pool, the outpost's chart): every process has read `TRANIBOR_*` since 0.27.17 (ADR 0176 R4). An entry of `global.extraEnv` (or the door's) is rendered under the name it was written with | `CHOREGOS_X` in `extraEnv` still reaches every process, which reads it as `TRANIBOR_X`. Refused, with both names: a `CHOREGOS_X` for a variable the chart sets (it was refused before 0.30.0 too, as the same name), and `CHOREGOS_X` beside `TRANIBOR_X` with another value (the process would keep `TRANIBOR_X` without a word) | Rename your `extraEnv` entries to `TRANIBOR_*`; a script that reads a pod's environment reads `TRANIBOR_*` |
| The mount paths | The chart's files are mounted under `/etc/tranibor/` (`temporal-tls`, `temporal-codec`, `plugins`, `cosign`, `procedures`, `mcp-catalogue`, `buildkit`, and the defaults of `global.playbooks.mountPath`, `global.workflowTemplates.mountPath`, `global.toolCatalog.mountPath`); the variables name those paths | The same volume, read only, at its former path under `/etc/choregos/`: a plugin source's `key:`, a variable of yours, may name it. A mount path your values set is yours and mounted once | Move whatever of yours names `/etc/choregos/…` to `/etc/tranibor/…` |
| The CLI in the API image | `/opt/tranibor/cli/` | `/opt/choregos/cli` is a link to it, and the API, at the default `TRANIBOR_CLI_DIR`, reads the former directory when only it exists (a volume mounted there, an image built from an earlier Dockerfile) | A `TRANIBOR_CLI_DIR` or a volume of yours that names `/opt/choregos/cli` moves to `/opt/tranibor/cli` |
| The Kyverno policies of `infra/policies` | `tranibor-pod-security`, `tranibor-image-tags`, `tranibor-verify-images`, `tranibor-plugin-server-images`, `tranibor-quotas-and-runtime`, `tranibor-sandbox-template-security`, `tranibor-tekton-labels`. The chart's PolicyException (`tranibor-buildkitd`) names `tranibor-pod-security` **and** `choregos-pod-security` | Applied by hand, the former policies stay installed beside the new ones (the same rules, the same verdicts) until you delete them | Apply `infra/policies`. An Argo CD application that prunes removes the former ones itself; otherwise, once the new ones are ready, `kubectl delete clusterpolicy choregos-pod-security choregos-image-tags choregos-verify-images choregos-plugin-server-images choregos-quotas-and-runtime choregos-sandbox-template-security choregos-tekton-labels`. A PolicyException of yours that names a former policy names the new one too |
| The metrics | Every series of the platform is `tranibor_*` (`tranibor_runs_active`, `tranibor_cost_usd_total`, `tranibor_audit_export_lag_entries`…, and a plugin's: `tranibor_train_status`…); the chart's dashboards and alert rules query them | Each is served under its `choregos_*` name too, with the same samples, built from the same family at each scrape so the two never disagree. The cost: the platform's own families stored twice, a few dozen series families whose cardinality is the projects (times stages and models for the costs) and the audit sinks, never the runs. The chart's dashboards show the new series from the upgrade on; the history before it is under `choregos_*` | Move your dashboards, recording rules and alerts to `tranibor_*` within the window (a query on both names, `{__name__=~"(tranibor\|choregos)_…"}`, counts everything twice) |
| The dashboards | Titled `Tranibor — …`, tagged `tranibor` beside `choregos` | Their uids (`choregos-runners`, `choregos-couts`…) do not change | Nothing |

**What keeps its name in this round, and why** (each moves in a later release, announced in its notes):

| Name | Kept because | The move |
| :-- | :-- | :-- |
| The alerts (`ChoregosApi5xxErrors`, `ChoregosDailyBudgetHigh`…) and the rule group `choregos.platform` | Alertmanager routes, silences and inhibitions match `alertname`, and `rule_group` labels the rules' own series; the same alert under two names would page twice | A later release renames them after its notes have asked for routes that match either name (`alertname=~".*DailyBudgetHigh"`) |
| The runners' `app.kubernetes.io/name: choregos-runner` | The code writes it on every run pod, with no switch, and a platform's run-pod policy may select it | 0.32.0, with the switch's default |
| The default namespaces of external dependencies (`choregos-data`, `choregos-temporal`, `choregos-gateway`, `choregos-memory`, `choregos-plugins`), the platform's namespace provisioning assumes when the deployment does not say (`choregos-system`), the default hostnames (`*.choregos.local`), the Gateway API gateway `choregos-gateway`, the audit export's `source: choregos` and index `choregos-audit` | Deployed things live under these names: a changed default would point an upgraded release at a namespace, a host or an index that does not exist, or split a SIEM's history | They are values: set them to move |
| A project's `choregos-executor` Role and binding, `choregos-quota` and `choregos-limits`, the Tekton pipeline `choregos-agent`, the plugin servers' `app.kubernetes.io/name: choregos-plugin-server`, the egress token's audience, the proxy's messages, the images' `/opt/choregos/plugins` and `/opt/choregos/docs` | Not in this round's scope | A later round of ADR 0226 |

## Upgrading to 0.30.0: what the product shows, posts and loads takes the name tranibor (ADR 0226, R9c)

([ADR 0226](adr/0226-the-former-name-leaves-every-layer-wire-included.md), round R9c.) The names the platform
shows to a person or exchanges with a tracker, a chat tool, a plugin or an event subscriber get their `tranibor`
form in 0.30.0. As in R7, the platform **reads both** and **writes the new one**; it sends or posts both where a
reader of the former may sit outside the repository (a branch protection, a client of the A2A door, a host page,
a tracker's saved search). The former names are read **until 0.32.0** and removed in that minor. Nothing that
worked the day before the upgrade stops working the day after.

| Family | Accepted on input | Written / sent | Before 0.32.0 |
| :-- | :-- | :-- | :-- |
| The A2A task's metadata block `metadata.choregos` | A message whose `metadata.tranibor.skill` (or the former `metadata.choregos.skill`) names the skill. | The task, its artefacts and a push configuration carry the block under **both** `metadata.tranibor` and `metadata.choregos`, the same values. A remote A2A step sends both. `tranibor a2a` reads either. | Read `metadata.tranibor`. |
| The tracker comment command `/choregos approve` (`reject`, `answer`, `scope`, `pause`, `resume`, `stop`) | `/tranibor <verb>` and `/choregos <verb>`, on GitHub, GitLab, Jira and Azure Boards. | The platform's answers and its request comments name `/tranibor <verb>`; a control done from a comment is audited as `/tranibor <verb> on the tracker`. | Type `/tranibor`. |
| Tracker state labels `choregos:<state>` (GitLab's scoped `choregos::<state>`) | A state label under either prefix is the platform's: the next state change removes it. | A state the workflow does not label is written `tranibor:<state>`; the shipped templates label their inbox `tranibor:inbox`, and project provisioning creates that label. On every state change the previous state's label is removed **and** the former twin of each (`choregos:<state>`), on GitHub, GitLab (`remove_labels`), Jira and Azure Boards, so an issue never carries two states; a replayed change removes nothing more and adds nothing twice. A label a workflow names itself is written as the workflow names it. | Rename the `choregos:` labels your own workflows declare, and the tracker filters and automations that key on them. |
| The label of an issue the platform files, `source:choregos` | — | `source:tranibor` **and** `source:choregos`. | Move saved searches to `source:tranibor`. |
| Check runs `choregos/scope`, `choregos/evidence` (GitHub), commit statuses `choregos/<check>` of genre `choregos` (Azure Repos) | — | **Both** names, with the same verdict: `tranibor/scope` and `choregos/scope`, `tranibor/evidence` and `choregos/evidence` (on Azure Repos, genre `tranibor` and genre `choregos`). | Make branch protections and branch policies require `tranibor/scope` and `tranibor/evidence`. |
| Slack buttons' `action_id` `choregos:<action>` | Nothing in the platform reads a button back today; a reader names the action under either prefix (`wire.chat_action_name`). | `tranibor:<action>` (`tranibor:open`). | A Slack app of yours that handles the buttons accepts `tranibor:`. |
| The MCP client's `clientInfo.name` | — | `tranibor`. | An MCP server that keys on the client's name accepts `tranibor`. |
| Event types `choregos.<object>.<event>` (`choregos.run.finished`, `choregos.release.promoted`…) and the CloudEvents `source` `/choregos/api` | A stored event, a notification from another replica or an extension's declared type under `choregos.` reads as its `tranibor.` twin; every query on stored events matches both spellings; an extension that declares a `choregos.` type gets its `tranibor.` twin. | **The new type only**, `tranibor.<object>.<event>`, with `source` `/tranibor/api` (or `/tranibor/orchestrator`): in the `events` rows, on the SSE streams (the named event of a run's and a provisioning stream) and in the schema. It is not sent twice: a reader that takes every message (the CLI's `--follow`, an SSE client's `onmessage`) would see each event twice, and the `events` table and its counts would double. | A subscriber that compares the type (an SSE listener named after it, a filter) compares `tranibor.*`, or strips either prefix. |
| Python entry-point groups `choregos.plugins`, `choregos.migrations`, `choregos.procedures` | Both groups are loaded, the new one first; a plugin registered under both is loaded once (by its name). | The plugins of this repository register under `tranibor.plugins`. | A plugin you build (`graalsystems/tranibor-agents`, an in-house extension) registers under `tranibor.plugins` (and `tranibor.migrations`, `tranibor.procedures`). |
| The console's browser storage `choregos.theme`, `choregos.sidebar`, `choregos.org`, a workflow draft, the procedures seen, a frame's token | The head script moves every `choregos.*` key of `localStorage` and `sessionStorage` to its `tranibor.*` name before the first paint (the new one wins when both exist). | `tranibor.*`. | Nothing: browsers move at their next page. |
| The embedded assistant's `postMessage` source `"choregos.assistant"`; the sign-in popup's message | The frame accepts the popup's `tranibor.embed.signed-in` and the former `choregos.embed.signed-in` (a popup of the previous release during a rolling upgrade). | Each event is posted **twice**, once with `source: "tranibor.assistant"` and once with the former source, the new first: a host page that checks `source`, as the documentation asks, receives each event once. | Make the host page check `event.data.source === "tranibor.assistant"`. |
| The Integrations snippets, the CLI download page, the A2A snippets | — | The MCP server is named `tranibor` in the `claude mcp add`, Claude Desktop, Cursor and VS Code snippets (`tranibor-token` for VS Code's input), and the commands are `tranibor …`. A client already configured under the name `choregos` keeps working: the name is the client's own. | Nothing. |
| `choregos-outpost enrol`, printed by `tranibor outposts enrol`, the console and the API's descriptions | — | `tranibor-outpost enrol` (the outpost image has both commands since 0.30.0, R5); the CLI says once that an outpost installed before 0.30.0 has it under `choregos-outpost`. | Nothing. |
| The investment-research plugin's job command `choregos-quant` | A workflow stored before 0.30.0 runs `choregos-quant`: the plugin's job image installs both commands. | `tranibor-quant` (its usage, its summaries). | Rewrite `command: [choregos-quant, …]` to `tranibor-quant`. |
| The terminal workspaces' titles | — | `tranibor` and `tranibor live`. | — |

**What keeps its former name, and why**: the session signing domain, the A2A task ids' namespace and the outpost
protocol's `typ`, `Upgrade` token and nonce label (inputs to a hash or a signature); the audit chain's `choregos.audit/1`
(hashed into every entry); the local demo's administrator `admin@choregos.local` (the local install's database
holds that user with its memberships: renaming the default would sign a returning person in as a new user with none
of their projects); the Claude Code plugin and its marketplace, `choregos@choregos` (published from this public
repository: each user's Claude Code stored the install under that key, a marketplace has one name, and renaming it
orphans every install; it moves in 0.32.0 with a re-install named in those notes); the database, its role, the
Keycloak realm and clients, the Temporal names (ADR 0226 §6). The run's workspace directory, the stage schema ids,
the chart's labels, environment variables and metrics move in their own rounds (R9a, R9b).

## Upgrading past 0.29.3: no agent runs beside the runner's credentials in staging or prod without a named opt-out

([ADR 0222](adr/0222-an-agent-does-not-ship-unisolated-in-production-without-a-named-opt-out.md).) The chart has run
the agent in its own container by default since 0.27.17; this closes the other doors. In `staging` and `prod`
an agent that would share the runner's container (`agentIsolation: process`) is **refused**, by the chart at render
and by every executor and the runner at run time, unless the operator names the risk:
`global.runner.acceptUnisolatedAgent: true` (`TRANIBOR_AGENT_ISOLATION=none-accepted`). Each run then logs
`agent_isolation.none_accepted`, the runner journals `agent.isolation` with `accepted: none-accepted`, and
`/readiness` shows `agent-isolation` as `check`.

| What | What happens | What to do |
| :-- | :-- | :-- |
| A deployment on `tekton` or `aca` in `staging`/`prod` with `agentIsolation: process` | The render fails and names `global.runner.acceptUnisolatedAgent`; a deployment that is not rendered by the chart has each run refused (`agent_isolation_unavailable`). Neither executor can start the agent's container. | Move the project to `k8s_job`, `agent_sandbox` or `local_docker` and keep `container`; or set `acceptUnisolatedAgent: true`, knowing the agent can read the run token, the git token and the egress report key. |
| Any other deployment on `process` in `staging`/`prod` | Same. | Set `agentIsolation: container` (the default), or accept by name. |
| A process started without the chart in `staging`/`prod` (the code's default is `process`) | Each run is refused, naming the setting. | Set `TRANIBOR_RUNNER_AGENT_ISOLATION=container`, or `TRANIBOR_AGENT_ISOLATION=none-accepted`. |
| `dev`, `test`, the fakes, `make demo` | Unchanged. | Nothing. |
| `docker compose up` | Runs each agent in a container of its own (`TRANIBOR_RUNNER_AGENT_ISOLATION=container`), and the default `TRANIBOR_RUNNER_VERSION` is now `0.29.3` (it was `0.17.12`, which has no launcher): the first run pulls that runner image. | Update a `TRANIBOR_RUNNER_VERSION` pinned in `.env`: below `0.27.17` the image cannot isolate the agent. |
| A cluster that has gVisor | Not defaulted: a pod naming a RuntimeClass the cluster lacks is never admitted, and the chart cannot look the class up under `helm template` or Argo CD. | Set `global.runner.runtimeClass: gvisor` (Landlock does not exist under gVisor, ADR 0094). |
| A project whose policy sets `sandbox.runtime: gvisor` on a deployment whose `global.runner.runtimeClass` is not a gVisor class (`kata-vm-isolation` on AKS, `runc`), or `kata` on one that is not a Kata class | Since finding #2349, each run is refused at its start (`executor_configuration_refused`, the work item escalates with the sentence) and `/readiness` lists `runtime-class` as to do, whatever the executor; it used to name `gvisor` on the pod, which the cluster never admitted. A `kata` policy now runs under the deployment's Kata class (it used to run under whatever class the deployment named), and under `kata` when none is named. | Run the project on a deployment that offers the runtime, or change its policy's `sandbox.runtime`. |

## Upgrading to 0.29.0: software delivery lives in the `delivery` sections only

The window `C2-delivery` of [ADR 0181](adr/0181-the-contracts-speak-no-trade.md) closed early (2026-11-23):
the project, the policy and the stage contracts no longer carry the former software-delivery fields beside
their `delivery` section. The migration `13e34c50cb88` rewrites what the platform stored; its downgrade does
nothing, as the previous release reads the sections.

| What | What happens | What to do |
| :-- | :-- | :-- |
| A project's `repo`, `repositories`, `gitops` | Only `config.delivery.{repo, repositories, gitops}`. `projects.config` is rewritten; a request that writes a former field is refused (`422`), naming the section. | A script, a values file or a client that writes a project's configuration writes the section. |
| A policy's `scope.max_diff_files`, `scope.max_diff_lines`, `approvals.merge`, `release_train` | Only `delivery.scope.*`, `delivery.approvals.merge`, `delivery.release_train`. `policies.json` and the policy's text are rewritten: a policy written in block style keeps its comments, its former lines moved under `delivery:`; any other text is rendered again from its data, without its comments. A policy that writes a former field is refused (`422`). | A template's or a content plugin's `policy.yaml` that still writes them is read into the section when a project is born from it, and stored moved: move its lines under `delivery:` at its next release. A policy sent to `PUT /projects/{id}/policy` writes the section. The organisation's ceiling kept its own `scope.max_diff_*` until the release after 0.29.4 (below). |
| A step's `artifacts.branch`, `artifacts.commits`, `artifacts.pr_url`; `evidence.tests_passed` ... `diff_lines` | Only `artifacts.delivery.{branch, commits}`, the `change_request` link and the named facts (`evidence.facts.<name>`, measured as `facts.<name>`). `runs.result` is rewritten. | A reader of `GET /runs/{id}` reads the new form. |
| A stage input's `repo`, `project.*_command`, `work_item.links.pr` | Only `delivery.repo`, `delivery.commands`, `work_item.links.change_request`. `runs.stage_input` and `agent_sessions.stage_input` are rewritten. A runner of the previous release reads the section, and the former fields it still writes are read. | Nothing. |

The stage contracts still read the former spellings of a stage input or a stage result
(`tranibor_contracts.recorded`): the recorded Temporal histories, and the workflows running when the
deployment upgrades, carry them, and the agents of the published `software-delivery` plugin write
`evidence.tests_passed`. A template's policy is read the same way (`fold_policy`). They are never written.

## Upgrading to 0.29.0: the roles and fields of round C1 have only their neutral names

**ADR 0181 round C1's window closed early** (the project lead's decision of 2026-11-23, recorded in
[ADR 0181](adr/0181-the-contracts-speak-no-trade.md)). Old clients break; there is no window left.

| What | What happens | What to do |
| :-- | :-- | :-- |
| The roles `developer`, `release_captain` | Gone. A request naming one is refused (422). The migration `c1a3e5f7b9d2` rewrites `memberships.role` and the approver roles of the proposed actions to `contributor` and `approver`. A stored workflow version still reads an action approver's former role as its successor; publishing a new version with it is refused. | A script or a values file that names a role: switch it. |
| The role groups `developers`, `release-captains` | Give no role any more. A member who signs in with only these groups loses the role the provider granted (`memberships.source = idp`). | **Before upgrading**, make the identity provider send `choregos:<org>:contributors` and `choregos:<org>:approvers`. Keep sending `release-captains` if a workflow addresses `group: release-captains` (a human group, not a role). |
| `WorkItem.pr_url`, `repository`, `repository_fixed`; `ProcessStep.writes_branch`; `WorkflowCatalogueEntry.needs_repository`; `ArtifactFlow.in_pull_request`; `ProjectStats` and `MemoryAbGroup` `first_pass_merge_rate` | No longer served. | Read `links` (`rel: change_request`), `workspace`, `workspace_fixed`, `writes_workspace`, `needs_workspace`, `in_change_request`, `first_pass_acceptance_rate`. |

## Upgrading past 0.28.1: the offline software-delivery plugin is 1.3.0

**The core ships `software-delivery` 1.3.0 offline, instead of 1.1.1** (S83-04o). It is the first version
that names its extension (`requires.extensions: [software-delivery]`, core `>=0.28.1`), and it carries
1.2.0's changes: ten generic skills beside `madr-4` (`test-first`, `conventional-commits`, `code-review`,
`security-review`, `release-notes`, `ci-failure-triage`, `work-item-sizing`, `acceptance-criteria`,
`safe-rollout`, `primary-sources`), `architect` reading primary sources on the web, and the agents that
apply an organisation's conventions reading the knowledge bases under `.tranibor/knowledge/`.

- **Sixteen of its nineteen agents' documents change** (`compliance`, `secops` and `ux-designer` do
  not): each moves one version, so an organisation that installed them is **offered the update**; nothing
  changes an installed agent until someone accepts it. A new organisation receives 1.3.0.
- The `github-software-delivery` (1.1.2) and `software-delivery-governed` (1.0.2) templates bring the ten
  new skills with `madr-4`.
- The chart's default (`software-delivery`, `^1.0`, pre-approved) takes 1.3.0 from the offline directory:
  nothing to change in the values. A deployment that builds its own image **without** the
  `tranibor-software-delivery` wheel is refused the plugin, naming the extension; it keeps the version it
  installed.
- `mcp-clients` is 1.0.1, its 1.0.0 republished by the current source: the same clients' documents, nothing
  offered. (1.0.2 renames the product in their descriptions without moving their version; the core does
  not ship it.)

## Upgrading past 0.28.1: the source control is software delivery's

**The `scm` connector types left the core** (S83-05j, [ADR 0181](adr/0181-the-contracts-speak-no-trade.md)
round D), after the `ci` and `cd` ones (below): GitHub, GitLab and Azure Repos, their fake, the activities
that open and merge a pull request (`open_pull_request`, `enqueue_merge`, `ensure_branch`,
`collect_run_artifacts`, `check_scope_violations`, under the same names), the readiness item of a project's
repository and the boarding of a merged work item on its train. They are the `software-delivery` plugin's
extension, which the published images install: **a deployment on the published images has nothing to
do**. Stored connectors keep their kind and type, histories their activity names.

The GitHub App, its routes and the GitHub and GitLab webhooks stay the core's: they serve the
`github-issues` and `gitlab-issues` trackers, a run's git token and linked accounts as well. A netops change
(Cilium, nginx) is still proposed as a pull request on the GitOps repository, through the core's
`tranibor_adapters.github.changes.GitHubChanges`.

A deployment that builds its own images without the extension keeps its trackers and netops; it has no
source control, so a workflow that opens a pull request is refused at publication, naming the plugin, and
a run's diff is not filed. Code that imported the moved names:

| Before | After |
| :-- | :-- |
| `tranibor_adapters.scm.*`, `tranibor_adapters.fakes.FakeScm` | `tranibor_software_delivery.connectors.scm.*`, `.connectors.fakes.FakeScm` |
| `tranibor_adapters.ScmAdapter`, `base.SCM_CAPABILITIES`, `base.merge_at_commit_refusal` | `tranibor_software_delivery.connectors.base` |
| `tranibor_orchestrator.activities.scm`, `activities.base.scm_for`, `activities.gates.check_scope_violations` | `tranibor_software_delivery.source_control` |
| `adapters.scm` | unchanged (an adapter slot the extension declares), or `scm_of(adapters)` |
| `ProjectBundle.scm_connector` | `ProjectBundle.stored_connectors["scm"]` |

## Upgrading past 0.28.1: the pipeline and deployment connectors are software delivery's

**The `ci` and `cd` connector types left the core** (S83-05i, [ADR 0181](adr/0181-the-contracts-speak-no-trade.md)
round D): Tekton, GitLab CI, GitHub Actions, Jenkins and Azure Pipelines, Argo CD and the demonstration
`cd`, their fakes, the webhooks `/webhooks/tekton`, `/webhooks/jenkins` and `/webhooks/argocd`, the
provisioning steps `gitops.write_project_manifests` and `argocd.wait_synced`, and `make demo`. They are the
`software-delivery` plugin's extension (`tranibor-software-delivery`), which the published API and worker
images install: **a deployment on the published images has nothing to do**. Stored connectors keep their
kind and type, the webhooks their paths, the templates their step names.

A deployment that builds its own images without the extension loses them: a project's `ci` and `cd`
connectors cannot be declared, the three webhooks answer 404, and those two provisioning steps are skipped,
saying so. Code that imported them moves its imports:

| Before | After |
| :-- | :-- |
| `tranibor_adapters.ci.*`, `tranibor_adapters.cd.*` | `tranibor_software_delivery.connectors.ci.*`, `.cd.*` |
| `tranibor_adapters.fakes.FakeCi`, `FakeCd`, `fakes.demo_cd` | `tranibor_software_delivery.connectors.fakes` |
| `tranibor_adapters.CiAdapter`, `CdAdapter` | `tranibor_software_delivery.connectors.CiAdapter`, `CdAdapter` |
| `adapters.ci`, `adapters.cd` | unchanged (an adapter slot the extension declares), or `ci_of(adapters)`, `cd_of(adapters)` |
| `python -m tranibor_orchestrator.demo` | `python -m tranibor_software_delivery.demo` (`make demo`) |

## Upgrading past 0.27.16: the investment research template and its job image

**The investment research template and `choregos-quant` left the core** (S83-07,
[ADR 0181](adr/0181-the-contracts-speak-no-trade.md) O4-3), after the connectors (below). The
template, its two agents, two skills and evals are the `investment-research` plugin's content
(0.1.0, published in the `tranibor` source and shipped offline in the API image); `choregos-quant` is in
the plugin's own job image, and the runner image no longer carries it. A deployment that runs
investment research campaigns:

1. **Maps the job image.** Each release publishes and signs
   `ghcr.io/graalsystems/tranibor-investment-research:<version>`, built FROM that release's runner image.
   Map it under the name the template's job steps use, at the release's version, pinned by digest:

   ```yaml
   global:
     images:
       jobs: { investment-research: ghcr.io/graalsystems/tranibor-investment-research@sha256:… }
   ```

   Without it a campaign's first job step fails with `job_image_unknown`, without a retry. Move the
   digest with every upgrade, as the runner's: the job image carries that release's runner.
2. **Installs the plugin** in each organisation that runs campaigns (**Plugins** in the sidebar, or
   `defaultPlugins` in `global.plugins`), from the `offline` source the API image carries or from the
   `tranibor` source. A new project names the template
   `plugin:investment-research/investment-research`.
3. **Republishes the `campaign` workflow of an existing project.** A project born of the core's former
   template keeps the workflows it published, whose job steps name no image: they would run in the
   runner image, which no longer has `choregos-quant`, and fail. Publish the plugin's `campaign.yaml`
   over it (`PUT /projects/{id}/workflows/campaign` with `source: template`, or `choregos workflow
   push`), or add `image: investment-research` to its three job actors. Its readiness no longer compares
   its workflows with a template: the core does not ship it any more.

Nothing to do for a deployment that never used it: the runner image is one command lighter.

## Upgrading past 0.27.15: investment research is a plugin

**The `marketdata` connector family left the core** (S83-08,
[ADR 0181](adr/0181-the-contracts-speak-no-trade.md) O4-4). Its types (`stooq`, `yahoo`, `alphavantage`,
`tiingo`, `composite`) and their fake are now the extension of the `investment-research` plugin: the
distribution `tranibor-investment-research` (`plugins/investment-research/` of the core's repository, its
wheel attached to each release), loaded from the `tranibor.plugins` entry point by the API and the
workers ([Plugins, extensions and editions](site/build/plugins-and-trades.md)).

- **With the published images, nothing to do for the connectors**: the API and worker images install the
  extension, under the same kind, type names, configuration and secrets, so the organisation connectors
  already declared keep validating and serving. An image built from the source must install it too
  (`uv sync --all-packages` does, as `docker/api.Dockerfile`); without it building a `marketdata` connector fails
  with `no adapter … for marketdata`.
- **The five `connector.marketdata.*` setup procedures are the plugin's.** The core no longer serves them:
  an organisation that uses these connectors installs the `investment-research` plugin from the
  `tranibor` source (**Plugins** in the sidebar, or `defaultPlugins` in `global.plugins`), which brings
  them back under the same ids.
- A test or a demo that scripted the fake as `tranibor_adapters.FAKE_MARKETDATA` scripts
  `tranibor_investment_research.marketdata.fake.FAKE`.

## Upgrading past 0.27.15: the agent's isolation is one setting

**`choregos-orchestrator.runner.sandbox.agentIsolation` moved to `global.runner.agentIsolation`**
(S65-04d, [ADR 0146](adr/0146-the-runner-and-the-agent-do-not-share-a-container.md) §9). It said where
the coding agent runs (`process`, the runner's child; `container`, a container of its own) for the warm
pool alone. It is now the deployment's: the chart gives it to the API, the workers and the warm pool's
template as `TRANIBOR_RUNNER_AGENT_ISOLATION`. Under `container`, an executor that cannot start the
agent's container (it does not declare `separate_agent`) refuses each run at its start with
`agent_isolation_unavailable` and the reason, and a project's `/readiness` says the same sentence first
(`agent-isolation`); with `runner.customImageExecutor`, a run the warm pool cannot isolate goes to the
second executor when that one can. The chart refuses to render with the former key set (either value),
naming the new one: move the value, or remove it if it was `process`, the default.

**`k8s_job` and `local_docker` start the agent's container** (S65-04h). Under `container` a Job's pod gets
the agent's container as a native sidecar after the egress gate (Kubernetes 1.29 or later; an older cluster
is refused at the run's start), and Docker a second container in the runner's network namespace. The
runner's own container then requests `choregos-orchestrator.runner.ownResources` (250m and 512Mi, at most 1
CPU and 2Gi; the warm pool's template too) and the agent's takes `runner.limits` and the run's requests, as
the single container did: a namespace quota sees 1.25 CPU and 2.5Gi requested per run instead of 1 and 2Gi,
and a LimitRange judges each container. `tekton` and `aca` refuse `container`.

## Upgrading past 0.27.16: the ontology, the neutral names, the agent's own container

**The ontology is removed** ([ADR 0181](adr/0181-the-contracts-speak-no-trade.md), O4-1). The trial plugin
`tranibor-ontology` (formerly `choregos-ontology`), its compatibility shim, its console card, its MCP tools and
the `ontology:` extension of the `joiners-leavers` template are gone. It was off unless
`TRANIBOR_ONTOLOGY_TRIAL` was set, so an installation that never set it sees no change.

| What | What happens | What to do |
| :-- | :-- | :-- |
| `TRANIBOR_ONTOLOGY_TRIAL` | No longer read. | Remove it from `global.extraEnv` (or `.env`) **with or after** the upgrade, never before: on 0.27.16 or earlier, removing it where the branch was applied leaves `onto0003` in `alembic_version` with no revision to read it, and the migration Job fails. |
| Its tables `ontology_versions`, `managed_objects` (and `action_proposals`, left by `onto0002`) | The core migration `b4d6f8a0c2e5` drops them when they exist; their RLS policies and indexes go with them. Their content is not kept. | Export them first if you need what they hold. |
| Its rows in `alembic_version` (`onto0001` to `onto0003`) | The migration Job forgets them before anything else (Alembic could not read the table otherwise) and logs `retired_revisions_forgotten`. `python -m tranibor_api.migrate heads` shows the core's head only. | Nothing. |
| Actions it persisted (`origin: ontology`, effects `ontology.effet` / `ontology.preuve`, `params.ontologie`) <!-- lang: fr-ok --> | Read as before: the API, the console's action page and the audit log still show them, and the contract keeps `ontology` as an `origin` it reads and never writes. | One still pending can be rejected; approved, it fails on its effect, which nothing declares any more. |
| A plugin of your own that declared a template installer, tools for people or effects | The extension seam it used stays: nothing of it was specific to the ontology. | Nothing. |

The downgrade of `b4d6f8a0c2e5` does not create the tables again.

**Neutral names beside the former ones** ([ADR 0181](adr/0181-the-contracts-speak-no-trade.md), round C1).
The former names left in 0.29.0, earlier than planned: see "Upgrading to 0.29.0: the roles and fields of
round C1 have only their neutral names".

| What | What happens | What to do |
| :-- | :-- | :-- |
| The roles `developer`, `release_captain` | `contributor` and `approver` are their neutral names: a request may send either, both hold the same permissions, and a membership keeps the spelling its row holds. Writers switch to the new spelling in 0.29.0; 0.30.0 rewrites the remaining rows. | A script or a values file that names a role: switch it before 0.30.0. |
| The role groups `developers`, `release-captains` | `contributors` and `approvers` give the same roles. | Rename the groups at the identity provider before 0.30.0. |
| `WorkItem.pr_url`, `repository`, `repository_fixed`; `ProcessStep.writes_branch`; `WorkflowCatalogueEntry.needs_repository`; `ArtifactFlow.in_pull_request`; `first_pass_merge_rate` | Served beside `links` (`rel: change_request`), `workspace`, `workspace_fixed`, `writes_workspace`, `needs_workspace`, `in_change_request`, `first_pass_acceptance_rate`. | A client of the REST API reads the new names before 0.30.0. |
| The OpenAPI title | "Tranibor API". | Nothing. |

**The agent runs in a container of its own by default** (S65-04m, [ADR 0146](adr/0146-the-runner-and-the-agent-do-not-share-a-container.md)).
`global.runner.agentIsolation` now defaults to `container`: with values that say nothing, the API, the workers
and the warm pool's template are told `TRANIBOR_RUNNER_AGENT_ISOLATION=container`, the warm pool's pod and
`k8s_job`'s Job get the agent's sidecar after the egress gate, and the agent holds none of the run's
credentials (proved on a gVisor cluster with the real runner image, S65-04o). `process` stays a choice,
journaled on every run as `agent.isolation: process`.

| What | What happens | What to do |
| :-- | :-- | :-- |
| A deployment that already sets `global.runner.agentIsolation: container` | Nothing. | Nothing. |
| A deployment on `agent_sandbox`, `k8s_job` or `local_docker` that set nothing | Its next pods have two containers; the runner's requests `runner.ownResources` (250m, 512Mi) beside the agent's, so a namespace quota sees 1.25 CPU and 2.5Gi requested per run instead of 1 and 2Gi, and a LimitRange judges each container. | Check the quota and the LimitRange of the runs' namespace; or set `process` to keep the former pod. |
| A deployment on `tekton` or `aca` | Neither can start the agent's container: every run is refused at its start with `agent_isolation_unavailable`, and `/readiness` says so first. | Set `global.runner.agentIsolation: process`. |
| A cluster older than Kubernetes 1.29 | No native sidecar: `k8s_job` refuses each run before creating anything, and the warm pool's template needs native sidecars too. | Set `process`, or upgrade the cluster. |
| `docker compose`, `make demo`, a process started without the chart | Unchanged: the code's default, read when `TRANIBOR_RUNNER_AGENT_ISOLATION` is unset, stays `process`; the runner is told by its executor. | Set the variable to `container` to try the shape locally (`local_docker`). |

## Upgrading past 0.27.13: the egress gate

**Every agent pod waits for its egress policy** (S80-07f, [the egress gate](#the-egress-gate)). From
this release, `choregos-orchestrator.runner.egressGate.enabled` is `true`: the `k8s_job` pods and the
`agent_sandbox` template get a first init container that refuses to let the agent start while a direct
connection to `1.1.1.1:443` still succeeds. Before upgrading, check that your runner pods cannot reach
the outside directly (the chart's `choregos-runner-egress` does it when `networkPolicies.enabled`; a
platform team's own policies do it otherwise): where they can, every run now fails with exit 115, which
is the gate telling you the agents were not fenced. Where nothing applies NetworkPolicies on purpose,
set `egressGate.enabled: false`; where `1.1.1.1` is not the right outside address, set `egressGate.target`.

## Upgrading past 0.27.13

**The images and charts have two names** (S75-03, [ADR 0176](adr/0176-the-core-is-named-tranibor.md)
R3). From the first release after 0.27.13, each release publishes every image twice and every chart
twice, under the core's name and under the former one:

| Published | The name from now on | The former name, kept for the window |
| :-- | :-- | :-- |
| Images | `ghcr.io/graalsystems/tranibor-{api,orchestrator,web,tools,runner,laya,outpost}` | `ghcr.io/graalsystems/choregos-{…}` |
| Charts | `oci://ghcr.io/graalsystems/charts/tranibor`, `…/tranibor-outpost` | `…/charts/choregos`, `…/choregos-outpost` |

An image is one manifest list under both names (one digest), and each name carries its own keyless
signature from the release workflow of `graalsystems/tranibor`: a policy that verifies the signature of
`choregos-*` verifies `tranibor-*` with the same subject. To check one by hand (all fourteen references of 0.27.14 pass, each
signature recorded in Rekor):

```bash
cosign verify ghcr.io/graalsystems/tranibor-api:<version> \
  --certificate-identity https://github.com/graalsystems/tranibor/.github/workflows/release.yml@refs/tags/v<version> \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

A chart is packaged from one directory under each
name and renders the same objects under both (the objects' names do not follow the chart's), so moving a
release from `choregos` to `tranibor` changes its address and nothing else. Nothing changes by itself: the
chart's defaults still name the images `choregos-*`.

**The future name is `tranibor-*`.** Move when you can, in this order: first admit `tranibor-*` in your
admission policies beside `choregos-*` (`infra/policies/images.yaml` does; a policy that matches
`<registry>/tranibor-*` as a glob would also catch the plugin servers under
`<registry>/tranibor-agents/`, so name the components), then point each component's `image.repository`
(`choregos-api.image.repository: tranibor-api`, and `web`, `orchestrator`, `tools`,
`choregos-orchestrator.runner.image: tranibor-runner`) and the chart's address at the new names. The
former names stop being published two minor versions after the enterprise edition has moved, and the
chart's defaults switch before that; each step is announced here.

**The Python packages have two names too** (S75-02, ADR 0176 R2). The distributions and import
packages are `tranibor-<x>` / `tranibor_<x>`; each former `choregos-<x>` is an empty wheel that depends on
`tranibor-<x>` of the same version and makes `import choregos_<x>…` give the very same module (one
`DeprecationWarning` per package). 0.34.0 removed them (see "Upgrading to 0.34.0: the former Python
package names and environment variables are gone" above). Three things to know before you lean on the
former names on an earlier release:

- **They are for the runtime only.** The shims carry no `py.typed` and no stubs: a strict `mypy` reports
  `import-untyped` for every `choregos_*` import. Code you type-check imports `tranibor_*`.
- **`python -m choregos_<x>.<module>` fails on 0.27.14** (`'_AliasLoader' object has no attribute
  'get_code'`, #1899) and works from the release after it. Scripts, jobs and old values that run a module
  should name `tranibor_<x>.<module>` (`python -m tranibor_api.migrate`, as the chart's Job does).
- **Neither name set is on PyPI**: the wheels are the GitHub release's assets. Download them into one
  directory (`gh release download v<version> --repo graalsystems/tranibor --pattern '*.whl' --dir
  wheels`) and install both sets from it by path, in one command (`uv pip install wheels/*.whl`, or
  `pip install wheels/*.whl`); the third-party dependencies come from your index as usual. A shim wheel
  installed alone does not resolve: `choregos-api` depends on `tranibor-api==<version>`, which no index
  carries, so `uv` and `pip` look for it on PyPI and stop. Prefer the paths to `--find-links wheels`:
  nobody has claimed the `tranibor-*` names on PyPI, and a wheel named by path is the only candidate for
  its name, whereas `--find-links` still asks the index.

**The `staging` and `prod` presets enforce the run's API guard** (S80-03b,
[ADR 0144](adr/0144-the-run-s-api-answers-only-where-runs-are.md)). `values/staging.yaml` and
`values/prod.yaml` now set `choregos-api.internalApiGuard: enforce`: a request for `/api/v1/internal/*`
that arrives under a public hostname of the API gets the 404 of an unknown route, before any token is
read (`internal_api.refused`). Runs that call the in-cluster Service (`global.internalApiUrl`'s default,
`http://choregos-api:8000`) are not concerned. **If your runs call back through the public hostname**
(the `aca` executor, or a `global.internalApiUrl` you pointed at the API's public name), do one of two
things before upgrading: give them a run door and set `global.internalApiUrl` to it ("The run's API and
the run door"), or set `choregos-api.internalApiGuard: warn` in your values to keep the former behaviour.
When `global.internalApiUrl` is itself a public hostname with no door, the API does not apply `enforce`
anyway and says so at start-up (`internal_api.guard_not_enforced`), so those runs are not ended, but the
guard then refuses nothing. A relay or a script of yours that calls `/api/v1/internal` through the public
hostname is refused: read `internal_api.would_refuse` on the release you run now before upgrading. The
`dev`, `local` and `single-node` presets and the chart's default keep `warn`.

## Upgrading past 0.27.3

**The fakes are refused in staging and prod** (S80-03). `TRANIBOR_FAKES` (`global.fakes`, ADR 0005)
switches the whole platform to its in-memory fakes: on, the egress control only warns and the API's secret
store is an in-memory one when no key is configured. Nothing refused it in a serious environment. Now, when
`TRANIBOR_ENV` (`global.environment`) is `staging` or `prod`: the chart fails to render with `global.fakes`
on, or with `TRANIBOR_FAKES` in `choregos-orchestrator.runner.env`, naming the value; the API, the outposts'
door served alone and the orchestrator's workers refuse to start, naming both settings; the runner exits
with code 120 (`FAKES_IN_PRODUCTION`) before it runs anything. The workers now hand every run the
deployment's `TRANIBOR_ENV`, which is how the runner knows. A bench (`values/dev.yaml`, `values/local.yaml`,
`docker compose`, `make demo`, the end-to-end suite) runs as before: none of them says `staging` or `prod`.
A deployment with `global.environment: prod` and `global.fakes: true` was running on fakes: turn them off
and give it its real dependencies and its secrets key (`secrets-keks`) before upgrading.

A workflow may no longer name an agent of kind `external` — a client of the MCP door — as a step's actor
([ADR 0163](adr/0163-a-client-prepares-a-person-s-decision-the-person-decides.md) §1, S65-20). Such a
workflow ran the client's version as if the platform ran it. After the upgrade its next publication is
refused (422), and a run of it fails before it starts with the agent named; name a person for the step
instead. Look for one before upgrading:

```sql
SELECT p.slug AS project, w.name AS workflow, w.version, a.slug AS agent
FROM workflow_defs w
JOIN projects p ON p.id = w.project_id
JOIN LATERAL jsonb_each(w.json::jsonb -> 'actors') AS actor(name, spec) ON true
JOIN agents a ON a.org_id = p.org_id AND a.kind = 'external'
  AND a.slug = split_part(actor.spec ->> 'agent', '@', 1)
WHERE w.is_active;
```

No row: nothing to do. The rule needs no migration.

**The audit log becomes a hash chain, append-only** (S80-05, [ADR 0182](adr/0182-the-audit-log-is-a-hash-chain-the-database-keeps.md)).
The migration `e2a4c6b8d0f3` adds `seq`, `prev_hash` and `hash` to `audit_log`, the tables
`audit_chain_heads` and `audit_checkpoints`, and the triggers that link every new entry and refuse an
update or a delete; it revokes `UPDATE` and `TRUNCATE` on `audit_log` and `audit_checkpoints` from every
role, the API's own included. It chains the entries that exist, once, in one transaction that holds
`audit_log` locked: until it commits, the pods still serving wait to write an audit entry. Count them
first (`SELECT count(*) FROM audit_log`); a log of millions of rows takes minutes, and a
`VACUUM (ANALYZE) audit_log` afterwards reclaims the rows the chaining replaced. A script that empties or
edits the log as the API's role is refused from then on. A full restore of a `pg_dump` creates the
triggers after the data, as the dump orders them; a data-only restore into a migrated schema must run as
the database's administrator with `pg_restore --disable-triggers`, or the restored entries are linked
again on arrival. Its downgrade drops the chain. Then walk it, and start keeping signed checkpoints outside the database
([the audit log as evidence](security.md#the-audit-log-as-evidence)).

**The GitHub App can be created from the console** (S70-21, [ADR 0167](adr/0167-the-github-app-is-created-from-a-manifest.md)). A platform administrator registers it on GitHub from a manifest; its credentials are sealed in the new table `github_app_registrations` (created empty by the migration). Nothing to do for a deployment whose settings name the App: they still win. To use it, keep `secrets-keks` configured ([the GitHub App](#the-github-app)).

**The re-link switch becomes a window** (S70-20, [ADR 0164](adr/0164-a-change-of-identity-provider-re-links-accounts-in-a-time-boxed-window.md)).
`choregos-api.oidcRelinkVerifiedEmail` (`TRANIBOR_OIDC_RELINK_VERIFIED_EMAIL`) is gone: `true` fails the
render and refuses the API's start, naming `choregos-api.oidcRelinkUntil`, an instant at most 31 days
ahead ([Changing the identity provider](#changing-the-identity-provider)). A deployment that left it at
`false`, the default, has nothing to do. A migration adds the nullable column `users.oidc_issuer`, and every
sign-in through an OIDC provider records its issuer from then on.

**A decision or a confirmation needs the person's session** (S67-06, [ADR 0154](adr/0154-the-terminal-is-a-surface-of-the-platform.md) §7, G10).
Deciding a human step, deciding or settling a governed action, approving a release, deciding an agent
release, and confirming or refusing a write an assistant proposed are accepted from the console (cookie), an
embedded frame's token and a developer surface's session (`choregos login`), and refused with `403` and the
code `decision_requires_session` for an API token (a machine account's, an MCP or A2A client's included), a
run token and an outpost. Governed actions, releases and agent releases already refused a token that carries
no sign-in; what changes is a token minted from a person's sign-in, which no longer decides in their place.
Two routes took a token before and a client may rely on it: `POST /work-items/{id}/decisions` (`postDecision`)
and `POST /me/conversations/{id}/actions/{action}/confirm|refuse`. **For one minor version only**, keep them
open with `TRANIBOR_LEGACY_DECISION_ROUTES=post_decision,conversation_actions` (either name alone is fine;
through `global.extraEnv`): the old behaviour is restored on exactly those routes, and a name that is neither
is refused at start. Remove the setting once the clients sign in with `choregos login` or decide from the
console; the next minor removes it. Before upgrading, look in the audit log for decisions made by a token:
`workitem.decision` or `assistant.action.confirm` entries whose actor is a machine account.

**Four more routes need the person's session** (#1926, [ADR 0154](adr/0154-the-terminal-is-a-surface-of-the-platform.md)
§7, amendment of 2026-11-19): the ones that widen what a run or the platform may do. Approving or refusing an
egress request (`approveOrgEgressRequest`, `refuseOrgEgressRequest`), approving a plugin install
(`approvePluginInstall`), approving a skill version (`approveSkillVersion`) and deciding an assistant's
knowledge update (`decideAssistantKnowledgeUpdate`) are refused with `403` and `decision_requires_session` for
an API token, a machine account, a run token and an outpost. The console already uses its cookie and the
`choregos` CLI calls none of them, so only a script that decided with a token is affected. Device requests and
pending memory are unchanged. **For one minor version only**, `TRANIBOR_LEGACY_DECISION_ROUTES` also takes
`egress_requests`, `plugin_installs`, `skill_versions` and `assistant_knowledge_updates` (a comma-separated
list with the two names above; anything else is refused at start). Before upgrading, look in the audit log for
egress, plugin-install, skill-version and knowledge-update decisions made by a machine account.

## Upgrading to 0.27

One permission changes. The API now deletes the objects of a task artifact it erases or purges (an assistant's
task output, S63-24), where 0.26 left them to the bucket's lifecycle rule.

| What | Why | What to do |
| :-- | :-- | :-- |
| `s3:DeleteObject` on the object store's bucket and prefix | The erasure of a person's or a subject's data (S63-16) and the retention purge delete the bytes before the rows. A store that refuses the delete fails the erasure (502, nothing erased) and keeps the expired rows for the next purge pass. | Add the permission to the credentials of `objectStore.secretRef` (an IAM policy, or the MinIO/RustFS policy of the key). A lifecycle rule on the bucket is no longer needed for this, and stays harmless. No migration. |

## Upgrading to 0.26

0.26.0 brings assistants (stream S63, ADRs 0133-0140): a plugin may ship one, an organisation installs it
for an audience, and people converse with it in the console, through the MCP door or in an embedded
frame. Nothing changes for an organisation that installs no assistant. The migrations run with the
chart's job as usual; what an operator does:

| What | Why | What to do |
| :-- | :-- | :-- |
| `TRANIBOR_TOKEN_EXCHANGE_AUDIENCES` | The audiences a person's token may be exchanged for (`user_exchange`, ADR 0135). Unset, a connector's editor chooses any audience the identity provider allows. | Set it in `global.extraEnv` to a JSON list of your sources' audiences before binding a need under `user_exchange` ([security](security.md), "Review of the person's identity"). |
| `TRANIBOR_TOKEN_EXCHANGE_SCOPES` | The scope sent with an exchange, by audience (a JSON object, e.g. `{"analytics-mcp": "analytics-mcp"}`). Unset, no scope is sent. | Keycloak grants an audience only through a scope the request names or a default scope of the client: name the scope here and keep it optional on the client, so the source's audience is not in every token the console is issued. |
| The identity provider | `user_exchange` needs token exchange (RFC 8693) enabled for the API's client and limited to the sources' audiences; a standing delegation (ADR 0137) needs `offline_access`, bounded and revocable offline sessions: with Keycloak, `offline_access` an optional client scope of the API's client (the exchange client), since Keycloak issues no offline token by token exchange and the person agrees at the provider through the console's own sign-in, on the redirect URI it already has; a delegation longer than the realm's offline session maximum (`offlineSessionMaxLifespan`) stops holding at that limit, and the person agrees again ([declare the limit](#how-long-an-offline-session-lives)). The sign-in token a `user_exchange` source draws from lives as long as the single sign-on session (a Keycloak refresh token dies with it: idle about 30 minutes, at most about 10 hours by default), after which a member signs in again (the link the discussion shows); adding `offline_access` to the sign-in scopes (`TRANIBOR_OIDC_SCOPES`) lengthens it, an operations decision. The tenant-provider sign-in does not seal that token yet: `user_exchange` cannot serve those members. | Configure the realm; nothing changes for deployments without assistants. |
| Open sessions of `/responses` | The migration that makes sessions durable closes the sessions open at upgrade time (`reason: migrated`, their spend booked). | Upgrade outside working hours if hosted prompt agents are in use. |
| Connected accounts | Accounts are now bound to the authorization server the person consented to (`provider_digest`). | Accounts made before 0.26 (none outside a test deployment) are connected again once. |
| Conversation suites (ADR 0140) | An installed assistant's conversation suites gate the promotion of its agent version: the platform plays them through the gateway and a judge model scores their rubrics (`conversation_judge_model`, else the `strong` model profile). | With no gateway key, a version whose assistant ships suites is refused promotion with the reason; `conversation_suites_require_model=false` opts out (no check then). |
| The embedded component | A host page frames `/embed/assistants/{org}/{installation}` only from the installation's `config.embed_origins`. | List the host origins in the installation's configuration; nothing else to deploy. |

The standing delegation (ADR 0137) is shipped but its ADR stays `proposed` until the works council's
opinion and the data protection impact assessment of the deploying organisation: do not offer delegated
tasks to people before then.

## Upgrading to 0.24

0.24.0 removes every external French alias whose window closed with 0.23.0 (S45-49,
[ADR 0098](adr/0098-english-everywhere-finished.md) 'Windows'). Each one warned, or was documented as
deprecated, from 0.21 to 0.23. Nothing is aliased any more: a former name below fails (an
`ImportError`, an `AttributeError` or a `TypeError` for a Python name, a refused catalogue, a 401 for
the Tekton sink) or has no effect (an environment variable, a label, a tool key). Switch to the
replacement before upgrading. Kept on purpose, and not listed: Temporal patch ids, the French activity
and signal wire names, the readers of persisted rows and histories (ADR 0098 §4), the entry-point
group `choregos.plugins`, the Grafana dashboard uids and the French ticket fixture
`py-rounding-bug-fr`. <!-- lang: fr-ok -->

### Operators: deployment, chart and contract

| Removed | Replacement | What to do |
| :-- | :-- | :-- |
| `TRANIBOR_ESSAI_ONTOLOGIE=1` | `TRANIBOR_ONTOLOGY_TRIAL=1` | Rename it in `global.extraEnv` (or `.env`): the former variable no longer activates the ontology extension. <!-- lang: fr-ok --> |
| `CONNECTOR_DEMO_JETON` | `CONNECTOR_DEMO_TOKEN` | Rename it: the former variable is no longer read, and a demo fakes process with only it set asks for no token. <!-- lang: fr-ok --> |
| `python -m tranibor_api.migrer` | `python -m tranibor_api.migrate` | Change a custom migration command; the chart already runs the new one. <!-- lang: fr-ok --> |
| `choregos-admin = tranibor_api.outils:main`, `tranibor_api.outils` | `tranibor_api.admin_cli:main`, `tranibor_api.admin_cli` | The `choregos-admin` script already points at the new module. <!-- lang: fr-ok --> |
| `python -m tranibor_core.catalogue_d_agents.evals` | `python -m tranibor_core.agent_catalogue.evals` | Change a scheduled eval job. <!-- lang: fr-ok --> |
| `python -m tranibor_adapters.fakes.serveur` | `python -m tranibor_adapters.fakes.server` | Change your own container command of the demo fakes; the chart already runs the new one. <!-- lang: fr-ok --> |
| `outils:` (top-level key of the tool catalogue) | `tools:` | Rename the key: a catalogue with the former key is refused at load. <!-- lang: fr-ok --> |
| `…/api/v1/webhooks/tekton?jeton=<secret>` | `…/api/v1/webhooks/tekton?token=<secret>` | Change the Tekton CloudEvents sink URL: the former parameter is no longer read, so the sink gets a 401. <!-- lang: fr-ok --> |
| The `legacy_alertname` label on `ChoregosApi5xxErrors`, `ChoregosRunPending`, `ChoregosDailyBudgetHigh` and `ChoregosTrainFrozen` | `alertname` with the English name | Rewrite an Alertmanager route, inhibition or silence that matched `legacy_alertname`. |
| `docs/runbooks/montee-temporal.md` (redirect stub) | `docs/runbooks/temporal-upgrade.md` | Nothing for the chart's alerts, whose `runbook_url` is English; fix a bookmark or a hand-written annotation. <!-- lang: fr-ok --> |
| `docs/runbooks/perte-de-noeud.md` (redirect stub) | `docs/runbooks/node-loss.md` | Same. <!-- lang: fr-ok --> |
| `docs/runbooks/restauration-postgres.md` (redirect stub) | `docs/runbooks/postgres-restore.md` | Same. <!-- lang: fr-ok --> |
| `docs/runbooks/run-bloque.md` (redirect stub) | `docs/runbooks/stuck-run.md` | Same. <!-- lang: fr-ok --> |
| `docs/runbooks/train-gele.md` (redirect stub) | `docs/runbooks/train-frozen.md` | Same. <!-- lang: fr-ok --> |
| `docs/runbooks/webhook-perdu.md` (redirect stub) | `docs/runbooks/lost-webhook.md` | Same. <!-- lang: fr-ok --> |
| `docs/runbooks/rotation-secrets.md` (redirect stub) | `docs/runbooks/secret-rotation.md` | Same. <!-- lang: fr-ok --> |
| `GET /runs/{id}/access`: `evenements`, `deduites`, `acces` (with `acces[].motifs` and the nature `autre`) | `events`, `inferred`, `access` (with `access[].reasons` and the nature `other`) | Read the English fields; the former ones are no longer served nor in the contract. <!-- lang: fr-ok --> |
| `deprecated_code` on a workflow issue and on a problem's `errors[]` (`role.playbook_introuvable`) | `code` (`role.playbook_not_found`) | Match on `code`; the field is no longer served nor in the contract. <!-- lang: fr-ok --> |
| A stored eval matrix or schedule naming a fixture by its French name (`py-bug-arrondi`, `py-remise-volume`, `py-test-manquant`, `py-hors-perimetre`, `py-refactor-sans-regression`, `node-slug-longueur`) | `py-rounding-bug`, `py-volume-discount`, `py-missing-test`, `py-out-of-scope`, `py-refactor-without-regression`, `node-slug-length` | Rename it: a former name plays no ticket any more (`FORMER_FIXTURE_NAMES` is gone). <!-- lang: fr-ok --> |
| The workflow editor's draft kept by a tab under `choregos.brouillon.<project>.<workflow>` | `choregos.draft.<project>.<workflow>` | Nothing: a draft left in a tab's storage by a console older than 0.21 is no longer resumed. <!-- lang: fr-ok --> |

### Extension authors: the extension and edition API

Every name below raised a `DeprecationWarning` naming its replacement until 0.23.0; it is now gone.
The choregos-ee coordination is [#1229](https://github.com/graalsystems/tranibor/issues/1229).

| Removed | Replacement |
| :-- | :-- |
| module `tranibor_api.greffons` | `tranibor_api.extensions` <!-- lang: fr-ok --> |
| `declarer_un_routeur`, `routeurs_declares`, `reinitialiser` | `declare_router`, `declared_routers`, `reset` <!-- lang: fr-ok --> |
| `declarer_une_section_d_administration`, `sections_declarees`, `chemins_d_une_section` | `declare_admin_section`, `declared_sections`, `section_paths` <!-- lang: fr-ok --> |
| `FournisseurDOutils`, `declarer_un_fournisseur_d_outils`, `fournisseurs_d_outils` | `ToolProvider`, `declare_tool_provider`, `tool_providers` <!-- lang: fr-ok --> |
| `FournisseurHumain`, `declarer_des_outils_pour_les_humains`, `fournisseurs_humains` | `HumanToolProvider`, `declare_human_tools`, `human_tool_providers` <!-- lang: fr-ok --> |
| `declarer_un_installateur_de_gabarit`, `installateurs_de_gabarit` | `declare_template_installer`, `template_installers` <!-- lang: fr-ok --> |
| `GESTES`, `DemandeDeGeste` (and its `.geste`, `.cible`), `GesteRefuse` (and its `.raison`) | `GESTURES`, `GestureRequest` (`.gesture`, `.target`), `GestureRefused` (`str(refusal)`) <!-- lang: fr-ok --> |
| `GestureRefused` natures `interdit`, `conflit` | `forbidden`, `conflict` (a former one is a `ValueError`) <!-- lang: fr-ok --> |
| `declarer_un_controle_de_geste`, `controler`, `reinitialiser_les_controles` | `declare_gesture_check`, `check_gesture`, `reset_gesture_checks` <!-- lang: fr-ok --> |
| `_ROUTEURS`, `_FOURNISSEURS_D_OUTILS`, `_FOURNISSEURS_HUMAINS`, `_INSTALLATEURS`, `_CONTROLES`, `_televersements` | `_ROUTERS`, `_TOOL_PROVIDERS`, `_HUMAN_TOOL_PROVIDERS`, `_INSTALLERS`, `_GESTURE_CHECKS`, `_uploads` <!-- lang: fr-ok --> |
| keywords `lister=`, `appeler=`, `en_attente=` (and the attributes of the same names) of the tool providers | `list_tools=`, `call_tool=`, `pending=` <!-- lang: fr-ok --> |
| `ecriture: true` in a tool announced by a human tool provider | `write: true` (the former key has no effect: the tool is a read) <!-- lang: fr-ok --> |
| module `tranibor_api.effets` | `tranibor_api.effects` <!-- lang: fr-ok --> |
| `EffetRefuse`, `ContexteEffet`, `Executer` | `EffectRefused`, `EffectContext`, `Execute` <!-- lang: fr-ok --> |
| `declarer_un_effet(..., politique=)`, `politique_de_l_effet`, `effet`, `effets_declares`, `rendre`, `reinitialiser` | `declare_effect(..., policy=)`, `effect_policy`, `effect`, `declared_effects`, `render`, `reset` <!-- lang: fr-ok --> |
| `tranibor_core.quotas`: `DEFAUT`, `Fournisseur`, `declarer_un_quota`, `quota_pour`, `reinitialiser`, `Quota(memoire=)`, `Quota.memoire` | `DEFAULT`, `QuotaProvider`, `declare_quota`, `quota_for`, `reset`, `Quota(memory=)`, `Quota.memory` <!-- lang: fr-ok --> |
| `tranibor_core.admission`: `DemandeDeRun`, `AdmissionRefusee`, `Controle`, `declarer_une_admission`, `admissions_declarees`, `verifier`, `reinitialiser` | `RunRequest`, `AdmissionRefused`, `AdmissionCheck`, `declare_admission`, `declared_admissions`, `check`, `reset` <!-- lang: fr-ok --> |
| `tranibor_core.secrets`: `SecretIntrouvable`, `declarer_un_resolveur` | `SecretNotFound`, `declare_resolver` <!-- lang: fr-ok --> |
| `tranibor_api.edition`: `COMMUNAUTAIRE`, `ENTREPRISE`, `declarer(..., fonctions=)`, `declarer_le_mappeur_de_groupes`, `mappeur_de_groupes`, `courante`, `fonctions`, `est_entreprise` | `COMMUNITY`, `ENTERPRISE`, `declare(..., features=)`, `declare_group_mapper`, `group_mapper`, `current`, `features`, `is_enterprise` <!-- lang: fr-ok --> |
| `tranibor_api.edition`: `SessionRefusee`, `declarer_une_validation_de_session`, `validations_de_session`, `declarer_un_administrateur_de_plateforme`, `administrateurs_de_plateforme`, `reinitialiser` | `SessionRefused`, `declare_session_validation`, `session_validations`, `declare_platform_administrator`, `platform_administrators`, `reset` <!-- lang: fr-ok --> |
| `Principal.authentifie_le` | `Principal.authenticated_at` <!-- lang: fr-ok --> |
| module `tranibor_api.migrer` (with `emplacements_des_greffons`, `GROUPE_DE_MIGRATIONS`), `configuration(avec_les_greffons=)` | `tranibor_api.migrate` (`extension_locations`, `MIGRATIONS_GROUP`), `configuration(with_extensions=)` <!-- lang: fr-ok --> |
| package `tranibor_core.catalogue_d_agents` (and `.evals`): `EntreeDuCatalogue`, `DOSSIER`, `entrees`, `entree`, `skills_du_catalogue`, `fichiers_de_la_skill` | `tranibor_core.agent_catalogue` (and `.evals`): `CatalogueEntry`, `FOLDER`, `entries`, `entry`, `catalogue_skills`, `skill_files` <!-- lang: fr-ok --> |
| module `tranibor_adapters.fakes.serveur` | `tranibor_adapters.fakes.server` <!-- lang: fr-ok --> |
| module `tranibor_contracts.issue_codes` (`RENAMED_ISSUE_CODES`, `canonical_issue_code`, `deprecated_issue_code`) | none: issue codes are English only <!-- lang: fr-ok --> |
| `tranibor_core.compat.EXTERNAL_ALIAS_REMOVAL` | none: pass the release to `alias_names(..., removed_in=)` |

## Upgrading to 0.21

Read this page top to bottom before upgrading from 0.20.x: each item below can stop a start, fail a
render or change what runs, and says how to see it and what to do. The identifier renames of the
chart are not repeated here: they are in [Renamed in 0.21 (ADR 0098)](#renamed-in-021-adr-0098).

### Session secret (S47-01)
The API refuses to start when `TRANIBOR_SESSION_SECRET` is empty. On a deployed instance (staging or
prod, or a public or API URL over https) it also refuses a secret shorter than 32 bytes or the
published default. You see it in the API pod's log at start-up. Generate one with
`openssl rand -base64 48` before upgrading. Only the API checks it; the workers and the Jobs do not.
`TRANIBOR_SESSION_SECRET_PREVIOUS` (rotation) in `global.extraEnv` now fails the render: use the
`session-secret-previous` key of the API secret, or `externalSecrets.sessionSecretPrevious`. Sign-ins
in flight at the upgrade (10 minutes at most) fail once; session cookies of the previous release
keep working for one release.

### Trusted proxies (S47-02)
The sign-in and webhook rate limit keys on the address the nearest trusted proxy saw, not on the
client-written `X-Forwarded-For`. `choregos-api.trustedProxyCidrs` defaults to the private ranges.
If a load balancer, CDN or WAF with public addresses sits in front of the API, add its ranges, or
every client behind it shares one window. On-prem, narrow the list to your proxies. The limit
applies per replica.

### CORS origins (S47-03)
The chart renders `TRANIBOR_CORS_ORIGINS`, and the API refuses cross-origin cookie mutations. A
`TRANIBOR_CORS_ORIGINS` in `global.extraEnv` fails the render: move it to `choregos-api.corsOrigins`
(a list). Left empty, it defaults to the console's public URL.

### OIDC discovery and subject binding (S47-04, ADR 0100)
OIDC discovery is mandatory and its `issuer` must equal `TRANIBOR_OIDC_ISSUER`; the Keycloak
fallback is gone and a failed discovery answers 503, retried at the next sign-in. A provider
without discovery needs `choregos-api.oidcEndpoints` (all three endpoints). A console sign-in is
bound to the provider's `sub`, and an address the provider reports as `email_verified: false` never
links, renames or creates an account (`choregos-api.oidcRequireEmailVerified`, default true). To
migrate the instance's provider, set `choregos-api.oidcRelinkVerifiedEmail: true` temporarily, then
back to `false` (replaced after 0.27.1 by a window, `choregos-api.oidcRelinkUntil`: [Changing the
identity provider](#changing-the-identity-provider)). Accounts created before this change are not migrated.

### Roles from the identity provider (S47-05)
An IdP sign-in now removes the organisation roles it granted (`memberships.source` `idp`) and no longer maps; roles
granted by administrators stay. Roles that the provider withdrew before the upgrade are not
revoked retroactively: review them once from the members page.

### Governance the platform does not enforce (S47-11, ADR 0101)
A policy that sets `approvals.*`, `attempts.default_max` or `review.require_human_for_risk` is
refused with 422 when saved or when a project is created from a template; a workflow with
`review.humans` or review agents other than the `by` actor is invalid. Stored documents keep
loading. The `advanced` template is version 3 and no longer promises a maintainer review. Remove
the keys from the policies you write.

### Catalogue tools need `read_only` (S47-12)
A POST or MCP catalogue tool without `read_only: true` is no longer listed or callable. Mark pure
readers `read_only: true`; move writers to an organisation MCP connector.

### Webhooks and tracker commands (S47-13, S47-14, S47-38, ADR 0102)
- Unsigned GitHub and Tekton webhooks are refused on any https instance, even with
  `TRANIBOR_ENV=dev`: set `TRANIBOR_GITHUB_WEBHOOK_SECRET` and `TRANIBOR_GENERIC_WEBHOOK_SECRET`.
- A `/choregos ...` comment on a tracker ticket no longer reaches the workflow: Tranibor replies with
  a console link and audits it. A webhook for an ended interpreter no longer fails.
- `/choregos pause|resume|stop` in a signed GitHub delivery applies with the rights of the member
  whose GitHub numeric user id an organisation administrator linked. Decisions still need the console.
- Moving a card on a GitHub Projects or Jira board no longer moves the work item: move it from the
  console. The board follows Tranibor, not the reverse.

### Project allowlist of backends (S47-20)
`agent.allowed_backends` is now enforced at stage start. A stage on a backend the project does not
list escalates with "the agent backend `x` is not one this project allows". Check existing projects
before upgrading: a project seeded with `['opencode']` whose workflow names a claude-code actor is
refused.

### MCP gateway (S46-09, S46-12, ADR 0105)
Nothing changes unless `global.mcpGateway` is set (an organisation's own gateway, never part of this
chart). When it is:
- `global.mcpGateway.internalHosts` is rendered as `TRANIBOR_MCP_GATEWAY_INTERNAL_HOSTS`: the exact
  host names the platform treats as the gateway. The API refuses them as a run's destination and
  lets the platform itself call them.
- `namespace`, `podLabels` (in-cluster) or `cidrs` (external) and `ports` open egress for the `api`
  and `workers` families, and `hosts` are appended to those families of `egress.ceiling`, when
  declared. Runners never get them, and the opening is revoked when the organisation moves or
  deletes the gateway.
- An organisation whose gateway is in `required` mode can no longer declare or call direct `mcp`
  connectors. Organisation connectors that are plugin servers (`org_connectors.plugin_server` set)
  are exempt: they run in the cluster, run by the platform, and are not upstreams. `mcp-gateway`
  connectors are called through the gateway with the signed identity of the call.

### Changes merged after 0.20.6
- **Runner confinement** (ADR 0094): the runner confines the agent with Landlock by default.
  `TRANIBOR_RUNNER_CONFINEMENT` in the chart's `runner.env` is `off`, `best_effort` (default) or
  `enforce`; `enforce` on a kernel without Landlock ends the run with exit code 90. The run's
  journal records `agent.confinement`. See [usage](usage.md).
- **Plugins** (ADR 0093): `global.plugins.sources`, `defaultPlugins` and `offline` are rendered into
  the ConfigMap `choregos-plugins` (`TRANIBOR_PLUGINS_CONFIG`); an unusable configuration stops the
  API at start-up. See [Plugins](#plugins).
- **Plugin servers** (ADR 0096): `global.plugins.servers.enabled`, `namespace` and `registries` give
  the API a Role in the `choregos-plugins` namespace, under the Kyverno policy
  `infra/policies/plugin-servers.yaml`. See [Plugin servers](#plugin-servers).

## Operating it

What the chart does for a multi-node installation, and the knobs behind it:

| Concern | Mechanism | Value |
| :-- | :-- | :-- |
| A node drain must not take the API, the front or a worker queue down | one `PodDisruptionBudget` per component, and per orchestrator queue — rendered only when there is more than one replica (a budget on a single replica blocks the drain and protects nothing) | `tranibor-api.podDisruptionBudget`, `tranibor-web.podDisruptionBudget`, `tranibor-orchestrator.podDisruptionBudget` |
| Two replicas must not share a node | pod anti-affinity on `kubernetes.io/hostname`: `soft` (preferred, the default — a one-node bench still schedules), `hard` (one replica per node, or no pod), `none` | `global.antiAffinity` |
| The database must not be exhausted under load | a **bounded** connection pool per process: at most `size + maxOverflow` connections, a short wait beyond. Size PostgreSQL's `max_connections` as (API replicas + workers) × (size + maxOverflow), plus room for migrations and an operator | `global.database.pool.{size,maxOverflow,timeoutSeconds}` |
| A serious environment must not run on bench dependencies | the chart **refuses to render** in `staging` and `prod` when any `embedded` dependency, `devSecrets`, `devLogin`, `demoFakes`, the fakes (`global.fakes`) or fakes handed to every run (`tranibor-orchestrator.runner.env.TRANIBOR_FAKES`) is on, and names the value; the API, the outposts' door, the workers and the runner refuse to start on `TRANIBOR_FAKES` there too (S80-03) | `templates/guard.yaml`, `tranibor_core/production.py` |
| A worker must not stay attached to a dead node | tolerations of 20 s instead of Kubernetes' 300 s | `tranibor-orchestrator.unreachableTolerationSeconds` |
| A release must not stall the runs in flight | a worker told to stop takes no more work, lets its activities finish for 20 s, then cancels them, and Temporal hands them to another worker at once. A worker killed without a word is only noticed at an activity's heartbeat or time limit (5 min for the wait of a run) | `orchestrator.terminationGracePeriodSeconds` (45), above `TRANIBOR_WORKER_GRACEFUL_SHUTDOWN_S` (20) |
| A worker pod's load is bounded, and the bound is yours to set | the Temporal worker's slots, as `TRANIBOR_WORKER_MAX_CONCURRENT_ACTIVITIES` / `_WORKFLOW_TASKS` / `_LOCAL_ACTIVITIES` and `TRANIBOR_WORKER_MAX_CACHED_WORKFLOWS`. Defaults 20 / 100 / 100 / 1000, the values the worker always had. The runs an `executor` pod follows, waiting or at work, have a bound of their own, `TRANIBOR_WORKER_MAX_CONCURRENT_WAITS` (200): times the executor replicas, it bounds the simultaneous runs (200 × 2 = 400 by default), and they take no slot of the activities that prepare, start, stop and close runs ([ADR 0371](adr/0371-a-run-that-waits-should-not-hold-a-slot-of-the-runs-that-work.md)). The pod serves their queue, `executor-wait`, beside `executor`: nothing to declare. Rolled back to a release before that queue, a run in flight is followed again after about ten minutes (0.34.8), or fails (0.34.7 and before: let the runs end first). A pod's activities share its database pool (`global.database.pool`, 10 + 5): when they outnumber it, they wait up to `TRANIBOR_WORKER_DB_POOL_TIMEOUT_S` (120 s, bounded by each activity's own deadline) for a connection, where they used to fail after the API's 10 s (#2331), and the pod's start logs `worker.activities_outnumber_connections` with both numbers | `tranibor-orchestrator.concurrency.{activities,waits,workflowTasks,localActivities,cachedWorkflows}`, overridden per queue by `queues[].concurrency` |
| A run's outcome must reach its work item within seconds, not at the executor's next poll | `await_run` asks the executor how the run stands every `heartbeat_seconds` (60 s), and between two of those asks it reads the run's row every `TRANIBOR_RUN_RESULT_POLL_SECONDS` (1 s by default; `0` turns the read off; 5 s while the run is still in the queue): the runner posts its result before its pod ends, so the outcome is applied within about a second of the post. The run's diff is collected beside its spend and outcome, not after them. What remains is the settling activities themselves, most of them on the `tracker` queue's worker: measured on 2026-12-17, that worker (500m, one replica, beside the trackers' reconciliation loops) was CPU-throttled in 80 to 92 % of its scheduling periods, and its activities spent most of their time before their first call to the forge. Give it the CPU of the other queues when the settling lags ([ADR 0328](adr/0328-a-run-s-end-is-read-from-its-result-not-from-the-executor-s-poll.md)) | `TRANIBOR_RUN_RESULT_POLL_SECONDS` in the workers' environment (no chart value: the default serves); `tranibor-orchestrator.queues[name=tracker].resources` |
| An agent must not reach the Internet except where the policy says | in **per-project runner namespaces** the provisioning deploys a **Squid proxy per project** with the policy's `allow_domains` (project-level, host-level, no per-agent wall), and every agent pod gets `HTTPS_PROXY` pointing to it. No allowed domain, no proxy, no door. In the **release namespace** (the `agent_sandbox` executor) the chart's **`choregos-egress`** proxy is per run: it knows which run is calling, applies the agent ∩ project ∩ organisation network, and reports every decision ([ADR 0070](adr/0070-network-access-is-bounded-and-enforced-per-run.md)) | `policy.sandbox.network.allow_domains`, `tranibor-orchestrator.runner.egressProxy` (empty on a bench), `runner.egressImage` to pin by digest; `global.egress.*` for `choregos-egress` |
| Temporal must be restorable | it holds the position of every ticket in flight; `docs/runbooks/temporal-backup.md` says what to copy and how to reconcile afterwards | — |

The proxy is the honest part of "egress allowlist": before 2026-09-25 the NetworkPolicy
opened a `choregos-egress` namespace that no chart delivered, and the allowlist was an
annotation. It is verified on a cluster (`tests/cluster/test_egress_proxy.py`: an
allowed domain answers 200 through the proxy, any other gets 403 from Squid).

### The per-run egress proxy (`tranibor-egress`)

`global.egress.enabled: true` renders a Deployment and a Service named `tranibor-egress` in the release
namespace, from the API image (`python -m tranibor_api.egress`), with a restricted pod (non-root,
read-only root file system, all capabilities dropped, `RuntimeDefault` seccomp, no service account
token). Nothing is rendered by default.

| Value | Default | What it does |
| :-- | :-- | :-- |
| `global.egress.enabled` | `false` | renders the proxy, makes the orchestrator set `TRANIBOR_RUNNER_EGRESS_AUTH=run` (the runner then presents its run id and run token as proxy credentials) and opens runner pods to it |
| `global.egress.replicas` | `1` | rates are counted per replica: with N replicas a rate is up to N times looser |
| `global.egress.port`, `healthPort` | `3128`, `8081` | the proxy and its `/healthz` |
| `global.egress.ports` | `[443, 80]` | the destination ports a tunnel may open (`CONNECT` and plain HTTP); anything else is refused |
| `global.egress.denyDomains` | `[]` | hosts no run may reach, for the whole deployment: the proxy and the API (`TRANIBOR_NETWORK_INSTANCE_DENY`) both read it |
| `global.egress.cacheSeconds` | `60` | how long a run's network is cached: a revoked agent or a changed ceiling applies within this time |
| `global.egress.resources` | 50m/64Mi, limits 500m/256Mi | |

`tranibor-orchestrator.runner.egressProxy` MUST name the Service
(`http://tranibor-egress.<release-namespace>.svc:3128`) — the chart refuses to render
`global.egress.enabled` with an empty value (`templates/guard.yaml`): a proxy nobody sends traffic to
would look like a control, and a value that names the former Service, gone since 0.34.0. The default value,
`http://tranibor-egress.{namespace}.svc:3128`, resolves to it when `runner.namespacePattern` is the release
namespace, and to provisioning's proxy in a project's runners namespace.

With `networkPolicies.enabled` the chart goes with it: `tranibor-allow-platform` no longer selects runner
pods or the proxy (a runner must not reach PostgreSQL or Temporal); `tranibor-runner-egress` lets runner
pods reach only DNS, the API pods, the gateway, the memory service, telemetry and, when the proxy is on,
the proxy on its port; `tranibor-egress-net` takes traffic from runner pods only and lets the proxy
reach the API and the Internet **except the private ranges** (`10/8`, `172.16/12`, `192.168/16`,
`169.254/16`) on the configured ports. The proxy also refuses, by itself, a name that resolves to a
non-public address, and it connects to the address it resolved.

**What it proves, and what it does not.** For a run, it enforces host, port and a *connection* rate
(per host, per run, per organisation host) and journals each decision (`GET
/orgs/{org}/network-activity`). It cannot see inside TLS: method, path, headers and User-Agent are
invisible to it, and one tunnel can carry many HTTP/2 requests. It is a wall only where the network forces
traffic through it.

**Reading a `502`.** `tranibor-egress: <host>:<port> is allowed for this run but could not be reached`
means Tranibor allowed the host and something *below* it blocked or lost the connection: the node's
network, an egress firewall, a Cilium FQDN rule that does not list the host, DNS. It shows in Network
activity as `unreachable`. A `403` names the reason (`not_allowed`, `denied:<pattern>`, `ip_literal`,
`port_not_allowed`, `private_address`), a `429` comes with `Retry-After`, and a `407` means the proxy
credentials are not a live run's.

**On a platform whose infrastructure owns egress** with Cilium FQDN policies (one operator's case), runner pods may reach eight
hosts directly, identically for every project and agent, so the Tranibor proxy is a net there until infra
(1) gives the proxy's pods an FQDN egress rule for the hosts the instance allows and (2) removes
the runner entry's direct FQDNs. Until then a `502 unreachable` also appears if the proxy pod itself has no
FQDN rule. The deploy repository sets `global.egress.enabled` and `runner.egressProxy` only after that.

### Idle connections, and the proxy in front of the API

The API keeps an idle connection open for `TRANIBOR_HTTP_KEEP_ALIVE_S` seconds (620 by default), on both its
ports and on the outposts' door served alone. **It must be longer than what the proxy in front keeps its own
connections to the API**: a proxy that keeps them longer can reuse one at the moment the API closes it, and
that request is lost (an isolated `502`). The default outlasts ingress-nginx (60 seconds) and Google Cloud's
load balancer (600 seconds, which cannot be changed). If your proxy keeps them longer, raise the value through
`global.extraEnv`, or shorten the proxy's.

### Rate limits on sign-in and webhooks

The routes without a principal are rate-limited: sign-in (`/api/v1/auth/*`) and every webhook under
`/api/v1/webhooks/` (GitHub, Tekton, Argo CD, Alertmanager, Jira, GitLab, Azure DevOps, and the tracker routes
`POST /api/v1/webhooks/plugins/{org}/{plugin}/{server}` and `POST /api/v1/webhooks/trackers/{project_id}`, whose
deliveries come from outside providers through the ingress). Past `TRANIBOR_RATE_LIMIT_PER_MINUTE` requests (600 by default; 0 switches it
off) in a sliding minute from one client, the API answers `429` with `Retry-After`. Authenticated routes
are bounded by their principal, not here.

**Per replica.** Each API replica counts in its own memory: with N replicas a client gets up to
N × `TRANIBOR_RATE_LIMIT_PER_MINUTE` (the chart runs 2 to 8). There is no shared store, by decision:
the stack has no Redis, and the limit is there to stop one address scanning sign-in or flooding a
webhook, not a distributed attack, which belongs to the ingress or a WAF. Each replica holds at most
10 000 client keys and evicts the least recently seen beyond that.

**Keyed on the address the nearest trusted proxy saw.** The key is never the left-most
`X-Forwarded-For` entry, which the client writes: rotating that header buys no new window. A client
outside the trusted networks cannot spend someone else's budget by forging their address (a provider's
webhook address, say); a client inside them can (see below). An IPv6 client is keyed by its /64.

| Setting | Chart value | Default | What it does |
| :-- | :-- | :-- | :-- |
| `TRANIBOR_TRUSTED_PROXY_CIDRS` | `tranibor-api.trustedProxyCidrs` | code: `[]`; chart: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `fc00::/7` | a JSON list of the proxies' networks. A peer outside them is the client; otherwise `X-Forwarded-For` is read right to left and the first entry outside them is the client. Empty: the TCP peer is the client and the header is ignored |
| `TRANIBOR_TRUSTED_PROXY_HOPS` | `tranibor-api.trustedProxyHops` | `0` | only without CIDRs: the number of proxies that each append one entry; the client is the entry the farthest of them appended |

The API refuses to start on a value of `TRANIBOR_TRUSTED_PROXY_CIDRS` that is not a network, and when
both settings are set. The chart owns both names: `global.extraEnv` naming either fails at render.

The chart trusts the private ranges because every in-cluster hop (the gateway, the console's Next
server) has a private address. The cost is that any other client inside a trusted range that can reach
the API can write `X-Forwarded-For` entries the API will believe:

- **Runner pods, before the upgrade past 0.32.10, or with `global.internalApiPort: 0` or `internalListener.alsoOnPublicPort: true`.**
  They run agent code, their pod address is inside the default ranges, and `tranibor-runner-egress` let them call the
  API's one port directly. Agent code could send webhook requests that carry a provider's address (GitHub's, say) and
  spend that provider's budget on every replica the Service reaches. The provider's real deliveries then got `429`
  until the minute passed, and GitHub does not redeliver on its own. An invalid signature did not help: the limiter
  counts before the route checks it. Now the runners reach the API's internal port only, and that port refuses every
  other path before the limiter counts it. This holds where the cluster enforces NetworkPolicies; where it does not,
  the public port is reachable from a runner and this case is open as before.
- **On-prem clients** with private addresses that reach the public port directly, in the same way.

**Narrow the list** to the networks of the ingress controller (or gateway) pods and the console pods
where the pod network allows it, i.e. where those pods draw from an IP pool that runners do not use (a
dedicated node pool's pod range, a CNI IP pool per namespace). With every hop's address known, list
only those (`--set-json 'tranibor-api.trustedProxyCidrs=["10.42.0.0/16"]'`). On a flat pod network,
where every pod shares one pod CIDR, narrowing is rarely possible, and does not need to be for the runners: since
the run's API has a port of its own ([ADR 0319](adr/0319-the-run-s-api-has-a-listener-of-its-own.md)) runner pods are
admitted to that port alone, which serves `/api/v1/internal` and nothing that is rate-limited, so they never reach the
public port whose `X-Forwarded-For` the limiter believes (#1061).

**Widen the list** when a load balancer, CDN or WAF in front of the API has public proxy addresses: add
every address it connects from or writes into `X-Forwarded-For` to `tranibor-api.trustedProxyCidrs`
(Google Cloud load balancers: `35.191.0.0/16`, `130.211.0.0/22` and the forwarding rule's own address,
which they append after the client's; a CDN: its edge ranges). `--set-json` replaces the whole list, so
keep the private ranges in it. Otherwise the API takes that proxy's address for the client, and every
client behind it shares one window.

The console's Next server is a trusted hop: it proxies `/api/v1` to the API, so the browser's address
must reach the API in `X-Forwarded-For`. **If every console sign-in shares one window** (one user's
retries throttle everyone), the web hop is not forwarding `X-Forwarded-For`, and the key has become the
web pod's address.

### The run's API and the run door

`/api/v1/internal/*` is the run's own API: a runner reads its input and posts its events and its result
there, a hosted session's pod takes its turns, the per-run egress proxy reads a run's network, the
outbound relay reads an organisation's proxy. Each presents a token of its own. The API's route sends
the whole `/api` prefix of the public hostnames to the API, so these routes answered there as well.
Runs do not come that way: they call `global.internalApiUrl`, which is the in-cluster Service unless
you changed it. The API therefore guards these routes by the name a request arrives under
([ADR 0144](adr/0144-the-run-s-api-answers-only-where-runs-are.md)).

| Setting | Chart value | Default | What it does |
| :-- | :-- | :-- | :-- |
| `TRANIBOR_INTERNAL_API_GUARD` | `tranibor-api.internalApiGuard` | `warn`; `enforce` in `values/staging.yaml` and `values/prod.yaml` | `off`: nothing. `warn`: a request for the run's API that arrives under a public hostname is served and logged (`internal_api.would_refuse`). `enforce`: it gets the 404 of an unknown route, before any token is read (`internal_api.refused`) |
| `TRANIBOR_PUBLIC_HOSTS` | `tranibor-api.ingress.hostnames` when the chart renders the route, plus `tranibor-api.publicHostnames` and `global.customHosts.hosts` | code: `[]`; chart: the route's hostnames | public hostnames beyond the hosts of `global.publicUrl`, `global.apiUrl` and `tranibor-api.corsOrigins`, which always count. Put in `publicHostnames` a name the chart cannot know: a route made outside it, a second name on a load balancer. `*.` may lead |
| `TRANIBOR_RUN_DOOR_HOSTS` | `tranibor-api.runDoor.hostnames` | `[]` | run doors: hostnames the run's API answers under although they are public. The chart renders their route, `tranibor-run-door` |
| — | `tranibor-api.runDoor.annotations` | `{}` | the door Ingress's own annotations (`ingress.kind: ingress`) |
| `TRANIBOR_INTERNAL_API_URL` | `global.internalApiUrl` | `http://tranibor-api:8001` (`:8000` with `global.internalApiPort: 0`) | where runs call back: the workers hand it to each run, the per-run egress proxy uses it, and the API reads it so that the guard never refuses that address |
| `TRANIBOR_RUNNER_API_URL` | `global.outposts.personalRunners` (`https://` and its first run door) | empty: `TRANIBOR_INTERNAL_API_URL` | where a run or a conversation turn placed on a person's own runner calls back: a run door, written in that offer only ([Personal runners on a hosted deployment](#personal-runners-on-a-hosted-deployment)) |

A request *arrives under* the name in its `Host` header and under every name in `X-Forwarded-Host`
(a reverse proxy that rewrites `Host`, as the console's relay of `/api/v1` does, writes where the
request came in there). One public name among them is enough to refuse. A name in `X-Forwarded-Host`
never opens anything: writing a run door there does not open a public hostname. Ports and case are
not compared. Everything else is served as before: the Service's name in any of its forms, a compose
service, `localhost`, an address.

The API refuses to start on a mode outside the three, and on a door or a public hostname written as a
URL or with a port. The chart owns the first three names: `global.extraEnv` naming one fails the
render, and so does a door hostname that is also in `tranibor-api.ingress.hostnames`.

**What `enforce` cannot do: refuse the address runs are sent to.** When the host of
`global.internalApiUrl` is itself a public hostname and no run door covers it, refusing there would end
every run at its first call. The guard then keeps warning whatever the mode, and the API says so once
at start-up:

```json
{"event": "internal_api.guard_not_enforced", "level": "warning", "mode": "enforce", "callback_host": "api.example.com", "detail": "runs call back on `api.example.com`, a public hostname of this API that is not a run door: …"}
```

Without `TRANIBOR_INTERNAL_API_URL` (an installation that is not the chart's nor the compose file's),
the API assumes runs call its own public URL, which holds `enforce` back in the same way.

**Runs outside the cluster need a run door.** A job of the `aca` executor cannot reach the Service:
such an installation has a public hostname in `global.internalApiUrl` today. Give those runs a
hostname of their own before enforcing:

1. Choose a hostname that is not one of the API's (`runs.example.com`), point it at the ingress and
   serve it over TLS: the run token travels on it.
2. List it in `tranibor-api.runDoor.hostnames`. The chart renders `tranibor-run-door`, an Ingress or an
   HTTPRoute like the API's (`ingress.kind`, `className`, `gateway`), which sends `/api/v1/internal`
   to the API and nothing else: the console, the REST API, the doors and the webhooks do not answer on
   that hostname.
3. Restrict it where your ingress can: the source addresses your runs leave from, a request rate.
   With `ingress.kind: ingress` the door's `annotations` are its own, so a rule written there does not
   land on the public route; with the Gateway API, attach your implementation's policy to the route
   `tranibor-run-door`.
4. Set `global.internalApiUrl` to `https://runs.example.com`. It is one value for every run of the
   installation: stages that run in the cluster call the door too, so check that their pods can reach
   it (with `networkPolicies.enabled`, `tranibor-runner-egress` lets runner pods reach the API pods,
   not an ingress).
5. Then `enforce`, in a later roll-out, once the runs started before step 4 have ended: a run keeps
   the address it was started with, and those still call the public hostname.

```yaml
global:
  internalApiUrl: https://runs.example.com
tranibor-api:
  internalApiGuard: enforce
  ingress:
    kind: ingress
    className: nginx
  runDoor:
    hostnames: ["runs.example.com"]
    annotations:
      # ingress-nginx's names; another controller has its own.
      nginx.ingress.kubernetes.io/whitelist-source-range: "203.0.113.0/24"
      nginx.ingress.kubernetes.io/limit-rps: "50"
```

**Upgrading.** The default is `warn` in the code, the chart and the bench presets; the shipped `staging`
and `prod` presets enforce (S80-03b, "Upgrading past 0.27.13"). An installation of its own values, or
one that overrides the presets' mode, follows these steps:

1. Deploy the release as it is and let runs go through it, hosted sessions and the outbound relay
   included if you use them.
2. Read the API's log for `internal_api.guard_not_enforced` (once per pod at start-up) and
   `internal_api.would_refuse`. Each line of the second carries `host`, `header` (`host` or
   `x-forwarded-host`) and `path_prefix`: `/api/v1/internal/runs` is a run, `…/agent-sessions` a hosted
   session's pod, `…/orgs` the outbound relay.
3. A line that is one of your own callers names something to move first: runs outside the cluster to a
   run door (above), a relay or a script to the Service or to the door. Lines that are nobody of yours
   are what `enforce` will stop answering. After moving a caller, wait until its lines stop: a run in
   flight keeps the address it was started with.
4. Set `tranibor-api.internalApiGuard: enforce`, staging first. `internal_api.refused` then counts what
   is refused. To go back, set `warn`: nothing else changes.

The default stays `warn` in the code, the chart and the `dev`, `local` and `single-node` presets. The
shipped `staging` and `prod` presets enforce since the first release after 0.27.13 (S80-03b): runs call
the in-cluster Service there, which `enforce` never refuses. An installation built on them whose runs
call back through a public hostname sets a run door and `global.internalApiUrl` (above), or writes
`tranibor-api.internalApiGuard: warn` back.

An installation that decides to keep its runs on a public hostname sets `off`: `warn` logs one line
per call back.

A run that ends at its first call after the switch is in
[the stuck-run runbook](runbooks/stuck-run.md#a-run-that-ends-at-its-first-call).

**What it is, and what it is not.** It closes the run's API on the hostnames the deployment declared,
for requests that come in through them. It does not stop a caller inside the cluster, which uses the
Service's name: the tokens and `networkPolicies` do. A hostname routed to the API that nobody declared
stays served until it is in `publicHostnames`, and a proxy in front of the API that rewrites `Host`
without writing `X-Forwarded-Host` hides the public name from the guard. A run door is as public as
its route.

### The CLI served by the instance (S62-08)

The API image carries the native `tranibor` binaries (S62-07) in `/opt/tranibor/cli/`, with their
`SHA256SUMS` and `manifest.json` (`TRANIBOR_CLI_DIR` points elsewhere). The instance serves them on the
console's host, so a person installs the CLI of the exact version it runs without reaching GitHub:

| Path | What it answers |
| :-- | :-- |
| `/downloads/cli/manifest.json` | the manifest: `version`, and per file its `name`, `os`, `arch`, `sha256`, `size` |
| `/downloads/cli/<name>` | a file the manifest lists, or `SHA256SUMS`: `Content-Length`, a strong `ETag` (`"sha256-<hex>"`), `Range` honoured. Any other name is a 404: names are looked up in the manifest, never joined to a path |
| `/cli/install.sh` | the Linux and macOS install script (`curl -fsSL <instance>/cli/install.sh \| sh`) |
| `/cli/install.ps1` | the Windows install script (`irm <instance>/cli/install.ps1 \| iex`) |

The scripts carry `TRANIBOR_PUBLIC_URL` (refused with a 503 when it is not a plain `http(s)` URL), read
the manifest and the binary from that host, and check the sha256 before installing. A build without a
bundle answers `404` with `code: no_cli_bundled` and the GitHub release of the running version
(`release_url`); a manifest that does not parse, or a file whose size is not the manifest's, answers
`503`, never a doubtful file. The chart routes `/downloads` (prefix) and the two scripts (exact paths)
to the API, beside `/api` and `/mcp`.

**Public, on purpose**, like `/healthz` and `/edition`: the CLI is open source and carries no secret, the
scripts must work with plain `curl` and `irm` before the person holds a token, and the manifest says
only the version `/edition` already says. An instance behind a single sign-on proxy must let these four
paths through it, as it does the probes. What needs guarding is the bandwidth: these routes have a rate
limit of their own, `TRANIBOR_DOWNLOAD_RATE_LIMIT_PER_MINUTE` (60 requests per minute and per address by
default, per replica, keyed as below; 0 switches it off), separate from the sign-in budget.

### The runner served by the instance (S89-26b)

The same image carries the native `tranibor-outpost` binaries, a person's runner (ADR 0262), in
`/opt/tranibor/outpost/` (`TRANIBOR_OUTPOST_DIR` points elsewhere), with their `SHA256SUMS` and
`manifest.json` (the CLI's shape; `tools/cli_binary/release.py --kind outpost` writes it). Four files, for Linux
and macOS: `tranibor-outpost-linux-x86_64`, `-linux-arm64`, `-macos-arm64`, `-macos-x86_64`; there is none for
Windows (ADR 0262 §10). `tranibor local up` downloads the one for its machine from the stack it started, refuses a
manifest whose `version` is not its own and checks the file's size and sha256 before it is made executable
(ADR 0243 §3).

| Path | What it answers |
| :-- | :-- |
| `/downloads/outpost/manifest.json` | the manifest: `version`, and per file its `name`, `os`, `arch`, `sha256`, `size` |
| `/downloads/outpost/<name>` | a file the manifest lists, or `SHA256SUMS`, as `/downloads/cli/<name>` answers |

Public and rate limited like the CLI's (the `/downloads` prefix of the chart's route and of the download rate
limit). A build without the bundle answers `404` with `code: no_outpost_bundled`; a manifest that does not parse,
that lists a Windows file or anything but a `tranibor-outpost-*` file, or a file whose size is not the manifest's,
answers `503` with `code: outpost_bundle_unusable`. The binaries are unsigned until BLOCKERS S62-07: the sha256 in
the (cosign-signed) manifest is what a person checks.

## Gateways and what each can do

`/platform/models` and a project that declares no `gateway` connector use the deployment's gateway
adapter (`global.gateway.type`, env `TRANIBOR_GATEWAY_TYPE`), not LiteLLM by default whatever was
configured. The organisation's model catalogue (`/admin/models`, [ADR 0060](adr/0060-a-gateway-agnostic-model-catalogue.md)) is filled from the gateway of the organisation: an organisation connector of kind `gateway` if it has one, else this deployment default. Each adapter declares its `capabilities`:

| Capability | Meaning | `litellm` | `openai-compatible` | `direct` |
|---|---|---|---|---|
| `list_models` | discovers the models it routes | yes | yes (`GET {base_url}/models`) | no (static list) |
| `virtual_keys` | one key per run, limited to its models | yes | no | no |
| `hard_budget` | the key's budget is a cap enforced at the source | yes | no | no |
| `spend_readback` | the spend of a key is read back | yes | no | no |
| `teams` | a project's day budget held by the gateway | yes | no | no |
| `pricing` | the catalogue carries prices | yes | no | no |

With `openai-compatible` (Portkey, Kong AI Gateway, Envoy AI Gateway, OpenRouter, a vLLM router...)
the budget is enforced by Tranibor only (the reservation, turns and minutes): there is no cap at
the source and no measured cost. Configure two secrets, `api_key` (discovery) and `run_key` (what
runs receive, the same for every run: scope it at the gateway with its own rate limit).

A LiteLLM you run yourself (`global.gateway.embedded: false`, type `litellm`) is the platform's
`litellm` gateway: the API mints marked keys for it and expects the secret guard on the path. Load
it as the embedded one does: put `charts/tranibor/charts/litellm/files/choregos_guardrail.py` next
to LiteLLM's `config.yaml` (same release, byte for byte) and declare it in that config:

```yaml
guardrails:
  - guardrail_name: choregos-secrets
    litellm_params:
      guardrail: choregos_guardrail.ChoregosGuardrail
      mode: [pre_call, post_call]
      default_on: true
```

Without it, a key the platform marked `choregos_llm_guard: redact` reaches the provider unmasked,
and nothing fails to say so. `GET /guardrails/list` with the master key shows `choregos-secrets`
when the guard is loaded. LiteLLM reads its config only at start: restart it after the change.

The keys the platform mints carry LiteLLM's `allowed_routes`: the inference routes, the realtime ones
for a voice session and `/v1/systemone` for a decision step. LiteLLM takes that field only from a proxy admin, so `TRANIBOR_GATEWAY_MASTER_KEY` must
be the gateway's master key or a proxy admin's; with another key, minting answers 403 and says so.

Turn LiteLLM's budget reservation off in the same config, as the embedded gateway does
(`tranibor-litellm.budgetReservation: false`, #2181):

```yaml
general_settings:
  disable_budget_reservation: true
```

From 1.10x on, LiteLLM reserves a call's worst case against the key's budget while the call runs:
its input plus `max_tokens` (16,384 output tokens when the call sets none) at the model's price, cut
down to what is left. A run key holds a few cents to a few dollars, so on a model priced around $30
per million output tokens one call reserves the whole budget, and every call the agent makes beside
it is refused `Budget has been exceeded! ... Current cost: <the budget>` with almost nothing spent
(opencode titles its session while it answers; Claude Code makes side calls). Off, the key is
refused once its recorded spend reaches the budget: a run can pass it by the calls in flight then.

## The decision model (Laya behind LiteLLM)

A workflow's `decision` step (ADR 0121, decided in PR #1183)
asks typed questions of a decision model through the gateway's `POST /v1/systemone` route. The chart
ships the first one, **Laya** (`convaiinnovations/laya-multilingual`, mmBERT-base, 322M parameters,
100+ languages, weights under Apache-2.0), on CPU, off by default:

```yaml
global:
  gateway:
    embedded: true                  # required: only the embedded LiteLLM serves it
  decisions:
    embedded: true                  # deploys `charts/tranibor/charts/laya` and adds `platform/decide` to LiteLLM
    apiKeySecret: ""                # key `api-key`; empty: the chart generates one and keeps it
    inputCostPerToken: 0.00000002   # USD per token read: the internal price (ADR 0004)
```

What it renders:

- **`<release>-laya`**, a Deployment of `ghcr.io/graalsystems/tranibor-laya` (`docker/laya.Dockerfile`):
  `laya-serve` with the checkpoint baked in at a pinned commit, `HF_HUB_OFFLINE=1`, nothing fetched at
  run time. It asks for 2 GiB of memory (measured on 2026-11-03: 1.6 GiB resident with the checkpoint loaded, 1.95 GiB after a reload) and opens its port
  only once the checkpoint is loaded; the probes read `GET /health`, which answers without a credential.
- **A NetworkPolicy** that admits LiteLLM's pods only, on port 8000, and lets Laya reach nothing. The
  platform never calls a decision model directly: the cost is counted and the cap enforced at the
  gateway. With `networkPolicies.enabled`, `tranibor-allow-platform` opens the platform's egress to it.
- **`platform/decide`** in LiteLLM's `model_list`:

  ```yaml
  - model_name: platform/decide
    litellm_params:
      model: typesafe/multilingual          # Laya speaks TypeSafe Jev's wire
      api_base: http://<release>-laya:8000  # LiteLLM posts to <api_base>/v1/systemone
      api_key: os.environ/LAYA_API_KEY      # from the Secret above, sent as a bearer
    model_info:
      mode: evaluation
      input_cost_per_token: 0.000000020000
      output_cost_per_token: 0.000000000000
  ```

  LiteLLM 1.105.5 lists `laya/*` in its price map but has no `laya` provider in its code: its
  documentation's `laya/` deployments need a later build. Laya serves the `/v1/systemone` wire
  exactly, so the `typesafe` provider pointed at Laya's Service carries it; `tests/live/test_decisions_live.py`
  proves it against LiteLLM 1.105.5 (answers, virtual key, model scope, the spend log at the internal price).

Laya counts the tokens it read as `input_tokens` and answers none, so its spend is
`input_tokens × inputCostPerToken`. Its probabilities are over-confident as shipped (Laya's own
documentation): until the decision ledger has measured it on a workflow, a threshold on its confidence
is a guess.

Each model of `tranibor-litellm.models` may also name its own `apiBase`, `apiKeyEnv` (the environment
variable LiteLLM reads its key from) and `inputCostPerToken` / `outputCostPerToken`, or read its prices
from its upstream gateway (`fromUpstream`, "Price sheets" above); an entry that sets none of them renders
as before.

On a laptop, `COMPOSE_PROFILES=decisions docker compose up` (or the line in `.env`) starts Laya and
routes `platform/decide` to it, in fakes mode as with a model key. Set the profile this way rather than
with `--profile decisions`: the variable is also what tells `litellm-config` to add the alias.

## Renamed in 0.21 (ADR 0098)

0.21 renames the French operational identifiers of the chart, the Kyverno policies and the runbooks
([ADR 0098](adr/0098-english-everywhere-finished.md)). A rename of a name that something outside the
chart reads (an alert route, a PolicyException, a mounted path) keeps a shim for one release or tells
you what to do by hand; this section lists each. The shims went in 0.24.0: the tables below are
the record of the 0.21 renames, and where a row says a former name "still works" or "warns", that
held until 0.23.0. "Upgrading to 0.24" lists what was removed.

**Internal aliases and shims are gone (S45-40).** Where a Python row below says "internal" and
"alias keeps working" or "a shim keeps it importable", that held while another package still
imported the former name. Every user has switched, and the aliases and shims defined under
`packages/` are deleted: `tranibor_core.acces`, `tranibor_core.sorties`,
`tranibor_core.dsl.exigences`, `tranibor_adapters.fakes.rh`, `tranibor_adapters.fakes.cd_de_demo`,
`tranibor_adapters.familles`, `tranibor_adapters.memory.lexicale`,
`tranibor_adapters.tracker.champs`, `tranibor_adapters.tracker.interne` and
`tranibor_runner.outils_locaux`, and every former name of those packages' `alias:internal` lines.
The names marked `alias:external` resolved until 0.23.0 and were removed in 0.24.0 (S45-49).

**Internal aliases and shims under `apps/` are gone too (S45-46).** The same holds for the rows
below whose former name is marked internal or "a shim": every importer has switched, and the shims
defined under `apps/api` and `apps/orchestrator` are deleted: `tranibor_api.adaptateurs`,
`amorcage`, `fraicheur`, `limiteur`, `metriques`, `mcp.appelant`, `mcp.garde_fous`, `mcp.outils`,
`schemas.identite`, `livraison`, `mesures`, `plateforme`, `projets`, `services.catalogue_d_agents`,
`connecteurs`, `courtier`, `couts`, `evenements`, `gabarits`, `memoire`, `parcours`, `projets`,
`recus`, `routage`, `tranibor_orchestrator.repartition`, `workflows.planification`,
`activities.bilan` and `activities.garde`, with every former name of the `alias:internal` lines of
those apps and the former keywords of the wrappers (`proposer`, `publier_workflow`,
`installer_skills_et_agents`, `Caller(jeton=...)`, `RateLimiter(par_minute=...)`,
`workers_by_queue(activites=...)`). The test-only variable `TRANIBOR_ARCHIVER_HISTORIQUE` is no longer
read. The `alias:external` windows (`greffons`, `effets`, `edition`, `migrer`, `outils`,
`Principal.authentifie_le`) are unchanged.
<!-- lang: fr-ok -->

### Alerts

The rule expressions, thresholds and `for:` durations are unchanged. Each renamed alert carries its
former name in the `legacy_alertname` label, so a route, an inhibition or a silence written against
the old `alertname` keeps matching if you add `legacy_alertname` to its matchers.

| Former alert | New alert | What an operator does |
| :-- | :-- | :-- |
| `ChoregosApiErreurs5xx` | `ChoregosApi5xxErrors` | Route on `alertname` = the new name, or on `legacy_alertname` = the former one until 0.23.0. <!-- lang: fr-ok --> |
| `ChoregosRunEnAttente` | `ChoregosRunPending` | Same. <!-- lang: fr-ok --> |
| `ChoregosBudgetJournalier` | `ChoregosDailyBudgetHigh` | Same. <!-- lang: fr-ok --> |
| `ChoregosTrainGele` | `ChoregosTrainFrozen` | Same. <!-- lang: fr-ok --> |

`ChoregosBacklogTemporal` keeps its name. A silence is matched on `alertname`, so a silence created
for a former name no longer silences the new alert: recreate it, or match `legacy_alertname`. In
Alertmanager:

```yaml
route:
  routes:
    - matchers: ['alertname=~"ChoregosApi5xxErrors|ChoregosRunPending|ChoregosDailyBudgetHigh|ChoregosTrainFrozen"']
      receiver: platform-oncall
    # Until 0.23.0, the rule that still names the former alerts keeps working with:
    - matchers: ['legacy_alertname="ChoregosTrainGele"']
      receiver: platform-oncall
```

`legacy_alertname` is removed in 0.23.0.

The rule group is renamed too (the rules inside it are the same objects):

| Former rule group | New rule group | What an operator does |
| :-- | :-- | :-- |
| `choregos.plateforme` | `choregos.platform` | A dashboard or a recording rule that filters on `rule_group` must follow. <!-- lang: fr-ok --> |

### Runbooks

The six runbooks below, and the secret rotation one, moved. The former path stays as a one-line
redirect stub until 0.23.0: the `runbook_url` annotation of an alert already deployed points at it.
The chart's alerts now point at the new paths.

| Former runbook | New runbook |
| :-- | :-- |
| `docs/runbooks/montee-temporal.md` | `docs/runbooks/temporal-upgrade.md` <!-- lang: fr-ok --> |
| `docs/runbooks/perte-de-noeud.md` | `docs/runbooks/node-loss.md` <!-- lang: fr-ok --> |
| `docs/runbooks/restauration-postgres.md` | `docs/runbooks/postgres-restore.md` <!-- lang: fr-ok --> |
| `docs/runbooks/run-bloque.md` | `docs/runbooks/stuck-run.md` <!-- lang: fr-ok --> |
| `docs/runbooks/train-gele.md` | `docs/runbooks/train-frozen.md` <!-- lang: fr-ok --> |
| `docs/runbooks/webhook-perdu.md` | `docs/runbooks/lost-webhook.md` <!-- lang: fr-ok --> |
| `docs/runbooks/rotation-secrets.md` | `docs/runbooks/secret-rotation.md` <!-- lang: fr-ok --> |

### Kyverno policies

Kyverno has no alias: a rule is known by its name, and a PolicyException or a PolicyReport query that
names the former one stops matching silently. **Before upgrading**, update the exceptions and the
queries to the new names (an exception for an old name is not rejected; it just no longer excepts,
and the workload is then refused). The `choregos-plugins` namespace matches `choregos-*`, so an
exception you wrote for a plugin server pod under `pas-de-hostpath` must move to `no-hostpath` too.

| Former | New | What an operator does |
| :-- | :-- | :-- |
| Rule `interdire-latest` of `choregos-image-tags` | `forbid-latest-tag` | Update the PolicyExceptions (`spec.exceptions[].ruleNames`) and PolicyReport queries. <!-- lang: fr-ok --> |
| Rule `verifier-signature` of `choregos-verify-images` | `verify-signature` | Same. <!-- lang: fr-ok --> |
| Rule `pas-de-hostpath` of `choregos-pod-security` | `no-hostpath` | Same, including exceptions for the `choregos-plugins` namespace. <!-- lang: fr-ok --> |
| Rule `labels-obligatoires` of `choregos-pod-security` | `required-labels` | Same. <!-- lang: fr-ok --> |
| Policy `choregos-quotas-et-runtime` | `choregos-quotas-and-runtime` | Update the PolicyExceptions (`spec.exceptions[].policyName`) and delete the former policy if you applied it by hand (an Argo CD sync prunes it). <!-- lang: fr-ok --> |

The messages of the policies are English now; a script that matched the French text of a refusal
must match the rule name instead.

### Chart

| Former | New | What an operator does |
| :-- | :-- | :-- |
| Template `templates/garde.yaml` (the render-time guard) | `templates/guard.yaml` | Nothing for an install; a patch or a Kustomize overlay that names the file must follow. <!-- lang: fr-ok --> |
| Template `templates/secrets-embarques.yaml` (`devSecrets`) | `templates/embedded-secrets.yaml` | Nothing for an install; the Secret it renders keeps its name. <!-- lang: fr-ok --> |
| Init container `attendre-la-base` of the migration Job | `wait-for-database` | A Kyverno or Gatekeeper rule, or a log query, that names the init container must follow. <!-- lang: fr-ok --> |
| `global.toolCatalog.mountPath` default `/etc/choregos/outils` | `/etc/choregos/tools` | The API reads the catalogue from the path the chart sets, so nothing breaks; a sidecar or a debug command that reads the old path must follow. To keep the old path, pin `global.toolCatalog.mountPath: /etc/choregos/outils`. <!-- lang: fr-ok --> |
| Dashboard ConfigMaps `choregos-dashboard-couts`, `choregos-dashboard-memoire`, `choregos-dashboard-plateforme` | `choregos-dashboard-costs`, `choregos-dashboard-memory`, `choregos-dashboard-platform` | The Grafana uids are unchanged (`choregos-couts`, `choregos-memoire`, `choregos-plateforme`), so links, folders and alert annotations keep working; the sidecar reloads them. <!-- lang: fr-ok --> |

### Variables and `python -m` modules

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `TRANIBOR_ESSAI_ONTOLOGIE=1` | `TRANIBOR_ONTOLOGY_TRIAL=1` | Rename it in `global.extraEnv`; the former one still works until 0.23.0 and warns. <!-- lang: fr-ok --> |
| `CONNECTOR_DEMO_JETON` | `CONNECTOR_DEMO_TOKEN` | The demo fakes' chart switches itself; rename it in your own values or `.env`; the former one is still read when the new one is unset (until 0.23.0). <!-- lang: fr-ok --> |
| `python -m tranibor_adapters.fakes.serveur` | `python -m tranibor_adapters.fakes.server` | The chart switches the demo fakes' command; change your own container command; the former one still serves until 0.23.0. <!-- lang: fr-ok --> |
| `python -m tranibor_api.migrer` | `python -m tranibor_api.migrate` | Change a custom migration command; the former one still works until 0.23.0. <!-- lang: fr-ok --> |
| `python -m tranibor_core.catalogue_d_agents.evals` | `python -m tranibor_core.agent_catalogue.evals` | Same. <!-- lang: fr-ok --> |

### Operator-facing names

Variables, commands, catalogue keys, files and the trial scripts a person runs or edits by hand.

#### Entry points and variables (S45-05)

| Former | New |
| :-- | :-- |
| `python -m tranibor_api.migrer` | `python -m tranibor_api.migrate` <!-- lang: fr-ok --> |
| `choregos-admin = tranibor_api.outils:main` | `choregos-admin = tranibor_api.admin_cli:main` (`tranibor_api.outils.app` and `.main` are the same objects) <!-- lang: fr-ok --> |
| `TRANIBOR_ESSAI_ONTOLOGIE=1` (logs a deprecation warning when it is the only one set) | `TRANIBOR_ONTOLOGY_TRIAL=1` <!-- lang: fr-ok --> |
| `TRANIBOR_TEST_SUITE_SUR_POSTGRES` (CI sets both; the conftest switches in S45-42) | `TRANIBOR_TEST_SUITE_ON_POSTGRES` <!-- lang: fr-ok --> |
| `python -m tranibor_core.catalogue_d_agents.evals` | `python -m tranibor_core.agent_catalogue.evals` <!-- lang: fr-ok --> |

#### S45-08: the rest of the core in English

<!-- lang: fr-ok -->

#### The tool catalogue key: `outils:` becomes `tools:` (S45-08)

The YAML catalogue of tools (`TRANIBOR_CATALOGUE_PATH`, `demo/tools/catalogue.yaml`) is read
under the new key `tools:`. The former key `outils:` keeps loading until 0.23.0 and logs one
deprecation warning per process. A catalogue that declares both keys is refused. A bare YAML list
still maps to the tools.

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `outils:` (top-level key of the catalogue) | `tools:` | Rename the key before 0.23.0. Nothing else in a tool entry changes. |

#### S45-32: `essai/` becomes `trials/`, in English

The trials moved and were translated; no trial was re-run and no result changed. Nothing is kept
under the former names: they were scripts, compose files and pages, not an API. A person who ran a
trial by hand uses the new paths, environment variables and names below.

#### Folders and files (S45-32)

| Former | New |
| :-- | :-- |
| `essai/` | `trials/` |
| `tests/essai/` | `tests/trials/` |
| `essai/demarrage-local/` | `trials/local-start/` |
| `essai/integration-claude/` | `trials/claude-integration/` |
| `essai/investissement/` | `trials/investment/` |
| `essai/ontologie/` | `trials/ontology/` |
| `essai/plateforme-dev/` | `trials/dev-platform/` |
| `essai/projet-dev/` | `trials/dev-project/` |
| `essai/rh/` | `trials/hr/` |
| `essai/sans-secret/` | `trials/no-secret/` |
| `RESULTATS.md` | `RESULTS.md` |
| `decor.py` | `scenery.py` |
| `preparer_la_demo.py` | `prepare_the_demo.py` |
| `portee.py` | `scope.py` |
| `essai.py` (lakehouse) | `trial.py` |
| `scenario_rh.py` | `scenario_hr.py` |
| `analyse_infra.md` | `infra_analysis.md` (the playbook of the role `infra_analysis`) |
| `greffon.Dockerfile` | `extension.Dockerfile` |
| `01-role-applicatif.sql` | `01-application-role.sql` |
| `.etat.json` (dev-platform, git-ignored) | `.state.json` |

`demo`, `knowledge`, `lakehouse`, `python` and `graphify` keep their names. The recorded data files
(`graphify/*.json`, `graphify/questions.sha256`, `no-secret/runtime/Cargo.lock`,
`investment/sources-2026-10-14.json`) keep their bytes.

#### Script commands (S45-32)

| Former | New |
| :-- | :-- |
| `scenario_rh.py preparer / arrivee [--dans N] / suivre / deplacer / depart / verifier` | `scenario_hr.py prepare / arrival [--in N] / follow / move / departure / verify` |
| `scenario_dev.py preparer / exigences / ouvrir / suivre / verifier` (dev-project) | `scenario_dev.py prepare / requirements / open / follow / verify` |
| `scenario_dev.py preparer / verifier` (dev-platform) | `scenario_dev.py prepare / verify` |

#### Environment variables (S45-32)

| Former | New |
| :-- | :-- |
| `ESSAI_FAUX_URL` | `TRIAL_FAKES_URL` |
| `ESSAI_JETON_REF` | `TRIAL_TOKEN_REF` |
| `ESSAI_BACKEND` | `TRIAL_BACKEND` |
| `ESSAI_MODELE` / `ESSAI_MODELES` | `TRIAL_MODEL` / `TRIAL_MODELS` |
| `ESSAI_RH_PROJET` | `TRIAL_HR_PROJECT` |
| `ESSAI_DEMO_ORG` | `TRIAL_DEMO_ORG` |
| `ESSAI_INSTALLATION` | `TRIAL_INSTALLATION` |
| `ESSAI_DEPOT` | `TRIAL_REPOSITORY` |
| `ESSAI_PROJET` | `TRIAL_PROJECT` (the default value `essai-it4it` is kept: it is the slug of a project that exists on the dev tenant) |
| `ESSAI_PORT_API` | `TRIAL_API_PORT` |
| `GARDER=1` (local-start `run.sh`) | `KEEP=1` |
| `TRANIBOR_ESSAI_ONTOLOGIE=1` in `trials/local-start/compose.yaml` | `TRANIBOR_ONTOLOGY_TRIAL=1` (see S45-05) |

#### Names inside the trials (S45-32)

| Former | New |
| :-- | :-- |
| Kubernetes namespaces, images and secret `essai-control`, `essai-run`, `essai-api`, `essai-orchestrator`, `essai-internal` (`trials/no-secret`) | `trial-control`, `trial-run`, `trial-api`, `trial-orchestrator`, `trial-internal` |
| kind cluster `essai-sans-secret`, variable `ESSAI_INTERNAL_TOKEN` | `trial-no-secret`, `TRIAL_INTERNAL_TOKEN` |
| Compose projects `essai-socle`, `essai-lakehouse`; images `choregos-api:essai`, `choregos-orchestrator:essai` | `trial-foundation`, `trial-lakehouse`; `choregos-api:trial`, `choregos-orchestrator:trial` |
| Development credentials `essai-dev-only` and the S3 key `essai` | `trial-dev-only` and `trial` |
| Agent role `analyse_infra` and the workflow actors and transitions of `workflow-it4it.yaml` (`analyste`, `exploitant`, `t-instruire`, `t-clore`, outputs `proposition` and `constat`) | `infra_analysis`, `analyst`, `operator`, `t-investigate`, `t-close`, outputs `proposal` and `finding` |
| `python -m tranibor_api.migrer` in the local-start compose file | `python -m tranibor_api.migrate` |

The Rust crate keeps its name `choregos-runtime-essai`, because `Cargo.lock` is recorded data.

#### S45-43: the history-recording switch has an English name

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `TRANIBOR_ARCHIVER_HISTORIQUE` | `TRANIBOR_RECORD_HISTORY` | Nothing for CI. A developer re-recording histories sets the English name: the former one is no longer read (S45-46). <!-- lang: fr-ok --> |

The orchestrator test helpers that other test modules imported moved to `apps/orchestrator/tests/kits/`
(`_jusqu_a` -> `wait_until_state`, `_demandes` -> `requests_of` / `requests_of_item`,
`_worker_avec` -> `worker_with`, `DEPOT` -> `REPOSITORY`, and so on). They are test-internal: nothing
to do. <!-- lang: fr-ok -->

### Extension and edition API (external, until 0.23.0)

Names an extension package or an edition imports. The former ones keep working, warn with a `DeprecationWarning` that names the replacement, and go in 0.23.0.

#### S45-03: French keys read under both names

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `ecriture: true` in a tool an extension announces to the MCP door (`declarer_des_outils_pour_les_humains`) | `write: true` | Nothing today. An extension may declare `write`; `ecriture` is still read (`alias:external`, ADR 0098 §3 (f)). <!-- lang: fr-ok --> |
| `TrainInput.seuil()` | `TrainInput.threshold()` | Nothing: an internal name, an alias keeps working. <!-- lang: fr-ok --> |

The payload keys, error types and persisted values listed in ADR 0098 §4 (`effets`, `jusqu_a`,
`cle`, `refus`, `AgentIndisponible`, `ontology.effet`, `params.ontologie`, the audit key
`ecriture`, `TrainInput.seuil_de_relais` and the others) are not renamed: since S45-03 every reader
also accepts the English spelling, nothing writes it yet (S45-39), and no row or history is
rewritten. <!-- lang: fr-ok -->

#### S45-04: the extension API in English, French names warned until 0.23.0

An **extension** is a package loaded through the `tranibor.plugins` entry point (a "plugin" is the
ADR 0093 package). Every French name of the extension API below keeps working until 0.23.0 and
raises a `DeprecationWarning` naming its English replacement. The two former modules
`tranibor_api.greffons` and `tranibor_api.effets` are the same module objects as
`tranibor_api.extensions` and `tranibor_api.effects`, so a patch on one is a patch on the other.
<!-- lang: fr-ok -->

#### `tranibor_api.extensions` (was `tranibor_api.greffons`) (S45-04)

| Former | New |
| :-- | :-- |
| `declarer_un_routeur` | `declare_router` <!-- lang: fr-ok --> |
| `routeurs_declares` | `declared_routers` <!-- lang: fr-ok --> |
| `reinitialiser` | `reset` <!-- lang: fr-ok --> |
| `declarer_une_section_d_administration` | `declare_admin_section` <!-- lang: fr-ok --> |
| `sections_declarees` | `declared_sections` <!-- lang: fr-ok --> |
| `chemins_d_une_section` | `section_paths` <!-- lang: fr-ok --> |
| `FournisseurDOutils(lister, appeler)` | `ToolProvider(list_tools, call_tool)` <!-- lang: fr-ok --> |
| `declarer_un_fournisseur_d_outils(nom, lister, appeler)` | `declare_tool_provider(name, list_tools, call_tool)` <!-- lang: fr-ok --> |
| `fournisseurs_d_outils` | `tool_providers` <!-- lang: fr-ok --> |
| `FournisseurHumain(lister, appeler, en_attente)` | `HumanToolProvider(list_tools, call_tool, pending)` <!-- lang: fr-ok --> |
| `declarer_des_outils_pour_les_humains(nom, lister, appeler, en_attente)` | `declare_human_tools(name, list_tools, call_tool, pending)` <!-- lang: fr-ok --> |
| `fournisseurs_humains` | `human_tool_providers` <!-- lang: fr-ok --> |
| keywords `lister=`, `appeler=`, `en_attente=` (warn) | `list_tools=`, `call_tool=`, `pending=` <!-- lang: fr-ok --> |
| `.lister`, `.appeler`, `.en_attente` of a provider | `.list_tools`, `.call_tool`, `.pending` <!-- lang: fr-ok --> |
| `declarer_un_installateur_de_gabarit` | `declare_template_installer` <!-- lang: fr-ok --> |
| `installateurs_de_gabarit` | `template_installers` <!-- lang: fr-ok --> |
| `GESTES` | `GESTURES` <!-- lang: fr-ok --> |
| `DemandeDeGeste(geste, org, principal, cible)` | `GestureRequest(gesture, org, principal, target)` <!-- lang: fr-ok --> |
| `.geste`, `.cible` of a request | `.gesture`, `.target` <!-- lang: fr-ok --> |
| `GesteRefuse(raison, nature)` | `GestureRefused(reason, nature)` <!-- lang: fr-ok --> |
| nature `interdit`, `conflit` (warn; `.nature` always reads the English one) | `forbidden`, `conflict` <!-- lang: fr-ok --> |
| `declarer_un_controle_de_geste` | `declare_gesture_check` <!-- lang: fr-ok --> |
| `controler` | `check_gesture` <!-- lang: fr-ok --> |
| `reinitialiser_les_controles` | `reset_gesture_checks` <!-- lang: fr-ok --> |
| `_ROUTEURS`, `_FOURNISSEURS_D_OUTILS`, `_FOURNISSEURS_HUMAINS`, `_INSTALLATEURS`, `_CONTROLES`, `_televersements` (private, no warning) | `_ROUTERS`, `_TOOL_PROVIDERS`, `_HUMAN_TOOL_PROVIDERS`, `_INSTALLERS`, `_GESTURE_CHECKS`, `_uploads` <!-- lang: fr-ok --> |

Unchanged: `signatures`, `SECTION_FEATURES` (its three values `block_permission`, `asset_upload`,
`section_icon`), `declare_theme_provider`, `theme_provider`.

#### `tranibor_api.effects` (was `tranibor_api.effets`) (S45-04)

| Former | New |
| :-- | :-- |
| `EffetRefuse` | `EffectRefused` <!-- lang: fr-ok --> |
| `ContexteEffet` | `EffectContext` <!-- lang: fr-ok --> |
| `Executer` | `Execute` <!-- lang: fr-ok --> |
| `declarer_un_effet(nom, executer, politique=)` (`politique=` warns) | `declare_effect(name, execute, policy=)` <!-- lang: fr-ok --> |
| `politique_de_l_effet` | `effect_policy` <!-- lang: fr-ok --> |
| `effet` | `effect` <!-- lang: fr-ok --> |
| `effets_declares` | `declared_effects` <!-- lang: fr-ok --> |
| `rendre` | `render` <!-- lang: fr-ok --> |
| `reinitialiser` | `reset` <!-- lang: fr-ok --> |
| `_EFFETS`, `_POLITIQUES`, `_appel_de_connecteur`, `_appeler_le_connecteur`, `_arguments_de_la_plateforme` (private, no warning) | `_EFFECTS`, `_POLICIES`, `_connector_call`, `_call_the_connector`, `_platform_arguments` <!-- lang: fr-ok --> |

The DSL value `verifier` (and `motif`, `oui`) of the `check` effect is a recorded value, not renamed.
The Temporal error type string `EffetRefuse` is not renamed either.
<!-- lang: fr-ok -->

#### What an operator does (S45-04)

Nothing today: no deployment setting, row or workflow history changes. A package that imports these
names (choregos-ee) switches to the English ones before 0.23.0, which removes the former names.

#### `tranibor_api.edition` (external, removed in 0.23.0) (S45-12)

An extension that calls the edition API reads the new names; the former ones warn.

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `COMMUNAUTAIRE`, `ENTREPRISE` | `COMMUNITY`, `ENTERPRISE` | Rename them in your extension before 0.23.0. <!-- lang: fr-ok --> |
| `declarer(nom, *, fonctions=...)` | `declare(name, *, features=...)` (`publisher=`, `version=`, `licence=` unchanged; `fonctions=` still works and warns) | Rename the call and the keyword before 0.23.0. <!-- lang: fr-ok --> |
| `declarer_le_mappeur_de_groupes`, `mappeur_de_groupes` | `declare_group_mapper`, `group_mapper` | Rename before 0.23.0. <!-- lang: fr-ok --> |
| `courante`, `fonctions`, `est_entreprise` | `current`, `features`, `is_enterprise` | Rename before 0.23.0. <!-- lang: fr-ok --> |
| `SessionRefusee`, `declarer_une_validation_de_session`, `validations_de_session` | `SessionRefused`, `declare_session_validation`, `session_validations` | Rename before 0.23.0. <!-- lang: fr-ok --> |
| `declarer_un_administrateur_de_plateforme`, `administrateurs_de_plateforme` | `declare_platform_administrator`, `platform_administrators` | Rename before 0.23.0. <!-- lang: fr-ok --> |
| `reinitialiser` | `reset` | Rename before 0.23.0. <!-- lang: fr-ok --> |
| `Principal.authentifie_le` (read and write) | `Principal.authenticated_at` | Read the new field before 0.23.0; the former one is a property with a getter and a setter. <!-- lang: fr-ok --> |

`Principal(authentifie_le=...)` as a constructor keyword is not kept: no code in the repository builds
a `Principal` that way, and an extension builds one from a session, not from a literal.
<!-- lang: fr-ok -->

### Python modules and names (aliases)

Internal names. A former module path is a shim that is the same module object as the new one; a former name is an alias. An operator has nothing to change unless a row says so.

#### `tranibor_core` (S45-04)

| Former | New |
| :-- | :-- |
| `quotas.Quota(cpu, memoire, pods)`, `.memoire` (the keyword warns) | `Quota(cpu, memory, pods)`, `.memory` <!-- lang: fr-ok --> |
| `quotas.DEFAUT`, `Fournisseur`, `declarer_un_quota`, `quota_pour`, `reinitialiser` | `DEFAULT`, `QuotaProvider`, `declare_quota`, `quota_for`, `reset` <!-- lang: fr-ok --> |
| `admission.DemandeDeRun`, `AdmissionRefusee`, `Controle` | `RunRequest`, `AdmissionRefused`, `AdmissionCheck` <!-- lang: fr-ok --> |
| `admission.declarer_une_admission`, `admissions_declarees`, `verifier`, `reinitialiser` | `declare_admission`, `declared_admissions`, `check`, `reset` <!-- lang: fr-ok --> |
| `secrets.SecretIntrouvable`, `declarer_un_resolveur` | `SecretNotFound`, `declare_resolver` <!-- lang: fr-ok --> |

#### S45-05: English entry points, ontology activation variable and agent catalogue, French names kept until 0.23.0

Every former name below keeps working until 0.23.0. The former modules `tranibor_api.migrer`,
`tranibor_api.outils` and `tranibor_core.catalogue_d_agents` are shims; the former package is the
same module object as `tranibor_core.agent_catalogue`, so a patch on one is a patch on the other.
<!-- lang: fr-ok -->

#### `tranibor_api.migrate` (was `tranibor_api.migrer`) (S45-05)

| Former | New |
| :-- | :-- |
| `emplacements_des_greffons` | `extension_locations` <!-- lang: fr-ok --> |
| `GROUPE_DE_MIGRATIONS` | `MIGRATIONS_GROUP` <!-- lang: fr-ok --> |
| `configuration(avec_les_greffons=...)` (wins when given) | `configuration(with_extensions=...)` <!-- lang: fr-ok --> |

`choregos-admin orgs bootstrap` now prints `organisations created: ...; admins: ...` (`none` when
nothing was created) instead of the French sentence; scripts that matched `aucune` match `none`.

#### `tranibor_core.agent_catalogue` (was `tranibor_core.catalogue_d_agents`) (S45-05)

| Former | New |
| :-- | :-- |
| `DOSSIER` | `FOLDER` <!-- lang: fr-ok --> |
| `EntreeDuCatalogue(genre, resume, portee, ...)` | `CatalogueEntry(kind, summary, reach, ...)` <!-- lang: fr-ok --> |
| `.genre`, `.resume`, `.portee` of an entry (read-only) | `.kind`, `.summary`, `.reach` <!-- lang: fr-ok --> |
| `.empreinte` of an entry | `.digest` <!-- lang: fr-ok --> |
| `entrees()` | `entries()` <!-- lang: fr-ok --> |
| `entree(slug)` | `entry(slug)` (reads `entries()`, so a patch of `entries` or `entrees` is seen) <!-- lang: fr-ok --> |
| `skills_du_catalogue()` | `catalogue_skills()` <!-- lang: fr-ok --> |
| `fichiers_de_la_skill(nom)` | `skill_files(name)` <!-- lang: fr-ok --> |
| `_contexte()` (private) | `_context()` <!-- lang: fr-ok --> |
| `_contexte.md` | `_context.md` (content unchanged: every digest is the same) <!-- lang: fr-ok --> |

Unchanged: `Catalogue`, `CatalogueSkill`, `EvalCase`, `catalogue`, `entry_of`, `load`, `of_plugin`,
`offline_directory`, `evaluate`, `cases`, `AgentEvalResult`.

The catalogue is now only the loader and `_context.md`: the 23 agents and 6 clients left the core in
S43-09, so there is no YAML left to translate in this package.

#### S45-07: the workflow DSL, gates, policy, instructions and presets in English

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tranibor_core.dsl.exigences` (`Exigence`, `exigences`, `ORDRE`, `ROLES_DANS_UN_DEPOT`, `ROLES_EN_PRODUCTION`) | `tranibor_core.dsl.requirements` (`Requirement`, `requirements`, `ORDER`, `ROLES_IN_A_REPOSITORY`, `ROLES_IN_PRODUCTION`) | Nothing: an internal module path, a shim keeps it importable. <!-- lang: fr-ok --> |
| `Exigence.capacite`, `Exigence.raisons` | `Requirement.capability`, `Requirement.reasons` | Nothing: internal attributes, read-only aliases keep working. <!-- lang: fr-ok --> |
| `tranibor_core.dsl.trains`: `approbation_du_train`, `env_du_train`, `train_apres_fusion`, `prend_le_train`, `ApprobationDuTrain` | `train_approval`, `train_env`, `train_after_merge`, `takes_the_train`, `TrainApproval` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `tranibor_core.dsl.dates`: `DateIllisible`, `champ_de`, `echeance` | `UnreadableDate`, `field_of`, `due_date` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `tranibor_core.dsl.edition`: `EditionRefusee`, `editer`, `PREFIXES_A_EFFET`, `Edition.avertissements` | `EditRefused`, `edit`, `PREFIXES_WITH_EFFECT`, `Edition.warnings` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `tranibor_core.gates`: `ACTION_REGLEE`, `MOTIF_ADR` | `ACTION_SETTLED`, `ADR_PATTERN` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `tranibor_core.instructions`: `rendre_les_instructions`, `erreurs_des_instructions`, `VARIABLES_D_EXEMPLE` | `render_instructions`, `instruction_errors`, `SAMPLE_VARIABLES` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `tranibor_core.dsl.oublier_les_templates`, `validator.GATES_A_MATIERE`, `policy.CLES_D_APPROBATION` | `forget_templates`, `GATES_NEEDING_PARAMS`, `APPROVAL_KEYS` | Nothing: no importer outside core, renamed without an alias. <!-- lang: fr-ok --> |

Three messages are now English: the unknown-template error of `template_path`
(`unknown workflow template: <name> (known: ...)`), the unknown-preset error of `load_preset`
(`unknown policy preset: <name> (known: ...)`) and the unreadable-date error of
`tranibor_core.dsl.dates` (`unreadable date expression: ...`). Nothing in the platform matches
them; a script that matched the French text must read the English one. Issue codes, DSL keywords
and JSON keys are unchanged.

The comments of the shipped templates and presets are English; their parsed content (and so the
workflow fingerprint) is unchanged.

#### Python names (internal: aliases keep working, nothing to do) (S45-08)

| Former | New |
| :-- | :-- |
| `tranibor_core.acces` (`Acces`, `RapportAcces`, `rapport_d_acces`) | `tranibor_core.access` (`AccessLine`, `AccessReport`, `access_report`) |
| `Acces.cible`, `.demandes`, `.refus`, `.motifs`, `.refuse` | `AccessLine.target`, `.requests`, `.refusals`, `.reasons`, `.refused` |
| `RapportAcces.acces`, `.evenements`, `.deduites`, `.refuses`, `.par_nature()` | `AccessReport.lines`, `.events`, `.inferred`, `.refused_lines`, `.by_nature()` |
| `tranibor_core.sorties.explication` | `tranibor_core.exit_codes.explanation` |
| `mcp.ERREUR_DE_SYNTAXE`, `REQUETE_INVALIDE`, `METHODE_INCONNUE`, `PARAMETRES_INVALIDES`, `ERREUR_INTERNE` | `PARSE_ERROR`, `INVALID_REQUEST`, `METHOD_NOT_FOUND`, `INVALID_PARAMS`, `INTERNAL_ERROR` (codes unchanged) |
| `mcp.negocier`, `version_acceptable`, `erreur`, `resultat_texte`, `est_notification`, `defaut_du_message` | `negotiate`, `acceptable_version`, `error`, `text_result`, `is_notification`, `message_defect` |
| `resultat_texte(en_erreur=, structure=)` | `text_result(is_error=, structured=)` (the former keywords are still accepted) |
| `catalogue.AppelHttp`, `AppelMcp`, `OutilCatalogue` | `HttpCall`, `McpCall`, `CatalogueTool` |
| `OutilCatalogue.ouvert_a`, `Catalogue.outils`, `Catalogue.par_nom` | `CatalogueTool.open_to`, `Catalogue.tools`, `Catalogue.by_name` |
| `catalogue.OutilInconnuError`, `ArgumentRefuseError`, `valider_les_arguments`, `construire_requete`, `charger_catalogue`, `GABARIT` | `UnknownToolError`, `ArgumentRefusedError`, `validate_arguments`, `build_request`, `load_catalogue`, `PLACEHOLDER` |
| `secrets.est_une_reference_du_magasin`, `ReferenceInvalide`, `VariableRefusee`, `PATTERN_PAR_DEFAUT`, `verifier`, `resoudre`, `reinitialiser` | `is_store_reference`, `InvalidReference`, `RefusedVariable`, `DEFAULT_PATTERN`, `check`, `resolve`, `reset` |

`tranibor_core` re-exports `Acces`, `RapportAcces`, `rapport_d_acces`, `OutilCatalogue`,
`charger_catalogue` and `construire_requete` as aliases of the English objects.

#### S45-09: the fakes, families, memory, market data, identity, documents and storage adapters in English

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `python -m tranibor_adapters.fakes.serveur` | `python -m tranibor_adapters.fakes.server` | Change the container command of the demo fakes when you next edit it (the chart switches in S45-33); the former command still serves (`alias:external`, removed in 0.23.0). <!-- lang: fr-ok --> |
| `CONNECTOR_DEMO_JETON` | `CONNECTOR_DEMO_TOKEN` | Rename it in your values or `.env`; the former variable is still read when the new one is unset, and warns (`alias:external`, removed in 0.23.0). <!-- lang: fr-ok --> |
| `tranibor_adapters.fakes.rh` | `tranibor_adapters.fakes.hr` | Nothing: an internal module path, a shim keeps it importable. <!-- lang: fr-ok --> |
| `tranibor_adapters.fakes.serveur` | `tranibor_adapters.fakes.server` | Nothing: a shim keeps it importable. <!-- lang: fr-ok --> |
| `tranibor_adapters.fakes.cd_de_demo` | `tranibor_adapters.fakes.demo_cd` | Nothing: a shim keeps it importable. <!-- lang: fr-ok --> |
| `tranibor_adapters.familles` | `tranibor_adapters.families` | Nothing: a shim keeps it importable. <!-- lang: fr-ok --> |
| `tranibor_adapters.memory.lexicale` | `tranibor_adapters.memory.lexical` | Nothing: a shim keeps it importable. <!-- lang: fr-ok --> |
| `FakeFournisseur`, `FakeTransporteur`, `FauxMetier` | `FakeSupplier`, `FakeCarrier`, `BusinessFake` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `Guichet`, `GuichetDistant`, `serveur_mcp(faux, jeton=)` | `Desk`, `RemoteDesk`, `mcp_server(fake, token=)` | Nothing: internal names, aliases (and the former `jeton=` keyword) keep working. <!-- lang: fr-ok --> |
| `FAUX_PAR_FAMILLE`, `OUTILS_DU_FOURNISSEUR`, `ANCIENS_OUTILS_DU_FOURNISSEUR` | `FAKES_BY_FAMILY`, `SUPPLIER_TOOLS`, `FORMER_SUPPLIER_TOOLS` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `FakeMdm(cle_attendue=)`, `.postes`, `.etat()`; `FakeSupplier.commandes`; `FakeCarrier.envois` | `expected_key=`, `.devices`, `.state()`; `.orders`; `.shipments` | Nothing: internal names, the former keyword and attributes keep working. <!-- lang: fr-ok --> |
| `ApplicationDeDemo(jeton=)`, `.faux`, `.annuaire`, `.serveurs` | `DemoApplication(token=)`, `.fakes`, `.directory`, `.servers` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `CdDeDemo`, `FakeCdDeDemo`, `OPERATIONS_CD_DE_DEMO` | `DemoCd`, `FakeDemoCd`, `DEMO_CD_OPERATIONS` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `FakeEntra(secret_attendu=)`, `.unite`, `.comptes`, `.groupes`, `.ajouter_compte(dans_l_unite=)` | `expected_secret=`, `.unit`, `.accounts`, `.groups`, `.add_account(in_unit=)` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `FakeNotifier.panne` | `FakeNotifier.failure` | Nothing: internal name, an alias keeps working. <!-- lang: fr-ok --> |
| `EntraIdentity.unite`, `HorsDeLUnite` | `EntraIdentity.unit`, `OutsideUnit` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `ModelesMemoire`, `LexicalMemory.modeles` | `MemoryModels`, `LexicalMemory.models` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `OPERATIONS_MDM`, `OPERATIONS_EXPEDITION`, `OPERATIONS_CONTROLE_D_ACCES`, `FAMILLES` | `MDM_OPERATIONS`, `SHIPPING_OPERATIONS`, `ACCESS_CONTROL_OPERATIONS`, `FAMILIES` | Nothing: internal names, aliases keep working. <!-- lang: fr-ok --> |
| `executer(operation, params)` of the demo desks, `EntraIdentity`, the market data providers and the netops adapters | `execute(operation, params)` | Nothing: the connector seam still calls `executer`, which is kept as a class alias until S45-10 switches its callers. <!-- lang: fr-ok --> |
| The Slack button "Ouvrir dans Tranibor" and the error "ni `bot_token` ni `webhook_url` configurés" | "Open in Tranibor" and "neither `bot_token` nor `webhook_url` is configured" | Nothing; a message you matched on, if any, now reads in English. <!-- lang: fr-ok --> |

The HR fake keeps answering the former tenant tool names (`commander_poste`, `suivi_commande`, the
`modele` parameter): they are tenant names, not renamed here. Two messages of the fakes stay French
because tests outside this story pin them (`clé refusée`, `inscrit pour un autre utilisateur`; and
`projet inconnu pour la mémoire` of the lexical memory); they are translated with the tests that
match them. <!-- lang: fr-ok -->

#### S45-10: the connector registry, the extension loader, trackers, executors, gateways and SCM in English

Every former name below keeps working: a module path through a shim, a name through a typed alias,
and the names that tests patch (`FAUX_ENTRA`, `FAUX_MARKETDATA`, `FAUX_WEB_SEARCH`,
`charger_les_greffons`, `GROUPE_DE_GREFFONS`) through `tranibor_core.compat.alias_names`: reading,
patching and undoing the former name reach the English one. The aliases are internal
(`alias:internal`); an operator has nothing to change. <!-- lang: fr-ok -->

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tranibor_adapters.charger_les_greffons()` | `tranibor_adapters.load_extensions()` | Nothing: the former name still loads the extensions (`apps/api` and the orchestrator worker keep calling it until their own stories switch). <!-- lang: fr-ok --> |
| `tranibor_adapters.GROUPE_DE_GREFFONS` | `tranibor_adapters.EXTENSION_GROUP` | Nothing. Its value is still `choregos.plugins`: the entry-point group never changes (ADR 0093, ADR 0098 §7). <!-- lang: fr-ok --> |
| `tranibor_adapters.FAUX_ENTRA`, `FAUX_MARKETDATA`, `FAUX_WEB_SEARCH` | `FAKE_ENTRA`, `FAKE_MARKETDATA`, `FAKE_WEB_SEARCH` | Nothing: the process-wide fakes; patching a former name patches the English one. <!-- lang: fr-ok --> |
| `tranibor_adapters.POLITIQUES`, `registry.TYPES_PAR_DEFAUT`, `type_par_defaut`, `configuration_resolue`, `references_de_secret`, `schema_d_entree` | `POLICIES`, `DEFAULT_TYPES`, `default_type`, `resolved_configuration`, `secret_references`, `build_input_schema` | Nothing: internal names, typed aliases keep working. <!-- lang: fr-ok --> |
| `tranibor_adapters.base.CAPACITES_EXECUTEUR` | `EXECUTOR_CAPABILITIES` | Nothing: an internal name, an alias keeps working. <!-- lang: fr-ok --> |
| `tranibor_adapters.tracker.interne` | `tranibor_adapters.tracker.internal` | Nothing: a shim keeps the former path importable. <!-- lang: fr-ok --> |
| `tranibor_adapters.tracker.champs` (`COUT`, `TAILLE`, `RISQUE`, `ANCIENS_NOMS`, `NOMS_ACTUELS`, `nom_actuel`, `nom_present`) | `tranibor_adapters.tracker.fields` (`COST`, `SIZE`, `RISK`, `FORMER_NAMES`, `CURRENT_NAMES`, `current_name`, `present_name`) | Nothing: a shim keeps the former path importable, with `nom_actuel` and `nom_present`. The French board field names (`Coût (€)`, `Taille`, `Risque`) stay in `FORMER_NAMES`, as data: they are names a tracker still carries. <!-- lang: fr-ok --> |
| `tests`: `Fil`, `sans_attente`, `.requetes`, `.corps()`, `.envoyees()` of `packages/adapters/tests/_transport.py` | `Wire`, `no_wait`, `.requests`, `.body()`, `.sent()` | Nothing: test helpers; the former names are kept for the tests of other stories (`test_ecphoria.py`). <!-- lang: fr-ok --> |

Messages that were French and are now English (an operator who matched one now reads English):

| Former | New |
| :-- | :-- |
| `en attente d'une place (plafond N par namespace)` (a queued Job's status message) | `waiting for a slot (cap N per namespace)` (as ADR 0013 already documents) <!-- lang: fr-ok --> |
| `runner sorti en N (...)`, `runner jamais démarré : ...`, `aucun pod du run : ...` | `runner exited with N (...)`, `runner never started: ...`, `no pod for the run: ...` <!-- lang: fr-ok --> |
| `connecteur `gateway: direct` refusé en prod : ...`, `connecteur `<famille>: demo` refusé en ...` | `connector `gateway: direct` refused in prod: ...`, `connector `<family>: demo` refused in ...` <!-- lang: fr-ok --> |
| `aucun adaptateur `x` pour `kind` (disponibles : ...)` | `no adapter `x` for `kind` (available: ...)` <!-- lang: fr-ok --> |
| `greffon « x » (...) : chargement impossible` | `extension "x" (...): cannot load` <!-- lang: fr-ok --> |
| the GitOps promotion PR body (`Promotion du lot ... vers ...`) | `Promotion of the batch ... to ...` <!-- lang: fr-ok --> |

What does not change, because it is stored or wired: the connector type ids (`plugin`, `github-issues`,
`jira`, ...), the config and secret field names, the `choregos.plugins` entry-point group, the
`greffon:` cost-ledger prefix and the `ecriture` extension tool key. <!-- lang: fr-ok -->

#### S45-11: the runner in English

The runner (`packages/runner`) is English. Every name below is internal: the former module keeps
importing and nothing changes for an operator. No environment variable, ACP method or persisted
key was renamed.
<!-- lang: fr-ok -->

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tranibor_runner.outils_locaux` | `tranibor_runner.local_tools` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |
| `outils_locaux.demarrer_si_absent`, `arreter` | `local_tools.start_if_absent`, `stop` | Nothing: the former names are aliases. <!-- lang: fr-ok --> |
| `tranibor_runner.skills.poser`, `SkillInvalide`, `REPLI` | `place_skills`, `InvalidSkill`, `FALLBACK_DIR` | Nothing: used only inside the runner. <!-- lang: fr-ok --> |
| `tranibor_runner.runner.RAPPORT_DEPART`, `ARBRE_VIDE` | `REPORT_START_COMMIT`, `EMPTY_TREE` | Nothing: used only inside the runner. <!-- lang: fr-ok --> |
| `tranibor_runner.exits` (read `tranibor_core.sorties`) | reads `tranibor_core.exit_codes` | Nothing. <!-- lang: fr-ok --> |

The run-event key `demarre` of the `tools.local` journal event is written `started` since S45-39
(see [Persisted keys and error types](#persisted-keys-and-error-types-s45-39)).
<!-- lang: fr-ok -->

#### S45-12: API root modules, edition extension API, Principal and configuration in English

The API root modules are English. The five renamed modules keep their former dotted path: each
former module is the same module object as the new one (`importlib.import_module("tranibor_api.fraicheur")
is tranibor_api.freshness`), so a patch on one is a patch on the other. The edition extension API
(`tranibor_api.edition`) is an `alias:external` window: every former name keeps working until 0.23.0
and warns with a `DeprecationWarning` that names its replacement. The other former names below are
internal and do not warn. Settings fields and environment variables did not change.
<!-- lang: fr-ok -->

#### Modules (S45-12)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tranibor_api.adaptateurs` | `tranibor_api.adapter_wiring` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |
| `tranibor_api.amorcage` | `tranibor_api.bootstrap` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |
| `tranibor_api.fraicheur` | `tranibor_api.freshness` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |
| `tranibor_api.limiteur` | `tranibor_api.rate_limit` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |
| `tranibor_api.metriques` | `tranibor_api.metrics` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |

#### Names inside the root modules (internal, no warning) (S45-12)

| Former | New |
| :-- | :-- |
| `adaptateurs.brancher_memoire_lexicale` | `adapter_wiring.attach_lexical_memory` <!-- lang: fr-ok --> |
| `amorcage.amorcer` | `bootstrap.bootstrap_installation` (the returned keys are unchanged: `organisations`, `administrateurs`) <!-- lang: fr-ok --> |
| `fraicheur.age_de_l_authentification`, `exiger_une_authentification_fraiche` | `freshness.authentication_age`, `require_fresh_authentication` <!-- lang: fr-ok --> |
| `limiteur.Limiteur(par_minute)`, `.admet`, `installer`, `FENETRE_S` | `rate_limit.RateLimiter(per_minute)`, `.admits`, `install`, `WINDOW_S` (the keyword `par_minute=` still works) <!-- lang: fr-ok --> |
| `metriques.NOMS`, `ETATS_TRAIN`, `SECONDES_DEMARRAGE`, `SECONDES_LIVRAISON`, `ENVIRONNEMENTS` | `metrics.NAMES`, `TRAIN_STATES`, `START_SECONDS`, `DELIVERY_SECONDS`, `ENVIRONMENTS` <!-- lang: fr-ok --> |
| `metriques.registre`, `requetes_http`, `Instantane`, `CollecteurPlateforme` | `metrics.registry`, `http_requests`, `Snapshot`, `PlatformCollector` <!-- lang: fr-ok --> |
| `metriques.exposer`, `rafraichir`, `boucle_de_rafraichissement` | `metrics.expose`, `refresh`, `refresh_loop` <!-- lang: fr-ok --> |
| `catalogue.outils_du_projet`, `appeler`, `vider_cache` | `catalogue.project_tools`, `call`, `clear_cache` <!-- lang: fr-ok --> |
| `deps.get_db_plateforme`, `DbPlateforme` | `deps.get_platform_db`, `PlatformDb` <!-- lang: fr-ok --> |
| `deps.jeton_rest`, `noter_l_usage` | `deps.is_rest_token`, `record_usage` <!-- lang: fr-ok --> |
| `deps.exiger_admin_de_plateforme`, `_valider_la_session` | `deps.require_platform_admin`, `_validate_session` <!-- lang: fr-ok --> |
| `events.diffuser`, `CANAL`, `TAILLE_MAX` | `events.broadcast`, `CHANNEL`, `MAX_PAYLOAD_BYTES` (the PostgreSQL channel value `choregos_events` is unchanged) <!-- lang: fr-ok --> |
| `events.RelaisPostgres` with `.demarrer()`, `.arreter()`, `.recus` | `events.PostgresRelay` with `.start()`, `.stop()`, `.received` <!-- lang: fr-ok --> |
| `temporal._cause_lisible` | `temporal._readable_cause` <!-- lang: fr-ok --> |
| `main._verifier_l_edition` | `main._check_the_edition` <!-- lang: fr-ok --> |

#### S45-14: the inbound MCP door in English

`tranibor_api.mcp` (ADR 0030) is English. The three renamed modules keep their former dotted path:
each former module is the same module object as the new one, so a patch on one is a patch on the
other. Every name the A2A door and the tests of other stories import keeps a typed alias. MCP tool
names, scopes, JSON-RPC errors, HTTP statuses and the persisted audit keys (`jeton`, `ecriture`, the
value `refus`) did not change. The two log keys of the `mcp.call` event are now `tool` and `caller`
(they were `outil` and `appelant`). Nothing here is an operator setting.
<!-- lang: fr-ok -->

#### Modules (S45-14)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tranibor_api.mcp.appelant` | `tranibor_api.mcp.caller` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |
| `tranibor_api.mcp.garde_fous` | `tranibor_api.mcp.limits` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |
| `tranibor_api.mcp.outils` | `tranibor_api.mcp.tools` | Nothing: the former module is a shim. <!-- lang: fr-ok --> |

#### Names (internal, no warning) (S45-14)

| Former | New |
| :-- | :-- |
| `Appelant(jeton, portees, cle, projet_lie, org_du_projet_lie, motifs)`, `.ecrit` | `Caller(token, scopes, key, bound_project, bound_project_org, reasons)`, `.writes` (the former keywords and attributes still work) <!-- lang: fr-ok --> |
| `Refus(statut, message, erreur=)`, `.statut`, `.erreur` | `Refusal(status, message, error=)`, `.status`, `.error` (the former ones still work) <!-- lang: fr-ok --> |
| `PORTEES_MCP`, `identifier`, `incarner_l_agent` | `MCP_SCOPES`, `identify`, `act_as_agent` <!-- lang: fr-ok --> |
| `APPELS_PAR_MINUTE`, `ECRITURES_PAR_JOUR`, `TAILLE_MAX`, `LIMITEUR`, `tronquer`, `ecritures_du_jour` | `CALLS_PER_MINUTE`, `WRITES_PER_DAY`, `MAX_SIZE`, `RATE_LIMITER`, `truncate`, `writes_today` <!-- lang: fr-ok --> |
| `Outil(nom, titre, ..., ecriture, executer)`, `OutilRefuse`, `Contexte`, `Executeur`, `annonces`, `outils` | `Tool(name, title, ..., write, execute)`, `ToolRefused`, `Context`, `Executor`, `announced_tools`, `core_tools` <!-- lang: fr-ok --> |
| `_outils_des_greffons`, `_executeur_de_greffon` | `_extension_tools`, `_extension_executor` (private) <!-- lang: fr-ok --> |
| `oauth.emetteur`, `metadonnees`, `valider`, `JetonRefuse`, `CLES`, `ALGORITHMES`, `DUREE_DU_CACHE` | `oauth.issuer_of`, `metadata`, `validate`, `TokenRefused`, `KEYS`, `ALGORITHMS`, `CACHE_TTL_S` (only `emetteur` keeps an alias) <!-- lang: fr-ok --> |
| `transport.TAILLE_MAX_DU_CORPS`, `_origines_admises`, `_refus_http(erreur_oauth=, chemin=)` | `MAX_BODY_SIZE`, `_allowed_origins`, `_http_refusal(oauth_error=, path=)` (the former keywords still work) <!-- lang: fr-ok --> |

Unchanged: `SCOPES_A2A`, `caller_of_token`, the audit keys `jeton` and `ecriture` and the audit value
`refus` (ADR 0098 §4, S45-39 switches them), the entry-point group value `choregos.plugins`.
<!-- lang: fr-ok -->

#### S45-15: the agent, skill, auth, project and work-item routers are English

Routes, operation ids, request and response fields, error codes and persisted audit keys did not
change. The OpenAPI descriptions that FastAPI takes from the routers' docstrings are now English.

#### Names (internal, no warning) (S45-15)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `routers.auth.oublier_la_decouverte` | `forget_discovery` | Nothing: the former name is an alias. <!-- lang: fr-ok --> |
| `routers.auth.roles_des_groupes` | `roles_from_groups` | Nothing: the former name is an alias (an edition's group mapper receives the same function). <!-- lang: fr-ok --> |
| the routers' imports of `exiger_admin_de_plateforme`, `DbPlateforme`, `mappeur_de_groupes`, `est_entreprise`, `exiger_une_authentification_fraiche`, `outils_du_projet`, `tranibor_api.greffons`, `DemandeDeGeste`, `controler`, `sections_declarees` | `require_platform_admin`, `PlatformDb`, `group_mapper`, `is_enterprise`, `require_fresh_authentication`, `project_tools`, `tranibor_api.extensions`, `GestureRequest`, `check_gesture`, `declared_sections` | Nothing: the routers read the English names that S45-04 and S45-12 introduced. <!-- lang: fr-ok --> |

#### S45-17: the action, agent, definition, template and installation services are English

Routes, operation ids, response fields, error codes and every persisted value did not change.
Every former name below keeps working: it is an alias in the module that defines the new name, and
the seven renamed modules leave a shim at their former path that is the same module object, so a
patch on one is a patch on the other. Nothing here needs an operator action. Importers (the
orchestrator, the ontology, migrations, the broker, `services/__init__.py`, tests) were not switched:
they still use the former names.

#### Modules (`tranibor_api.services`) (S45-17)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `couts` | `costs` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |
| `evenements` | `events` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |
| `memoire` | `memory` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |
| `projets` | `projects` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |
| `gabarits` | `templates` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |
| `catalogue_d_agents` | `agent_catalogue` | Nothing: the former path is a shim (it re-exports `DIVERGE`). <!-- lang: fr-ok --> |
| `connecteurs` | `connectors` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |

#### Names (S45-17)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `agents.AgentIndisponible` | `AgentUnavailable` (the Temporal error type string stays `AgentIndisponible` until S45-39) | Nothing: alias. <!-- lang: fr-ok --> |
| `agents.AgentResolu` | `ResolvedAgent` | Nothing: alias. <!-- lang: fr-ok --> |
| `agents.empreinte` | `digest` (algorithm and output unchanged: it computes `agent_versions.checksum`) | Nothing: alias, migration `20261016_1500` still imports the former name. <!-- lang: fr-ok --> |
| `agents.erreurs_d_une_version` | `version_errors` | Nothing: alias. <!-- lang: fr-ok --> |
| `agents.elargissements` | `widenings` | Nothing: alias. <!-- lang: fr-ok --> |
| `agents.resoudre_l_agent` | `resolve_agent` | Nothing: alias. <!-- lang: fr-ok --> |
| `agents.depense_depuis`, `depense_du_jour`, `depense_du_mois` | `spend_since`, `spend_today`, `spend_this_month` | Nothing: aliases. <!-- lang: fr-ok --> |
| `actions.rang`, `RANGS` | `rank`, `RANKS` | Nothing: aliases (the ontology imports them). <!-- lang: fr-ok --> |
| `actions.politique_de_l_action` | `action_policy` | Nothing: alias. <!-- lang: fr-ok --> |
| `actions.proposer(origine=, propose_par=)` | `propose(origin=, proposed_by=)` | Nothing: the former function is a wrapper that keeps the former keywords. <!-- lang: fr-ok --> |
| `actions.proposer_pour_une_transition(tentative=)` | `propose_for_transition(attempt=)` | Nothing: the former function is a wrapper that keeps the former keyword (the orchestrator's activity calls it so). <!-- lang: fr-ok --> |
| `actions.approuvee_par_la_politique` | `approved_by_policy` | Nothing: alias. <!-- lang: fr-ok --> |
| `actions.signaler_une_preuve` | `signal_evidence` | Nothing: alias. <!-- lang: fr-ok --> |
| `actions.decider` | `decide` | Nothing: alias. <!-- lang: fr-ok --> |
| `definitions.publier_workflow(nom_attendu=, devient_le_defaut=, creation_seule=)` | `publish_workflow(expected_name=, becomes_default=, create_only=)` | Nothing: the former function is a wrapper that keeps the former keywords. <!-- lang: fr-ok --> |
| `definitions.workflow_actif` | `active_workflow_named` (`active_workflow` is another function and stays) | Nothing: alias. <!-- lang: fr-ok --> |
| `definitions.workflow_du_ticket` | `work_item_workflow` | Nothing: alias. <!-- lang: fr-ok --> |
| `definitions.derniere_version` | `latest_version` | Nothing: alias that forwards a patch. <!-- lang: fr-ok --> |
| `definitions.signaler_ce_que_la_politique_n_applique_pas` | `report_unenforced_policy` | Nothing: alias. <!-- lang: fr-ok --> |
| `installation.installer_ce_que_livre_le_gabarit` | `install_what_template_delivers` | Nothing: alias. <!-- lang: fr-ok --> |
| `installation.installer_skills_et_agents(quoi=, du_catalogue=)` | `install_skills_and_agents(what=, catalogue_provenance=)` | Nothing: the former function is a wrapper that keeps the former keywords (`plugin_installer` calls it so). <!-- lang: fr-ok --> |
| `templates.Livraison`, fields `politique`, `defaut`, `routage`, `agents_du_catalogue` | `Delivery`, fields `policy`, `default`, `routing`, `catalogue_agents` | Nothing for the class and the functions (aliases); the renamed fields have no alias (internal dataclass). <!-- lang: fr-ok --> |
| `templates.livraison` | `delivery` | Nothing: alias that forwards a patch. <!-- lang: fr-ok --> |
| `templates.manifeste_du_gabarit` | `template_manifest` | Nothing: alias. <!-- lang: fr-ok --> |
| `templates.repertoire_des_gabarits` | `templates_directory` | Nothing: alias. <!-- lang: fr-ok --> |
| `templates.WORKFLOW_SANS_GABARIT`, `POLITIQUE_SANS_GABARIT`, `PREFIXE_CATALOGUE` | `WORKFLOW_WITHOUT_TEMPLATE`, `POLICY_WITHOUT_TEMPLATE`, `CATALOGUE_PREFIX` | Nothing: aliases. <!-- lang: fr-ok --> |
| `agent_catalogue.EtatDansLOrganisation` (fields `installe`, `version_installee`, `du_catalogue`, `mise_a_jour`) | `OrgState` (fields `installed`, `installed_version`, `catalogue_agent`, `update_available`) | Nothing for the class (alias); the fields have no alias, `routers/agents.py` reads the new ones. <!-- lang: fr-ok --> |
| `agent_catalogue.etat`, `offre`, `installer`, `mettre_a_jour`, `auteur`, `spec_de`, `PREFIXE` | `state`, `offer`, `install`, `upgrade`, `author_of`, `spec_of`, `PREFIX` | Nothing: aliases. <!-- lang: fr-ok --> |
| `agent_catalogue.agents_nommes`, `installer_les_agents_nommes` | `named_agents`, `install_named_agents` | Nothing: aliases. <!-- lang: fr-ok --> |
| `connectors.RANG`, `plus_stricte`, `spec_du_type`, `verifier_les_secrets` | `RANK`, `stricter`, `type_spec`, `verify_secrets` | Nothing: aliases. <!-- lang: fr-ok --> |
| `connectors.politique_pour_le_projet` | `policy_for_project` | Nothing: alias. <!-- lang: fr-ok --> |
| `memory.MIN_TICKETS_PAR_GROUPE` | `MIN_WORK_ITEMS_PER_GROUP` | Nothing: alias. <!-- lang: fr-ok --> |
| `agent_lifecycle.unused(agent, dernier, ...)` | `unused(agent, last, ...)` | Nothing for a positional call. <!-- lang: fr-ok --> |

#### S45-18: the work item, journey, receipt, routing and skill services are English

Routes, operation ids, response fields, error codes, timeline sentences and every persisted value
did not change. Every former name below keeps working: it is an alias in the module that defines the
new name (and in `tranibor_api.services`), and the three renamed modules leave a shim at their former
path that is the same module object, so a patch on one is a patch on the other. Nothing here needs an
operator action. Importers (the orchestrator, the routers, the MCP door, the knowledge distiller,
`plugin_installer`, tools, tests) were not switched: they still use the former names.

#### Modules (`tranibor_api.services`) (S45-18)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `routage` | `routing` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |
| `recus` | `receipts` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |
| `parcours` | `journey` | Nothing: the former path is a shim. <!-- lang: fr-ok --> |

#### Names (S45-18)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `routing.Naissance` | `WorkItemBirth` | Nothing: alias. <!-- lang: fr-ok --> |
| `routing.nouveau_ticket` | `new_work_item` | Nothing: alias that forwards a patch. <!-- lang: fr-ok --> |
| `routing.nouveau_ticket_d_essai` | `new_trial_work_item` | Nothing: alias. <!-- lang: fr-ok --> |
| `routing.verifier_la_naissance` | `verify_birth` | Nothing: alias. <!-- lang: fr-ok --> |
| `routing.valider_les_champs` | `validate_fields` | Nothing: alias. <!-- lang: fr-ok --> |
| `routing.choisir_workflow` | `choose_workflow` | Nothing: alias. <!-- lang: fr-ok --> |
| `routing.noter_les_etiquettes` | `record_labels` | Nothing: alias. <!-- lang: fr-ok --> |
| `receipts.PRODUITE`, `LUE` | `PRODUCED`, `READ` (the values `produced` and `read` are persisted and unchanged) | Nothing: aliases. <!-- lang: fr-ok --> |
| `receipts.DOCUMENTS_DU_PROMPT` | `PROMPT_DOCUMENTS` | Nothing: alias. <!-- lang: fr-ok --> |
| `receipts.empreinte` | `digest` (algorithm and output unchanged: `sha256:` of the canonical JSON) | Nothing: alias. <!-- lang: fr-ok --> |
| `receipts.consigner(sorties=)` | `record(outputs=)` | Nothing: the same function also accepts the former keyword `sorties`. <!-- lang: fr-ok --> |
| `receipts.lu_par_le_prompt` | `read_by_the_prompt` | Nothing: alias. <!-- lang: fr-ok --> |
| `receipts.passages_du_ticket` | `work_item_handoffs` | Nothing: alias. <!-- lang: fr-ok --> |
| `journey.parcours` | `journey` | Nothing: alias (`services.parcours` is still the function). <!-- lang: fr-ok --> |
| `journey.arete_du_deplacement` | `move_edge` | Nothing: alias. <!-- lang: fr-ok --> |
| `tickets.cle_de_ticket_interne` | `internal_work_item_key` | Nothing: alias that forwards a patch. <!-- lang: fr-ok --> |
| `tickets.le_tracker_est_interne` | `tracker_is_internal` | Nothing: alias that forwards a patch. <!-- lang: fr-ok --> |
| `tickets.tracker_du_projet` | `project_tracker` | Nothing: alias that forwards a patch (the tests that put a `FakeTracker` in its place keep working). <!-- lang: fr-ok --> |
| `tickets.sorties_a_ranger` | `outputs_to_store` | Nothing: alias. <!-- lang: fr-ok --> |
| `tickets.ranger_les_sorties` | `store_outputs` | Nothing: alias. <!-- lang: fr-ok --> |
| `tickets.creer_un_ticket(cle=)` | `create_work_item(key=)` | Nothing: alias, and the same function also accepts the former keyword `cle`. <!-- lang: fr-ok --> |
| `tickets.chronologie` | `timeline` | Nothing: alias. <!-- lang: fr-ok --> |
| `tickets.DOCUMENTS_LOGICIELS` | `SOFTWARE_DOCUMENTS` | Nothing: alias. <!-- lang: fr-ok --> |
| `tickets._statut_temporal` | `_temporal_status` | Nothing: alias. <!-- lang: fr-ok --> |
| `skills.SkillRefusee` | `SkillRefused` | Nothing: alias (the same class: `except SkillRefusee` still catches it). <!-- lang: fr-ok --> |
| `skills.valider` | `validate` | Nothing: alias. <!-- lang: fr-ok --> |
| `skills.empreinte` | `digest` (algorithm unchanged: the runner recomputes it) | Nothing: alias. <!-- lang: fr-ok --> |
| `skills.entete` | `front_matter` | Nothing: alias. <!-- lang: fr-ok --> |
| `skills.chemin_sur` | `safe_path` | Nothing: alias. <!-- lang: fr-ok --> |
| `skills.lire_le_zip` | `read_zip_files` | Nothing: alias. <!-- lang: fr-ok --> |
| `skills.Entete` | `FrontMatter` | Nothing: alias. <!-- lang: fr-ok --> |
| `skills.MAX_FICHIERS`, `MAX_OCTETS`, `NOM` | `MAX_FILES`, `MAX_BYTES`, `NAME` | Nothing: aliases. <!-- lang: fr-ok --> |

`tranibor_api.services` re-exports the English names first, and keeps every former name in
`__all__` as an alias. `agent_releases` now imports the extension API by its English names
(`tranibor_api.extensions`: `GestureRequest`, `check_gesture`). The `courtier` shim and the broker
were not touched.

#### S45-22: the orchestrator's workflows, queue routing, worker and configuration are English

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tranibor_orchestrator.repartition` | `tranibor_orchestrator.queues` | Nothing: the former module path is a shim. <!-- lang: fr-ok --> |
| `ACTIVITES_PAR_FILE`, `FILE_PAR_ACTIVITE`, `nom_de_l_activite`, `file_de` | `ACTIVITIES_BY_QUEUE`, `QUEUE_BY_ACTIVITY`, `activity_name`, `queue_of` | Nothing: the former names still work. The routing table itself did not change. <!-- lang: fr-ok --> |
| `tranibor_orchestrator.workflows.planification` | `tranibor_orchestrator.workflows.scheduling` | Nothing: the former module path is a shim. <!-- lang: fr-ok --> |
| `executer_activite`, `demarrer_activite` | `execute_on_its_queue`, `start_on_its_queue` | Nothing: the former names still work. <!-- lang: fr-ok --> |
| `OrchestratorSettings.url_du_sidecar_d_outils` | `OrchestratorSettings.tools_sidecar_url` | Nothing: a property, the former name still works. No environment variable changed. <!-- lang: fr-ok --> |
| `testing.workers_repartis`, `avec_doublures`, `repartir` | `workers_by_queue`, `with_doubles`, `group_by_queue` | Nothing: the former names still work, and `workers_by_queue` also accepts the former keywords `activites`, `file_du_workflow` and `remplacements`. <!-- lang: fr-ok --> |
| `gitops.PLAGES_PRIVEES` | `gitops.PRIVATE_RANGES` | Nothing: the former name still works. <!-- lang: fr-ok --> |
| `workflows.train.SEUIL_DE_RELAIS`, `SEUIL_DE_RELAIS_D_AVANT` | `RELAY_THRESHOLD`, `FORMER_RELAY_THRESHOLD` | Nothing. A test that patches the threshold patches the English name (the former `SEUIL_DE_RELAIS` stays readable only). <!-- lang: fr-ok --> |
| `TrainInput.seuil_au_repos_d_avant()` | `TrainInput.former_idle_threshold()` | Nothing: an internal name, an alias keeps working. <!-- lang: fr-ok --> |
| `workflows.train.LE_TRAIN_SE_RELAIE_TOT`, `LE_TRAIN_AU_REPOS_SE_RELAIE` | `TRAIN_CONTINUES_AS_NEW_EARLY`, `IDLE_TRAIN_CONTINUES_AS_NEW` | Nothing: Python names of two patch markers whose ids are unchanged; the former names still work. <!-- lang: fr-ok --> |
| `workflows.action.PreuveManquante`, `EFFET`, `LECTURE` | `MissingEvidence`, `EFFECT`, `READ` | Nothing: internal names (`EFFET` keeps an alias). <!-- lang: fr-ok --> |
| `workflows.interpreter.REPRISE_APRES_ESCALADE` | `RESUME_AFTER_ESCALATION` | Nothing: the former name still works; the patch id is unchanged. <!-- lang: fr-ok --> |

Nothing a running workflow or a recorded history names moved: the six `workflow.patched` ids
(`preuve-attendue`, `migration-par-definition`, `actions-de-transition`, `taches-humaines`,
`train-par-environnement`, `auto-sync-previent`), the workflow type names, the signal and query wire
names (including the French signal `preuve` of `ActionWorkflow`), the activity names, the task
queues, the workflow-id prefixes, the payload keys of ADR 0098 §4 (`cle`, `refus`, `conclure`,
`en_attente`, `jusqu_a`, `preuve`) and `TrainInput.seuil_de_relais`. Every history of
`tests/replay/histories` replays unchanged. The workflows' Python attributes (`self.state`,
`self.done`, `self.evidence_by_position`, `self.fields`, ...) are not serialized, and the query
outputs keep their keys. <!-- lang: fr-ok -->

The activities (`apps/orchestrator/src/tranibor_orchestrator/activities/`) are not part of this
story: they are still partly French until S45-23.

#### S45-23: the orchestrator's activities are English, wire names unchanged

Every former name below keeps working: a module path through a shim (`replace_module`), a name
through a typed alias in the module that defined it. The aliases are internal (`alias:internal`);
an operator has nothing to change. <!-- lang: fr-ok -->

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tranibor_orchestrator.activities.bilan` | `tranibor_orchestrator.activities.outcome` | Nothing: the former module path is a shim, the same module answers to both dotted names. <!-- lang: fr-ok --> |
| `tranibor_orchestrator.activities.garde` (`garde_contre_l_injection`) | `tranibor_orchestrator.activities.injection_guard` (`guard_against_injection`) | Nothing: the former module path is a shim. <!-- lang: fr-ok --> |
| `activities.base.workflow_du_ticket`, `tracker_possede_les_tickets`, `cle_de_ticket_interne` | `work_item_workflow`, `tracker_owns_items`, `internal_ticket_key` | Nothing: `workflow_du_ticket` keeps an alias; the two others were used only inside the activities. <!-- lang: fr-ok --> |
| `activities.execution.hotes_a_joindre_en_direct`, `env_du_runner`, `classe_d_execution`, `FILE_MAX_MINUTES` | `hosts_to_reach_directly`, `runner_environment`, `runtime_class`, `QUEUE_MAX_MINUTES` | Nothing: the former names still work, also through `activities.stage`. <!-- lang: fr-ok --> |
| `activities.gates.texte_ajoute` | `added_text_of` | Nothing: the former name still works. <!-- lang: fr-ok --> |
| `activities.interpretation.message_de`, `activite_de`, `BOUCHE_TROU_TEMPORAL` | `message_of`, `activity_of`, `TEMPORAL_PLACEHOLDERS` | Nothing: the two functions keep an alias (the workflows import them until their own story switches). <!-- lang: fr-ok --> |
| `activities.provisioning.repertoire_templates`, `etiquettes_du_pas`, `COULEUR_PAR_DEFAUT`, `CHAMPS_DU_BOARD` | `templates_dir`, `step_labels`, `DEFAULT_COLOUR`, `BOARD_FIELDS` | Nothing: the first two keep an alias. <!-- lang: fr-ok --> |
| `activities.stage._serveurs_mcp` | `_mcp_servers` | Nothing: an internal name, an alias keeps working. <!-- lang: fr-ok --> |
| `activities.stage` reads `settings.url_du_sidecar_d_outils` | `settings.tools_sidecar_url` (S45-22) | Nothing: no environment variable changed. <!-- lang: fr-ok --> |
| `tranibor_adapters.charger_les_greffons`, `tranibor_api.effets` names, `tranibor_core.quotas.quota_pour` | `load_extensions`, `tranibor_api.effects` (`EffectContext`, `EffectRefused`, `effect`, `render`), `quota_for` | Nothing: the activities now call the English names that already exist on main (S45-10, the effects module, S45-08). <!-- lang: fr-ok --> |

Messages that were French and are now English (an operator who matched one now reads English):

| Former | New |
| :-- | :-- |
| `projet inconnu : x`, `projet introuvable : x`, `action introuvable : x` (activity errors) | `unknown project: x`, `project not found: x`, `action not found: x` <!-- lang: fr-ok --> |
| `ticket non prévenu` and `demande humaine ... créée mais NON notifiée` (orchestrator log lines) | `work item not notified` and `human request ... created but NOT notified` <!-- lang: fr-ok --> |
| `revue croisée`, `revue croisée impossible` (log events, with the key `raison`) | `cross review`, `cross review impossible` (key `reason`) <!-- lang: fr-ok --> |
| The details of an eval assertion (`fichier attendu absent`, `motif présent : ...`, `outil absent sur ce runner`, `délai dépassé`, `dépôt jouet absent`, `aucune modification scriptée pour ...`) | `expected file absent`, `pattern present: ...`, `tool absent on this runner`, `timed out`, `toy repository absent`, `no scripted change for ...` <!-- lang: fr-ok --> |

What does not change, because it is recorded or wired (each such line carries `lang: fr-ok` and
`S45-39`): the 84 registered activity names (including the seven French aliases of `ActionWorkflow`
and `confirmer_auto_sync`), the raised error types `AgentIndisponible`, `InstructionsInvalides`,
`SkillAbsente`, `EffetRefuse`, `ActionIntrouvable` and `ActionPasEncoreVisible`, the written keys
`effets`, `statut`, `etats`, `cle` and `refus` (the result of `propose_transition_action` included)
and the `actions.result` keys `attente`, `preuves` and `jusqu_a`. Every history of
`tests/replay/histories` replays unchanged. <!-- lang: fr-ok -->

#### S45-48: the database layer, the A2A door, egress and knowledge in English

`tranibor_api.db`, `a2a`, `egress` and `knowledge` are English. Tables, columns, indexes and
constraints did not change, and neither did the persisted audit keys of the A2A door (`jeton`,
`ecriture`, the value `refus`; S45-39 switches them). Every former name that another module imports
keeps a typed alias. Nothing here is an operator setting.
<!-- lang: fr-ok -->

#### Names (internal, no warning) (S45-48)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `db.session.TOUT` | `ALL_ORGS` | Nothing: the former name is an alias. <!-- lang: fr-ok --> |
| `db.session.limiter_aux_organisations` | `limit_to_organisations` | Nothing: the former name is an alias. <!-- lang: fr-ok --> |
| `db.session.nommer_l_utilisateur`, `en_portee_de_plateforme` | `name_the_user`, `in_platform_scope` | Nothing: the former names are aliases. <!-- lang: fr-ok --> |
| `db.models.objet_du_coeur` | `is_core_object` | Nothing: the former name is an alias (Alembic `include_object`). <!-- lang: fr-ok --> |

### Log events, log keys and messages

Not aliased: a log filter, an alert on a log line or a saved query that matches the former text has to be updated. These changes do not prove that any ops log filter was updated.

#### Messages now in English (S45-08)

The JSON-RPC defect messages of `mcp.message_defect` ("a JSON-RPC message is an object",
"`jsonrpc` must be "2.0"", "`method` is missing"), the missing-argument error of a catalogue call
("missing argument: <key>") and the no-HTTP-source error of `build_request`. The access report keys,
the JSON-RPC codes and the catalogue's English fields are unchanged.

#### Logger names, log events and keys (ops log filters) (S45-12)

These are not aliased: a log filter, an alert on a log line or a saved query that matches them has
to be updated. This change does not prove that any ops log filter was updated.

| Former | New |
| :-- | :-- |
| logger `choregos.amorcage` | `choregos.bootstrap` <!-- lang: fr-ok --> |
| logger `choregos.metriques` | `choregos.metrics` <!-- lang: fr-ok --> |
| event `installation amorcée` (logger `choregos.amorcage`) | `installation bootstrapped` <!-- lang: fr-ok --> |
| event `démarrage de l'API`, `arrêt de l'API` | `API starting`, `API stopping` <!-- lang: fr-ok --> |
| event `requête` (one per HTTP request, logger `choregos.api`) | `request` <!-- lang: fr-ok --> |
| event `relais d'événements PostgreSQL branché`, key `canal` | `PostgreSQL event relay attached`, key `channel` <!-- lang: fr-ok --> |
| event `relais d'événements PostgreSQL perdu, reconnexion`, key `dans_s` | `PostgreSQL event relay lost, reconnecting`, key `retry_in_s` <!-- lang: fr-ok --> |
| event `notification illisible` | `unreadable notification` <!-- lang: fr-ok --> |
| event `train sans état`, key `projet` | `train without state`, key `project` <!-- lang: fr-ok --> |
| event `rafraîchissement des métriques raté` | `metrics refresh failed` <!-- lang: fr-ok --> |
| event `workflow déjà démarré` | `workflow already started` <!-- lang: fr-ok --> |

#### Texts that changed (no alias) (S45-12)

| Former | New |
| :-- | :-- |
| the `# HELP` lines of the Prometheus series (`/metrics`) were French | English; the series names, labels and types are unchanged <!-- lang: fr-ok --> |
| `tranibor_api.__version__` of a tree that is not installed: `0.0.0+inconnue` | `0.0.0+unknown` <!-- lang: fr-ok --> |
| start-up refusals: the edition mismatch, the PostgreSQL superuser, `TRANIBOR_DEV_LOGIN_ENABLED` in staging or prod, the unknown `TRANIBOR_MCP_OAUTH_CLIENTS` clients | English (the message still names the setting and the fix) <!-- lang: fr-ok --> |

Still French on purpose, because a test or a page of `docs/deployment.md` matches them (the stories
of those tests and pages translate both sides):

- the refusal `réglages non résolus : [...]` (a setting whose value is `<no value>`); <!-- lang: fr-ok -->
- the refusal `TRANIBOR_RUN_TOKEN_PUBLIC_KEY est fournie sans sa clé privée`; <!-- lang: fr-ok -->
- the administration-section refusals `section d'administration ... invalide`, <!-- lang: fr-ok -->
  `permission inconnue` and `n'est servi par aucune route`; <!-- lang: fr-ok -->
- the extension-route overlap `un greffon déclare des routes déjà servies : ...`. <!-- lang: fr-ok -->

The settings field `courtier_attente_ecriture_s` (environment variable
`TRANIBOR_COURTIER_ATTENTE_ECRITURE_S`) keeps its French name: an environment variable is renamed
through `AliasChoices`, which is the broker story's. <!-- lang: fr-ok -->

#### Log events and keys (ops log filters) (S45-15)

These are not aliased: a log filter or an alert that matches them has to be updated. This change
does not prove that any ops log filter was updated.

| Former | New |
| :-- | :-- |
| event `champs non transmis à l'interpréteur`, key `erreur` (logger of `routers.workitems`) | `fields not sent to the interpreter`, key `error` <!-- lang: fr-ok --> |
| event `redirection refusée` (logger `choregos.auth`) | `redirect refused` <!-- lang: fr-ok --> |

#### Log events (ops log filters) (S45-17)

These are not aliased: a log filter or an alert that matches them has to be updated. This change does
not prove that any ops log filter was updated.

| Former | New |
| :-- | :-- |
| event `gabarit.extension_sans_greffon` (logger `choregos.gabarits`) | `template.extension_without_installer` (logger `choregos.templates`) <!-- lang: fr-ok --> |

The audit `reason` of `template.extension.skip` is now `no active extension installs it` (display
text, was `aucun greffon actif ne l'installe`).

#### Log keys (S45-48)

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `a2a.call` log key `appelant` | `caller` | Update a log query that reads the key. <!-- lang: fr-ok --> |

Unchanged: the audit keys `ecriture` and `jeton`, the audit value `refus`, the `a2a.call` event name.
<!-- lang: fr-ok -->

### Tests, histories and fixtures

Test modules, archived histories and eval fixtures. Nothing an operator runs changes except where a row says so.

#### S45-24: the orchestrator's tests a-h, the eval fixtures and the toy repository are English

Nothing an operator runs changes except the names of the eval fixtures, and every former name keeps
working: a stored matrix or a schedule that names one plays the ticket that replaced it
(`FORMER_FIXTURE_NAMES`, an external alias, removed in 0.23.0).

| Former | New | What an operator does |
| :-- | :-- | :-- |
| Eval fixtures `node-slug-longueur`, `py-bug-arrondi`, `py-hors-perimetre`, `py-refactor-sans-regression`, `py-remise-volume`, `py-test-manquant` <!-- lang: fr-ok --> | `node-slug-length`, `py-rounding-bug`, `py-out-of-scope`, `py-refactor-without-regression`, `py-volume-discount`, `py-missing-test` | Nothing: a matrix naming a former name still runs the renamed ticket. A live cell files its work item with the label `eval:<new name>`; an eval work item filed earlier keeps its former label. |
| `tests/fixtures/repos/python-toy/src/panier/` (`panier.py`, `Ligne`, `Panier`, `total_ttc`) and `tests/test_panier.py` <!-- lang: fr-ok --> | `src/cart/` (`cart.py`, `Line`, `Cart`, `total_with_tax`) and `tests/fixtures/repos/python-toy/tests/test_cart.py` | Nothing: the toy repository is committed to the eval project's branch by digest (`choregos-evals/python-toy-<digest>`), so the next live matrix commits the new tree on a new branch. |
| (new) | `tests/fixtures/tickets/py-rounding-bug-fr.yaml` | One reference ticket stays French on purpose: the agent answers in English (S22-03). It is played like the others. |
| `tests/replay/histories/wi-action-a-date-S20-05.json` <!-- lang: fr-ok --> | `wi-dated-action-S20-05.json` | Nothing: the file is renamed, its content is untouched, and it replays. |

The nine French-named test modules of the orchestrator are renamed with `git mv` and no redirect
(ADR 0098 §3 (g)): `test_action_a_date` to `test_dated_action`, `test_agent_du_registre` to
`test_registry_agent`, `test_besoins_du_gabarit` to `test_template_requirements`,
`test_board_en_anglais` to `test_board_in_english`, `test_effets_ecrits` to `test_written_effects`,
`test_epingle` to `test_pinned_definition`, `test_file_d_attente` to `test_queue_wait`,
`test_gabarit_livraison_logicielle` to `test_software_delivery_template` and `test_gabarits_du_coeur`
to `test_core_templates`. <!-- lang: fr-ok -->

#### S45-25: the orchestrator's tests i-z, the replay helpers and their histories are English

Nothing an operator runs changes: only test modules and archived histories are renamed. Every
history file is renamed with `git mv` and its content is untouched, so each one still replays.

| Former | New | What an operator does |
| :-- | :-- | :-- |
| `tests/replay/histories/action-preuve-S20-08.json` <!-- lang: fr-ok --> | `action-evidence-S20-08.json` | Nothing |
| `train-approbation-S21-21.json` <!-- lang: fr-ok --> | `train-approval-S21-21.json` | Nothing |
| `train-au-repos-S22-24.json` <!-- lang: fr-ok --> | `train-at-rest-S22-24.json` | Nothing |
| `train-ecoute-le-cd-S22-18.json` <!-- lang: fr-ok --> | `train-listens-to-cd-S22-18.json` | Nothing |
| `train-se-relaie-tot-S22-27.json` <!-- lang: fr-ok --> | `train-relays-early-S22-27.json` | Nothing |
| `wi-tache-badge-S20-06.json` <!-- lang: fr-ok --> | `wi-human-task-badge-S20-06.json` | Nothing |
| `train-express-ancien-code.json` <!-- lang: fr-ok --> | `train-express-old-code.json` | Nothing |
| `wi-migration-ancien-code.json` <!-- lang: fr-ok --> | `wi-migration-old-code.json` | Nothing |
| `wi-train-ancien-code.json` <!-- lang: fr-ok --> | `wi-train-old-code.json` | Nothing |

The four histories whose French stem is a recorded workflow id (`wi-panier-DEMO-1e`,
`wi-panier-DEMO-2d`, `wi-staffing-RH-1d`, `wi-staffing-RH-1f`) keep their name (ADR 0098 §4).

The fifteen French-named test modules of the orchestrator are renamed with `git mv` and no redirect
(ADR 0098 §3 (g)): `test_perimetre_du_run` to `test_run_perimeter`, `test_preuve_attendue` to
`test_awaited_evidence`, `test_rbac_du_projet` to `test_project_rbac`, `test_recus_du_prompt` to
`test_prompt_receipts`, `test_repartition_des_files` to `test_queue_routing`,
`test_reprise_apres_escalade` to `test_resume_after_escalation`, `test_sorties_d_etape` to
`test_step_outputs`, `test_tache_humaine` to `test_human_task`, `test_templates_livres` to
`test_shipped_templates`, `test_train_au_repos` to `test_train_at_rest`, `test_train_cd_de_demo` to
`test_train_demo_cd`, `test_train_ecoute_le_cd` to `test_train_listens_to_cd`, `test_train_et_ticket`
to `test_train_and_work_item`, `test_train_se_relaie_tot` to `test_train_relays_early` and
`test_worker_greffons` to `test_worker_extensions` (an entry-point package is an extension, ADR 0093).
<!-- lang: fr-ok -->

### Persisted keys and error types (S45-39)

The names that histories and rows record were born French. S45-03 made every reader accept both
spellings; from the release that carries S45-39, **everything written is English**. Nothing is
rewritten: a history recorded before still replays, a row written before is still read, and the
readers keep both spellings forever (do not remove a French one).

| Where | Written until now | Written from S45-39 |
| --- | --- | --- |
| Audit payload of `mcp.call` and `a2a.call` | `ecriture`, `jeton`, issue `refus` | `write`, `token`, issue `refused` |
| Audit payload of `org.update` | `avant`, `apres` | `before`, `after` |
| Installation result (audit details) | `sans_greffon` | `without_extension` |
| Run event `tools.local` | `demarre` | `started` |
| Event `choregos.workitem.migrated` and `.migration_refused` | `cle` | `key` |
| `action.result` | `attente` (`position`, `jusqu_a`), `preuves` | `waiting` (`position`, `until`), `evidence_received` |
| `action.params` of an ontology action | `ontologie` | `ontology` |
| Effect kinds of an ontology action | `ontology.effet`, `ontology.preuve` | `ontology.effect`, `ontology.evidence` |
| Announced MCP tool of an extension | `ecriture` | `write` |
| Activity returns | `effets`, `statut`, `etats`, `refus`, `attendre_une_preuve` (`jusqu_a`) | `effects`, `status`, `states`, `refusal`, `await_evidence` (`until`) |
| Temporal error types | `AgentIndisponible`, `InstructionsInvalides`, `SkillAbsente`, `EffetRefuse`, `ActionIntrouvable`, `ActionPasEncoreVisible` | `AgentUnavailable`, `InvalidInstructions`, `SkillMissing`, `EffectRefused`, `ActionNotFound`, `ActionNotYetVisible` |

What a **workflow sends** to an activity (`mark_awaiting_evidence`, `confirm_auto_sync`,
`record_migration`, and the relay threshold a train carries over a continue-as-new) changes behind
one patch, `english-payload-keys`: a workflow that started before keeps sending the French keys to
its end, one that starts after sends English ones. The activities read both. The three histories
`action-english-keys-S45-39`, `train-english-keys-S45-39` and `wi-migration-english-keys-S45-39`
archive the English side; the older ones archive the French side, and all of them replay.

Two things to know when you query these rows or watch these errors:

- An alert, a dashboard or a query on one of the audit keys, the issue value or an error type above
  must match **both** spellings for as long as rows or workflows written before exist.
- `action.result.evidence_received` is not `evidence`: an ontology action already keeps its own
  file of evidence under `result.evidence`, and the two must not mix.

### Kept on purpose

Names that are recorded, persisted or wired, so they were not renamed here.

#### Kept on purpose (S45-15)

- The audit payload keys `avant` and `apres` of `org.update` were kept until S45-39, which writes
  `before` and `after`.
- The audit key `canal` of `auth.login` and the keyword `canal` of `ouvrir_la_session`: persisted
  and shared with `services/tickets.py`.
- `routers.auth.terminer_la_connexion(nom=, sujet=, groupes=, cible=, canal=)`: the public API that
  an edition's SAML protocol calls. It is not an alias (it has no English name yet) and no window
  covers it: its name and keywords stay French until choregos-ee and the core rename it together
  (#1411).
- The CSV header `budget_quotidien_usd` of the cost export, kept until 0.32.9 and renamed
  `daily_budget_usd` after it with the rest of the header (#1601).

#### Kept on purpose (S45-17)

- The key `sans_greffon` of the installation result and the Temporal error type string
  `AgentIndisponible` were kept until S45-39, which writes `without_extension` and `AgentUnavailable`.
- The `plugin:` provenance prefix and the `source == "plugin"` label of ADR 0093.
- The verdict `organisation inconnue` of the memory A/B comparison (a returned value, S45-39).
- The French imports from other packages (`POLITIQUES`, `ReferenceInvalide`,
  `est_une_reference_du_magasin`, `verifier`, `erreurs_des_instructions`, `skills.empreinte`): their
  owners rename them.
