// SPDX-License-Identifier: Apache-2.0
/**
 * The demo's model providers (S91-23, ADR 0258): one platform provider and one of acme's, the second
 * with a key. The key is write-only: `PUT …/key` flips `key.set` and the value goes nowhere. A test
 * answers `ok` for a provider with a key, and says so otherwise. Who is looking: an administrator
 * unless `sessionStorage["tranibor.mock.role"]` is `contributor`, who gets 403 on the platform list.
 */
import { ApiError } from "@/lib/api";
import { storedName } from "@/lib/stored-names";
import type { ModelProvider, ModelProviderCreate, ModelProviderUpdate } from "@/lib/types";

const iso = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

const seed = (p: Partial<ModelProvider> & Pick<ModelProvider, "name" | "kind" | "level">): ModelProvider => ({
  enabled: true,
  status: "untested",
  key: { set: false },
  capabilities: [],
  model_count: 0,
  created_at: iso(60 * 24),
  updated_at: iso(60 * 24),
  ...p,
});

const platform: ModelProvider[] = [
  seed({ name: "platform-gateway", display_name: "Platform gateway", kind: "litellm", level: "platform", base_url: "https://llm.platform.test", status: "ok", key: { set: true, set_at: iso(600), set_by: "augustin@acme.dev" }, capabilities: ["list_models", "virtual_keys", "hard_budget", "spend_readback", "teams", "pricing"], model_count: 6, egress_host: "llm.platform.test", last_tested_at: iso(45) }),
];
const own: ModelProvider[] = [
  seed({ name: "openrouter", display_name: "OpenRouter", kind: "openrouter", level: "organisation", status: "ok", key: { set: true, set_at: iso(120), set_by: "lea@acme.dev" }, capabilities: ["list_models", "virtual_keys", "hard_budget", "spend_readback", "pricing"], model_count: 3, egress_host: "openrouter.ai", last_tested_at: iso(30), served_through: "gateway", account: { free_tier: true, free_requests_per_day: 50, training_allowed_free: true, training_allowed_paid: false } }),
  seed({ name: "own-inference", display_name: "Own inference", kind: "direct", level: "organisation", base_url: "https://inference.acme.test", served_through: "direct", account: null }),
];

function role(): "org_admin" | "contributor" {
  try {
    return typeof window !== "undefined" && window.sessionStorage.getItem(storedName("mock.role")) === "contributor" ? "contributor" : "org_admin";
  } catch {
    return "org_admin";
  }
}

const hostOf = (p: { kind: string; base_url?: string | null }) => (p.kind === "openrouter" ? "openrouter.ai" : p.base_url ? new URL(p.base_url).hostname : null);
const page = (items: ModelProvider[]) => ({ items, meta: { total: items.length, limit: 100, offset: 0 } });
const statusOf = (p: ModelProvider): ModelProvider["status"] => (!p.enabled ? "disabled" : !p.key.set ? "no_key" : p.last_tested_at ? p.status : "untested");

/** The providers' routes of the mock API, or `undefined` for a route that is not one. */
export function providersApi(method: string, route: string, body: unknown): unknown {
  const match = /^\/(?:orgs\/[^/]+|platform)\/providers(?:\/([^/]+)(?:\/(key|test))?)?$/.exec(route);
  if (!match) return undefined;
  const isPlatform = route.startsWith("/platform/");
  const [, name, action] = match;
  if (isPlatform && role() !== "org_admin") throw new ApiError(403, { title: "Forbidden", detail: "only a platform administrator" });
  if (!isPlatform && method !== "GET" && role() !== "org_admin") throw new ApiError(403, { title: "Forbidden", detail: "only an administrator" });
  const mine = isPlatform ? platform : own;
  const payload = (body ?? {}) as Record<string, unknown>;
  if (!name) {
    if (method === "GET") return page([...(isPlatform ? [] : platform), ...mine].map((p) => ({ ...p, status: p.status === "error" ? "error" : statusOf(p) })));
    const create = payload as unknown as ModelProviderCreate;
    if ([...platform, ...own].some((p) => p.name === create.name)) throw new ApiError(409, { title: "Name taken", detail: `a provider named ${create.name} exists`, code: "provider_name_taken" });
    if (create.kind === "direct") throw new ApiError(409, { title: "Direct is refused", detail: "a direct provider is refused in staging and production", code: "direct_refused" });
    if (create.kind !== "openrouter" && !create.base_url) throw new ApiError(422, { title: "Unprocessable", detail: "`base_url` is required for this kind" });
    if (create.kind === "openrouter" && create.base_url) throw new ApiError(422, { title: "Unprocessable", detail: "`openrouter` has a fixed host: leave `base_url` empty" });
    const row = seed({ ...create, display_name: create.display_name ?? undefined, level: isPlatform ? "platform" : "organisation", status: "no_key", egress_host: hostOf(create), created_at: iso(0), updated_at: iso(0) });
    if (!isPlatform && row.egress_host && row.egress_host !== "openrouter.ai") {
      throw new ApiError(409, { title: "Network access required", detail: `acme has not opened ${row.egress_host}`, code: "egress_required" });
    }
    mine.push(row);
    return row;
  }
  const row = [...platform, ...own].find((p) => p.name === name);
  if (!row || (!isPlatform && platform.includes(row) && method !== "GET")) throw new ApiError(404, { title: "Not found", detail: `no provider ${name}` });
  if (action === "key") {
    if (method === "PUT") row.key = { set: true, set_at: iso(0), set_by: "lea@acme.dev" };
    else row.key = { set: false };
    row.last_tested_at = null;
    row.status = statusOf(row);
    return { ...row };
  }
  if (action === "test") {
    row.last_tested_at = iso(0);
    if (!row.key.set) {
      row.last_error = "no key is set";
      row.status = "no_key";
      return { ok: false, capabilities: [], error: "no key is set" };
    }
    row.status = "ok";
    row.last_error = null;
    row.capabilities = row.kind === "openrouter" ? ["list_models", "virtual_keys", "hard_budget", "spend_readback", "pricing"] : ["list_models"];
    return { ok: true, model_count: row.model_count || 4, capabilities: row.capabilities, latency_ms: 142 };
  }
  if (method === "GET") return { ...row, status: statusOf(row) === "untested" ? row.status : statusOf(row) };
  if (method === "PATCH") {
    Object.assign(row, Object.fromEntries(Object.entries(payload as ModelProviderUpdate).filter(([, v]) => v !== undefined && v !== null)));
    row.status = statusOf(row);
    return { ...row };
  }
  if (method === "DELETE") {
    if ((row.model_count ?? 0) > 0) throw new ApiError(409, { title: "Provider in use", detail: `${row.model_count} catalogue entries still use ${row.name}`, code: "provider_in_use" });
    mine.splice(mine.indexOf(row), 1);
    return null; // 204: handled, nothing to return
  }
  return undefined;
}
