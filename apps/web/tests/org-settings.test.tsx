import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgSettings } from "@/components/admin/org-settings";
import { OrgSlugCard } from "@/components/admin/org-slug";
import { ApiError, api } from "@/lib/api";

/** /admin/settings: one form for the organisation, one Save that sends only what changed, and the slug (S40-24). */
const NORTHWIND = { slug: "northwind", name: "Northwind", role: "org_admin", currency: "EUR" };
const session = vi.hoisted(() => ({ selectOrg: vi.fn(), org: {} as Record<string, unknown> }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    orgs: [session.org],
    selectOrg: session.selectOrg,
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn(), platformIdentity: vi.fn(), orgs: vi.fn().mockResolvedValue({ items: [], meta: { has_more: false, next_cursor: null } }) } };
});

const assign = vi.fn();
const user = {
  click: async (el: Element) => fireEvent.click(el),
  clear: async (el: Element) => fireEvent.change(el, { target: { value: "" } }),
  type: async (el: Element, text: string) => fireEvent.change(el, { target: { value: (el as HTMLInputElement).value + text } }),
  selectOptions: async (el: Element, value: string) => fireEvent.change(el, { target: { value } }),
};

function wrap(canEdit = true, stored: Record<string, unknown> = {}) {
  session.org = { ...NORTHWIND, ...stored };
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgSettings org="northwind" canEdit={canEdit} />
      <OrgSlugCard org="northwind" />
    </QueryClientProvider>,
  );
}

