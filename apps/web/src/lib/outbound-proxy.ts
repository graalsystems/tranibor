// SPDX-License-Identifier: Apache-2.0
import { tl, type MessageKey } from "@/lib/i18n";
import type { OutboundProxy } from "@/lib/types";

/** The contract's pattern for `endpoint` (ADR 0087): `host:port`, no scheme, no credentials. */
export const ENDPOINT_PATTERN = /^[A-Za-z0-9.-]{1,253}:[0-9]{1,5}$/;

export type ProxyKind = OutboundProxy["applies_to"][number];

/** The traffic an outbound proxy can carry; `search_engines` (and Firecrawl's own fetching) reach the proxy only where the deployment runs the relay (ADR 0091); the console says so, never a story id. */
export const PROXY_KINDS: { value: ProxyKind; label: string; note?: string }[] = [
  { value: "web_fetch", label: "Web reading (web_fetch)" },
  { value: "web_search", label: "Web search (web_search)" },
  { value: "knowledge_web", label: "Knowledge-base web crawl (knowledge_web)" },
  { value: "search_engines", label: "Search engines (search_engines)", note: "only where the deployment runs the relay" },
];

const PROXY_KIND_KEYS: Record<ProxyKind, MessageKey> = {
  web_fetch: "lib.outboundProxy.kind.web_fetch",
  web_search: "lib.outboundProxy.kind.web_search",
  knowledge_web: "lib.outboundProxy.kind.knowledge_web",
  search_engines: "lib.outboundProxy.kind.search_engines",
};

/** A kind's label (`PROXY_KINDS`), in the rendered locale. */
export function proxyKindLabel(kind: ProxyKind): string {
  return tl(PROXY_KIND_KEYS[kind]);
}

/** A kind's note (`PROXY_KINDS`), in the rendered locale; `undefined` for a kind without one. */
export function proxyKindNote(kind: ProxyKind): string | undefined {
  return kind === "search_engines" ? tl("lib.outboundProxy.relayOnly") : undefined;
}

/** What is wrong with an endpoint, or null: the pattern, and a port that is a port. */
export function endpointProblem(endpoint: string): string | null {
  if (!ENDPOINT_PATTERN.test(endpoint)) return tl("lib.outboundProxy.endpointPattern");
  const port = Number(endpoint.slice(endpoint.lastIndexOf(":") + 1));
  return port >= 1 && port <= 65535 ? null : tl("lib.outboundProxy.port");
}
