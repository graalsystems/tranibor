import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ModelEntryPage from "@/app/admin/models/[id]/page";
import ModelsPage from "@/app/admin/models/page";
import ModelProviderPage from "@/app/admin/models/providers/[name]/page";
import ModelProvidersPage from "@/app/admin/models/providers/page";
import { api, ApiError } from "@/lib/api";
import { entriesHref, entryFiltersOf, entryMatches, fieldErrors, overrideOf, NO_ATTESTATION } from "@/lib/model-facts";
import type { ModelCatalogue, ModelProvider } from "@/lib/types";
import { modelCatalogue } from "@/mocks/data";
import { pageOf } from "./page";

/** The administrator's Models pages show and edit what a model is (S106-18, ADR 0350, ADR 0351). */
const push = vi.hoisted(() => vi.fn());
const replace = vi.hoisted(() => vi.fn());
const search = vi.hoisted(() => ({ current: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => "/admin/models",
  useSearchParams: () => new URLSearchParams(search.current),
}));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme", name: "Acme", role: "org_admin" }] }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      modelCatalogue: vi.fn(),
      updateModelCatalogueEntry: vi.fn().mockResolvedValue({}),
      syncModelCatalogue: vi.fn(),
      orgProviders: vi.fn(),
      platformProviders: vi.fn(),
      orgConnectors: vi.fn(),
      usableModels: vi.fn(),
    },
  };
});

const catalogue = (): ModelCatalogue => structuredClone({ ...modelCatalogue, mode: "curated" as const });
const entryOf = (name: string) => modelCatalogue.entries.find((e) => e.model_name === name)!;

const provider = (over: Partial<ModelProvider>): ModelProvider => ({
  name: "openrouter",
  display_name: "OpenRouter",
  kind: "openrouter",
  level: "organisation",
  enabled: true,
  status: "ok",
  key: { set: true },
  capabilities: [],
  ...over,
});
const router = provider({ served_through: "gateway", account: { free_tier: true, free_requests_per_day: 50, training_allowed_free: true, training_allowed_paid: false } });
const direct = provider({ name: "own-inference", display_name: "Own inference", kind: "direct", served_through: "direct", account: null });

function show(page: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>{page}</Suspense>
    </QueryClientProvider>,
  );
}
async function showEntry(id: string) {
  const params = Promise.resolve({ id });
  await act(async () => {
    show(<ModelEntryPage params={params} />);
    await params;
  });
}
async function showProvider(name: string) {
  const params = Promise.resolve({ name });
  await act(async () => {
    show(<ModelProviderPage params={params} />);
    await params;
  });
}
const rowOf = (name: string) => screen.getByTestId(`model-${name}`).closest("tr")!;
const idOf = (name: string) => entryOf(name).id;

beforeEach(() => {
  vi.clearAllMocks();
  search.current = "";
  vi.mocked(api.modelCatalogue).mockImplementation(async () => catalogue());
  vi.mocked(api.orgProviders).mockResolvedValue(pageOf([router, direct]));
  vi.mocked(api.platformProviders).mockRejectedValue(new Error("403"));
  vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([]));
  vi.mocked(api.usableModels).mockResolvedValue([]);
  vi.mocked(api.updateModelCatalogueEntry).mockResolvedValue({} as never);
});
afterEach(cleanup);

