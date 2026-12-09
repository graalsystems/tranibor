// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ModelProviderPage from "@/app/admin/models/providers/[name]/page";
import NewModelProviderPage from "@/app/admin/models/providers/new/page";
import ModelProvidersPage from "@/app/admin/models/providers/page";
import { api, ApiError } from "@/lib/api";
import type { ModelProvider } from "@/lib/types";
import { pageOf } from "./page";

/** Models > Providers as a list (OR-1204A, ADR 0265): a table, a page per provider, a creation page. */
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/admin/models/providers" }));
const session = vi.hoisted(() => ({ role: "org_admin", loading: false }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: session.loading ? undefined : [{ slug: "acme", name: "Acme", role: session.role }] }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      orgProviders: vi.fn(),
      platformProviders: vi.fn(),
      createOrgProvider: vi.fn(),
      createPlatformProvider: vi.fn(),
      updateOrgProvider: vi.fn().mockResolvedValue({}),
      deleteOrgProvider: vi.fn().mockResolvedValue(undefined),
      setOrgProviderKey: vi.fn().mockResolvedValue({}),
      testOrgProvider: vi.fn(),
    },
  };
});

function provider(over: Partial<ModelProvider> = {}): ModelProvider {
  return {
    name: "acme-router",
    display_name: "Acme router",
    kind: "openrouter",
    level: "organisation",
    base_url: null,
    enabled: true,
    status: "ok",
    key: { set: true, set_at: "2026-12-01T10:00:00Z", set_by: "ada@example.com" },
    capabilities: ["list_models", "hard_budget"],
    model_count: 3,
    ...over,
  };
}

const shared = provider({ name: "shared-gw", display_name: "Shared", kind: "litellm", level: "platform", base_url: null, egress_host: null });
const local = provider({ name: "local-gw", display_name: "Local", kind: "openai-compatible", base_url: "https://llm.acme.example/v1", enabled: false, status: "disabled", key: { set: false } });

function show(page: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>{page}</Suspense>
    </QueryClientProvider>,
  );
}

async function showProvider(name: string) {
  const params = Promise.resolve({ name });
  await act(async () => {
    show(<ModelProviderPage params={params} />);
    await params;
  });
}

const rowOf = (name: string) => screen.getByTestId(`provider-${name}`).closest("tr")!;

beforeEach(() => {
  session.role = "org_admin";
  session.loading = false;
  vi.mocked(api.orgProviders).mockResolvedValue(pageOf([provider(), local, shared]));
  vi.mocked(api.platformProviders).mockRejectedValue(new Error("403"));
  vi.mocked(api.updateOrgProvider).mockClear();
  vi.mocked(api.deleteOrgProvider).mockClear();
  push.mockClear();
});

