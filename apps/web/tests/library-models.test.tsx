import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ModelsPage from "@/app/library/models/page";
import { GROUPS, NAV } from "@/components/shell/navigation";
import { api } from "@/lib/api";
import {
  filtersOf,
  matchesFilters,
  modalitiesOf,
  modelHref,
  modelsListHref,
  NO_FILTERS,
  priceOf,
} from "@/lib/library-models";
import { usableModelsOf } from "@/mocks/data";

/** Library › Models, the list (S106-16, ADR 0265): what a member may give an agent, and for which data. */
const replace = vi.hoisted(() => vi.fn());
const search = vi.hoisted(() => ({ current: "" }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/library/models",
  useRouter: () => ({ push: vi.fn(), replace }),
  useSearchParams: () => new URLSearchParams(search.current),
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: { email: "ada@acme.dev" } }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, usableModels: vi.fn(), dataPolicy: vi.fn(), allProjects: vi.fn(), myModelRequests: vi.fn() } };
});
const policy = (mode: "off" | "report" | "enforce") =>
  vi.mocked(api.dataPolicy).mockResolvedValue({ mode, default_class: "internal", rules: { public: [{}], internal: [{}], secret: [] } });

/** The demo's own models: five cases, one per kind of fact the API may or may not state. */
const demo = () => usableModelsOf("/orgs/acme/models/usable").items.map((m) => ({ ...m, usages: ["agent"] }));

beforeEach(() => {
  vi.clearAllMocks();
  search.current = "";
  vi.mocked(api.usableModels).mockResolvedValue(demo());
  vi.mocked(api.allProjects).mockResolvedValue([]);
  vi.mocked(api.myModelRequests).mockResolvedValue([]);
  policy("enforce");
});
afterEach(cleanup);

function page() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <ModelsPage />
    </QueryClientProvider>,
  );
}

async function table() {
  return await screen.findByTestId("library-models");
}

const row = (table: HTMLElement, name: string) => within(table).getByTestId(`model-${name}`);

