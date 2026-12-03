# 0263 — The MCP catalogue may follow a signed feed between releases

- **Status**: proposed, 2026-12-02, by the product owner's request of that day (the MCP servers page:
  "the list is dated and must update itself")
- **Concerns**: `tranibor_core.mcp_catalogue` (`load`, `bundled`, `use_feed`, `icons_dir`, `feed.py`,
  `feed_public_key`), `tranibor_core.catalogues.CatalogueMeta` (`origin`, `fetched_at`), the API's
  `services/mcp_catalogue_feed.py` and its loop in the lifespan, the settings
  `TRANIBOR_MCP_CATALOGUE_FEED_URL`, `_PUBLIC_KEY`, `_CACHE`, `_REFRESH_HOURS`, the chart values
  `tranibor-api.mcpCatalogue.feed`, `tools/catalogues/build_feed.py`, `.github/workflows/catalogue-feed.yml`,
  the contract `CatalogueMeta` (through a `contract-change` PR); amends
  [ADR 0065](0065-catalogues-of-mcp-servers-and-skills.md) §1 ("a versioned file in the image, never a
  live feed")

## Context

ADR 0065 made the MCP catalogue a reviewed file in the image: no network at runtime, nothing followed
upstream by itself. The review stays right; the delivery does not. A refreshed catalogue merged on main
reaches a deployment only with the next Tranibor release it installs, and an operator who upgrades
quarterly shows a list a quarter old: servers that moved, OAuth endpoints that changed, vendors that
launched a hosted server meanwhile. The catalogue is data, reviewed in a pull request like code, but it
does not need the code's release train.

What 0065 refused stays refused: proxying the registry live (tens of thousands of unvetted entries), and
any list that changes without a person merging it.

## Decision

1. **The project publishes what it merged, signed.** When `catalogue.yaml` changes on main, a workflow
   builds a bundle (`mcp-catalogue.tar.gz`: `catalogue.json`, the file as validated, and the icons the
   entries name), byte-deterministic, signs it with the project's Ed25519 key (a repository secret) and
   replaces the assets of the rolling pre-release `catalogue-feed`. The feed is exactly the reviewed
   file of main; no step adds or removes an entry.
2. **A deployment opts in; the default is off.** Without `TRANIBOR_MCP_CATALOGUE_FEED_URL` the API never
   downloads anything and serves its image's file, as 0065 said. With it, each API replica downloads the
   bundle and `<url>.sig` shortly after start (jittered) and about every 24 hours, through the API's own
   HTTP settings (`HTTPS_PROXY` honoured). Each replica fetches for itself; two replicas may serve two
   versions for at most one period.
3. **What may be served.** A bundle is taken only when, in this order: its signature verifies under the
   public key pinned in the code (`tranibor_core/mcp_catalogue/feed_public_key`) or the operator's
   (`TRANIBOR_MCP_CATALOGUE_FEED_PUBLIC_KEY`, for a mirror they re-sign); its members are `catalogue.json`
   and `icons/<id>.svg|png`, small regular files with plain names, nothing else; its catalogue honours
   **this release's** schema; and it is newer than the image's file (a later CalVer, or the same one
   generated later). After an upgrade the image's file may be the newer one, and it wins.
4. **Schema compatibility.** `schema_version` must equal the one the release reads, or the whole bundle
   is refused with "upgrade to take it". An entry field the release does not know is dropped before
   validation: an additive field (an icon) never stops an older release from taking newer entries. A
   field whose meaning changes, or a new field older releases must not ignore, bumps `schema_version`.
5. **Every failure keeps what was served.** A refused bundle, an unreachable host, a timeout: the API
   keeps serving the image's file (or the feed it took earlier), logs it, and says it in the catalogue's
   provenance (`sources.feed`: "serving 2026.12.1", "refused: …", "unreachable: …"). The meta says where
   the list comes from (`origin: bundled | feed`, `fetched_at`), and the console's line under the title
   names the feed and its date.
6. **Kept across restarts.** The last verified bundle is kept in the replica's cache directory
   (`TRANIBOR_MCP_CATALOGUE_FEED_CACHE`, `/tmp` by default) and verified again when read back at start,
   so a restart does not fall back to an older list while the network is slow.
7. **Installing is unchanged.** A feed's entry installs through the same door as a bundled one: an
   organisation connector, tools born closed, the administrator only; the connector records the entry's
   id and the served catalogue's version, so a later version shows as an update.

## Consequences

- A merged catalogue refresh reaches every opted-in deployment within a day, without a release.
- The signing key is a new secret of the repository: whoever holds it can make every opted-in deployment
  list a server. The key never leaves the workflow's signing step, the tool refuses a key that is not
  the pinned one, and rotating it is a release (the pinned public key) or the operator's override.
- An air-gapped deployment changes nothing: the feed stays off, or points at an internal mirror the
  operator fills and, if they wish, re-signs with their own key.
- The skills catalogue does not follow a feed: a skill's content is gated at install (ADR 0050), and its
  bundle would carry code; it keeps the release train.

## Alternatives discarded

- **Serve the registry or an awesome list live**: unvetted, unsigned, and what 0065 refused.
- **Let the instance pull `catalogue.yaml` from the repository's raw URL**: no signature, and a
  compromised branch or a hijacked DNS would list any server.
- **Sign with cosign / Sigstore keyless**: verification at runtime would need the Rekor and Fulcio hosts
  and a trust root in the image; a pinned Ed25519 key is checked with the `cryptography` library already
  locked, offline.
- **One feed for every catalogue (MCP, skills, agents)**: the others carry content that runs; they keep
  their gates and the release train.
