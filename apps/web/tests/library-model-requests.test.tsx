import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { Suspense, type ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LibraryModelPage from "@/app/library/models/[...name]/page";
import ModelsPage from "@/app/library/models/page";
import { api, ApiError } from "@/lib/api";
import { shortDate } from "@/lib/format";
import { modelHref, modelsListHref } from "@/lib/library-models";
import type { ModelRequest, ProjectDto, UsableModel } from "@/lib/types";
import { mockApi, usableModelsOf } from "@/mocks/data";

/** Library › Models, every model and asking for one (S106-44, ADR 0384). */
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
  const fake = [
    "usableModels",
    "dataPolicy",
    "allProjects",
    "modelCatalogue",
    "myModelRequests",
    "createModelRequest",
    "withdrawModelRequest",
  ].map((name) => [name, vi.fn()]);
  return { ...real, api: { ...real.api, ...Object.fromEntries(fake) } };
});

const model = (name: string, over: Partial<UsableModel> = {}): UsableModel => ({
  model_name: name,
  display_name: `Model ${name}`,
  provider: "x",
  tiers: [],
  availability: "usable",
  ...over,
});
const MODELS = [
  model("a/usable"),
  model("a/granted", { granted: true }),
  model("a/ask", { availability: "on_request", requestable: true }),
  model("a/forbidden", { availability: "refused_by_data", availability_reason: "Forbidden for secret data.", requestable: false }),
  model("a/down", { availability: "unavailable", availability_reason: "It has no price.", requestable: false }),
];
const REQUEST: ModelRequest = {
  id: "r1",
  entry_id: "e-ask",
  model_name: "a/ask",
  display_name: "Model a/ask",
  project: "billing-api",
  requested_by: "ada@acme.dev",
  reason: "For long reports",
  status: "pending",
  created_at: "2026-12-24T10:00:00Z",
};
const project = (slug: string) => ({ slug, name: slug, status: "active" }) as ProjectDto;

beforeEach(() => {
  vi.clearAllMocks();
  search.current = "";
  vi.mocked(api.usableModels).mockResolvedValue(MODELS);
  vi.mocked(api.dataPolicy).mockResolvedValue({ mode: "off", default_class: "internal", rules: { public: [], internal: [], secret: [] } });
  vi.mocked(api.allProjects).mockResolvedValue([project("billing-api"), project("checkout-web")]);
  vi.mocked(api.myModelRequests).mockResolvedValue([]);
  vi.mocked(api.modelCatalogue).mockResolvedValue({ entries: [{ id: "e-ask", model_name: "a/ask" }] } as never);
  vi.mocked(api.createModelRequest).mockResolvedValue(REQUEST);
  vi.mocked(api.withdrawModelRequest).mockResolvedValue({ ...REQUEST, status: "withdrawn" });
});
afterEach(cleanup);