describe("the list shows what a model is", () => {
  it("says what each model reads and writes, what it may be used for, its tags and whether it is free", async () => {
    show(<ModelsPage />);
    await screen.findByTestId("model-platform/strong");
    const strong = rowOf("platform/strong");
    expect(within(strong).getByTestId("reads-platform/strong")).toHaveTextContent("Not stated");
    expect(within(strong).getByTestId("classes-platform/strong")).toHaveTextContent(/Public data.*Internal data.*Secret data/);
    expect(within(strong).getByTestId("tags-platform/strong")).toHaveTextContent("approved");
    expect(within(strong).queryByTestId("free-platform/strong")).toBeNull();

    const free = rowOf("openrouter/meta/llama-free");
    expect(within(free).getByTestId("free-openrouter/meta/llama-free")).toHaveTextContent("Free");
    expect(within(free).getByTestId("reads-openrouter/meta/llama-free")).toHaveTextContent("ReadsText");
    expect(within(free).getByTestId("served-openrouter/meta/llama-free")).toHaveTextContent("openrouter");
    expect(within(free).getByTestId("classes-openrouter/meta/llama-free")).toHaveTextContent("Public data");
    expect(free).toHaveTextContent("Nobody");

    // No facts at all: said in words, never an empty cell.
    expect(within(rowOf("openrouter/acme/bare-model")).getByTestId("classes-openrouter/acme/bare-model")).toHaveTextContent("Not for any data class");
    // No class list on an older API: "not assessed yet".
    expect(within(rowOf("platform/cheap")).getByTestId("classes-platform/cheap")).toHaveTextContent("Not assessed yet");
  });

  it.each([
    ["provider=openrouter", ["openrouter/meta/llama-free", "openrouter/acme/bare-model", "openrouter/openai/sunset-model"], ["platform/strong"]],
    ["provider=-", ["platform/strong"], ["openrouter/meta/llama-free"]],
    ["price=free", ["openrouter/meta/llama-free"], ["platform/strong", "openrouter/openai/sunset-model"]],
    ["price=paid", ["platform/strong", "openrouter/openai/sunset-model"], ["openrouter/meta/llama-free"]],
    ["class=secret", ["platform/strong"], ["openrouter/meta/llama-free", "openrouter/openai/sunset-model"]],
    ["tag=legacy", ["openrouter/openai/sunset-model"], ["platform/strong", "openrouter/meta/llama-free"]],
  ])("narrows the list on ?%s", async (query, kept, dropped) => {
    search.current = query;
    show(<ModelsPage />);
    await screen.findByTestId(`model-${kept[0]}`);
    for (const name of kept) expect(screen.getByTestId(`model-${name}`)).toBeInTheDocument();
    for (const name of dropped) expect(screen.queryByTestId(`model-${name}`)).toBeNull();
  });

  it("keeps a chosen filter in the address", async () => {
    show(<ModelsPage />);
    await screen.findByTestId("model-platform/strong");
    fireEvent.change(screen.getByLabelText("Served by", { selector: "select" }), { target: { value: "openrouter" } });
    expect(replace).toHaveBeenLastCalledWith("/admin/models?provider=openrouter", { scroll: false });
    fireEvent.change(screen.getByLabelText("Tag"), { target: { value: "approved" } });
    expect(replace).toHaveBeenLastCalledWith("/admin/models?tag=approved", { scroll: false });
    fireEvent.change(screen.getByLabelText("Price"), { target: { value: "free" } });
    expect(replace).toHaveBeenLastCalledWith("/admin/models?price=free", { scroll: false });
    fireEvent.change(screen.getByLabelText("May be used for", { selector: "select" }), { target: { value: "internal" } });
    expect(replace).toHaveBeenLastCalledWith("/admin/models?class=internal", { scroll: false });
  });

  it("says so when the filters leave nothing, and reads the filters from the address", () => {
    expect(entryFiltersOf(new URLSearchParams("provider=x&price=free&class=secret&tag=a&junk=1"))).toEqual({
      provider: "x",
      price: "free",
      dataClass: "secret",
      tag: "a",
      grant: "",
    });
    expect(entryFiltersOf(new URLSearchParams("price=maybe&class=top"))).toMatchObject({ price: "", dataClass: "" });
    expect(entriesHref({})).toBe("/admin/models");
    expect(entryMatches(entryOf("platform/cheap"), { provider: "", price: "", dataClass: "public", grant: "", tag: "" })).toBe(false);
  });

  it("says no model matches when a filter leaves nothing", async () => {
    search.current = "tag=nothing-has-this";
    show(<ModelsPage />);
    expect(await screen.findByText("No model matches these filters.")).toBeInTheDocument();
  });
});

