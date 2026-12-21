import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ModelEntryPage from "@/app/admin/models/[id]/page";
import NewModelPage from "@/app/admin/models/new/page";
import ModelsPage from "@/app/admin/models/page";
import { contextWindow } from "@/components/model-catalogue";
import { api } from "@/lib/api";
import type { ModelCatalogue } from "@/lib/types";
import { pageOf } from "./page";

/** The Models page of the administration (S39-07c, ADR 0060), its entries' list and pages (OR-1204A, ADR 0265). */
const push = vi.hoisted(() => vi.fn());
const replace = vi.hoisted(() => vi.fn());
const search = vi.hoisted(() => ({ current: "" }));
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace }),
  usePathname: () => "/admin/models",
  useSearchParams: () => new URLSearchParams(search.current),
}));
const session = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme", name: "Acme", role: session.role }] }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      modelCatalogue: vi.fn(),
      updateModelCatalogueEntry: vi.fn().mockResolvedValue({}),
      putModelCatalogueSettings: vi.fn().mockResolvedValue({}),
      previewModelCuration: vi.fn(),
      syncModelCatalogue: vi.fn().mockResolvedValue({ added: 1, missing: 0, seen: 2 }),
      addModelCatalogueEntry: vi.fn().mockResolvedValue({ id: "e9" }),
      deleteModelCatalogueEntry: vi.fn().mockResolvedValue(undefined),
      orgProviders: vi.fn(),
      orgConnectors: vi.fn(),
      usableModels: vi.fn(),
    },
  };
});

function catalogue(over: Partial<ModelCatalogue> = {}): ModelCatalogue {
  return {
    mode: "open",
    gateway: { type: "litellm", capabilities: ["list_models", "hard_budget"] },
    tiers: { standard: null },
    entries: [
      {
        id: "e1",
        model_name: "platform/standard",
        display_name: "Standard",
        source: "gateway",
        enabled: true,
        allowed_roles: [],
        usages: ["agent"],
        price_override: null,
        gateway: {
          provider: "anthropic",
          upstream_model: "anthropic/claude-sonnet-5-20261001",
          input_cost_per_1k: 0.003,
          output_cost_per_1k: 0.015,
          max_input_tokens: 200000,
          supports_tool_calling: true,
          supports_vision: true,
        },
        last_seen_at: "2026-10-15T10:00:00Z",
        missing_since: null,
        notes: "",
      },
      {
        id: "e2",
        model_name: "platform/old",
        display_name: "Old",
        source: "gateway",
        enabled: false,
        allowed_roles: ["review"],
        usages: ["agent"],
        price_override: { input_per_1k: 0.1, output_per_1k: 0.2 },
        gateway: null,
        last_seen_at: null,
        missing_since: "2026-10-10T10:00:00Z",
        notes: "",
      },
    ],
    ...over,
  };
}

function show(page: ReactNode = <ModelsPage />) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>{page}</Suspense>
    </QueryClientProvider>,
  );
}

/** The entry's page, as the list's row opens it. */
async function showEntry(id: string) {
  const params = Promise.resolve({ id });
  await act(async () => {
    show(<ModelEntryPage params={params} />);
    await params;
  });
}

/** What a sighted person reads in an element: its text without what only a screen reader hears. */
function seen(el: HTMLElement): string {
  const copy = el.cloneNode(true) as HTMLElement;
  copy.querySelectorAll(".sr-only").forEach((n) => n.remove());
  return copy.textContent ?? "";
}

/** The table row that holds a model. */
const rowOf = (name: string) => screen.getByTestId(`model-${name}`).closest("tr")!;

beforeEach(() => {
  session.role = "org_admin";
  search.current = "";
  replace.mockClear();
  vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue());
  vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([]));
  vi.mocked(api.usableModels).mockResolvedValue([]);
  vi.mocked(api.updateModelCatalogueEntry).mockClear();
  vi.mocked(api.putModelCatalogueSettings).mockClear();
  vi.mocked(api.deleteModelCatalogueEntry).mockClear();
  vi.mocked(api.orgProviders).mockResolvedValue(pageOf([]));
  push.mockClear();
});