function show(node: ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Suspense fallback={null}>{node}</Suspense>
    </QueryClientProvider>,
  );
}
const settled = (name: string[]) => Object.assign(Promise.resolve({ name }), { status: "fulfilled", value: { name } });
const openModel = async (name: string) => {
  show(<LibraryModelPage params={settled(name.split("/"))} />);
  return await screen.findByTestId("state-band");
};
const shown = async () =>
  within(await screen.findByTestId("library-models"))
    .queryAllByTestId(/^model-a\//)
    .map((r) => r.getAttribute("data-testid")!.slice("model-".length))
    .sort();

describe("the list shows one state per model", () => {
  it("shows the usable ones only until another state is asked for", async () => {
    show(<ModelsPage />);
    expect(await shown()).toEqual(["a/granted", "a/usable"]);
    expect(screen.getByRole("combobox", { name: "State" })).toHaveValue("usable");
    expect(screen.getByText("Granted to this project")).toBeInTheDocument();
  });

  it.each([
    ["on_request", ["a/ask"], "On request"],
    ["refused_by_data", ["a/forbidden"], "Refused by the data policy"],
    ["unavailable", ["a/down"], "Unavailable"],
  ])("state=%s shows those", async (state, names, word) => {
    search.current = `state=${state}`;
    show(<ModelsPage />);
    expect(await shown()).toEqual(names);
    expect(within(screen.getByTestId("library-models")).getByText(word)).toBeInTheDocument();
  });

  it("shows every state with state=all", async () => {
    search.current = "state=all";
    show(<ModelsPage />);
    expect(await shown()).toHaveLength(MODELS.length);
  });

  it("writes the state and the project in the address, and asks for that project", async () => {
    show(<ModelsPage />);
    await screen.findByTestId("library-models");
    fireEvent.change(screen.getByRole("combobox", { name: "State" }), { target: { value: "all" } });
    expect(replace).toHaveBeenCalledWith("/library/models?state=all", { scroll: false });
    await screen.findByRole("option", { name: "billing-api" });
    fireEvent.change(screen.getByRole("combobox", { name: "Project" }), { target: { value: "billing-api" } });
    expect(replace).toHaveBeenCalledWith("/library/models?project=billing-api", { scroll: false });
    cleanup();
    search.current = "project=billing-api";
    show(<ModelsPage />);
    await screen.findByTestId("library-models");
    expect(api.usableModels).toHaveBeenLastCalledWith("acme", { usage: "any", include: "all", project: "billing-api" });
    const row = screen.getByTestId("model-a/usable");
    expect(within(row).getAllByRole("link")[0]).toHaveAttribute("href", "/library/models/a/usable?project=billing-api");
  });

  it("says how to find one when nothing is usable", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([MODELS[2]!]);
    show(<ModelsPage />);
    expect(await screen.findByText(/No model is usable here/)).toBeInTheDocument();
  });

  it("keeps the project in the addresses", () => {
    expect(modelHref("a/b", "p 1")).toBe("/library/models/a/b?project=p%201");
    expect(modelsListHref({ state: "usable" })).toBe("/library/models");
  });
});

describe("my requests", () => {
  it("lists them with their status and the decision's reason", async () => {
    vi.mocked(api.myModelRequests).mockResolvedValue([
      REQUEST,
      { ...REQUEST, id: "r2", status: "refused", decision_reason: "Too costly for this project." },
      { ...REQUEST, id: "r3", status: "approved", decision_scope: "organisation" },
    ]);
    show(<ModelsPage />);
    const table = await screen.findByTestId("model-requests");
    expect(within(within(table).getByTestId("request-r1")).getByText("Waiting")).toBeInTheDocument();
    const refused = within(table).getByTestId("request-r2");
    expect(within(refused).getByText("Refused")).toBeInTheDocument();
    expect(within(refused).getByText("Too costly for this project.")).toBeInTheDocument();
    expect(within(refused).queryByRole("button", { name: "Withdraw" })).toBeNull();
    expect(within(table).getByText("For the whole organisation")).toBeInTheDocument();
    fireEvent.click(within(within(table).getByTestId("request-r1")).getByRole("button", { name: "Withdraw" }));
    await waitFor(() => expect(api.withdrawModelRequest).toHaveBeenCalledWith("acme", "r1"));
  });

  it("says when there is none, and when they cannot be read", async () => {
    show(<ModelsPage />);
    expect(await screen.findByText("You have not asked for any model.")).toBeInTheDocument();
    cleanup();
    vi.mocked(api.myModelRequests).mockRejectedValue(new ApiError(500, { detail: "boom" }));
    show(<ModelsPage />);
    expect(await screen.findByText("Your requests could not be read.")).toBeInTheDocument();
  });
});

