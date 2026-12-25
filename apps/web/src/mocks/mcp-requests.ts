// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's MCP server requests (ADR 0267): a member asks, an installer answers. One request waits so the
 * inbox and the "Requests" tab have something to show. Who is looking follows `egress.ts`: an administrator
 * unless `sessionStorage["tranibor.mock.role"]` is `contributor`.
 */
import { ApiError } from "@/lib/api";
import { storedName } from "@/lib/stored-names";
import type { McpRequest } from "@/lib/types";
import mcpCatalogueFile from "./mcp-catalogue.json";

const iso = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

export const mcpRequests: McpRequest[] = [
  { id: "mr-1", entry_id: null, url: "https://mcp.pending.test/sse", title: "mcp.pending.test", status: "requested", reason: "the vendor's connector for our tickets", requested_by: "lea@acme.dev", requested_at: iso(45) },
];

let counter = 1;
const PER_PERSON = 20;

function canDecide(): boolean {
  try {
    return !(typeof window !== "undefined" && window.sessionStorage.getItem(storedName("mock.role")) === "contributor");
  } catch {
    return true;
  }
}

/** `undefined` lets the rest of the mock answer. */
export function mcpRequestsApi(method: string, route: string, query: string, body: unknown): unknown {
  const rest = /^\/orgs\/[^/]+\/mcp-requests(\/.*)?$/.exec(route)?.[1];
  if (!route.startsWith("/orgs/") || !route.includes("/mcp-requests")) return undefined;
  const payload = (body ?? {}) as Record<string, unknown>;
  if (method === "GET" && rest === undefined) {
    const status = new URLSearchParams(query).get("status") ?? "requested";
    const items = mcpRequests.filter((r) => status === "all" || r.status === status);
    return { items: structuredClone(items), meta: { next_cursor: null, has_more: false }, can_decide: canDecide() };
  }
  if (method === "POST" && rest === undefined) {
    const entryId = typeof payload.entry_id === "string" ? payload.entry_id : null;
    const url = typeof payload.url === "string" ? payload.url : null;
    const plugin = typeof payload.plugin === "string" ? payload.plugin : null;
    const entry = (mcpCatalogueFile.entries as { id: string; title: string }[]).find((e) => e.id === entryId);
    if (entryId && !entry) throw new ApiError(404, { title: "MCP server not found" });
    const title = plugin ?? entry?.title ?? (url ? new URL(url).hostname : "");
    const same = mcpRequests.find((r) => r.status === "requested" && (plugin ? r.plugin === plugin : entryId ? r.entry_id === entryId : r.url === url));
    if (same) return structuredClone(same);
    if (mcpRequests.filter((r) => r.status === "requested" && r.requested_by === "lea@acme.dev").length >= PER_PERSON) {
      throw new ApiError(429, { title: "Too many requests", detail: `${PER_PERSON} requests are already waiting` });
    }
    const created: McpRequest = { id: `mr-${++counter}`, entry_id: entryId, url, plugin, title, status: "requested", reason: String(payload.reason ?? ""), requested_by: "lea@acme.dev", requested_at: iso(0) };
    mcpRequests.push(created);
    return structuredClone(created);
  }
  const decision = /^\/([^/]+)\/(approve|refuse)$/.exec(rest ?? "");
  if (method === "POST" && decision) {
    if (!canDecide()) throw new ApiError(403, { title: "Forbidden", detail: "installing a server is decided by the administrators" });
    const found = mcpRequests.find((r) => r.id === decision[1]);
    if (!found) throw new ApiError(404, { title: "Request not found" });
    if (found.status !== "requested") throw new ApiError(409, { title: "Conflict", detail: "this request was already answered" });
    found.status = decision[2] === "approve" ? "approved" : "refused";
    found.decided_by = "augustin@acme.dev";
    found.decided_at = iso(0);
    found.decision_note = typeof payload.note === "string" ? payload.note : null;
    return structuredClone(found);
  }
  return undefined;
}
