// SPDX-License-Identifier: Apache-2.0
/**
 * What the administrator's Models pages say of a catalogue entry's facts (S106-18, ADR 0350): who says each
 * fact (the provider declares, an administrator attests), the attestation form and the body it sends, the
 * tags, and the filters of the list kept in the address. Pure functions a test pins.
 */
import type { DataClass, ModelCatalogueEntry, ModelDataHandling } from "@/lib/types";

/** The facts of `data_handling`, in the order the pages say them. */
export const FACTS = ["retention_days", "training_use", "hosting", "assurance", "region", "terms_ref"] as const;
export type FactName = (typeof FACTS)[number];

/** Who stands behind a fact: the provider's declaration, an administrator's attestation, or nobody. */
export type FactSource = "provider" | "administrator" | null;

const known = (value: unknown) => value !== null && value !== undefined;

/**
 * Who says a fact of an entry. The effective value is the administrator's override when there is one, else
 * the provider's, field by field (ADR 0350 §6): a fact neither states has no source.
 */
export function factSource(entry: Pick<ModelCatalogueEntry, "data_handling_override" | "gateway">, fact: FactName): FactSource {
  if (known(entry.data_handling_override?.[fact])) return "administrator";
  if (known(entry.gateway?.data_handling?.[fact])) return "provider";
  return null;
}

/** The form of an attestation: every field is text, and an empty one is a fact the administrator does not attest. */
export interface AttestationForm {
  retention: string;
  training: "" | "yes" | "no";
  hosting: "" | NonNullable<ModelDataHandling["hosting"]>;
  assurance: "" | NonNullable<ModelDataHandling["assurance"]>;
  region: string;
  terms: string;
}

export const NO_ATTESTATION: AttestationForm = { retention: "", training: "", hosting: "", assurance: "", region: "", terms: "" };

/** The form an entry's stored attestation fills: only what the administrator attested, never the provider's. */
export function formOf(override: ModelDataHandling | null | undefined): AttestationForm {
  if (!override) return NO_ATTESTATION;
  return {
    retention: known(override.retention_days) ? String(override.retention_days) : "",
    training: override.training_use === true ? "yes" : override.training_use === false ? "no" : "",
    hosting: override.hosting ?? "",
    assurance: override.assurance ?? "",
    region: override.region ?? "",
    terms: override.terms_ref ?? "",
  };
}

/** `data_handling_override` as the API takes it: only the attested keys. */
export function overrideOf(form: AttestationForm): ModelDataHandling {
  const body: ModelDataHandling = {};
  const days = form.retention.trim();
  if (days !== "") body.retention_days = Number(days);
  if (form.training) body.training_use = form.training === "yes";
  if (form.hosting) body.hosting = form.hosting;
  if (form.assurance) body.assurance = form.assurance;
  if (form.region.trim()) body.region = form.region.trim();
  if (form.terms.trim()) body.terms_ref = form.terms.trim();
  return body;
}

/** Whether the retention field holds a whole number of days (empty is fine: not attested). */
export const retentionIsValid = (text: string) => text.trim() === "" || /^\d+$/.test(text.trim());

/** The form field a fact of the API's 422 belongs to. */
const FIELD_OF: Record<string, keyof AttestationForm | "tags"> = {
  retention_days: "retention",
  training_use: "training",
  hosting: "hosting",
  assurance: "assurance",
  region: "region",
  terms_ref: "terms",
  tags: "tags",
};

/**
 * Where a 422 points in the attestation form and the tags. The API answers `errors: [{loc: ["body",
 * "data_handling_override", "retention_days"], msg}]`: the last name of a `loc` that is a field of the form
 * gives the sentence under that field; the rest come back as general sentences.
 */
