---
title: Size an instance for production
description: For operators. The minimum requirements of each installation, how to calculate the capacity an instance needs (runs, nodes, storage, database connections), and the recommendations for production, storage first.
sidebar_position: 1.5
---

# Size an instance for production

**What you will be able to do:** pick an installation that fits, calculate the CPU, memory, storage
and database connections it needs for the number of agent runs you expect, and set it up for
production.

Every figure on this page is a value of the chart (`charts/tranibor/values.yaml` and
`values/prod.yaml`) or a measurement the [deployment reference](../../deployment.md) records. What
an instance really uses depends on your agents: measure it (last section), then adjust. The `runner.*`
settings named below go under `tranibor-orchestrator:` in your values file.

## Minimum requirements

| Installation | Machines | Runs at once | For |
| --- | --- | --- | --- |
| Docker Compose on a laptop | a machine with Docker | a few | trying Tranibor; not a deployment, it listens on `127.0.0.1` only |
| [Single node](../../deployment.md#a-single-node) (`values/single-node.yaml`) | 1 machine: 8 vCPU, 32 GiB of memory, 250 GB of SSD, k3s | 4 (3 agent runs and 1 job) | a small team; supported, with a nightly backup, no high availability |
| [All in one](../../deployment.md#all-in-one) (`values/all-in-one.yaml`) | the same machine, plus the embedded identity provider and object store | 4 | a self-contained install on one cluster |
| A cluster (`values/prod.yaml`) | 3 nodes for the platform, nodes for the agents sized below, external PostgreSQL, Temporal and object store | what you size | production, with high availability |

The software each one needs (Kubernetes 1.29, Helm 3.12, PostgreSQL 15, Temporal 1.22, the
agent-sandbox operator, an OIDC provider) is in the [prerequisites](index.md#prerequisites).

## What the platform itself takes

The platform's own pods do not depend on the number of runs. Requests are what the scheduler
reserves; limits are what a pod may burst to.

| Component | Default values | `values/prod.yaml` | Requests, each | Limits, each |
| --- | --- | --- | --- | --- |
| API (`tranibor-api`) | 2 | 3, autoscaled to 12 | 200m CPU, 512 MiB | 1 CPU, 1 GiB |
| Console (`tranibor-web`) | 2 | 3 | 100m, 256 MiB | 500m, 512 MiB |
| Worker `orchestrator` | 2 | 3 | 200m, 512 MiB (prod: 500m, 1 GiB) | 1 CPU, 1 GiB (prod: 2 CPU, 2 GiB) |
| Worker `executor` | 2 | 3 | 200m, 512 MiB (prod: 500m, 1 GiB) | 1 CPU, 1 GiB (prod: 2 CPU, 2 GiB) |
| Worker `tracker` | 2 | 2 | 100m, 256 MiB (prod: 200m, 512 MiB) | 500m, 512 MiB (prod: 1 CPU, 1 GiB) |
| Worker `memory` | 1 | 2 | 100m, 256 MiB (prod: 200m, 512 MiB) | 500m, 512 MiB (prod: 1 CPU, 1 GiB) |
| **Total** | **1.7 CPU, 4.25 GiB requested** | **4.7 CPU, 10.25 GiB requested** (6.5 CPU, 14.75 GiB at 12 API replicas) | | |

`values/prod.yaml` also keeps a warm pool of 2 sandboxes ready (below: 1.5 CPU and 3 GiB more).

When the chart embeds a dependency (a bench, a single node), add its pod: PostgreSQL 100m and 256 MiB
(5 GiB volume), Temporal 100m and 256 MiB (1 GiB), the LiteLLM gateway 200m and 512 MiB, the Ecphoria
memory 100m and 256 MiB (5 GiB), Keycloak 250m and 768 MiB, the object store 100m and 256 MiB
(20 GiB). In production they are external and sized by whoever runs them, with the starting points
below.

## Calculate the capacity you need

### 1. How many runs at once

An agent run is one pod, from the moment it starts until it ends. Count the runs you expect **at the
same time** at the busiest hour: work items in flight, times the agent steps each runs at once. Call
it **N**.

Two settings bound it, and N must fit under both:

- `tranibor-orchestrator.runner.maxActive`: the runs started at once per namespace; past it, a run
  waits without a pod (0, the default, is no ceiling: set it to N);
- what the `executor` workers follow: `concurrency.waits` (200) times the `executor` replicas, so
  400 with the default values. The runs that wait for a slot count too. Above about 100 runs at work
  per replica, add `executor` replicas: following them takes a good part of a pod's CPU.

`maxActiveJobs` bounds the `job` steps apart (a command, no model), and `maxActivePerProject` keeps
one project from taking every slot: set it to a fraction of N (8 of 20, for example).

### 2. CPU and memory for the agents

Under the default executor and isolation, each run's pod has two containers:

| Container | Requests | Limits |
| --- | --- | --- |
| the agent (`runner.requests`, `runner.limits`) | 500m CPU, 1 GiB | 2 CPU, 6 GiB |
| the runner (`runner.ownResources`) | 250m CPU, 512 MiB | 1 CPU, 2 GiB |
| **one run** | **0.75 CPU, 1.5 GiB** | **3 CPU, 8 GiB** |

```text
agent nodes, requested = (N + W) × 0.75 CPU      and      (N + W) × 1.5 GiB
```

W is the warm pool (`runner.warmPool.size`): sandboxes started in advance so that a run does not wait
for a pod. Requests are what the scheduler guarantees; a run that builds or tests code bursts towards
its limits. Size the agent nodes on the requests, then raise `runner.requests` to what your runs
really use once you have measured them: a request below real use packs too many runs on a node.

### 3. Storage for the sandboxes

Each sandbox has a workspace volume (`runner.sandbox.storage`, 10 GiB) that it keeps while it is
**suspended**: when an agent asks a person a question, its pod goes away and its volume stays, for
24 hours at most by default (`sandbox.suspend_max_hours` in the project's policy). A finished
sandbox keeps its volume 300 seconds (`ttlSecondsAfterFinished`).

```text
workspace storage = (N + S + W) × 10 GiB
```

S is the number of sandboxes waiting for an answer at once. A suspended sandbox takes no run slot
and no CPU, only its volume: on a namespace with a storage or PVC quota, size the quota with this
figure, or the quota, not `maxActive`, becomes the limit.

Each pod also has two scratch spaces on the node's disk (`/exchange` and `/tmp`), unbounded by default
(`runner.sandbox.scratchSizeLimit`). Bound them in production, and give the agent nodes the disk for N
times that bound.

### 4. Database connections

Each process (an API replica, a worker pod) holds at most `pool.size + pool.maxOverflow` connections,
15 by default:

```text
max_connections ≥ (API replicas + worker pods) × 15 + what Temporal and your tools take
```

That is 135 with the default values (2 + 7 pods), and from 195 to 330 with `values/prod.yaml` (3 to 12
API replicas, 10 worker pods). A dedicated outposts door adds its own pool (`size` 5 +
`maxOverflow` 5, per replica). Above a few hundred, put a pooler (PgBouncer, in transaction mode)
in front of PostgreSQL rather than raising `max_connections`.

### An example

A production instance on `values/prod.yaml`, with 20 runs at once at the busiest hour, up to 10
sandboxes waiting for an answer, and the warm pool of 2:

| What | Calculation | Result |
| --- | --- | --- |
| Platform nodes | the prod profile | 4.7 CPU and 10.25 GiB requested, on 3 nodes |
| Agent nodes | (20 + 2) × 0.75 CPU, (20 + 2) × 1.5 GiB | 16.5 CPU and 33 GiB requested |
| Workspace volumes | (20 + 10 + 2) × 10 GiB | 320 GiB of block storage |
| Run slots | `maxActive: 20`, `maxActivePerProject: 8` | 20 is under the executors' 60 |
| PostgreSQL | (12 + 10) × 15 | `max_connections` 400, or a pooler |

The model spend is not sized here: it is bounded by the budgets of each organisation and project
([Budgets and policies](../use/budgets-and-policies.md)) and measured at the gateway.

## Recommendations for production

### Storage

- **Sandbox workspaces on a block storage class.** `runner.sandbox.storageClassName` names it. A
  network block device bounds each volume to its size and lets a suspended sandbox resume on any
  node: `gp3` on EKS, `standard-rwo` or `premium-rwo` on GKE, `managed-csi` on AKS, Ceph RBD or
  Longhorn on premises. Measured on one cluster: 5,000 small files written and committed took 9 s on
  Ceph RBD and 32 s on CephFS. Avoid a node-local provisioner (`local-path`): it bounds nothing, so a
  run can fill the disk the node's other workloads use, and it pins a suspended sandbox to its node.
  The class must give `ReadWriteOnce` and ownership by `fsGroup` (the
  [deployment reference](../../deployment.md#the-workspace-volume-any-storage-class) lists the checks).
- **PostgreSQL through an operator, on block storage.** CloudNativePG or an equivalent, three
  instances (a primary and two replicas on different nodes), continuous WAL archiving to an object
  store for a point-in-time restore ([Backups and restore](backups.md)). The API must not connect as a
  superuser. Start the volume at 50 GiB, as the all-in-one profile does, and watch its growth: the
  audit log grows with use until you set its retention.
- **Temporal on its own database**, never on the platform's, with a history retention that fits how
  long a work item lives.
- **The object store off the cluster, or replicated**, with versioning on the bucket. Its credentials
  need `s3:DeleteObject`: the erasure of a person's data and the retention purge delete files.
- **The memory (Ecphoria) on a persistent volume**, backed up with the rest.
- **Backups that leave the site**, and a restore you have tried: the database to one instant, the
  object store, the memory.

### Compute

- **Nodes kept for the agents.** Label and taint them, then set `runner.sandbox.nodeSelector` and
  `tolerations`: a burst of runs (tests, builds) stays off the nodes that serve people.
- **gVisor for the agents' pods** (`global.runner.runtimeClass`), where your nodes offer it.
- **Replicas on different nodes**: `global.antiAffinity: hard` needs at least as many platform nodes as the
  largest replica count, the API's autoscaling included (3 to 12 in `values/prod.yaml`): an API replica
  without a node of its own stays pending. Keep the pod disruption budgets on.
- **The API autoscaled**, as `values/prod.yaml` does (3 to 12 replicas at 70 % CPU).
- **The run caps set**: `maxActive`, `maxActivePerProject`, `maxActiveJobs` and the warm pool, from the
  calculation above. The console's **Platform** page shows the runs holding a slot and the runs waiting,
  per project.

### Network and control

- **The per-run egress proxy** (`global.egress.enabled`), so that each run reaches only the hosts its
  project allows.
- **The admission policies** of `infra/policies` (Kyverno), installed once per cluster.
- **Monitoring** (`monitoring`: Prometheus or VictoriaMetrics), the audit log exported to your SIEM,
  and its [retention](../../deployment.md#retention-of-the-audit-log) set.

## Measure before you trust the figures

The only load measurement in the repository is one API process on 4 shared vCPUs, in fakes mode:
about 13 requests per second of the console's read mix before slowing
([Load testing](../../load-testing.md)). It says nothing of a cluster, real models or high
availability. Before production, run `tools/load/single_node_load.py` against your own instance, run
a day of real work items, then read what the pods used (`kubectl top`, your monitoring) and set
`runner.requests`, the caps and the replicas from it.

## Go further

- [Install with Helm](install.md): the chart and a first values file.
- [The deployment reference](../../deployment.md): every value, the executors, the storage classes, a
  single node.
- [Backups and restore](backups.md) and [Runbooks](runbooks.md).