describe("sync per provider", () => {
  async function ready() {
    show(<ModelsPage />);
    await screen.findByTestId("model-platform/strong");
    await screen.findByRole("option", { name: "OpenRouter" });
  }

  it("syncs the platform's gateway with no body, as before", async () => {
    vi.mocked(api.syncModelCatalogue).mockResolvedValue({ added: 1, missing: 0, seen: 2 });
    await ready();
    fireEvent.click(screen.getByRole("button", { name: "Sync from gateway" }));
    await waitFor(() => expect(api.syncModelCatalogue).toHaveBeenCalledWith("acme"));
    expect(await screen.findByText("Synced: 1 added, 0 no longer listed, 2 seen")).toBeInTheDocument();
  });

  it("syncs one declared provider, and says its models arrive disabled", async () => {
    vi.mocked(api.syncModelCatalogue).mockResolvedValue({ added: 3, missing: 1, seen: 9 });
    await ready();
    fireEvent.change(screen.getByLabelText("Sync from", { selector: "select" }), { target: { value: "openrouter" } });
    fireEvent.click(screen.getByRole("button", { name: "Sync from openrouter" }));
    await waitFor(() => expect(api.syncModelCatalogue).toHaveBeenCalledWith("acme", "openrouter"));
    expect(
      await screen.findByText("Synced openrouter: 3 added, disabled until you enable them, 1 no longer listed, 9 seen"),
    ).toBeInTheDocument();
  });

  it("shows the API's sentence for a refused provider, with a link to its page", async () => {
    vi.mocked(api.syncModelCatalogue).mockRejectedValue(new ApiError(409, { title: "Conflict", detail: "openrouter has no key: type its key first" }));
    await ready();
    fireEvent.change(screen.getByLabelText("Sync from", { selector: "select" }), { target: { value: "openrouter" } });
    fireEvent.click(screen.getByRole("button", { name: "Sync from openrouter" }));
    expect(await screen.findByTestId("sync-refused")).toHaveTextContent("openrouter has no key: type its key first");
    expect(screen.getByRole("link", { name: "Open openrouter" })).toHaveAttribute("href", "/admin/models/providers/openrouter");
  });
});