describe("a policy that is off restricts nothing (S106-26)", () => {
  it("has no data-class column and no filter on it, and shows what each model is used for", async () => {
    policy("off");
    page();
    const t = await table();
    await waitFor(() => expect(within(t).queryByRole("columnheader", { name: /^May be used for/ })).toBeNull());
    expect(screen.queryByRole("combobox", { name: "May be used for" })).toBeNull();
    expect(within(t).getByRole("columnheader", { name: /^Used for/ })).toBeInTheDocument();
    expect(within(row(t, "platform/strong")).getByText("Agents")).toBeInTheDocument();
    expect(within(t).queryByText("Public data")).toBeNull();
  });

  it("answers `usage=any` in the demo with each model's usages", () => {
    const every = usableModelsOf("/orgs/acme/models/usable?usage=any").items;
    expect(every.length).toBeGreaterThan(0);
    expect(every.every((m) => (m.usages ?? []).length > 0)).toBe(true);
  });

  it("ignores a class left in the address", async () => {
    policy("off");
    search.current = "class=secret";
    page();
    const t = await table();
    expect(within(t).getAllByTestId(/^model-(platform|aggregator)\//).length).toBe(demo().length);
  });

  it("reads the policy as off when it cannot be read", async () => {
    vi.mocked(api.dataPolicy).mockRejectedValue(new Error("unreadable"));
    page();
    const t = await table();
    expect(within(t).queryByRole("columnheader", { name: /^May be used for/ })).toBeNull();
  });

  it("keeps the column and the filter in report and in enforce", async () => {
    for (const mode of ["report", "enforce"] as const) {
      policy(mode);
      page();
      const t = await table();
      expect(await within(t).findByRole("columnheader", { name: /^May be used for/ })).toBeInTheDocument();
      expect(screen.getByRole("combobox", { name: "May be used for" })).toBeInTheDocument();
      cleanup();
    }
  });
});

describe("the list of the models", () => {
  it("is one row per usable model, asked for every usage", async () => {
    page();
    const t = await table();
    expect(api.usableModels).toHaveBeenCalledWith("acme", { usage: "any", include: "all" });
    for (const name of ["platform/strong", "platform/standard", "platform/cheap", "aggregator/free-llama", "aggregator/image-maker"])
      expect(row(t, name)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Models" })).toBeInTheDocument();
    for (const col of ["Model", "Vendor", "Served by", "Price (per million tokens)", "Reads / writes", "Context", "Used for", "May be used for"])
      expect(within(t).getByRole("columnheader", { name: new RegExp(`^${col.replace(/[()/]/g, "\\$&")}`) })).toBeInTheDocument();
    // Members only read: no tick, no Create.
    expect(within(t).queryAllByRole("checkbox")).toHaveLength(0);
    expect(screen.queryByRole("link", { name: /^(Add|Create|New)/ })).toBeNull();
  });

  it("says a vendor model under contract: vendor, gateway, price per million, modalities, context, three classes", async () => {
    page();
    const strong = row(await table(), "platform/strong");
    expect(within(strong).getByText("Anthropic")).toBeInTheDocument();
    expect(within(strong).getByText("organisation's gateway")).toBeInTheDocument();
    // 0.015 and 0.075 per 1k are 15 and 75 per million.
    expect(within(strong).getByText(/^In .*15\.00$/)).toBeInTheDocument();
    expect(within(strong).getByText(/^Out .*75\.00$/)).toBeInTheDocument();
    expect(within(strong).getByText("Images")).toBeInTheDocument();
    expect(within(strong).getByText("200k tokens")).toBeInTheDocument();
    for (const said of ["Public data", "Internal data", "Secret data"]) expect(within(strong).getByText(said)).toBeInTheDocument();
  });

  it("names the model behind an alias, the maker's mark before it and the alias after (S106-30)", async () => {
    page();
    const strong = row(await table(), "platform/strong");
    const label = within(strong).getByTestId("model-label");
    expect(within(label).getByText("Claude Opus 5.5")).toBeInTheDocument();
    expect(within(label).getByText("(alias platform/strong)")).toBeInTheDocument();
    expect(within(label).getByRole("img", { name: "Anthropic" })).toBeInTheDocument();
  });

  it("finds a model by its real name", async () => {
    page();
    const t = await table();
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "opus 5.5" } });
    await waitFor(() => expect(screen.queryByTestId("model-platform/standard")).toBeNull());
    expect(row(t, "platform/strong")).toBeInTheDocument();
  });

  it("says an aggregator's paid model: served by the aggregator, public and internal data only", async () => {
    page();
    const standard = row(await table(), "platform/standard");
    expect(within(standard).getByText("Aggregator")).toBeInTheDocument();
    expect(within(standard).getByText(/^In .*3\.00$/)).toBeInTheDocument();
    expect(within(standard).getByText(/^Out .*15\.00$/)).toBeInTheDocument();
    expect(within(standard).getByText("Public data")).toBeInTheDocument();
    expect(within(standard).getByText("Internal data")).toBeInTheDocument();
    expect(within(standard).queryByText("Secret data")).toBeNull();
  });

  it("says a free model in words, and an unknown fact as unknown, never an empty cell", async () => {
    page();
    const free = row(await table(), "aggregator/free-llama");
    expect(within(free).getByText("Free")).toBeInTheDocument();
    expect(within(free).queryByText(/^In /)).toBeNull();
    expect(within(free).getByText("Public data")).toBeInTheDocument();
    // Neither modality nor context window was stated.
    expect(within(free).getAllByText("Not stated").length).toBeGreaterThanOrEqual(3);
  });

  it("says a model that draws images writes images", async () => {
    page();
    const maker = row(await table(), "aggregator/image-maker");
    expect(within(maker).getByText("Writes")).toBeInTheDocument();
    // It reads text and images, and writes images only.
    expect(within(maker).getAllByText("Images")).toHaveLength(2);
    expect(within(maker).getAllByText("Text")).toHaveLength(1);
    // 0.0003 and 0.03 per 1k.
    expect(within(maker).getByText(/^In .*0\.30$/)).toBeInTheDocument();
    expect(within(maker).getByText(/^Out .*30\.00$/)).toBeInTheDocument();
  });

  it("says a model with no fact at all: not stated, no vendor, not assessed yet", async () => {
    page();
    const bare = row(await table(), "platform/cheap");
    expect(within(bare).getByText("Not assessed yet")).toBeInTheDocument();
    expect(within(bare).getAllByText("Not stated").length).toBeGreaterThanOrEqual(3);
    expect(within(bare).queryByText(/data$/)).toBeNull();
  });

  it("says 'No price' when the gateway knows none and the model is not stated free", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([
      { model_name: "x/unpriced", display_name: "Unpriced", provider: "x", priced_by: "none", tiers: [] },
    ]);
    page();
    const unpriced = row(await table(), "x/unpriced");
    expect(within(unpriced).getByText("No price")).toBeInTheDocument();
    expect(within(unpriced).queryByText("Free")).toBeNull();
  });

  it("says a model cleared for no class, apart from one not assessed", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([
      { model_name: "x/none", display_name: "None", provider: "x", tiers: [], allowed_classes: [] },
    ]);
    page();
    expect(within(row(await table(), "x/none")).getByText("Not for any data class")).toBeInTheDocument();
  });

  it("opens the model's page, its name encoded", async () => {
    page();
    const t = await table();
    expect(within(row(t, "platform/strong")).getAllByRole("link")[0]).toHaveAttribute("href", "/library/models/platform/strong");
    expect(modelHref("a b/c")).toBe("/library/models/a%20b/c");
  });

  it("searches the name, the display name, the vendor and the description", async () => {
    page();
    const t = await table();
    const box = screen.getByRole("searchbox");
    fireEvent.change(box, { target: { value: "draws images" } });
    await waitFor(() => expect(screen.queryByTestId("model-platform/strong")).toBeNull());
    expect(row(t, "aggregator/image-maker")).toBeInTheDocument();
    fireEvent.change(box, { target: { value: "meta" } });
    await waitFor(() => expect(row(t, "aggregator/free-llama")).toBeInTheDocument());
    expect(screen.queryByTestId("model-aggregator/image-maker")).toBeNull();
    fireEvent.change(box, { target: { value: "everyday" } });
    await waitFor(() => expect(row(t, "platform/standard")).toBeInTheDocument());
  });
});

