// SPDX-License-Identifier: Apache-2.0
/**
 * What the Library › Models pages (S106-16 the list, S106-17 one model) say of a usable model, as pure
 * functions a test pins: the model as a person names it, its price per million tokens, its modalities, the
 * data classes it may be used for, and the filters the list keeps in the address. A fact the API did not
 * send is `undefined` or `null` and is said in words by the page, never shown as an empty cell.
 */
import { modelLabelParts } from "@/components/model-label";
import { providerMark } from "@/components/provider-logo";
import { entryModel, type ResolvedModel } from "@/lib/model-resolution";
import type { DataClass, ModelAvailability, UsableModel } from "@/lib/types";

/** The classes of data a model may be used for, from the least to the most sensitive (ADR 0351). */
export const DATA_CLASSES: readonly DataClass[] = ["public", "internal", "secret"];

/** The modalities the console names in words; any other the gateway states is shown as it is. */
export const MODALITIES = ["text", "image", "audio", "video", "file"] as const;
export type Modality = (typeof MODALITIES)[number];

/**
 * The page of one model (S106-17). A name holds `/` and sometimes `:` (`openrouter/google/some-model:free`), and
 * a reverse proxy may rewrite an encoded slash (`%2F`) in a path: each segment is encoded on its own and the
 * slashes stay, which the catch-all route `/library/models/[...name]` reads back with `modelNameOf`.
 */
export function modelHref(modelName: string, project = ""): string {
  const path = `/library/models/${modelName.split("/").map(encodeURIComponent).join("/")}`;
  return project ? `${path}?project=${encodeURIComponent(project)}` : path;
}

/** The model's name from the segments of its address (still encoded, as the router hands them over). */
export function modelNameOf(segments: readonly string[]): string {
  return segments
    .map((segment) => {
      try {
        return decodeURIComponent(segment);
      } catch {
        return segment;
      }
    })
    .join("/");
}

/** Whether a terms reference is an address a person can follow. */
export const isWebAddress = (ref: string): boolean => /^https?:\/\//i.test(ref.trim());

/**
 * A usable model as `ModelLabel` takes it: the same resolution as a row of the administrator's catalogue, so
 * both name it the same way (S106-30). The maker the catalogue states wins over the one a model id suggests.
 */
export function usableModelRow(model: UsableModel): ResolvedModel {
  const row = entryModel(
    {
      model_name: model.model_name,
      display_name: model.display_name,
      gateway: {
        provider: model.vendor ?? model.provider,
        upstream_model: model.upstream_model ?? undefined,
        provider_model: model.provider_model ?? undefined,
        supports_reasoning: model.supports_reasoning ?? null,
      },
    },
    model.model_name,
  );
  return { ...row, vendor: model.vendor ?? row.vendor };
}

/** The model's real name, as `/admin/models` computes it. */
export const realModelName = (model: UsableModel): string => modelLabelParts(usableModelRow(model)).name;

/** Who makes the model ("Anthropic"); `null` when nobody said. */
export function vendorLabel(model: UsableModel): string | null {
  return providerMark(usableModelRow(model).vendor)?.label ?? null;
}

/** A modality as the API names it, on the console's five words (`pdf` and `document` are files). */
export function modalityKind(raw: string): string {
  const word = raw.trim().toLowerCase();
  if (word === "images") return "image";
  if (word === "pdf" || word === "document" || word === "files") return "file";
  return word;
}

/** The distinct modalities of a list, in the console's order, others after. `null`: the API did not say. */
export function modalitiesOf(list: readonly string[] | undefined): string[] | null {
  if (!list || list.length === 0) return null;
  const kinds = [...new Set(list.map(modalityKind))];
  const rank = (kind: string) => {
    const at = (MODALITIES as readonly string[]).indexOf(kind);
    return at < 0 ? MODALITIES.length : at;
  };
  return kinds.sort((a, b) => rank(a) - rank(b));
}

/** What a model costs per million tokens, in the currency of the gateway's price. */
export type PerMillion =
  | { kind: "free" }
  | { kind: "none" }
  | { kind: "priced"; input: number | null; output: number | null };

