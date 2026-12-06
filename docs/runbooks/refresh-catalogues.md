# Refreshing the shipped catalogues

The MCP server catalogue and the skills catalogue are files in the image,
generated from a reviewed seed and **recorded** answers of the official MCP Registry and GitHub (and, for skills, reduced tarballs of pinned commits)
([ADR 0065](../adr/0065-catalogues-of-mcp-servers-and-skills.md)). Vendors move fast: nine of the
first hundred seed repositories were archived within months. Refresh when a server is added,
when `make catalogues-check` turns red after a seed change. The routine refresh is automatic:
`.github/workflows/catalogue-refresh.yml` runs it every Monday and opens (or updates) the pull
request `chore(catalogue): the MCP library refreshed, <version>` from the branch
`catalogue/mcp-refresh`; this page is what its reviewer, or a maintainer refreshing by hand, does.

## How to know it is this

- `make catalogues-check` (or the `lint` job) fails with a diff of `catalogue.yaml`.
- A replay raises `no recording for POST https://api.github.com/graphql … run the generator with
  --record`: the seed changed, so the GitHub query changed, so its recording is missing.
- A user reports an entry that no longer exists at the vendor.

## Add or change a server

1. Edit `tools/catalogues/mcp/seed.yaml`: `id`, `title`, `publisher`, an English `description`
   (300 characters at most), `categories`, `auth`, and where known the `registry` name and the
   `repo`. A hosted remote the registry does not list goes in `overrides.yaml` under `remotes`,
   with the vendor in `vendors` if it publishes the server itself. Probe the URL first: an MCP
   endpoint answers `200`, or `401` asking for credentials.
2. Record, with the network and a token that can read public repositories:

```bash
GITHUB_TOKEN=$(gh auth token) make catalogues-record
```

3. Read the lines `dropped <id>: <reason>`. A dropped line is the rules working; fix the seed or
   delete the line.
4. Review `git diff` of `catalogue.yaml` (the console's demo data, `apps/web/src/mocks/mcp-catalogue.json`, is
   regenerated with it and checked by `make catalogues-check`): new versions, stars, and above all entries that changed
   from installable to not, or lost `official`. Bump `catalogue_version` in `overrides.yaml`
   (CalVer, `2026.11.0`) when the refresh is meant to be released.
5. Open a pull request with the seed, the recordings under `tests/fixtures/catalogues/` and the
   regenerated file. A person merges it: nothing follows the registry by itself.

## What happens after the merge: the signed feed

Once the refresh is merged on main, `.github/workflows/catalogue-feed.yml` builds the bundle
(`tools/catalogues/build_feed.py build`), signs it with the repository secret
`CATALOGUE_FEED_SIGNING_KEY` and replaces the assets of the `catalogue-feed` pre-release
([ADR 0263](../adr/0263-the-mcp-catalogue-may-follow-a-signed-feed-between-releases.md)). Deployments
that enabled `tranibor-api.mcpCatalogue.feed` serve it within a day, without a release. Check:

- the workflow run is green and its summary has no notice "catalogue feed not published" (the secret
  is missing);
- `gh release view catalogue-feed` lists `mcp-catalogue.tar.gz` and `mcp-catalogue.tar.gz.sig`, and
  after downloading both, `uv run python -m tools.catalogues.build_feed verify mcp-catalogue.tar.gz`
  prints the new version;
- on a deployment, *Library → MCP servers* says "from the project's signed feed, fetched …", or the
  API's `GET /orgs/{org}/mcp-catalogue` meta has `origin: feed` and `sources.feed` says why not.

The feed is taken only when it is **newer** than a deployment's image: bump `catalogue_version` in
`overrides.yaml` for a refresh meant to reach deployments (the same version generated later also counts
as newer). A change to what an existing field of the schema means bumps `schema_version` in
`schema.json`: releases that read the old one then refuse the feed until upgraded, which is the point.

Rotating the key: generate a new Ed25519 key (`openssl genpkey -algorithm ed25519`), put its PEM in the
secret, write its public half (base64 of the 32 raw bytes) in
`packages/core/src/tranibor_core/mcp_catalogue/feed_public_key`, and release. Deployments on the old
release refuse the new signatures (they keep their list) until they upgrade or set `publicKey`.

## Logos

