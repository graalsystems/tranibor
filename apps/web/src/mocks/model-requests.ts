// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's requests for a model and the Library of every model (`include=all`), ADR 0384 (S106-43, S106-44).
 * One store, held for the length of the page: what a member asks, an administrator finds under Requests, and
 * what the administrator decides changes the catalogue the Library reads.
 */
import { ApiError } from "@/lib/api";
import type { ModelCatalogue, ModelRequest, ModelRequestCreate, UsableModel } from "@/lib/types";
import { demoDataPolicyMode } from "./data-policy";
import { pageOf } from "./paging";

const ME = "augustin@acme.dev";

export const modelRequests: ModelRequest[] = [
  {
    id: "mr-1",
    entry_id: "mc-agg-1",
    model_name: "openrouter/meta/llama-free",
    display_name: "Llama (free tier)",
    project: "billing-api",
    requested_by: "marc@acme.dev",
    reason: "The nightly triage reads long tickets.",
    status: "pending",
    data_warning: "Llama (free tier) is not allowed for secret data, and this project reaches some.",
    created_at: "2026-12-24T09:00:00Z",
  },
  {
    id: "mr-2",
    entry_id: "mc-agg-3",
    model_name: "openrouter/openai/sunset-model",
    display_name: "Sunset model",
    project: "checkout-web",
    requested_by: "lea@acme.dev",
    reason: "To compare with the standard model on the checkout tests.",
    status: "pending",
    data_warning: null,
    created_at: "2026-12-23T09:00:00Z",
  },
  {
    id: "mr-3",
    entry_id: "mc-agg-3",
    model_name: "openrouter/openai/sunset-model",
    display_name: "Sunset model",
    project: "checkout-web",
    requested_by: ME,
    reason: "To compare its answers with the everyday model.",
    status: "refused",
    data_warning: null,
    created_at: "2026-12-20T09:00:00Z",
    decided_by: "ada@acme.dev",
    decided_at: "2026-12-21T10:00:00Z",
    decision_reason: "The gateway withdraws it in March: use the everyday model.",
  },
];

const waiting = (model: string, project: string | null) =>
  modelRequests.find((r) => r.status === "pending" && r.model_name === model && r.project === project);

type Entry = ModelCatalogue["entries"][number];

/** Whether an entry can run at all: a price, or stated free. A grant changes nothing of that (ADR 0384, D7). */
export const priced = (entry: Entry) => entry.gateway?.input_cost_per_1k != null || !!entry.gateway?.free;

/** The demo's data refusal: billing-api reaches secret data. The policy says nothing while it is `off` (ADR 0351). */
export function dataRefusal(name: string, classes: readonly string[] | undefined, project: string | null): string | null {
  return demoDataPolicyMode() === "off" ? null : dataSentence(name, classes, project);
}

/** The sentence whatever the mode: a request keeps it as its warning, as the API does (ADR 0384, D4). */
function dataSentence(name: string, classes: readonly string[] | undefined, project: string | null): string | null {
  if (project !== "billing-api" || classes?.includes("secret")) return null;
  return `${name} is not allowed for secret data, and this project reaches some.`;
}

/** An entry as a usable model: what the gateway and the data policy say of it. */
export function entryAsModel(e: Entry): UsableModel {
  return {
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
    input_modalities: e.gateway?.input_modalities,
    output_modalities: e.gateway?.output_modalities,
    max_input_tokens: e.gateway?.max_input_tokens,
    max_output_tokens: e.gateway?.max_output_tokens,
    data_handling: e.data_handling ?? undefined,
    allowed_classes: e.allowed_classes,
    tags: e.tags,
    usages: [...(e.usages ?? [])],
    tiers: [],
  };
}

/** Where an entry stands for a project: usable, unavailable, refused by the data, or to be asked for. */
function stateOfEntry(entry: Entry, project: string | null): Partial<UsableModel> {
  if (entry.enabled) return { availability: "usable" };
  if (!priced(entry))
    return { availability: "unavailable", availability_reason: `${entry.display_name} has no price yet.`, requestable: false };
  const refusal = dataRefusal(entry.display_name, entry.allowed_classes, project);
  // `report` only warns: the model can still be asked for.
  if (refusal && demoDataPolicyMode() === "enforce")
    return { availability: "refused_by_data", availability_reason: refusal, requestable: false };
  if (project && entry.granted_projects?.includes(project)) return { availability: "usable", granted: true };
  return { availability: "on_request", requestable: true, pending_request_id: waiting(entry.model_name, project)?.id ?? null };
}

