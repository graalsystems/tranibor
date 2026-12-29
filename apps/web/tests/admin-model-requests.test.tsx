import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ModelEntryPage from "@/app/admin/models/[id]/page";
import ModelsPage from "@/app/admin/models/page";
import ModelRequestsPage from "@/app/admin/models/requests/page";
import { ApiError, api } from "@/lib/api";
import { adminGroups, adminTrail, sectionOf } from "@/components/shell/navigation";
import { entriesHref, entryFiltersOf, entryMatches, NO_ENTRY_FILTERS, reachOf } from "@/lib/model-facts";
import { modelRequests, modelRequestsApi } from "@/mocks/model-requests";
import type { ModelCatalogue, ModelRequest } from "@tranibor/contracts/api";
import { pageOf } from "./page";

/** S106-43 (ADR 0384): an administrator grants a model to projects and answers the requests for one. */
const search = vi.hoisted(() => ({ current: "" }));
const replace = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace }),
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
      modelRequests: vi.fn(),
      approveModelRequest: vi.fn(),
      refuseModelRequest: vi.fn(),
      modelCatalogue: vi.fn(),
      updateModelCatalogueEntry: vi.fn().mockResolvedValue({}),
      allProjects: vi.fn(),
      orgProviders: vi.fn(),
      orgConnectors: vi.fn(),
      usableModels: vi.fn(),
      dataPolicy: vi.fn(),
    },
  };
});

function asked(over: Partial<ModelRequest> = {}): ModelRequest {
  return {
    id: "r1",
    entry_id: "e1",
    model_name: "platform/strong",
    display_name: "Strong",
    project: "billing-api",
    requested_by: "marc@acme.dev",
    reason: "long tickets",
    status: "pending",
    data_warning: null,
    created_at: "2026-12-24T09:00:00Z",
    ...over,
  };
}

const entry = (over: Partial<ModelCatalogue["entries"][number]>): ModelCatalogue["entries"][number] => ({
  id: "e1",
  model_name: "platform/strong",
  display_name: "Strong",
  source: "gateway",
  enabled: false,
  allowed_roles: [],
  usages: ["agent"],
  ...over,
});

const catalogue = (entries: ModelCatalogue["entries"]): ModelCatalogue => ({
  mode: "curated",
  gateway: { type: "litellm", capabilities: [] },
  tiers: {},
  entries,
});

const policy = (mode: "off" | "report" | "enforce") =>
  vi.mocked(api.dataPolicy).mockResolvedValue({
    mode,
    default_class: "internal",
    rules: { public: [], internal: [], secret: [] },
  });

function show(page: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>{page}</Suspense>
    </QueryClientProvider>,
  );
}

async function showEntry() {
  const params = Promise.resolve({ id: "e1" });
  await act(async () => {
    show(<ModelEntryPage params={params} />);
    await params;
  });
}

const tick = async (name: string) => {
  const row = (await screen.findByText(name)).closest("tr")!;
  fireEvent.click(within(row).getByRole("checkbox"));
};

beforeEach(() => {
  session.role = "org_admin";
  search.current = "";
  vi.clearAllMocks();
  vi.mocked(api.modelRequests).mockResolvedValue(pageOf([asked()]));
  vi.mocked(api.approveModelRequest).mockResolvedValue(asked({ status: "approved" }));
  vi.mocked(api.refuseModelRequest).mockResolvedValue(asked({ status: "refused" }));
  vi.mocked(api.updateModelCatalogueEntry).mockResolvedValue({} as never);
  vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue([entry({})]));
  vi.mocked(api.allProjects).mockResolvedValue([
    { slug: "billing-api", status: "active" },
    { slug: "checkout-web", status: "active" },
  ] as never);
  vi.mocked(api.orgProviders).mockResolvedValue(pageOf([]));
  vi.mocked(api.orgConnectors).mockResolvedValue(pageOf([]));
  vi.mocked(api.usableModels).mockResolvedValue([]);
  policy("report");
});