`--record` also fetches each entry's logo (`tools/catalogues/mcp_icons.py`, ADR 0065) into
`packages/core/src/tranibor_core/mcp_catalogue/icons/` and writes `tools/catalogues/mcp/icons.lock.yaml`.
`make catalogues-check` fails on a file that differs from its digest, a missing or orphaned file,
or a file not named after its entry. A wrong logo (a soft 404, another company's): give the vendor
an `icon_domain` in `overrides.yaml` under `vendors`, or delete its lock line and file to show the
initials.

## Probes

`--record` also asks each hosted entry's URL an unauthenticated MCP `initialize` (never a credential, never
a redirect; `tools/catalogues/mcp_probes.py`) and writes `tools/catalogues/mcp/probes.lock.yaml`: the URL and
the day it answered with a 200 or a 401. The catalogue's optional `probed_at` (the console's "Probed on")
is that day. A server that does not answer keeps its earlier day while its URL is unchanged, and loses it
when the URL changes. The replay only reads the lock: `make catalogues-check` stays offline.

## Find candidates

```bash
GITHUB_TOKEN=$(gh auth token) uv run python -m tools.catalogues.discover_mcp --report candidates.md
```

writes a Markdown report and touches nothing else. It reads the official MCP Registry (every
latest active server with a streamable-http remote on the domain its namespace proves, the domain
in the top 20,000 of the Tranco list and not under a hosting platform's public suffix),
`jaw9c/awesome-remote-mcp-servers` (hosted servers with their URL and authentication) and
`punkpeye/awesome-mcp-servers` (repositories by stars, stdio servers). Each hosted candidate gets
one unauthenticated `initialize`, never a credential, never a redirect followed: a 200 says `none`,
a 401 with `resource_metadata` says `oauth`, another 401 says `bearer`; any other answer leaves it
out. The weekly pull request carries the same report under "Candidates outside the seed".

To promote a candidate, paste its seed line into `seed.yaml`, choose its `categories`, rewrite the
description for an administrator (what the server reaches, through whose hosted server), add the
vendor to `vendors` in `overrides.yaml` (its domain) and, when the registry does not list the
remote, the remote under `remotes`. Then record as above. A popular domain is a signal, not a
review: read the vendor's page before promoting, and leave out a relay, a pay-per-call proxy or a
server that runs commands.

### Credentials of the scheduled refresh

A pull request opened with the workflow's own token starts no workflow, so CI does not run on it.
Set the repository secret `CATALOGUE_REFRESH_TOKEN` (a fine-grained token, or a GitHub App's,
with *contents* and *pull requests* write on this repository) and CI runs as on any pull request.
Without it the pull request is still opened: close and reopen it to start CI. The repository
setting *Allow GitHub Actions to create and approve pull requests* must be on either way.

## How to check it is fixed

```bash
make catalogues-check && uv run pytest -q tests/tools packages/core/tests/test_mcp_catalogue.py
```

## The skills catalogue

`make catalogues-record` also re-pins the skills: each repository's `ref` in
`tools/catalogues/skills/seed.yaml` is resolved to a commit, GitHub's stars and archived flag are
recorded, and a reduced tarball of the commit (only the seed's skill folders and the licence files)
is kept under `tests/fixtures/catalogues/skills/`. Then read:

- `dropped <id>: <reason>`: a skill refused by the publisher list, the licence rule, the gate
  (a binary file, `allowed-tools`) or the exclusions. Fix the seed or delete the line.
- `note <id>: asked bundled, delivered by git`: the skill is not eligible to be vendored (a
  copyleft licence, or a high risk: a script, an executable bit, or any outbound URL).
- The diff of `catalogue.yaml` per skill: a new `sha` means upstream changed. **Read the diff of
  the bundled files** (`git diff packages/core/src/tranibor_core/skill_catalogue/bundled/`): they
  are what the image will redistribute and what an agent will read. A new finding or a risk change is
  a reason to drop the skill, not to merge.
- `THIRD_PARTY_NOTICES.md` is regenerated with the bundled set.

To add a skill, add a line (`name`, `categories`, `delivery`), plus a `path` when a repository holds
two skills of that name; the publisher must already be in `publishers.yaml` (a new publisher is a
decision, with its reason, in the same pull request).