export function fieldErrors(errors: unknown[] | undefined): { fields: Partial<Record<keyof AttestationForm | "tags", string>>; general: string[] } {
  const fields: Partial<Record<keyof AttestationForm | "tags", string>> = {};
  const general: string[] = [];
  for (const entry of errors ?? []) {
    const { loc, msg } = (entry ?? {}) as { loc?: unknown; msg?: unknown };
    if (!Array.isArray(loc) || typeof msg !== "string") continue;
    const names = loc.map(String);
    const name = names.find((part) => part === "tags") ?? [...names].reverse().find((part) => part in FIELD_OF);
    const field = name ? FIELD_OF[name] : undefined;
    if (field) fields[field] = msg;
    else general.push(msg);
  }
  return { fields, general };
}

/** The tags of an entry with one added (nothing when it is empty or already there). */
export function withTag(tags: readonly string[], tag: string): string[] | null {
  const clean = tag.trim();
  if (!clean || tags.includes(clean)) return null;
  return [...tags, clean];
}

export type PriceFilter = "free" | "paid";

/** The filters of the administrator's list, kept in the address: each is empty when it does not narrow. */
export interface EntryFilters {
  /** a declared provider's name, or `-` for the entries the organisation's gateway serves */
  provider: string;
  price: PriceFilter | "";
  dataClass: DataClass | "";
  tag: string;
  /** who may use it (ADR 0384): every project, the ones it is granted to, none */
  grant: Reach | "";
}

const REACHES = ["everyone", "some", "nobody"] as const;
export type Reach = (typeof REACHES)[number];

/** Who may use an entry: `enabled` is the whole organisation, else the projects it is granted to. */
export function reachOf(entry: Pick<ModelCatalogueEntry, "enabled" | "granted_projects">): Reach {
  if (entry.enabled) return "everyone";
  return entry.granted_projects?.length ? "some" : "nobody";
}

/** The value of the provider filter that selects the entries no declared provider serves. */
export const GATEWAY_FILTER = "-";

export const NO_ENTRY_FILTERS: EntryFilters = { provider: "", price: "", dataClass: "", tag: "", grant: "" };

const CLASSES: readonly DataClass[] = ["public", "internal", "secret"];

export function entryFiltersOf(query: { get(name: string): string | null }): EntryFilters {
  const price = query.get("price");
  const dataClass = query.get("class");
  return {
    provider: query.get("provider") ?? "",
    price: price === "free" || price === "paid" ? price : "",
    dataClass: CLASSES.find((c) => c === dataClass) ?? "",
    tag: query.get("tag") ?? "",
    grant: REACHES.find((r) => r === query.get("grant")) ?? "",
  };
}

export function entriesHref(filters: Partial<EntryFilters>): string {
  const params = new URLSearchParams();
  if (filters.provider) params.set("provider", filters.provider);
  if (filters.price) params.set("price", filters.price);
  if (filters.dataClass) params.set("class", filters.dataClass);
  if (filters.tag) params.set("tag", filters.tag);
  if (filters.grant) params.set("grant", filters.grant);
  const text = params.toString();
  return text ? `/admin/models?${text}` : "/admin/models";
}

/** Whether the provider declares the model free (an unknown price is never free). */
export const entryIsFree = (entry: Pick<ModelCatalogueEntry, "gateway">) => entry.gateway?.free === true;

/** Whether an entry passes every filter that is set. A fact the API did not send satisfies no filter on it. */
export function entryMatches(entry: ModelCatalogueEntry, filters: EntryFilters): boolean {
  if (filters.provider === GATEWAY_FILTER && entry.provider_name) return false;
  if (filters.provider && filters.provider !== GATEWAY_FILTER && entry.provider_name !== filters.provider) return false;
  if (filters.price === "free" && !entryIsFree(entry)) return false;
  if (filters.price === "paid" && entryIsFree(entry)) return false;
  if (filters.dataClass && !(entry.allowed_classes ?? []).includes(filters.dataClass)) return false;
  if (filters.tag && !(entry.tags ?? []).includes(filters.tag)) return false;
  if (filters.grant && reachOf(entry) !== filters.grant) return false;
  return true;
}