describe("the Models page", () => {
  it("lists the entries with their price, their missing badge and the gateway's capabilities", async () => {
    show();
    await screen.findByTestId("model-platform/standard");
    const row = rowOf("platform/standard");
    expect(row).toHaveTextContent("Anthropic");
    expect(row).toHaveTextContent("0.003 / 0.015");
    expect(rowOf("platform/old")).toHaveTextContent("gone since");
    expect(rowOf("platform/old")).toHaveTextContent("0.1 / 0.2");
    expect(screen.getByTestId("gateway")).toHaveTextContent("litellm");
    expect(screen.getByTestId("gateway")).toHaveTextContent("hard_budget");
  });

  it("shows the model a row runs, who makes it, what serves it, its context window and capabilities", async () => {
    show();
    await screen.findByTestId("model-platform/standard");
    const row = rowOf("platform/standard");
    expect(seen(within(row).getByTestId("model-platform/standard"))).toMatch(/^Claude Sonnet 5\(alias platform\/standard\)/);
    expect(within(row).getByTestId("vendor-platform/standard")).toHaveTextContent("Anthropic");
    expect(within(row).getByTestId("served-platform/standard")).toHaveTextContent(
      "organisation's gatewaycalled upstream: claude-sonnet-5-20261001",
    );
    expect(row).toHaveTextContent("200k tokens");
    expect(row).toHaveTextContent("Tools");
    expect(row).toHaveTextContent("Vision");
    // No facts: nothing invented.
    expect(within(rowOf("platform/old")).getByTestId("vendor-platform/old")).toHaveTextContent("—");
    expect(rowOf("platform/old")).not.toHaveTextContent("called upstream");
  });

  it("behind a second gateway, names the provider's model and its maker, never the aliases twice nor the wire (owner review, 2026-12-20)", async () => {
    // The deployment's LiteLLM routes `platform/claude-opus` to `tranibor-claude-opus`, an alias at the inference
    // gateway, over Anthropic's protocol; the operator names the model behind it in `model_info.provider_model`.
    const behind = (id: string, name: string, display: string, upstream: string, providerModel: string, usages: ModelCatalogue["entries"][number]["usages"]) => ({
      ...catalogue().entries[0]!,
      id,
      model_name: name,
      display_name: display,
      usages,
      gateway: { provider: upstream.split("/", 1)[0]!, upstream_model: upstream, provider_model: providerModel },
    });
    vi.mocked(api.modelCatalogue).mockResolvedValue(
      catalogue({
        entries: [
          behind("o1", "platform/claude-opus", "platform/claude-opus", "anthropic/tranibor-claude-opus", "anthropic/claude-opus-5-5", ["agent"]),
          behind("d1", "platform/decide", "gpt-6-luna (decision model)", "openai/tranibor-decide", "openai/gpt-6-luna", ["decide"]),
        ],
      }),
    );
    show();
    await screen.findByTestId("model-platform/claude-opus");
    const opus = rowOf("platform/claude-opus");
    expect(seen(within(opus).getByTestId("model-platform/claude-opus"))).toBe("Claude Opus 5.5(alias platform/claude-opus)");
    expect(within(opus).getByTestId("vendor-platform/claude-opus")).toHaveTextContent(/^Anthropic$/);
    expect(within(opus).getByTestId("served-platform/claude-opus")).toHaveTextContent(
      /^organisation's gatewaycalled upstream: tranibor-claude-opus$/,
    );
    expect(seen(opus)).not.toContain("anthropic/");
    // The whole route stays one hover (and one screen reader's sentence) away.
    expect(within(opus).getByTestId("model-label")).toHaveAttribute(
      "title",
      "platform/claude-opus → anthropic/tranibor-claude-opus → anthropic/claude-opus-5-5",
    );
    const decide = rowOf("platform/decide");
    expect(seen(within(decide).getByTestId("model-platform/decide"))).toBe("GPT-6 Luna(alias platform/decide)");
    expect(within(decide).getByTestId("vendor-platform/decide")).toHaveTextContent(/^OpenAI$/);
    expect(seen(decide)).not.toContain("openai/");
  });

  it("says what the platform alias of a tier resolves to, and when it is not synced", async () => {
    show();
    expect(await screen.findByTestId("tier-alias-standard")).toHaveTextContent(
      "platform/standard runs Claude Sonnet 5",
    );
    expect(screen.getByTestId("tier-alias-strong")).toHaveTextContent("platform/strong runs not synced yet");
  });

  it("dates the facts by the last sync", async () => {
    show();
    expect(await screen.findByTestId("facts-as-of")).toHaveTextContent(/as of the last sync \(.+\)\. Sync from the gateway to refresh/);
  });

  it("formats a context window", () => {
    expect(contextWindow(200000)).toBe("200k tokens");
    expect(contextWindow(1000000)).toBe("1M tokens");
    expect(contextWindow(8192)).toBe("8.2k tokens");
    expect(contextWindow(512)).toBe("512 tokens");
  });

  it("toggling a model on its page calls the API with the change", async () => {
    await showEntry("e1");
    const box = await screen.findByLabelText("Enable platform/standard");
    fireEvent.click(box);
    await waitFor(() => expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e1", { enabled: false }));
  });

  it("limits a model to a stage role", async () => {
    await showEntry("e1");
    fireEvent.click(await screen.findByLabelText("review for platform/standard"));
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e1", { allowed_roles: ["review"] }),
    );
  });

  it("enables a model for decision steps (ADR 0121)", async () => {
    await showEntry("e1");
    fireEvent.click(await screen.findByLabelText("decide usage of platform/standard"));
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e1", { usages: ["agent", "decide"] }),
    );
  });

  it("saves a price override and clears it", async () => {
    await showEntry("e1");
    fireEvent.change(await screen.findByLabelText("Input price of platform/standard"), { target: { value: "0.5" } });
    fireEvent.change(screen.getByLabelText("Output price of platform/standard"), { target: { value: "1.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Override" }));
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e1", {
        price_override: { input_per_1k: 0.5, output_per_1k: 1.5 },
      }),
    );
  });

  it("clears a price override on the entry's page", async () => {
    await showEntry("e2");
    fireEvent.click(await screen.findByRole("button", { name: "Clear" }));
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e2", { clear_price_override: true }),
    );
  });

  it("shows what curated mode would refuse before it switches", async () => {
    vi.mocked(api.previewModelCuration).mockResolvedValue({
      refused: [{ kind: "agent", ref: "triage", model: "platform/old" }],
    });
    show();
    fireEvent.click(await screen.findByRole("button", { name: /Switch to curated/ }));
    const preview = await screen.findByTestId("curation-preview");
    expect(preview).toHaveTextContent("would refuse 1 use");
    expect(preview).toHaveTextContent("agent triage (platform/old)");
    expect(api.putModelCatalogueSettings).not.toHaveBeenCalled(); // nothing changed yet
    fireEvent.click(screen.getByRole("button", { name: "Switch to curated" }));
    await waitFor(() =>
      expect(api.putModelCatalogueSettings).toHaveBeenCalledWith("acme", expect.objectContaining({ mode: "curated" })),
    );
  });

  it("sets a tier among the enabled models only", async () => {
    show();
    const tier = await screen.findByLabelText("Model of the standard tier");
    expect(within(tier).getByRole("option", { name: "Standard" })).toBeInTheDocument();
    expect(within(tier).queryByRole("option", { name: "Old" })).toBeNull(); // disabled
    fireEvent.change(tier, { target: { value: "platform/standard" } });
    await waitFor(() =>
      expect(api.putModelCatalogueSettings).toHaveBeenCalledWith("acme", {
        mode: "open",
        tiers: expect.objectContaining({ standard: "platform/standard" }),
      }),
    );
  });

  it("says that budgets are enforced by Tranibor only when the gateway cannot cap a key", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(
      catalogue({ gateway: { type: "openai-compatible", capabilities: ["list_models"] } }),
    );
    show();
    expect(await screen.findByText("Budgets are enforced by Tranibor only: this gateway cannot cap a key.")).toBeInTheDocument();
  });

  it("does not say it when the gateway can", async () => {
    show();
    await screen.findByTestId("gateway");
    expect(screen.queryByText(/enforced by Tranibor only/)).toBeNull();
  });

  it("syncs from the gateway", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Sync from gateway" }));
    await waitFor(() => expect(api.syncModelCatalogue).toHaveBeenCalledWith("acme"));
    expect(await screen.findByText(/Synced: 1 added/)).toBeInTheDocument();
  });

  it("adds a model by hand on a page of its own, then opens its page (rule A)", async () => {
    show();
    expect(await screen.findByRole("link", { name: "Add a model" })).toHaveAttribute("href", "/admin/models/new");
    expect(screen.queryByPlaceholderText("provider/model-name")).toBeNull(); // no form folded into the list
    cleanup();
    show(<NewModelPage />);
    fireEvent.change(screen.getByPlaceholderText("provider/model-name"), { target: { value: "wild/chat" } });
    fireEvent.click(screen.getByRole("button", { name: "Add a model manually" }));
    await waitFor(() => expect(api.addModelCatalogueEntry).toHaveBeenCalledWith("acme", { model_name: "wild/chat" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/admin/models/e9"));
  });

  it("the new page refuses someone who is not an organisation administrator", () => {
    session.role = "contributor";
    show(<NewModelPage />);
    expect(screen.getByText("Only an organisation administrator adds a model to the catalogue.")).toBeInTheDocument();
    expect(screen.queryByPlaceholderText("provider/model-name")).toBeNull();
  });

  it("lists the models in a searchable table whose rows open the entry's page (rule A)", async () => {
    show();
    await screen.findByTestId("model-platform/standard");
    expect(within(rowOf("platform/standard")).getByRole("link")).toHaveAttribute("href", "/admin/models/e1");
    fireEvent.change(screen.getByPlaceholderText("Search the models"), { target: { value: "old" } });
    expect(screen.queryByTestId("model-platform/standard")).toBeNull();
    expect(screen.getByTestId("model-platform/old")).toBeInTheDocument();
  });

  it("enables and disables the ticked models at once", async () => {
    show();
    await screen.findByTestId("model-platform/standard");
    for (const name of ["platform/standard", "platform/old"])
      fireEvent.click(within(rowOf(name)).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(screen.getByRole("button", { name: "Enable" }));
    // Only the disabled one changes.
    await waitFor(() => expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e2", { enabled: true }));
    expect(api.updateModelCatalogueEntry).not.toHaveBeenCalledWith("acme", "e1", { enabled: true });
    await waitFor(() => expect(screen.getByRole("button", { name: "Disable" })).toBeDisabled()); // selection cleared
    fireEvent.click(within(rowOf("platform/standard")).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(screen.getByRole("button", { name: "Disable" }));
    await waitFor(() => expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e1", { enabled: false }));
  });

  it("removes only models added by hand, after a confirmation", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(
      catalogue({
        entries: [
          ...catalogue().entries,
          { ...catalogue().entries[0]!, id: "e3", model_name: "wild/chat", display_name: "", source: "manual", gateway: null },
        ],
      }),
    );
    show();
    await screen.findByTestId("model-wild/chat");
    fireEvent.click(within(rowOf("platform/standard")).getByRole("checkbox", { name: "Select this row" }));
    expect(screen.getByRole("button", { name: "Remove" })).toBeDisabled(); // a synced model comes back at the next sync
    fireEvent.click(within(rowOf("platform/standard")).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(within(rowOf("wild/chat")).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(api.deleteModelCatalogueEntry).not.toHaveBeenCalled();
    expect(screen.getByText(/Remove wild\/chat from the catalogue\?/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Remove" }).at(-1)!);
    await waitFor(() => expect(api.deleteModelCatalogueEntry).toHaveBeenCalledWith("acme", "e3"));
  });

  it("an entry's page names the provider's model, its maker, and the name it is called upstream", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(
      catalogue({
        entries: [
          {
            ...catalogue().entries[0]!,
            id: "o1",
            model_name: "platform/claude-opus",
            display_name: "platform/claude-opus",
            gateway: { provider: "anthropic", upstream_model: "anthropic/tranibor-claude-opus", provider_model: "anthropic/claude-opus-5-5" },
          },
        ],
      }),
    );
    await showEntry("o1");
    const page = await screen.findByTestId("model-entry-platform/claude-opus");
    expect(seen(within(page).getByTestId("model-label"))).toBe("Claude Opus 5.5(alias platform/claude-opus)");
    expect(screen.getByTestId("entry-vendor")).toHaveTextContent(/^Anthropic$/);
    expect(screen.getByTestId("entry-upstream")).toHaveTextContent(/^called upstream: tranibor-claude-opus$/);
    expect(screen.getByLabelText("Gateway serving platform/claude-opus")).toHaveValue("");
  });

  it("an entry's page says when the model is gone, and links back", async () => {
    await showEntry("e2");
    expect(await screen.findByTestId("model-entry-platform/old")).toHaveTextContent("gone since");
    expect(screen.getByRole("link", { name: "Back to the models" })).toHaveAttribute("href", "/admin/models");
  });

  it("an unknown entry says so", async () => {
    await showEntry("nope");
    expect(await screen.findByText("No such model")).toBeInTheDocument();
  });

  it("is read-only for someone who is not an organisation administrator", async () => {
    session.role = "contributor";
    show();
    await screen.findByTestId("model-platform/standard");
    expect(screen.queryByRole("button", { name: "Sync from gateway" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Switch to curated/ })).toBeNull();
    expect(screen.queryByRole("link", { name: "Add a model" })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "Select this row" })).toBeNull(); // no bulk gesture
    expect(screen.getByLabelText("Model of the standard tier")).toBeDisabled();
    cleanup();
    await showEntry("e1");
    expect(await screen.findByLabelText("Enable platform/standard")).toBeDisabled();
    expect(screen.queryByLabelText("Input price of platform/standard")).toBeNull();
    expect(screen.getByLabelText("Gateway serving platform/standard")).toBeDisabled();
  });

  it("says the gateway is the deployment's, and offers an administrator to connect the organisation's (S44-04)", async () => {
    show();
    expect(await screen.findByTestId("gateway-owner")).toHaveTextContent("the deployment's litellm gateway");
    expect(screen.getByRole("link", { name: "Connect your organisation's gateway" })).toHaveAttribute(
      "href",
      "/connectors/installed/new?type=gateway/litellm#declare",
    );
  });

  it("names the organisation's own gateway when it brings one, and offers no second one", async () => {
    vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([
      { name: "acme-llm", kind: "gateway", type: "litellm" } as Awaited<ReturnType<typeof api.orgConnectors>>["items"][number],
    ]));
    show();
    await waitFor(() => expect(screen.getByTestId("gateway-owner")).toHaveTextContent("your organisation's gateway acme-llm"));
    expect(screen.queryByRole("link", { name: "Connect your organisation's gateway" })).toBeNull();
  });

  it("names the deployment's gateway, its address to whom may read it, and that the environment sets it (owner review of 2026-11-03)", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(
      catalogue({ gateway: { type: "litellm", capabilities: [], source: "deployment", base_url: "http://litellm.tranibor-gateway:4000" } }),
    );
    show();
    const facts = await screen.findByTestId("gateway-facts");
    expect(facts).toHaveTextContent("http://litellm.tranibor-gateway:4000");
    expect(within(facts).getByTestId("gateway-source")).toHaveTextContent("The deployment's environment (TRANIBOR_GATEWAY_TYPE, TRANIBOR_GATEWAY_URL)");
  });

  it("without the address (not a platform administrator), says who knows it", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue({ gateway: { type: "litellm", capabilities: [], source: "deployment", base_url: null } }));
    show();
    expect(await screen.findByTestId("gateway-facts")).toHaveTextContent("Known to the platform administrators");
  });

  it("the organisation's own gateway is set in Installed connectors", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(
      catalogue({ gateway: { type: "openai-compatible", capabilities: [], source: "organisation", base_url: "https://llm.acme.example/v1" } }),
    );
    show();
    const source = await screen.findByTestId("gateway-source");
    expect(source).toHaveTextContent("Your organisation's connector");
    expect(within(source).getByRole("link", { name: "Installed connectors" })).toHaveAttribute("href", "/connectors/installed");
    expect(screen.getByTestId("gateway-facts")).toHaveTextContent("https://llm.acme.example/v1");
  });

  it("a member is not offered to connect a gateway", async () => {
    session.role = "viewer";
    show();
    await screen.findByTestId("gateway-owner");
    expect(screen.queryByRole("link", { name: "Connect your organisation's gateway" })).toBeNull();
  });

  it("shows what the gateway lists before any sync, in open mode", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue({ entries: [] }));
    vi.mocked(api.usableModels).mockResolvedValue([
      { model_name: "azure/gpt-5", display_name: "azure/gpt-5", provider: "azure", input_cost_per_1k: 0.001, output_cost_per_1k: 0.002 },
    ]);
    show();
    const listed = await screen.findByTestId("gateway-listed");
    expect(listed).toHaveTextContent("azure/gpt-5");
    expect(listed).toHaveTextContent("via azure");
    expect(api.usableModels).toHaveBeenCalledWith("acme");
  });

  it("says when the gateway lists nothing, rather than showing an empty page", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue({ entries: [] }));
    show();
    expect(await screen.findByTestId("gateway-lists-nothing")).toHaveTextContent("Sync from gateway says why");
  });

  it("does not ask the gateway in curated mode: only the catalogue counts", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue({ mode: "curated" }));
    show();
    await screen.findByTestId("model-platform/standard");
    expect(api.usableModels).not.toHaveBeenCalled();
    expect(screen.queryByText("Listed by the gateway")).toBeNull();
  });
});