describe("the Requests tab", () => {
  it("lists the waiting requests with model, project, who, why and the data warning", async () => {
    vi.mocked(api.modelRequests).mockResolvedValue(
      pageOf([asked({ data_warning: "the model may not see secret data" })]),
    );
    show(<ModelRequestsPage />);
    const row = (await screen.findByText("platform/strong")).closest("tr")!;
    for (const text of ["Strong", "billing-api", "marc@acme.dev", "long tickets"])
      expect(row).toHaveTextContent(text);
    expect(await screen.findByTestId("warning-r1")).toHaveTextContent("Data warning the model may not see secret data");
    expect(api.modelRequests).toHaveBeenCalledWith("acme", { status: "pending", cursor: undefined, limit: 50 });
    expect(screen.getByRole("link", { name: "Requests" })).toHaveAttribute("aria-current", "page");
  });

  it.each([
    ["off", 0],
    ["report", 1],
    ["enforce", 1],
  ] as const)("shows a request's data warning only when the policy asks for it: %s", async (mode, said) => {
    policy(mode);
    vi.mocked(api.modelRequests).mockResolvedValue(
      pageOf([asked({ data_warning: "the model may not see secret data" })]),
    );
    show(<ModelRequestsPage />);
    await screen.findByText("platform/strong");
    await waitFor(() => expect(api.dataPolicy).toHaveBeenCalledWith("acme"));
    await act(async () => {});
    await waitFor(() => expect(screen.queryAllByTestId("warning-r1")).toHaveLength(said));
  });

  it("approves the ticked request for its project", async () => {
    show(<ModelRequestsPage />);
    await tick("platform/strong");
    fireEvent.click(screen.getByRole("button", { name: "Approve for the project" }));
    await waitFor(() => expect(api.approveModelRequest).toHaveBeenCalledWith("acme", "r1", "project"));
    expect(await screen.findByRole("status")).toHaveTextContent("Requests approved: 1");
  });

  it("approves for everyone only after a confirmation", async () => {
    show(<ModelRequestsPage />);
    await tick("platform/strong");
    fireEvent.click(screen.getByRole("button", { name: "Approve for everyone" }));
    expect(screen.getByText(/Enable Strong for the whole organisation/)).toBeInTheDocument();
    expect(api.approveModelRequest).not.toHaveBeenCalled();
    const buttons = screen.getAllByRole("button", { name: "Approve for everyone" });
    fireEvent.click(buttons[buttons.length - 1]!);
    await waitFor(() => expect(api.approveModelRequest).toHaveBeenCalledWith("acme", "r1", "organisation"));
  });

  it("refuses with a reason, which is required", async () => {
    show(<ModelRequestsPage />);
    await tick("platform/strong");
    fireEvent.click(screen.getByRole("button", { name: "Refuse" }));
    const confirm = () => screen.getAllByRole("button", { name: "Refuse" }).at(-1)!;
    expect(confirm()).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/Reason of the refusal/), { target: { value: " too costly " } });
    fireEvent.click(confirm());
    await waitFor(() => expect(api.refuseModelRequest).toHaveBeenCalledWith("acme", "r1", "too costly"));
  });

  it("names the request the API refused to decide, and decides the others", async () => {
    vi.mocked(api.modelRequests).mockResolvedValue(
      pageOf([asked(), asked({ id: "r2", model_name: "platform/other", display_name: "Other" })]),
    );
    vi.mocked(api.approveModelRequest).mockImplementation(async (_org, id) => {
      if (id === "r2") throw new ApiError(409, { detail: "no longer waiting" });
      return asked();
    });
    show(<ModelRequestsPage />);
    await tick("platform/strong");
    await tick("platform/other");
    fireEvent.click(screen.getByRole("button", { name: "Approve for the project" }));
    expect(await screen.findByText(/Other \(billing-api\): no longer waiting/)).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Requests approved: 1");
  });

  it("shows the history behind the status filter, with the decision and no gesture", async () => {
    show(<ModelRequestsPage />);
    await screen.findByText("platform/strong");
    vi.mocked(api.modelRequests).mockResolvedValue(
      pageOf([
        asked({
          status: "refused",
          decided_by: "ada@acme.dev",
          decided_at: "2026-12-25T10:00:00Z",
          decision_reason: "too costly",
        }),
      ]),
    );
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "refused" } });
    const decision = await screen.findByTestId("decision-r1");
    expect(decision).toHaveTextContent("Refused");
    expect(decision).toHaveTextContent("ada@acme.dev");
    expect(decision).toHaveTextContent("too costly");
    expect(screen.queryByRole("button", { name: "Approve for the project" })).toBeNull();
    expect(api.modelRequests).toHaveBeenLastCalledWith("acme", expect.objectContaining({ status: "refused" }));
  });

  it("says the scope of an approval and offers no gesture on a decided row among every status", async () => {
    vi.mocked(api.modelRequests).mockResolvedValue(
      pageOf([asked({ status: "approved", decision_scope: "organisation" })]),
    );
    show(<ModelRequestsPage />);
    fireEvent.change(await screen.findByLabelText("Status"), { target: { value: "" } });
    await tick("platform/strong");
    expect(screen.getByTestId("decision-r1")).toHaveTextContent("for everyone");
    expect(screen.getByRole("button", { name: "Approve for the project" })).toBeDisabled();
  });

  it("is an administrator's: others read a sentence, ask nothing and get no tab", async () => {
    session.role = "viewer";
    show(<ModelRequestsPage />);
    expect(screen.getByText(/Only an organisation administrator/)).toBeInTheDocument();
    expect(api.modelRequests).not.toHaveBeenCalled();
    show(<ModelsPage />);
    await screen.findByTestId("model-platform/strong");
    // The one link is the tab of the requests page rendered above: the catalogue adds none.
    expect(screen.getAllByRole("link", { name: "Requests" })).toHaveLength(1);
  });
});

