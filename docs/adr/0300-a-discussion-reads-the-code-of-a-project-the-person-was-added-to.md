# 0300 — A discussion reads the code of a project the person was added to

- **Status**: accepted, 2026-12-14 (owner's decision on point 1); story S63-145; builds on
  [ADR 0235](0235-a-discussion-starts-somewhere-and-every-tool-it-calls-is-booked.md),
  [ADR 0298](0298-a-connector-takes-its-repository-from-its-project.md) and
  [ADR 0073](0073-github-app-installations-are-discovered-not-typed.md)
- **Concerns**: `services/conversation_code.py`, `services/conversation_platform_reads.py`, the `CodeReader`
  protocol of `tranibor_adapters.base`, the `scm` types of the `software-delivery` plugin, `plugins/ask`

## Context

On 2026-12-14, in production, a person asked Ask to change the language of an endpoint. Ask had no tool that reads a
repository: it said so, and proposed a ticket. The ticket's first agent cloned the repository, found no such
endpoint, and stopped on a question. The answer was one search away when the ticket was proposed.

The project already holds what is needed: a source control connector, tested on every repository of the project
(ADR 0298).

## Decision

1. **Being added to the project is the right to read its code**, whatever the person's account may do on the
   forge. A role on the project itself, direct or through a group, whatever the role; or the organisation's
   administrator. A role on the whole organisation does not count: it reads every project's tickets, and nobody
   added that person to this one. Evaluated at every call.
2. **Three readers**: search a text, list a directory, read a file by lines. The default branch only, one
   repository at a time, among those the project declares. They write nothing.
3. **With the connector's identity**, under the installation the organisation claimed. The person's own forge
   account is not asked for: point 1 makes it irrelevant.
4. **In a discussion only.** The MCP door does not announce them: an `mcp:read` token given to a client before
   this decision would otherwise open code its owner never meant to hand over. They are offered only when the
   person may read the code of a project that has a source control.
5. **A capability, not a forge.** An adapter declares `read_code` and `search_code`. GitHub and GitLab have both;
   Azure Repos has `read_code`, its search being an extension on another host.
6. **Like any read**: booked and guarded against injection (ADR 0235), redacted of the secrets it visibly holds, a
   file read being a numbered source that opens on the forge. The words searched do not enter the source. A
   document the discussion then writes names that code in what it was made from (ADR 0295 §10): its reader may
   have no right on the project. Amended 2026-12-19: each code source is therefore `restricted`, and so is the
   version written after it, so that sharing it asks its owner the second confirmation of ADR 0295 §10, and an
   organisation whose `artifacts.sharing` is `not_restricted` keeps it unshared.
7. **Ask reads before it proposes** a ticket that changes an application, and says when what the person speaks
   of is not there.

## Alternatives rejected

- **The person's own forge account** (an MCP server with `user_consent`): the forge's rights would then decide,
  against point 1, and each person would have to connect an account.
- **A clone in the API, searched locally**: one behaviour for every forge, but a disk, a cache and its erasure to
  keep, for a handful of reads per discussion.
- **A run that studies the repository**: minutes and a sandbox for a question answered in seconds. The workflow's
  agents still do it once the ticket exists.

## Consequences

- A project's members may read code their forge account does not show them. Adding somebody to a project is
  therefore a decision about its code too.
- The forge's code search reads an index: it may lag, and GitHub's leaves large files out and allows about ten
  searches a minute. The tool says so when it finds nothing.
- Redaction masks the secrets it recognises, not every one: a secret does not belong in a repository.
- Reading code does not close the web to the discussion, as a restricted base does (ADR 0238); Ask is told never to
  put code into a search.
