import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Cellule, SectionRendue } from "@/components/admin/section";
import { SectionCreatePage, SectionRowPage } from "@/components/admin/section-pages";
import { api } from "@/lib/api";
import type { AdminSection } from "@/lib/types";

/** A plugin's table block is the console's list (OR-1204A, ADR 0265): search, pages, row page, bulk, Create. */
const push = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({
  useRouter: () => ({ push, replace: vi.fn() }),
  usePathname: () => "/admin/x/acme-tenants",
}));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, api: { ...original.api, sectionCall: vi.fn(), adminSections: vi.fn() } };
});

const sectionCall = vi.mocked(api.sectionCall);
const adminSections = vi.mocked(api.adminSections);

const tenants = Array.from({ length: 30 }, (_, i) => ({
  slug: `tenant-${String(i).padStart(2, "0")}`,
  name: i === 7 ? "Globex" : `Tenant ${i}`,
  projects: i,
  plan: "gold",
}));

const section = {
  id: "acme-tenants",
  title: "Organisations",
  scope: "platform",
  permission: "platform:admin",
  blocks: [
    {
      kind: "table",
      title: "tenants",
      list: "/plateforme/organisations",
      row_key: "slug",
      columns: [
        { key: "slug", label: "slug", format: "code" },
        { key: "name", label: "name" },
        { key: "projects", label: "projects" },
      ],
      row_actions: [
        { kind: "action", label: "reactivate", path: "/orgs/{slug}/suspension", method: "DELETE" },
      ],
      bulk_actions: [
        {
          kind: "action",
          label: "suspend",
          path: "/orgs/{slug}/suspension",
          method: "POST",
          danger: true,
          confirm: "Running work finishes.",
          params: {
            type: "object",
            required: ["motif"],
            properties: { motif: { type: "string", title: "reason" } },
          },
        },
      ],
      create: {
        kind: "action",
        label: "create an organisation",
        path: "/orgs",
        method: "POST",
        params: {
          type: "object",
          required: ["slug"],
          properties: { slug: { type: "string", title: "slug" } },
        },
      },
    },
  ],
} as AdminSection;

