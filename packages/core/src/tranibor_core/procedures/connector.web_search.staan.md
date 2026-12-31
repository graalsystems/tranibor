---
id: connector.web_search.staan
title: Search the web through Staan
applies_to: {connector: web_search/staan}
audience: org_admin
version: 2
reviewed: 2026-12-30
vendor_docs:
  - {title: "Staan: web search", url: "https://docs.staan.ai/docs/web-search"}
  - {title: "Staan: privacy policy", url: "https://staan.ai/privacy-policy"}
egress: [api.staan.ai]
fields:
  api_key: "your Staan API key, typed once"
  market: "the language and the country the results are ranked for, required: the United States, the United Kingdom, France, Germany and others"
  priority: "which engine is asked first when you declare several: the lowest number"
  price_usd_per_query: "what one query costs under your plan, written to the ledger"
  requests_per_minute: "the organisation's queries per minute to this backend; beyond, the next engine is asked, or the agent gets a 429"
  data_handling: "what your contract grants (retention, reuse, region) with its reference in terms_ref"
  timeout_s: "request timeout in seconds"
---

## Before you start

- A Staan account and its API key. Tranibor never asks Staan for page contents: reading a result goes
  through `web_fetch`.
- The host `api.staan.ai` must be reachable from the Tranibor API, and in the organisation's egress allowlist.

## At the vendor

Create a key in the Staan console.

## Permissions

The key only searches. It stays in the API: no runner ever sees it.

## In Tranibor

1. Connectors, **Web search**, type **Staan**. `api_key` in the password field (sealed, shown once), and the
   market your people mostly search in.
2. Read what Staan publishes about a query (its privacy policy, read on 2026-12-27) and decide. It is hosted
   in France and says queries are not used to train language models. Three points are **not settled** for the
   API, so Tranibor declares them unknown: how long a query is kept, a reuse "to understand usage and improve
   the service", and "a US-based service provider" that receives the query for some of the results.
   Under a ceiling that caps retention, forbids reuse or lists regions, the tool stays off until you fill the
   **Data handling** fields from your own contract, with its reference.
3. The organisation's ceiling opens the tool: Administration, **Policy ceiling**, for example
   `web_search: {mode: allow, backends: [staan]}`. Its `allow_query_reuse: true` accepts the second point
   for the organisation, and each place that searches must accept it too:
   - a project, in its own policy: `web_search: {allow_query_reuse: true}`;
   - a member's space, where a discussion with an assistant runs: Administration, **Spaces**, "Web search
     may go through an engine that may reuse what people search for". It is off by default, an
     administrator's decision, audited, and has no effect without the ceiling's `allow_query_reuse`.

   Without your own contract, leave `query_reuse` unknown in **Data handling**: stating "no reuse" there to
   get the tool offered would say something Staan's pages do not.

## Test it

Start a run or a discussion that may search: the tool list shows `web_search`. Each query writes a ledger row
`search:staan` and an event with the query's fingerprint, never its text. For an assistant, its readiness
(Assistants, the installation) names a declared engine its discussions never ask, and why.

## When it fails

- The tool is not offered: the ceiling is closed, the backend is not in its `backends`, or the declared
  data handling does not meet its bounds (an unknown value fails every bound that reads it).
- A discussion searches through another engine, never Staan: the ceiling accepts query reuse and the
  members' spaces do not (step 3). The ledger shows the other engine's row, and the assistant's readiness
  says so.
- "cannot narrow by date": Staan has no date filter, and the answer says so to the agent.
- `rate_limited`: `requests_per_minute`, or Staan's own quota, is reached; the answer says when to retry.
- `network_policy`: the organisation's network ceiling refuses `api.staan.ai`.
- Another engine is declared and allowed: it is asked instead, and the event names both.