export const perMillion = (per1k: number | null | undefined) =>
  per1k == null ? null : Math.round(per1k * 1000 * 1e6) / 1e6;

/** Price per million tokens from the API's price per 1k: free when stated free, none when no price is known. */
export function priceOf(model: UsableModel): PerMillion {
  if (model.free) return { kind: "free" };
  const input = perMillion(model.input_cost_per_1k);
  const output = perMillion(model.output_cost_per_1k);
  if (model.priced_by === "none" || (input == null && output == null)) return { kind: "none" };
  return { kind: "priced", input, output };
}

/** A sortable number for the price column: free first, unknown last. */
export function priceRank(model: UsableModel): number | null {
  const price = priceOf(model);
  if (price.kind === "free") return 0;
  if (price.kind === "none") return null;
  return price.input ?? price.output;
}

/** Whether the model is paid, as the price filter reads it: free is stated, not guessed from a missing price. */
export const isFree = (model: UsableModel): boolean => model.free === true;

export type PriceFilter = "free" | "paid";

/** The states a model may have for a context (ADR 0384, S106-44), in the order the filter offers them. */
export const MODEL_STATES: readonly ModelAvailability[] = ["usable", "on_request", "refused_by_data", "unavailable"];
export type StateFilter = ModelAvailability | "all";

/** A model an API names no state for is one it serves as usable. */
export const stateOf = (model: UsableModel): ModelAvailability => model.availability ?? "usable";

/** The filters of the list, kept in the address: each is empty when it does not narrow. */
export interface ModelFilters {
  vendor: string;
  reads: string;
  price: PriceFilter | "";
  dataClass: DataClass | "";
  /** The state shown: `usable` unless the address says otherwise (ADR 0384 §1). */
  state: StateFilter;
  /** The project that sets the context the states are answered for; empty: none. */
  project: string;
}

export const NO_FILTERS: ModelFilters = { vendor: "", reads: "", price: "", dataClass: "", state: "usable", project: "" };

export function filtersOf(query: { get(name: string): string | null }): ModelFilters {
  const price = query.get("price");
  const dataClass = query.get("class");
  const state = query.get("state");
  return {
    vendor: query.get("vendor") ?? "",
    reads: query.get("reads") ?? "",
    price: price === "free" || price === "paid" ? price : "",
    dataClass: DATA_CLASSES.find((c) => c === dataClass) ?? "",
    state: state === "all" ? "all" : (MODEL_STATES.find((s) => s === state) ?? "usable"),
    project: query.get("project") ?? "",
  };
}

export function modelsListHref(filters: Partial<ModelFilters>): string {
  const params = new URLSearchParams();
  if (filters.vendor) params.set("vendor", filters.vendor);
  if (filters.reads) params.set("reads", filters.reads);
  if (filters.price) params.set("price", filters.price);
  if (filters.dataClass) params.set("class", filters.dataClass);
  if (filters.state && filters.state !== "usable") params.set("state", filters.state);
  if (filters.project) params.set("project", filters.project);
  const text = params.toString();
  return text ? `/library/models?${text}` : "/library/models";
}

/** Whether a model passes every filter that is set. A fact the API did not send satisfies no filter on it. */
export function matchesFilters(model: UsableModel, filters: ModelFilters): boolean {
  if (filters.state !== "all" && stateOf(model) !== filters.state) return false;
  if (filters.vendor && vendorLabel(model) !== filters.vendor) return false;
  if (filters.reads && !(modalitiesOf(model.input_modalities) ?? []).includes(filters.reads)) return false;
  if (filters.price === "free" && !isFree(model)) return false;
  if (filters.price === "paid" && isFree(model)) return false;
  if (filters.dataClass && !(model.allowed_classes ?? []).includes(filters.dataClass)) return false;
  return true;
}

/** The text a model is found by: its name, display name, vendor and description. */
export function searchTextOf(model: UsableModel): string {
  return [model.model_name, model.display_name, realModelName(model), vendorLabel(model) ?? "", model.vendor ?? "", model.description ?? ""].join(" ");
}
