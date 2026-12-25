// SPDX-License-Identifier: Apache-2.0
/**
 * S106-44: the demo's Library of every model (`include=all`) and a member's requests (ADR 0384). Held for the
 * length of the page: asking adds a waiting request, withdrawing it takes it back.
 */
import { ApiError } from "@/lib/api";
import type { ModelCatalogue, ModelRequest, ModelRequestCreate, UsableModel } from "@/lib/types";

const ME = "augustin@acme.dev";

export const modelRequests: ModelRequest[] = [
  {
    id: "mr-1",
    entry_id: "mc-agg-3",
    model_name: "openrouter/openai/sunset-model",
    display_name: "Sunset model",
    project: "checkout-web",
    requested_by: ME,
    reason: "To compare its answers with the everyday model.",
    status: "refused",
    created_at: "2026-12-20T09:00:00Z",
    decided_by: ME,
    decided_at: "2026-12-21T10:00:00Z",
    decision_reason: "The gateway withdraws it in March: use the everyday model.",
  },
];

const waiting = (model: string, project: string | null) =>
  modelRequests.find((r) => r.status === "pending" && r.model_name === model && r.project === project);

/** Why an entry that is not usable here stands where it does, in the demo's three cases. */
function stateOfEntry(entry: ModelCatalogue["entries"][number], project: string | null): Partial<UsableModel> {
  if (project && entry.granted_projects?.includes(project)) return { availability: "usable", granted: true };
  if (entry.gateway?.input_cost_per_1k == null && !entry.gateway?.free)
    return { availability: "unavailable", availability_reason: `${entry.display_name} has no price yet.`, requestable: false };
  if (project === "billing-api" && !entry.allowed_classes?.includes("secret"))
    return {
      availability: "refused_by_data",
      availability_reason: `${entry.display_name} is not allowed for secret data, and this project reaches some.`,
      requestable: false,
    };
  return { availability: "on_request", requestable: true, pending_request_id: waiting(entry.model_name, project)?.id ?? null };
}

/** `include=all`: the usable models as they are, then every entry that is not enabled, each with its state. */
export function libraryModels(usable: UsableModel[], catalogue: ModelCatalogue, project: string | null): UsableModel[] {
  const listed: UsableModel[] = usable.map((m) =>
    m.allowed === false
      ? { ...m, availability: "refused_by_data", availability_reason: m.refusal ?? null, requestable: false }
      : { ...m, availability: "usable" },
  );
  const others = catalogue.entries
    .filter((e) => !e.enabled)
    .map(
      (e): UsableModel => ({
        model_name: e.model_name,
        display_name: e.display_name,
        provider: e.gateway?.provider ?? "",
        provider_name: e.provider_name ?? null,
        upstream_model: e.gateway?.upstream_model ?? null,
        vendor: e.gateway?.vendor ?? null,
        description: e.gateway?.description ?? null,
        free: e.gateway?.free ?? false,
        input_cost_per_1k: e.gateway?.input_cost_per_1k ?? null,
        output_cost_per_1k: e.gateway?.output_cost_per_1k ?? null,
        priced_by: e.gateway?.input_cost_per_1k != null ? "gateway" : "none",
        allowed_classes: e.allowed_classes,
        usages: ["agent"],
        tiers: [],
        ...stateOfEntry(e, project),
      }),
    );
  return [...listed, ...others];
}

/** The three routes of the requests a member uses; `undefined` for any other. */
export function modelRequestsApi(method: string, path: string, body: unknown, catalogue: ModelCatalogue): unknown {
  const [route = ""] = path.split("?");
  const withdrawal = /^\/orgs\/[^/]+\/models\/requests\/([^/]+)\/withdraw$/.exec(route);
  if (method === "POST" && withdrawal) {
    const found = modelRequests.find((r) => r.id === decodeURIComponent(withdrawal[1]!));
    if (!found) throw new ApiError(404, { detail: "no such request" });
    if (found.status !== "pending") throw new ApiError(409, { detail: "The request is no longer waiting." });
    found.status = "withdrawn";
    return structuredClone(found);
  }
  if (!/^\/orgs\/[^/]+\/models\/requests$/.test(route)) return undefined;
  if (method === "GET") {
    return { items: structuredClone(modelRequests), meta: { has_more: false, next_cursor: null } };
  }
  const asked = body as ModelRequestCreate;
  const entry = catalogue.entries.find((e) => e.id === asked.entry_id);
  if (!entry) throw new ApiError(404, { detail: "no such model" });
  const already = waiting(entry.model_name, asked.project);
  if (already) return structuredClone(already);
  const state = stateOfEntry(entry, asked.project);
  if (!state.requestable) throw new ApiError(409, { detail: state.availability_reason ?? undefined });
  if (modelRequests.filter((r) => r.status === "pending").length >= 20) throw new ApiError(429, { detail: "too many requests waiting" });
  const made: ModelRequest = {
    id: `mr-${modelRequests.length + 1}`,
    entry_id: entry.id,
    model_name: entry.model_name,
    display_name: entry.display_name,
    project: asked.project,
    requested_by: ME,
    reason: asked.reason,
    status: "pending",
    created_at: new Date().toISOString(),
  };
  modelRequests.unshift(made);
  return structuredClone(made);
}
