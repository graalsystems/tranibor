# 0324 — A search provider in the MCP catalogue declares what it keeps, and the ceiling bounds its install

- **Status**: accepted, 2026-12-17 (finding #787)
- **Concerns**: `packages/core` (`mcp_catalogue/__init__.py`, `schema.json`, `catalogue.yaml`, `web_search.py`),
  `tools/catalogues` (`overrides.yaml`, `build_mcp_catalogue.py`), `apps/api` (`routers/mcp_catalogue.py`,
  `schemas/catalogues.py`), `packages/contracts` (`McpCatalogueEntry.data_handling`)
- **Amends**: [0083](0083-web-search-is-a-governed-tool-whose-backend-declares-what-it-keeps.md) ("Rely on the
  catalogue's search MCP servers": the follow-up it announced), [0065](0065-catalogues-of-mcp-servers-and-skills.md)

## Context

ADR 0083 bounds the built-in `web_search`: each backend declares what it keeps of a query, and
`PolicyCeiling.web_search` caps retention, reuse and region; an unknown value fails every bound that reads it. It
left the catalogue's search servers out ("no declaration says what their providers keep, so a ceiling cannot bound
them"), so an organisation that closed the built-in tool to providers that keep queries could still install
`tavily` or `perplexity` from the catalogue and send the same queries to the same kind of provider (#787). Their
stdio entries also carried `egress_hosts: []` although each calls its provider's API.

## Decision

1. **An entry may carry `data_handling`**, with the fields of a backend's declaration (ADR 0083 §3):
   `query_retention_days` (0: not kept), `query_reuse`, `region` and `terms_ref` (the provider's terms, as a dated
   address). `null` is unknown. The block is optional; an entry without it makes no declaration. It is in the
   schema, in the entry model and in `GET /orgs/{org}/mcp-catalogue` (additive contract change).
2. **The block is written only from the provider's dated terms**, by hand, in `tools/catalogues/mcp/overrides.yaml`
   (`data_handling:`), never inferred by the generator. `perplexity`, `tavily`, `brave-search`, `kagi` and `exa`
   declare every field unknown: their terms were not reviewed, and a value from memory would make a bound lie.
   `firecrawl` is not in the catalogue (ADR 0086).
3. **The install gate.** `POST /orgs/{org}/mcp-catalogue/{entry_id}/install` refuses an entry whose `data_handling`
   fails the organisation's `PolicyCeiling.web_search` bounds on what is kept (the retention cap, `allow_query_reuse`,
   `regions`), with 422 and `code: data_handling_exceeds_ceiling` (and the `reasons`), by the direct and the gateway
   route alike. The test is the one ADR 0083 uses for a backend (`tranibor_core.web_search`, one function for both), so
   an unknown value fails every bound that reads it: under a ceiling that has a `web_search` section, `allow_query_reuse`
   defaults to false and an entry that does not say it never reuses queries is refused.
4. **What the gate does not read.** A ceiling without a `web_search` section sets no bound, and an installation is
   not refused: the catalogue is not closed by default the way the built-in tool is (a capability that governs
   nothing the organisation asked to govern). `mode` and `backends` name the built-in tool's adapters and are not
   read: a `deny` section still bounds what a provider keeps. An entry without `data_handling` is not gated.
5. **`egress_hosts` of the stdio search entries.** `overrides.yaml` (`egress_hosts:`) names the host where this
   repository already names it: `api.tavily.com` and `api.search.brave.com` (the web search procedures).
   `perplexity` and `kagi` stay empty: no page of the repository names their API host, and it is not guessed.

## Consequences

- A review of a provider's terms is one edit of `overrides.yaml` and `make catalogues`; until then the five
  entries cannot be installed under a ceiling that bounds retention, reuse or region.
- Not covered: the other entries in the `search` category that send queries to a hosted provider (`serpapi`,
  `parallel-search`, `jina`, `searchapi`, `apify`...) carry no block yet, so they are not gated; each needs its terms
  read before a block is written. A server installed outside the catalogue (a custom address) is not gated either.
- The stdio entries are `needs_hosting`: the gate matters for the gateway route and for hosted entries, and for
  every entry the operator's site catalogue (`TRANIBOR_MCP_CATALOGUE_EXTRA`) declares with the block.