describe("one entry", () => {
  it("says what the model is, with the date its provider withdraws it", async () => {
    await showEntry(idOf("openrouter/openai/sunset-model"));
    const block = await screen.findByTestId("what-it-is");
    expect(screen.getByTestId("entry-expires")).toHaveTextContent(/^Withdrawn by its provider on /);
    expect(within(block).getByTestId("what-context")).toHaveTextContent("32k tokens");
    expect(within(block).getByTestId("what-max-output")).toHaveTextContent("Not stated");
    expect(within(block).getByTestId("what-description")).toHaveTextContent("Not stated");
  });

  it("shows a model with no expiry and a description as read-only facts", async () => {
    await showEntry(idOf("openrouter/meta/llama-free"));
    const block = await screen.findByTestId("what-it-is");
    expect(screen.queryByTestId("entry-expires")).toBeNull();
    expect(within(block).getByTestId("what-description")).toHaveTextContent("A small open model on a shared free tier.");
    expect(within(block).getByTestId("what-modalities")).toHaveTextContent("ReadsText");
    expect(within(block).getByTestId("what-max-output")).toHaveTextContent("8k tokens");
  });

  it("says, fact by fact, who says so", async () => {
    await showEntry(idOf("platform/strong"));
    const block = await screen.findByTestId("data-security");
    // Attested: retention, training, who vouches, region. Hosting is the provider's... but this model's provider states none.
    expect(within(block).getByTestId("fact-retention_days")).toHaveTextContent("Keeps nothing after the callAttested by an administrator");
    expect(within(block).getByTestId("fact-training_use")).toHaveTextContent("Does not train on what you sendAttested by an administrator");
    expect(within(block).getByTestId("fact-assurance")).toHaveTextContent("Under a contract held by the platform's operatorAttested by an administrator");
    expect(within(block).getByTestId("fact-region")).toHaveTextContent("Processed in EUAttested by an administrator");
    expect(within(block).getByTestId("fact-terms_ref")).toHaveTextContent("Not stated by the provider");
    expect(within(block).getByTestId("fact-terms_ref")).not.toHaveTextContent("Attested");
  });

  it("says a fact the provider declares is the provider's", async () => {
    await showEntry(idOf("openrouter/meta/llama-free"));
    const block = await screen.findByTestId("data-security");
    expect(within(block).getByTestId("fact-hosting")).toHaveTextContent("Called through an intermediaryDeclared by the provider");
    expect(within(block).getByTestId("fact-training_use")).toHaveTextContent("May train on what you sendDeclared by the provider");
    expect(within(block).getByTestId("fact-region")).not.toHaveTextContent("Declared");
  });

  it("sends only the attested keys", async () => {
    await showEntry(idOf("openrouter/acme/bare-model"));
    await screen.findByTestId("attestation-form");
    expect(screen.getByRole("button", { name: "Attest" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Retention (days)"), { target: { value: "7" } });
    fireEvent.change(screen.getByLabelText("Training use"), { target: { value: "no" } });
    fireEvent.change(screen.getByLabelText("Hosting"), { target: { value: "on_premise" } });
    fireEvent.change(screen.getByLabelText("Who vouches"), { target: { value: "contract" } });
    fireEvent.change(screen.getByLabelText("Region"), { target: { value: " EU " } });
    fireEvent.click(screen.getByRole("button", { name: "Attest" }));
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", idOf("openrouter/acme/bare-model"), {
        data_handling_override: { retention_days: 7, training_use: false, hosting: "on_premise", assurance: "contract", region: "EU" },
      }),
    );
    expect(await screen.findByText("Attestation saved")).toBeInTheDocument();
  });

  it("says what attesting does, above the form", async () => {
    await showEntry(idOf("openrouter/acme/bare-model"));
    expect(await screen.findByText(/Attesting replaces what the provider declares, under your responsibility; leave a fact empty/)).toBeInTheDocument();
  });

  it("removes the attestation behind a confirmation, with the clear flag", async () => {
    await showEntry(idOf("platform/strong"));
    await screen.findByTestId("attestation-form");
    expect(screen.getByLabelText("Retention (days)")).toHaveValue("0");
    fireEvent.click(screen.getByRole("button", { name: "Remove my attestation" }));
    expect(api.updateModelCatalogueEntry).not.toHaveBeenCalled();
    const buttons = await screen.findAllByRole("button", { name: /Remove my attestation/ });
    fireEvent.click(buttons[buttons.length - 1]!);
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", idOf("platform/strong"), { clear_data_handling_override: true }),
    );
  });

  it("offers no removal when nothing is attested", async () => {
    await showEntry(idOf("openrouter/meta/llama-free"));
    await screen.findByTestId("attestation-form");
    expect(screen.queryByRole("button", { name: "Remove my attestation" })).toBeNull();
  });

  it("shows a 422 next to the field the API names", async () => {
    vi.mocked(api.updateModelCatalogueEntry).mockRejectedValue(
      new ApiError(422, {
        title: "Unprocessable",
        errors: [{ loc: ["body", "data_handling_override", "retention_days"], msg: "retention cannot be negative" }],
      }),
    );
    await showEntry(idOf("openrouter/acme/bare-model"));
    await screen.findByTestId("attestation-form");
    fireEvent.change(screen.getByLabelText("Retention (days)"), { target: { value: "5" } });
    fireEvent.click(screen.getByRole("button", { name: "Attest" }));
    const message = await screen.findByText("retention cannot be negative");
    expect(screen.getByLabelText("Retention (days)")).toHaveAccessibleDescription("retention cannot be negative");
    expect(message).toBeInTheDocument();
    expect(screen.getByLabelText("Region")).not.toBeInvalid();
  });

  it("refuses a retention that is not a whole number before asking the API", async () => {
    await showEntry(idOf("openrouter/acme/bare-model"));
    await screen.findByTestId("attestation-form");
    fireEvent.change(screen.getByLabelText("Retention (days)"), { target: { value: "a week" } });
    fireEvent.click(screen.getByRole("button", { name: "Attest" }));
    expect(await screen.findByText("Enter a whole number of days.")).toBeInTheDocument();
    expect(api.updateModelCatalogueEntry).not.toHaveBeenCalled();
  });

  it("adds and removes tags, writing the whole list", async () => {
    await showEntry(idOf("platform/strong"));
    const block = await screen.findByTestId("entry-tags");
    expect(block).toHaveTextContent("approved");
    fireEvent.change(within(block).getByLabelText("New tag"), { target: { value: "eu-only" } });
    fireEvent.click(within(block).getByRole("button", { name: "Add the tag" }));
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", idOf("platform/strong"), { tags: ["approved", "eu-only"] }),
    );
    fireEvent.click(within(block).getByRole("button", { name: "Remove the tag approved" }));
    await waitFor(() => expect(api.updateModelCatalogueEntry).toHaveBeenLastCalledWith("acme", idOf("platform/strong"), { tags: [] }));
  });

  it("shows the API's sentence when it refuses a tag", async () => {
    vi.mocked(api.updateModelCatalogueEntry).mockRejectedValue(
      new ApiError(422, { title: "Unprocessable", errors: [{ loc: ["body", "tags", 0], msg: "a tag holds lowercase letters, digits and dashes" }] }),
    );
    await showEntry(idOf("platform/strong"));
    const block = await screen.findByTestId("entry-tags");
    fireEvent.change(within(block).getByLabelText("New tag"), { target: { value: "No Good!" } });
    fireEvent.click(within(block).getByRole("button", { name: "Add the tag" }));
    expect(await within(block).findByText("a tag holds lowercase letters, digits and dashes")).toBeInTheDocument();
  });

  it("lists the classes the model may be used for, with a link to its Library page", async () => {
    await showEntry(idOf("platform/strong"));
    const block = await screen.findByTestId("may-be-used-for");
    expect(block).toHaveTextContent(/Public data.*Internal data.*Secret data/);
    expect(within(block).getByRole("link", { name: "See this model in the Library" })).toHaveAttribute("href", "/library/models/platform/strong");
  });
});