describe("the organisation's settings", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.platformIdentity).mockRejectedValue(new ApiError(403, { title: "Forbidden" }));
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Globex", role: "org_admin", currency: "USD" } as never);
    Object.defineProperty(window, "location", { value: { assign, origin: "http://console.test" }, configurable: true });
  });

  it("is prefilled, and says what the slug is for", async () => {
    wrap();
    expect((await screen.findByLabelText("Display name") as HTMLInputElement).value).toBe("Northwind");
    expect((screen.getByLabelText("Currency") as HTMLSelectElement).value).toBe("EUR");
    expect(screen.getByText(/used in every URL, MCP address and identity-provider group/i)).toBeTruthy();
    expect(screen.getByText("northwind")).toBeTruthy();
  });

  it("saves exactly the name and the currency", async () => {
    wrap();
    const name = await screen.findByLabelText("Display name");
    await user.clear(name);
    await user.type(name, "Globex");
    await user.selectOptions(screen.getByLabelText("Currency"), "USD");
    await user.click(screen.getByRole("button", { name: "Save the settings" }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { name: "Globex", currency: "USD" }));
    expect(await screen.findByText("Settings saved")).toBeTruthy();
  });

  it("opens the creation of projects to the members (ADR 0382)", async () => {
    wrap();
    const choice = (await screen.findByLabelText("Who creates projects")) as HTMLSelectElement;
    expect(choice.value).toBe("admins");
    await user.selectOptions(choice, "members");
    expect(screen.getByTestId("org-project-creation-meaning").textContent).toContain("repositories");
    await user.click(screen.getByRole("button", { name: "Save the settings" }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { project_creation: "members" }));
  });

  it("leaves turning connectors on to the administrators (ADR 0393)", async () => {
    wrap();
    const choice = (await screen.findByLabelText("Who turns connectors on")) as HTMLSelectElement;
    expect(choice.value).toBe("owners");
    await user.selectOptions(choice, "administrators");
    await user.click(screen.getByRole("button", { name: "Save the settings" }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { connectors_enabling: "administrators" }));
  });

  it("changes how much a person's assistants write a day, within its bounds (ADR 0030)", async () => {
    wrap();
    const limit = (await screen.findByLabelText("Writes a day by a person's assistants")) as HTMLInputElement;
    const save = screen.getByRole("button", { name: "Save the settings" }) as HTMLButtonElement;
    expect(limit.value).toBe("500");
    for (const refused of ["0", "10001", "2.5"]) {
      await user.clear(limit);
      await user.type(limit, refused);
      expect(save.disabled).toBe(true);
      expect(screen.getByRole("alert").textContent).toContain("from 1 to 10,000");
    }
    await user.clear(limit);
    await user.type(limit, "800");
    await user.click(save);
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { mcp_writes_per_day: 800 }));
  });

  it("refuses an empty name without calling the API, and shows a refusal inline", async () => {
    wrap();
    const name = await screen.findByLabelText("Display name");
    await user.clear(name);
    expect((screen.getByRole("button", { name: "Save the settings" }) as HTMLButtonElement).disabled).toBe(true);
    await user.type(name, "X");
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "needs the org_admin role" }));
    await user.click(screen.getByRole("button", { name: "Save the settings" }));
    expect(await screen.findByText(/org_admin role|Forbidden/)).toBeTruthy();
  });

  it("is read-only for someone who does not administer the organisation", async () => {
    wrap(false);
    expect(((await screen.findByLabelText("Display name")) as HTMLInputElement).disabled).toBe(true);
    expect((screen.getByLabelText("Currency") as HTMLSelectElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Save the settings" })).toBeNull();
  });

  it("hides the slug action from anyone who is not a platform administrator", async () => {
    wrap();
    await waitFor(() => expect(api.platformIdentity).toHaveBeenCalled());
    await screen.findByLabelText("Display name");
    expect(screen.queryByRole("button", { name: "Change the slug" })).toBeNull();
  });

  describe("for a platform administrator", () => {
    beforeEach(() => {
      vi.mocked(api.platformIdentity).mockResolvedValue({ items: [] } as never);
    });

    it("lists what a slug change breaks, validates the slug, then follows the organisation", async () => {
      wrap();
      await user.click(await screen.findByRole("button", { name: "Change the slug" }));
      const box = screen.getByTestId("confirmation");
      for (const broken of [/console URLs already copied/, /\/mcp\/projects\/northwind:<project>/, /\/a2a\/orgs\/northwind/, /tranibor:northwind:<group>/, /--org northwind/]) {
        expect(box.textContent).toMatch(broken);
      }
      expect(box.textContent).toMatch(/global memories follow/);
      await user.type(screen.getByRole("textbox", { name: /New slug/ }), "Bad Slug");
      await user.click(screen.getByRole("button", { name: "Change the slug", hidden: false }));
      expect(await screen.findByText(/lowercase letters, digits and dashes/)).toBeTruthy();
      expect(api.updateOrg).not.toHaveBeenCalled();
      const input = screen.getByRole("textbox", { name: /New slug/ });
      await user.clear(input);
      await user.type(input, "globex");
      await user.click(screen.getByRole("button", { name: "Change the slug" }));
      await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { slug: "globex" }));
      expect(session.selectOrg).toHaveBeenCalledWith("globex");
      expect(assign).toHaveBeenCalledWith("http://console.test/admin/settings");
    });

    it("shows a taken slug as a 409 inline and stays on the organisation", async () => {
      vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(409, { title: "Conflict", detail: "organisation `taken` already exists" }));
      wrap();
      await user.click(await screen.findByRole("button", { name: "Change the slug" }));
      await user.type(screen.getByRole("textbox", { name: /New slug/ }), "taken");
      await user.click(screen.getByRole("button", { name: "Change the slug" }));
      expect(await screen.findByText(/already exists/)).toBeTruthy();
      expect(session.selectOrg).not.toHaveBeenCalled();
      expect(assign).not.toHaveBeenCalled();
    });
  });
});

