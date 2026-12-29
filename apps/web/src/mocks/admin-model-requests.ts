// SPDX-License-Identifier: Apache-2.0
/** S106-43: the demo's requests for a model (ADR 0384), decided for the length of the page. */
import type { ModelCatalogue, ModelRequest } from "@tranibor/contracts/api";
import { ApiError } from "@/lib/api";
import { pageOf } from "./paging";

const request = (over: Partial<ModelRequest> & Pick<ModelRequest, "id" | "entry_id" | "model_name" | "display_name">): ModelRequest => ({
  project: "billing-api",
  requested_by: "marc@acme.dev",
  reason: "The nightly triage reads long tickets.",
  status: "pending",
  data_warning: null,
  created_at: "2026-12-24T09:00:00Z",
  ...over,
});

export const adminModelRequests: ModelRequest[] = [
  request({
    id: "mr-1",
    entry_id: "mc-agg-1",
    model_name: "openrouter/meta/llama-free",
    display_name: "Llama (free tier)",
    data_warning:
      "Llama (free tier) is not allowed for internal data: the model is cleared for public data only.",
  }),
  request({
    id: "mr-2",
    entry_id: "mc-agg-3",
    model_name: "openrouter/openai/sunset-model",
    display_name: "Sunset model",
    project: "checkout-web",
    requested_by: "lea@acme.dev",
    reason: "To compare with the standard model on the checkout tests.",
  }),
];

export function adminModelRequestsApi(
  method: string,
  path: string,
  body: unknown,
  catalogue: ModelCatalogue,
): unknown {
  const [route = "", query = ""] = path.split("?");
  if (method === "GET" && /^\/orgs\/[^/]+\/models\/requests$/.test(route)) {
    const status = new URLSearchParams(query).get("status");
    return pageOf(
      structuredClone(adminModelRequests.filter((r) => !status || r.status === status)),
      query,
    );
  }
  const decision = /^\/orgs\/[^/]+\/models\/requests\/([^/]+)\/(approve|refuse)$/.exec(route);
  if (method !== "POST" || !decision) return undefined;
  const found = adminModelRequests.find((r) => r.id === decision[1]);
  if (!found) throw new ApiError(404, { detail: "request not found" });
  if (found.status !== "pending")
    throw new ApiError(409, { detail: "the request is no longer waiting" });
  const sent = (body ?? {}) as { scope?: "project" | "organisation"; reason?: string };
  Object.assign(found, { decided_by: "ada@acme.dev", decided_at: new Date().toISOString() });
  if (decision[2] === "refuse") {
    Object.assign(found, { status: "refused", decision_reason: sent.reason });
  } else {
    Object.assign(found, { status: "approved", decision_scope: sent.scope });
    const entry = catalogue.entries.find((e) => e.id === found.entry_id);
    if (entry && sent.scope === "organisation") entry.enabled = true;
    else if (entry)
      entry.granted_projects = [...new Set([...(entry.granted_projects ?? []), found.project])].sort();
  }
  return structuredClone(found);
}