describe("the filters, kept in the address", () => {
  it.each([
    ["vendor", "Anthropic", "Vendor", "/library/models?vendor=Anthropic"],
    ["reads", "image", "Reads", "/library/models?reads=image"],
    ["price", "free", "Price", "/library/models?price=free"],
    ["class", "secret", "May be used for", "/library/models?class=secret"],
  ])("the %s filter writes the address", async (_name, value, label, href) => {
    page();
    await table();
    fireEvent.change(screen.getByRole("combobox", { name: label }), { target: { value } });
    expect(replace).toHaveBeenCalledWith(href, { scroll: false });
  });

  it("offers the vendors present and the modalities read", async () => {
    page();
    await table();
    const vendors = within(screen.getByRole("combobox", { name: "Vendor" })).getAllByRole("option").map((o) => o.textContent);
    expect(vendors).toEqual(["Every vendor", "Anthropic", "Google", "Meta"]);
    const reads = within(screen.getByRole("combobox", { name: "Reads" })).getAllByRole("option").map((o) => o.textContent);
    expect(reads).toEqual(["Reads anything", "Text", "Images"]);
  });

  it.each([
    ["vendor=Anthropic", ["platform/strong", "platform/standard", "platform/cheap"]],
    ["reads=image", ["platform/strong", "platform/standard", "aggregator/image-maker"]],
    ["price=free", ["aggregator/free-llama"]],
    ["price=paid", ["platform/strong", "platform/standard", "platform/cheap", "aggregator/image-maker"]],
    ["class=secret", ["platform/strong"]],
    ["class=internal", ["platform/strong", "platform/standard"]],
    ["class=public", ["platform/strong", "platform/standard", "aggregator/free-llama", "aggregator/image-maker"]],
  ])("%s narrows the list", async (query, expected) => {
    search.current = query;
    page();
    const t = await table();
    const shown = within(t)
      .getAllByTestId(/^model-(?!label$)/)
      .map((r) => r.getAttribute("data-testid")!.slice("model-".length))
      .sort();
    expect(shown).toEqual([...expected].sort());
  });

  it("says no model matches when the filters leave none, and not that nothing is enabled", async () => {
    search.current = "class=secret&price=free";
    page();
    expect(await screen.findByText("No model matches these filters.")).toBeInTheDocument();
    expect(screen.queryByText("No model to use yet")).toBeNull();
  });

  it("reads and writes the address as a pure function", () => {
    expect(filtersOf(new URLSearchParams("vendor=Meta&reads=audio&price=paid&class=public"))).toEqual({
      vendor: "Meta",
      reads: "audio",
      price: "paid",
      dataClass: "public",
      state: "usable",
      project: "",
    });
    expect(filtersOf(new URLSearchParams("price=cheap&class=top"))).toEqual(NO_FILTERS);
    expect(modelsListHref({})).toBe("/library/models");
    expect(modelsListHref({ price: "free", dataClass: "secret" })).toBe("/library/models?price=free&class=secret");
  });

  it("never lets a fact the API did not send satisfy a filter on it", () => {
    const bare = { model_name: "a", display_name: "A", tiers: [] };
    expect(matchesFilters(bare, { ...NO_FILTERS, dataClass: "public" })).toBe(false);
    expect(matchesFilters(bare, { ...NO_FILTERS, reads: "text" })).toBe(false);
    expect(matchesFilters(bare, { ...NO_FILTERS, price: "free" })).toBe(false);
    expect(matchesFilters(bare, NO_FILTERS)).toBe(true);
  });
});