describe("the providers' list", () => {
  it("is a searchable table whose rows open the provider's page, with a Create button", async () => {
    show(<ModelProvidersPage />);
    await screen.findByTestId("provider-acme-router");
    expect(within(rowOf("acme-router")).getByRole("link")).toHaveAttribute("href", "/admin/models/providers/acme-router");
    expect(rowOf("shared-gw")).toHaveTextContent("Platform");
    expect(rowOf("local-gw")).toHaveTextContent("not set");
    expect(screen.getByRole("link", { name: "Add a provider" })).toHaveAttribute("href", "/admin/models/providers/new");
    expect(screen.queryByTestId("add-provider")).toBeNull(); // no form folded into the list
    fireEvent.change(screen.getByPlaceholderText("Search the providers"), { target: { value: "local" } });
    expect(screen.queryByTestId("provider-acme-router")).toBeNull();
    expect(screen.getByTestId("provider-local-gw")).toBeInTheDocument();
  });

  it("enables, disables and removes the ticked providers of the organisation, never the platform's", async () => {
    show(<ModelProvidersPage />);
    await screen.findByTestId("provider-acme-router");
    fireEvent.click(within(rowOf("shared-gw")).getByRole("checkbox", { name: "Select this row" }));
    expect(screen.getByRole("button", { name: "Disable" })).toBeDisabled();
    fireEvent.click(within(rowOf("shared-gw")).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(within(rowOf("local-gw")).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(screen.getByRole("button", { name: "Enable" }));
    await waitFor(() => expect(api.updateOrgProvider).toHaveBeenCalledWith("acme", "local-gw", { enabled: true }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove" })).toBeDisabled());
    fireEvent.click(within(rowOf("acme-router")).getByRole("checkbox", { name: "Select this row" }));
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    expect(api.deleteOrgProvider).not.toHaveBeenCalled();
    expect(screen.getByText(/Remove acme-router and its sealed key\?/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Remove" }).at(-1)!);
    await waitFor(() => expect(api.deleteOrgProvider).toHaveBeenCalledWith("acme", "acme-router"));
  });

  it("offers no gesture to a member", async () => {
    session.role = "contributor";
    show(<ModelProvidersPage />);
    await screen.findByTestId("provider-acme-router");
    expect(screen.queryByRole("checkbox", { name: "Select this row" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Add a provider" })).toBeNull();
  });

  it("shows the platform's list to a platform administrator", async () => {
    vi.mocked(api.platformProviders).mockResolvedValue(pageOf([shared]));
    show(<ModelProvidersPage />);
    expect(await screen.findByTestId("providers-platform")).toHaveTextContent("Shared");
  });
});

describe("a provider's page", () => {
  it("types its key and tests it", async () => {
    vi.mocked(api.testOrgProvider).mockResolvedValue({ ok: true, model_count: 12, capabilities: [], latency_ms: 80 });
    await showProvider("acme-router");
    expect(await screen.findByTestId("key-acme-router")).toHaveTextContent("by ada@example.com");
    fireEvent.change(screen.getByLabelText("Replace the key"), { target: { value: "sk-1" } });
    fireEvent.click(screen.getByRole("button", { name: "Save key" }));
    await waitFor(() => expect(api.setOrgProviderKey).toHaveBeenCalledWith("acme", "acme-router", "sk-1"));
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("ok: 12 models, 80 ms")).toBeInTheDocument();
  });

  it("a platform provider is read-only to an organisation administrator", async () => {
    await showProvider("shared-gw");
    expect(await screen.findByTestId("provider-page-shared-gw")).toHaveTextContent("Platform");
    expect(screen.queryByRole("button", { name: "Save key" })).toBeNull();
  });

  it("an unknown provider says so", async () => {
    await showProvider("nope");
    expect(await screen.findByText("No such provider")).toBeInTheDocument();
  });
});

describe("the new provider's page", () => {
  it("declares a provider, then opens its page", async () => {
    vi.mocked(api.createOrgProvider).mockResolvedValue(provider({ name: "new-gw" }));
    show(<NewModelProviderPage />);
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "new-gw" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the provider" }));
    await waitFor(() => expect(api.createOrgProvider).toHaveBeenCalledWith("acme", { name: "new-gw", kind: "openrouter" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/admin/models/providers/new-gw"));
  });

  it("says to open the host in Network when the egress refuses it", async () => {
    vi.mocked(api.createOrgProvider).mockRejectedValue(
      new ApiError(409, { title: "egress", status: 409, code: "egress_required" } as ConstructorParameters<typeof ApiError>[1]),
    );
    show(<NewModelProviderPage />);
    fireEvent.change(await screen.findByLabelText("Name"), { target: { value: "new-gw" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the provider" }));
    expect(await screen.findByRole("link", { name: "Open it in Network" })).toHaveAttribute("href", "/admin/egress");
    expect(push).not.toHaveBeenCalled();
  });

  it("declares at the organisation's level when the role arrives after the first render (#2909)", async () => {
    vi.mocked(api.platformProviders).mockResolvedValue(pageOf([shared]));
    vi.mocked(api.createOrgProvider).mockResolvedValue(provider({ name: "late-gw" }));
    vi.mocked(api.createPlatformProvider).mockClear();
    session.loading = true;
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = () => (
      <QueryClientProvider client={client}>
        <NewModelProviderPage />
      </QueryClientProvider>
    );
    const { rerender } = render(page());
    expect(await screen.findByLabelText("Level")).toHaveValue("platform");
    session.loading = false;
    rerender(page());
    await waitFor(() => expect(screen.getByLabelText("Level")).toHaveValue("organisation"));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "late-gw" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the provider" }));
    await waitFor(() => expect(api.createOrgProvider).toHaveBeenCalledWith("acme", { name: "late-gw", kind: "openrouter" }));
    expect(api.createPlatformProvider).not.toHaveBeenCalled();
  });

  it("refuses a member", async () => {
    session.role = "contributor";
    show(<NewModelProviderPage />);
    expect(await screen.findByText(/Only an organisation administrator, or a platform administrator/)).toBeInTheDocument();
  });
});