describe("the organisation's settings: a display currency with a declared rate (ADR 0214)", () => {
  it("asks for the rate when the currency is not one the ledger holds, and saves it with the currency", async () => {
    wrap();
    await screen.findByLabelText("Display name");
    expect(screen.queryByLabelText(/Declared rate/)).toBeNull();
    await user.selectOptions(screen.getByLabelText("Currency"), "MXN");
    const save = screen.getByRole("button", { name: "Save the settings" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true); // no default rate: the organisation declares one
    await user.type(screen.getByLabelText(/Declared rate/), "17.5");
    expect(save.disabled).toBe(false);
    expect(screen.getByTestId("rate-note").textContent).toMatch(/stays in USD in the ledger.*budgets\s+stay in USD/s);
    await user.click(save);
    await waitFor(() =>
      expect(api.updateOrg).toHaveBeenCalledWith("northwind", { currency: "MXN", fx_rate: 17.5 }),
    );
  });

  it("refuses a rate that is not a positive number", async () => {
    wrap();
    await screen.findByLabelText("Display name");
    await user.selectOptions(screen.getByLabelText("Currency"), "MXN");
    await user.type(screen.getByLabelText(/Declared rate/), "0");
    expect((screen.getByRole("button", { name: "Save the settings" }) as HTMLButtonElement).disabled).toBe(true);
  });
});

describe("the rules for runs and the language", () => {
  const save = () => screen.getByRole("button", { name: "Save the settings" }) as HTMLButtonElement;
  const pick = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  const value = (label: string) => (screen.getByLabelText(label) as HTMLSelectElement).value;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.platformIdentity).mockRejectedValue(new ApiError(403, { title: "Forbidden" }));
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
  });

  it("shows each default when the organisation never chose, with nothing to save", () => {
    wrap();
    expect(value("Console language")).toBe("");
    expect(value("Who a discussion may start for")).toBe("person");
    expect(value("Personal accounts in projects")).toBe("");
    expect(value("Tool scripts")).toBe("");
    expect(screen.getByTestId("org-tool-scripts-meaning")).toHaveTextContent("follows the deployment's default");
    expect(save().disabled).toBe(true);
  });

  it.each([
    ["Console language", "fr", { language: "fr" }],
    ["Who a discussion may start for", "bound", { start_workflows: "bound" }],
    ["Personal accounts in projects", "every_project", { project_subscriptions: "every_project" }],
    ["Tool scripts", "disabled", { tool_scripts: "disabled" }],
  ])("%s: sends that setting alone", async (label, chosen, body) => {
    wrap();
    pick(label, chosen);
    fireEvent.click(save());
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", body));
    expect(await screen.findByText("Settings saved")).toBeTruthy();
  });

  it("several changes go in one request, and a default goes back as null", async () => {
    wrap(true, { language: "fr", tool_scripts: "enabled", project_subscriptions: "unmasked_projects" });
    pick("Console language", "");
    pick("Tool scripts", "");
    pick("Personal accounts in projects", "");
    fireEvent.click(save());
    await waitFor(() =>
      expect(api.updateOrg).toHaveBeenCalledWith("northwind", { language: null, tool_scripts: null, project_subscriptions: null }),
    );
    expect(api.updateOrg).toHaveBeenCalledTimes(1);
  });

  it("says what a choice means before it is saved", () => {
    wrap();
    pick("Personal accounts in projects", "every_project");
    expect(screen.getByTestId("org-personal-ai-accounts-meaning")).toHaveTextContent("only their tokens are counted, no money");
    pick("Who a discussion may start for", "bound");
    expect(screen.getByTestId("org-start-workflows-meaning")).toHaveTextContent("only through a need");
  });

  it("is read-only for anyone else, and says who changes it", () => {
    wrap(false, { start_workflows: "bound" });
    for (const label of ["Console language", "Who a discussion may start for", "Personal accounts in projects", "Tool scripts"])
      expect((screen.getByLabelText(label) as HTMLSelectElement).disabled).toBe(true);
    expect(value("Who a discussion may start for")).toBe("bound");
    expect(screen.queryByRole("button", { name: "Save the settings" })).toBeNull();
    expect(screen.getByText(/Only an organisation administrator changes this setting/)).toBeTruthy();
  });
});