describe("Enabled for", () => {
  it("grants a project to a model not enabled for everyone, and takes it back", async () => {
    await showEntry();
    fireEvent.click(await screen.findByLabelText("Grant platform/strong to checkout-web"));
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e1", {
        granted_projects: ["checkout-web"],
      }),
    );
  });

  it("keeps a granted project that is no longer offered, so that it can be removed", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue([entry({ granted_projects: ["gone"] })]));
    await showEntry();
    const gone = await screen.findByLabelText("Grant platform/strong to gone");
    expect(gone).toBeChecked();
    fireEvent.click(gone);
    await waitFor(() =>
      expect(api.updateModelCatalogueEntry).toHaveBeenCalledWith("acme", "e1", { granted_projects: [] }),
    );
  });

  it("offers no project when everyone may use the model", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(catalogue([entry({ enabled: true })]));
    await showEntry();
    expect(await screen.findByLabelText("Enable platform/strong")).toBeChecked();
    expect(screen.queryByTestId("entry-grants")).toBeNull();
  });

  it("says in the list who may use each model, and filters on it", async () => {
    vi.mocked(api.modelCatalogue).mockResolvedValue(
      catalogue([
        entry({ id: "a", model_name: "m/all", enabled: true }),
        entry({ id: "b", model_name: "m/some", granted_projects: ["billing-api", "checkout-web"] }),
        entry({ id: "c", model_name: "m/none" }),
      ]),
    );
    show(<ModelsPage />);
    expect(await screen.findByTestId("reach-m/all")).toHaveTextContent("Everyone");
    expect(screen.getByTestId("reach-m/some")).toHaveTextContent("2 projectsbilling-api, checkout-web");
    expect(screen.getByTestId("reach-m/none")).toHaveTextContent("Nobody");
    fireEvent.change(screen.getByRole("combobox", { name: "Enabled for" }), { target: { value: "some" } });
    expect(replace).toHaveBeenLastCalledWith("/admin/models?grant=some", { scroll: false });
  });

  it("reads the filter from the address", () => {
    const filters = entryFiltersOf(new URLSearchParams("grant=nobody"));
    expect(filters.grant).toBe("nobody");
    expect(entriesHref(filters)).toBe("/admin/models?grant=nobody");
    expect(entryFiltersOf(new URLSearchParams("grant=x")).grant).toBe("");
    const granted = entry({ granted_projects: ["p"] });
    expect(reachOf(granted)).toBe("some");
    expect(entryMatches(granted, { ...NO_ENTRY_FILTERS, grant: "nobody" })).toBe(false);
  });
});

describe("the demo's requests", () => {
  const demo = () => catalogue([entry({ id: "mc-agg-1" }), entry({ id: "mc-agg-3" })]);
  const post = (path: string, body: unknown, c = demo()) => modelRequestsApi("POST", path, body, c);

  it("writes a grant or enables the model, and refuses a second decision", () => {
    const c = demo();
    const [first, second] = modelRequests;
    post(`/orgs/acme/models/requests/${first!.id}/approve`, { scope: "project" }, c);
    expect(c.entries[0]!.granted_projects).toEqual(["billing-api"]);
    post(`/orgs/acme/models/requests/${second!.id}/refuse`, { reason: "no" }, c);
    expect(() => post(`/orgs/acme/models/requests/${second!.id}/approve`, { scope: "organisation" }, c)).toThrow(
      "no longer waiting",
    );
    expect(() => post("/orgs/acme/models/requests/none/refuse", {}, c)).toThrow("not found");
    const listed = modelRequestsApi("GET", "/orgs/acme/models/requests?status=refused", undefined, c);
    expect((listed as { items: ModelRequest[] }).items.map((r) => r.decision_reason)).toContain("no");
    expect(modelRequestsApi("GET", "/orgs/acme/models", undefined, c)).toBeUndefined();
  });
});

describe("the requests page in the administration", () => {
  it("is under Models: its entry stays current and the trail names the tab", () => {
    const section = sectionOf("/admin/models/requests", adminGroups());
    expect(section?.href).toBe("/admin/models");
    expect(adminTrail("/admin/models/requests", section).map((step) => step.label)).toEqual(["Models", "Requests"]);
    expect(sectionOf("/admin/models/providers", adminGroups())?.href).toBe("/admin/models/providers");
  });
});
