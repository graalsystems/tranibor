---
title: Security model
description: What protects what on a Tranibor instance - organisations, agent sandboxes, network, tokens, secrets, audit - and what is not a wall.
sidebar_position: 7
---

# Security model

Tranibor assumes **an agent may attempt anything**, by mistake or by injection, and that a member of
one organisation will try to read another's. This page is the digest; the full model, with what is
not guarded, is the
[security reference](../../security.md).

## Organisations are isolated in the database

Every request declares the organisations it may see, and PostgreSQL's row-level security refuses the
rest; a request that declares nothing sees nothing. That is why the API must connect as a role that
is **not** a superuser (a superuser ignores row-level security): in `staging` and `prod` it refuses to
start otherwise.

## Agents run in a sandbox

- One pod per run: non-root, no capabilities, a seccomp profile, no service-account token, required
  by the Kyverno policies in `infra/policies`. Set `global.runner.runtimeClass` to run every agent pod
  under gVisor or Kata; a project's policy can demand gVisor.
- A run holds only its own short-lived token. It never holds a provider key (the model gateway gets
  the run's own capped key), nor a connector's credential (the API calls tools for it).
- Writes outside the work item's allowed paths, and to the denied paths of the project's policy, are
  refused; the result is checked by the workflow's gates, not trusted.

## Network: three layers

1. The organisation's network list, which an administrator manages (**Admin › Network**), under a
   ceiling the operator sets (`global.egress.ceiling`).
2. A per-run egress proxy (`global.egress.enabled: true`), the wall for host, port and connection rate.
3. Your cluster's network policies.

The proxy cannot see inside TLS: methods, paths and headers are invisible to it. Allow hosts, not
URLs.

## Pages a model wrote

Ask can write a page with scripts. What a model writes follows what its sources told it, so such a page is treated as
hostile: it runs in a sandboxed frame, from a host of its own (the
[content host](../../deployment.md#the-content-host-where-a-page-written-by-a-model-runs-adr-0301)), with no
session, no storage and a policy that opens no connection. Four things are left that no browser lets a policy stop.
The [page suite](../../security.md#a-page-a-model-wrote-and-what-it-can-do) plays each of them in Chromium, Firefox and WebKit at every change, so that a
browser that starts or stops allowing one is seen.

| What a page that runs can still do | Where | What limits it |
| --- | --- | --- |
| Send out what it shows: a WebRTC connection, a connection or a name resolved in advance (`preconnect`, `dns-prefetch`), a `prerender` | WebRTC in the three; hints in Chromium and WebKit; `prerender` in Chromium | Which pages run: a page written after restricted content or a file was read never runs, and by default only a page made from the person's own words does (`artifacts.pages`). What leaks is at most what the page shows |
| Send the console back in its history | Firefox, WebKit | Ask's box keeps what was typed and not sent |
| Write the clipboard, once the person pressed in the page | the three | The person presses **Use the page** before they click in it; the user guide says to read what they paste |
| Freeze the console with an endless loop | Firefox, WebKit | Closing the tab; Chromium gives the frame its own process |

**What an operator can add.**

- **Keep `artifacts.pages` at its default**, and turn it off for an organisation whose discussions read what must
  never leave, even as a page shows it (**Admin › Artifacts**, **Web pages and diagrams**).
- **Put the content host on another registrable domain** than the console's (`example-content.net` beside
  `app.example.com`): a browser then treats them as two sites, for its cookies and for the process a frame runs in.
  A sibling sub-domain (`content.example.com`) is accepted, not preferred.
- **On browsers you manage**, their own policies reach what a page cannot be refused:
  - Chrome and Edge: `NetworkPredictionOptions: 2` turns off DNS prefetching, preconnection and prerendering, and
    `WebRtcIPHandling: disable_non_proxied_udp` sends WebRTC only through your proxy, which can refuse it;
  - Firefox: the preferences `network.dns.disablePrefetch: true`, `network.prefetch-next: false` and
    `network.http.speculative-parallel-limit: 0`; `media.peerconnection.enabled: false` turns WebRTC off.

  Turning WebRTC off also stops calls and meetings held in that browser.
- **On your network**, refusing outbound STUN and TURN (UDP and TCP 3478, 5349) narrows WebRTC, without closing it:
  a TURN server can listen on 443.

None of these is made by Tranibor, and none is a wall a page cannot meet on a browser that you do not manage: what
decides is still which pages run.

## Tokens and their scopes

| Scope | Opens | Never opens |
| --- | --- | --- |
| `*` | the REST API and the CLI | the MCP and A2A doors |
| `mcp:read`, `mcp:write` | the MCP door, optionally one project | the REST API |
| `a2a` | the A2A door, optionally one project | the REST API |
| an application's token | the A2A door, on its project, 365 days at most | everything else |

Tokens are stored as digests and shown once. **A decision** (approving a specification, a merge, a
release) is taken by a person signed in to the console, never by a token, an MCP client or an A2A
caller, and the sensitive ones ask that person to sign in again.

## Secrets

Connector secrets typed in the console are sealed with AES-256-GCM under a key the deployment holds
(`secrets-keks`): a database dump reveals nothing, and losing the key loses the values
([Secrets](secrets.md)).

## Audit

Every sign-in, token, door call, decision and change of rights is in the audit log (**Admin ›
Audit**), under the same organisation isolation as the rest. Entries of no organisation (sign-ins, tokens,
platform rights) are read by a platform administrator; an organisation's administrators also see the sign-ins
and sign-outs of their members. The log is searched and exported on the server, each export is itself audited,
and so are an output taken away as a file and an administrator reading someone else's run.

On PostgreSQL the log is evidence, not just a table: each organisation's entries form a hash chain the
database links at every insert, the API's own role can neither update nor truncate it, and an entry goes
only with its organisation's deletion. `tranibor-admin audit verify`, run in the API's pod, walks every
chain and names the first entry that was altered, deleted or rewritten. `tranibor-admin audit checkpoint`
signs each chain's end with an Ed25519 key you keep outside the database and the pods; keep the lines it
prints outside too, since they are what shows a rewrite of a whole chain. Entries written before the
upgrade are chained from the upgrade on, not before. How to run both, and what the chain does not stop:
[the audit log as evidence](../../security.md#the-audit-log-as-evidence).

## Supply chain

The images are signed with cosign (keyless), with an SBOM and SLSA provenance attached; the Kyverno
policies can require digest references. Hosted agents' images can be required to carry a trusted
signature (`global.images.hostedCosign: enforce`).

## Reporting a vulnerability

Follow [SECURITY.md](../../../SECURITY.md); do not
open a public issue.
