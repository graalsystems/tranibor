---
id: connector.web_search.http
title: Add another search engine
applies_to: {connector: web_search/http}
audience: org_admin
version: 1
reviewed: 2026-12-27
vendor_docs:
  - {title: "SearXNG: search API (an example)", url: "https://docs.searxng.org/dev/search_api.html"}
egress: ["the host of the engine you declare"]
fields:
  engine: "a short name, such as my-engine; the ceiling lists it as http/my-engine"
  url: "the https address of its search, without a query string"
  internal: "yes when the engine runs in your own network: http is accepted, the outbound proxy is not used"
  method: "GET, or POST with a JSON body"
  query_param: "the parameter that carries the query (q by default)"
  count_param: "the parameter that carries how many results are wanted, if it has one"
  fixed_params: "sent with every query, such as format = json; never a key"
  auth_header: "the header that carries the key (Authorization by default)"
  auth_scheme: "the word before the key (Bearer by default); none: the key alone"
  api_key: "the engine's key, typed once (optional)"
  results_path: "where the list of results is in the answer, such as web.results"
  title_field: "the field of a result that holds its title"
  url_field: "the field of a result that holds its link"
  snippet_field: "the field of a result that holds its extract"
  date_field: "the field of a result that holds its publication date, if any"
  recency_param: "the parameter that narrows by date, if it has one, with its values in recency_day, recency_week, recency_month and recency_year"
  priority: "which engine is asked first when you declare several: the lowest number"
  requests_per_minute: "the organisation's queries per minute to this engine"
  data_handling: "what the engine keeps of a query, with the reference of its terms in terms_ref"
  timeout_s: "request timeout in seconds"
---

## Before you start

- An engine with an API that answers **JSON** over HTTP: a list of results, each with a title, a link and an
  extract. An engine whose answer needs code to be read (HTML, a signature per request) does not fit.
- Its terms. Whoever runs the engine reads every question your people and agents ask.

## At the vendor

Create a key, and take one example of its answer: the fields below are read from it.

## Permissions

The key stays in the API: no runner ever sees it. The API reaches the engine's host and port, and only that.

## In Tranibor

1. Connectors, **Web search**, type **Another search engine**. Name it, give its address and say where the
   results are. For example, a SearXNG of your own network: `url` `http://searxng.internal:8080/search`,
   `internal` yes, `fixed_params` `format = json`, `snippet_field` `content`.
2. Fill **Data handling** from the engine's terms: Tranibor knows nothing of it, and an unknown value fails
   every bound that reads it.
3. Name it in the organisation's ceiling: `web_search: {mode: allow, backends: [http/my-engine]}`. A ceiling
   that lists no backend opens the engines Tranibor ships, never one declared here.

## Test it

Start a run or a discussion that may search, and ask a question whose answer you know. Each query writes a
ledger row `search:http/<engine>`.

## When it fails

- The save is refused: the message names the field. An address with a query string is refused, because a key
  often hides there.
- "the answer holds no list at …": `results_path` is not where this engine puts its results.
- No result has a title or an extract: a `*_field` does not match the engine's answer.
- The tool is not offered: the ceiling does not name `http/<engine>`, or the data handling does not meet it.