describe("the form's pure parts", () => {
  it("builds the override from the attested fields only", () => {
    expect(overrideOf(NO_ATTESTATION)).toEqual({});
    expect(overrideOf({ ...NO_ATTESTATION, retention: "0", training: "yes" })).toEqual({ retention_days: 0, training_use: true });
  });

  it("reads the field a 422 names, wherever it sits in the path", () => {
    const out = fieldErrors([
      { loc: ["body", "data_handling_override", "terms_ref"], msg: "too long" },
      { loc: ["body", "tags", 2], msg: "bad tag" },
      { loc: ["body", "other"], msg: "something else" },
    ]);
    expect(out.fields).toEqual({ terms: "too long", tags: "bad tag" });
    expect(out.general).toEqual(["something else"]);
  });
});

describe("providers", () => {
  it("says, in the list, how each is served", async () => {
    show(<ModelProvidersPage />);
    await screen.findByTestId("provider-openrouter");
    expect(screen.getByTestId("served-through-openrouter")).toHaveTextContent("Through the gateway");
    expect(screen.getByTestId("served-through-own-inference")).toHaveTextContent("Directly");
  });

  it("says a provider served through the gateway runs with the platform's safeguards", async () => {
    await showProvider("openrouter");
    expect(await screen.findByTestId("served-through")).toHaveTextContent(
      "Through the platform's gateway: its models run with the same safeguards and accounting as the platform's own",
    );
  });

  it("says plainly that a direct provider's models cannot run yet", async () => {
    await showProvider("own-inference");
    expect(await screen.findByTestId("served-through")).toHaveTextContent("Directly: its models cannot run yet");
    expect(screen.queryByTestId("provider-account")).toBeNull();
  });

  it("shows the account, with a warning for each training the account allows", async () => {
    await showProvider("openrouter");
    const account = await screen.findByTestId("provider-account");
    expect(within(account).getByTestId("account-free-tier")).toHaveTextContent("Yes");
    expect(within(account).getByTestId("account-free-per-day")).toHaveTextContent("50");
    expect(within(account).getByTestId("account-train-paid")).toHaveTextContent("No");
    expect(within(account).getByText("The provider may train on what is sent to its free models")).toBeInTheDocument();
    expect(within(account).queryByText("The provider may train on what is sent to its paid models")).toBeNull();
  });

  it("says 'Not stated' for what the account leaves out", async () => {
    vi.mocked(api.orgProviders).mockResolvedValue(pageOf([provider({ account: { free_tier: false } })]));
    await showProvider("openrouter");
    const account = await screen.findByTestId("provider-account");
    expect(within(account).getByTestId("account-free-tier")).toHaveTextContent("No");
    expect(within(account).getByTestId("account-free-per-day")).toHaveTextContent("Not stated");
    expect(within(account).getByTestId("account-train-free")).toHaveTextContent("Not stated");
    expect(account.querySelector("[role=alert], .text-warn-text")).toBeNull();
  });
});