/** `include=all`: the usable models as they are, then every other entry of the catalogue, each with its state. */
export function libraryModels(usable: UsableModel[], catalogue: ModelCatalogue, project: string | null): UsableModel[] {
  const listed: UsableModel[] = usable.map((m) =>
    m.allowed === false
      ? { ...m, availability: "refused_by_data", availability_reason: m.refusal ?? null, requestable: false }
      : { ...m, availability: "usable" },
  );
  const named = new Set(usable.map((m) => m.model_name));
  const others = catalogue.entries
    .filter((e) => !e.enabled && !named.has(e.model_name) && (e.usages ?? []).length > 0)
    .map((e): UsableModel => ({ ...entryAsModel(e), ...stateOfEntry(e, project) }));
  return [...listed, ...others];
}

/** The routes of the requests (list, create, withdraw, approve, refuse); `undefined` for any other. */
export function modelRequestsApi(method: string, path: string, body: unknown, catalogue: ModelCatalogue): unknown {
  const [route = "", query = ""] = path.split("?");
  const decision = /^\/orgs\/[^/]+\/models\/requests\/([^/]+)\/(approve|refuse|withdraw)$/.exec(route);
  if (method === "POST" && decision) {
    return decide(decodeURIComponent(decision[1]!), decision[2]!, body, catalogue);
  }
  if (!/^\/orgs\/[^/]+\/models\/requests$/.test(route)) return undefined;
  if (method === "GET") return listed(query);
  if (method !== "POST") return undefined;
  return ask(body as ModelRequestCreate, catalogue);
}

/** The newest first, narrowed by `status`, `project` and `mine`, a page at a time. */
function listed(query: string) {
  const asked = new URLSearchParams(query);
  const status = asked.get("status");
  const project = asked.get("project");
  const mine = asked.get("mine") === "true";
  const rows = modelRequests
    .filter((r) => (!status || r.status === status) && (!project || r.project === project) && (!mine || r.requested_by === ME))
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  return pageOf(rows, asked);
}

function ask(asked: ModelRequestCreate, catalogue: ModelCatalogue): ModelRequest {
  const entry = catalogue.entries.find((e) => e.id === asked.entry_id);
  if (!entry) throw new ApiError(404, { detail: "no such model" });
  const already = waiting(entry.model_name, asked.project);
  if (already) return structuredClone(already);
  const state = stateOfEntry(entry, asked.project);
  if (!state.requestable) throw new ApiError(409, { detail: state.availability_reason ?? undefined });
  if (modelRequests.filter((r) => r.status === "pending" && r.requested_by === ME).length >= 20)
    throw new ApiError(429, { detail: "too many requests waiting" });
  const made: ModelRequest = {
    id: `mr-${modelRequests.length + 1}`,
    entry_id: entry.id,
    model_name: entry.model_name,
    display_name: entry.display_name,
    project: asked.project,
    requested_by: ME,
    reason: asked.reason,
    status: "pending",
    data_warning: dataSentence(entry.display_name, entry.allowed_classes, asked.project),
    created_at: new Date().toISOString(),
  };
  modelRequests.unshift(made);
  return structuredClone(made);
}

/** Withdraw, approve or refuse a waiting request; an approval writes the grant or enables the entry. */
function decide(id: string, verb: string, body: unknown, catalogue: ModelCatalogue): ModelRequest {
  const found = modelRequests.find((r) => r.id === id);
  if (!found) throw new ApiError(404, { detail: "request not found" });
  if (found.status !== "pending") throw new ApiError(409, { detail: "the request is no longer waiting" });
  const sent = (body ?? {}) as { scope?: "project" | "organisation"; reason?: string };
  if (verb === "withdraw") {
    found.status = "withdrawn";
    return structuredClone(found);
  }
  Object.assign(found, { decided_by: ME, decided_at: new Date().toISOString() });
  if (verb === "refuse") {
    Object.assign(found, { status: "refused", decision_reason: sent.reason });
  } else {
    Object.assign(found, { status: "approved", decision_scope: sent.scope });
    const entry = catalogue.entries.find((e) => e.id === found.entry_id);
    if (entry && sent.scope === "organisation") entry.enabled = true;
    else if (entry) entry.granted_projects = [...new Set([...(entry.granted_projects ?? []), found.project])].sort();
  }
  return structuredClone(found);
}