describe("the states of the page", () => {
  it("says there is no model to use when the organisation has none", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([]);
    page();
    expect(await screen.findByText("No model to use yet")).toBeInTheDocument();
  });

  it("says it is reading, then shows an error in words", async () => {
    vi.mocked(api.usableModels).mockRejectedValue(new Error("The gateway is not answering"));
    page();
    expect(screen.getByText("Reading the models…")).toBeInTheDocument();
    expect(await screen.findByText("The gateway is not answering")).toBeInTheDocument();
    expect(screen.queryByTestId("library-models")).toBeNull();
  });

  it("renders when none of the new fields is sent", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([{ model_name: "old/model", display_name: "Old", provider: "openai", tiers: [] }]);
    page();
    const old = row(await table(), "old/model");
    expect(within(old).getByText("Not assessed yet")).toBeInTheDocument();
    expect(within(old).getByText("OpenAI")).toBeInTheDocument();
    expect(within(old).getByText("No price")).toBeInTheDocument();
  });
});

describe("the figures", () => {
  it("prices per million from the per-1k price, free and none apart", () => {
    const base = { model_name: "m", display_name: "M", tiers: [] };
    expect(priceOf({ ...base, input_cost_per_1k: 0.003, output_cost_per_1k: 0.015, priced_by: "gateway" })).toEqual({
      kind: "priced",
      input: 3,
      output: 15,
    });
    expect(priceOf({ ...base, input_cost_per_1k: 0.0003, output_cost_per_1k: null, priced_by: "override" })).toEqual({
      kind: "priced",
      input: 0.3,
      output: null,
    });
    expect(priceOf({ ...base, free: true, input_cost_per_1k: 0.5 })).toEqual({ kind: "free" });
    expect(priceOf({ ...base, priced_by: "none" })).toEqual({ kind: "none" });
    expect(priceOf(base)).toEqual({ kind: "none" });
  });

  it("names modalities once, in the console's order", () => {
    expect(modalitiesOf(["pdf", "image", "text", "images", "file"])).toEqual(["text", "image", "file"]);
    expect(modalitiesOf([])).toBeNull();
    expect(modalitiesOf(undefined)).toBeNull();
  });
});

describe("the navigation", () => {
  it("has the Models entry in the Library group", () => {
    expect(GROUPS.find((g) => g.key === "shell.nav.groupLibrary")?.entrees).toContain("/library/models");
    expect(NAV.find((n) => n.href === "/library/models")).toMatchObject({ key: "shell.nav.models" });
  });
});
