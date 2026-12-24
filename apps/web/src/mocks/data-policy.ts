// SPDX-License-Identifier: Apache-2.0
/**
 * The organisation's data policy and its report, in the demo (S106-19, ADR 0351). The policy lives for the time of
 * the page and a PUT replaces it as the API does: the three classes are required, an alternative is judged key by
 * key and a refusal is a 422 whose `errors[].loc` names `<class>[<index>].<key>`. Who is looking: an administrator
 * unless `sessionStorage["tranibor.mock.role"]` is `contributor`, who reads and cannot write.
 */
import { ApiError } from "@/lib/api";
import { CLASSES, DEFAULT_RULES } from "@/lib/data-policy";
import { storedName } from "@/lib/stored-names";
import type { DataPolicy, DataPolicyReport } from "@/lib/types";

let policy: DataPolicy = { mode: "off", default_class: "internal", rules: structuredClone(DEFAULT_RULES) as DataPolicy["rules"] };

/** Every verdict the contract allows, with the sentence the API would give, and rows of the three kinds. */
const rows: DataPolicyReport["rows"] = [
  { subject: "billing-api", subject_kind: "project", project: "billing-api", data_class: "secret", raised_by: "connector entra-acme", model: "platform/strong", verdict: "would_refuse", message: "The connector entra-acme raises this project to secret, and platform/strong is not held by a contract to keep nothing after the call." },
  { subject: "onboarding-coordinator", subject_kind: "agent", project: "billing-api", data_class: "internal", raised_by: null, model: "platform/fast", verdict: "allowed", message: "Admitted: platform/fast keeps nothing after the call." },
  { subject: "checkout-web", subject_kind: "project", project: "checkout-web", data_class: "secret", raised_by: "knowledge base runbooks", model: "openrouter/free-model", verdict: "refused", message: "The knowledge base runbooks is secret, and openrouter/free-model has no stated retention." },
  { subject: "embed", subject_kind: "usage", project: null, data_class: "internal", raised_by: "the project's floor", model: "platform/embedder", verdict: "allowed", message: "Admitted: platform/embedder runs on the organisation's own infrastructure." },
];

/** The demo policy's mode now: `off` for a fresh demo organisation, until an administrator changes it. */
export function demoDataPolicyMode(): DataPolicy["mode"] {
  return policy.mode;
}

function administrator(): boolean {
  try {
    return !(typeof window !== "undefined" && window.sessionStorage.getItem(storedName("mock.role")) === "contributor");
  } catch {
    return true;
  }
}

const unprocessable = (errors: Array<{ loc: string[]; msg: string }>) =>
  new ApiError(422, { title: "Unprocessable", detail: errors.map((e) => e.msg).join(" "), errors } as never);

/** The policy's routes of the mock API, or `undefined` for a route that is not one. */
export function dataPolicyApi(method: string, route: string, body: unknown): unknown {
  if (/^\/orgs\/[^/]+\/data-policy\/report$/.test(route) && method === "GET") {
    const mode = policy.mode;
    return structuredClone({
      mode,
      truncated: false,
      // `off` computes nothing; in `report` a refusal is only a would-be one.
      rows: mode === "off" ? [] : rows.map((r) => (r.verdict === "refused" && mode === "report" ? { ...r, verdict: "would_refuse" as const } : r)),
    });
  }
  if (!/^\/orgs\/[^/]+\/data-policy$/.test(route)) return undefined;
  if (method === "GET") return structuredClone(policy);
  if (method !== "PUT") return undefined;
  if (!administrator()) throw new ApiError(403, { title: "Forbidden", detail: "only an organisation administrator can change the data policy" });
  const next = body as DataPolicy;
  const errors: Array<{ loc: string[]; msg: string }> = [];
  for (const c of CLASSES) {
    const list = next.rules?.[c];
    if (!Array.isArray(list)) {
      errors.push({ loc: ["body", c], msg: `the rules of ${c} are required` });
      continue;
    }
    list.forEach((alternative, index) => {
      if (alternative.model && /[<>=]/.test(alternative.model)) {
        errors.push({ loc: ["body", `${c}[${index}].model`], msg: "Rules are written on facts, not on versions." });
      }
    });
  }
  if (errors.length > 0) throw unprocessable(errors);
  policy = structuredClone(next);
  return structuredClone(policy);
}