describe("the state band of one model", () => {
  it("says a usable model is usable, with nothing to ask", async () => {
    const band = await openModel("a/usable");
    expect(band).toHaveTextContent("You may give this model to an agent.");
    expect(within(band).queryByRole("button")).toBeNull();
  });

  it.each([
    ["a/forbidden", "The data policy does not allow this model", "Forbidden for secret data."],
    ["a/down", "This model cannot run at the moment.", "It has no price."],
  ])("says why %s cannot be asked for", async (name, sentence, reason) => {
    const band = await openModel(name);
    expect(band).toHaveTextContent(sentence);
    expect(band).toHaveTextContent(reason);
    expect(band).toHaveTextContent("It cannot be asked for.");
    expect(within(band).queryByRole("button", { name: "Ask for this model" })).toBeNull();
  });

  it("lets a person ask with no project in the address: the dialog asks for it", async () => {
    const closed = model("a/ask", { availability: "on_request", availability_reason: "raw API words", requestable: false });
    vi.mocked(api.usableModels).mockResolvedValue([closed]);
    const band = await openModel("a/ask");
    expect(band).toHaveTextContent("It can be asked for, one project at a time.");
    expect(band).not.toHaveTextContent("It cannot be asked for.");
    expect(band).not.toHaveTextContent("raw API words");
    fireEvent.click(within(band).getByRole("button", { name: "Ask for this model" }));
    expect(within(await screen.findByRole("dialog")).getByRole("option", { name: "Choose a project" })).toBeVisible();
  });

  async function fill() {
    const band = await openModel("a/ask");
    fireEvent.click(within(band).getByRole("button", { name: "Ask for this model" }));
    const dialog = screen.getByRole("dialog");
    await within(dialog).findByRole("option", { name: "checkout-web" });
    const send = within(dialog).getByRole("button", { name: "Send the request" });
    expect(send).toBeDisabled();
    fireEvent.change(within(dialog).getByRole("combobox"), { target: { value: "checkout-web" } });
    expect(send).toBeDisabled();
    const reason = within(dialog).getByRole("textbox");
    expect(reason).toHaveAttribute("maxlength", "500");
    fireEvent.change(reason, { target: { value: "  Long reports  " } });
    await waitFor(() => expect(send).toBeEnabled());
    fireEvent.click(send);
    return dialog;
  }

  it("asks with a project and a reason, for the catalogue's entry, then closes", async () => {
    await fill();
    await waitFor(() =>
      expect(api.createModelRequest).toHaveBeenCalledWith("acme", {
        entry_id: "e-ask",
        project: "checkout-web",
        reason: "Long reports",
      }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it.each([
    [409, "This model cannot be asked for in that project.", "The data is secret."],
    [429, "Too many of your requests are waiting already", null],
    [403, "you must be one of its members", null],
    [500, "The request could not be sent.", null],
  ])("says a %s in words", async (status, sentence, detail) => {
    vi.mocked(api.createModelRequest).mockRejectedValue(new ApiError(status, detail ? { detail } : {}));
    const dialog = await fill();
    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent(sentence);
    if (detail) expect(alert).toHaveTextContent(detail);
    expect(alert.textContent).not.toMatch(/HTTP|\{|\b[45]\d\d\b/);
  });

  it("shows the waiting request with Withdraw, and no second ask", async () => {
    vi.mocked(api.myModelRequests).mockResolvedValue([REQUEST]);
    search.current = "project=billing-api";
    const band = await openModel("a/ask");
    const pending = await within(band).findByTestId("pending-request");
    expect(pending).toHaveTextContent("For long reports");
    expect(within(band).queryByRole("button", { name: "Ask for this model" })).toBeNull();
    fireEvent.click(within(pending).getByRole("button", { name: "Withdraw" }));
    await waitFor(() => expect(api.withdrawModelRequest).toHaveBeenCalledWith("acme", "r1"));
  });

  it.each([
    ["off", 0],
    ["report", 1],
  ] as const)("says the data warning of a waiting request only when the policy is %s", async (mode, said) => {
    vi.mocked(api.dataPolicy).mockResolvedValue({ mode, default_class: "internal", rules: { public: [], internal: [], secret: [] } });
    vi.mocked(api.myModelRequests).mockResolvedValue([{ ...REQUEST, data_warning: "It may not see internal data." }]);
    search.current = "project=billing-api";
    const band = await openModel("a/ask");
    await within(band).findByTestId("pending-request");
    await waitFor(() => expect(api.dataPolicy).toHaveBeenCalled());
    await waitFor(() => expect(within(band).queryAllByText("It may not see internal data.")).toHaveLength(said));
  });

  it("without a project, a request waiting in one still lets the person ask for another", async () => {
    vi.mocked(api.myModelRequests).mockResolvedValue([REQUEST]);
    const band = await openModel("a/ask");
    expect(await within(band).findByTestId("pending-request")).toHaveTextContent("billing-api");
    expect(within(band).getByRole("button", { name: "Ask for this model" })).toBeInTheDocument();
  });

  it("says a withdrawal refused because it was decided", async () => {
    vi.mocked(api.myModelRequests).mockResolvedValue([REQUEST]);
    vi.mocked(api.withdrawModelRequest).mockRejectedValue(new ApiError(409, {}));
    const band = await openModel("a/ask");
    fireEvent.click(await within(band).findByRole("button", { name: "Withdraw" }));
    expect(await within(band).findByRole("alert")).toHaveTextContent("This request is no longer waiting.");
  });

  const refused: ModelRequest = {
    ...REQUEST,
    status: "refused",
    decided_at: "2026-12-25T10:00:00Z",
    decision_reason: "Too costly for this project.",
  };

  it("says the last request for the project was refused, when and why, above the button", async () => {
    vi.mocked(api.myModelRequests).mockResolvedValue([refused]);
    search.current = "project=billing-api";
    const band = await openModel("a/ask");
    const said = await within(band).findByTestId("refused-request");
    expect(said).toHaveTextContent(`Your request was refused on ${shortDate(refused.decided_at)}.`);
    expect(within(said).getByText("Too costly for this project.")).toHaveAttribute("data-verbatim");
    const ask = within(band).getByRole("button", { name: "Ask for this model" });
    expect(said.compareDocumentPosition(ask)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  });

  const later = { ...refused, id: "r2", created_at: "2026-12-26T10:00:00Z" };
  it.each([
    ["a later approval", "project=billing-api", [refused, { ...later, status: "approved" as const }]],
    ["a later withdrawal", "project=billing-api", [{ ...later, status: "withdrawn" as const }, refused]],
    ["a later waiting request", "project=billing-api", [refused, { ...later, status: "pending" as const }]],
    ["a refusal in another project", "project=checkout-web", [refused]],
    ["a refusal of another model", "project=billing-api", [{ ...refused, model_name: "a/down" }]],
    ["no project chosen", "", [refused]],
  ])("says no refusal after %s", async (_case, query, requests) => {
    vi.mocked(api.myModelRequests).mockResolvedValue(requests);
    search.current = query;
    const band = await openModel("a/ask");
    // Wait for the requests to be read: the list of one's own requests is what the band is drawn from.
    await waitFor(() => expect(api.myModelRequests).toHaveBeenCalled());
    await act(async () => {});
    expect(within(band).queryByTestId("refused-request")).toBeNull();
  });

  it("offers no Withdraw for a request someone else made", async () => {
    vi.mocked(api.usableModels).mockResolvedValue([
      model("a/ask", { availability: "on_request", requestable: true, pending_request_id: "theirs" }),
    ]);
    const band = await openModel("a/ask");
    expect(await within(band).findByText(/already waiting for an administrator/)).toBeInTheDocument();
    expect(within(band).queryByRole("button")).toBeNull();
  });
});

describe("the demo", () => {
  it("serves every state with include=all, and the usable ones without it", async () => {
    const states = (query: string) =>
      new Set(usableModelsOf(`/orgs/acme/models/usable?usage=any&${query}`).items.map((m) => m.availability));
    expect(states("include=all")).toEqual(new Set(["usable", "on_request", "unavailable"]));
    // The data policy says nothing while it is off, and refuses once it enforces (ADR 0351).
    expect(states("include=all&project=billing-api")).not.toContain("refused_by_data");
    const mode = async (next: "enforce" | "off") => {
      const policy = await mockApi<object>("/orgs/acme/data-policy");
      await mockApi("/orgs/acme/data-policy", { method: "PUT", body: JSON.stringify({ ...policy, mode: next }) });
    };
    await mode("enforce");
    expect(states("include=all&project=billing-api")).toContain("refused_by_data");
    await mode("off");
    expect(states("")).toEqual(new Set([undefined]));
  });

  it("asks, lists and withdraws a request", async () => {
    const post = (path: string, body?: unknown) =>
      mockApi<ModelRequest>(path, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });
    const ask = { entry_id: "mc-agg-1", project: "checkout-web", reason: "A try" };
    const made = await post("/orgs/acme/models/requests", ask);
    expect(made.status).toBe("pending");
    expect((await post("/orgs/acme/models/requests", ask)).id).toBe(made.id);
    const mine = await mockApi<{ items: ModelRequest[] }>("/orgs/acme/models/requests?mine=true");
    expect(mine.items.map((r) => r.id)).toContain(made.id);
    expect((await post(`/orgs/acme/models/requests/${made.id}/withdraw`)).status).toBe("withdrawn");
    await expect(post(`/orgs/acme/models/requests/${made.id}/withdraw`)).rejects.toMatchObject({ status: 409 });
    await expect(post("/orgs/acme/models/requests", { ...ask, entry_id: "mc-agg-2" })).rejects.toMatchObject({
      status: 409,
    });
  });
});