function mount(node: React.ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const bodyRows = () => within(screen.getAllByRole("rowgroup")[1]!).getAllByRole("row");

beforeEach(() => {
  push.mockClear();
  sectionCall.mockReset();
  sectionCall.mockImplementation(async (method: string) => (method === "GET" ? { items: tenants } : {}));
  adminSections.mockReset();
  adminSections.mockResolvedValue([section]);
});

describe("a section's table block is a list (OR-1204A)", () => {
  it("pages its rows, searches every column and sorts on a header", async () => {
    mount(<SectionRendue section={section} org="acme" />);
    expect(await screen.findByText("tenant-00")).toBeInTheDocument();
    expect(bodyRows()).toHaveLength(25);
    expect(screen.getByText(/1–25 of 30/)).toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "globex" } });
    expect(bodyRows()).toHaveLength(1);
    expect(screen.getByText("tenant-07")).toBeInTheDocument();

    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "projects" }));
    fireEvent.click(screen.getByRole("button", { name: "projects" }));
    expect(within(bodyRows()[0]!).getByText("tenant-29")).toBeInTheDocument();
  });

  it("opens a row's page from its first cell, and a row action does not open it", async () => {
    mount(<SectionRendue section={section} org="acme" />);
    const link = await screen.findByRole("link", { name: "tenant-00" });
    expect(link).toHaveAttribute("href", "/admin/x/acme-tenants/0/rows/tenant-00");
    fireEvent.click(within(bodyRows()[0]!).getAllByRole("button", { name: "reactivate" })[0]!);
    await waitFor(() => expect(sectionCall).toHaveBeenCalledWith("DELETE", "/orgs/tenant-00/suspension", undefined));
    expect(push).not.toHaveBeenCalled();
  });

  it("links Create to the creation page", async () => {
    mount(<SectionRendue section={section} org="acme" />);
    const create = await screen.findByRole("link", { name: /create an organisation/ });
    expect(create).toHaveAttribute("href", "/admin/x/acme-tenants/0/new");
  });

  it("calls a bulk action once per ticked row, its parameters asked once", async () => {
    mount(<SectionRendue section={section} org="acme" />);
    await screen.findByText("tenant-00");
    const ticks = screen.getAllByRole("checkbox", { name: "Select this row" });
    fireEvent.click(ticks[0]!);
    fireEvent.click(ticks[1]!);
    fireEvent.click(screen.getByRole("button", { name: "suspend" }));
    const confirmation = screen.getByTestId("confirmation");
    expect(within(confirmation).getByText(/2 selected rows/)).toBeInTheDocument();
    expect(within(confirmation).getByText("Running work finishes.")).toBeInTheDocument();
    fireEvent.change(within(confirmation).getByLabelText(/^reason/), { target: { value: "unpaid" } });
    fireEvent.click(within(confirmation).getByRole("button", { name: "Confirm suspend" }));
    await waitFor(() =>
      expect(sectionCall).toHaveBeenCalledWith("POST", "/orgs/tenant-01/suspension", { motif: "unpaid" }),
    );
    expect(sectionCall).toHaveBeenCalledWith("POST", "/orgs/tenant-00/suspension", { motif: "unpaid" });
    expect(sectionCall.mock.calls.filter(([method]) => method === "POST")).toHaveLength(2);
  });

  it("refuses a bulk action whose parameters are missing, and calls nothing", async () => {
    mount(<SectionRendue section={section} org="acme" />);
    await screen.findByText("tenant-00");
    fireEvent.click(screen.getAllByRole("checkbox", { name: "Select this row" })[0]!);
    fireEvent.click(screen.getByRole("button", { name: "suspend" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm suspend" }));
    expect(await screen.findByText(/Fill in: motif/)).toBeInTheDocument();
    expect(sectionCall.mock.calls.filter(([method]) => method === "POST")).toHaveLength(0);
  });
});

describe("the creation and row pages of a section's list (OR-1204A)", () => {
  it("asks the create action's parameters on its own page, then goes back to the list", async () => {
    mount(<SectionCreatePage id="acme-tenants" index="0" />);
    fireEvent.change(await screen.findByLabelText(/^slug/), { target: { value: "initech" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm create an organisation" }));
    await waitFor(() => expect(sectionCall).toHaveBeenCalledWith("POST", "/orgs", { slug: "initech" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/admin/x/acme-tenants"));
  });

  it("cancelling the creation goes back to the list", async () => {
    mount(<SectionCreatePage id="acme-tenants" index="0" />);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    expect(push).toHaveBeenCalledWith("/admin/x/acme-tenants");
  });

  it("shows every field of a row and its row actions", async () => {
    mount(<SectionRowPage id="acme-tenants" index="0" rowKey="tenant-07" />);
    expect(await screen.findByText("Globex")).toBeInTheDocument();
    expect(screen.getByText("plan")).toBeInTheDocument();
    expect(screen.getByText("gold")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "reactivate" }));
    await waitFor(() => expect(sectionCall).toHaveBeenCalledWith("DELETE", "/orgs/tenant-07/suspension", undefined));
  });

  it("says when the row is no longer listed, or the block is not a table", async () => {
    mount(<SectionRowPage id="acme-tenants" index="0" rowKey="gone" />);
    expect(await screen.findByText("This row is no longer listed.")).toBeInTheDocument();
    mount(<SectionCreatePage id="acme-tenants" index="3" />);
    expect(await screen.findByText("This section has no such list.")).toBeInTheDocument();
  });
});

describe("a cell holding an object reads as words, not JSON (OR-1209-identity)", () => {
  it("joins a list and writes a flat map as a → b", () => {
    const { container, rerender } = render(<Cellule valeur={["a.com", "b.org"]} />);
    expect(container.textContent).toBe("a.com, b.org");
    rerender(<Cellule valeur={{ eng: "admins", ops: "owners" }} />);
    expect(container.textContent).toBe("eng → admins; ops → owners");
    rerender(<Cellule valeur={{ deep: { x: 1 } }} />);
    expect(container.textContent).toBe('{"deep":{"x":1}}');
  });
});
